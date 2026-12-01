"""Institutional & global sentiment: overnight global cues, GIFT Nifty, FII/DII cash flows,
participant-wise index F&O positioning (with day-over-day change) and the holiday calendar."""
import logging
import threading
import time
from datetime import timedelta
from typing import Any, Dict, Optional

from clients.custom_client_exception import CustomClientException
from clients.global_sentiment_client import GlobalSentimentClient
from clients.nse_client import parse_participant_oi
from common import constants
from data import dao
from service import market_calendar
from service.quant.core import finite, safe_div
from util.time_util import iso_utc, parse_date, utcnow

log = logging.getLogger("app")

_lock = threading.Lock()
_state: Dict[str, Any] = {}
_times: Dict[str, float] = {}
_client: Optional[GlobalSentimentClient] = None
TTL = {"global": 120, "gift": 30, "fii_dii": 900, "participant": 3600, "holidays": 86400, "history": 6 * 3600}


def client() -> GlobalSentimentClient:
    global _client
    if _client is None:
        _client = GlobalSentimentClient()
    return _client


def _fresh(name: str, force: bool) -> bool:
    return not force and name in _state and (time.monotonic() - _times.get(name, 0)) < TTL[name]


def _store(name: str, value: Any) -> None:
    _state[name] = value
    _times[name] = time.monotonic()


def _cue_row(cue: dict, res: dict) -> dict:
    row = {"key": cue["key"], "name": cue["name"], "region": cue["region"], "symbol": cue["yahoo"], "kind": cue["kind"]}
    df = res.get("df")
    meta = res.get("meta") or {}
    if res.get("error") or df is None or len(df) < 2:
        row.update(available=False, error=res.get("error"))
        return row
    last = float(df["close"].iloc[-1])
    prev = float(df["close"].iloc[-2])
    live_px = finite(meta.get("regularMarketPrice"), None)
    meta_prev = finite(meta.get("previousClose"), None)
    if live_px and meta_prev and abs(live_px / last - 1) < 0.2:
        last, prev = live_px, meta_prev if abs(meta_prev / prev - 1) < 0.2 else prev
    chg = safe_div(last - prev, prev, 0.0) * 100.0
    if cue["key"] == "US10Y":
        chg_bp = (last - prev) * 10.0
        row["change_bp"] = chg_bp
    row.update(available=True, last=last, prev=prev, change_pct=chg, session_date=str(df["date"].iloc[-1]),
               market_time=meta.get("regularMarketTime"), spark=[float(x) for x in df["close"].tail(20)])
    return row


def refresh_global(force: bool = False) -> list:
    with _lock:
        if _fresh("global", force):
            return _state["global"]
    res = client().get_daily_series([c["yahoo"] for c in constants.GLOBAL_CUES], range_="1mo")
    rows = [_cue_row(c, res.get(c["yahoo"], {})) for c in constants.GLOBAL_CUES]
    with _lock:
        _store("global", rows)
    return rows


def global_history(range_: str = "5y", force: bool = False) -> Dict[str, dict]:
    """Daily history of every global cue for the gap model (cached 6 h)."""
    with _lock:
        if _fresh("history", force):
            return _state["history"]
    res = client().get_daily_series([c["yahoo"] for c in constants.GLOBAL_CUES], range_=range_)
    out = {c["key"]: res.get(c["yahoo"], {}) for c in constants.GLOBAL_CUES}
    with _lock:
        _store("history", out)
    return out


def refresh_gift(force: bool = False) -> dict:
    with _lock:
        if _fresh("gift", force):
            return _state["gift"]
    try:
        gift = client().get_gift_nifty()
    except CustomClientException as exc:
        gift = {"available": False, "error": str(exc)}
    gift["collected_at"] = iso_utc(utcnow())
    with _lock:
        _store("gift", gift)
    return gift


def refresh_fii_dii(force: bool = False) -> dict:
    with _lock:
        if _fresh("fii_dii", force):
            return _state["fii_dii"]
    try:
        data = client().get_fii_dii()
        data["available"] = bool(data.get("fii") or data.get("dii"))
    except CustomClientException as exc:
        data = {"available": False, "error": str(exc)}
    data["collected_at"] = iso_utc(utcnow())
    with _lock:
        _store("fii_dii", data)
    return data


