"""Support / resistance: pivots (classic, Fibonacci, Camarilla, Woodie, DeMark, CPR), volume/TPO
profile (POC, VAH, VAL), KDE-clustered swing levels, and a multi-method confluence engine."""
import math
from typing import Dict, List, Optional

import numpy as np
import pandas as pd
from scipy.signal import find_peaks
from scipy.stats import gaussian_kde

from service.quant.core import finite, has_reliable_volume


def classic_pivots(h: float, l: float, c: float) -> Dict[str, float]:
    pp = (h + l + c) / 3.0
    rng = h - l
    return {"PP": pp, "R1": 2 * pp - l, "S1": 2 * pp - h, "R2": pp + rng, "S2": pp - rng,
            "R3": h + 2 * (pp - l), "S3": l - 2 * (h - pp)}


def fibonacci_pivots(h: float, l: float, c: float) -> Dict[str, float]:
    pp = (h + l + c) / 3.0
    rng = h - l
    return {"PP": pp, "R1": pp + 0.382 * rng, "R2": pp + 0.618 * rng, "R3": pp + 1.0 * rng,
            "S1": pp - 0.382 * rng, "S2": pp - 0.618 * rng, "S3": pp - 1.0 * rng}


def camarilla_pivots(h: float, l: float, c: float) -> Dict[str, float]:
    rng = h - l
    out = {}
    for k, div in ((1, 12.0), (2, 6.0), (3, 4.0), (4, 2.0)):
        out["H%d" % k] = c + rng * 1.1 / div
        out["L%d" % k] = c - rng * 1.1 / div
    out["H5"] = (h / l) * c if l > 0 else out["H4"]
    out["L5"] = c - (out["H5"] - c)
    return out


def woodie_pivots(h: float, l: float, c: float) -> Dict[str, float]:
    pp = (h + l + 2 * c) / 4.0
    rng = h - l
    return {"PP": pp, "R1": 2 * pp - l, "S1": 2 * pp - h, "R2": pp + rng, "S2": pp - rng}


def demark_pivots(o: float, h: float, l: float, c: float) -> Dict[str, float]:
    if c < o:
        x = h + 2 * l + c
    elif c > o:
        x = 2 * h + l + c
    else:
        x = h + l + 2 * c
    return {"PP": x / 4.0, "R1": x / 2.0 - l, "S1": x / 2.0 - h}


def central_pivot_range(h: float, l: float, c: float) -> Dict[str, float]:
    pp = (h + l + c) / 3.0
    bc = (h + l) / 2.0
    tc = 2 * pp - bc
    top, bottom = max(tc, bc), min(tc, bc)
    width_pct = (top - bottom) / pp * 100.0 if pp else 0.0
    return {"pivot": pp, "tc": top, "bc": bottom, "width_pct": width_pct}


def all_pivots(o: float, h: float, l: float, c: float) -> Dict[str, Dict[str, float]]:
    return {"classic": classic_pivots(h, l, c), "fibonacci": fibonacci_pivots(h, l, c),
            "camarilla": camarilla_pivots(h, l, c), "woodie": woodie_pivots(h, l, c),
            "demark": demark_pivots(o, h, l, c), "cpr": central_pivot_range(h, l, c)}


def previous_period_ohlc(daily: pd.DataFrame, period: str, ref_date) -> Optional[Dict[str, float]]:
    """OHLC of the last COMPLETED week ('W') or month ('M') strictly before ref_date's period."""
    if daily is None or len(daily) == 0:
        return None
    d = daily.copy()
    dt = pd.to_datetime(d["date"])
    ref = pd.Timestamp(ref_date)
    if period == "W":
        key = dt.dt.isocalendar().year.astype(int) * 100 + dt.dt.isocalendar().week.astype(int)
        ref_key = ref.isocalendar()[0] * 100 + ref.isocalendar()[1]
    else:
        key = dt.dt.year * 100 + dt.dt.month
        ref_key = ref.year * 100 + ref.month
    d = d.assign(_k=key.to_numpy())
    prior = d[d["_k"] < ref_key]
    if len(prior) == 0:
        return None
    last = prior[prior["_k"] == prior["_k"].iloc[-1]]
    return {"open": float(last["open"].iloc[0]), "high": float(last["high"].max()), "low": float(last["low"].min()),
            "close": float(last["close"].iloc[-1]), "from": str(last["date"].iloc[0]), "to": str(last["date"].iloc[-1])}


