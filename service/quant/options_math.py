"""Options mathematics: Black-Scholes-Merton (continuous dividend yield), Greeks, implied volatility
(Brent root-finding), max pain, PCR, put-call-parity forward, OI walls / build-up and dealer gamma exposure."""
import math
from datetime import date, datetime, time as dtime
from typing import Dict, List, Optional

import numpy as np
from scipy.optimize import brentq
from scipy.stats import norm

from service.quant.core import finite, safe_div
from util.time_util import IST, now_ist, parse_date

YEAR_SECONDS = 365.0 * 86400.0
MIN_T = 1.0 / (365.0 * 24.0 * 60.0)  # one minute


def year_fraction_to_expiry(expiry, now: Optional[datetime] = None) -> float:
    """Calendar time (ACT/365) to 15:30 IST on expiry day, floored at one minute."""
    d = expiry if isinstance(expiry, date) else parse_date(str(expiry))
    if d is None:
        return MIN_T
    exp_dt = datetime.combine(d, dtime(15, 30), tzinfo=IST)
    now = now or now_ist()
    return max(MIN_T, (exp_dt - now).total_seconds() / YEAR_SECONDS)


def _d1_d2(S, K, T, r, q, sigma):
    S, K, T, sigma = (np.asarray(x, dtype=float) for x in (S, K, T, sigma))
    sqrt_t = np.sqrt(np.maximum(T, MIN_T))
    vol = np.maximum(sigma, 1e-6)
    d1 = (np.log(np.maximum(S, 1e-12) / np.maximum(K, 1e-12)) + (r - q + 0.5 * vol ** 2) * T) / (vol * sqrt_t)
    return d1, d1 - vol * sqrt_t, sqrt_t, vol


def bsm_price(S, K, T, r, q, sigma, kind: str):
    d1, d2, _, _ = _d1_d2(S, K, T, r, q, sigma)
    S, K, T = (np.asarray(x, dtype=float) for x in (S, K, T))
    df_q, df_r = np.exp(-q * T), np.exp(-r * T)
    if kind.upper() in ("CE", "C", "CALL"):
        return S * df_q * norm.cdf(d1) - K * df_r * norm.cdf(d2)
    return K * df_r * norm.cdf(-d2) - S * df_q * norm.cdf(-d1)


def bsm_greeks(S: float, K: float, T: float, r: float, q: float, sigma: float, kind: str) -> Dict[str, float]:
    d1, d2, sqrt_t, vol = _d1_d2(S, K, T, r, q, sigma)
    d1, d2, sqrt_t, vol = float(d1), float(d2), float(sqrt_t), float(vol)
    df_q, df_r = math.exp(-q * T), math.exp(-r * T)
    pdf = norm.pdf(d1)
    gamma = df_q * pdf / (S * vol * sqrt_t)
    vega = S * df_q * pdf * sqrt_t / 100.0
    call = kind.upper() in ("CE", "C", "CALL")
    if call:
        delta = df_q * norm.cdf(d1)
        theta = (-S * df_q * pdf * vol / (2 * sqrt_t) - r * K * df_r * norm.cdf(d2) + q * S * df_q * norm.cdf(d1)) / 365.0
        rho = K * T * df_r * norm.cdf(d2) / 100.0
    else:
        delta = -df_q * norm.cdf(-d1)
        theta = (-S * df_q * pdf * vol / (2 * sqrt_t) + r * K * df_r * norm.cdf(-d2) - q * S * df_q * norm.cdf(-d1)) / 365.0
        rho = -K * T * df_r * norm.cdf(-d2) / 100.0
    price = float(bsm_price(S, K, T, r, q, vol, kind))
    return {"price": price, "delta": float(delta), "gamma": float(gamma), "theta": float(theta), "vega": float(vega), "rho": float(rho)}


def implied_vol(price: float, S: float, K: float, T: float, r: float, q: float, kind: str) -> float:
    """Brent's method on [0.01%, 500%]; NaN when the price violates no-arbitrage bounds."""
    price, S, K, T = (finite(x, float("nan")) for x in (price, S, K, T))
    if not all(math.isfinite(x) and x > 0 for x in (price, S, K, T)):
        return float("nan")
    df_q, df_r = math.exp(-q * T), math.exp(-r * T)
    call = kind.upper() in ("CE", "C", "CALL")
    lower = max(0.0, S * df_q - K * df_r) if call else max(0.0, K * df_r - S * df_q)
    upper = S * df_q if call else K * df_r
    if price <= lower + 1e-6 or price >= upper:
        return float("nan")

    def f(sig):
        return float(bsm_price(S, K, T, r, q, sig, kind)) - price
    lo, hi = 1e-4, 5.0
    try:
        f_lo, f_hi = f(lo), f(hi)
        if f_lo * f_hi > 0:
            return float("nan")
        return float(brentq(f, lo, hi, xtol=1e-7, maxiter=200))
    except (ValueError, RuntimeError):
        return float("nan")


