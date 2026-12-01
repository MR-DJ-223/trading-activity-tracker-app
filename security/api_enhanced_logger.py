"""Request logging + audit trail (Activity Log) decorators."""
import logging
import time
from functools import wraps
from typing import Any, Callable, Optional

from flask import request

from data import dao
from security.auth_required import current_user

log = logging.getLogger("app")

_SECRET_HINTS = ("token", "password", "secret", "api_key", "apikey", "access")


def _sanitise(value: Any, depth: int = 0) -> Any:
    if depth > 4:
        return "..."
    if isinstance(value, dict):
        out = {}
        for k, v in list(value.items())[:50]:
            if any(h in str(k).lower() for h in _SECRET_HINTS):
                out[k] = "***"
            else:
                out[k] = _sanitise(v, depth + 1)
        return out
    if isinstance(value, list):
        return [_sanitise(v, depth + 1) for v in value[:50]]
    if isinstance(value, str):
        return value[:500]
    return value


def _status_of(result) -> int:
    if isinstance(result, tuple) and len(result) > 1 and isinstance(result[1], int):
        return int(result[1])
    status = getattr(result, "status_code", None)
    if status is None and isinstance(result, tuple) and result:
        status = getattr(result[0], "status_code", None)
    return int(status or 200)


def api_enhanced_logger(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        start = time.perf_counter()
        result = f(*args, **kwargs)
        ms = (time.perf_counter() - start) * 1000.0
        log.debug("%s %s -> %s in %.0f ms (user=%s)", request.method, request.path, _status_of(result), ms, current_user())
        return result
    return wrapper


def track_activity(action: str, extract_target: Optional[Callable[[dict, dict], Any]] = None):
    """Write one Activity Log row per call (success/failure from the HTTP status)."""
    def decorator(f):
        @wraps(f)
        def wrapper(*args, **kwargs):
            body = request.get_json(silent=True) or {}
            if not isinstance(body, dict):
                body = {"_": body}
            result = None
            error = None
            try:
                result = f(*args, **kwargs)
                return result
            except Exception as exc:
                error = exc
                raise
            finally:
                try:
                    status = 500 if error is not None else _status_of(result)
                    target = extract_target(kwargs, body) if extract_target else None
                    dao.add_activity(username=current_user() or "anonymous", action=action,
                                     target=None if target is None else str(target), status="success" if status < 400 else "failure",
                                     http_status=status, ip=request.headers.get("X-Forwarded-For", request.remote_addr),
                                     details={"body": _sanitise(body), "path": request.path,
                                              "error": str(error)[:300] if error else None})
                except Exception as exc:  # audit must never break the request
                    log.warning("activity log write failed for %s: %s", action, exc)
        return wrapper
    return decorator
