"""Time helpers. India has no DST, so IST is a fixed +05:30 offset (no tz database needed)."""
from datetime import date, datetime, timedelta, timezone
from typing import Optional

IST = timezone(timedelta(hours=5, minutes=30), "IST")


def utcnow() -> datetime:
    """Naive UTC (what the database stores)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def now_ist() -> datetime:
    return datetime.now(IST)


def today_ist() -> date:
    return now_ist().date()


def iso_utc(dt: Optional[datetime]) -> Optional[str]:
    """ISO-8601 with a trailing Z so browsers parse it as UTC."""
    if dt is None:
        return None
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt.replace(microsecond=0).isoformat() + "Z"


def to_ist(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(IST)


def parse_date(value: str) -> Optional[date]:
    """Accepts 2026-12-08, 08-Dec-2026, 08 Dec 2026, 08-12-2026, 12/8/2026."""
    if not value:
        return None
    text = str(value).strip().split("T")[0].split(" 12:00:00")[0]
    for fmt in ("%Y-%m-%d", "%d-%b-%Y", "%d %b %Y", "%d-%m-%Y", "%m/%d/%Y", "%d%m%Y", "%d-%B-%Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None
