"""Public game listing and detail routes backed by games/game_versions."""

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from app.config import Settings
from app.deps import get_session, get_settings
from app.models import Game, GameVersion, User
from app.routers.auth import get_current_user
from app.storage import public_url

router = APIRouter(prefix="/api/games", tags=["games"])


class GameCard(BaseModel):
    id: UUID
    title: str
    description: str
    tags: list[str]
    cover_url: str | None
    owner_email: str
    published_at: datetime


class GameDetail(GameCard):
    manifest_url: str


class VersionDetail(BaseModel):
    id: UUID
    game_id: UUID
    status: str
    created_at: datetime
    manifest_url: str


def _card_from(
    game: Game, owner_email: str, published_at: datetime, settings: Settings
) -> GameCard:
    return GameCard(
        id=game.id,
        title=game.title,
        description=game.description,
        tags=list(game.tags or []),
        cover_url=public_url(settings, game.cover_key) if game.cover_key else None,
        owner_email=owner_email,
        published_at=published_at,
    )


@router.get("", response_model=list[GameCard])
def list_games(
    db: Annotated[DbSession, Depends(get_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> list[GameCard]:
    rows = db.execute(
        select(Game, GameVersion, User)
        .join(GameVersion, (GameVersion.game_id == Game.id) & (GameVersion.status == "published"))
        .join(User, User.id == Game.owner_id)
        .distinct(Game.id)
        .order_by(Game.id, GameVersion.created_at.desc())
    ).all()
    return [
        _card_from(game, owner.email, version.created_at, settings) for game, version, owner in rows
    ]


@router.get("/{game_id}", response_model=GameDetail)
def get_game(
    game_id: UUID,
    db: Annotated[DbSession, Depends(get_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> GameDetail:
    row = db.execute(
        select(Game, GameVersion, User)
        .join(GameVersion, (GameVersion.game_id == Game.id) & (GameVersion.status == "published"))
        .join(User, User.id == Game.owner_id)
        .where(Game.id == game_id)
    ).first()
    if row is None:
        raise HTTPException(status_code=404, detail="Game not found")
    game, version, owner = row
    return GameDetail(
        **_card_from(game, owner.email, version.created_at, settings).model_dump(),
        manifest_url=public_url(settings, version.manifest_key),
    )


@router.get("/{game_id}/versions/{version_id}", response_model=VersionDetail)
def get_version(
    game_id: UUID,
    version_id: UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[DbSession, Depends(get_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> VersionDetail:
    """Owner-only preview of one version, including drafts that are not yet published."""
    game = db.get(Game, game_id)
    if game is None or game.owner_id != current_user.id:
        raise HTTPException(status_code=404, detail="Game not found")
    version = db.get(GameVersion, version_id)
    if version is None or version.game_id != game_id:
        raise HTTPException(status_code=404, detail="Version not found")
    return VersionDetail(
        id=version.id,
        game_id=version.game_id,
        status=version.status,
        created_at=version.created_at,
        manifest_url=public_url(settings, version.manifest_key),
    )
