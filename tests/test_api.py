import os
import re
import threading
import unittest
from unittest.mock import patch

from tests.helpers import fresh_db, quote
from agent.agent import create_app
from data import dao
from service import auth_service, refresh_service, user_service


class ApiBase(unittest.TestCase):
    def setUp(self):
        fresh_db()
        auth_service._failures.clear()
        self.app = create_app()
        self.app.config["TESTING"] = True
        self.c = self.app.test_client()

    def token(self, path="/help"):
        html = self.c.get(path).get_data(as_text=True)
        m = re.search(r'name="csrf-token" content="([^"]+)"', html) or re.search(r'name="csrf_token" value="([^"]+)"', html)
        return m.group(1)

    def login(self, username, password):
        tok = self.token("/login")
        return self.c.post("/login", data={"csrf_token": tok, "username": username, "password": password, "next": "/"})

    def make_user(self, name, role, pw="Passw0rd!x"):
        user_service.create_user(name, pw, role)
        return pw


class TestAuthFlows(ApiBase):
    def test_first_run_setup_flow(self):
        r = self.c.get("/")
        self.assertEqual(r.status_code, 302)
        self.assertIn("/login", r.headers["Location"])
        self.assertIn("/setup", self.c.get("/login").headers["Location"])
        tok = self.token("/setup")
        bad = self.c.post("/setup", data={"csrf_token": tok, "username": "boss", "password": "Abcdefg1!", "confirm": "nope"})
        self.assertEqual(bad.status_code, 400)
        ok = self.c.post("/setup", data={"csrf_token": tok, "username": "boss", "password": "Abcdefg1!", "confirm": "Abcdefg1!"})
        self.assertEqual(ok.status_code, 302)
        page = self.c.get("/")
        self.assertEqual(page.status_code, 200)
        self.assertIn("Market Pulse", page.get_data(as_text=True))
        self.assertIn("/login", self.c.get("/setup").headers["Location"])   # setup is closed once a user exists

    def test_setup_refused_from_another_machine(self):
        r = self.c.get("/setup", environ_base={"REMOTE_ADDR": "10.1.2.3"})
        self.assertEqual(r.status_code, 403)

    def test_login_failure_and_throttle(self):
        self.make_user("alice", "operator")
        self.assertEqual(self.login("alice", "wrong-password1").status_code, 401)
        for _ in range(8):
            self.login("alice", "wrong-password1")
        self.assertEqual(self.login("alice", "Passw0rd!x").status_code, 429)

    def test_api_requires_authentication(self):
        r = self.c.get("/api/v1/market/overview")
        self.assertEqual(r.status_code, 401)
        self.assertEqual(r.get_json()["message"], "Authentication required")


