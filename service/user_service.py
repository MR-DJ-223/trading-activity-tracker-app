"""User and permission management rules (validation, last-admin and self-protection guards)."""
import logging
import re
from typing import Iterable, List, Optional

from common import constants
from data import dao
from security.password_util import hash_password, validate_password_strength, verify_password

audit = logging.getLogger("audit")
USERNAME_RE = re.compile(r"^[A-Za-z0-9_.\-]{3,40}$")
_VALID_PERMS = {p for p, _ in constants.ALL_PERMISSIONS}


def _validate_perms(perms: Iterable[str]) -> List[str]:
    out = sorted(set(perms or []))
    bad = [p for p in out if p not in _VALID_PERMS]
    if bad:
        raise ValueError("Unknown permission(s): %s" % ", ".join(bad))
    return out


def _admins() -> List[dict]:
    return [u for u in dao.list_users() if u["role"] == constants.ROLE_ADMIN and u["is_active"]]


def list_users() -> List[dict]:
    return dao.list_users()


def create_user(username: str, password: str, role: str, permissions: Optional[Iterable[str]] = None, created_by: str = "system") -> dict:
    username = (username or "").strip()
    if not USERNAME_RE.match(username):
        raise ValueError("Username must be 3-40 characters: letters, digits, . _ -")
    if role not in constants.ROLES:
        raise ValueError("Role must be one of %s" % ", ".join(constants.ROLES))
    validate_password_strength(password)
    if dao.get_user_by_username(username):
        raise ValueError("User '%s' already exists" % username)
    perms = _validate_perms(permissions) if permissions is not None else constants.DEFAULT_ROLE_PERMISSIONS[role]
    user = dao.create_user(username, hash_password(password), role, perms)
    audit.info("user created %s role=%s by=%s", username, role, created_by)
    user["permissions"] = perms
    return user


def update_user(user_id: int, role: Optional[str], is_active: Optional[bool], acting_user: str) -> dict:
    user = dao.get_user_by_id(user_id)
    if not user:
        raise LookupError("user not found")
    if role is not None and role not in constants.ROLES:
        raise ValueError("invalid role")
    demoting = user["role"] == constants.ROLE_ADMIN and ((role and role != constants.ROLE_ADMIN) or is_active is False)
    if demoting and len(_admins()) <= 1:
        raise ValueError("Cannot remove the last active admin")
    if user["username"] == acting_user and is_active is False:
        raise ValueError("You cannot deactivate yourself")
    out = dao.update_user(user_id, role, is_active)
    if role and role != user["role"]:
        dao.set_user_permissions(user_id, constants.DEFAULT_ROLE_PERMISSIONS[role])
    audit.info("user updated id=%s role=%s active=%s by=%s", user_id, role, is_active, acting_user)
    return out


def set_permissions(user_id: int, permissions: Iterable[str], acting_user: str) -> List[str]:
    if not dao.get_user_by_id(user_id):
        raise LookupError("user not found")
    perms = dao.set_user_permissions(user_id, _validate_perms(permissions))
    audit.info("permissions set id=%s perms=%s by=%s", user_id, ",".join(perms), acting_user)
    return perms


def reset_password(user_id: int, new_password: str, acting_user: str) -> None:
    validate_password_strength(new_password)
    if not dao.set_user_password(user_id, hash_password(new_password)):
        raise LookupError("user not found")
    audit.info("password reset id=%s by=%s", user_id, acting_user)


def change_own_password(username: str, current: str, new_password: str) -> None:
    user = dao.get_user_by_username(username, with_hash=True)
    if not user or not verify_password(current or "", user["password_hash"]):
        raise ValueError("Current password is incorrect")
    validate_password_strength(new_password)
    dao.set_user_password(user["id"], hash_password(new_password))
    audit.info("password changed by %s", username)


def delete_user(user_id: int, acting_user: str) -> None:
    user = dao.get_user_by_id(user_id)
    if not user:
        raise LookupError("user not found")
    if user["username"] == acting_user:
        raise ValueError("You cannot delete yourself")
    if user["role"] == constants.ROLE_ADMIN and len(_admins()) <= 1:
        raise ValueError("Cannot delete the last admin")
    dao.delete_user(user_id)
    audit.info("user deleted id=%s by=%s", user_id, acting_user)
