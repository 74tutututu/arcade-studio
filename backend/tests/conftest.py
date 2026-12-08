"""Shared fixtures available to all backend tests."""

from __future__ import annotations

import os
import subprocess
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url


@pytest.fixture
def migrated_database():
    """Create an isolated schema, run migrations, yield (engine, environ), then tear down."""
    admin_engine = create_engine(os.environ["DATABASE_URL"])
    schema = f"ticket_{uuid4().hex}"
    with admin_engine.begin() as connection:
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    url = make_url(os.environ["DATABASE_URL"]).update_query_dict(
        {"options": f"-csearch_path={schema}"}
    )
    environment = {**os.environ, "DATABASE_URL": url.render_as_string(hide_password=False)}
    engine = create_engine(url)
    try:
        subprocess.run(["alembic", "upgrade", "head"], env=environment, check=True)
        yield engine, environment
    finally:
        engine.dispose()
        with admin_engine.begin() as connection:
            connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        admin_engine.dispose()
