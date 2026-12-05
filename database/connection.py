"""
SQLAlchemy Datenbank-Verbindungsmanagement für `ts_db` (analog LUKB Article-Editor).
Optimiert für MS SQL Server (MSSQL) auf Posit Connect mit Connection-Pooling,
Pool-Pre-Ping und SQLite-Fallback für lokale Entwicklung und Tests.
"""

from __future__ import annotations

import logging
from contextlib import contextmanager
from typing import Generator

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from config import DATABASE_BACKEND_LABEL, DATABASE_URL

logger = logging.getLogger("lukb_morgeninfo.database")


class Base(DeclarativeBase):
    pass


def _create_configured_engine():
    is_sqlite = DATABASE_URL.startswith("sqlite")
    if is_sqlite:
        eng = create_engine(
            DATABASE_URL,
            connect_args={"check_same_thread": False, "timeout": 30},
            future=True,
        )

        @event.listens_for(eng, "connect")
        def _set_sqlite_pragma(dbapi_connection, connection_record):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA journal_mode=WAL;")
            cursor.execute("PRAGMA busy_timeout=5000;")
            cursor.close()

        return eng

    return create_engine(
        DATABASE_URL,
        pool_pre_ping=True,
        pool_recycle=1800,
        pool_size=5,
        max_overflow=10,
        use_setinputsizes=False,
        future=True,
    )


engine = _create_configured_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


@contextmanager
def get_db_session() -> Generator[Session, None, None]:
    """Kontextmanager für transaktionssichere Datenbank-Operationen."""
    session = SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def get_backend_info() -> dict[str, str]:
    return {
        "label": DATABASE_BACKEND_LABEL,
        "dialect": engine.dialect.name,
    }
