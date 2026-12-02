"""Upstox v2/v3 REST client - READ-ONLY market data (quotes, intraday/daily candles, option chain).

Works with either the 1-year read-only Analytics Token (Developer Apps -> Analytics tab) or a
standard OAuth Access Token. Deliberately contains NO order placement / modification / cancellation
methods. The token is sent only in the Authorization Bearer header and never logged or echoed.
"""
import logging
import time
from datetime import timedelta
from typing import Dict, List, Optional
from urllib.parse import quote as url_quote

import pandas as pd
import requests

from clients.custom_client_exception import CustomClientException
from clients.http_base import RateLimiter, to_float, verify_ssl
from common import constants
from util.environment_util import get_environment_variable, read_vault_secret_or_environment_variable
from util.time_util import now_ist, parse_date, today_ist

log = logging.getLogger("app")


class UpstoxClient:
    provider = constants.PROVIDER_UPSTOX
    # Upstox allows up to 50 req/s; stay polite and well inside limits.
    _limits = {"quote": RateLimiter(0.15), "oc": RateLimiter(0.35), "data": RateLimiter(0.20), "misc": RateLimiter(0.15)}

    def __init__(self, access_token: Optional[str] = None, base_url: Optional[str] = None, timeout: int = 15):
        self.access_token = access_token if access_token is not None else read_vault_secret_or_environment_variable(
            constants.ENV_PARAMETER_UPSTOX_ACCESS_TOKEN)
        self.base_url = (base_url or get_environment_variable(
            constants.ENV_PARAMETER_UPSTOX_BASE_URL, constants.ENV_DEFAULT_UPSTOX_BASE_URL)).rstrip("/")
        self.timeout = timeout
        self.verify = verify_ssl()
        self.session = requests.Session()

    @classmethod
    def from_env(cls) -> "UpstoxClient":
        return cls()

    def configured(self) -> bool:
        return bool(self.access_token and self.access_token.strip())

    def __repr__(self) -> str:
        return "UpstoxClient(configured=%s)" % self.configured()

    # ------------------------------------------------------------------ transport
    def _headers(self) -> dict:
        return {
            "Authorization": "Bearer %s" % (self.access_token or ""),
            "Accept": "application/json",
            "Content-Type": "application/json",
        }

    def _get(self, path: str, params: Optional[dict] = None, group: str = "data") -> dict:
        if not self.configured():
            raise CustomClientException(401, "Upstox access token is not configured", "Upstox")
        type(self)._limits[group].wait()
        try:
            r = self.session.get(self.base_url + path, params=params, headers=self._headers(),
                                 timeout=self.timeout, verify=self.verify)
        except Exception as exc:
            raise CustomClientException(0, "Upstox %s request failed: %s" % (path, type(exc).__name__), "Upstox")
        payload = None
        try:
            payload = r.json()
        except ValueError:
            payload = None
        if r.status_code != 200:
            msg = _upstox_error(payload)
            raise CustomClientException(r.status_code, "Upstox %s failed (%d): %s" % (path, r.status_code, msg), "Upstox")
        if isinstance(payload, dict) and str(payload.get("status", "")).lower() == "error":
            raise CustomClientException(502, "Upstox %s failed: %s" % (path, _upstox_error(payload)), "Upstox")
        if not isinstance(payload, dict):
            raise CustomClientException(502, "Upstox %s returned non-JSON" % path, "Upstox")
        return payload

    @staticmethod
    def instrument_key(symbol: str) -> str:
        key = constants.SYMBOLS.get(symbol, {}).get("upstox_key")
        if not key:
            raise CustomClientException(400, "No Upstox instrument key for %s" % symbol, "Upstox")
        return key

    # ------------------------------------------------------------------ quotes
    def get_quotes(self, symbols: List[str]) -> Dict[str, dict]:
        keys = {self.instrument_key(s): s for s in symbols}
        payload = self._get("/v2/market-quote/quotes", params={"instrument_key": ",".join(keys.keys())}, group="quote")
        data = payload.get("data") or {}
        out: Dict[str, dict] = {}
        for _, row in data.items():
            if not isinstance(row, dict):
                continue
            token = row.get("instrument_token")
            sym = keys.get(token)
            if not sym:
                # Upstox keys responses as "NSE_INDEX:Nifty 50" (colon) while instrument_token uses "|"
                for k, s in keys.items():
                    if token == k or (row.get("symbol") and k.split("|", 1)[-1].lower() == str(row.get("symbol")).lower()):
                        sym = s
                        break
            if not sym:
                continue
            ltp = to_float(row.get("last_price"))
            ohlc = row.get("ohlc") or {}
            prev = to_float(ohlc.get("close"))
            net = to_float(row.get("net_change"))
            if prev is None and ltp is not None and net is not None:
                prev = ltp - net
            change = net if net is not None else ((ltp - prev) if (ltp is not None and prev) else None)
            out[sym] = {
                "symbol": sym,
                "name": constants.SYMBOLS[sym]["name"],
                "ltp": ltp,
                "open": to_float(ohlc.get("open")),
                "high": to_float(ohlc.get("high")),
                "low": to_float(ohlc.get("low")),
                "prev_close": prev,
                "change": change,
                "pct_change": (change / prev * 100.0) if (change is not None and prev) else None,
                "timestamp": row.get("timestamp") or now_ist().strftime("%d-%b-%Y %H:%M:%S"),
                "source": "Upstox market-quote",
                "provider": self.provider,
            }
        if not out:
            raise CustomClientException(502, "Upstox returned no quotes", "Upstox")
        return out

    def get_quote(self, symbol: str) -> dict:
        q = self.get_quotes([symbol])
        if symbol not in q:
            raise CustomClientException(502, "Upstox returned no quote for %s" % symbol, "Upstox")
        return q[symbol]

    # ------------------------------------------------------------------ candles (V3)
    def get_intraday_candles(self, symbol: str, interval: str = "5m", period: str = "5d") -> pd.DataFrame:
        minutes = "".join(ch for ch in interval if ch.isdigit()) or "5"
        days = int("".join(ch for ch in period if ch.isdigit()) or 5)
        key_enc = url_quote(self.instrument_key(symbol), safe="")
        end = today_ist()
        lookback = max(5, int(days * 1.5) + 3)
        start = end - timedelta(days=lookback)
        frames: List[pd.DataFrame] = []
        # V3 historical minute candles allow 1 month per request; chunk in 28-day windows.
        cur_end = end
        while cur_end >= start:
            cur_start = max(start, cur_end - timedelta(days=27))
            path = "/v3/historical-candle/%s/minutes/%s/%s/%s" % (
                key_enc, minutes, cur_end.isoformat(), cur_start.isoformat())
            try:
                payload = self._get(path, group="data")
                df_chunk = parse_upstox_candles(payload)
                if len(df_chunk):
                    frames.append(df_chunk)
            except CustomClientException as exc:
                if not frames:
                    raise
                log.debug("Upstox intraday chunk %s..%s skipped: %s", cur_start, cur_end, exc)
            cur_end = cur_start - timedelta(days=1)
        # Merge today's live intraday bars
        try:
            intra = self._get("/v3/historical-candle/intraday/%s/minutes/%s" % (key_enc, minutes), group="data")
            df_today = parse_upstox_candles(intra)
            if len(df_today):
                frames.append(df_today)
        except CustomClientException as exc:
            log.debug("Upstox today intraday skipped: %s", exc)
        if not frames:
            return pd.DataFrame(columns=["timestamp", "open", "high", "low", "close", "volume"])
        out = pd.concat(frames, ignore_index=True)
        return out.sort_values("timestamp").drop_duplicates(subset=["timestamp"], keep="last").reset_index(drop=True)

    def get_daily_candles(self, symbol: str, period: str = "5y") -> pd.DataFrame:
        years = int("".join(ch for ch in period if ch.isdigit()) or 5) if period.endswith("y") else 1
        key_enc = url_quote(self.instrument_key(symbol), safe="")
        end = today_ist()
        start = end - timedelta(days=int(365.25 * years))
        path = "/v3/historical-candle/%s/days/1/%s/%s" % (key_enc, end.isoformat(), start.isoformat())
        return parse_upstox_candles(self._get(path, group="data"))

    # ------------------------------------------------------------------ options
    def get_expiries(self, symbol: str) -> List[str]:
        payload = self._get("/v2/option/contract", params={"instrument_key": self.instrument_key(symbol)}, group="oc")
        expiries = set()
        for row in payload.get("data") or []:
            d = parse_date(str(row.get("expiry") or ""))
            if d:
                expiries.add(d.isoformat())
        return sorted(expiries)

    def get_option_chain(self, symbol: str, expiry: Optional[str] = None) -> dict:
        expiries = self.get_expiries(symbol)
        if not expiries:
            raise CustomClientException(502, "Upstox returned no expiries for %s" % symbol, "Upstox")
        chosen = expiry if expiry in expiries else next((e for e in expiries if e >= today_ist().isoformat()), expiries[0])
        payload = self._get("/v2/option/chain",
                            params={"instrument_key": self.instrument_key(symbol), "expiry_date": chosen},
                            group="oc")
        return parse_upstox_option_chain(payload, symbol, chosen, expiries)

    # ------------------------------------------------------------------ health
    def health_check(self) -> dict:
        start = time.perf_counter()
        if not self.configured():
            return {"ok": False, "latency_ms": None, "message": "not configured"}
        # Analytics tokens may not have /v2/user/profile scope; fall back to a NIFTY quote check.
        try:
            prof = self._get("/v2/user/profile", group="misc").get("data") or {}
            return {
                "ok": True,
                "latency_ms": int((time.perf_counter() - start) * 1000),
                "message": "Upstox token valid",
                "profile": {"user_name": prof.get("user_name"), "broker": prof.get("broker"),
                            "exchanges": prof.get("exchanges")},
            }
        except CustomClientException as prof_exc:
            try:
                quotes = self.get_quotes(["NIFTY"])
                return {
                    "ok": True,
                    "latency_ms": int((time.perf_counter() - start) * 1000),
                    "message": "Upstox Analytics token valid (read-only)",
                    "profile": {"token_type": "analytics_readonly", "nifty_ltp": quotes["NIFTY"].get("ltp")},
                }
            except CustomClientException:
                return {"ok": False, "latency_ms": int((time.perf_counter() - start) * 1000), "message": str(prof_exc)}


