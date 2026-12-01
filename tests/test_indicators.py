import unittest

import numpy as np
import pandas as pd

from tests.helpers import intraday_frame
from service.quant import indicators as ind
from service.quant.core import has_reliable_volume, normalize_ohlcv, safe_div


class TestCore(unittest.TestCase):
    def test_safe_div(self):
        self.assertEqual(safe_div(1, 0), 0.0)
        self.assertEqual(safe_div(1, None, 7.0), 7.0)
        self.assertEqual(safe_div(1, float("nan"), 1.0), 1.0)
        self.assertEqual(safe_div(6, 3), 2.0)

    def test_normalize_schema_sort_dedupe(self):
        df = intraday_frame(sessions=1, bars=10)
        shuffled = pd.concat([df.iloc[::-1], df.iloc[[0]]]).rename(columns=str.upper)
        shuffled.loc[shuffled.index[1], "CLOSE"] = np.nan
        out = normalize_ohlcv(shuffled)
        self.assertEqual(list(out.columns), ["timestamp", "open", "high", "low", "close", "volume"])
        self.assertTrue(out["timestamp"].is_monotonic_increasing)
        self.assertEqual(len(out), 9)
        self.assertTrue((out["high"] >= out[["open", "close"]].max(axis=1)).all())
        self.assertEqual(str(out["timestamp"].dt.tz), "IST")

    def test_volume_reliability(self):
        self.assertTrue(has_reliable_volume(normalize_ohlcv(intraday_frame(1, volume=True))))
        self.assertFalse(has_reliable_volume(normalize_ohlcv(intraday_frame(1, volume=False))))


class TestIndicators(unittest.TestCase):
    def test_ema_seeded_with_sma(self):
        s = pd.Series(np.arange(1.0, 11.0))
        e = ind.ema(s, 3)
        self.assertTrue(np.isnan(e.iloc[1]))
        self.assertAlmostEqual(e.iloc[2], 2.0)
        expected = 2.0
        for v in range(4, 11):
            expected = 0.5 * v + 0.5 * expected
        self.assertAlmostEqual(e.iloc[-1], expected)

    def test_rma_is_wilder(self):
        s = pd.Series([10.0] * 14 + [24.0])
        r = ind.rma(s, 14)
        self.assertAlmostEqual(r.iloc[13], 10.0)
        self.assertAlmostEqual(r.iloc[14], 10.0 + (24.0 - 10.0) / 14)

    def test_rsi_extremes_and_bounds(self):
        up = pd.Series(np.arange(100.0, 160.0))
        self.assertAlmostEqual(ind.rsi(up).iloc[-1], 100.0)
        flat = pd.Series([100.0] * 40)
        self.assertAlmostEqual(ind.rsi(flat).iloc[-1], 50.0)
        down = pd.Series(np.arange(160.0, 100.0, -1.0))
        self.assertAlmostEqual(ind.rsi(down).iloc[-1], 0.0)
        rnd = pd.Series(100 + np.cumsum(np.random.default_rng(0).normal(0, 1, 300)))
        r = ind.rsi(rnd).dropna()
        self.assertTrue(((r >= 0) & (r <= 100)).all())

    def test_atr_constant_range(self):
        n = 40
        df = pd.DataFrame({"open": [100.0] * n, "high": [105.0] * n, "low": [95.0] * n, "close": [100.0] * n})
        self.assertAlmostEqual(ind.atr(df, 14).iloc[-1], 10.0)

    def test_macd_on_linear_trend(self):
        b = 2.0
        s = pd.Series(1000 + b * np.arange(400.0))
        line, sig, hist = ind.macd(s)
        self.assertAlmostEqual(line.iloc[-1], 7.0 * b, places=4)   # EMA lag difference (12.5 - 5.5) * slope
        self.assertAlmostEqual(hist.iloc[-1], 0.0, places=4)

    def test_bollinger_constant_series(self):
        bb = ind.bollinger(pd.Series([50.0] * 30))
        self.assertAlmostEqual(bb["bandwidth"].iloc[-1], 0.0)
        self.assertAlmostEqual(bb["upper"].iloc[-1], bb["lower"].iloc[-1])

    def test_rolling_linreg_exact_line(self):
        y = pd.Series(3.0 + 2.0 * np.arange(50.0))
        lr = ind.rolling_linreg(y, 20)
        self.assertAlmostEqual(lr["slope"].iloc[-1], 2.0)
        self.assertAlmostEqual(lr["r2"].iloc[-1], 1.0)
        self.assertAlmostEqual(lr["end"].iloc[-1], y.iloc[-1])
        self.assertTrue(np.isnan(lr["slope"].iloc[18]))

    def test_adx_range(self):
        df = normalize_ohlcv(intraday_frame(3, seed=9))
        dx = ind.adx(df, 14)
        a = dx["adx"].dropna()
        self.assertTrue(len(a) > 100)
        self.assertTrue(((a >= 0) & (a <= 100)).all())
        self.assertTrue((dx["pdi"].dropna() >= 0).all())

    def test_strong_uptrend_adx_bullish(self):
        n = 120
        base = 100 + np.arange(n) * 1.0
        df = pd.DataFrame({"open": base, "high": base + 0.8, "low": base - 0.2, "close": base + 0.6})
        dx = ind.adx(df, 14)
        self.assertGreater(dx["adx"].iloc[-1], 40)
        self.assertGreater(dx["pdi"].iloc[-1], dx["mdi"].iloc[-1])

    def test_vwap_twap_fallback_and_reset(self):
        df = normalize_ohlcv(intraday_frame(2, volume=False))
        vw = ind.session_vwap(df)
        self.assertEqual(vw["method"], "TWAP")
        self.assertFalse(vw["vwap"].isna().any())
        dates = df["timestamp"].dt.date
        first = df[dates != dates.shift(1)].index
        tp = (df["high"] + df["low"] + df["close"]) / 3
        for i in first:
            self.assertAlmostEqual(vw["vwap"].iloc[i], tp.iloc[i])
        vv = ind.session_vwap(normalize_ohlcv(intraday_frame(2, volume=True)))
        self.assertEqual(vv["method"], "VWAP")

    def test_zscore_constant_is_zero(self):
        z = ind.zscore(pd.Series([1.0] * 30), 20)
        self.assertTrue((z.dropna() == 0.0).all())

    def test_supertrend_and_squeeze_shapes(self):
        df = normalize_ohlcv(intraday_frame(3, seed=11))
        st = ind.supertrend(df)
        self.assertEqual(len(st["line"]), len(df))
        self.assertTrue(set(np.unique(st["direction"].iloc[20:])) <= {-1.0, 1.0})
        sq = ind.squeeze(df)
        self.assertEqual(sq["on"].dtype, bool)


if __name__ == "__main__":
    unittest.main()
