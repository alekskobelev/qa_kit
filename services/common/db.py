import os
import threading
import time
from typing import Iterable, Optional

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker

from .models import Base

INIT_DB_LOCK_ID = int(os.getenv("DB_INIT_LOCK_ID", "741852963"))
_init_lock = threading.Lock()


def is_auto_migrate_enabled() -> bool:
    raw = os.getenv("DB_AUTO_MIGRATE", "1").strip().lower()
    return raw not in {"0", "false", "no", "off"}


def get_database_url(database_url: Optional[str] = None) -> str:
    url = (database_url or os.getenv("DATABASE_URL") or "").strip()
    if not url:
        raise RuntimeError("DATABASE_URL is not set")
    return url


def create_db_engine(database_url: Optional[str] = None) -> Engine:
    return create_engine(get_database_url(database_url), pool_pre_ping=True)


def make_session_factory(engine: Engine) -> sessionmaker:
    return sessionmaker(bind=engine, autoflush=False, autocommit=False)


def _apply_schema(engine: Engine, base, drop_tables: Optional[Iterable]) -> None:
    if engine.dialect.name == "postgresql":
        with engine.connect() as conn:
            conn = conn.execution_options(isolation_level="AUTOCOMMIT")
            conn.execute(
                text("SELECT pg_advisory_lock(:lock_id)"),
                {"lock_id": INIT_DB_LOCK_ID},
            )
            try:
                if drop_tables:
                    for table in drop_tables:
                        table.drop(bind=conn, checkfirst=True)
                base.metadata.create_all(bind=conn)
            finally:
                try:
                    conn.execute(
                        text("SELECT pg_advisory_unlock(:lock_id)"),
                        {"lock_id": INIT_DB_LOCK_ID},
                    )
                except Exception:
                    pass
        return

    with _init_lock:
        if drop_tables:
            for table in drop_tables:
                table.drop(bind=engine, checkfirst=True)
        base.metadata.create_all(bind=engine)


def init_db(
    engine: Engine,
    base=Base,
    drop_tables: Optional[Iterable] = None,
    attempts: int = 10,
    delay: float = 2.0,
    auto_migrate: Optional[bool] = None,
) -> None:
    should_migrate = is_auto_migrate_enabled() if auto_migrate is None else auto_migrate
    last_error = None
    for _ in range(attempts):
        try:
            if not should_migrate:
                with engine.connect() as conn:
                    conn.execute(text("SELECT 1"))
                return
            _apply_schema(engine, base, drop_tables)
            return
        except OperationalError as exc:
            last_error = exc
            time.sleep(delay)
    raise RuntimeError(
        f"PostgreSQL is unavailable after {attempts} startup attempts"
    ) from last_error


def check_db_health(session_factory: sessionmaker) -> None:
    with session_factory() as db:
        db.execute(text("SELECT 1"))
