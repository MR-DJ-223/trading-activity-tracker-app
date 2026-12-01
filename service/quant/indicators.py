"""Technical indicators in pure numpy/pandas (no TA-Lib). All are causal (no look-ahead).

EMA / Wilder RMA are seeded with an SMA of the first N values - the convention used by
TradingView, Zerodha Kite and most charting platforms - so values match what traders see.
"""
import math
from typing import Dict, Optional, Tuple

import numpy as np
import pandas as pd
from numpy.lib.stride_tricks import sliding_window_view

from service.quant.core import has_reliable_volume, session_date


def _seeded_ewm(values: np.ndarray, alpha: float, n: int) -> np.ndarray:
    vals = np.asarray(values, dtype=float)
    out = np.full(len(vals), np.nan)
    finite_idx = np.flatnonzero(np.isfinite(vals))
    if len(finite_idx) == 0:
        return out
    start = int(finite_idx[0])
    seed_end = start + n - 1
    if seed_end >= len(vals):
        return out
    seed = vals[start:seed_end + 1]
    if not np.all(np.isfinite(seed)):
        seed = seed[np.isfinite(seed)]
        if len(seed) == 0:
            return out
    prev = float(np.mean(seed))
    out[seed_end] = prev
    a = float(alpha)
    for i in range(seed_end + 1, len(vals)):
        v = vals[i]
        if math.isfinite(v):
            prev = a * v + (1.0 - a) * prev
        out[i] = prev
    return out


def sma(s: pd.Series, n: int) -> pd.Series:
    return s.rolling(n, min_periods=n).mean()


def ema(s: pd.Series, n: int) -> pd.Series:
    return pd.Series(_seeded_ewm(s.to_numpy(dtype=float), 2.0 / (n + 1.0), n), index=s.index)


def rma(s: pd.Series, n: int) -> pd.Series:
    """Wilder's smoothing (EMA with alpha = 1/n)."""
    return pd.Series(_seeded_ewm(s.to_numpy(dtype=float), 1.0 / n, n), index=s.index)


def true_range(df: pd.DataFrame) -> pd.Series:
    prev_close = df["close"].shift(1)
    tr = pd.concat([df["high"] - df["low"], (df["high"] - prev_close).abs(), (df["low"] - prev_close).abs()], axis=1).max(axis=1)
    tr.iloc[0] = df["high"].iloc[0] - df["low"].iloc[0] if len(df) else np.nan
    return tr


def atr(df: pd.DataFrame, n: int = 14) -> pd.Series:
    return rma(true_range(df), n)


def rsi(close: pd.Series, n: int = 14) -> pd.Series:
    delta = close.diff()
    gain = delta.clip(lower=0.0)
    loss = (-delta).clip(lower=0.0)
    avg_gain = rma(gain.iloc[1:], n).reindex(close.index)
    avg_loss = rma(loss.iloc[1:], n).reindex(close.index)
    ag = avg_gain.to_numpy(dtype=float)
    al = avg_loss.to_numpy(dtype=float)
    out = np.full(len(close), np.nan)
    valid = np.isfinite(ag) & np.isfinite(al)
    both_zero = valid & (al <= 1e-12) & (ag <= 1e-12)
    no_loss = valid & (al <= 1e-12) & (ag > 1e-12)
    normal = valid & (al > 1e-12)
    out[normal] = 100.0 - 100.0 / (1.0 + ag[normal] / al[normal])
    out[no_loss] = 100.0
    out[both_zero] = 50.0
    return pd.Series(out, index=close.index)


def macd(close: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9) -> Tuple[pd.Series, pd.Series, pd.Series]:
    line = ema(close, fast) - ema(close, slow)
    sig = ema(line, signal)
    return line, sig, line - sig


