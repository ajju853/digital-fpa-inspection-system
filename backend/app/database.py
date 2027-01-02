from sqlalchemy import create_engine, event
from sqlalchemy.orm import declarative_base, sessionmaker

from .config import get_settings

settings = get_settings()


def _is_sqlite_url(database_url: str) -> bool:
    return str(database_url).startswith("sqlite")


def _is_sqlite_memory_url(database_url: str) -> bool:
    """True for in-memory SQLite (no file): ``sqlite://``,
    ``sqlite:///:memory:`` or a ``mode=memory`` URI. These use a
    singleton/thread pool that rejects QueuePool sizing kwargs, and
    WAL is meaningless without a file."""
    url = str(database_url).strip().lower()
    if not url.startswith("sqlite"):
        return False
    if "mode=memory" in url or ":memory:" in url:
        return True
    # Bare sqlite:// / sqlite:/// with no database path = memory.
    path = url.split("://", 1)[-1].split("?", 1)[0]
    return path.strip("/") == ""


def create_db_engine(database_url: str, settings_obj=None):
    """Build the SQLAlchemy engine with load-safe pooling/pragmas.

    Pool (load-test fix): the QueuePool default (5 + 10 overflow,
    30s checkout timeout) sat far below the anyio threadpool (40)
    serving sync routes; 80 concurrent login+/me requests produced
    QueuePool TimeoutError 500s after 30s queues. Pool size/overflow/
    timeout now come from settings (defaults 20/20/5s: checkout
    capacity matches the threadpool, overload fails fast instead of
    stacking). In-memory SQLite keeps its singleton pool untouched.
    """
    cfg = settings_obj if settings_obj is not None else settings
    is_sqlite = _is_sqlite_url(database_url)
    is_memory = _is_sqlite_memory_url(database_url)
    kwargs = {"pool_pre_ping": True}
    if is_sqlite:
        kwargs["connect_args"] = {"check_same_thread": False}
    if not is_memory:
        kwargs["pool_size"] = int(getattr(cfg, "db_pool_size", 20))
        kwargs["max_overflow"] = int(getattr(cfg, "db_max_overflow", 20))
        kwargs["pool_timeout"] = float(
            getattr(cfg, "db_pool_timeout_seconds", 5))
    engine = create_engine(database_url, **kwargs)

    if is_sqlite:
        @event.listens_for(engine, "connect")
        def _sqlite_pragmas(dbapi_connection, _record):
            cursor = dbapi_connection.cursor()
            # Concurrent writers (e.g. 10 inspectors submitting at
            # once) serialise on SQLite's single-writer lock. The
            # pysqlite default 5s busy timeout is shorter than a
            # queue of submit transactions under load, turning queued
            # writers into "database is locked" 500s; wait for the
            # lock instead. Set first so the WAL switch below can
            # also wait out a racing first connection.
            cursor.execute("PRAGMA busy_timeout=30000")
            # SQLite defaults foreign_keys=OFF per connection, so
            # every FK (incl. ondelete=CASCADE) was silently
            # unenforced on SQLite while PostgreSQL enforces them:
            # orphan rows could be written in dev/demo that
            # production would reject. Turn enforcement on for every
            # pooled connection. No-op on PostgreSQL.
            cursor.execute("PRAGMA foreign_keys=ON")
            if not is_memory:
                # WAL (load-test fix): the default rollback journal
                # (journal_mode=delete) blocks readers behind every
                # writer and vice versa, so reference-data reads
                # queue behind login/audit writes. WAL lets readers
                # proceed concurrently with one writer. Persistent
                # per database file; re-asserting per connection is
                # a cheap no-op once set.
                cursor.execute("PRAGMA journal_mode=WAL")
                # synchronous=FULL fsyncs on every commit; with WAL,
                # NORMAL still survives an application crash and can
                # only lose the last transaction(s) on OS/power
                # failure (never corruption) — the standard WAL
                # pairing, and far cheaper under write bursts.
                cursor.execute("PRAGMA synchronous=NORMAL")
            cursor.close()

    return engine


engine = create_db_engine(settings.database_url, settings)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
