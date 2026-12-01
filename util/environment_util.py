import os
from pathlib import Path
from typing import Optional

_TRUE = {"1", "true", "yes", "on", "y"}


def get_environment_variable(name: str, default: Optional[str] = None) -> Optional[str]:
    value = os.environ.get(name)
    if value is None or value.strip() == "":
        return default
    return value.strip()


def get_bool_env(name: str, default: str = "false") -> bool:
    return (get_environment_variable(name, default) or "").lower() in _TRUE


def get_int_env(name: str, default: int, min_value: Optional[int] = None, max_value: Optional[int] = None) -> int:
    raw = get_environment_variable(name)
    try:
        value = int(float(raw)) if raw is not None else int(default)
    except (TypeError, ValueError):
        value = int(default)
    if min_value is not None:
        value = max(min_value, value)
    if max_value is not None:
        value = min(max_value, value)
    return value


def get_float_env(name: str, default: float, min_value: Optional[float] = None, max_value: Optional[float] = None) -> float:
    raw = get_environment_variable(name)
    try:
        value = float(raw) if raw is not None else float(default)
    except (TypeError, ValueError):
        value = float(default)
    if min_value is not None:
        value = max(min_value, value)
    if max_value is not None:
        value = min(max_value, value)
    return value


def read_vault_secret_or_environment_variable(name: str) -> Optional[str]:
    """Secrets ONLY through this helper.

    Pod: a Vault-agent file ``$SECRETS_BASE_PATH/<name lower-case>``.
    Laptop: the environment variable (loaded from .env at start-up).
    """
    base = os.environ.get("SECRETS_BASE_PATH", "").strip()
    if base:
        candidate = Path(base) / name.lower()
        try:
            if candidate.is_file():
                text = candidate.read_text(encoding="utf-8").strip()
                if text:
                    return text
        except OSError:
            pass
    value = os.environ.get(name)
    return value.strip() if value and value.strip() else None
