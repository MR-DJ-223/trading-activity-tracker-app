"""Prediction journal: every pre-open gap forecast is stored and later graded against the actual open,
so the app shows its own live track record (hit-rate, MAE, Brier) - not just back-tests."""
import logging
import math
from datetime import datetime, time as dtime
from typing import Dict, Optional

import numpy as np
import pandas as pd

from data import dao
from service import config_service
from service.quant.core import finite
from util.time_util import IST, now_ist, parse_date

log = logging.getLogger("app")
MODEL_OPENING = "opening_gap"


def _direction(gap: float, flat: float) -> str:
    return "UP" if gap > flat else ("DOWN" if gap < -flat else "FLAT")


def record_opening(results: Dict[str, dict], now: Optional[datetime] = None) -> int:
    now = now or now_ist()
    n = 0
    for sym, res in results.items():
        if not res or not res.get("available") or res.get("provisional"):
            continue
        target = parse_date(res["target_session"])
        if target is None or now >= datetime.combine(target, dtime(9, 15), tzinfo=IST):
            continue
        c = res["combined"]
        dao.upsert_prediction(sym, target.isoformat(), MODEL_OPENING, {
            "base_close": res["base"]["close"], "predicted_gap_pct": c["mu_pct"], "predicted_open": c["expected_open"],
            "sigma_pct": c["sigma_pct"], "p_up": c["p_up"], "p_flat": c["p_flat"], "p_down": c["p_down"], "label": res["label"],
            "used_gift": bool((res.get("gift") or {}).get("available")),
            "details": {"fusion": res.get("fusion_weights"), "gift_method": (res.get("gift") or {}).get("method"),
                        "flat_threshold_pct": c["flat_threshold_pct"]}})
        n += 1
    return n


def resolve(daily_by_symbol: Dict[str, pd.DataFrame], quotes: Dict[str, dict], now: Optional[datetime] = None) -> int:
    now = now or now_ist()
    today = now.date()
    flat = float(config_service.get("flat_open_threshold_pct")) / 100.0
    resolved = 0
    for p in dao.unresolved_predictions(today.isoformat()):
        target = parse_date(p["target_date"])
        if target is None or (target == today and now < datetime.combine(today, dtime(9, 16), tzinfo=IST)):
            continue
        actual_open = None
        d = daily_by_symbol.get(p["symbol"])
        if d is not None and len(d):
            row = d[d["date"] == target]
            if len(row):
                actual_open = float(row["open"].iloc[0])
        if actual_open is None and target == today:
            q = quotes.get(p["symbol"]) or {}
            if q.get("session_date") == today.isoformat():
                actual_open = finite(q.get("open"), None)
        if not actual_open or not p.get("base_close"):
            continue
        gap = actual_open / p["base_close"] - 1.0
        pred = (p.get("predicted_gap_pct") or 0.0) / 100.0
        dao.resolve_prediction(p["id"], actual_open, gap * 100.0, abs(gap - pred) * 100.0,
                               _direction(pred, flat) == _direction(gap, flat))
        resolved += 1
    return resolved


def track_record(symbol: Optional[str] = None, limit: int = 60) -> dict:
    items = dao.list_predictions(symbol, MODEL_OPENING, limit)
    graded = [x for x in items if x.get("resolved_at")]
    summary = {"n": len(graded), "hit_rate": None, "mae_pct": None, "rmse_pct": None, "brier": None, "within_1sigma": None}
    if graded:
        err = np.array([x["predicted_gap_pct"] - x["actual_gap_pct"] for x in graded], dtype=float)
        flat_pct = float(config_service.get("flat_open_threshold_pct"))
        up = np.array([1.0 if x["actual_gap_pct"] > flat_pct else 0.0 for x in graded])
        pu = np.array([finite(x.get("p_up"), 0.5) for x in graded])
        sig = np.array([finite(x.get("sigma_pct"), 0.0) for x in graded])
        summary.update(hit_rate=float(np.mean([bool(x["direction_hit"]) for x in graded])), mae_pct=float(np.mean(np.abs(err))),
                       rmse_pct=float(math.sqrt(np.mean(err ** 2))), brier=float(np.mean((pu - up) ** 2)),
                       within_1sigma=float(np.mean(np.abs(err) <= np.where(sig > 0, sig, np.inf))))
    return {"items": items, "summary": summary}
