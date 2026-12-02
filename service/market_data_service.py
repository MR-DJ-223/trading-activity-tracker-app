"""Zero-failure market data orchestrator.

Failover chain: active provider (Dhan if selected and configured) -> free sources (NSE/BSE/Yahoo)
-> last stored snapshot (is_cached=True). Thread-safe TTL cache with per-key single-flight so
many browser polls never multiply upstream calls. Every valid snapshot is stored with collected_at.
"""
import logging
import threading
import time
from datetime import datetime, time as dtime, timedelta
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from clients.custom_client_exception import CustomClientException
from clients.angelone_client import AngelOneClient
from clients.dhan_client import DhanClient
from clients.free_market_client import FreeMarketClient
from clients.upstox_client import UpstoxClient
from common import constants
from data import dao
from service import config_service, market_calendar
from service.quant import options_math as om
from service.quant.core import finite, normalize_ohlcv, safe_div, to_daily_frame
from util.time_util import IST, iso_utc, now_ist, parse_date, utcnow

log = logging.getLogger("app")


class TTLCache:
    def __init__(self):
        self._data: Dict[Any, Tuple[float, Any]] = {}
        self._lock = threading.Lock()
        self._key_locks: Dict[Any, threading.Lock] = {}

    def get(self, key):
        with self._lock:
            item = self._data.get(key)
            if item and item[0] > time.monotonic():
                return item[1]
        return None

    def get_stale(self, key):
        with self._lock:
            item = self._data.get(key)
            return item[1] if item else None

    def set(self, key, value, ttl: float):
        with self._lock:
            self._data[key] = (time.monotonic() + ttl, value)

    def key_lock(self, key) -> threading.Lock:
        with self._lock:
            lk = self._key_locks.get(key)
            if lk is None:
                lk = threading.Lock()
                self._key_locks[key] = lk
            return lk

    def clear(self):
        with self._lock:
            self._data.clear()


_cache = TTLCache()
_free: Optional[FreeMarketClient] = None
_free_lock = threading.Lock()
_snap_times: Dict[Tuple[str, str], float] = {}
_snap_lock = threading.Lock()
_last_latency: Dict[str, Any] = {}


def free_client() -> FreeMarketClient:
    global _free
    with _free_lock:
        if _free is None:
            _free = FreeMarketClient()
        return _free


def dhan_client() -> DhanClient:
    return DhanClient.from_env()


def upstox_client() -> UpstoxClient:
    return UpstoxClient.from_env()


def angelone_client() -> AngelOneClient:
    return AngelOneClient.from_env()


def clear_cache() -> None:
    _cache.clear()


def _broker_client(provider: str):
    if provider == constants.PROVIDER_DHAN:
        return dhan_client(), "Dhan"
    if provider == constants.PROVIDER_UPSTOX:
        return upstox_client(), "Upstox"
    if provider == constants.PROVIDER_ANGELONE:
        return angelone_client(), "Angel One"
    return None, None


def _with_failover(method: str, *args, **kwargs):
    provider = config_service.get_provider()
    start = time.perf_counter()
    reason = None
    client, label = _broker_client(provider)
    if client is not None:
        if client.configured():
            try:
                res = getattr(client, method)(*args, **kwargs)
                return res, {"provider": provider, "fallback_used": False,
                             "latency_ms": int((time.perf_counter() - start) * 1000)}
            except CustomClientException as exc:
                reason = str(exc)
                log.warning("%s %s failed - falling back to free source: %s", label, method, exc)
        else:
            reason = "%s credentials not configured" % label
        start = time.perf_counter()
        res = getattr(free_client(), method)(*args, **kwargs)
        return res, {"provider": constants.PROVIDER_FREE, "fallback_used": True, "fallback_reason": reason,
                     "latency_ms": int((time.perf_counter() - start) * 1000)}
    res = getattr(free_client(), method)(*args, **kwargs)
    return res, {"provider": constants.PROVIDER_FREE, "fallback_used": False,
                 "latency_ms": int((time.perf_counter() - start) * 1000)}


def _should_snapshot(symbol: str, kind: str, every_sec: float) -> bool:
    now = time.monotonic()
    with _snap_lock:
        last = _snap_times.get((symbol, kind), 0.0)
        if now - last >= every_sec:
            _snap_times[(symbol, kind)] = now
            return True
    return False


# ---------------------------------------------------------------------- quotes

