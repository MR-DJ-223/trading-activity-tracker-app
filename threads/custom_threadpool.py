"""Bounded worker pool for background work (env may lower the cap, never raise it past the hard max)."""
import logging
import threading
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Callable, Optional

from util.environment_util import get_int_env

log = logging.getLogger("app")
HARD_MAX_WORKERS = 8


class CustomThreadPool:
    _instance: Optional["CustomThreadPool"] = None
    _lock = threading.Lock()

    def __init__(self, max_workers: Optional[int] = None):
        wanted = max_workers or get_int_env("QP_MAX_WORKERS", 4, 1, HARD_MAX_WORKERS)
        self.max_workers = max(1, min(HARD_MAX_WORKERS, wanted))
        self._pool = ThreadPoolExecutor(max_workers=self.max_workers, thread_name_prefix="qp-pool")
        self._busy: set = set()
        self._busy_lock = threading.Lock()

    @classmethod
    def shared(cls) -> "CustomThreadPool":
        with cls._lock:
            if cls._instance is None:
                cls._instance = cls()
            return cls._instance

    def submit_single_flight(self, key: str, fn: Callable, *args, **kwargs) -> Optional[Future]:
        """Runs fn unless a job with the same key is still running (then returns None)."""
        with self._busy_lock:
            if key in self._busy:
                return None
            self._busy.add(key)

        def wrapper():
            try:
                return fn(*args, **kwargs)
            except Exception:
                log.exception("background job %s failed", key)
            finally:
                with self._busy_lock:
                    self._busy.discard(key)
        return self._pool.submit(wrapper)
