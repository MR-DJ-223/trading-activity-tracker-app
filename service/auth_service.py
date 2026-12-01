"""Login / logout / first-run setup with brute-force throttling."""
import logging
import secrets
import threading
import time
from typing import Dict, List, Optional

from flask import session

from data import dao
from security.password_util import verify_password

audit = logging.getLogger("audit")

_LOCAL_ADDRS = {"127.0.0.1", "::1", "localhost"}
_fail_lock = threading.Lock()
_failures: Dict[str, List[float]] = {}
_WINDOW = 15 * 60
_MAX_FAILS = 8


def _throttle_key(username: str, ip: Optional[str]) -> str:
    return "%s|%s" % ((username or "").lower(), ip or "")


def is_throttled(username: str, ip: Optional[str]) -> bool:
    now = time.time()
    with _fail_lock:
        hits = [t for t in _failures.get(_throttle_key(username, ip), []) if now - t < _WINDOW]
        _failures[_throttle_key(username, ip)] = hits
        return len(hits) >= _MAX_FAILS


def _record_failure(username: str, ip: Optional[str]) -> None:
    with _fail_lock:
        _failures.setdefault(_throttle_key(username, ip), []).append(time.time())


def authenticate(username: str, password: str, ip: Optional[str] = None) -> Optional[dict]:
    if is_throttled(username, ip):
        audit.warning("login throttled user=%s ip=%s", username, ip)
        raise PermissionError("Too many failed attempts - wait 15 minutes")
    user = dao.get_user_by_username(username or "", with_hash=True)
    if not user or not user["is_active"] or not verify_password(password or "", user["password_hash"]):
        _record_failure(username, ip)
        audit.warning("login failed user=%s ip=%s", username, ip)
        return None
    dao.touch_last_login(user["id"])
    user.pop("password_hash", None)
    audit.info("login ok user=%s ip=%s", user["username"], ip)
    return user


def login_session(user: dict) -> None:
    session.clear()
    session.permanent = True
    session["user_id"] = user["id"]
    session["username"] = user["username"]
    session["csrf_token"] = secrets.token_urlsafe(32)


def logout_session() -> None:
    session.clear()


def needs_setup() -> bool:
    return dao.count_users() == 0


def setup_allowed(remote_addr: Optional[str]) -> bool:
    return needs_setup() and (remote_addr or "") in _LOCAL_ADDRS
