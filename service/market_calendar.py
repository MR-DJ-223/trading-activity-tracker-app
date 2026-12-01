"""IST market clock: session status, trading days and holidays (live NSE list with a fallback)."""
import threading
from datetime import date, datetime, time as dtime, timedelta
from typing import Iterable, Optional

from common import constants
from util.time_util import IST, now_ist

_lock = threading.Lock()
_holidays = set(constants.FALLBACK_HOLIDAYS)
_source = "fallback"


def set_holidays(days: Iterable[str], source: str = "NSE holiday-master") -> None:
    global _holidays, _source
    clean = {d for d in days if isinstance(d, str) and len(d) == 10}
    if clean:
        with _lock:
            _holidays = clean | {d for d in constants.FALLBACK_HOLIDAYS if d[:4] not in {x[:4] for x in clean}}
            _source = source


def holidays() -> list:
    with _lock:
        return sorted(_holidays)


def holiday_source() -> str:
    return _source


def is_trading_day(d: date) -> bool:
    return d.weekday() < 5 and d.isoformat() not in _holidays


def next_trading_day(d: date) -> date:
    x = d + timedelta(days=1)
    for _ in range(30):
        if is_trading_day(x):
            return x
        x += timedelta(days=1)
    return x


def previous_trading_day(d: date) -> date:
    x = d - timedelta(days=1)
    for _ in range(30):
        if is_trading_day(x):
            return x
        x -= timedelta(days=1)
    return x


def _at(d: date, hm) -> datetime:
    return datetime.combine(d, dtime(hm[0], hm[1]), tzinfo=IST)


def session_status(now: Optional[datetime] = None) -> dict:
    now = now or now_ist()
    today = now.date()
    open_dt, close_dt = _at(today, constants.MARKET_OPEN), _at(today, constants.MARKET_CLOSE)
    pre_dt = _at(today, constants.MARKET_PREOPEN_START)
    trading = is_trading_day(today)
    if trading and open_dt <= now < close_dt:
        status, label = "OPEN", "MARKET OPEN"
    elif trading and pre_dt <= now < open_dt:
        status, label = "PRE_OPEN", "PRE-OPEN"
    elif not trading:
        status, label = ("HOLIDAY", "HOLIDAY") if today.weekday() < 5 else ("WEEKEND", "MARKET CLOSED")
    else:
        status, label = "CLOSED", "MARKET CLOSED"
    nxt = today if (trading and now < open_dt) else next_trading_day(today)
    next_open = _at(nxt, constants.MARKET_OPEN)
    return {
        "status": status, "label": label, "is_open": status == "OPEN", "now_ist": now.isoformat(),
        "minutes_to_close": max(0, int((close_dt - now).total_seconds() // 60)) if status == "OPEN" else 0,
        "minutes_to_open": max(0, int((next_open - now).total_seconds() // 60)),
        "next_open": next_open.isoformat(), "next_session": nxt.isoformat(),
        "last_completed_session": last_completed_session(now).isoformat(), "holiday_source": _source,
    }


def last_completed_session(now: Optional[datetime] = None) -> date:
    now = now or now_ist()
    today = now.date()
    if is_trading_day(today) and now >= _at(today, constants.MARKET_CLOSE):
        return today
    return previous_trading_day(today)


def opening_target_session(now: Optional[datetime] = None) -> date:
    """The session whose OPEN is still unknown: today before 09:15 on a trading day, else the next one."""
    now = now or now_ist()
    today = now.date()
    if is_trading_day(today) and now < _at(today, constants.MARKET_OPEN):
        return today
    return next_trading_day(today)


def minutes_left_in_session(now: Optional[datetime] = None) -> float:
    now = now or now_ist()
    today = now.date()
    if not is_trading_day(today):
        return 0.0
    open_dt, close_dt = _at(today, constants.MARKET_OPEN), _at(today, constants.MARKET_CLOSE)
    if now < open_dt:
        return float(constants.SESSION_MINUTES)
    if now >= close_dt:
        return 0.0
    return (close_dt - now).total_seconds() / 60.0
