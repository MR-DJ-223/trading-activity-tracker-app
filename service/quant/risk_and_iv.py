"""Optional IV Rank / Percentile, 25-delta option skew, and risk-based position sizing.

Pure computation with zero network or database calls. Designed to be strictly additive and
non-blocking: returns clean None/empty dicts whenever optional inputs are missing.
"""
import math
from typing import Dict, Optional

import numpy as np
import pandas as pd

from service.quant.core import finite, safe_div


def vix_iv_regime(vix_now: Optional[float], vix_daily: Optional[pd.DataFrame], lookback: int = 252) -> dict:
    """1-year IV Rank (IVR) and IV Percentile (IVP) from India VIX history."""
    v = finite(vix_now, None)
    if v is None or v <= 0 or vix_daily is None or len(vix_daily) < 20 or "close" not in vix_daily.columns:
        return {"available": False, "iv_rank": None, "iv_percentile": None, "low_52w": None,
                "high_52w": None, "posture": "UNKNOWN", "note": "Insufficient VIX history"}
    hist = pd.to_numeric(vix_daily["close"], errors="coerce").dropna().tail(lookback).to_numpy(dtype=float)
    hist = hist[hist > 0]
    if len(hist) < 20:
        return {"available": False, "iv_rank": None, "iv_percentile": None, "low_52w": None,
                "high_52w": None, "posture": "UNKNOWN", "note": "Insufficient VIX history"}
    lo, hi = float(np.min(hist)), float(np.max(hist))
    ivr = float(np.clip(safe_div(v - lo, hi - lo, 0.5) * 100.0, 0.0, 100.0)) if hi > lo else 50.0
    ivp = float(np.mean(hist <= v) * 100.0)
    if ivp <= 25.0:
        posture = "LOW_IV"
        note = "Cheap premiums (IVP %.0f%%) - option buying has favorable vega cushion" % ivp
    elif ivp >= 75.0:
        posture = "HIGH_IV"
        note = "Expensive premiums (IVP %.0f%%) - caution on naked buying (IV-crush risk after events)" % ivp
    else:
        posture = "NORMAL_IV"
        note = "Normal IV regime (IVP %.0f%%)" % ivp
    return {
        "available": True,
        "vix": round(v, 2),
        "iv_rank": round(ivr, 1),
        "iv_percentile": round(ivp, 1),
        "low_52w": round(lo, 2),
        "high_52w": round(hi, 2),
        "n_days": int(len(hist)),
        "posture": posture,
        "note": note,
    }


def option_skew_25d(greeks_table: Optional[list]) -> dict:
    """25-delta Put IV minus 25-delta Call IV (positive = downside crash protection bid)."""
    if not greeks_table:
        return {"available": False, "put_25d_iv": None, "call_25d_iv": None, "skew_pts": None}
    best_c, best_p = None, None
    for row in greeks_table:
        ce = row.get("ce") or {}
        pe = row.get("pe") or {}
        cd, civ = finite(ce.get("delta"), None), finite(ce.get("iv"), None)
        pd_, piv = finite(pe.get("delta"), None), finite(pe.get("iv"), None)
        if cd is not None and civ and civ > 0:
            err = abs(cd - 0.25)
            if best_c is None or err < best_c[0]:
                best_c = (err, civ, row.get("strike"))
        if pd_ is not None and piv and piv > 0:
            err = abs(abs(pd_) - 0.25)
            if best_p is None or err < best_p[0]:
                best_p = (err, piv, row.get("strike"))
    if not best_c or not best_p or best_c[0] > 0.20 or best_p[0] > 0.20:
        return {"available": False, "put_25d_iv": None, "call_25d_iv": None, "skew_pts": None}
    skew = best_p[1] - best_c[1]
    return {
        "available": True,
        "put_25d_iv": round(best_p[1], 2),
        "call_25d_iv": round(best_c[1], 2),
        "put_25d_strike": best_p[2],
        "call_25d_strike": best_c[2],
        "skew_pts": round(skew, 2),
    }


def position_sizing(capital: float, risk_pct: float, entry_premium: float, stop_premium: float,
                    lot_size: int, daily_pnl: float = 0.0, daily_max_loss_pct: float = 2.0,
                    max_lots_cap: int = 200) -> Dict[str, object]:
    """Fixed-fractional position sizer with a soft daily max-loss guardrail."""
    cap = max(0.0, finite(capital, 0.0) or 0.0)
    rpct = max(0.05, min(10.0, finite(risk_pct, 1.0) or 1.0))
    entry = finite(entry_premium, 0.0) or 0.0
    stop = finite(stop_premium, 0.0) or 0.0
    lot = max(1, int(lot_size or 1))
    dmax = max(0.25, min(20.0, finite(daily_max_loss_pct, 2.0) or 2.0))
    dpnl = finite(daily_pnl, 0.0) or 0.0

    risk_budget = cap * (rpct / 100.0)
    daily_loss_limit = cap * (dmax / 100.0)
    daily_limit_hit = cap > 0 and (-dpnl >= daily_loss_limit)

    risk_per_unit = abs(entry - stop)
    if entry <= 0 or risk_per_unit <= 1e-6 or cap <= 0:
        return {
            "available": False, "recommended_lots": 0, "risk_budget": round(risk_budget, 2),
            "risk_per_lot": None, "capital_needed": None, "daily_loss_limit": round(daily_loss_limit, 2),
            "daily_limit_hit": daily_limit_hit, "note": "Valid entry and stop premiums required",
        }
    risk_per_lot = risk_per_unit * lot
    cost_per_lot = entry * lot
    lots_by_risk = int(math.floor(risk_budget / risk_per_lot)) if risk_per_lot > 0 else 0
    lots_by_cash = int(math.floor(cap / cost_per_lot)) if cost_per_lot > 0 else 0
    rec_lots = 0 if daily_limit_hit else min(max_lots_cap, lots_by_risk, lots_by_cash)
    note = ("Daily loss limit ({:.1f}% / Rs {:,.0f}) reached - pause new trades today".format(dmax, daily_loss_limit)) if daily_limit_hit else (
        "Risk {:.1f}% (Rs {:,.0f}): {} lot(s), max stop loss Rs {:,.0f}".format(
            rpct, risk_budget, rec_lots, rec_lots * risk_per_lot) if rec_lots > 0 else
        "1 lot risk (Rs {:,.0f}) exceeds {:.1f}% risk budget (Rs {:,.0f})".format(risk_per_lot, rpct, risk_budget)
    )
    return {
        "available": True,
        "recommended_lots": int(rec_lots),
        "qty": int(rec_lots * lot),
        "risk_budget": round(risk_budget, 2),
        "risk_per_lot": round(risk_per_lot, 2),
        "capital_needed": round(rec_lots * cost_per_lot, 2),
        "daily_loss_limit": round(daily_loss_limit, 2),
        "daily_limit_hit": daily_limit_hit,
        "note": note,
    }
