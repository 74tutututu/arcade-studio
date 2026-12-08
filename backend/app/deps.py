"""Shared FastAPI dependencies.

All runtime state lives on the app instance (``request.app.state``) instead of module
globals, so several apps — the test schema, the demo app — can coexist in one process
without overwriting each other's settings, session factory, or bucket name.
"""

from collections.abc import Generator
from typing import cast

from fastapi import Request
from minio import Minio
from sqlalchemy.orm import Session as DbSession

from app.config import Settings


def get_settings(request: Request) -> Settings:
    """Settings of the app serving this request; overridable in tests."""
    return cast(Settings, request.app.state.settings)


def get_session(request: Request) -> Generator[DbSession, None, None]:
    """Yield a session from this app's factory, then commit or roll back."""
    factory = request.app.state.session_factory
    with factory() as session:
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise


def get_storage(request: Request) -> Minio:
    """MinIO client created at app startup; overridable in tests."""
    return cast(Minio, request.app.state.storage)