# ---------------------------------------------------------------------- pure parsers

def _upstox_error(payload) -> str:
    if not isinstance(payload, dict):
        return "no details"
    errs = payload.get("errors")
    if isinstance(errs, list) and errs:
        first = errs[0] if isinstance(errs[0], dict) else {"message": str(errs[0])}
        code = first.get("errorCode") or first.get("code") or ""
        msg = first.get("message") or str(first)
        return ("%s: %s" % (code, msg) if code else msg)[:200]
    return str(payload.get("message") or "no details")[:200]


def parse_upstox_candles(payload: dict) -> pd.DataFrame:
    candles = ((payload or {}).get("data") or {}).get("candles") or []
    if not candles:
        return pd.DataFrame(columns=["timestamp", "open", "high", "low", "close", "volume"])
    rows = []
    for c in candles:
        if not isinstance(c, (list, tuple)) or len(c) < 5:
            continue
        rows.append({
            "timestamp": c[0],
            "open": to_float(c[1]),
            "high": to_float(c[2]),
            "low": to_float(c[3]),
            "close": to_float(c[4]),
            "volume": to_float(c[5], 0.0) if len(c) > 5 else 0.0,
        })
    df = pd.DataFrame(rows)
    if len(df) == 0:
        return pd.DataFrame(columns=["timestamp", "open", "high", "low", "close", "volume"])
    df["timestamp"] = pd.to_datetime(df["timestamp"], errors="coerce", utc=True)
    return df.dropna(subset=["timestamp", "open", "high", "low", "close"]).sort_values("timestamp").reset_index(drop=True)


