"""Project-relative paths. Nothing in the app hardcodes an absolute path: everything is
resolved from the folder this repository was cloned/downloaded into."""
import os
from pathlib import Path

PROJECT_ROOT: Path = Path(__file__).resolve().parent.parent


def project_root() -> Path:
    return PROJECT_ROOT


def resolve(path_value: str) -> Path:
    """Absolute paths are kept; relative ones are taken relative to the project folder."""
    p = Path(os.path.expanduser(path_value))
    return p if p.is_absolute() else (PROJECT_ROOT / p)


def data_dir() -> Path:
    custom = os.environ.get("QP_DATA_DIR", "").strip()
    d = resolve(custom) if custom else PROJECT_ROOT / "data"
    d.mkdir(parents=True, exist_ok=True)
    return d


def logs_dir() -> Path:
    d = PROJECT_ROOT / "logs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def env_file() -> Path:
    custom = os.environ.get("QP_ENV_FILE", "").strip()
    return resolve(custom) if custom else PROJECT_ROOT / ".env"
