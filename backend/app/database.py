from sqlalchemy import create_engine, event
from sqlalchemy.orm import declarative_base, sessionmaker

from .config import get_settings

settings = get_settings()
_is_sqlite = settings.database_url.startswith("sqlite")
_connect_args = {"check_same_thread": False} if _is_sqlite else {}
engine = create_engine(settings.database_url, connect_args=_connect_args, pool_pre_ping=True)

if _is_sqlite:
    @event.listens_for(engine, "connect")
    def _sqlite_pragmas(dbapi_connection, _record):
        cursor = dbapi_connection.cursor()
        # SQLite defaults foreign_keys=OFF per connection, so every FK
        # (incl. ondelete=CASCADE) was silently unenforced on SQLite
        # while PostgreSQL enforces them: orphan rows could be written
        # in dev/demo that production would reject. Turn enforcement
        # on for every pooled connection. No-op on PostgreSQL.
        cursor.execute("PRAGMA foreign_keys=ON")
        # Concurrent writers (e.g. 10 inspectors submitting at once)
        # serialise on SQLite's single-writer lock. The pysqlite default
        # 5s busy timeout is shorter than a queue of submit transactions
        # under load, turning queued writers into "database is locked"
        # 500s; wait for the lock instead.
        cursor.execute("PRAGMA busy_timeout=30000")
        cursor.close()
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
