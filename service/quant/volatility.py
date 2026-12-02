"""Volatility estimation: close-to-close, Parkinson, Garman-Klass, Rogers-Satchell, Yang-Zhang,
GARCH(1,1) by maximum likelihood (EWMA fallback), and VIX-implied expected moves."""
import math
from typing import Dict, Optional

import numpy as np
import pandas as pd
from scipy.optimize import minimize
from scipy.signal import lfilter

from service.quant.core import finite

ANN = 252.0


def log_returns(close: pd.Series) -> pd.Series:
    c = close.astype(float)
    return np.log(c / c.shift(1)).dropna()


def close_to_close_vol(close: pd.Series, n: int = 20) -> Optional[float]:
    r = log_returns(close).tail(n)
    return float(r.std(ddof=1) * math.sqrt(ANN)) if len(r) >= 5 else None


def parkinson_vol(df: pd.DataFrame, n: int = 20) -> Optional[float]:
    d = df.tail(n)
    if len(d) < 5:
        return None
    hl = np.log(d["high"] / d["low"]) ** 2
    return float(math.sqrt(hl.mean() / (4.0 * math.log(2.0))) * math.sqrt(ANN))


def garman_klass_vol(df: pd.DataFrame, n: int = 20) -> Optional[float]:
    d = df.tail(n)
    if len(d) < 5:
        return None
    term = 0.5 * np.log(d["high"] / d["low"]) ** 2 - (2 * math.log(2) - 1) * np.log(d["close"] / d["open"]) ** 2
    return float(math.sqrt(max(term.mean(), 0.0)) * math.sqrt(ANN))


def rogers_satchell_vol(df: pd.DataFrame, n: int = 20) -> Optional[float]:
    d = df.tail(n)
    if len(d) < 5:
        return None
    term = np.log(d["high"] / d["close"]) * np.log(d["high"] / d["open"]) + np.log(d["low"] / d["close"]) * np.log(d["low"] / d["open"])
    return float(math.sqrt(max(term.mean(), 0.0)) * math.sqrt(ANN))


def yang_zhang_vol(df: pd.DataFrame, n: int = 20) -> Optional[float]:
    """Drift-independent, handles opening jumps: s^2 = s_o^2 + k s_c^2 + (1-k) s_rs^2."""
    d = df.tail(n + 1)
    if len(d) < 6:
        return None
    o = np.log(d["open"] / d["close"].shift(1)).dropna()
    c = np.log(d["close"] / d["open"]).iloc[1:]
    rs = (np.log(d["high"] / d["close"]) * np.log(d["high"] / d["open"]) + np.log(d["low"] / d["close"]) * np.log(d["low"] / d["open"])).iloc[1:]
    m = len(o)
    k = 0.34 / (1.34 + (m + 1) / max(m - 1, 1))
    var = o.var(ddof=1) + k * c.var(ddof=1) + (1 - k) * rs.mean()
    return float(math.sqrt(max(var, 0.0)) * math.sqrt(ANN))


def realized_intraday_vol(df_intraday: pd.DataFrame, bars_per_day: Optional[int] = None) -> Optional[float]:
    """Annualised vol from intraday log returns within sessions (overnight gaps excluded)."""
    if df_intraday is None or len(df_intraday) < 20:
        return None
    dates = df_intraday["timestamp"].dt.date
    same_day = dates == dates.shift(1)
    r = np.log(df_intraday["close"] / df_intraday["close"].shift(1))
    r = r[same_day].dropna()
    if len(r) < 10:
        return None
    if bars_per_day is None:
        dt_min = df_intraday["timestamp"].diff()[same_day].dt.total_seconds().dropna() / 60.0
        dt_min = dt_min[(dt_min >= 0.5) & (dt_min <= 120.0)]
        step_min = float(dt_min.median()) if len(dt_min) else 5.0
        bars_per_day = max(1, int(round(375.0 / step_min)))
    return float(r.std(ddof=1) * math.sqrt(bars_per_day * ANN))


