import unittest

import numpy as np

from service.quant import stats_models as sm


class TestStatsModels(unittest.TestCase):
    def setUp(self):
        self.rng = np.random.default_rng(0)
        self.X = self.rng.normal(0, 1, (800, 3))

    def test_ridge_recovers_coefficients(self):
        y = 0.5 + self.X @ np.array([1.5, -2.0, 0.0]) + self.rng.normal(0, 0.1, 800)
        m = sm.ridge_fit(self.X, y, lam=0.01)
        pred = sm.ridge_predict(m, self.X)
        self.assertGreater(np.corrcoef(pred, y)[0, 1], 0.99)
        self.assertAlmostEqual(m["intercept"], y.mean())

    def test_walk_forward_has_no_lookahead(self):
        y = self.X[:, 0] * 0.01 + self.rng.normal(0, 0.005, 800)
        wf = sm.walk_forward_ridge(self.X, y, min_train=250, refit_every=21)
        self.assertTrue(np.isnan(wf["pred"][:250]).all())
        self.assertTrue(np.isfinite(wf["pred"][250:]).all())
        met = sm.regression_metrics(wf["pred"], y, wf["sigma"])
        self.assertGreater(met["r2_oos"], 0.5)
        self.assertGreater(met["hit_rate"], 0.75)
        self.assertLess(met["brier"], 0.2)

    def test_logistic_and_metrics(self):
        logits = self.X @ np.array([2.0, -1.0, 0.0])
        y = (logits + self.rng.logistic(0, 1, 800) > 0).astype(float)
        wf = sm.walk_forward_logistic(self.X, y, min_train=250)
        met = sm.classification_metrics(wf["prob"], y)
        self.assertGreater(met["accuracy"], 0.70)
        self.assertGreater(met["auc"], 0.80)
        self.assertLess(met["p_value"], 0.001)
        self.assertLess(met["brier"], 0.2)

    def test_metric_edges(self):
        self.assertEqual(sm.auc_score(np.array([0.9, 0.8, 0.1]), np.array([1, 1, 0])), 1.0)
        perfect = sm.classification_metrics(np.array([1.0, 0.0] * 20), np.array([1.0, 0.0] * 20))
        self.assertEqual(perfect["accuracy"], 1.0)
        self.assertEqual(perfect["brier"], 0.0)
        self.assertIsNone(sm.classification_metrics(np.array([0.5]), np.array([1.0]))["accuracy"])


if __name__ == "__main__":
    unittest.main()
