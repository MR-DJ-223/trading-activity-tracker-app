"""DhanHQ v2 REST client - READ-ONLY market data (quotes, candles, option chain, profile).

Deliberately contains NO order placement / modification / cancellation methods.
The access token is sent only in the 'access-token' header and never logged or echoed.
"""
import logging
import time
from datetime import timedelta
from typing import Dict, List, Optional

import numpy as np
import pandas as pd
import requests

from clients.custom_client_exception import CustomClientException
from clients.http_base import RateLimiter, to_float, verify_ssl
from common import constants
from util.environment_util import get_environment_variable, read_vault_secret_or_environment_variable
from util.time_util import IST, now_ist, parse_date, today_ist

log = logging.getLogger("app")

SEGMENT_INDEX = "IDX_I"


class DhanClient:
    provider = constants.PROVIDER_DHAN
    # Dhan limits: quotes 1/s, option chain 1 per 3 s, data APIs 5/s
    _limits = {"quote": RateLimiter(1.05), "oc": RateLimiter(3.1), "data": RateLimiter(0.25), "misc": RateLimiter(0.1)}

    def __init__(self, client_id: Optional[str] = None, access_token: Optional[str] = None,
                 base_url: Optional[str] = None, timeout: int = 10):
        self.client_id = client_id if client_id is not None else read_vault_secret_or_environment_variable(constants.ENV_PARAMETER_DHAN_CLIENT_ID)
        self.access_token = access_token if access_token is not None else read_vault_secret_or_environment_variable(constants.ENV_PARAMETER_DHAN_ACCESS_TOKEN)
        self.base_url = (base_url or get_environment_variable(constants.ENV_PARAMETER_DHAN_BASE_URL, constants.ENV_DEFAULT_DHAN_BASE_URL)).rstrip("/")
        self.timeout = timeout
        self.verify = verify_ssl()
        self.session = requests.Session()

    @classmethod
    def from_env(cls) -> "DhanClient":
        return cls()

    def configured(self) -> bool:
        return bool(self.client_id and self.access_token)

    def __repr__(self) -> str:  # never expose the token
        return "DhanClient(client_id=%s, configured=%s)" % (mask_value(self.client_id), self.configured())

    # ------------------------------------------------------------------ transport
    def _headers(self) -> dict:
        return {"access-token": self.access_token or "", "client-id": self.client_id or "",
                "Content-Type": "application/json", "Accept": "application/json"}

    def _request(self, method: str, path: str, body: Optional[dict] = None, group: str = "data"):
        if not self.configured():
            raise CustomClientException(401, "Dhan credentials are not configured", "Dhan")
        type(self)._limits[group].wait()
        try:
            r = self.session.request(method, self.base_url + path, json=body, headers=self._headers(),
                                     timeout=self.timeout, verify=self.verify)
        except Exception as exc:
            raise CustomClientException(0, "Dhan %s request failed: %s" % (path, type(exc).__name__), "Dhan")
        payload = None
        try:
            payload = r.json()
        except ValueError:
            payload = None
        if r.status_code != 200:
            code, msg = _dhan_error(payload)
            raise CustomClientException(r.status_code, "Dhan %s failed (%s): %s" % (path, code or r.status_code, msg), "Dhan")
        if isinstance(payload, dict) and str(payload.get("status", "")).lower() == "failure":
            code, msg = _dhan_error(payload)
            raise CustomClientException(502, "Dhan %s failed (%s): %s" % (path, code or "failure", msg), "Dhan")
        if payload is None:
            raise CustomClientException(502, "Dhan %s returned non-JSON" % path, "Dhan")
        return payload

    @staticmethod
    def security_id(symbol: str) -> int:
        override = get_environment_variable("DHAN_SECURITY_ID_%s" % symbol)
        if override and override.isdigit():
            return int(override)
        sid = constants.SYMBOLS[symbol].get("dhan_id")
        if not sid:
            raise CustomClientException(400, "No Dhan security id for %s" % symbol, "Dhan")
        return int(sid)

    # ------------------------------------------------------------------ quotes
    def get_quotes(self, symbols: List[str]) -> Dict[str, dict]:
        ids = {self.security_id(s): s for s in symbols}
        payload = self._request("POST", "/marketfeed/quote", {SEGMENT_INDEX: list(ids.keys())}, group="quote")
        block = ((payload.get("data") or {}).get(SEGMENT_INDEX)) or {}
        out: Dict[str, dict] = {}
        for sid, sym in ids.items():
            row = block.get(str(sid)) or block.get(sid)
            if not row:
                continue
            ltp = to_float(row.get("last_price"))
            ohlc = row.get("ohlc") or {}
            net = to_float(row.get("net_change"))
            prev = (ltp - net) if (ltp is not None and net is not None) else to_float(ohlc.get("close"))
            change = (ltp - prev) if (ltp is not None and prev) else None
            out[sym] = {
                "symbol": sym, "name": constants.SYMBOLS[sym]["name"], "ltp": ltp, "open": to_float(ohlc.get("open")),
                "high": to_float(ohlc.get("high")), "low": to_float(ohlc.get("low")), "prev_close": prev,
                "change": change, "pct_change": (change / prev * 100.0) if (change is not None and prev) else None,
                "timestamp": row.get("last_trade_time"), "source": "DhanHQ marketfeed", "provider": self.provider,
            }
        if not out:
            raise CustomClientException(502, "Dhan returned no quotes", "Dhan")
        return out

    def get_quote(self, symbol: str) -> dict:
        q = self.get_quotes([symbol])
        if symbol not in q:
            raise CustomClientException(502, "Dhan returned no quote for %s" % symbol, "Dhan")
        return q[symbol]

    # ------------------------------------------------------------------ candles
    def get_intraday_candles(self, symbol: str, interval: str = "5m", period: str = "5d") -> pd.DataFrame:
        minutes = "".join(ch for ch in interval if ch.isdigit()) or "5"
        days = int("".join(ch for ch in period if ch.isdigit()) or 5)
        lookback = min(89, max(2, int(days * 1.5) + 2))
        end = now_ist()
        start = end - timedelta(days=lookback)
        body = {"securityId": str(self.security_id(symbol)), "exchangeSegment": SEGMENT_INDEX, "instrument": "INDEX",
                "interval": minutes, "oi": False, "fromDate": start.strftime("%Y-%m-%d 09:15:00"),
                "toDate": end.strftime("%Y-%m-%d %H:%M:%S")}
        return _arrays_to_df(self._request("POST", "/charts/intraday", body, group="data"), intraday=True)

    def get_daily_candles(self, symbol: str, period: str = "5y") -> pd.DataFrame:
        years = int("".join(ch for ch in period if ch.isdigit()) or 5) if period.endswith("y") else 1
        end = today_ist() + timedelta(days=1)
        start = end - timedelta(days=int(365.25 * years))
        body = {"securityId": str(self.security_id(symbol)), "exchangeSegment": SEGMENT_INDEX, "instrument": "INDEX",
                "expiryCode": 0, "oi": False, "fromDate": start.isoformat(), "toDate": end.isoformat()}
        return _arrays_to_df(self._request("POST", "/charts/historical", body, group="data"), intraday=False)

    # ------------------------------------------------------------------ options
    def get_expiries(self, symbol: str) -> List[str]:
        payload = self._request("POST", "/optionchain/expirylist",
                                {"UnderlyingScrip": self.security_id(symbol), "UnderlyingSeg": SEGMENT_INDEX}, group="oc")
        out = []
        for x in payload.get("data") or []:
            d = parse_date(str(x))
            if d:
                out.append(d.isoformat())
        return sorted(out)

    def get_option_chain(self, symbol: str, expiry: Optional[str] = None) -> dict:
        expiries = self.get_expiries(symbol)
        if not expiries:
            raise CustomClientException(502, "Dhan returned no expiries for %s" % symbol, "Dhan")
        chosen = expiry if expiry in expiries else next((e for e in expiries if e >= today_ist().isoformat()), expiries[0])
        payload = self._request("POST", "/optionchain", {"UnderlyingScrip": self.security_id(symbol),
                                                         "UnderlyingSeg": SEGMENT_INDEX, "Expiry": chosen}, group="oc")
        data = payload.get("data") or {}
        strikes = []
        for k, row in (data.get("oc") or {}).items():
            strike = to_float(k)
            if strike is None:
                continue
            strikes.append({"strike": strike, "ce": _dhan_leg(row.get("ce")), "pe": _dhan_leg(row.get("pe"))})
        strikes.sort(key=lambda r: r["strike"])
        return {"symbol": symbol, "spot": to_float(data.get("last_price")), "expiry": chosen, "expiries": expiries,
                "timestamp": now_ist().strftime("%d-%b-%Y %H:%M:%S"), "source": "DhanHQ optionchain", "oi_unit": "shares",
                "available": len(strikes) > 0, "strikes": strikes}

    # ------------------------------------------------------------------ account
    def profile(self) -> dict:
        p = self._request("GET", "/profile", group="misc")
        return {"client_id": mask_value(str(p.get("dhanClientId") or self.client_id or "")),
                "token_validity": p.get("tokenValidity"), "active_segment": p.get("activeSegment"),
                "data_plan": p.get("dataPlan"), "data_validity": p.get("dataValidity")}

    def health_check(self) -> dict:
        start = time.perf_counter()
        try:
            prof = self.profile()
            return {"ok": True, "latency_ms": int((time.perf_counter() - start) * 1000), "message": "Dhan token valid", "profile": prof}
        except CustomClientException as exc:
            return {"ok": False, "latency_ms": int((time.perf_counter() - start) * 1000), "message": str(exc)}