def quote_session_date(q: dict) -> str:
    ts = q.get("timestamp")
    if isinstance(ts, (int, float)) and ts > 1e9:
        return datetime.fromtimestamp(float(ts), IST).date().isoformat()
    if isinstance(ts, str) and ts.strip():
        txt = ts.split("|")[0].strip()
        for fmt in ("%d-%b-%Y %H:%M", "%d-%b-%Y %H:%M:%S", "%d %b %y", "%d %b %Y", "%Y-%m-%d %H:%M:%S",
                    "%d-%m-%Y %H:%M:%S", "%d/%m/%Y %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
            try:
                return datetime.strptime(txt, fmt).date().isoformat()
            except ValueError:
                continue
        d = parse_date(txt.split(" ")[0])
        if d:
            return d.isoformat()
    st = market_calendar.session_status()
    return now_ist().date().isoformat() if st["is_open"] else st["last_completed_session"]


def get_quotes(symbols: Optional[List[str]] = None, force: bool = False, fetched_by: str = "system") -> dict:
    symbols = list(symbols or constants.QUOTE_SYMBOLS)
    key = ("quotes", config_service.get_provider(), tuple(symbols))
    if not force:
        hit = _cache.get(key)
        if hit is not None:
            return hit
    with _cache.key_lock(key):
        if not force:
            hit = _cache.get(key)
            if hit is not None:
                return hit
        try:
            quotes, meta = _with_failover("get_quotes", symbols)
            vix = (quotes.get(constants.VIX_SYMBOL) or {}).get("ltp")
            for q in quotes.values():
                q["vix"] = vix
                q["session_date"] = quote_session_date(q)
            result = dict(meta, quotes=quotes, is_cached=False, collected_at=iso_utc(utcnow()))
            _last_latency.update(provider=meta["provider"], latency_ms=meta["latency_ms"], at=result["collected_at"],
                                 fallback_used=meta["fallback_used"])
            for s, q in quotes.items():
                if _should_snapshot(s, "quote", 60):
                    try:
                        dao.add_snapshot(s, "quote", meta["provider"], q, meta["fallback_used"], fetched_by)
                    except Exception as exc:
                        log.debug("snapshot write skipped: %s", exc)
        except CustomClientException as exc:
            log.warning("all live quote sources failed: %s", exc)
            result = _cached_quotes(symbols, str(exc))
            if result is None:
                raise
        _cache.set(key, result, 10)
        return result


def _cached_quotes(symbols: List[str], error: str) -> Optional[dict]:
    quotes, oldest = {}, None
    for s in symbols:
        snap = dao.latest_snapshot(s, "quote")
        if snap:
            quotes[s] = dict(snap["payload"], is_cached=True)
            oldest = snap["collected_at"] if oldest is None or snap["collected_at"] < oldest else oldest
    if not quotes:
        return None
    return {"quotes": quotes, "provider": "cache", "fallback_used": True, "is_cached": True, "error": error,
            "collected_at": oldest, "latency_ms": None}


def get_quote(symbol: str, force: bool = False) -> Optional[dict]:
    res = get_quotes(constants.QUOTE_SYMBOLS, force=force)
    return res["quotes"].get(symbol)


def last_latency() -> dict:
    return dict(_last_latency)


# ---------------------------------------------------------------------- candles

def _naive_utc_list(ts: pd.Series) -> list:
    return [t.to_pydatetime().replace(tzinfo=None) for t in ts.dt.tz_convert("UTC")]


def get_intraday(symbol: str, interval: str = "5m", period: str = "5d", force: bool = False) -> Tuple[pd.DataFrame, dict]:
    ttl = 60 if period in ("1d", "5d") else 1800
    key = ("intraday", config_service.get_provider(), symbol, interval, period)
    if not force:
        hit = _cache.get(key)
        if hit is not None:
            return hit
    with _cache.key_lock(key):
        if not force:
            hit = _cache.get(key)
            if hit is not None:
                return hit
        days = int("".join(ch for ch in period if ch.isdigit()) or 5)
        try:
            raw, meta = _with_failover("get_intraday_candles", symbol, interval, period)
            df = normalize_ohlcv(raw)
            if len(df) == 0:
                raise CustomClientException(502, "empty intraday candles for %s" % symbol, meta.get("provider", ""))
            if interval == "5m":
                try:
                    stamps = _naive_utc_list(df["timestamp"])
                    dao.upsert_candles(symbol, "5m", [
                        {"ts": t, "open": o, "high": h, "low": l, "close": c, "volume": v}
                        for t, o, h, l, c, v in zip(stamps, df["open"], df["high"], df["low"], df["close"], df["volume"])],
                        meta["provider"])
                except Exception as exc:
                    log.debug("candle persist skipped: %s", exc)
            meta = dict(meta, is_cached=False, collected_at=iso_utc(utcnow()), rows=len(df))
        except CustomClientException as exc:
            rows = dao.load_candles(symbol, interval, since=utcnow() - timedelta(days=days * 2 + 4))
            if not rows:
                raise
            df = normalize_ohlcv(pd.DataFrame(rows).rename(columns={"ts": "timestamp"}))
            meta = {"provider": "cache", "is_cached": True, "fallback_used": True, "error": str(exc),
                    "collected_at": iso_utc(rows[-1]["ts"]), "rows": len(df)}
        _cache.set(key, (df, meta), ttl)
        return df, meta


def reconcile_daily(daily: pd.DataFrame, quote: Optional[dict], persist_symbol: Optional[str] = None) -> pd.DataFrame:
    """Yahoo's daily series often lags a session. Patch/append the session bar from the exchange quote
    (NSE/BSE/Dhan OHLC) so pivots always use the right 'previous day'."""
    if not quote:
        return daily
    o, h, l, c = (finite(quote.get(k), 0.0) for k in ("open", "high", "low", "ltp"))
    if min(o, h, l, c) <= 0:
        return daily
    sd = parse_date(quote.get("session_date") or quote_session_date(quote))
    if sd is None:
        return daily
    d = daily.copy()
    if len(d) and sd < d["date"].iloc[-1]:
        return d
    row = {"date": sd, "open": o, "high": max(h, o, c), "low": min(l, o, c), "close": c,
           "volume": float(d["volume"].iloc[-1]) if (len(d) and d["date"].iloc[-1] == sd) else 0.0}
    if len(d) and d["date"].iloc[-1] == sd:
        d = d.iloc[:-1]
    d = pd.concat([d, pd.DataFrame([row])], ignore_index=True)
    completed = sd < now_ist().date() or not market_calendar.session_status()["is_open"]
    if persist_symbol and completed:
        try:
            dao.upsert_candles(persist_symbol, "1d", [{"ts": datetime.combine(sd, dtime(0, 0)), "open": row["open"],
                                                         "high": row["high"], "low": row["low"], "close": row["close"],
                                                         "volume": row["volume"]}], "quote")
        except Exception as exc:
            log.debug("daily reconcile persist skipped: %s", exc)
    return d


def get_daily(symbol: str, force: bool = False, quote: Optional[dict] = None) -> Tuple[pd.DataFrame, dict]:
    key = ("daily", config_service.get_provider(), symbol)
    hit = None if force else _cache.get(key)
    if hit is None:
        with _cache.key_lock(key):
            hit = None if force else _cache.get(key)
            if hit is None:
                last_ts = dao.last_candle_ts(symbol, "1d")
                n_existing = len(dao.load_candles(symbol, "1d", since=utcnow() - timedelta(days=4 * 365)))
                period = "3mo" if (n_existing >= 500 and last_ts and (utcnow() - last_ts).days < 20) else "5y"
                try:
                    raw, meta = _with_failover("get_daily_candles", symbol, period)
                    dfd = to_daily_frame(raw)
                    if len(dfd):
                        dao.upsert_candles(symbol, "1d", [
                            {"ts": datetime.combine(dt_, dtime(0, 0)), "open": o, "high": h, "low": l, "close": c, "volume": v}
                            for dt_, o, h, l, c, v in zip(dfd["date"], dfd["open"], dfd["high"], dfd["low"], dfd["close"], dfd["volume"])],
                            meta["provider"])
                    meta = dict(meta, is_cached=False, collected_at=iso_utc(utcnow()), fetched_period=period)
                except CustomClientException as exc:
                    meta = {"provider": "cache", "is_cached": True, "fallback_used": True, "error": str(exc)}
                rows = dao.load_candles(symbol, "1d")
                daily = pd.DataFrame({"date": [r["ts"].date() for r in rows], "open": [r["open"] for r in rows],
                                      "high": [r["high"] for r in rows], "low": [r["low"] for r in rows],
                                      "close": [r["close"] for r in rows], "volume": [r["volume"] for r in rows]})
                meta["rows"] = len(daily)
                hit = (daily, meta)
                _cache.set(key, hit, 1800)
    daily, meta = hit
    return reconcile_daily(daily, quote, persist_symbol=symbol), meta


# ---------------------------------------------------------------------- option chain

def _unavailable_chain(symbol: str, note: str, spot: Optional[float] = None) -> dict:
    return {"symbol": symbol, "available": False, "note": note, "spot": spot, "expiry": None, "expiries": [],
            "pcr": 1.0, "pcr_volume": 1.0, "pcr_chg_oi": 1.0, "total_ce_oi": 0.0, "total_pe_oi": 0.0,
            "ce_oi_change": 0.0, "pe_oi_change": 0.0, "max_pain": None, "atm_strike": None, "atm_ce_ltp": None,
            "atm_pe_ltp": None, "strikes": [], "provider": None}


def enrich_chain(raw: dict, symbol: str, spot_hint: Optional[float] = None, dividend_yield: float = 0.012,
                 now: Optional[datetime] = None) -> dict:
    rows = [dict(r, ce=dict(r["ce"]) if isinstance(r.get("ce"), dict) else r.get("ce"),
                 pe=dict(r["pe"]) if isinstance(r.get("pe"), dict) else r.get("pe"))
            for r in (raw.get("strikes") or [])]
    spot = finite(raw.get("spot"), None) or finite(spot_hint, None)
    if not rows or not spot:
        return _unavailable_chain(symbol, "Option chain unavailable from %s" % raw.get("source", "provider"), spot)
    spec = constants.SYMBOLS[symbol]
    lot = config_service.lot_size(symbol)
    if raw.get("oi_unit") == "shares" and lot > 1:
        for r in rows:
            for side in ("ce", "pe"):
                leg = r.get(side)
                if leg:
                    leg["oi"] = finite(leg.get("oi"), 0.0) / lot
                    leg["oi_chg"] = finite(leg.get("oi_chg"), 0.0) / lot
    step = spec["strike_step"]
    expiry = raw.get("expiry")
    T = om.year_fraction_to_expiry(expiry, now) if expiry else 7 / 365.0
    r = config_service.get("risk_free_rate_pct") / 100.0
    a = om.chain_arrays(rows)
    atm_target = om.atm_strike(spot, step)
    atm_idx = int(np.argmin(np.abs(a["strike"] - atm_target)))
    atm_row = rows[atm_idx]
    ce_px, pe_px = om.leg_price(atm_row.get("ce")), om.leg_price(atm_row.get("pe"))
    ivs = [x for x in (finite((atm_row.get("ce") or {}).get("iv"), 0.0), finite((atm_row.get("pe") or {}).get("iv"), 0.0)) if x > 0.5]
    if ivs:
        atm_iv = float(np.mean(ivs))
    else:
        solved = [om.implied_vol(ce_px, spot, atm_row["strike"], T, r, dividend_yield, "CE"),
                  om.implied_vol(pe_px, spot, atm_row["strike"], T, r, dividend_yield, "PE")]
        solved = [x * 100 for x in solved if x == x]
        atm_iv = float(np.mean(solved)) if solved else None
    total_ce, total_pe = float(a["ce_oi"].sum()), float(a["pe_oi"].sum())
    ce_chg, pe_chg = float(a["ce_chg"].sum()), float(a["pe_chg"].sum())
    straddle = ce_px + pe_px if (ce_px > 0 and pe_px > 0) else None
    forward = om.parity_forward(rows, spot, T, r)
    gex = om.gamma_exposure(rows, spot, T, r, dividend_yield, float(lot), atm_iv)
    out = dict(raw)
    out.update({
        "symbol": symbol, "available": True, "spot": spot, "strikes": rows, "lot_size": lot, "strike_step": step,
        "t_years": T, "days_to_expiry": T * 365.0, "atm_strike": float(atm_row["strike"]),
        "atm_ce_ltp": ce_px or None, "atm_pe_ltp": pe_px or None, "atm_iv": atm_iv,
        "total_ce_oi": total_ce, "total_pe_oi": total_pe, "ce_oi_change": ce_chg, "pe_oi_change": pe_chg,
        "pcr": safe_div(total_pe, total_ce, 1.0), "pcr_volume": safe_div(float(a["pe_vol"].sum()), float(a["ce_vol"].sum()), 1.0),
        "pcr_chg_oi": safe_div(pe_chg, ce_chg, 1.0) if abs(ce_chg) > 0 else 1.0,
        "max_pain": om.max_pain(a["strike"], a["ce_oi"], a["pe_oi"]),
        "straddle": straddle, "expected_move": om.straddle_expected_move(straddle) if straddle else None,
        "forward": forward, "implied_carry_pct": ((forward / spot - 1.0) * 100.0) if forward else None,
        "walls": om.oi_walls(rows, spot), "buildup": om.oi_buildup(rows, spot, step), "gex": gex,
        "dividend_yield": dividend_yield, "risk_free": r,
    })
    return out


def get_option_chain(symbol: str, expiry: Optional[str] = None, force: bool = False, spot_hint: Optional[float] = None,
                     dividend_yield: float = 0.012, fetched_by: str = "system") -> dict:
    if not constants.SYMBOLS.get(symbol, {}).get("options"):
        return _unavailable_chain(symbol, "No listed options")
    is_open = market_calendar.session_status()["is_open"]
    key = ("chain", config_service.get_provider(), symbol, expiry or "near")
    if not force:
        hit = _cache.get(key)
        if hit is not None:
            return hit
    with _cache.key_lock(key):
        if not force:
            hit = _cache.get(key)
            if hit is not None:
                return hit
        try:
            raw, meta = _with_failover("get_option_chain", symbol, expiry)
            if not raw.get("available"):
                raise CustomClientException(502, "empty option chain from %s" % raw.get("source", meta["provider"]), meta["provider"])
            chain = enrich_chain(raw, symbol, spot_hint, dividend_yield)
            chain.update(provider=meta["provider"], fallback_used=meta["fallback_used"], is_cached=False,
                         collected_at=iso_utc(utcnow()), latency_ms=meta["latency_ms"])
            if _should_snapshot(symbol, "chain:%s" % (expiry or "near"), 900):
                try:
                    dao.add_snapshot(symbol, "chain:%s" % (expiry or "near"), meta["provider"], chain, meta["fallback_used"], fetched_by)
                except Exception as exc:
                    log.debug("chain snapshot skipped: %s", exc)
        except CustomClientException as exc:
            log.warning("option chain %s %s unavailable: %s", symbol, expiry or "near", exc)
            snap = dao.latest_snapshot(symbol, "chain:%s" % (expiry or "near"))
            if snap and snap["payload"].get("available"):
                chain = dict(snap["payload"], is_cached=True, collected_at=snap["collected_at"], error=str(exc))
            else:
                chain = _unavailable_chain(symbol, "Option chain unavailable (%s) - price proxy used" % str(exc)[:120], spot_hint)
        _cache.set(key, chain, 30 if is_open else 300)
        return chain


def get_contract_quote(symbol: str, expiry: Optional[str], strike: Optional[float], option_type: Optional[str],
                       segment: str = constants.SEGMENT_OPTIONS) -> dict:
    chain = get_option_chain(symbol, expiry)
    if not chain.get("available"):
        return {"available": False, "reason": chain.get("note") or "chain unavailable"}
    if segment == constants.SEGMENT_FUTURES:
        fwd = chain.get("forward")
        if not fwd:
            return {"available": False, "reason": "forward price unavailable for synthetic future"}
        return {"available": True, "ltp": round(fwd, 2), "bid": None, "ask": None, "synthetic": True,
                "timestamp": chain.get("timestamp"), "source": "put-call parity forward (%s)" % chain.get("source")}
    side = "ce" if (option_type or "").upper() == "CE" else "pe"
    for row in chain["strikes"]:
        if abs(row["strike"] - float(strike or 0)) < 1e-6:
            leg = row.get(side)
            if not leg or (finite(leg.get("ltp"), 0.0) <= 0 and finite(leg.get("ask"), 0.0) <= 0):
                return {"available": False, "reason": "no trades/quotes at this strike"}
            return {"available": True, "ltp": leg.get("ltp"), "bid": leg.get("bid"), "ask": leg.get("ask"),
                    "bid_qty": leg.get("bid_qty"), "ask_qty": leg.get("ask_qty"), "iv": leg.get("iv"),
                    "timestamp": chain.get("timestamp"), "source": chain.get("source"), "expiry": chain.get("expiry"),
                    "is_cached": chain.get("is_cached", False)}
    return {"available": False, "reason": "strike %s not in chain" % strike}


def provider_health() -> dict:
    free = free_client().health_check()
    dhan = dhan_client()
    upstox = upstox_client()
    angel = angelone_client()
    dh = dhan.health_check() if dhan.configured() else {"ok": False, "latency_ms": None, "message": "not configured"}
    up = upstox.health_check() if upstox.configured() else {"ok": False, "latency_ms": None, "message": "not configured"}
    ag = angel.health_check() if angel.configured() else {"ok": False, "latency_ms": None, "message": "not configured"}
    return {"free": free, "upstox": up, "angelone": ag, "dhan": dh, "active": config_service.get_provider()}

