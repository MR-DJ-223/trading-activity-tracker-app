"""Offline regression tests for the quant math fixes and optional IV-regime / risk-sizing helpers."""
import math
import unittest

import numpy as np
import pandas as pd

from service.quant import risk_and_iv, stats_models, volatility as vol


class TestQuantFixesAndRisk(unittest.TestCase):
    def test_auc_handles_ties_fairly(self):
        # All identical probabilities must yield AUC = 0.50 (not 0.0 from argsort tie bias)
        p = np.full(20, 0.5)
        y = np.array([1] * 10 + [0] * 10, dtype=float)
        self.assertAlmostEqual(stats_models.auc_score(p, y), 0.5, places=6)

    def test_classification_pvalue_tests_against_base_rate(self):
        # 55% up base rate; predicting all 1s gives 55% accuracy -> p-value must NOT look significant
        y = np.array([1] * 55 + [0] * 45, dtype=float)
        p = np.full(100, 0.6)
        m = stats_models.classification_metrics(p, y)
        self.assertGreater(m["p_value"], 0.4)

    def test_walk_forward_ridge_in_fold_winsor_no_lookahead(self):
        rng = np.random.default_rng(42)
        X = rng.normal(size=(350, 3))
        y = 0.5 * X[:, 0] - 0.3 * X[:, 1] + rng.normal(scale=0.2, size=350)
        r1 = stats_models.walk_forward_ridge(X, y, min_train=250, refit_every=20, winsor_mad=6.0)
        # Corrupt the final 10 future rows with huge outliers; earlier OOS preds must be bit-identical
        X2, y2 = X.copy(), y.copy()
        X2[-10:] = 1e6
        y2[-10:] = 1e6
        r2 = stats_models.walk_forward_ridge(X2, y2, min_train=250, refit_every=20, winsor_mad=6.0)
        np.testing.assert_allclose(r1["pred"][250:320], r2["pred"][250:320], rtol=1e-12, atol=1e-12)

    def test_ewma_vol_scales_horizon(self):
        r = pd.Series(np.random.default_rng(1).normal(0, 0.01, size=50))
        e1 = vol.ewma_vol(r, horizon=1)
        e5 = vol.ewma_vol(r, horizon=5)
        self.assertAlmostEqual(e5["sigma_horizon_pct"], e1["sigma_next_pct"] * math.sqrt(5), places=6)

    def test_iv_regime_and_skew(self):
        vix_df = pd.DataFrame({"close": np.linspace(10.0, 20.0, 100)})
        low = risk_and_iv.vix_iv_regime(11.0, vix_df)
        high = risk_and_iv.vix_iv_regime(19.5, vix_df)
        self.assertEqual(low["posture"], "LOW_IV")
        self.assertEqual(high["posture"], "HIGH_IV")
        greeks = [
            {"strike": 23800, "pe": {"delta": -0.24, "iv": 16.5}, "ce": {"delta": 0.76, "iv": 14.0}},
            {"strike": 24400, "pe": {"delta": -0.75, "iv": 15.0}, "ce": {"delta": 0.26, "iv": 12.5}},
        ]
        sk = risk_and_iv.option_skew_25d(greeks)
        self.assertTrue(sk["available"])
        self.assertAlmostEqual(sk["skew_pts"], 4.0, places=2)

    def test_position_sizing_and_daily_kill_switch(self):
        ok = risk_and_iv.position_sizing(500000, 1.0, 150.0, 120.0, 65, daily_pnl=0.0, daily_max_loss_pct=2.0)
        # Risk budget = 5000; risk/lot = 30 * 65 = 1950 -> floor(5000/1950) = 2 lots
        self.assertEqual(ok["recommended_lots"], 2)
        self.assertFalse(ok["daily_limit_hit"])
        stopped = risk_and_iv.position_sizing(500000, 1.0, 150.0, 120.0, 65, daily_pnl=-10500.0, daily_max_loss_pct=2.0)
        self.assertTrue(stopped["daily_limit_hit"])
        self.assertEqual(stopped["recommended_lots"], 0)


if __name__ == "__main__":
    unittest.main()