# ---------------------------------------------------------------------- helpers (pure)

def mask_value(value: Optional[str]) -> str:
    if not value:
        return ""
    v = str(value)
    return ("*" * max(0, len(v) - 4)) + v[-4:] if len(v) > 4 else "*" * len(v)


def _dhan_error(payload) -> tuple:
    if not isinstance(payload, dict):
        return None, "no details"
    code = payload.get("errorCode") or payload.get("errorType") or payload.get("status")
    msg = payload.get("errorMessage") or payload.get("remarks") or payload.get("message") or "no details"
    if isinstance(msg, dict):
        msg = msg.get("error_message") or str(msg)[:200]
    return code, str(msg)[:200]


def _dhan_leg(d: Optional[dict]) -> Optional[dict]:
    if not d:
        return None
    ltp = to_float(d.get("last_price"), 0.0)
    prev = to_float(d.get("previous_close_price"), 0.0)
    oi = to_float(d.get("oi"), 0.0)
    greeks = d.get("greeks") or {}
    return {"ltp": ltp, "bid": to_float(d.get("top_bid_price"), 0.0), "ask": to_float(d.get("top_ask_price"), 0.0),
            "bid_qty": to_float(d.get("top_bid_quantity"), 0.0), "ask_qty": to_float(d.get("top_ask_quantity"), 0.0),
            "oi": oi, "oi_chg": oi - to_float(d.get("previous_oi"), oi), "volume": to_float(d.get("volume"), 0.0),
            "iv": to_float(d.get("implied_volatility"), 0.0), "change": (ltp - prev) if prev else 0.0,
            "delta": to_float(greeks.get("delta")), "gamma": to_float(greeks.get("gamma")),
            "theta": to_float(greeks.get("theta")), "vega": to_float(greeks.get("vega"))}