def bollinger(close: pd.Series, n: int = 20, k: float = 2.0) -> Dict[str, pd.Series]:
    mid = sma(close, n)
    sd = close.rolling(n, min_periods=n).std(ddof=0)
    upper, lower = mid + k * sd, mid - k * sd
    width = upper - lower
    bw = width / mid.replace(0.0, np.nan)
    pctb = (close - lower) / width.replace(0.0, np.nan)
    return {"mid": mid, "upper": upper, "lower": lower, "bandwidth": bw, "pctb": pctb, "sd": sd}


def keltner(df: pd.DataFrame, n: int = 20, mult: float = 1.5, atr_n: int = 20) -> Dict[str, pd.Series]:
    mid = ema(df["close"], n)
    rng = atr(df, atr_n)
    return {"mid": mid, "upper": mid + mult * rng, "lower": mid - mult * rng}


def rolling_linreg(y: pd.Series, n: int) -> Dict[str, pd.Series]:
    """OLS of y on x=0..n-1 over each trailing window: slope, fitted end value, R^2."""
    vals = y.to_numpy(dtype=float)
    slope = np.full(len(vals), np.nan)
    end = np.full(len(vals), np.nan)
    r2 = np.full(len(vals), np.nan)
    if len(vals) >= n >= 3:
        w = sliding_window_view(vals, n)
        x = np.arange(n, dtype=float)
        xm = (n - 1) / 2.0
        xc = x - xm
        sxx = float(np.sum(xc ** 2))
        ym = w.mean(axis=1)
        b1 = (w - ym[:, None]) @ xc / sxx
        b0 = ym - b1 * xm
        fitted = b0[:, None] + b1[:, None] * x[None, :]
        ss_res = np.sum((w - fitted) ** 2, axis=1)
        ss_tot = np.sum((w - ym[:, None]) ** 2, axis=1)
        with np.errstate(divide="ignore", invalid="ignore"):
            rr = np.where(ss_tot > 1e-12, 1.0 - ss_res / ss_tot, 0.0)
        slope[n - 1:] = b1
        end[n - 1:] = b0 + b1 * (n - 1)
        r2[n - 1:] = np.clip(rr, 0.0, 1.0)
    return {"slope": pd.Series(slope, index=y.index), "end": pd.Series(end, index=y.index), "r2": pd.Series(r2, index=y.index)}


def zscore(s: pd.Series, n: int) -> pd.Series:
    mu = s.rolling(n, min_periods=n).mean()
    sd = s.rolling(n, min_periods=n).std(ddof=0)
    z = (s - mu) / sd.where(sd > 1e-12)
    return z.fillna(0.0).where(mu.notna())


def adx(df: pd.DataFrame, n: int = 14) -> Dict[str, pd.Series]:
    up = df["high"].diff()
    down = -df["low"].diff()
    plus_dm = pd.Series(np.where((up > down) & (up > 0), up, 0.0), index=df.index)
    minus_dm = pd.Series(np.where((down > up) & (down > 0), down, 0.0), index=df.index)
    tr = true_range(df)
    atr_n = rma(tr.iloc[1:], n).reindex(df.index)
    pdm = rma(plus_dm.iloc[1:], n).reindex(df.index)
    mdm = rma(minus_dm.iloc[1:], n).reindex(df.index)
    pdi = 100.0 * pdm / atr_n.where(atr_n > 1e-12)
    mdi = 100.0 * mdm / atr_n.where(atr_n > 1e-12)
    denom = (pdi + mdi)
    dx = 100.0 * (pdi - mdi).abs() / denom.where(denom > 1e-12)
    adx_line = rma(dx.fillna(0.0).where(dx.notna()), n)
    return {"adx": adx_line, "pdi": pdi, "mdi": mdi}


