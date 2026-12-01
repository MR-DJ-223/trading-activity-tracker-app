import math
import unittest
from datetime import date, datetime
from unittest.mock import patch

import numpy as np

from tests.helpers import daily_frame, fresh_db
from common import constants
from service import opening_bias_service as ob
from util.time_util import IST

DEFAULTS = {k: spec["default"] for k, spec in constants.SETTINGS_SCHEMA.items()}


def d64(*days):
    return np.array([np.datetime64(d, "D") for d in days])


class TestTimezoneAlignment(unittest.TestCase):
    """The regression may only use information that exists before 09:15 IST on the target day."""

    def test_us_feature_uses_sessions_after_prior_indian_close(self):
        fd = d64("2026-11-18", "2026-11-19", "2026-11-20")
        fc = np.array([100.0, 101.0, 103.0])
        t = d64("2026-11-20", "2026-11-23")          # Fri, Mon (Indian sessions)
        prev = d64("2026-11-19", "2026-11-20")       # Thu, Fri
        out = ob._feed_feature("us", fd, fc, fc, t, prev)
        self.assertAlmostEqual(out[0], 101.0 / 100.0 - 1)   # Fri gap <- US Thursday session
        self.assertAlmostEqual(out[1], 103.0 / 101.0 - 1)   # Mon gap <- US Friday session

    def test_us_holiday_gives_zero_not_stale_move(self):
        fd = d64("2026-11-17", "2026-11-18", "2026-11-19")
        fc = np.array([99.0, 100.0, 101.0])
        out = ob._feed_feature("us", fd, fc, fc, d64("2026-11-20"), d64("2026-11-19"))
        self.assertAlmostEqual(out[0], 101.0 / 100.0 - 1)
        out2 = ob._feed_feature("us", fd, fc, fc, d64("2026-11-23"), d64("2026-11-20"))
        self.assertEqual(out2[0], 0.0)   # no US session after the Friday Indian close

    def test_asia_uses_same_day_open(self):
        fd = d64("2026-11-19", "2026-11-20", "2026-11-23")
        fo = np.array([198.0, 199.0, 205.0])
        fc = np.array([199.0, 200.0, 210.0])       # Monday's close is unknown at 09:15 IST and must not be used
        out = ob._feed_feature("asia", fd, fo, fc, d64("2026-11-23"), d64("2026-11-20"))
        self.assertAlmostEqual(out[0], 205.0 / 200.0 - 1)


class TestGiftAndFusion(unittest.TestCase):
    def setUp(self):
        fresh_db()

    def test_gift_vs_nse_future_same_expiry(self):
        gift = {"available": True, "last": 25860.0, "expiry": "2026-12-29", "timestamp": "02-Dec-2026 00:28",
                "nse_futures": [{"expiry": "2026-12-29", "last": 26066.0}]}
        now = datetime(2026, 12, 2, 1, 30, tzinfo=IST)
        g = ob.gift_component(gift, 25893.25, date(2026, 12, 1), None, 0.06, 0.013, date(2026, 12, 2), now)
        self.assertTrue(g["available"])
        self.assertIn("NSE NIFTY futures", g["method"])
        delta = (17.75 * 3600) / (365 * 86400)
        self.assertAlmostEqual(g["implied_gap"], 25860 / 26066 * math.exp(0.047 * delta) - 1, places=6)
        self.assertAlmostEqual(g["premium_pts"], -206.0)

    def test_gift_rejected_when_older_than_close(self):
        gift = {"available": True, "last": 25860.0, "expiry": "2026-12-29", "timestamp": "01-Dec-2026 14:00"}
        now = datetime(2026, 12, 2, 1, 30, tzinfo=IST)
        g = ob.gift_component(gift, 25893.25, date(2026, 12, 1), None, 0.06, 0.013, date(2026, 12, 2), now)
        self.assertFalse(g["available"])

    def test_inverse_variance_fusion_and_birge_inflation(self):
        target = daily_frame(400, end=date(2026, 12, 1))
        reg = {"available": True, "mu": 0.003, "sigma": 0.004, "oos": {}, "features": []}
        gift_c = {"available": True, "implied_gap": -0.008, "method": "test"}
        settings = dict(DEFAULTS, gift_sigma_pct=0.20)
        now = datetime(2026, 12, 2, 1, 30, tzinfo=IST)
        with patch.object(ob, "regression_component", return_value=reg), patch.object(ob, "gift_component", return_value=gift_c):
            res = ob.compute("NIFTY", target, {}, {"available": True}, None, None, {"dy": 1.3}, None, {}, settings, None, now)
        self.assertTrue(res["available"])
        self.assertEqual(res["target_session"], "2026-12-02")
        c = res["combined"]
        prec = 1 / 0.004 ** 2 + 1 / 0.002 ** 2
        mu = (0.003 / 0.004 ** 2 - 0.008 / 0.002 ** 2) / prec
        q = ((0.003 - mu) / 0.004) ** 2 + ((-0.008 - mu) / 0.002) ** 2
        self.assertAlmostEqual(c["mu_pct"], mu * 100, places=6)
        self.assertAlmostEqual(res["disagreement_inflation"], math.sqrt(q), places=6)
        self.assertAlmostEqual(c["sigma_pct"], math.sqrt(1 / prec) * math.sqrt(q) * 100, places=6)
        self.assertAlmostEqual(c["p_up"] + c["p_flat"] + c["p_down"], 1.0, places=9)
        self.assertGreater(c["p_down"], c["p_up"])
        self.assertAlmostEqual(c["bias_score"], 100 * (c["p_up"] - c["p_down"]))
        self.assertEqual(res["direction"], "DOWN")

    def test_regression_component_on_synthetic_history(self):
        rng = np.random.default_rng(0)
        days = daily_frame(900, end=date(2026, 11, 27))
        us = days[["date"]].copy()
        us["close"] = 100 * np.exp(np.cumsum(rng.normal(0, 0.01, len(us))))
        us["open"] = us["close"]
        # make the Indian gap depend on the previous US day's return (known before the open)
        ret = us["close"].pct_change().fillna(0.0).to_numpy()
        closes = days["close"].to_numpy()
        opens = closes.copy()
        opens[1:] = closes[:-1] * (1 + 0.6 * ret[:-1] + rng.normal(0, 0.001, len(days) - 1))
        days = days.assign(open=opens, high=np.maximum(days["high"], opens), low=np.minimum(days["low"], opens))
        hist = {"SPX": {"df": us}}
        res = ob.regression_component(days, hist, date(2026, 11, 30), 0.001)
        self.assertTrue(res["available"])
        self.assertGreater(res["oos"]["r2_oos"], 0.3)
        self.assertGreater(res["oos"]["hit_rate"], 0.7)
        self.assertEqual(res["features"][0]["key"], "SPX")


if __name__ == "__main__":
    unittest.main()
