"""Offline unit tests for UpstoxClient, AngelOneClient (including RFC-6238 TOTP) and BSE 403 cooldown."""
import time
import unittest
from unittest.mock import MagicMock

from clients.angelone_client import generate_totp, parse_angel_candles
from clients.bse_client import BseClient
from clients.custom_client_exception import CustomClientException
from clients.upstox_client import parse_upstox_candles, parse_upstox_option_chain


class TestBrokerClients(unittest.TestCase):
    def test_totp_rfc6238_vector(self):
        # RFC 6238 SHA-1 test secret "12345678901234567890" in Base32
        secret = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
        self.assertEqual(generate_totp(secret, for_time=59, interval=30, digits=6), "287082")

    def test_parse_upstox_candles(self):
        payload = {"status": "success", "data": {"candles": [
            ["2026-12-02T09:20:00+05:30", 24100.0, 24150.0, 24080.0, 24130.0, 0],
            ["2026-12-02T09:15:00+05:30", 24050.0, 24110.0, 24040.0, 24100.0, 0],
        ]}}
        df = parse_upstox_candles(payload)
        self.assertEqual(len(df), 2)
        self.assertEqual(float(df["close"].iloc[0]), 24100.0)
        self.assertEqual(float(df["close"].iloc[1]), 24130.0)

    def test_parse_upstox_option_chain(self):
        payload = {"status": "success", "data": [{
            "strike_price": 24100,
            "underlying_spot_price": 24120.5,
            "call_options": {
                "market_data": {"ltp": 145.0, "close_price": 130.0, "bid_price": 144.5, "ask_price": 145.5,
                                "oi": 650000, "prev_oi": 600000, "volume": 120000},
                "option_greeks": {"iv": 13.5, "delta": 0.52, "gamma": 0.001, "theta": -12.0, "vega": 8.5},
            },
            "put_options": {
                "market_data": {"ltp": 115.0, "close_price": 125.0, "bid_price": 114.5, "ask_price": 115.5,
                                "oi": 780000, "prev_oi": 700000, "volume": 110000},
                "option_greeks": {"iv": 14.1, "delta": -0.48, "gamma": 0.001, "theta": -11.5, "vega": 8.4},
            },
        }]}
        chain = parse_upstox_option_chain(payload, "NIFTY", "2026-12-08", ["2026-12-08"])
        self.assertTrue(chain["available"])
        self.assertEqual(chain["oi_unit"], "shares")
        self.assertAlmostEqual(chain["spot"], 24120.5)
        self.assertEqual(chain["strikes"][0]["ce"]["oi_chg"], 50000.0)
        self.assertEqual(chain["strikes"][0]["pe"]["iv"], 14.1)

    def test_parse_angel_candles(self):
        payload = {"status": True, "data": [
            ["2026-12-02T09:15:00+05:30", 80100.0, 80250.0, 80050.0, 80200.0, 0],
        ]}
        df = parse_angel_candles(payload)
        self.assertEqual(len(df), 1)
        self.assertEqual(float(df["close"].iloc[0]), 80200.0)

    def test_bse_403_triggers_cooldown(self):
        BseClient._blocked_until = 0.0
        c = BseClient()
        resp = MagicMock(status_code=403)
        c.session.get = MagicMock(return_value=resp)
        with self.assertRaises(CustomClientException):
            c._get_json("/test")
        self.assertGreater(BseClient._blocked_until, time.monotonic())
        self.assertEqual(c.session.get.call_count, 1)
        # Second call should fail fast without hitting network again
        with self.assertRaises(CustomClientException) as ctx:
            c._get_json("/test")
        self.assertIn("cooldown", str(ctx.exception).lower())
        self.assertEqual(c.session.get.call_count, 1)
        BseClient._blocked_until = 0.0


if __name__ == "__main__":
    unittest.main()
