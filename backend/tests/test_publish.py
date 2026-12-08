"""Integration tests for POST /api/games/{game_id}/publish.

Stories covered: S4 (创作者发布，访客游玩).

Each test gets an isolated DB schema (via migrated_database) and uses the real
MinIO bucket (via a session-scoped storage fixture) so stat_object calls
reflect actual object presence.  Draft GameVersion rows and MinIO objects are
created directly in the test body — no dependency on the ticket-04 pipeline.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from io import BytesIO
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from minio.error import S3Error
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DbSession

from app.config import Settings
from app.main import create_app
from app.models import Game, GameVersion, User
from app.models import Session as SessionModel
from app.routers.publish import get_storage

pytestmark = pytest.mark.integration

SESSION_COOKIE = "session_id"


# ---------------------------------------------------------------------------
# Session-scoped real-storage fixture (avoids module-level import side-effects)
# ---------------------------------------------------------------------------


@pytest.fixture(scope="session")
def real_storage_config():
    """Resolve real MinIO settings once per pytest session."""
    from app.storage import create_storage_client

    settings = Settings()
    storage = create_storage_client(settings)
    return settings, storage


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _upload_bundle(storage_config, game_id: str, version_id: str) -> str:
    """Upload minimal manifest + entry to MinIO; return manifest_key."""
    settings, storage = storage_config
    bucket = settings.minio_bucket
    prefix = f"games/{game_id}/{version_id}"
    manifest = json.dumps(
        {
            "protocol_version": "1",
            "entry": "index.html",
            "title": "Test Game",
            "hint": "hint",
            "assets": [],
            "postMessage": True,
        }
    ).encode()
    entry = (
        b"<html><body>"
        b"<script>window.parent.postMessage({type:'GAME_OVER',score:0},'*')</script>"
        b"</body></html>"
    )
    for key, body in (
        (f"{prefix}/manifest.json", manifest),
        (f"{prefix}/index.html", entry),
    ):
        storage.put_object(bucket, key, BytesIO(body), len(body))
    return f"{prefix}/manifest.json"


def _remove_bundle(storage_config, game_id: str, version_id: str) -> None:
    settings, storage = storage_config
    bucket = settings.minio_bucket
    prefix = f"games/{game_id}/{version_id}"
    for suffix in ("manifest.json", "index.html"):
        try:
            storage.remove_object(bucket, f"{prefix}/{suffix}")
        except Exception:
            pass


def _seed_user_and_game(db: DbSession):
    user = User(email=f"{uuid4().hex}@test.example", hashed_password="x")
    db.add(user)
    db.flush()
    game = Game(owner_id=user.id, title="Test Game", description="desc", tags=[], cover_key=None)
    db.add(game)
    db.flush()
    return user, game


def _make_session_cookie(db: DbSession, user: User) -> str:
    expires = datetime.now(UTC) + timedelta(days=1)
    sess = SessionModel(user_id=user.id, expires_at=expires)
    db.add(sess)
    db.flush()
    return str(sess.id)


# ---------------------------------------------------------------------------
# App fixture (function-scoped, re-uses session-scoped storage config)
# ---------------------------------------------------------------------------


@pytest.fixture
def publish_env(migrated_database, real_storage_config):
    engine, environment = migrated_database
    settings_src, _ = real_storage_config
    settings = Settings.model_validate(
        {
            "database_url": environment["DATABASE_URL"],
            "minio_endpoint": str(settings_src.minio_endpoint),
            "minio_public_endpoint": str(settings_src.minio_public_endpoint),
            "minio_access_key": settings_src.minio_access_key,
            "minio_secret_key": settings_src.minio_secret_key.get_secret_value(),
            "minio_bucket": settings_src.minio_bucket,
            "web_origin": str(settings_src.web_origin),
            "llm_model": "test",
            "llm_api_key": "test",
            "session_secret": "test-secret-32-bytes-longggggggg",
        }
    )
    app = create_app(settings)
    client = TestClient(app, raise_server_exceptions=True)
    yield client, engine, settings


# ---------------------------------------------------------------------------
# Tests — real MinIO
# ---------------------------------------------------------------------------


def test_non_owner_publish_returns_403(publish_env):
    client, engine, settings = publish_env
    with DbSession(engine) as db:
        owner, game = _seed_user_and_game(db)
        other = User(email=f"{uuid4().hex}@test.example", hashed_password="x")
        db.add(other)
        db.flush()
        gid = str(game.id)
        cookie = _make_session_cookie(db, other)
        db.commit()

    resp = client.post(f"/api/games/{gid}/publish", cookies={SESSION_COOKIE: cookie})
    assert resp.status_code == 403


def test_unknown_game_id_returns_404(publish_env):
    client, engine, settings = publish_env
    with DbSession(engine) as db:
        owner = User(email=f"{uuid4().hex}@test.example", hashed_password="x")
        db.add(owner)
        db.flush()
        cookie = _make_session_cookie(db, owner)
        db.commit()

    missing_id = "00000000-0000-0000-0000-000000000000"
    resp = client.post(f"/api/games/{missing_id}/publish", cookies={SESSION_COOKIE: cookie})
    assert resp.status_code == 404


def test_no_draft_returns_409(publish_env):
    client, engine, settings = publish_env
    with DbSession(engine) as db:
        owner, game = _seed_user_and_game(db)
        gid = str(game.id)
        cookie = _make_session_cookie(db, owner)
        db.commit()

    resp = client.post(f"/api/games/{gid}/publish", cookies={SESSION_COOKIE: cookie})
    assert resp.status_code == 409
    assert "草稿" in resp.json()["detail"]


def test_publish_success_draft_becomes_published(publish_env, real_storage_config):
    client, engine, settings = publish_env
    version_id = str(uuid4())
    with DbSession(engine) as db:
        owner, game = _seed_user_and_game(db)
        gid = str(game.id)
        manifest_key = _upload_bundle(real_storage_config, gid, version_id)
        try:
            draft = GameVersion(
                id=version_id, game_id=game.id, manifest_key=manifest_key, status="draft"
            )
            db.add(draft)
            cookie = _make_session_cookie(db, owner)
            db.commit()

            resp = client.post(f"/api/games/{gid}/publish", cookies={SESSION_COOKIE: cookie})
            assert resp.status_code == 200
            body = resp.json()
            assert body["status"] == "published"
            assert body["game_id"] == gid

            ids = {item["id"] for item in client.get("/api/games").json()}
            assert gid in ids
        finally:
            _remove_bundle(real_storage_config, gid, version_id)


def test_repeat_publish_homepage_card_count_unchanged(publish_env, real_storage_config):
    client, engine, settings = publish_env
    version_id = str(uuid4())
    with DbSession(engine) as db:
        owner, game = _seed_user_and_game(db)
        gid = str(game.id)
        manifest_key = _upload_bundle(real_storage_config, gid, version_id)
        try:
            draft = GameVersion(
                id=version_id, game_id=game.id, manifest_key=manifest_key, status="draft"
            )
            db.add(draft)
            cookie = _make_session_cookie(db, owner)
            db.commit()

            r1 = client.post(f"/api/games/{gid}/publish", cookies={SESSION_COOKIE: cookie})
            assert r1.status_code == 200

            r2 = client.post(f"/api/games/{gid}/publish", cookies={SESSION_COOKIE: cookie})
            assert r2.status_code == 409

            cards = [item for item in client.get("/api/games").json() if item["id"] == gid]
            assert len(cards) == 1
        finally:
            _remove_bundle(real_storage_config, gid, version_id)


def test_minio_check_failure_leaves_old_published_intact(publish_env, real_storage_config):
    client, engine, settings = publish_env
    v1_id = str(uuid4())
    with DbSession(engine) as db:
        owner, game = _seed_user_and_game(db)
        gid = str(game.id)
        manifest_key_v1 = _upload_bundle(real_storage_config, gid, v1_id)
        try:
            v1 = GameVersion(
                id=v1_id, game_id=game.id, manifest_key=manifest_key_v1, status="draft"
            )
            db.add(v1)
            cookie = _make_session_cookie(db, owner)
            db.commit()

            r1 = client.post(f"/api/games/{gid}/publish", cookies={SESSION_COOKIE: cookie})
            assert r1.status_code == 200

            # Insert a second draft whose MinIO files deliberately do NOT exist.
            v2_id = str(uuid4())
            with DbSession(engine) as db2:
                v2 = GameVersion(
                    id=v2_id,
                    game_id=game.id,
                    manifest_key=f"games/{gid}/{v2_id}/manifest.json",
                    status="draft",
                )
                db2.add(v2)
                db2.commit()

            r2 = client.post(f"/api/games/{gid}/publish", cookies={SESSION_COOKIE: cookie})
            assert r2.status_code == 409

            cards = [item for item in client.get("/api/games").json() if item["id"] == gid]
            assert len(cards) == 1
        finally:
            _remove_bundle(real_storage_config, gid, v1_id)


def test_two_published_rows_violate_unique_index(publish_env):
    _, engine, _ = publish_env
    with DbSession(engine) as db:
        owner, game = _seed_user_and_game(db)
        v1 = GameVersion(game_id=game.id, manifest_key="k/v1/manifest.json", status="published")
        v2 = GameVersion(game_id=game.id, manifest_key="k/v2/manifest.json", status="published")
        db.add_all([v1, v2])
        with pytest.raises(IntegrityError):
            db.flush()
        db.rollback()


# ---------------------------------------------------------------------------
# Tests — mock storage (validate S3Error branch handling without real MinIO)
# ---------------------------------------------------------------------------


def _make_s3_error(code: str) -> S3Error:
    return S3Error(
        code=code,
        message=code,
        resource="/",
        request_id="test",
        host_id="test",
        response=MagicMock(status=403 if code == "AccessDenied" else 404),
    )


def _build_client_with_mock_storage(migrated_database, real_storage_config, mock_storage):
    """Return a TestClient whose get_storage dependency is overridden with mock_storage."""
    engine, environment = migrated_database
    settings_src, _ = real_storage_config
    settings = Settings.model_validate(
        {
            "database_url": environment["DATABASE_URL"],
            "minio_endpoint": str(settings_src.minio_endpoint),
            "minio_public_endpoint": str(settings_src.minio_public_endpoint),
            "minio_access_key": settings_src.minio_access_key,
            "minio_secret_key": settings_src.minio_secret_key.get_secret_value(),
            "minio_bucket": settings_src.minio_bucket,
            "web_origin": str(settings_src.web_origin),
            "llm_model": "test",
            "llm_api_key": "test",
            "session_secret": "test-secret-32-bytes-longggggggg",
        }
    )
    app = create_app(settings)
    app.dependency_overrides[get_storage] = lambda: mock_storage
    client = TestClient(app, raise_server_exceptions=True)
    return client, engine, settings


def test_no_such_key_on_manifest_returns_409(migrated_database, real_storage_config):
    mock_storage = MagicMock()
    mock_storage.get_object.side_effect = _make_s3_error("NoSuchKey")
    client, engine, settings = _build_client_with_mock_storage(
        migrated_database, real_storage_config, mock_storage
    )
    with DbSession(engine) as db:
        owner, game = _seed_user_and_game(db)
        gid = str(game.id)
        v = GameVersion(
            game_id=game.id,
            manifest_key=f"games/{gid}/v/manifest.json",
            status="draft",
        )
        db.add(v)
        cookie = _make_session_cookie(db, owner)
        db.commit()

    resp = client.post(f"/api/games/{gid}/publish", cookies={SESSION_COOKIE: cookie})
    assert resp.status_code == 409


def test_access_denied_on_manifest_returns_500(migrated_database, real_storage_config):
    mock_storage = MagicMock()
    mock_storage.get_object.side_effect = _make_s3_error("AccessDenied")
    client, engine, settings = _build_client_with_mock_storage(
        migrated_database, real_storage_config, mock_storage
    )
    with DbSession(engine) as db:
        owner, game = _seed_user_and_game(db)
        gid = str(game.id)
        v = GameVersion(
            game_id=game.id,
            manifest_key=f"games/{gid}/v/manifest.json",
            status="draft",
        )
        db.add(v)
        cookie = _make_session_cookie(db, owner)
        db.commit()

    resp = client.post(f"/api/games/{gid}/publish", cookies={SESSION_COOKIE: cookie})
    assert resp.status_code == 500
    assert "MinIO" in resp.json()["detail"]


def test_access_denied_on_entry_returns_500(migrated_database, real_storage_config):
    """manifest read succeeds; stat on entry raises AccessDenied → 500."""
    manifest_content = json.dumps(
        {"protocol_version": "1", "entry": "index.html", "postMessage": True}
    ).encode()

    mock_response = MagicMock()
    mock_response.read.return_value = manifest_content
    mock_response.close = MagicMock()
    mock_response.release_conn = MagicMock()

    mock_storage = MagicMock()
    mock_storage.get_object.return_value = mock_response
    mock_storage.stat_object.side_effect = _make_s3_error("AccessDenied")

    client, engine, settings = _build_client_with_mock_storage(
        migrated_database, real_storage_config, mock_storage
    )
    with DbSession(engine) as db:
        owner, game = _seed_user_and_game(db)
        gid = str(game.id)
        v = GameVersion(
            game_id=game.id,
            manifest_key=f"games/{gid}/v/manifest.json",
            status="draft",
        )
        db.add(v)
        cookie = _make_session_cookie(db, owner)
        db.commit()

    resp = client.post(f"/api/games/{gid}/publish", cookies={SESSION_COOKIE: cookie})
    assert resp.status_code == 500
    assert "MinIO" in resp.json()["detail"]
