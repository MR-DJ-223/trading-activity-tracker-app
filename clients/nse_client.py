"""NSE public JSON endpoints (www.nseindia.com) - browser session with cookie warm-up.

Thin wrapper + pure parsers. No business rules, no DB access. All calls are serialised
through one shared session and spaced out so we never hammer NSE.
"""
import csv
import io
import logging
import threading
import time
from datetime import date
from typing import Any, Dict, List, Optional

from clients.custom_client_exception import CustomClientException
from clients.http_base import RateLimiter, default_timeout, new_session, to_float, verify_ssl
from common import constants
from util.environment_util import get_environment_variable
from util.time_util import parse_date

log = logging.getLogger("app")

_SESSION_TTL_SEC = 240


class NseClient:
    _lock = threading.RLock()
    _session = None
    _warmed_at = 0.0
    _limiter = RateLimiter(0.35)

    def __init__(self, base_url: Optional[str] = None, archives_url: Optional[str] = None, timeout: Optional[int] = None):
        self.base_url = (base_url or get_environment_variable(constants.ENV_PARAMETER_NSE_BASE_URL, constants.ENV_DEFAULT_NSE_BASE_URL)).rstrip("/")
        self.archives_url = (archives_url or get_environment_variable(constants.ENV_PARAMETER_NSE_ARCHIVES_URL, constants.ENV_DEFAULT_NSE_ARCHIVES_URL)).rstrip("/")
        self.timeout = timeout or default_timeout()
        self.verify = verify_ssl()

    @classmethod
    def from_env(cls) -> "NseClient":
        return cls()

    # ------------------------------------------------------------------ transport
    def _ensure_session(self, force: bool = False):
        cls = type(self)
        if force or cls._session is None or (time.monotonic() - cls._warmed_at) > _SESSION_TTL_SEC:
            s = new_session(referer=self.base_url + "/option-chain")
            try:
                s.get(self.base_url + "/option-chain", timeout=self.timeout, verify=self.verify,
                      headers={"Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"})
            except Exception as exc:
                raise CustomClientException(0, "NSE warm-up failed: %s" % type(exc).__name__, "NSE")
            cls._session = s
            cls._warmed_at = time.monotonic()
        return cls._session

    def _get(self, url: str, params: Optional[dict] = None, expect_json: bool = True) -> Any:
        with type(self)._lock:
            last_error = None
            for attempt in range(2):
                session = self._ensure_session(force=attempt > 0)
                type(self)._limiter.wait()
                try:
                    r = session.get(url, params=params, timeout=self.timeout, verify=self.verify)
                except Exception as exc:
                    last_error = CustomClientException(0, "NSE request failed: %s" % type(exc).__name__, "NSE")
                    continue
                if r.status_code in (401, 403):
                    last_error = CustomClientException(r.status_code, "NSE refused the request (%d)" % r.status_code, "NSE")
                    continue
                if r.status_code != 200:
                    raise CustomClientException(r.status_code, "NSE %s returned %d" % (url.rsplit("/", 1)[-1].split("?")[0], r.status_code), "NSE")
                if not expect_json:
                    return r.text
                try:
                    return r.json()
                except ValueError:
                    last_error = CustomClientException(502, "NSE returned non-JSON content", "NSE")
                    continue
            raise last_error or CustomClientException(0, "NSE request failed", "NSE")

    # ------------------------------------------------------------------ endpoints
    def all_indices(self) -> dict:
        return self._get(self.base_url + "/api/allIndices")

    def market_status(self) -> dict:
        return self._get(self.base_url + "/api/marketStatus")

    def option_chain_expiries(self, symbol: str) -> List[str]:
        raw = self._get(self.base_url + "/api/option-chain-contract-info", params={"symbol": symbol})
        return list(raw.get("expiryDates") or []) if isinstance(raw, dict) else []

    def option_chain(self, symbol: str, expiry: str) -> dict:
        """expiry in NSE format, e.g. 08-Dec-2026."""
        return self._get(self.base_url + "/api/option-chain-v3", params={"type": "Indices", "symbol": symbol, "expiry": expiry})

    def index_futures(self) -> dict:
        """NIFTY index futures (all listed expiries) - the like-for-like reference for GIFT Nifty."""
        return self._get(self.base_url + "/api/liveEquity-derivatives", params={"index": "nse50_fut"})

    def fii_dii(self) -> list:
        raw = self._get(self.base_url + "/api/fiidiiTradeReact")
        return raw if isinstance(raw, list) else []

    def holidays(self) -> dict:
        return self._get(self.base_url + "/api/holiday-master", params={"type": "trading"})

    def participant_oi_csv(self, day: date) -> str:
        url = "%s/content/nsccl/fao_participant_oi_%s.csv" % (self.archives_url, day.strftime("%d%m%Y"))
        return self._get(url, expect_json=False)

    def health_check(self) -> dict:
        start = time.perf_counter()
        try:
            self.market_status()
            return {"ok": True, "latency_ms": int((time.perf_counter() - start) * 1000), "message": "NSE reachable"}
        except CustomClientException as exc:
            return {"ok": False, "latency_ms": int((time.perf_counter() - start) * 1000), "message": str(exc)}


