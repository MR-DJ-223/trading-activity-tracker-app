"""Authentication / authorisation decorators. Frontend disabling is only a hint - this is the control."""
import hmac
import logging
from functools import wraps
from http import HTTPStatus
from typing import Optional, Set

from flask import g, jsonify, redirect, render_template, request, session, url_for

from common import constants
from data import dao
from util.environment_util import read_vault_secret_or_environment_variable

audit = logging.getLogger("audit")

API_USER = "api-key"


def _is_api_request() -> bool:
    return request.path.startswith("/api/")


def _api_key_valid() -> bool:
    supplied = request.headers.get("api-key", "")
    expected = read_vault_secret_or_environment_variable(constants.ENV_PARAMETER_API_KEY)
    return bool(supplied and expected and hmac.compare_digest(supplied.encode(), expected.encode()))


def _load_context() -> Optional[dict]:
    if "qp_user" in g:
        return g.qp_user
    ctx = None
    if _api_key_valid():
        ctx = {"username": API_USER, "role": constants.ROLE_ADMIN, "permissions": set(p for p, _ in constants.ALL_PERMISSIONS),
               "via": "api-key"}
    elif session.get("user_id"):
        user = dao.get_user_by_id(int(session["user_id"]))
        if user and user["is_active"]:
            perms: Set[str] = set(dao.get_user_permissions(user["id"]))
            ctx = {"username": user["username"], "role": user["role"], "permissions": perms, "via": "session",
                   "user_id": user["id"]}
        else:
            session.clear()
    g.qp_user = ctx
    return ctx


def current_user() -> Optional[str]:
    ctx = _load_context()
    return ctx["username"] if ctx else None


def current_role() -> Optional[str]:
    ctx = _load_context()
    return ctx["role"] if ctx else None


def current_permissions() -> Set[str]:
    ctx = _load_context()
    if not ctx:
        return set()
    if ctx["role"] == constants.ROLE_ADMIN:
        return set(p for p, _ in constants.ALL_PERMISSIONS)
    return set(ctx["permissions"])


def via_api_key() -> bool:
    ctx = _load_context()
    return bool(ctx and ctx.get("via") == "api-key")


def has_permission(perm: str) -> bool:
    ctx = _load_context()
    if not ctx:
        return False
    return ctx["role"] == constants.ROLE_ADMIN or perm in ctx["permissions"]


def _unauthenticated():
    if _is_api_request():
        return jsonify({"message": "Authentication required"}), HTTPStatus.UNAUTHORIZED
    return redirect(url_for("auth_ui.login", next=request.full_path.rstrip("?")))


def _forbidden(perm: str):
    audit.warning("permission denied user=%s perm=%s path=%s", current_user(), perm, request.path)
    if _is_api_request():
        return jsonify({"message": "Permission '%s' required" % perm}), HTTPStatus.FORBIDDEN
    return render_template("error.html", code=403, title="Forbidden",
                           message="You need the '%s' permission for this page." % perm), HTTPStatus.FORBIDDEN


def login_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if not _load_context():
            return _unauthenticated()
        return f(*args, **kwargs)
    return wrapper


def session_or_api_key_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if not _load_context():
            return _unauthenticated()
        return f(*args, **kwargs)
    return wrapper


def permission_required(perm: str):
    def decorator(f):
        @wraps(f)
        def wrapper(*args, **kwargs):
            if not _load_context():
                return _unauthenticated()
            if not has_permission(perm):
                return _forbidden(perm)
            return f(*args, **kwargs)
        return wrapper
    return decorator


def admin_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        ctx = _load_context()
        if not ctx:
            return _unauthenticated()
        if ctx["role"] != constants.ROLE_ADMIN:
            return _forbidden("admin")
        return f(*args, **kwargs)
    return wrapper
