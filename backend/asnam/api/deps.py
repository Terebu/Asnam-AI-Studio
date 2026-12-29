"""FastAPI dependencies."""

from __future__ import annotations

from collections.abc import Generator

from sqlalchemy.orm import Session

from asnam.config import AppConfig, get_config
from asnam.core.database import session_factory
from asnam.core.settings_store import SettingsStore


def config_dep() -> AppConfig:
    return get_config()


def db_session() -> Generator[Session, None, None]:
    session = session_factory()
    try:
        yield session
    finally:
        session.close()


def settings_store(session: Session) -> SettingsStore:
    return SettingsStore(session)
