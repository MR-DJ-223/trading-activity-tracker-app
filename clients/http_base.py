"""Shared HTTP plumbing for clients: browser-like sessions, retries, timeouts, rate limiting."""
import threading
import time
from typing import Any, Optional

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from common import constants
from util.environment_util import get_bool_env, get_int_env

BROWSER_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
              "Chrome/131.0.0.0 Safari/537.36")


def default_timeout() -> int:
    return get_int_env(constants.ENV_PARAMETER_HTTP_TIMEOUT_SEC, constants.ENV_DEFAULT_HTTP_TIMEOUT_SEC, 3, 60)


def verify_ssl() -> bool:
    return get_bool_env(constants.ENV_PARAMETER_VERIFY_SSL, "true")


def new_session(referer: Optional[str] = None, origin: Optional[str] = None, accept: str = "application/json, text/plain, */*") -> requests.Session:
    s = requests.Session()
    s.headers.update({"User-Agent": BROWSER_UA, "Accept": accept, "Accept-Language": "en-US,en;q=0.9",
                      "Accept-Encoding": "gzip, deflate", "Connection": "keep-alive"})
    if referer:
        s.headers["Referer"] = referer
    if origin:
        s.headers["Origin"] = origin
    retry = Retry(total=2, connect=2, read=1, backoff_factor=0.4, status_forcelist=(502, 503, 504),
                  allowed_methods=frozenset(["GET", "POST"]), raise_on_status=False)
    adapter = HTTPAdapter(max_retries=retry, pool_connections=8, pool_maxsize=16)
    s.mount("https://", adapter)
    s.mount("http://", adapter)
    return s


class RateLimiter:
    """Minimum spacing between calls (thread-safe)."""

    def __init__(self, min_interval_sec: float):
        self.min_interval = float(min_interval_sec)
        self._lock = threading.Lock()
        self._last = 0.0

    def wait(self) -> None:
        with self._lock:
            now = time.monotonic()
            delay = self._last + self.min_interval - now
            if delay > 0:
                time.sleep(delay)
            self._last = time.monotonic()


def to_float(value: Any, default: Optional[float] = None) -> Optional[float]:
    """Parses '84,483.08', '-', '', None, numbers. Never raises."""
    if value is None:
        return default
    if isinstance(value, (int, float)):
        f = float(value)
        return f if f == f and f not in (float("inf"), float("-inf")) else default
    text = str(value).strip().replace(",", "")
    if text in ("", "-", "--", "NA", "N/A", "null", "None"):
        return default
    try:
        f = float(text)
        return f if f == f else default
    except ValueError:
        return default
