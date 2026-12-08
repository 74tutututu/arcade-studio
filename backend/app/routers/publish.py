"""Publish endpoint: POST /api/games/{game_id}/publish.

Design note (old published row deletion):
  game_versions has a partial unique index ux_game_versions_published_game that
  allows at most one published row per game.  When a new draft is promoted the
  existing published row is deleted rather than set back to draft, because:
  - MinIO objects are immutable and content-addressed; the files remain
    accessible by their storage keys even after the DB row is gone.
  - The DB row exists solely to power the homepage index (GET /api/games).
  - Deletion is simpler than re-validating a "downgraded" version and avoids
    a second constraint dance.
"""

import json
from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from minio import Minio
from minio.error import S3Error
from pydantic import BaseModel
from sqlalchemy import delete, select
from sqlalchemy.orm import Session as DbSession

from app.config import Settings
from app.deps import get_session, get_settings, get_storage
from app.models import Game, GameVersion, User
from app.routers.auth import get_current_user

router = APIRouter(prefix="/api/games", tags=["publish"])


class VersionOut(BaseModel):
    id: UUID
    game_id: UUID
    manifest_key: str
    status: str
    created_at: datetime


def _stat_or_raise(storage: Minio, bucket: str, key: str) -> None:
    """Stat one object; raise 409 if absent, 500 if access is denied."""
    try:
        storage.stat_object(bucket, key)
    except S3Error as exc:
        if exc.code in ("NoSuchKey", "NoSuchObject"):
            raise HTTPException(
                status_code=409, detail=f"产物文件不存在，发布中止: {key}"
            ) from None
        if exc.code == "AccessDenied":
            raise HTTPException(
                status_code=500,
                detail="对象存储访问被拒绝，请检查 MinIO 配置",
            ) from None
        raise  # unexpected error — propagate as 500


@router.post("/{game_id}/publish", response_model=VersionOut)
def publish_game(
    game_id: UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[DbSession, Depends(get_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    storage: Annotated[Minio, Depends(get_storage)],
) -> VersionOut:
    game = db.get(Game, game_id)
    if game is None:
        raise HTTPException(status_code=404, detail="Game not found")
    if game.owner_id != current_user.id:
        raise HTTPException(status_code=403, detail="Not the game owner")

    # Pick the most-recently created draft version for this game.
    draft = db.execute(
        select(GameVersion)
        .where(GameVersion.game_id == game_id, GameVersion.status == "draft")
        .order_by(GameVersion.created_at.desc())
    ).scalar_one_or_none()
    if draft is None:
        raise HTTPException(status_code=409, detail="没有可发布的草稿版本")

    # Read the manifest to discover the actual entry filename, then verify
    # both the manifest and the entry exist in object storage.  This guards
    # against incomplete bundles without hard-coding "index.html".
    manifest_key = draft.manifest_key
    base_path = manifest_key.rsplit("/", 1)[0]

    try:
        response = storage.get_object(settings.minio_bucket, manifest_key)
        try:
            manifest_data = json.loads(response.read())
        finally:
            response.close()
            response.release_conn()
        entry_filename = manifest_data.get("entry", "index.html")
    except S3Error as exc:
        if exc.code in ("NoSuchKey", "NoSuchObject"):
            raise HTTPException(
                status_code=409,
                detail=f"产物文件不存在，发布中止: {manifest_key}",
            ) from None
        if exc.code == "AccessDenied":
            raise HTTPException(
                status_code=500,
                detail="对象存储访问被拒绝，请检查 MinIO 配置",
            ) from None
        raise

    entry_key = f"{base_path}/{entry_filename}"
    _stat_or_raise(storage, settings.minio_bucket, entry_key)

    # Switch versions inside the transaction owned by get_session.
    # Delete the existing published row (if any) first so the partial unique
    # index constraint is never violated.
    db.execute(
        delete(GameVersion).where(
            GameVersion.game_id == game_id,
            GameVersion.status == "published",
        )
    )
    draft.status = "published"
    db.flush()

    return VersionOut(
        id=draft.id,
        game_id=draft.game_id,
        manifest_key=draft.manifest_key,
        status=draft.status,
        created_at=draft.created_at,
    )
