import math
import unittest
from datetime import datetime

from tests.helpers import chain_rows
from service.quant import options_math as om
from util.time_util import IST


class TestBlackScholes(unittest.TestCase):
    def test_textbook_values(self):
        self.assertAlmostEqual(float(om.bsm_price(100, 100, 1.0, 0.05, 0.0, 0.2, "CE")), 10.4506, places=3)
        self.assertAlmostEqual(float(om.bsm_price(100, 100, 1.0, 0.05, 0.0, 0.2, "PE")), 5.5735, places=3)

    def test_put_call_parity_with_dividend(self):
        S, K, T, r, q, v = 25000, 25300, 0.08, 0.065, 0.013, 0.16
        c = float(om.bsm_price(S, K, T, r, q, v, "CE"))
        p = float(om.bsm_price(S, K, T, r, q, v, "PE"))
        self.assertAlmostEqual(c - p, S * math.exp(-q * T) - K * math.exp(-r * T), places=6)

    def test_greeks_match_finite_differences(self):
        S, K, T, r, q, v = 25000.0, 25100.0, 20 / 365, 0.06, 0.012, 0.15
        for kind in ("CE", "PE"):
            g = om.bsm_greeks(S, K, T, r, q, v, kind)
            price = lambda s=S, t=T, vol=v: float(om.bsm_price(s, K, t, r, q, vol, kind))  # noqa: E731
            h = 1.0
            self.assertAlmostEqual(g["delta"], (price(S + h) - price(S - h)) / (2 * h), places=4)
            self.assertAlmostEqual(g["gamma"], (price(S + h) - 2 * price() + price(S - h)) / h ** 2, places=6)
            self.assertAlmostEqual(g["vega"], (price(vol=v + 0.0001) - price(vol=v - 0.0001)) / 0.0002 / 100, places=3)
            self.assertAlmostEqual(g["theta"], price(t=T - 1 / 365) - price(), delta=abs(g["theta"]) * 0.05 + 0.05)

    def test_implied_vol_roundtrip_and_bounds(self):
        S, K, T, r, q = 25000.0, 25500.0, 10 / 365, 0.06, 0.012
        for kind, vol in (("CE", 0.27), ("PE", 0.11)):
            px = float(om.bsm_price(S, K, T, r, q, vol, kind))
            self.assertAlmostEqual(om.implied_vol(px, S, K, T, r, q, kind), vol, places=5)
        self.assertTrue(math.isnan(om.implied_vol(0.0001, S, 24000, T, r, q, "CE")))   # below intrinsic
        self.assertTrue(math.isnan(om.implied_vol(S * 2, S, K, T, r, q, "CE")))        # above upper bound

    def test_time_to_expiry_floor(self):
        now = datetime(2026, 12, 8, 16, 0, tzinfo=IST)
        self.assertAlmostEqual(om.year_fraction_to_expiry("2026-12-08", now), om.MIN_T)
        t = om.year_fraction_to_expiry("2026-12-09", datetime(2026, 12, 8, 15, 30, tzinfo=IST))
        self.assertAlmostEqual(t, 1 / 365)


class TestChainAnalytics(unittest.TestCase):
    def test_max_pain_hand_computed(self):
        self.assertEqual(om.max_pain([90, 100, 110], [100, 200, 300], [300, 200, 100]), 100.0)
        self.assertIsNone(om.max_pain([90, 100], [0, 0], [0, 0]))

    def test_parity_forward_recovers_carry(self):
        spot = 25000.0
        rows = chain_rows(spot)
        T, r, q = 7 / 365.0, 0.06, 0.012
        fwd = om.parity_forward(rows, spot, T, r)
        self.assertAlmostEqual(fwd, spot * math.exp((r - q) * T), delta=0.6)

    def test_walls_and_buildup(self):
        rows = chain_rows(25000.0)
        walls = om.oi_walls(rows, 25000.0)
        self.assertTrue(all(w["strike"] >= 25000 * 0.995 for w in walls["resistance"]))
        self.assertTrue(all(w["strike"] <= 25000 * 1.005 for w in walls["support"]))
        self.assertAlmostEqual(walls["resistance"][0]["strike"], 25300, delta=50)
        b = om.oi_buildup(rows, 25000.0, 50)
        self.assertIn(b["bias"], ("BULLISH", "BEARISH", "NEUTRAL"))
        self.assertGreater(b["put_writing"], 0)

    def test_gamma_exposure_has_flip(self):
        rows = chain_rows(25000.0)
        g = om.gamma_exposure(rows, 25000.0, 7 / 365, 0.06, 0.012, 65.0, 15.0)
        self.assertIsNotNone(g["flip"])
        self.assertTrue(24000 < g["flip"] < 26000)
        self.assertTrue(math.isfinite(g["total_cr"]))

    def test_straddle_expected_move(self):
        em = om.straddle_expected_move(400.0)
        self.assertAlmostEqual(em["one_sigma"], 400 * math.sqrt(math.pi / 2))

    def test_leg_price_mid_vs_ltp(self):
        self.assertEqual(om.leg_price({"bid": 10, "ask": 11, "ltp": 12}), 10.5)
        self.assertEqual(om.leg_price({"bid": 0, "ask": 11, "ltp": 12}), 12)


if __name__ == "__main__":
    unittest.main()