def session_vwap(df: pd.DataFrame, use_volume: Optional[bool] = None) -> Dict[str, object]:
    """Session-anchored VWAP (resets each IST day). Falls back to typical-price TWAP when the
    feed has no usable volume (cash indices). sigma = expanding std of (close - VWAP) per session."""
    if use_volume is None:
        use_volume = has_reliable_volume(df)
    tp = (df["high"] + df["low"] + df["close"]) / 3.0
    w = df["volume"].astype(float) if use_volume else pd.Series(1.0, index=df.index)
    dates = session_date(df)
    cum_w = w.groupby(dates).cumsum()
    cum_tpw = (tp * w).groupby(dates).cumsum()
    vwap = cum_tpw / cum_w.where(cum_w > 0)
    dev = df["close"] - vwap
    sigma = dev.groupby(dates).transform(lambda x: x.expanding(min_periods=3).std(ddof=0))
    return {"vwap": vwap, "sigma": sigma.fillna(0.0), "method": "VWAP" if use_volume else "TWAP"}


def anchored_vwap(df: pd.DataFrame, anchor_pos: int, use_volume: Optional[bool] = None) -> pd.Series:
    if use_volume is None:
        use_volume = has_reliable_volume(df)
    tp = (df["high"] + df["low"] + df["close"]) / 3.0
    w = df["volume"].astype(float) if use_volume else pd.Series(1.0, index=df.index)
    out = pd.Series(np.nan, index=df.index)
    if 0 <= anchor_pos < len(df):
        seg_w = w.iloc[anchor_pos:].cumsum()
        seg = (tp.iloc[anchor_pos:] * w.iloc[anchor_pos:]).cumsum() / seg_w.where(seg_w > 0)
        out.iloc[anchor_pos:] = seg.to_numpy()
    return out


def supertrend(df: pd.DataFrame, n: int = 10, mult: float = 3.0) -> Dict[str, pd.Series]:
    a = atr(df, n).to_numpy(dtype=float)
    hl2 = ((df["high"] + df["low"]) / 2.0).to_numpy(dtype=float)
    close = df["close"].to_numpy(dtype=float)
    upper = hl2 + mult * a
    lower = hl2 - mult * a
    st = np.full(len(df), np.nan)
    direction = np.zeros(len(df))
    fu, fl = np.nan, np.nan
    for i in range(len(df)):
        if not math.isfinite(a[i]):
            continue
        fu = upper[i] if (not math.isfinite(fu) or upper[i] < fu or close[i - 1] > fu) else fu
        fl = lower[i] if (not math.isfinite(fl) or lower[i] > fl or close[i - 1] < fl) else fl
        prev_dir = direction[i - 1] if i > 0 else 1
        if prev_dir <= 0:
            direction[i] = 1 if close[i] > fu else -1
        else:
            direction[i] = -1 if close[i] < fl else 1
        st[i] = fl if direction[i] > 0 else fu
    return {"line": pd.Series(st, index=df.index), "direction": pd.Series(direction, index=df.index)}


def efficiency_ratio(close: pd.Series, n: int = 10) -> pd.Series:
    change = (close - close.shift(n)).abs()
    vol = close.diff().abs().rolling(n, min_periods=n).sum()
    return (change / vol.where(vol > 1e-12)).fillna(0.0).where(vol.notna())


def squeeze(df: pd.DataFrame, n: int = 20, bb_k: float = 2.0, kc_mult: float = 1.5) -> Dict[str, pd.Series]:
    """TTM-style squeeze: Bollinger inside Keltner = compression; momentum = linreg of detrended price."""
    bb = bollinger(df["close"], n, bb_k)
    kc = keltner(df, n, kc_mult, n)
    on = (bb["upper"] < kc["upper"]) & (bb["lower"] > kc["lower"])
    hh = df["high"].rolling(n, min_periods=n).max()
    ll = df["low"].rolling(n, min_periods=n).min()
    basis = ((hh + ll) / 2.0 + sma(df["close"], n)) / 2.0
    mom = rolling_linreg((df["close"] - basis).fillna(0.0), n)["end"].where(basis.notna())
    return {"on": on.fillna(False), "momentum": mom}
