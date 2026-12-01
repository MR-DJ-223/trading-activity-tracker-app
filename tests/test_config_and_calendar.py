import os
import unittest
from datetime import date, datetime
from unittest.mock import patch

from tests.helpers import fresh_db
from service import config_service, market_calendar
from util.paths import env_file
from util.time_util import IST


class TestConfigService(unittest.TestCase):
    def setUp(self):
        fresh_db()
        if env_file().exists():
            env_file().unlink()

    def test_defaults_and_env_override(self):
        self.assertEqual(config_service.get("lot_size_NIFTY"), 65)
        self.assertEqual(config_service.get("lot_size_SENSEX"), 20)
        self.assertEqual(config_service.get("active_provider"), "free")
        with patch.dict(os.environ, {"NIFTY_LOT_SIZE": "75"}):
            config_service._cache.update(values=None)
            self.assertEqual(config_service.get_settings(force=True)["lot_size_NIFTY"], 75)

    def test_validation(self):
        with self.assertRaises(ValueError):
            config_service.update_settings({"poll_interval_sec": 1}, "t")
        with self.assertRaises(ValueError):
            config_service.update_settings({"unknown_key": 1}, "t")
        with self.assertRaises(ValueError):
            config_service.update_settings({"analysis_symbols": ["XYZ"]}, "t")
        v = config_service.update_settings({"poll_interval_sec": "30", "auto_square_off": "true", "analysis_symbols": "sensex,nifty"}, "t")
        self.assertEqual(v["poll_interval_sec"], 30)
        self.assertTrue(v["auto_square_off"])
        self.assertEqual(v["analysis_symbols"], ["NIFTY", "SENSEX"])

    def test_charge_rates_are_fractions(self):
        r = config_service.charge_rates()
        self.assertAlmostEqual(r["stt_options_sell"], 0.0015)
        self.assertAlmostEqual(r["gst"], 0.18)

    def test_dhan_credentials_go_to_env_file_masked(self):
        status = config_service.save_dhan_credentials("1100012345", "eyJ" + "a" * 60 + ".b.c", "tester")
        self.assertTrue(status["configured"])
        self.assertNotIn("aaaa", status["token_masked"] + status["client_id_masked"])
        text = env_file().read_text()
        self.assertIn("DHAN_CLIENT_ID=1100012345", text)
        self.assertEqual(os.environ["DHAN_CLIENT_ID"], "1100012345")
        with self.assertRaises(ValueError):
            config_service.save_dhan_credentials("12", "short", "tester")
        config_service.clear_dhan_credentials("tester")
        self.assertFalse(config_service.dhan_status()["configured"])
        self.assertNotIn("1100012345", env_file().read_text())

    def test_provider_switch(self):
        res = config_service.set_provider("dhan", "t")
        self.assertEqual(res["provider"], "dhan")
        self.assertIsNotNone(res["note"])
        with self.assertRaises(ValueError):
            config_service.set_provider("bloomberg", "t")


class TestCalendar(unittest.TestCase):
    def test_session_states(self):
        st = market_calendar.session_status(datetime(2026, 12, 2, 10, 0, tzinfo=IST))
        self.assertEqual(st["status"], "OPEN")
        self.assertEqual(market_calendar.session_status(datetime(2026, 12, 2, 9, 5, tzinfo=IST))["status"], "PRE_OPEN")
        self.assertEqual(market_calendar.session_status(datetime(2026, 12, 2, 16, 0, tzinfo=IST))["status"], "CLOSED")
        self.assertEqual(market_calendar.session_status(datetime(2026, 12, 5, 11, 0, tzinfo=IST))["status"], "WEEKEND")
        self.assertEqual(market_calendar.session_status(datetime(2026, 12, 25, 11, 0, tzinfo=IST))["status"], "HOLIDAY")

    def test_targets(self):
        self.assertEqual(market_calendar.opening_target_session(datetime(2026, 12, 2, 8, 0, tzinfo=IST)), date(2026, 12, 2))
        self.assertEqual(market_calendar.opening_target_session(datetime(2026, 12, 2, 9, 20, tzinfo=IST)), date(2026, 12, 3))
        self.assertEqual(market_calendar.opening_target_session(datetime(2026, 12, 24, 18, 0, tzinfo=IST)), date(2026, 12, 28))
        self.assertEqual(market_calendar.last_completed_session(datetime(2026, 12, 2, 12, 0, tzinfo=IST)), date(2026, 12, 1))
        self.assertEqual(market_calendar.last_completed_session(datetime(2026, 12, 2, 15, 31, tzinfo=IST)), date(2026, 12, 2))
        self.assertAlmostEqual(market_calendar.minutes_left_in_session(datetime(2026, 12, 2, 15, 0, tzinfo=IST)), 30.0)


if __name__ == "__main__":
    unittest.main()
