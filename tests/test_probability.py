import unittest

from service.quant import probability as prob


class TestTouchProbability(unittest.TestCase):
    def test_matches_monte_carlo(self):
        for level in (103.0, 97.0):
            closed = prob.touch_probability(100.0, level, 0.2, 0.1)
            mc = prob.monte_carlo_touch(100.0, level, 0.2, 0.1, n_paths=4000, n_steps=1000, seed=3)
            # discrete monitoring slightly under-counts touches, hence the one-sided tolerance
            self.assertLess(abs(closed - mc), 0.045, (level, closed, mc))
            self.assertGreaterEqual(closed + 0.01, mc)

    def test_edges_and_monotonicity(self):
        self.assertEqual(prob.touch_probability(100, 100, 0.2, 0.1), 1.0)
        self.assertEqual(prob.touch_probability(100, 110, 0.0, 0.1), 0.0)
        self.assertEqual(prob.touch_probability(100, 110, 0.2, 0.0), 0.0)
        p1 = prob.touch_probability(100, 102, 0.15, 0.01)
        p2 = prob.touch_probability(100, 102, 0.15, 0.05)
        p3 = prob.touch_probability(100, 104, 0.15, 0.05)
        self.assertLess(p1, p2)
        self.assertLess(p3, p2)
        self.assertTrue(0 <= p1 <= 1)

    def test_prob_above_and_range(self):
        p = prob.prob_above(100, 100, 0.2, 0.25)
        self.assertLess(p, 0.5)          # lognormal median sits below the spot
        self.assertGreater(p, 0.45)
        lo, hi = prob.lognormal_range(100, 0.2, 0.25)
        self.assertLess(lo, 100)
        self.assertGreater(hi, 100)
        self.assertAlmostEqual(prob.minutes_to_years(375 * 252), 1.0)


if __name__ == "__main__":
    unittest.main()