# ---------------------------------------------------------------------- parsers (pure)

def parse_all_indices(raw: dict) -> Dict[str, dict]:
    out: Dict[str, dict] = {}
    if not isinstance(raw, dict):
        return out
    ts = raw.get("timestamp")
    for row in raw.get("data") or []:
        name = row.get("index") or row.get("indexSymbol")
        if not name:
            continue
        last = to_float(row.get("last"))
        prev = to_float(row.get("previousClose"))
        out[name] = {
            "ltp": last, "open": to_float(row.get("open")), "high": to_float(row.get("high")),
            "low": to_float(row.get("low")), "prev_close": prev, "change": to_float(row.get("variation")),
            "pct_change": to_float(row.get("percentChange")), "year_high": to_float(row.get("yearHigh")),
            "year_low": to_float(row.get("yearLow")), "pe": to_float(row.get("pe")), "pb": to_float(row.get("pb")),
            "dy": to_float(row.get("dy")), "advances": to_float(row.get("advances")),
            "declines": to_float(row.get("declines")), "unchanged": to_float(row.get("unchanged")),
            "previous_day": row.get("previousDay"), "timestamp": ts,
        }
    return out


def _leg(d: Optional[dict]) -> Optional[dict]:
    if not d:
        return None
    return {
        "ltp": to_float(d.get("lastPrice"), 0.0), "bid": to_float(d.get("buyPrice1"), 0.0),
        "ask": to_float(d.get("sellPrice1"), 0.0), "bid_qty": to_float(d.get("buyQuantity1"), 0.0),
        "ask_qty": to_float(d.get("sellQuantity1"), 0.0), "oi": to_float(d.get("openInterest"), 0.0),
        "oi_chg": to_float(d.get("changeinOpenInterest"), 0.0), "volume": to_float(d.get("totalTradedVolume"), 0.0),
        "iv": to_float(d.get("impliedVolatility"), 0.0), "change": to_float(d.get("change"), 0.0),
    }


def parse_option_chain(raw: dict, symbol: str, expiry_label: str) -> dict:
    rec = (raw or {}).get("records") or {}
    rows = rec.get("data") or []
    exp_date = parse_date(expiry_label)
    strikes = []
    for row in rows:
        row_exp = parse_date(row.get("expiryDates") or row.get("expiryDate") or "")
        if exp_date and row_exp and row_exp != exp_date:
            continue
        k = to_float(row.get("strikePrice"))
        if k is None:
            continue
        strikes.append({"strike": k, "ce": _leg(row.get("CE")), "pe": _leg(row.get("PE"))})
    strikes.sort(key=lambda r: r["strike"])
    expiries = [d.isoformat() for d in (parse_date(x) for x in rec.get("expiryDates") or []) if d]
    return {
        "symbol": symbol, "spot": to_float(rec.get("underlyingValue")), "expiry": exp_date.isoformat() if exp_date else None,
        "expiries": expiries, "timestamp": rec.get("timestamp"), "source": "NSE option-chain-v3", "oi_unit": "contracts",
        "available": len(strikes) > 0, "strikes": strikes,
    }


