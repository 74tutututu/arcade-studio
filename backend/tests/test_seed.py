"""The seed must leave a fresh volume with three published, playable games.

Runs against an isolated schema and an isolated bucket, so the demo data in the
Compose volume is never touched.
"""

from __future__ import annotations

from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from app.config import Settings
from app.models import Game, GameVersion, User
from app.seed import GAMES, SEED_EMAIL, run
from app.storage import create_storage_client, initialize_bucket

pytestmark = pytest.mark.integration


@pytest.fixture
def seed_env(migrated_database):
    engine, environment = migrated_database
    bucket = f"seed-test-{uuid4().hex[:12]}"
    settings = Settings(
        database_url=environment["DATABASE_URL"],
        minio_bucket=bucket,
    )
    storage = create_storage_client(settings)
    initialize_bucket(storage, bucket)
    try:
        yield settings, engine, storage
    finally:
        for obj in storage.list_objects(bucket, recursive=True):
            storage.remove_object(bucket, obj.object_name)
        storage.remove_bucket(bucket)


def _games(engine) -> list[Game]:
    with DbSession(engine) as db:
        return list(db.execute(select(Game).order_by(Game.title)).scalars())


def _published_versions(engine) -> dict[str, GameVersion]:
    with DbSession(engine) as db:
        rows = db.execute(select(GameVersion).where(GameVersion.status == "published")).scalars()
        by_game = {}
        for version in rows:
            game = db.get(Game, version.game_id)
            assert game is not None
            by_game[game.title] = version
        return by_game


def test_seed_creates_three_published_games_with_playable_bundles(seed_env):
    settings, engine, storage = seed_env

    run(settings)

    games = _games(engine)
    assert sorted(game.title for game in games) == sorted(meta["title"] for meta in GAMES)
    assert all(game.owner_id == games[0].owner_id for game in games)

    versions = _published_versions(engine)
    assert sorted(versions) == sorted(meta["title"] for meta in GAMES)
    for meta in GAMES:
        version = versions[meta["title"]]
        manifest = storage.get_object(settings.minio_bucket, version.manifest_key)
        try:
            body = manifest.read()
        finally:
            manifest.close()
            manifest.release_conn()
        assert b'"protocol_version"' in body

        game = next(game for game in games if game.title == meta["title"])
        assert game.cover_key == f"games/{meta['slug']}/{meta['cover']}"
        storage.stat_object(settings.minio_bucket, game.cover_key)


def test_game_c_is_the_bundle_produced_by_the_create_task(seed_env):
    settings, engine, storage = seed_env

    run(settings)

    version = _published_versions(engine)["星海猫猫接鱼"]
    prefix = version.manifest_key.rsplit("/", 1)[0]
    for name in ("manifest.json", "index.html", "assets/player.png"):
        storage.stat_object(settings.minio_bucket, f"{prefix}/{name}")

    entry = storage.get_object(settings.minio_bucket, f"{prefix}/index.html")
    try:
        html = entry.read().decode()
    finally:
        entry.close()
        entry.release_conn()
    # The bundle is the real DeepSeek-generated game: cat sprite, 4-fish goal, contract.
    assert "assets/player.png" in html
    assert "var TARGET = 4;" in html
    assert "window.parent.postMessage" in html


def test_seed_is_idempotent(seed_env):
    settings, engine, _ = seed_env

    run(settings)
    first_ids = sorted(str(game.id) for game in _games(engine))
    run(settings)

    assert sorted(str(game.id) for game in _games(engine)) == first_ids
    assert len(_published_versions(engine)) == len(GAMES)


def test_existing_published_game_with_the_same_title_is_not_duplicated(seed_env):
    """A live demo that published game-c from the Create flow keeps exactly one cat card."""
    settings, engine, storage = seed_env
    with DbSession(engine) as db:
        owner = db.execute(select(User).where(User.email == SEED_EMAIL)).scalar_one_or_none()
        if owner is None:
            owner = User(email=SEED_EMAIL, hashed_password="seed-no-login")
            db.add(owner)
            db.flush()
        existing = Game(
            owner_id=owner.id,
            title="星海猫猫接鱼",
            description="用鼠标或方向键移动猫猫，在 20 秒内接到 4 条鱼就赢，漏接的鱼不算数。",
            tags=["AI 生成"],
            cover_key=f"games/{uuid4()}/assets/player.png",
        )
        db.add(existing)
        db.flush()
        # Give it a published version so the seed recognises it as "already seeded".
        db.add(
            GameVersion(
                game_id=existing.id,
                manifest_key=f"games/{uuid4()}/manifest.json",
                status="published",
            )
        )
        db.commit()
        existing_id = existing.id

    run(settings)
    run(settings)  # second run must also be idempotent

    cats = [game for game in _games(engine) if game.title == "星海猫猫接鱼"]
    assert len(cats) == 1, "seed must not create a duplicate cat card"
    assert cats[0].id == existing_id
    # The other two seed games are still created and published.
    versions = _published_versions(engine)
    assert len(versions) == 3
    assert "星海猫猫接鱼" in versions
    assert versions["星海猫猫接鱼"].game_id == existing_id


def test_draft_only_game_does_not_block_seed_but_logs_warning(seed_env, caplog):
    """A game with no published version logs a warning and seed skips it."""
    import logging

    settings, engine, storage = seed_env
    with DbSession(engine) as db:
        owner = db.execute(select(User).where(User.email == SEED_EMAIL)).scalar_one_or_none()
        if owner is None:
            owner = User(email=SEED_EMAIL, hashed_password="seed-no-login")
            db.add(owner)
            db.flush()
        orphan = Game(
            owner_id=owner.id,
            title="星海猫猫接鱼",
            description="draft only",
            tags=[],
            cover_key=None,
        )
        db.add(orphan)
        db.commit()

    with caplog.at_level(logging.WARNING, logger="app.seed"):
        run(settings)

    assert any("no published version" in m for m in caplog.messages), (
        "seed must warn when a same-title game has no published version"
    )
    # The other two seed games are created; the draft cat is skipped entirely.
    versions = _published_versions(engine)
    assert sorted(versions) == ["方块接球", "点击消色"]