def _arrays_to_df(payload: dict, intraday: bool) -> pd.DataFrame:
    data = payload.get("data") if isinstance(payload.get("data"), dict) else payload
    ts = data.get("timestamp") or data.get("start_Time") or []
    if not ts:
        return pd.DataFrame(columns=["timestamp", "open", "high", "low", "close", "volume"])
    df = pd.DataFrame({"timestamp": pd.to_datetime(np.asarray(ts, dtype="float64"), unit="s", utc=True),
                       "open": data.get("open"), "high": data.get("high"), "low": data.get("low"),
                       "close": data.get("close"), "volume": data.get("volume") or [0.0] * len(ts)})
    if intraday and len(df) > 10:
        # Some feeds return IST wall-clock encoded as UTC epoch; detect and correct (+05:30 shift).
        ist_minutes = df["timestamp"].dt.tz_convert(IST).dt.hour * 60 + df["timestamp"].dt.tz_convert(IST).dt.minute
        if float(((ist_minutes >= 14 * 60 + 40) & (ist_minutes <= 21 * 60 + 5)).mean()) > 0.9:
            df["timestamp"] = df["timestamp"] - pd.Timedelta(hours=5, minutes=30)
    return df.dropna(subset=["open", "high", "low", "close"]).reset_index(drop=True)
