"""The migration CLI is the public interface for ticket 01's schema deliverable."""

import subprocess
from uuid import uuid4

import pytest
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

pytestmark = pytest.mark.integration


def test_migrations_install_spec_schema_and_can_run_again(migrated_database):
    engine, environment = migrated_database
    expected_columns = {
        "users": {"id", "email", "hashed_password", "created_at"},
        "sessions": {"id", "user_id", "expires_at"},
        "assets": {"id", "user_id", "storage_key", "mime_type", "size_bytes", "created_at"},
        "games": {"id", "owner_id", "title", "description", "tags", "cover_key", "created_at"},
        "game_versions": {"id", "game_id", "manifest_key", "status", "created_at"},
        "generation_tasks": {
            "id",
            "game_id",
            "creator_id",
            "prompt",
            "input_asset_key",
            "status",
            "current_step",
            "error_summary",
            "created_at",
            "updated_at",
        },
        "generation_task_assets": {"task_id", "asset_number", "asset_id", "filename"},
        "agent_steps": {
            "id",
            "task_id",
            "step_name",
            "model",
            "input_summary",
            "output_summary",
            "created_at",
        },
    }
    inspector = inspect(engine)
    assert set(inspector.get_table_names()) == {*expected_columns, "alembic_version"}
    for table, expected in expected_columns.items():
        assert {column["name"] for column in inspector.get_columns(table)} == expected

    # A subsequent startup must neither rebuild tables nor lose existing records.
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO users (email, hashed_password) "
                "VALUES ('creator@example.test', 'test-hash')"
            )
        )
    subprocess.run(["alembic", "upgrade", "head"], env=environment, check=True)
    subprocess.run(["alembic", "check"], env=environment, check=True)
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT email FROM users")) == "creator@example.test"


def test_schema_rejects_orphan_sessions_and_invalid_task_states(migrated_database):
    engine, _ = migrated_database
    with pytest.raises(IntegrityError), engine.begin() as connection:
        connection.execute(
            text("INSERT INTO sessions (user_id, expires_at) VALUES (:user_id, now())"),
            {"user_id": uuid4()},
        )

    with engine.begin() as connection:
        creator_id = connection.scalar(
            text(
                "INSERT INTO users (email, hashed_password) "
                "VALUES ('owner@example.test', 'test-hash') "
                "RETURNING id"
            )
        )
        game_id = connection.scalar(
            text(
                "INSERT INTO games (owner_id, title, description) "
                "VALUES (:owner_id, '方块接球', '接到十个球获胜') RETURNING id"
            ),
            {"owner_id": creator_id},
        )
    with pytest.raises(IntegrityError), engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO generation_tasks (game_id, creator_id, status) "
                "VALUES (:game_id, :creator_id, 'unknown')"
            ),
            {"game_id": game_id, "creator_id": creator_id},
        )


def test_a_game_can_have_drafts_but_only_one_published_version(migrated_database):
    engine, _ = migrated_database
    with engine.begin() as connection:
        creator_id = connection.scalar(
            text(
                "INSERT INTO users (email, hashed_password) "
                "VALUES ('owner@example.test', 'test-hash') "
                "RETURNING id"
            )
        )
        game_id = connection.scalar(
            text(
                "INSERT INTO games (owner_id, title, description, tags) "
                "VALUES (:owner_id, '点击消色', '消完一屏获胜', ARRAY['益智']) RETURNING id"
            ),
            {"owner_id": creator_id},
        )
        connection.execute(
            text(
                "INSERT INTO game_versions (game_id, manifest_key, status) "
                "VALUES (:game_id, 'games/v1/manifest.json', 'published'), "
                "(:game_id, 'games/v2/manifest.json', 'draft'), "
                "(:game_id, 'games/v3/manifest.json', 'draft')"
            ),
            {"game_id": game_id},
        )
    with pytest.raises(IntegrityError), engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO game_versions (game_id, manifest_key, status) "
                "VALUES (:game_id, 'games/v4/manifest.json', 'published')"
            ),
            {"game_id": game_id},
        )
