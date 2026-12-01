import os
from pathlib import Path


def in_pod() -> bool:
    if os.environ.get("RUNTIME_MODE", "").strip().lower() == "pod":
        return True
    base = os.environ.get("SECRETS_BASE_PATH", "").strip()
    return bool(base) and (Path(base) / "token").is_file()


def runtime_mode() -> str:
    return "pod" if in_pod() else "local"
