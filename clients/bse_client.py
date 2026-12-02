"""BSE public API (api.bseindia.com) - SENSEX quote and SENSEX option chain (best effort)."""
import logging
import re
import threading
import time
from typing import Dict, List, Optional
from urllib.parse import quote

from clients.custom_client_exception import CustomClientException
from clients.http_base import RateLimiter, default_timeout, new_session, to_float, verify_ssl
from common import constants
from util.environment_util import get_environment_variable
from util.time_util import parse_date

log = logging.getLogger("app")


class BseClient:
    _lock = threading.Lock()
    _limiter = RateLimiter(0.5)
    _blocked_until = 0.0
    _COOLDOWN_SEC = 600.0

    def __init__(self, base_url: Optional[str] = None, timeout: Optional[int] = None):
        self.base_url = (base_url or get_environment_variable(constants.ENV_PARAMETER_BSE_API_URL, constants.ENV_DEFAULT_BSE_API_URL)).rstrip("/")
        self.timeout = timeout or default_timeout()
        self.verify = verify_ssl()
        self.session = new_session(referer="https://www.bseindia.com/", origin="https://www.bseindia.com")

    @classmethod
    def from_env(cls) -> "BseClient":
        return cls()

    def _get_json(self, path: str):
        with type(self)._lock:
            now = time.monotonic()
            if now < type(self)._blocked_until:
                rem = int(type(self)._blocked_until - now)
                raise CustomClientException(403, "BSE in cooldown after 403 (%ds left)" % rem, "BSE")
            type(self)._limiter.wait()
            try:
                r = self.session.get(self.base_url + path, timeout=self.timeout, verify=self.verify)
            except Exception as exc:
                raise CustomClientException(0, "BSE request failed: %s" % type(exc).__name__, "BSE")
            if r.status_code == 403:
                type(self)._blocked_until = time.monotonic() + type(self)._COOLDOWN_SEC
        if r.status_code != 200:
            raise CustomClientException(r.status_code, "BSE returned %d" % r.status_code, "BSE")
        try:
            return r.json()
        except ValueError:
            raise CustomClientException(502, "BSE returned non-JSON content", "BSE")

    def sensex_quote(self) -> dict:
        raw = self._get_json("/RealTimeBseIndiaAPI/api/GetSensexData/w")
        row = raw[0] if isinstance(raw, list) and raw else (raw if isinstance(raw, dict) else {})
        ltp = to_float(row.get("ltp"))
        if ltp is None:
            raise CustomClientException(502, "BSE SENSEX quote missing ltp", "BSE")
        return {
            "ltp": ltp, "open": to_float(row.get("I_open")), "high": to_float(row.get("High")),
            "low": to_float(row.get("Low")), "prev_close": to_float(row.get("Prev_Close")),
            "change": to_float(row.get("chg")), "pct_change": to_float(row.get("perchg")),
            "timestamp": row.get("dttm"), "source": "BSE GetSensexData",
        }

    def option_expiries(self, scrip_cd: int = 1) -> List[str]:
        raw = self._get_json("/BseIndiaAPI/api/ddlExpiry_IV/w?ProductType=IO&scrip_cd=%d" % int(scrip_cd))
        out = []
        for row in (raw or {}).get("Table1") or []:
            d = parse_date(row.get("ExpiryDate") or "")
            if d:
                out.append(d.isoformat())
        return out

    def option_chain(self, expiry_iso: str, scrip_cd: int = 1) -> dict:
        d = parse_date(expiry_iso)
        label = d.strftime("%d %b %Y") if d else expiry_iso
        raw = self._get_json("/BseIndiaAPI/api/DerivOptionChain_IV/w?Expiry=%s&scrip_cd=%d&strprice=0" % (quote(label), int(scrip_cd)))
        return parse_bse_option_chain(raw, expiry_iso)

    def health_check(self) -> dict:
        start = time.perf_counter()
        try:
            self.sensex_quote()
            return {"ok": True, "latency_ms": int((time.perf_counter() - start) * 1000), "message": "BSE reachable"}
        except CustomClientException as exc:
            return {"ok": False, "latency_ms": int((time.perf_counter() - start) * 1000), "message": str(exc)}


# ---------------------------------------------------------------------- parser (pure, tolerant)

_FIELD_PATTERNS = [
    ("oi_chg", re.compile(r"(chng|chang|change).*(open_?interest|oi)", re.I)),
    ("oi", re.compile(r"open_?interest|^oi$", re.I)),
    ("volume", re.compile(r"vol", re.I)),
    ("iv", re.compile(r"^iv$|implied", re.I)),
    ("bid_qty", re.compile(r"(bid|buy).*(qty|quantity)", re.I)),
    ("ask_qty", re.compile(r"(offer|ask|sell).*(qty|quantity)", re.I)),
    ("bid", re.compile(r"bid|buy", re.I)),
    ("ask", re.compile(r"offer|ask|sell", re.I)),
    ("change", re.compile(r"^(net)?_?(chng|change)$", re.I)),
    ("ltp", re.compile(r"last|ltp", re.I)),
]


def _classify(name: str) -> Optional[str]:
    for key, pattern in _FIELD_PATTERNS:
        if pattern.search(name):
            return key
    return None


def parse_bse_option_chain(raw: dict, expiry_iso: str) -> dict:
    rows = (raw or {}).get("Table") or []
    strikes = []
    for row in rows:
        strike = None
        for k, v in row.items():
            if "strike" in k.lower():
                strike = to_float(v)
                if strike:
                    break
        if not strike:
            continue
        ce: Dict[str, float] = {}
        pe: Dict[str, float] = {}
        for k, v in row.items():
            if "strike" in k.lower():
                continue
            is_call = k.upper().startswith("C_")
            base = k[2:] if is_call else k
            field = _classify(base)
            if not field:
                continue
            target = ce if is_call else pe
            if field not in target:
                target[field] = to_float(v, 0.0)
        for leg in (ce, pe):
            for f in ("ltp", "bid", "ask", "bid_qty", "ask_qty", "oi", "oi_chg", "volume", "iv", "change"):
                leg.setdefault(f, 0.0)
        strikes.append({"strike": strike, "ce": ce or None, "pe": pe or None})
    strikes.sort(key=lambda r: r["strike"])
    asof = ((raw or {}).get("ASON") or {}).get("DT_TM")
    return {"symbol": "SENSEX", "spot": None, "expiry": expiry_iso, "expiries": [], "timestamp": asof,
            "source": "BSE DerivOptionChain", "oi_unit": "contracts", "available": len(strikes) > 0, "strikes": strikes}