def _garch_variance(params, r2, var0):
    omega, alpha, beta = params
    x = omega + alpha * np.concatenate(([var0], r2[:-1]))
    h = lfilter([1.0], [1.0, -beta], x, zi=[beta * var0])[0]
    return np.maximum(h, 1e-12)


def _garch_nll(params, r, r2, var0):
    omega, alpha, beta = params
    if omega <= 0 or alpha < 0 or beta < 0 or alpha + beta >= 0.9995:
        return 1e12
    h = _garch_variance(params, r2, var0)
    return float(0.5 * np.sum(np.log(2 * np.pi) + np.log(h) + r2 / h))


def garch11(returns: pd.Series, horizon: int = 1) -> Dict[str, object]:
    """Gaussian GARCH(1,1) on percent log-returns. Returns next-period sigma (in %), persistence,
    annualised vol and long-run vol. Falls back to RiskMetrics EWMA (lambda=0.94) if MLE fails."""
    r = np.asarray(returns, dtype=float)
    r = r[np.isfinite(r)] * 100.0
    if len(r) < 120:
        return ewma_vol(returns, horizon=horizon)
    r = r - r.mean()
    r2 = r * r
    var0 = float(np.var(r))
    best = None
    for a0, b0 in ((0.05, 0.90), (0.08, 0.88), (0.10, 0.80), (0.03, 0.95)):
        x0 = [var0 * (1 - a0 - b0), a0, b0]
        try:
            res = minimize(_garch_nll, x0, args=(r, r2, var0), method="L-BFGS-B",
                           bounds=[(1e-8, 10 * var0), (0.0, 0.5), (0.0, 0.9995)])
        except Exception:
            continue
        if res.success and np.isfinite(res.fun) and (best is None or res.fun < best.fun):
            best = res
    if best is None or best.x[1] + best.x[2] >= 0.9995:
        return ewma_vol(returns, horizon=horizon)
    omega, alpha, beta = (float(v) for v in best.x)
    h = _garch_variance(best.x, r2, var0)
    h_next = omega + alpha * r2[-1] + beta * h[-1]
    pers = alpha + beta
    lr_var = omega / (1 - pers)
    path = [lr_var + pers ** (k - 1) * (h_next - lr_var) for k in range(1, max(1, horizon) + 1)]
    sigma_next = math.sqrt(h_next)
    return {"model": "GARCH(1,1)", "omega": omega, "alpha": alpha, "beta": beta, "persistence": pers,
            "sigma_next_pct": sigma_next, "sigma_horizon_pct": math.sqrt(sum(path)),
            "ann_vol_pct": sigma_next * math.sqrt(ANN), "long_run_ann_vol_pct": math.sqrt(lr_var * ANN),
            "half_life_days": math.log(0.5) / math.log(pers) if 0 < pers < 1 else None,
            "loglik": float(-best.fun), "n": int(len(r))}


def ewma_vol(returns: pd.Series, lam: float = 0.94, horizon: int = 1) -> Dict[str, object]:
    r = np.asarray(returns, dtype=float)
    r = r[np.isfinite(r)] * 100.0
    if len(r) < 5:
        return {"model": "none", "sigma_next_pct": None, "ann_vol_pct": None}
    var = float(np.var(r[:20])) if len(r) >= 20 else float(np.var(r))
    for x in r:
        var = lam * var + (1 - lam) * x * x
    s = math.sqrt(var)
    h = max(1, int(horizon or 1))
    return {"model": "EWMA(0.94)", "sigma_next_pct": s, "sigma_horizon_pct": s * math.sqrt(h), "ann_vol_pct": s * math.sqrt(ANN),
            "persistence": lam, "long_run_ann_vol_pct": None, "n": int(len(r))}


def vix_implied_move(spot: float, vix: float, days: float = 1.0, basis: float = ANN) -> Optional[float]:
    """1-sigma move in points: Spot x VIX/100 x sqrt(days/252)."""
    spot, vix = finite(spot, 0.0), finite(vix, 0.0)
    if spot <= 0 or vix <= 0:
        return None
    return spot * vix / 100.0 * math.sqrt(days / basis)
