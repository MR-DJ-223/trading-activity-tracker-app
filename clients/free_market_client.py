"""Free data provider: NSE + BSE official public endpoints first, Yahoo Finance as the fallback.

Implements the provider interface shared with DhanClient:
get_quote / get_quotes / get_intraday_candles / get_daily_candles / get_expiries / get_option_chain / health_check
"""
import logging
import time
from typing import Dict, List, Optional

import pandas as pd

from clients.bse_client import BseClient
from clients.custom_client_exception import CustomClientException
from clients.nse_client import NseClient, parse_all_indices, parse_option_chain
from clients.yahoo_client import YahooClient, quote_from_meta
from common import constants
from util.time_util import parse_date, today_ist

log = logging.getLogger("app")


class FreeMarketClient:
    provider = constants.PROVIDER_FREE

    def __init__(self, nse: Optional[NseClient] = None, bse: Optional[BseClient] = None, yahoo: Optional[YahooClient] = None):
        self.nse = nse or NseClient()
        self.bse = bse or BseClient()
        self.yahoo = yahoo or YahooClient()

    @classmethod
    def from_env(cls) -> "FreeMarketClient":
        return cls()

    # ------------------------------------------------------------------ quotes
    def get_quotes(self, symbols: List[str]) -> Dict[str, dict]:
        out: Dict[str, dict] = {}
        nse_syms = [s for s in symbols if constants.SYMBOLS[s].get("nse_index")]
        if nse_syms:
            try:
                indices = parse_all_indices(self.nse.all_indices())
                for s in nse_syms:
                    q = indices.get(constants.SYMBOLS[s]["nse_index"])
                    if q and q.get("ltp"):
                        out[s] = dict(q, source="NSE allIndices")
            except CustomClientException as exc:
                log.warning("NSE quotes unavailable, using Yahoo: %s", exc)
        if "SENSEX" in symbols:
            try:
                out["SENSEX"] = self.bse.sensex_quote()
            except CustomClientException as exc:
                log.warning("BSE SENSEX quote unavailable, using Yahoo: %s", exc)
        for s in symbols:
            if s in out:
                continue
            try:
                df, meta = self.yahoo.chart(constants.SYMBOLS[s]["yahoo"], "5m", "1d")
                q = quote_from_meta(meta)
                if len(df):
                    q["open"] = q.get("open") or float(df["open"].iloc[0])
                    q["high"] = q.get("high") or float(df["high"].max())
                    q["low"] = q.get("low") or float(df["low"].min())
                    q["ltp"] = q.get("ltp") or float(df["close"].iloc[-1])
                if q.get("ltp"):
                    out[s] = q
            except CustomClientException as exc:
                log.warning("Yahoo quote for %s failed: %s", s, exc)
        for s, q in out.items():
            q.update({"symbol": s, "name": constants.SYMBOLS[s]["name"], "provider": self.provider})
        if not out:
            raise CustomClientException(502, "No free source returned quotes", "free")
        return out

    def get_quote(self, symbol: str) -> dict:
        quotes = self.get_quotes([symbol])
        if symbol not in quotes:
            raise CustomClientException(502, "No quote for %s" % symbol, "free")
        return quotes[symbol]

    # ------------------------------------------------------------------ candles
    def get_intraday_candles(self, symbol: str, interval: str = "5m", period: str = "5d") -> pd.DataFrame:
        df, _ = self.yahoo.chart(constants.SYMBOLS[symbol]["yahoo"], interval, period)
        return df

    def get_daily_candles(self, symbol: str, period: str = "5y") -> pd.DataFrame:
        df, _ = self.yahoo.chart(constants.SYMBOLS[symbol]["yahoo"], "1d", period)
        return df

    # ------------------------------------------------------------------ options
    def get_expiries(self, symbol: str) -> List[str]:
        spec = constants.SYMBOLS[symbol]
        if spec.get("nse_oc"):
            labels = self.nse.option_chain_expiries(spec["nse_oc"])
            return [d.isoformat() for d in (parse_date(x) for x in labels) if d]
        if spec.get("bse_scrip"):
            return self.bse.option_expiries(spec["bse_scrip"])
        return []

    def get_option_chain(self, symbol: str, expiry: Optional[str] = None) -> dict:
        spec = constants.SYMBOLS[symbol]
        if not spec.get("options"):
            return {"symbol": symbol, "available": False, "strikes": [], "source": "n/a"}
        if spec.get("nse_oc"):
            labels = self.nse.option_chain_expiries(spec["nse_oc"])
            dates = [(parse_date(x), x) for x in labels]
            dates = [(d, x) for d, x in dates if d]
            if not dates:
                raise CustomClientException(502, "NSE returned no expiries for %s" % symbol, "NSE")
            want = parse_date(expiry) if expiry else None
            chosen = next((x for d, x in dates if want and d == want), None)
            if chosen is None:
                chosen = next((x for d, x in dates if d >= today_ist()), dates[0][1])
            chain = parse_option_chain(self.nse.option_chain(spec["nse_oc"], chosen), symbol, chosen)
            chain["expiries"] = [d.isoformat() for d, _ in dates]
            return chain
        if spec.get("bse_scrip"):
            expiries = self.bse.option_expiries(spec["bse_scrip"])
            if not expiries:
                raise CustomClientException(502, "BSE returned no expiries for %s" % symbol, "BSE")
            chosen = expiry if expiry in expiries else next((e for e in expiries if e >= today_ist().isoformat()), expiries[0])
            chain = self.bse.option_chain(chosen, spec["bse_scrip"])
            chain["expiries"] = expiries
            return chain
        return {"symbol": symbol, "available": False, "strikes": [], "source": "n/a"}

    def health_check(self) -> dict:
        start = time.perf_counter()
        nse = self.nse.health_check()
        bse = self.bse.health_check()
        ok = nse["ok"] or bse["ok"]
        return {"ok": ok, "latency_ms": int((time.perf_counter() - start) * 1000),
                "message": "NSE: %s | BSE: %s" % ("ok" if nse["ok"] else nse["message"], "ok" if bse["ok"] else bse["message"]),
                "nse_latency_ms": nse["latency_ms"], "bse_latency_ms": bse["latency_ms"]}
