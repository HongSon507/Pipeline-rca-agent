"""Database engine and session helpers supporting both PostgreSQL and SQLite."""

from __future__ import annotations

from collections.abc import Generator
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker


def _ensure_sqlite_parent_dir(database_url: str) -> None:
    if database_url.startswith("sqlite:///") and not database_url.endswith(":memory:"):
        raw_path = database_url.removeprefix("sqlite:///")
        Path(raw_path).parent.mkdir(parents=True, exist_ok=True)


def build_engine(database_url: str) -> Engine:
    _ensure_sqlite_parent_dir(database_url)
    kwargs: dict[str, Any] = {"future": True}
    if database_url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
    engine = create_engine(database_url, **kwargs)

    if database_url.startswith("sqlite"):
        @event.listens_for(engine, "connect")
        def _set_sqlite_pragmas(dbapi_connection: Any, _connection_record: Any) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.close()

    return engine


def build_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


_ENGINE_CACHE: dict[str, tuple[Engine, sessionmaker[Session]]] = {}


def get_engine_and_factory(database_url: str) -> tuple[Engine, sessionmaker[Session]]:
    cached = _ENGINE_CACHE.get(database_url)
    if cached is not None:
        return cached
    engine = build_engine(database_url)
    factory = build_session_factory(engine)
    _ENGINE_CACHE[database_url] = (engine, factory)
    return engine, factory


def get_db_session(database_url: str) -> Generator[Session, None, None]:
    _, factory = get_engine_and_factory(database_url)
    session = factory()
    try:
        yield session
    finally:
        session.close()


def reset_engine_cache() -> None:
    for engine, _ in _ENGINE_CACHE.values():
        engine.dispose()
    _ENGINE_CACHE.clear()