def swing_points(df: pd.DataFrame, left: int = 3, right: int = 3) -> List[dict]:
    """Fractal swing highs/lows: bar extreme is the max/min of a (left+right+1) window."""
    out: List[dict] = []
    n = len(df)
    if n < left + right + 1:
        return out
    hi = df["high"].to_numpy(dtype=float)
    lo = df["low"].to_numpy(dtype=float)
    for i in range(left, n - right):
        win_h = hi[i - left:i + right + 1]
        win_l = lo[i - left:i + right + 1]
        if hi[i] == win_h.max() and np.argmax(win_h) == left:
            out.append({"pos": i, "price": float(hi[i]), "kind": "H"})
        if lo[i] == win_l.min() and np.argmin(win_l) == left:
            out.append({"pos": i, "price": float(lo[i]), "kind": "L"})
    return out


def kde_levels(prices: np.ndarray, weights: Optional[np.ndarray], atr_value: float, top_n: int = 8) -> List[dict]:
    """Gaussian-KDE clustering of swing prices; kernel sigma ~ 0.6 x ATR so clusters scale with volatility."""
    p = np.asarray(prices, dtype=float)
    p = p[np.isfinite(p)]
    if len(p) < 5:
        return []
    w = None
    if weights is not None:
        w = np.asarray(weights, dtype=float)[: len(p)]
        w = np.where(np.isfinite(w) & (w > 0), w, 1e-6)
    sd = float(np.std(p))
    if sd <= 1e-9:
        return [{"price": float(p.mean()), "strength": 100.0, "touches": int(len(p))}]
    atr_value = finite(atr_value, 0.0) or sd * 0.1
    bw = float(np.clip((0.6 * atr_value) / sd, 0.02, 1.0))
    try:
        kde = gaussian_kde(p, bw_method=bw, weights=w)
    except (np.linalg.LinAlgError, ValueError):
        return []
    grid = np.linspace(p.min() - 2 * atr_value, p.max() + 2 * atr_value, 500)
    dens = kde(grid)
    if not np.isfinite(dens).all() or dens.max() <= 0:
        return []
    peaks, _ = find_peaks(dens, prominence=dens.max() * 0.04)
    levels = []
    for idx in peaks:
        price = float(grid[idx])
        touches = int(np.sum(np.abs(p - price) <= max(0.5 * atr_value, 1e-9)))
        levels.append({"price": price, "strength": float(100.0 * dens[idx] / dens.max()), "touches": touches})
    levels.sort(key=lambda x: x["strength"], reverse=True)
    return levels[:top_n]


def volume_profile(df: pd.DataFrame, bins: int = 60, value_area: float = 0.70, use_volume: Optional[bool] = None) -> dict:
    """Volume-at-price (or TPO time-at-price when volume is unreliable). Each bar's weight is spread
    uniformly across its high-low range. Value area expands from the POC to 70% of total weight."""
    if df is None or len(df) < 5:
        return {"poc": None, "vah": None, "val": None, "kind": "none", "bins": []}
    if use_volume is None:
        use_volume = has_reliable_volume(df)
    lo_all, hi_all = float(df["low"].min()), float(df["high"].max())
    if hi_all - lo_all <= 1e-9:
        return {"poc": lo_all, "vah": hi_all, "val": lo_all, "kind": "flat", "bins": []}
    edges = np.linspace(lo_all, hi_all, bins + 1)
    centers = (edges[:-1] + edges[1:]) / 2.0
    lo = df["low"].to_numpy(dtype=float)[:, None]
    hi = df["high"].to_numpy(dtype=float)[:, None]
    w = (df["volume"].to_numpy(dtype=float) if use_volume else np.ones(len(df)))[:, None]
    overlap = np.clip(np.minimum(hi, edges[None, 1:]) - np.maximum(lo, edges[None, :-1]), 0.0, None)
    span = (hi - lo)
    point_bars = (span[:, 0] <= 1e-12)
    with np.errstate(divide="ignore", invalid="ignore"):
        share = np.where(span > 1e-12, overlap / span, 0.0)
    if point_bars.any():
        idx = np.clip(np.searchsorted(edges, lo[point_bars, 0], side="right") - 1, 0, bins - 1)
        share[np.flatnonzero(point_bars), idx] = 1.0
    profile = (share * w).sum(axis=0)
    total = float(profile.sum())
    if total <= 0:
        return {"poc": None, "vah": None, "val": None, "kind": "none", "bins": []}
    poc_i = int(np.argmax(profile))
    lo_i = hi_i = poc_i
    acc = float(profile[poc_i])
    while acc < value_area * total and (lo_i > 0 or hi_i < bins - 1):
        up = profile[hi_i + 1] if hi_i < bins - 1 else -1.0
        dn = profile[lo_i - 1] if lo_i > 0 else -1.0
        if up >= dn:
            hi_i += 1
            acc += float(profile[hi_i])
        else:
            lo_i -= 1
            acc += float(profile[lo_i])
    return {"poc": float(centers[poc_i]), "vah": float(edges[hi_i + 1]), "val": float(edges[lo_i]),
            "kind": "volume" if use_volume else "tpo",
            "bins": [{"price": float(c), "weight": float(v / total)} for c, v in zip(centers, profile)]}


