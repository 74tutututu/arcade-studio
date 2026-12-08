"""Idempotent seed: three published games, uploaded to MinIO on first start.

game-a and game-b are hand-written bundles. game-c is a copy of a real Create
task's output (task 03d97215-fb5c-4c0f-b2b6-ab5c04d10dfa, version
9bbd36cd-1d7d-4c63-8b3a-7e58ddc834bb, model deepseek-flash); see
static_games/game-c/PROVENANCE.md.

Idempotency is by title, not by owner: if any game already carries one of the
seed titles — for example because the live demo published game-c from the
Create flow — the seed leaves it alone instead of adding a duplicate card.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TypedDict

from minio import Minio
from minio.error import S3Error
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from app.config import Settings
from app.database import create_database_engine
from app.models import Game, GameVersion, User
from app.storage import create_storage_client

logger = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).parent.parent / "static_games"

SEED_EMAIL = "seed@arcade.example"
SEED_HASH = "seed-no-login"

# Only bundle files reach the bucket; PROVENANCE.md documents the copy in the repo.
BUNDLE_SUFFIXES = {".html", ".json", ".png", ".svg", ".js", ".css"}


class SeedGame(TypedDict):
    slug: str
    title: str
    description: str
    tags: list[str]
    cover: str


GAMES: list[SeedGame] = [
    {
        "slug": "game-a",
        "title": "方块接球",
        "description": "键盘左右移动挡板，接到 10 个球获胜，60 秒内未达标则失败。",
        "tags": ["动作", "键盘"],
        "cover": "assets/cover.svg",
    },
    {
        "slug": "game-b",
        "title": "点击消色",
        "description": "点击消除相连同色格子，清空全屏即胜利。",
        "tags": ["益智", "点击"],
        "cover": "assets/cover.svg",
    },
    {
        # Produced by the Create flow; tags match what the packer writes.
        "slug": "game-c",
        "title": "星海猫猫接鱼",
        "description": "用鼠标或方向键移动猫猫，在 20 秒内接到 4 条鱼就赢，漏接的鱼不算数。",
        "tags": ["AI 生成"],
        "cover": "assets/player.png",
    },
]


def _mime(suffix: str) -> str:
    return {
        ".html": "text/html",
        ".json": "application/json",
        ".svg": "image/svg+xml",
        ".png": "image/png",
        ".js": "text/javascript",
        ".css": "text/css",
    }.get(suffix, "application/octet-stream")


def _upload_dir(client: Minio, bucket: str, slug: str) -> None:
    """Upload every bundle file under static_games/<slug>/, skipping existing objects."""
    game_dir = STATIC_DIR / slug
    for path in sorted(game_dir.rglob("*")):
        if not path.is_file() or path.suffix not in BUNDLE_SUFFIXES:
            continue
        key = f"games/{slug}/{path.relative_to(game_dir).as_posix()}"
        try:
            client.stat_object(bucket, key)
            logger.debug("Skipping %s (already exists)", key)
            continue
        except S3Error:
            pass
        client.fput_object(bucket, key, str(path), content_type=_mime(path.suffix))
        logger.info("Uploaded %s → %s", path.name, key)


def _title_exists(db: DbSession, title: str) -> bool:
    return db.execute(select(Game.id).where(Game.title == title).limit(1)).first() is not None


def run(settings: Settings) -> None:
    engine = create_database_engine(settings)
    client = create_storage_client(settings)
    bucket = settings.minio_bucket
    created = 0

    with DbSession(engine) as db:
        # Ensure the seed owner exists (idempotent).
        owner = db.execute(select(User).where(User.email == SEED_EMAIL)).scalar_one_or_none()
        if owner is None:
            owner = User(email=SEED_EMAIL, hashed_password=SEED_HASH)
            db.add(owner)
            db.flush()

        for meta in GAMES:
            if _title_exists(db, meta["title"]):
                # Check whether the existing game has a published version. If it does
                # the seed is behaving correctly (another source already published it).
                # If it doesn't, the game is a draft-only row that blocks seeding — log
                # a warning so the operator knows to restart with a clean volume.
                has_published = db.execute(
                    select(GameVersion.id)
                    .join(Game, Game.id == GameVersion.game_id)
                    .where(Game.title == meta["title"], GameVersion.status == "published")
                    .limit(1)
                ).first()
                if has_published:
                    logger.info("Seed game '%s' already present, skipping", meta["title"])
                else:
                    logger.warning(
                        "seed: '%s' exists but has no published version, skipping — "
                        "restart with a clean volume to reseed",
                        meta["title"],
                    )
                continue

            _upload_dir(client, bucket, meta["slug"])

            game = Game(
                owner_id=owner.id,
                title=meta["title"],
                description=meta["description"],
                tags=meta["tags"],
                cover_key=f"games/{meta['slug']}/{meta['cover']}",
            )
            db.add(game)
            db.flush()
            db.add(
                GameVersion(
                    game_id=game.id,
                    manifest_key=f"games/{meta['slug']}/manifest.json",
                    status="published",
                )
            )
            created += 1
            logger.info("Seeded game '%s' (published)", meta["title"])

        db.commit()
        logger.info("Seed complete: %d new game(s), %d total", created, len(GAMES))

    engine.dispose()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    run(Settings())
