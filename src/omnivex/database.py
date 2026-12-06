"""Database engine and session factory for OMNIVEX persistence."""
from __future__ import annotations

import os

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker


def build_engine(database_url: str | None = None) -> Engine:
    url = database_url or os.getenv("OMNIVEX_DATABASE_URL", "sqlite:///./omnivex.db")
    options = {"pool_pre_ping": True}
    if url.startswith("sqlite"):
        options["connect_args"] = {"check_same_thread": False}
    return create_engine(url, **options)


def build_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


engine = build_engine()
SessionLocal = build_session_factory(engine)


def get_session():
    """Yield a request-scoped session. Callers own transaction boundaries."""
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
