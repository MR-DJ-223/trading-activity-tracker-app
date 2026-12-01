"""Yahoo Finance chart API (OHLCV for Indian indices and global cues) with a yfinance fallback."""
import logging
import threading
from typing import Optional, Tuple
from urllib.parse import quote

import pandas as pd

from clients.custom_client_exception import CustomClientException
from clients.http_base import RateLimiter, default_timeout, new_session, verify_ssl
from common import constants
from util.environment_util import get_environment_variable

log = logging.getLogger("app")

_EMPTY_COLS = ["timestamp", "open", "high", "low", "close", "volume"]


def _empty() -> pd.DataFrame:
    return pd.DataFrame(columns=_EMPTY_COLS)


class YahooClient:
    _limiter = RateLimiter(0.12)
    _local = threading.local()

    def __init__(self, base_url: Optional[str] = None, timeout: Optional[int] = None, allow_yfinance: bool = True):
        self.base_url = (base_url or get_environment_variable(constants.ENV_PARAMETER_YAHOO_CHART_URL, constants.ENV_DEFAULT_YAHOO_CHART_URL)).rstrip("/")
        self.timeout = timeout or default_timeout()
        self.verify = verify_ssl()
        self.allow_yfinance = allow_yfinance

    @classmethod
    def from_env(cls) -> "YahooClient":
        return cls()

    def _session(self):
        s = getattr(type(self)._local, "session", None)
        if s is None:
            s = new_session(referer="https://finance.yahoo.com/")
            type(self)._local.session = s
        return s

    def chart(self, symbol: str, interval: str = "5m", range_: str = "5d") -> Tuple[pd.DataFrame, dict]:
        """Returns (df[timestamp(UTC tz-aware), open, high, low, close, volume], meta)."""
        errors = []
        hosts = [self.base_url]
        if "query1." in self.base_url:
            hosts.append(self.base_url.replace("query1.", "query2."))
        for host in hosts:
            try:
                return self._chart_rest(host, symbol, interval, range_)
            except CustomClientException as exc:
                errors.append(str(exc))
        if self.allow_yfinance:
            try:
                return self._chart_yfinance(symbol, interval, range_)
            except Exception as exc:
                errors.append("yfinance: %s" % type(exc).__name__)
        raise CustomClientException(502, "Yahoo %s %s/%s failed (%s)" % (symbol, interval, range_, "; ".join(errors)[:300]), "Yahoo")

    def _chart_rest(self, host: str, symbol: str, interval: str, range_: str) -> Tuple[pd.DataFrame, dict]:
        type(self)._limiter.wait()
        url = "%s/%s" % (host, quote(symbol, safe=""))
        try:
            r = self._session().get(url, params={"interval": interval, "range": range_, "includePrePost": "false"},
                                    timeout=self.timeout, verify=self.verify)
        except Exception as exc:
            raise CustomClientException(0, "Yahoo request failed: %s" % type(exc).__name__, "Yahoo")
        if r.status_code != 200:
            raise CustomClientException(r.status_code, "Yahoo returned %d" % r.status_code, "Yahoo")
        try:
            payload = r.json()
            result = (payload.get("chart") or {}).get("result") or []
        except ValueError:
            raise CustomClientException(502, "Yahoo returned non-JSON", "Yahoo")
        if not result:
            err = ((payload.get("chart") or {}).get("error") or {}).get("description") or "no data"
            raise CustomClientException(404, "Yahoo: %s" % err, "Yahoo")
        res = result[0]
        meta = res.get("meta") or {}
        ts = res.get("timestamp") or []
        q = ((res.get("indicators") or {}).get("quote") or [{}])[0]
        if not ts or not q:
            return _empty(), meta
        df = pd.DataFrame({
            "timestamp": pd.to_datetime(ts, unit="s", utc=True),
            "open": q.get("open"), "high": q.get("high"), "low": q.get("low"),
            "close": q.get("close"), "volume": q.get("volume"),
        })
        df = df.dropna(subset=["open", "high", "low", "close"]).reset_index(drop=True)
        df["volume"] = pd.to_numeric(df["volume"], errors="coerce").fillna(0.0)
        return df, meta

    def _chart_yfinance(self, symbol: str, interval: str, range_: str) -> Tuple[pd.DataFrame, dict]:
        import yfinance as yf  # heavy import, only when needed
        hist = yf.Ticker(symbol).history(period=range_, interval=interval, auto_adjust=False, actions=False)
        if hist is None or hist.empty:
            raise CustomClientException(404, "yfinance returned no rows", "Yahoo")
        idx = hist.index
        idx = idx.tz_localize("UTC") if idx.tz is None else idx.tz_convert("UTC")
        df = pd.DataFrame({
            "timestamp": idx, "open": hist["Open"].to_numpy(), "high": hist["High"].to_numpy(),
            "low": hist["Low"].to_numpy(), "close": hist["Close"].to_numpy(),
            "volume": hist["Volume"].to_numpy() if "Volume" in hist else 0.0,
        }).dropna(subset=["open", "high", "low", "close"]).reset_index(drop=True)
        offset = hist.index[-1].utcoffset() if hist.index.tz is not None else None
        meta = {"symbol": symbol, "source": "yfinance", "gmtoffset": int(offset.total_seconds()) if offset is not None else 0}
        if len(df):
            meta["regularMarketPrice"] = float(df["close"].iloc[-1])
        return df, meta


def quote_from_meta(meta: dict) -> dict:
    """Best-effort quote from chart meta (used only when an exchange source is unavailable)."""
    ltp = meta.get("regularMarketPrice")
    prev = meta.get("previousClose") or meta.get("chartPreviousClose")
    change = (ltp - prev) if (ltp is not None and prev) else None
    return {"ltp": ltp, "open": meta.get("regularMarketOpen"), "high": meta.get("regularMarketDayHigh"),
            "low": meta.get("regularMarketDayLow"), "prev_close": prev, "change": change,
            "pct_change": (change / prev * 100.0) if (change is not None and prev) else None,
            "timestamp": meta.get("regularMarketTime"), "source": "Yahoo chart"}