def _positioning(rows: Dict[str, Dict[str, float]]) -> Dict[str, dict]:
    out = {}
    for who in ("FII", "DII", "PRO", "CLIENT"):
        r = rows.get(who) or {}
        if not r:
            continue
        fl, fs = r.get("fut_idx_long", 0.0), r.get("fut_idx_short", 0.0)
        cl, cs = r.get("opt_idx_call_long", 0.0), r.get("opt_idx_call_short", 0.0)
        pl, ps = r.get("opt_idx_put_long", 0.0), r.get("opt_idx_put_short", 0.0)
        out[who] = {"fut_long": fl, "fut_short": fs, "fut_net": fl - fs, "fut_long_ratio": safe_div(fl, fl + fs, 0.5),
                    "call_net": cl - cs, "put_net": pl - ps,
                    "options_net_delta_proxy": (cl - cs) - (pl - ps)}
    return out


def refresh_participant(force: bool = False) -> dict:
    with _lock:
        if _fresh("participant", force):
            return _state["participant"]
    out: Dict[str, Any] = {"available": False}
    try:
        latest = client().get_participant_oi()
        out = {"available": True, "date": latest["date"], "positions": _positioning(latest["rows"]), "source": latest["source"]}
        prev_day = parse_date(latest["date"])
        if prev_day:
            day = prev_day - timedelta(days=1)
            for _ in range(6):
                if day.weekday() < 5:
                    try:
                        prev_rows = parse_participant_oi(client().nse.participant_oi_csv(day))
                        if prev_rows.get("FII"):
                            prev = _positioning(prev_rows)
                            out["prev_date"] = day.isoformat()
                            for who, cur in out["positions"].items():
                                p = prev.get(who)
                                if p:
                                    cur["fut_net_change"] = cur["fut_net"] - p["fut_net"]
                                    cur["fut_long_ratio_change"] = cur["fut_long_ratio"] - p["fut_long_ratio"]
                                    cur["options_net_change"] = cur["options_net_delta_proxy"] - p["options_net_delta_proxy"]
                            break
                    except CustomClientException:
                        pass
                day -= timedelta(days=1)
    except CustomClientException as exc:
        out = {"available": False, "error": str(exc)}
    out["collected_at"] = iso_utc(utcnow())
    with _lock:
        _store("participant", out)
    return out


def refresh_holidays(force: bool = False) -> list:
    with _lock:
        if _fresh("holidays", force):
            return _state["holidays"]
    try:
        days = client().get_holidays()
        if days:
            market_calendar.set_holidays(days)
    except CustomClientException as exc:
        log.warning("holiday master unavailable, using fallback list: %s", exc)
        days = market_calendar.holidays()
    with _lock:
        _store("holidays", days)
    return days


def refresh_all(force: bool = False, fetched_by: str = "system") -> dict:
    errors = {}
    result: Dict[str, Any] = {}
    for name, fn in (("holidays", refresh_holidays), ("global", refresh_global), ("gift", refresh_gift),
                     ("fii_dii", refresh_fii_dii), ("participant", refresh_participant)):
        try:
            result[name] = fn(force)
        except Exception as exc:  # each part is independent
            errors[name] = str(exc)[:300]
            log.warning("sentiment part %s failed: %s", name, exc)
    result["errors"] = errors
    result["collected_at"] = iso_utc(utcnow())
    try:
        snap = {k: v for k, v in result.items() if k != "holidays"}
        dao.add_snapshot("MARKET", "sentiment", "free", snap, False, fetched_by)
    except Exception as exc:
        log.debug("sentiment snapshot skipped: %s", exc)
    return result


def latest() -> dict:
    with _lock:
        if _state.get("global") is not None:
            return {k: _state.get(k) for k in ("global", "gift", "fii_dii", "participant")}
    snap = dao.latest_snapshot("MARKET", "sentiment")
    return snap["payload"] if snap else {}