def atm_strike(spot: float, step: float) -> float:
    return float(round(spot / step) * step) if step else float(spot)


def leg_price(leg: Optional[dict]) -> float:
    """Mid when a sane two-sided quote exists, else LTP."""
    if not leg:
        return 0.0
    bid, ask, ltp = finite(leg.get("bid"), 0.0), finite(leg.get("ask"), 0.0), finite(leg.get("ltp"), 0.0)
    if bid > 0 and ask > 0 and ask >= bid and (ask - bid) <= max(0.5 * ask, 2.0):
        return (bid + ask) / 2.0
    return ltp


def max_pain(strikes: List[float], ce_oi: List[float], pe_oi: List[float]) -> Optional[float]:
    """Settlement K minimising total intrinsic payout to option holders:
    sum_i max(0, K - S_i) * OI_CE(S_i) + sum_i max(0, S_i - K) * OI_PE(S_i)."""
    k = np.asarray(strikes, dtype=float)
    c = np.nan_to_num(np.asarray(ce_oi, dtype=float))
    p = np.nan_to_num(np.asarray(pe_oi, dtype=float))
    if len(k) == 0 or (c.sum() + p.sum()) <= 0:
        return None
    settle = k[:, None]
    payout = (np.maximum(0.0, settle - k[None, :]) * c[None, :]).sum(axis=1) + \
             (np.maximum(0.0, k[None, :] - settle) * p[None, :]).sum(axis=1)
    return float(k[int(np.argmin(payout))])


def chain_arrays(rows: List[dict]) -> Dict[str, np.ndarray]:
    def col(side, field):
        return np.array([finite((r.get(side) or {}).get(field), 0.0) for r in rows], dtype=float)
    return {"strike": np.array([r["strike"] for r in rows], dtype=float),
            "ce_oi": col("ce", "oi"), "pe_oi": col("pe", "oi"), "ce_chg": col("ce", "oi_chg"), "pe_chg": col("pe", "oi_chg"),
            "ce_vol": col("ce", "volume"), "pe_vol": col("pe", "volume"), "ce_iv": col("ce", "iv"), "pe_iv": col("pe", "iv"),
            "ce_ltp": col("ce", "ltp"), "pe_ltp": col("pe", "ltp"), "ce_px_chg": col("ce", "change"), "pe_px_chg": col("pe", "change")}


def parity_forward(rows: List[dict], spot: float, T: float, r: float, n_strikes: int = 3) -> Optional[float]:
    """Market-implied forward from put-call parity: F = K + e^{rT} (C - P), median of the strikes nearest spot."""
    if not rows or not spot:
        return None
    near = sorted(rows, key=lambda x: abs(x["strike"] - spot))[: max(1, n_strikes)]
    vals = []
    for row in near:
        c, p = leg_price(row.get("ce")), leg_price(row.get("pe"))
        if c > 0 and p > 0:
            vals.append(row["strike"] + math.exp(r * T) * (c - p))
    if not vals:
        return None
    f = float(np.median(vals))
    return f if abs(f / spot - 1.0) < 0.05 else None


def oi_walls(rows: List[dict], spot: float, n: int = 3) -> Dict[str, List[dict]]:
    a = chain_arrays(rows)
    if len(a["strike"]) == 0:
        return {"resistance": [], "support": []}
    res_mask = a["strike"] >= spot * 0.995
    sup_mask = a["strike"] <= spot * 1.005

    def top(mask, oi_key, chg_key):
        idx = np.flatnonzero(mask)
        idx = idx[np.argsort(-a[oi_key][idx])][:n]
        return [{"strike": float(a["strike"][i]), "oi": float(a[oi_key][i]), "oi_chg": float(a[chg_key][i])} for i in idx if a[oi_key][i] > 0]
    return {"resistance": top(res_mask, "ce_oi", "ce_chg"), "support": top(sup_mask, "pe_oi", "pe_chg")}


