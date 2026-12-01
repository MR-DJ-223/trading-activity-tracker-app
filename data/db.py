"""Engine, sessions, schema creation and additive-only migrations."""
import importlib
import logging
import threading
from contextlib import contextmanager
from typing import Iterator, List, Optional, Tuple

from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import StaticPool

from common import constants
from util.environment_util import get_environment_variable, read_vault_secret_or_environment_variable
from util.paths import data_dir, resolve
from util.runtime import in_pod

log = logging.getLogger("app")


class Base(DeclarativeBase):
    pass


_engine: Optional[Engine] = None
_SessionFactory: Optional[sessionmaker] = None
_lock = threading.Lock()

# (table, column, DDL) - nullable, additive only. Never rename/drop in place.
_ADDITIVE_COLUMNS: List[Tuple[str, str, str]] = []


def database_url() -> str:
    url = read_vault_secret_or_environment_variable(constants.ENV_PARAMETER_DATABASE_URL)
    if url:
        return url
    if in_pod():
        raise RuntimeError("Pod mode requires PostgreSQL: set DATABASE_URL (SQLite fallback refused in the pod).")
    custom = get_environment_variable(constants.ENV_PARAMETER_SQLITE_PATH, "")
    path = resolve(custom) if custom else data_dir() / constants.SQLITE_FILENAME
    path.parent.mkdir(parents=True, exist_ok=True)
    return "sqlite:///" + path.as_posix()


def safe_url_for_log(url: str) -> str:
    try:
        u = make_url(url)
        if u.drivername.startswith("sqlite"):
            return "sqlite (%s)" % (u.database or ":memory:").split("/")[-1]
        return "%s://%s/%s" % (u.drivername, u.host or "", u.database or "")
    except Exception:
        return "database"


def _sqlite_pragmas(dbapi_conn, _record):
    cur = dbapi_conn.cursor()
    try:
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA synchronous=NORMAL")
        cur.execute("PRAGMA foreign_keys=ON")
        cur.execute("PRAGMA busy_timeout=30000")
    finally:
        cur.close()


def configure(url: Optional[str] = None) -> Engine:
    """Create the engine + session factory (idempotent per URL)."""
    global _engine, _SessionFactory
    with _lock:
        url = url or database_url()
        if url.startswith("sqlite"):
            kwargs = {"connect_args": {"check_same_thread": False, "timeout": 30}}
            if url in ("sqlite://", "sqlite:///:memory:"):
                kwargs["poolclass"] = StaticPool
            engine = create_engine(url, future=True, **kwargs)
            event.listen(engine, "connect", _sqlite_pragmas)
        else:
            engine = create_engine(url, future=True, pool_pre_ping=True, pool_size=5, max_overflow=5)
        _engine = engine
        _SessionFactory = sessionmaker(bind=engine, expire_on_commit=False, future=True)
        return engine


def get_engine() -> Engine:
    if _engine is None:
        configure()
    return _engine


@contextmanager
def session_scope() -> Iterator[Session]:
    if _SessionFactory is None:
        configure()
    session = _SessionFactory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def _apply_additive_columns(engine: Engine) -> None:
    if not _ADDITIVE_COLUMNS:
        return
    insp = inspect(engine)
    for table, column, ddl in _ADDITIVE_COLUMNS:
        try:
            if table not in insp.get_table_names():
                continue
            existing = {c["name"] for c in insp.get_columns(table)}
            if column not in existing:
                with engine.begin() as conn:
                    conn.execute(text("ALTER TABLE %s ADD COLUMN %s %s" % (table, column, ddl)))
                log.info("migration: added %s.%s", table, column)
        except Exception as exc:  # never block start-up
            log.warning("migration for %s.%s skipped: %s", table, column, exc)


def init_db(url: Optional[str] = None) -> Engine:
    importlib.import_module("data.models")  # registers the tables on Base.metadata
    engine = configure(url) if (url or _engine is None) else _engine
    Base.metadata.create_all(engine)
    _apply_additive_columns(engine)
    log.info("database ready: %s", safe_url_for_log(str(engine.url)))
    return engine


def ping() -> bool:
    try:
        with get_engine().connect() as conn:
            conn.execute(text("SELECT 1"))
        return True
    except Exception:
        return False