def parse_fii_dii(raw: list) -> dict:
    out = {"date": None, "fii": None, "dii": None}
    for row in raw or []:
        cat = (row.get("category") or "").upper()
        entry = {"buy": to_float(row.get("buyValue")), "sell": to_float(row.get("sellValue")), "net": to_float(row.get("netValue"))}
        out["date"] = row.get("date") or out["date"]
        if cat.startswith("FII") or "FPI" in cat:
            out["fii"] = entry
        elif cat.startswith("DII"):
            out["dii"] = entry
    return out


_PARTICIPANT_COLS = {
    "future index long": "fut_idx_long", "future index short": "fut_idx_short",
    "future stock long": "fut_stk_long", "future stock short": "fut_stk_short",
    "option index call long": "opt_idx_call_long", "option index put long": "opt_idx_put_long",
    "option index call short": "opt_idx_call_short", "option index put short": "opt_idx_put_short",
    "total long contracts": "total_long", "total short contracts": "total_short",
}


def parse_participant_oi(text: str) -> Dict[str, Dict[str, float]]:
    out: Dict[str, Dict[str, float]] = {}
    lines = [ln for ln in (text or "").splitlines() if ln.strip()]
    header_idx = next((i for i, ln in enumerate(lines) if ln.lower().startswith("client type")), None)
    if header_idx is None:
        return out
    reader = csv.reader(io.StringIO("\n".join(lines[header_idx:])))
    header = [h.strip().lower() for h in next(reader)]
    for row in reader:
        if not row or not row[0].strip():
            continue
        name = row[0].strip().upper()
        vals = {}
        for i, h in enumerate(header[1:], start=1):
            key = _PARTICIPANT_COLS.get(h)
            if key and i < len(row):
                vals[key] = to_float(row[i], 0.0)
        out[name] = vals
    return out


def parse_holidays(raw: dict, segment: str = "FO") -> List[str]:
    rows = (raw or {}).get(segment) or (raw or {}).get("CM") or []
    days = []
    for row in rows:
        d = parse_date(row.get("tradingDate") or "")
        if d:
            days.append(d.isoformat())
    return sorted(set(days))


def parse_gift_nifty(raw: dict) -> dict:
    g = (raw or {}).get("giftnifty") or {}
    return {
        "available": bool(g.get("LASTPRICE")), "last": to_float(g.get("LASTPRICE")),
        "day_change": to_float(g.get("DAYCHANGE")), "pct_change": to_float(g.get("PERCHANGE")),
        "expiry": (parse_date(g.get("EXPIRYDATE") or "") or None) and parse_date(g.get("EXPIRYDATE")).isoformat(),
        "timestamp": g.get("TIMESTMP"), "contracts": to_float(g.get("CONTRACTSTRADED")), "source": "NSE marketStatus",
    }


def parse_index_futures(raw: dict) -> List[dict]:
    out = []
    for row in (raw or {}).get("data") or []:
        d = parse_date(row.get("expiryDate") or "")
        last = to_float(row.get("lastPrice"))
        if d and last:
            out.append({"symbol": row.get("underlying"), "expiry": d.isoformat(), "last": last,
                        "change": to_float(row.get("change")), "pct_change": to_float(row.get("pChange")),
                        "spot": to_float(row.get("underlyingValue")), "oi": to_float(row.get("openInterest")),
                        "timestamp": (raw or {}).get("timestamp")})
    out.sort(key=lambda x: x["expiry"])
    return out


def parse_market_state(raw: dict) -> dict:
    for m in (raw or {}).get("marketState") or []:
        if (m.get("market") or "").lower() == "capital market":
            return {"status": m.get("marketStatus"), "trade_date": m.get("tradeDate"), "message": m.get("marketStatusMessage"),
                    "nifty_last": to_float(m.get("last"))}
    return {}
