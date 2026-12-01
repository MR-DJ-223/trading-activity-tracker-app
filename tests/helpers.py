"""Synthetic market data and an isolated in-memory database for tests (no network, no real secrets)."""
import importlib
import math
from datetime import date, datetime, timedelta, timezone

import numpy as np
import pandas as pd

import tests  # path setup + network guard
from data import db
from service import config_service, market_data_service

IST = timezone(timedelta(hours=5, minutes=30))
TEST_DATA_DIR = tests._TMP


def fresh_db():
    """New empty in-memory SQLite database with all qp_ tables; clears service caches."""
    importlib.import_module("data.models")
    engine = db.configure("sqlite://")
    db.Base.metadata.create_all(engine)
    config_service._cache.update(values=None, version=None, checked=0.0)
    market_data_service.clear_cache()
    return engine


def trading_days(end: date, n: int):
    out, d = [], end
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d -= timedelta(days=1)
    return list(reversed(out))


def intraday_frame(sessions: int = 5, bars: int = 75, start_price: float = 25000.0, drift: float = 0.0,
                   vol: float = 0.0008, volume: bool = True, seed: int = 1, end: date = date(2026, 11, 27)) -> pd.DataFrame:
    """5-minute bars 09:15-15:25 IST for `sessions` trading days (UTC tz-aware timestamps, like the clients)."""
    rng = np.random.default_rng(seed)
    rows = []
    px = start_price
    for d in trading_days(end, sessions):
        for i in range(bars):
            t = datetime(d.year, d.month, d.day, 9, 15, tzinfo=IST) + timedelta(minutes=5 * i)
            ret = drift + vol * rng.standard_normal()
            o = px
            c = px * math.exp(ret)
            h = max(o, c) * (1 + abs(rng.normal(0, vol / 3)))
            l = min(o, c) * (1 - abs(rng.normal(0, vol / 3)))
            rows.append({"timestamp": pd.Timestamp(t).tz_convert("UTC"), "open": o, "high": h, "low": l, "close": c,
                         "volume": float(rng.integers(1000, 5000)) if volume else 0.0})
            px = c
        px *= math.exp(rng.normal(0, 0.003))
    return pd.DataFrame(rows)


def daily_frame(n: int = 600, start_price: float = 20000.0, drift: float = 0.0003, vol: float = 0.011, seed: int = 2,
                end: date = date(2026, 11, 27)) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    days = trading_days(end, n)
    px = start_price
    rows = []
    for d in days:
        gap = rng.normal(0, vol / 3)
        o = px * math.exp(gap)
        c = o * math.exp(drift + vol * rng.standard_normal())
        h = max(o, c) * (1 + abs(rng.normal(0, vol / 2)))
        l = min(o, c) * (1 - abs(rng.normal(0, vol / 2)))
        rows.append({"date": d, "open": o, "high": h, "low": l, "close": c, "volume": 0.0})
        px = c
    return pd.DataFrame(rows)


def chain_rows(spot: float = 25000.0, step: float = 50.0, n: int = 20, base_oi: float = 50000.0, iv: float = 15.0):
    """Symmetric-ish fake option chain around spot with realistic OI shape (calls heavier above, puts below)."""
    from service.quant import options_math as om
    rows = []
    T = 7 / 365.0
    for i in range(-n, n + 1):
        k = round(spot / step) * step + i * step
        c = float(om.bsm_price(spot, k, T, 0.06, 0.012, iv / 100, "CE"))
        p = float(om.bsm_price(spot, k, T, 0.06, 0.012, iv / 100, "PE"))
        ce_oi = base_oi * math.exp(-((k - spot - 300) / 400) ** 2) + 1000
        pe_oi = base_oi * math.exp(-((k - spot + 300) / 400) ** 2) + 1000
        rows.append({"strike": k,
                     "ce": {"ltp": round(c, 2), "bid": round(max(c - 0.5, 0.05), 2), "ask": round(c + 0.5, 2), "bid_qty": 650, "ask_qty": 650,
                            "oi": ce_oi, "oi_chg": ce_oi * 0.05, "volume": 1e5, "iv": iv, "change": -1.0},
                     "pe": {"ltp": round(p, 2), "bid": round(max(p - 0.5, 0.05), 2), "ask": round(p + 0.5, 2), "bid_qty": 650, "ask_qty": 650,
                            "oi": pe_oi, "oi_chg": pe_oi * 0.08, "volume": 1e5, "iv": iv, "change": -1.0}})
    return rows


def raw_chain(symbol: str = "NIFTY", spot: float = 25000.0, expiry: str = "2026-12-08"):
    return {"symbol": symbol, "spot": spot, "expiry": expiry, "expiries": [expiry], "timestamp": "01-Dec-2026 15:30:00",
            "source": "test", "oi_unit": "contracts", "available": True, "strikes": chain_rows(spot)}


def quote(symbol: str = "NIFTY", ltp: float = 25000.0, session_date: str = "2026-11-27") -> dict:
    return {"symbol": symbol, "name": symbol, "ltp": ltp, "open": ltp * 0.998, "high": ltp * 1.004, "low": ltp * 0.995,
            "prev_close": ltp * 0.997, "change": ltp * 0.003, "pct_change": 0.3, "timestamp": session_date + " 15:30:00",
            "session_date": session_date, "source": "test", "provider": "free", "dy": 1.3, "advances": 30, "declines": 20}