FAMILY_WEIGHTS = {"pivot": 1.0, "camarilla": 0.9, "fibonacci": 0.8, "cpr": 0.9, "weekly": 1.3, "monthly": 1.5,
                  "profile": 1.2, "kde": 1.4, "options": 1.6, "maxpain": 1.0, "prev_day": 1.1, "vwap": 0.8, "gamma": 1.2}


def confluence_zones(candidates: List[dict], ltp: float, atr_value: float, max_zones: int = 14) -> List[dict]:
    """Merge nearby levels from different methods into zones (single-linkage within a tolerance).
    candidate: {price, label, family, weight?}. Strength rewards weight AND method diversity."""
    pts = [c for c in candidates if finite(c.get("price"), None) and c["price"] > 0]
    if not pts or not ltp:
        return []
    atr_value = finite(atr_value, 0.0)
    tol = max(0.25 * atr_value, ltp * 0.0008) if atr_value > 0 else ltp * 0.0015
    pts.sort(key=lambda c: c["price"])
    clusters: List[List[dict]] = [[pts[0]]]
    for c in pts[1:]:
        # link to the previous level, but cap total zone width (prevents single-linkage chaining)
        if c["price"] - clusters[-1][-1]["price"] <= tol and c["price"] - clusters[-1][0]["price"] <= 2.0 * tol:
            clusters[-1].append(c)
        else:
            clusters.append([c])
    zones = []
    for cl in clusters:
        ws = np.array([c.get("weight", FAMILY_WEIGHTS.get(c.get("family", ""), 1.0)) for c in cl], dtype=float)
        prices = np.array([c["price"] for c in cl], dtype=float)
        families = sorted(set(c.get("family", "") for c in cl))
        mid = float(np.average(prices, weights=ws))
        low, high = float(prices.min()), float(prices.max())
        if high - low < tol * 0.5:
            low, high = mid - tol * 0.25, mid + tol * 0.25
        raw = float(ws.sum() * (1.0 + 0.35 * (len(families) - 1)))
        if low <= ltp <= high:
            kind = "at_price"
        else:
            kind = "support" if mid < ltp else "resistance"
        zones.append({"low": low, "high": high, "mid": mid, "kind": kind, "raw": raw, "families": families,
                      "sources": [c.get("label", c.get("family", "")) for c in cl][:12], "count": len(cl)})
    for z in zones:
        # absolute scale: 6 weight-units (several independent methods agreeing) -> 63/100, saturates slowly
        z["strength"] = round(100.0 * (1.0 - math.exp(-z["raw"] / 6.0)), 1)
        z["distance_pts"] = z["mid"] - ltp
        z["distance_pct"] = (z["mid"] - ltp) / ltp * 100.0
        z["distance_atr"] = (z["mid"] - ltp) / atr_value if atr_value > 0 else None
    zones.sort(key=lambda z: abs(z["distance_pts"]))
    zones = zones[:max_zones]
    zones.sort(key=lambda z: z["mid"])
    return zones
