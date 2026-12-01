"""Institutional & global sentiment inputs: global overnight cues (Yahoo), GIFT Nifty, FII/DII cash,
participant-wise F&O open interest and the trading-holiday master (NSE). Fetch + parse only."""
import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from typing import Dict, List, Optional

import pandas as pd

from clients.custom_client_exception import CustomClientException
from clients.nse_client import (NseClient, parse_fii_dii, parse_gift_nifty, parse_holidays, parse_index_futures,
                                parse_market_state, parse_participant_oi)
from clients.yahoo_client import YahooClient
from util.time_util import today_ist

log = logging.getLogger("app")


class GlobalSentimentClient:
    def __init__(self, nse: Optional[NseClient] = None, yahoo: Optional[YahooClient] = None, max_workers: int = 6):
        self.nse = nse or NseClient()
        self.yahoo = yahoo or YahooClient()
        self.max_workers = max(1, min(8, max_workers))

    @classmethod
    def from_env(cls) -> "GlobalSentimentClient":
        return cls()

    def get_daily_series(self, yahoo_symbols: List[str], range_: str = "2y") -> Dict[str, dict]:
        """{symbol: {"df": daily df with 'date' (exchange-local), "meta": {...}, "error": str|None}}"""
        def fetch(sym: str):
            try:
                df, meta = self.yahoo.chart(sym, "1d", range_)
                offset = int(meta.get("gmtoffset") or 0)
                if len(df):
                    local = df["timestamp"] + pd.Timedelta(seconds=offset)
                    df = df.assign(date=local.dt.date)
                    df = df.drop_duplicates(subset=["date"], keep="last").reset_index(drop=True)
                return sym, {"df": df, "meta": meta, "error": None}
            except CustomClientException as exc:
                return sym, {"df": None, "meta": {}, "error": str(exc)}
        out: Dict[str, dict] = {}
        with ThreadPoolExecutor(max_workers=self.max_workers, thread_name_prefix="qp-global") as pool:
            for sym, res in pool.map(fetch, yahoo_symbols):
                out[sym] = res
        return out

    def get_gift_nifty(self) -> dict:
        raw = self.nse.market_status()
        gift = parse_gift_nifty(raw)
        gift["market_state"] = parse_market_state(raw)
        try:
            gift["nse_futures"] = parse_index_futures(self.nse.index_futures())
        except CustomClientException as exc:
            gift["nse_futures"] = []
            gift["nse_futures_error"] = str(exc)
        return gift

    def get_fii_dii(self) -> dict:
        return parse_fii_dii(self.nse.fii_dii())

    def get_participant_oi(self, max_lookback_days: int = 8) -> dict:
        day = today_ist()
        last_error = None
        for _ in range(max_lookback_days):
            if day.weekday() < 5:
                try:
                    rows = parse_participant_oi(self.nse.participant_oi_csv(day))
                    if rows.get("FII"):
                        return {"date": day.isoformat(), "rows": rows, "source": "NSE participant-wise OI"}
                except CustomClientException as exc:
                    last_error = exc
            day = day - timedelta(days=1)
        raise last_error or CustomClientException(404, "Participant OI not found in the last %d days" % max_lookback_days, "NSE")

    def get_holidays(self) -> List[str]:
        return parse_holidays(self.nse.holidays(), "FO")