class TestPermissionsAndCsrf(ApiBase):
    def test_csrf_required_for_session_writes(self):
        pw = self.make_user("admin1", "admin")
        self.login("admin1", pw)
        no_token = self.c.post("/api/v1/config/provider", json={"provider": "free"})
        self.assertEqual(no_token.status_code, 400)
        fake = {"quotes": {"NIFTY": quote()}, "latency_ms": 5, "provider": "free", "fallback_used": False}
        with patch("service.market_data_service.get_quotes", return_value=fake):
            ok = self.c.post("/api/v1/config/provider", json={"provider": "free"}, headers={"X-CSRFToken": self.token()})
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(ok.get_json()["provider"], "free")

    def test_viewer_is_read_only(self):
        pw = self.make_user("viewer1", "viewer")
        self.login("viewer1", pw)
        tok = self.token()
        self.assertEqual(self.c.get("/api/v1/market/overview").status_code, 200)
        self.assertEqual(self.c.post("/api/v1/market/refresh", headers={"X-CSRFToken": tok}).status_code, 403)
        self.assertEqual(self.c.put("/api/v1/config", json={"settings": {"poll_interval_sec": 20}}, headers={"X-CSRFToken": tok}).status_code, 403)
        self.assertEqual(self.c.post("/api/v1/paper/orders", json={}, headers={"X-CSRFToken": tok}).status_code, 403)
        self.assertEqual(self.c.get("/config").status_code, 200)
        self.assertEqual(self.c.get("/admin/users").status_code, 403)

    def test_api_key_machine_access(self):
        with patch.dict(os.environ, {"API_KEY": "k" * 40}):
            self.assertEqual(self.c.get("/api/v1/market/status", headers={"api-key": "k" * 40}).status_code, 200)
            r = self.c.put("/api/v1/config", json={"settings": {"poll_interval_sec": 20}}, headers={"api-key": "k" * 40})
            self.assertEqual(r.status_code, 200)
            self.assertEqual(self.c.get("/api/v1/market/status", headers={"api-key": "wrong"}).status_code, 401)

    def test_config_validation_errors_are_400(self):
        pw = self.make_user("admin2", "admin")
        self.login("admin2", pw)
        r = self.c.put("/api/v1/config", json={"settings": {"poll_interval_sec": 1}}, headers={"X-CSRFToken": self.token()})
        self.assertEqual(r.status_code, 400)

    def test_paper_order_is_audited(self):
        pw = self.make_user("admin3", "admin")
        self.login("admin3", pw)
        body = {"symbol": "NIFTY", "segment": "OPTIDX", "expiry": "2026-12-08", "strike": 25000, "option_type": "CE", "side": "BUY",
                "order_type": "MARKET", "lots": 1, "price_mode": "manual", "manual_price": 100}
        with patch("service.paper_trading_service._spot_for", return_value=25000.0):
            r = self.c.post("/api/v1/paper/orders", json=body, headers={"X-CSRFToken": self.token()})
        self.assertEqual(r.status_code, 201)
        self.assertTrue(r.get_json()["filled"])
        acts = dao.list_activity(action="paper.order")["items"]
        self.assertEqual(acts[0]["status"], "success")
        self.assertEqual(acts[0]["username"], "admin3")

    def test_dhan_credentials_never_echoed(self):
        pw = self.make_user("admin4", "admin")
        self.login("admin4", pw)
        secret = "eyJ" + "Z" * 80 + ".p.s"
        r = self.c.post("/api/v1/config/dhan", json={"client_id": "1100012345", "access_token": secret}, headers={"X-CSRFToken": self.token()})
        self.assertEqual(r.status_code, 200)
        self.assertNotIn("ZZZZ", r.get_data(as_text=True))
        logged = dao.list_activity(action="config.dhan")["items"][0]
        self.assertNotIn("ZZZZ", str(logged["details"]))
        self.c.delete("/api/v1/config/dhan", headers={"X-CSRFToken": self.token()})


class TestPlumbing(ApiBase):
    def test_health_and_security_headers(self):
        r = self.c.get("/health")
        self.assertEqual(r.status_code, 200)
        self.assertIn("script-src 'self'", r.headers["Content-Security-Policy"])
        self.assertEqual(r.headers["X-Frame-Options"], "DENY")
        self.assertEqual(self.c.get("/readyz").status_code, 200)

    def test_static_js_served_as_javascript(self):
        r = self.c.get("/static/js/portal.js")
        self.assertIn("javascript", r.headers["Content-Type"])
        r.close()

    def test_json_provider_turns_nan_into_null(self):
        self.assertEqual(self.app.json.dumps({"x": float("nan"), "y": float("inf")}), '{"x": null, "y": null}')

    def test_refresh_is_single_flight(self):
        pw = self.make_user("admin5", "admin")
        self.login("admin5", pw)
        gate = threading.Event()

        def slow_worker(job_uuid, key, triggered_by):
            gate.wait(5)
            with refresh_service._lock:
                refresh_service._running.pop(key, None)
        with patch.object(refresh_service, "_worker", side_effect=slow_worker):
            tok = self.token()
            first = self.c.post("/api/v1/market/refresh", headers={"X-CSRFToken": tok})
            second = self.c.post("/api/v1/market/refresh", headers={"X-CSRFToken": tok})
            gate.set()
        self.assertEqual(first.status_code, 202)
        self.assertEqual(second.status_code, 200)
        self.assertTrue(second.get_json()["attached"])
        self.assertEqual(first.get_json()["job_uuid"], second.get_json()["job_uuid"])


if __name__ == "__main__":
    unittest.main()