def oi_buildup(rows: List[dict], spot: float, step: float, window: int = 6) -> dict:
    """Near-ATM writer activity: OI up + premium down = writing; OI down + premium up = short covering."""
    a = chain_arrays(rows)
    if len(a["strike"]) == 0:
        return {"bias": "NEUTRAL", "score": 0.0, "notes": []}
    near = np.abs(a["strike"] - spot) <= window * step
    call_writing = float(np.sum(np.where(near & (a["ce_chg"] > 0) & (a["ce_px_chg"] <= 0), a["ce_chg"], 0.0)))
    put_writing = float(np.sum(np.where(near & (a["pe_chg"] > 0) & (a["pe_px_chg"] <= 0), a["pe_chg"], 0.0)))
    call_cover = float(np.sum(np.where(near & (a["ce_chg"] < 0) & (a["ce_px_chg"] > 0), -a["ce_chg"], 0.0)))
    put_cover = float(np.sum(np.where(near & (a["pe_chg"] < 0) & (a["pe_px_chg"] > 0), -a["pe_chg"], 0.0)))
    bull = put_writing + call_cover
    bear = call_writing + put_cover
    score = safe_div(bull - bear, bull + bear, 0.0)
    notes = []
    if call_cover > call_writing and call_cover > 0:
        notes.append("Call short-covering near ATM (bullish fuel)")
    if put_cover > put_writing and put_cover > 0:
        notes.append("Put short-covering near ATM (bearish fuel)")
    if put_writing > call_writing * 1.3 and put_writing > 0:
        notes.append("Put writers dominant - support being built")
    if call_writing > put_writing * 1.3 and call_writing > 0:
        notes.append("Call writers dominant - resistance being built")
    bias = "BULLISH" if score > 0.2 else ("BEARISH" if score < -0.2 else "NEUTRAL")
    return {"bias": bias, "score": score, "call_writing": call_writing, "put_writing": put_writing,
            "call_covering": call_cover, "put_covering": put_cover, "notes": notes}


def gamma_exposure(rows: List[dict], spot: float, T: float, r: float, q: float, multiplier: float,
                   atm_iv: Optional[float], span: float = 0.06, grid_n: int = 121) -> dict:
    """Dealer gamma exposure in Rs crore per 1% move, market-maker convention (+calls, -puts).
    The zero-crossing of total GEX across hypothetical spots is the 'gamma flip'."""
    a = chain_arrays(rows)
    if len(a["strike"]) == 0 or not spot:
        return {"by_strike": [], "total_cr": None, "flip": None}
    fallback = (atm_iv or 15.0) / 100.0
    civ = np.where(a["ce_iv"] > 0.5, a["ce_iv"] / 100.0, fallback)
    piv = np.where(a["pe_iv"] > 0.5, a["pe_iv"] / 100.0, fallback)
    k = a["strike"]

    def gamma_vec(s, ivs):
        d1, _, sqrt_t, vol = _d1_d2(s, k, T, r, q, ivs)
        return np.exp(-q * T) * norm.pdf(d1) / (s * vol * sqrt_t)

    def total_at(s):
        g = gamma_vec(s, civ) * a["ce_oi"] - gamma_vec(s, piv) * a["pe_oi"]
        return g * multiplier * s * s * 0.01

    per = total_at(spot)
    grid = np.linspace(spot * (1 - span), spot * (1 + span), grid_n)
    totals = np.array([total_at(s).sum() for s in grid])
    flip = None
    sign = np.sign(totals)
    cross = np.flatnonzero(np.diff(sign) != 0)
    if len(cross):
        candidates = []
        for i in cross:
            x0, x1, y0, y1 = grid[i], grid[i + 1], totals[i], totals[i + 1]
            candidates.append(x0 - y0 * (x1 - x0) / (y1 - y0) if y1 != y0 else x0)
        flip = float(min(candidates, key=lambda x: abs(x - spot)))
    order = np.argsort(-np.abs(per))[:12]
    return {"by_strike": [{"strike": float(k[i]), "gex_cr": float(per[i] / 1e7)} for i in sorted(order, key=lambda j: k[j])],
            "total_cr": float(per.sum() / 1e7), "flip": flip,
            "curve": [{"spot": float(s), "gex_cr": float(t / 1e7)} for s, t in zip(grid[::4], totals[::4])]}


def straddle_expected_move(straddle: float) -> Dict[str, float]:
    """ATM straddle ~ E|move| = sigma*sqrt(2/pi); one-sigma = straddle * sqrt(pi/2)."""
    return {"mean_abs": float(straddle), "one_sigma": float(straddle * math.sqrt(math.pi / 2.0))}
