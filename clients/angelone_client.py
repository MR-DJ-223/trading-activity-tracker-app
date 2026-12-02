"""Angel One SmartAPI REST client - READ-ONLY market data (quotes, intraday/daily candles).

Uses pure-stdlib RFC-6238 TOTP (no extra pyotp dependency) to establish a daily JWT session via
loginByPassword. Deliberately contains NO order placement / modification / cancellation methods.
SmartAPI has no single unified option-chain endpoint with bid/ask + OI change, so option-chain calls
cleanly fall back to the free source via market_data_service._with_failover().
"""
import base64
import hashlib
import hmac
import logging
import struct
import threading
import time
from datetime import timedelta
from typing import Dict, List, Optional, Tuple

import pandas as pd
import requests

from clients.custom_client_exception import CustomClientException
from clients.http_base import RateLimiter, to_float, verify_ssl
from common import constants
from util.environment_util import get_environment_variable, read_vault_secret_or_environment_variable
from util.time_util import now_ist, today_ist

log = logging.getLogger("app")

_INTERVAL_MAP = {
    "1m": "ONE_MINUTE", "3m": "THREE_MINUTE", "5m": "FIVE_MINUTE",
    "10m": "TEN_MINUTE", "15m": "FIFTEEN_MINUTE", "30m": "THIRTY_MINUTE",
    "60m": "ONE_HOUR", "1h": "ONE_HOUR", "1d": "ONE_DAY",
}


