"""Data normalisation and mathematical guards used by every quant module.

Guarantees: lowercase OHLCV schema, ascending IST timestamps, no NaN OHLC rows, consistent
high/low, and division helpers that can never raise ZeroDivisionError or return NaN.
"""
import math
from typing import Any, Optional

import numpy as np
import pandas as pd

from util.time_util import IST

OHLCV = ["timestamp", "open", "high", "low", "close", "volume"]
MIN_CANDLES = 35
WARMUP_RATIONALE = "Insufficient intraday candles (<35) - warming up"


def safe_div(num: Any, den: Any, default: float = 0.0) -> float:
    try:
        if num is None or den is None:
            return default
        d = float(den)
        if not math.isfinite(d) or abs(d) < 1e-9:
            return default
        value = float(num) / d
        return value if math.isfinite(value) else default
    except (TypeError, ValueError):
        return default


def finite(x: Any, default: Optional[float] = 0.0) -> Optional[float]:
    try:
        f = float(x)
    except (TypeError, ValueError):
        return default
    return f if math.isfinite(f) else default


def rnd(x: Any, nd: int = 2) -> Optional[float]:
    f = finite(x, None)
    return None if f is None else round(f, nd)


def empty_ohlcv() -> pd.DataFrame:
    return pd.DataFrame({c: pd.Series(dtype="float64") for c in OHLCV[1:]}).assign(
        timestamp=pd.Series(dtype="datetime64[ns, UTC]"))[OHLCV]


def normalize_ohlcv(df: Optional[pd.DataFrame]) -> pd.DataFrame:
    if df is None or len(df) == 0:
        return empty_ohlcv()
    d = df.copy()
    d.columns = [str(c).strip().lower() for c in d.columns]
    if "timestamp" not in d.columns:
        if "date" in d.columns:
            d = d.rename(columns={"date": "timestamp"})
        elif isinstance(d.index, pd.DatetimeIndex):
            d = d.reset_index().rename(columns={d.index.name or "index": "timestamp"})
            d.columns = [str(c).lower() for c in d.columns]
    if "timestamp" not in d.columns:
        return empty_ohlcv()
    ts = pd.to_datetime(d["timestamp"], errors="coerce", utc=True)
    d = d.assign(timestamp=ts.dt.tz_convert(IST))
    for c in ("open", "high", "low", "close"):
        d[c] = pd.to_numeric(d[c], errors="coerce") if c in d.columns else np.nan
    d["volume"] = pd.to_numeric(d["volume"], errors="coerce") if "volume" in d.columns else 0.0
    d = d.dropna(subset=["timestamp", "open", "high", "low", "close"])
    d = d[(d[["open", "high", "low", "close"]] > 0).all(axis=1)]
    d = d.assign(volume=d["volume"].fillna(0.0).clip(lower=0.0))
    d = d.sort_values("timestamp").drop_duplicates(subset=["timestamp"], keep="last")
    px = d[["open", "high", "low", "close"]]
    d = d.assign(high=px.max(axis=1), low=px.min(axis=1))
    return d[OHLCV].reset_index(drop=True)


def has_reliable_volume(df: pd.DataFrame, min_share: float = 0.8) -> bool:
    if df is None or len(df) == 0 or "volume" not in df:
        return False
    v = df["volume"].to_numpy(dtype=float)
    return float(np.nansum(v)) > 0 and float(np.mean(v > 0)) >= min_share


def session_date(df: pd.DataFrame) -> pd.Series:
    return df["timestamp"].dt.date


def latest_session(df: pd.DataFrame) -> pd.DataFrame:
    if len(df) == 0:
        return df
    dates = session_date(df)
    return df[dates == dates.iloc[-1]].reset_index(drop=True)


def daily_from_intraday(df: pd.DataFrame) -> pd.DataFrame:
    if len(df) == 0:
        return pd.DataFrame(columns=["date", "open", "high", "low", "close", "volume"])
    g = df.assign(date=session_date(df)).groupby("date", sort=True)
    out = pd.DataFrame({"open": g["open"].first(), "high": g["high"].max(), "low": g["low"].min(),
                        "close": g["close"].last(), "volume": g["volume"].sum()}).reset_index()
    return out


def to_daily_frame(df: pd.DataFrame) -> pd.DataFrame:
    """Normalised OHLCV -> one row per IST date with a 'date' column."""
    d = normalize_ohlcv(df)
    if len(d) == 0:
        return pd.DataFrame(columns=["date", "open", "high", "low", "close", "volume"])
    d = d.assign(date=session_date(d)).drop_duplicates(subset=["date"], keep="last")
    return d[["date", "open", "high", "low", "close", "volume"]].reset_index(drop=True)


def epoch_seconds(ts: pd.Series) -> np.ndarray:
    """Unit-agnostic epoch seconds (works for ns/us/ms resolution in pandas 2 and 3)."""
    origin = pd.Timestamp("1970-01-01", tz="UTC")
    return ((ts.dt.tz_convert("UTC") - origin) // pd.Timedelta(seconds=1)).to_numpy(dtype="int64")
