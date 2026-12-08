"""Integration tests for GET /api/games and GET /api/games/:id."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.models import Game, GameVersion, User

pytestmark = pytest.mark.integration


@pytest.fixture
def db_app(migrated_database):
    """Return a TestClient whose settings point at the test schema."""
    engine, environment = migrated_database
    settings = Settings.model_validate(
        {
            "database_url": environment["DATABASE_URL"],
            "minio_endpoint": "http://minio:9000",
            "minio_public_endpoint": "http://localhost:9000",
            "minio_access_key": "test",
            "minio_secret_key": "testtest",
            "minio_bucket": "arcade-games",
            "web_origin": "http://localhost:5173",
            "llm_model": "test",
            "llm_api_key": "test",
            "session_secret": "test-secret-32-bytes-longggggggg",
        }
    )
    test_app = create_app(settings)
    return TestClient(test_app), engine, settings


@pytest.fixture
def seeded(db_app):
    """Insert two published games and one draft; return the client and game ids."""
    client, engine, settings = db_app
    from sqlalchemy.orm import Session as DbSession

    with DbSession(engine) as db:
        owner = User(email="owner@example.test", hashed_password="x")
        db.add(owner)
        db.flush()

        ga = Game(
            owner_id=owner.id,
            title="方块接球",
            description="接 10 个球获胜",
            tags=["动作"],
            cover_key="games/game-a/assets/cover.svg",
        )
        gb = Game(
            owner_id=owner.id,
            title="点击消色",
            description="消完一屏获胜",
            tags=["益智"],
            cover_key="games/game-b/assets/cover.svg",
        )
        gc = Game(
            owner_id=owner.id,
            title="草稿游戏",
            description="未发布",
            tags=[],
            cover_key=None,
        )
        db.add_all([ga, gb, gc])
        db.flush()

        va = GameVersion(
            game_id=ga.id, manifest_key="games/game-a/manifest.json", status="published"
        )
        vb = GameVersion(
            game_id=gb.id, manifest_key="games/game-b/manifest.json", status="published"
        )
        vc = GameVersion(game_id=gc.id, manifest_key="games/game-c/manifest.json", status="draft")
        db.add_all([va, vb, vc])
        db.commit()
        return client, ga.id, gb.id, gc.id, owner.email, settings


def test_list_games_returns_only_published(seeded):
    client, ga_id, gb_id, gc_id, owner_email, settings = seeded
    resp = client.get("/api/games")
    assert resp.status_code == 200
    data = resp.json()
    ids = {item["id"] for item in data}
    assert str(ga_id) in ids
    assert str(gb_id) in ids
    assert str(gc_id) not in ids, "Draft game must not appear in list"


def test_list_games_card_fields(seeded):
    client, ga_id, gb_id, gc_id, owner_email, settings = seeded
    resp = client.get("/api/games")
    assert resp.status_code == 200
    card = next(item for item in resp.json() if item["id"] == str(ga_id))
    assert card["title"] == "方块接球"
    assert card["owner_email"] == owner_email
    assert "cover_url" in card
    assert "published_at" in card
    assert isinstance(card["tags"], list)


def test_list_games_cover_url_uses_public_endpoint(seeded):
    client, ga_id, gb_id, gc_id, owner_email, settings = seeded
    resp = client.get("/api/games")
    card = next(item for item in resp.json() if item["id"] == str(ga_id))
    assert card["cover_url"].startswith("http://localhost:9000")
    assert "games/game-a/assets/cover.svg" in card["cover_url"]


def test_get_game_returns_manifest_url(seeded):
    client, ga_id, gb_id, gc_id, owner_email, settings = seeded
    resp = client.get(f"/api/games/{ga_id}")
    assert resp.status_code == 200
    data = resp.json()
    assert "manifest_url" in data
    assert "manifest.json" in data["manifest_url"]
    assert data["manifest_url"].startswith("http://localhost:9000")


def test_get_game_draft_returns_404(seeded):
    client, ga_id, gb_id, gc_id, owner_email, settings = seeded
    resp = client.get(f"/api/games/{gc_id}")
    assert resp.status_code == 404


def test_get_game_unknown_id_returns_404(seeded):
    client, ga_id, gb_id, gc_id, owner_email, settings = seeded
    resp = client.get("/api/games/00000000-0000-0000-0000-000000000000")
    assert resp.status_code == 404