def generate_totp(secret: str, for_time: Optional[int] = None, interval: int = 30, digits: int = 6) -> str:
    """Pure-stdlib RFC 6238 TOTP generator (compatible with Google Authenticator / Angel One)."""
    cleaned = "".join(ch for ch in (secret or "").strip().upper() if ch not in " -")
    if not cleaned:
        raise ValueError("empty TOTP secret")
    pad = "=" * ((8 - len(cleaned) % 8) % 8)
    key = base64.b32decode(cleaned + pad, casefold=True)
    counter = int((time.time() if for_time is None else for_time) // interval)
    msg = struct.pack(">Q", counter)
    digest = hmac.new(key, msg, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code = (struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF) % (10 ** digits)
    return str(code).zfill(digits)


class AngelOneClient:
    provider = constants.PROVIDER_ANGELONE
    _limits = {"quote": RateLimiter(0.35), "data": RateLimiter(0.40), "auth": RateLimiter(1.0)}
    _auth_lock = threading.Lock()
    _cached_jwt: Dict[Tuple[str, str], Tuple[str, float]] = {}

    def __init__(self, api_key: Optional[str] = None, client_code: Optional[str] = None,
                 pin: Optional[str] = None, totp_secret: Optional[str] = None,
                 base_url: Optional[str] = None, timeout: int = 15):
        self.api_key = api_key if api_key is not None else read_vault_secret_or_environment_variable(
            constants.ENV_PARAMETER_ANGEL_API_KEY)
        self.client_code = client_code if client_code is not None else read_vault_secret_or_environment_variable(
            constants.ENV_PARAMETER_ANGEL_CLIENT_CODE)
        self.pin = pin if pin is not None else read_vault_secret_or_environment_variable(
            constants.ENV_PARAMETER_ANGEL_PIN)
        self.totp_secret = totp_secret if totp_secret is not None else read_vault_secret_or_environment_variable(
            constants.ENV_PARAMETER_ANGEL_TOTP_SECRET)
        self.base_url = (base_url or get_environment_variable(
            constants.ENV_PARAMETER_ANGEL_BASE_URL, constants.ENV_DEFAULT_ANGEL_BASE_URL)).rstrip("/")
        self.timeout = timeout
        self.verify = verify_ssl()
        self.session = requests.Session()

    @classmethod
    def from_env(cls) -> "AngelOneClient":
        return cls()

    @classmethod
    def clear_session_cache(cls) -> None:
        with cls._auth_lock:
            cls._cached_jwt.clear()

    def configured(self) -> bool:
        return bool(self.api_key and self.client_code and self.pin and self.totp_secret)

    def __repr__(self) -> str:
        return "AngelOneClient(client_code=%s, configured=%s)" % (
            ("*" * max(0, len(self.client_code or "") - 3)) + (self.client_code or "")[-3:], self.configured())

    # ------------------------------------------------------------------ auth & transport
    def _base_headers(self, jwt: Optional[str] = None) -> dict:
        h = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "X-UserType": "USER",
            "X-SourceID": "WEB",
            "X-ClientLocalIP": "127.0.0.1",
            "X-ClientPublicIP": "127.0.0.1",
            "X-MACAddress": "00:00:00:00:00:00",
            "X-PrivateKey": self.api_key or "",
        }
        if jwt:
            h["Authorization"] = "Bearer %s" % jwt
        return h

    def _ensure_jwt(self, force: bool = False) -> str:
        if not self.configured():
            raise CustomClientException(401, "Angel One SmartAPI credentials are not configured", "AngelOne")
        cache_key = (self.api_key, self.client_code)
        with type(self)._auth_lock:
            cached = type(self)._cached_jwt.get(cache_key)
            if not force and cached and cached[1] > time.monotonic():
                return cached[0]
            type(self)._limits["auth"].wait()
            try:
                totp = generate_totp(self.totp_secret)
            except Exception as exc:
                raise CustomClientException(400, "Invalid Angel One TOTP secret: %s" % exc, "AngelOne")
            body = {"clientcode": self.client_code, "password": self.pin, "totp": totp}
            try:
                r = self.session.post(
                    self.base_url + "/rest/auth/angelbroking/user/v1/loginByPassword",
                    json=body, headers=self._base_headers(), timeout=self.timeout, verify=self.verify)
            except Exception as exc:
                raise CustomClientException(0, "Angel One login failed: %s" % type(exc).__name__, "AngelOne")
            payload = _safe_json(r)
            if r.status_code != 200 or not (isinstance(payload, dict) and payload.get("status")):
                msg = (payload or {}).get("message") if isinstance(payload, dict) else ("HTTP %d" % r.status_code)
                raise CustomClientException(r.status_code or 401, "Angel One login failed: %s" % str(msg)[:180], "AngelOne")
            jwt = ((payload.get("data") or {}).get("jwtToken") or "").strip()
            if jwt.lower().startswith("bearer "):
                jwt = jwt[7:].strip()
            if not jwt:
                raise CustomClientException(502, "Angel One login returned empty jwtToken", "AngelOne")
            # SmartAPI tokens stay valid until midnight; cache for 6 hours and re-auth automatically on 401/AG8001.
            type(self)._cached_jwt[cache_key] = (jwt, time.monotonic() + 6 * 3600)
            return jwt

    def _request(self, method: str, path: str, body: Optional[dict] = None, group: str = "data") -> dict:
        last_err = None
        for attempt in range(2):
            jwt = self._ensure_jwt(force=attempt > 0)
            type(self)._limits[group].wait()
            try:
                r = self.session.request(method, self.base_url + path, json=body,
                                         headers=self._base_headers(jwt), timeout=self.timeout, verify=self.verify)
            except Exception as exc:
                last_err = CustomClientException(0, "Angel One %s failed: %s" % (path, type(exc).__name__), "AngelOne")
                continue
            payload = _safe_json(r)
            code = str((payload or {}).get("errorcode") or (payload or {}).get("errorCode") or "")
            if r.status_code in (401, 403) or code in ("AG8001", "AG8002", "AG8003"):
                last_err = CustomClientException(401, "Angel One session expired (%s)" % (code or r.status_code), "AngelOne")
                continue
            if r.status_code != 200 or not isinstance(payload, dict):
                msg = (payload or {}).get("message") if isinstance(payload, dict) else ("HTTP %d" % r.status_code)
                raise CustomClientException(r.status_code, "Angel One %s failed: %s" % (path, str(msg)[:180]), "AngelOne")
            if payload.get("status") is False or payload.get("success") is False:
                msg = payload.get("message") or code or "failure"
                raise CustomClientException(502, "Angel One %s failed: %s" % (path, str(msg)[:180]), "AngelOne")
            return payload
        raise last_err or CustomClientException(401, "Angel One request failed", "AngelOne")

    @staticmethod
    def _token_info(symbol: str) -> Tuple[str, str]:
        spec = constants.SYMBOLS.get(symbol, {})
        exch, tok = spec.get("angel_exchange"), spec.get("angel_token")
        if not exch or not tok:
            raise CustomClientException(400, "No Angel One token for %s" % symbol, "AngelOne")
        return str(exch), str(tok)

    # ------------------------------------------------------------------ quotes
    def get_quotes(self, symbols: List[str]) -> Dict[str, dict]:
        exch_tokens: Dict[str, List[str]] = {}
        tok_to_sym: Dict[Tuple[str, str], str] = {}
        for s in symbols:
            exch, tok = self._token_info(s)
            exch_tokens.setdefault(exch, []).append(tok)
            tok_to_sym[(exch, tok)] = s
        payload = self._request("POST", "/rest/secure/angelbroking/market/v1/quote/",
                                body={"mode": "FULL", "exchangeTokens": exch_tokens}, group="quote")
        fetched = ((payload.get("data") or {}).get("fetched")) or []
        out: Dict[str, dict] = {}
        for row in fetched:
            exch = str(row.get("exchange") or "")
            tok = str(row.get("symbolToken") or "")
            sym = tok_to_sym.get((exch, tok))
            if not sym:
                continue
            ltp = to_float(row.get("ltp"))
            prev = to_float(row.get("close"))
            change = to_float(row.get("netChange"))
            if change is None and ltp is not None and prev:
                change = ltp - prev
            pct = to_float(row.get("percentChange"))
            if pct is None and change is not None and prev:
                pct = change / prev * 100.0
            out[sym] = {
                "symbol": sym,
                "name": constants.SYMBOLS[sym]["name"],
                "ltp": ltp,
                "open": to_float(row.get("open")),
                "high": to_float(row.get("high")),
                "low": to_float(row.get("low")),
                "prev_close": prev,
                "change": change,
                "pct_change": pct,
                "timestamp": row.get("exchFeedTime") or now_ist().strftime("%d-%b-%Y %H:%M:%S"),
                "source": "Angel One SmartAPI",
                "provider": self.provider,
            }
        if not out:
            raise CustomClientException(502, "Angel One returned no quotes", "AngelOne")
        return out

    def get_quote(self, symbol: str) -> dict:
        q = self.get_quotes([symbol])
        if symbol not in q:
            raise CustomClientException(502, "Angel One returned no quote for %s" % symbol, "AngelOne")
        return q[symbol]

    # ------------------------------------------------------------------ candles
    def get_intraday_candles(self, symbol: str, interval: str = "5m", period: str = "5d") -> pd.DataFrame:
        exch, tok = self._token_info(symbol)
        sm_int = _INTERVAL_MAP.get(interval.lower(), "FIVE_MINUTE")
        days = int("".join(ch for ch in period if ch.isdigit()) or 5)
        lookback = min(95, max(5, int(days * 1.5) + 2))
        end = now_ist()
        start = end - timedelta(days=lookback)
        body = {
            "exchange": exch,
            "symboltoken": tok,
            "interval": sm_int,
            "fromdate": start.strftime("%Y-%m-%d 09:15"),
            "todate": end.strftime("%Y-%m-%d %H:%M"),
        }
        return parse_angel_candles(self._request("POST", "/rest/secure/angelbroking/historical/v1/getCandleData",
                                                 body=body, group="data"))

    def get_daily_candles(self, symbol: str, period: str = "5y") -> pd.DataFrame:
        exch, tok = self._token_info(symbol)
        years = int("".join(ch for ch in period if ch.isdigit()) or 5) if period.endswith("y") else 1
        end = today_ist()
        start = end - timedelta(days=min(1950, int(365.25 * years)))
        body = {
            "exchange": exch,
            "symboltoken": tok,
            "interval": "ONE_DAY",
            "fromdate": start.strftime("%Y-%m-%d 09:15"),
            "todate": end.strftime("%Y-%m-%d 15:30"),
        }
        return parse_angel_candles(self._request("POST", "/rest/secure/angelbroking/historical/v1/getCandleData",
                                                 body=body, group="data"))

    # ------------------------------------------------------------------ options (fallback to free)
    def get_expiries(self, symbol: str) -> List[str]:
        raise CustomClientException(501, "Angel One SmartAPI has no unified option-chain endpoint", "AngelOne")

    def get_option_chain(self, symbol: str, expiry: Optional[str] = None) -> dict:
        raise CustomClientException(501, "Angel One SmartAPI has no unified option-chain endpoint (using free fallback)", "AngelOne")

    # ------------------------------------------------------------------ health
    def health_check(self) -> dict:
        start = time.perf_counter()
        if not self.configured():
            return {"ok": False, "latency_ms": None, "message": "not configured"}
        try:
            prof = self._request("GET", "/rest/secure/angelbroking/user/v1/getProfile", group="data").get("data") or {}
            return {
                "ok": True,
                "latency_ms": int((time.perf_counter() - start) * 1000),
                "message": "Angel One session valid",
                "profile": {"client_code": prof.get("clientcode") or self.client_code,
                            "name": prof.get("name"), "exchanges": prof.get("exchanges")},
            }
        except CustomClientException as exc:
            return {"ok": False, "latency_ms": int((time.perf_counter() - start) * 1000), "message": str(exc)}


# ---------------------------------------------------------------------- pure helpers

def _safe_json(resp):
    try:
        return resp.json()
    except ValueError:
        return None


def parse_angel_candles(payload: dict) -> pd.DataFrame:
    candles = (payload or {}).get("data") or []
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
