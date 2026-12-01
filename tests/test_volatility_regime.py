import math
import unittest

import numpy as np
import pandas as pd

from tests.helpers import daily_frame, intraday_frame
from service.quant import regime, volatility as vol
from service.quant.core import normalize_ohlcv


def simulate_garch(n=3000, omega=0.05, alpha=0.08, beta=0.90, seed=7):
    rng = np.random.default_rng(seed)
    h = omega / (1 - alpha - beta)
    out = np.empty(n)
    for i in range(n):
        out[i] = math.sqrt(h) * rng.standard_normal()
        h = omega + alpha * out[i] ** 2 + beta * h
    return out / 100.0   # percent -> decimal returns


class TestVolatility(unittest.TestCase):
    def test_garch_recovers_parameters(self):
        g = vol.garch11(pd.Series(simulate_garch()))
        self.assertEqual(g["model"], "GARCH(1,1)")
        self.assertAlmostEqual(g["persistence"], 0.98, delta=0.03)
        self.assertAlmostEqual(g["alpha"], 0.08, delta=0.04)
        self.assertGreater(g["sigma_next_pct"], 0)
        self.assertTrue(math.isfinite(g["ann_vol_pct"]))

    def test_short_series_falls_back_to_ewma(self):
        g = vol.garch11(pd.Series(np.random.default_rng(0).normal(0, 0.01, 60)))
        self.assertEqual(g["model"], "EWMA(0.94)")

    def test_range_estimators_positive(self):
        d = daily_frame(200)
        for fn in (vol.parkinson_vol, vol.garman_klass_vol, vol.rogers_satchell_vol, vol.yang_zhang_vol):
            v = fn(d, 20)
            self.assertTrue(v is not None and 0 < v < 2, fn.__name__)
        self.assertGreater(vol.close_to_close_vol(d["close"], 20), 0)
        rv = vol.realized_intraday_vol(normalize_ohlcv(intraday_frame(5, vol=0.0008)))
        self.assertAlmostEqual(rv, 0.0008 * math.sqrt(75 * 252), delta=0.05)

    def test_vix_implied_move(self):
        self.assertAlmostEqual(vol.vix_implied_move(25000, 16, 1), 25000 * 0.16 / math.sqrt(252))
        self.assertIsNone(vol.vix_implied_move(25000, 0))


class TestRegime(unittest.TestCase):
    def test_hurst_random_walk_near_half(self):
        h = regime.hurst_rs(np.random.default_rng(3).normal(0, 1, 4000))
        self.assertTrue(0.38 < h < 0.65, h)

    def test_variance_ratio_iid(self):
        r = np.random.default_rng(4).normal(0, 0.01, 2000)
        vr = regime.variance_ratio(np.cumsum(r), 5)
        self.assertAlmostEqual(vr["vr"], 1.0, delta=0.15)
        self.assertLess(abs(vr["z"]), 3.0)

    def test_kalman_detects_uptrend(self):
        y = 100 + 0.5 * np.arange(300) + np.random.default_rng(5).normal(0, 1.0, 300)
        k = regime.kalman_trend(y)
        self.assertAlmostEqual(k["slope"], 0.5, delta=0.15)
        self.assertGreater(k["prob_up"], 0.95)

    def test_hmm_separates_regimes(self):
        rng = np.random.default_rng(6)
        x = np.concatenate([rng.normal(-0.4, 2.0, 300), rng.normal(0.15, 0.6, 400)])
        h = regime.gaussian_hmm(x)
        self.assertIsNotNone(h)
        means = [s["mean"] for s in h["states"]]
        self.assertEqual(means, sorted(means))
        self.assertNotEqual(h["current"], "Bear")
        self.assertAlmostEqual(sum(s["prob_next"] for s in h["states"]), 1.0, places=6)
        self.assertTrue(0 <= h["p_up_next"] <= 1)


if __name__ == "__main__":
    unittest.main()