def _upstox_leg(side_obj: Optional[dict]) -> Optional[dict]:
    if not isinstance(side_obj, dict):
        return None
    md = side_obj.get("market_data") or {}
    gr = side_obj.get("option_greeks") or {}
    ltp = to_float(md.get("ltp"), 0.0)
    prev = to_float(md.get("close_price"), 0.0)
    oi = to_float(md.get("oi"), 0.0)
    prev_oi = to_float(md.get("prev_oi"), oi)
    return {
        "ltp": ltp,
        "bid": to_float(md.get("bid_price"), 0.0),
        "ask": to_float(md.get("ask_price"), 0.0),
        "bid_qty": to_float(md.get("bid_qty"), 0.0),
        "ask_qty": to_float(md.get("ask_qty"), 0.0),
        "oi": oi,
        "oi_chg": oi - prev_oi,
        "volume": to_float(md.get("volume"), 0.0),
        "iv": to_float(gr.get("iv"), 0.0),
        "change": (ltp - prev) if prev else 0.0,
        "delta": to_float(gr.get("delta")),
        "gamma": to_float(gr.get("gamma")),
        "theta": to_float(gr.get("theta")),
        "vega": to_float(gr.get("vega")),
    }


def parse_upstox_option_chain(payload: dict, symbol: str, expiry_iso: str, expiries: List[str]) -> dict:
    rows = (payload or {}).get("data") or []
    strikes = []
    spot = None
    for row in rows:
        if not isinstance(row, dict):
            continue
        if spot is None:
            spot = to_float(row.get("underlying_spot_price"))
        k = to_float(row.get("strike_price"))
        if k is None:
            continue
        strikes.append({
            "strike": k,
            "ce": _upstox_leg(row.get("call_options")),
            "pe": _upstox_leg(row.get("put_options")),
        })
    strikes.sort(key=lambda r: r["strike"])
    return {
        "symbol": symbol,
        "spot": spot,
        "expiry": expiry_iso,
        "expiries": expiries,
        "timestamp": now_ist().strftime("%d-%b-%Y %H:%M:%S"),
        "source": "Upstox option/chain",
        "oi_unit": "shares",
        "available": len(strikes) > 0,
        "strikes": strikes,
    }
