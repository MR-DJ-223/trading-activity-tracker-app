import logging
import re
import sys

from util.environment_util import get_bool_env, get_environment_variable

_MASKS = [
    (re.compile(r"(access[-_]token[\"']?\s*[:=]\s*[\"']?)([^\"'\s,&}]+)", re.I), r"\1***"),
    (re.compile(r"(api[-_]key[\"']?\s*[:=]\s*[\"']?)([^\"'\s,&}]+)", re.I), r"\1***"),
    (re.compile(r"(password[\"']?\s*[:=]\s*[\"']?)([^\"'\s,&}]+)", re.I), r"\1***"),
    (re.compile(r"(secret[\"']?\s*[:=]\s*[\"']?)([^\"'\s,&}]+)", re.I), r"\1***"),
    (re.compile(r"(Bearer\s+)[A-Za-z0-9._\-]+", re.I), r"\1***"),
    (re.compile(r"eyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]+"), "***JWT***"),
    (re.compile(r"(://[^:/\s]+:)[^@\s]+@"), r"\1***@"),
]


def mask(text: str) -> str:
    for pattern, repl in _MASKS:
        text = pattern.sub(repl, text)
    return text


class MaskFilter(logging.Filter):
    """Safety net only - code must never log secrets in the first place."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
        except Exception:
            return True
        masked = mask(msg)
        if masked != msg:
            record.msg, record.args = masked, ()
        return True


def configure_logging() -> None:
    level = getattr(logging, (get_environment_variable("LOG_LEVEL", "INFO") or "INFO").upper(), logging.INFO)
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s [%(name)s] %(message)s", "%Y-%m-%d %H:%M:%S")
    root = logging.getLogger()
    root.setLevel(level)
    for h in list(root.handlers):
        root.removeHandler(h)
    stream = logging.StreamHandler(sys.stdout)
    stream.setFormatter(fmt)
    stream.addFilter(MaskFilter())
    root.addHandler(stream)
    if get_bool_env("LOG_TO_FILE", "false"):
        from logging.handlers import RotatingFileHandler
        from util.paths import logs_dir
        fh = RotatingFileHandler(logs_dir() / "quantpulse.log", maxBytes=5_000_000, backupCount=3, encoding="utf-8")
        fh.setFormatter(fmt)
        fh.addFilter(MaskFilter())
        root.addHandler(fh)
    for noisy in ("urllib3", "yfinance", "peewee", "waitress.queue", "curl_cffi"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
