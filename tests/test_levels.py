import unittest
from datetime import date

import numpy as np
import pandas as pd

from tests.helpers import daily_frame
from service.quant import levels as lv


class TestPivots(unittest.TestCase):
    def test_classic(self):
        p = lv.classic_pivots(110, 90, 100)
        self.assertEqual(p, {"PP": 100, "R1": 110, "S1": 90, "R2": 120, "S2": 80, "R3": 130, "S3": 70})

    def test_fibonacci(self):
        p = lv.fibonacci_pivots(110, 90, 100)
        self.assertAlmostEqual(p["R1"], 107.64)
        self.assertAlmostEqual(p["S2"], 87.64)
        self.assertAlmostEqual(p["R3"], 120.0)

    def test_camarilla_spec_formula(self):
        p = lv.camarilla_pivots(110, 90, 100)
        self.assertAlmostEqual(p["H3"], 100 + 20 * 1.1 / 4)
        self.assertAlmostEqual(p["L3"], 100 - 20 * 1.1 / 4)
        self.assertAlmostEqual(p["H4"], 111.0)
        self.assertAlmostEqual(p["L1"], 100 - 20 * 1.1 / 12)

    def test_woodie_demark_cpr(self):
        self.assertAlmostEqual(lv.woodie_pivots(110, 90, 100)["PP"], 100.0)
        d = lv.demark_pivots(95, 110, 90, 100)          # close > open -> X = 2H + L + C
        self.assertAlmostEqual(d["PP"], 102.5)
        self.assertAlmostEqual(d["R1"], 115.0)
        self.assertAlmostEqual(d["S1"], 95.0)
        cpr = lv.central_pivot_range(110, 90, 105)
        self.assertAlmostEqual(cpr["pivot"], 305 / 3)
        self.assertAlmostEqual(cpr["bc"], 100.0)
        self.assertAlmostEqual(cpr["tc"], 2 * 305 / 3 - 100)
        self.assertGreaterEqual(cpr["tc"], cpr["bc"])

    def test_previous_week_is_last_completed(self):
        d = daily_frame(30, end=date(2026, 11, 27))
        wk = lv.previous_period_ohlc(d, "W", date(2026, 11, 25))
        self.assertEqual(wk["from"], "2026-11-16")
        self.assertEqual(wk["to"], "2026-11-20")
        rows = d[(d["date"] >= date(2026, 11, 16)) & (d["date"] <= date(2026, 11, 20))]
        self.assertAlmostEqual(wk["high"], rows["high"].max())
        self.assertAlmostEqual(wk["close"], rows["close"].iloc[-1])


class TestProfilesAndClusters(unittest.TestCase):
    def test_volume_profile_poc_and_value_area(self):
        rng = np.random.default_rng(0)
        mids = np.concatenate([rng.normal(100, 0.5, 300), rng.normal(110, 3, 100)])
        df = pd.DataFrame({"open": mids, "close": mids + 0.1, "high": mids + 0.3, "low": mids - 0.3,
                           "volume": np.concatenate([np.full(300, 50.0), np.full(100, 5.0)])})
        prof = lv.volume_profile(df, bins=80)
        self.assertEqual(prof["kind"], "volume")
        self.assertAlmostEqual(prof["poc"], 100.0, delta=0.8)
        self.assertLessEqual(prof["val"], prof["poc"])
        self.assertGreaterEqual(prof["vah"], prof["poc"])
        inside = sum(b["weight"] for b in prof["bins"] if prof["val"] <= b["price"] <= prof["vah"])
        self.assertGreaterEqual(inside, 0.69)
        tpo = lv.volume_profile(df.assign(volume=0.0), bins=80)
        self.assertEqual(tpo["kind"], "tpo")

    def test_kde_finds_two_clusters(self):
        rng = np.random.default_rng(1)
        prices = np.concatenate([rng.normal(100, 0.4, 12), rng.normal(120, 0.4, 12)])
        found = sorted(l["price"] for l in lv.kde_levels(prices, None, atr_value=1.0)[:2])
        self.assertAlmostEqual(found[0], 100, delta=1.0)
        self.assertAlmostEqual(found[1], 120, delta=1.0)

    def test_swing_points(self):
        hi = [1, 2, 3, 10, 3, 2, 1, 2, 3, 4, 5]
        df = pd.DataFrame({"high": hi, "low": [h - 1 for h in hi]})
        sw = lv.swing_points(df, 3, 3)
        self.assertIn({"pos": 3, "price": 10.0, "kind": "H"}, sw)

    def test_confluence_merges_and_caps_width(self):
        cands = [{"price": p, "label": "L%d" % i, "family": f} for i, (p, f) in
                 enumerate([(100.0, "pivot"), (100.2, "kde"), (100.4, "options"), (150.0, "pivot")])]
        zones = lv.confluence_zones(cands, ltp=125.0, atr_value=4.0)
        self.assertEqual(len(zones), 2)
        self.assertEqual(zones[0]["kind"], "support")
        self.assertEqual(zones[1]["kind"], "resistance")
        self.assertEqual(zones[0]["count"], 3)
        self.assertGreater(zones[0]["strength"], zones[1]["strength"])
        chain = [{"price": 100.0 + i, "label": str(i), "family": "pivot"} for i in range(4)]
        z2 = lv.confluence_zones(chain, ltp=200.0, atr_value=4.0)   # tol = 1 -> max width 2
        self.assertEqual([z["count"] for z in z2], [3, 1])
        for z in zones:
            self.assertTrue(0 <= z["strength"] <= 100)


if __name__ == "__main__":
    unittest.main()
