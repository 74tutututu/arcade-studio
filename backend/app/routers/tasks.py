"""POST /api/tasks and GET /api/tasks/:id."""

from __future__ import annotations

import io
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from minio import Minio
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from app.config import Settings
from app.deps import get_session, get_settings, get_storage
from app.models import AgentStep, Asset, Game, GameVersion, GenerationTask, User
from app.routers.auth import get_current_user
from app.storage import public_url

router = APIRouter(prefix="/api/tasks", tags=["tasks"])

_MAX_FILE_BYTES = 5 * 1024 * 1024  # 5 MB
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_PLACEHOLDER_TITLE = "生成中"


# ---------------------------------------------------------------------------
# Response schemas
# ---------------------------------------------------------------------------


class AgentStepOut(BaseModel):
    id: UUID
    step_name: str
    model: str | None
    input_summary: str
    output_summary: str


class TaskOut(BaseModel):
    id: UUID
    status: str
    current_step: str | None
    error_summary: str | None
    game_id: UUID
    steps: list[AgentStepOut]
    # The task's version once packer has written one, whatever its status. The
    # Create flow needs this to preview the result and to tell "already
    # published" apart from "still a draft" after a page reload.
    version_id: UUID | None
    version_status: str | None
    # Kept for older clients: only filled while the version is still a draft.
    draft_version_id: UUID | None
    # Manifest of the task's version (draft or published); null before packer.
    preview_manifest_url: str | None


class CreateTaskOut(BaseModel):
    task_id: UUID


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@router.post("", response_model=CreateTaskOut, status_code=201)
def create_task(
    prompt: Annotated[str, Form()],
    file: Annotated[UploadFile, File()],
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[DbSession, Depends(get_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    storage: Annotated[Minio, Depends(get_storage)],
) -> CreateTaskOut:
    prompt = prompt.strip()
    if not prompt:
        raise HTTPException(status_code=400, detail="Prompt must not be empty")
    if file.content_type not in ("image/png", "image/x-png"):
        raise HTTPException(status_code=400, detail="File must be a PNG image")

    raw = file.file.read()
    if len(raw) > _MAX_FILE_BYTES:
        raise HTTPException(status_code=400, detail="File must be ≤ 5 MB")
    # A declared content type is not proof: require the full eight-byte PNG signature.
    if not raw.startswith(_PNG_SIGNATURE):
        raise HTTPException(status_code=400, detail="File must be a PNG image")

    asset_id = uuid4()
    storage_key = f"assets/{asset_id}.png"
    asset = Asset(
        id=asset_id,
        user_id=current_user.id,
        storage_key=storage_key,
        mime_type="image/png",
        size_bytes=len(raw),
    )
    # The game row starts as a placeholder; packer fills in the generated metadata.
    game = Game(
        owner_id=current_user.id,
        title=_PLACEHOLDER_TITLE,
        description="",
        tags=[],
        cover_key=None,
    )
    db.add_all([asset, game])
    db.flush()

    storage.put_object(
        settings.minio_bucket,
        storage_key,
        io.BytesIO(raw),
        length=len(raw),
        content_type="image/png",
    )

    # The task owns its inputs; nothing about them is inferred from the game row.
    task = GenerationTask(
        game_id=game.id,
        creator_id=current_user.id,
        prompt=prompt,
        input_asset_key=storage_key,
        status="pending",
    )
    db.add(task)
    db.flush()

    return CreateTaskOut(task_id=task.id)


@router.get("/{task_id}", response_model=TaskOut)
def get_task(
    task_id: UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[DbSession, Depends(get_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> TaskOut:
    task = db.get(GenerationTask, task_id)
    if task is None or task.creator_id != current_user.id:
        # 404 rather than 403: never reveal whether someone else's task exists.
        raise HTTPException(status_code=404, detail="Task not found")

    steps = (
        db.execute(
            select(AgentStep)
            .where(AgentStep.task_id == task.id)
            .order_by(AgentStep.created_at, AgentStep.id)
        )
        .scalars()
        .all()
    )

    # Latest version regardless of status: publishing flips the row from draft
    # to published, and the Create flow must keep the preview handle afterwards.
    version = db.execute(
        select(GameVersion)
        .where(GameVersion.game_id == task.game_id)
        .order_by(GameVersion.created_at.desc(), GameVersion.id.desc())
        .limit(1)
    ).scalar_one_or_none()

    return TaskOut(
        id=task.id,
        status=task.status,
        current_step=task.current_step,
        error_summary=task.error_summary,
        game_id=task.game_id,
        steps=[
            AgentStepOut(
                id=step.id,
                step_name=step.step_name,
                model=step.model,
                input_summary=step.input_summary,
                output_summary=step.output_summary,
            )
            for step in steps
        ],
        version_id=version.id if version else None,
        version_status=version.status if version else None,
        draft_version_id=(
            version.id if version is not None and version.status == "draft" else None
        ),
        preview_manifest_url=public_url(settings, version.manifest_key) if version else None,
    )
