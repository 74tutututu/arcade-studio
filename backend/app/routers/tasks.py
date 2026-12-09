"""POST /api/tasks and GET /api/tasks/:id."""

from __future__ import annotations

import io
import logging
from pathlib import PurePath
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from minio import Minio
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from app.asset_processing import validate_upload
from app.asset_selection import MAX_TASK_ASSETS, mentioned_assets
from app.config import Settings
from app.deps import get_session, get_settings, get_storage
from app.models import (
    AgentStep,
    Asset,
    Game,
    GameVersion,
    GenerationTask,
    GenerationTaskAsset,
    User,
)
from app.routers.auth import get_current_user
from app.storage import public_url

router = APIRouter(prefix="/api/tasks", tags=["tasks"])

_MAX_FILE_BYTES = 5 * 1024 * 1024  # 5 MB
_PLACEHOLDER_TITLE = "生成中"
logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Response schemas
# ---------------------------------------------------------------------------


class AgentStepOut(BaseModel):
    id: UUID
    step_name: str
    model: str | None
    input_summary: str
    output_summary: str


class TaskAssetOut(BaseModel):
    number: int
    filename: str | None


class TaskOut(BaseModel):
    id: UUID
    status: str
    current_step: str | None
    error_summary: str | None
    game_id: UUID
    steps: list[AgentStepOut]
    assets: list[TaskAssetOut]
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
    file: Annotated[list[UploadFile], File()],
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[DbSession, Depends(get_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    storage: Annotated[Minio, Depends(get_storage)],
    asset_numbers: Annotated[list[int] | None, Form()] = None,
) -> CreateTaskOut:
    prompt = prompt.strip()
    if not prompt:
        raise HTTPException(status_code=400, detail="Prompt must not be empty")
    if not 1 <= len(file) <= MAX_TASK_ASSETS:
        names = "、".join(upload.filename or "未命名文件" for upload in file[MAX_TASK_ASSETS:])
        raise HTTPException(status_code=400, detail=f"每次上传 1–5 张图片。超出数量上限：{names}")
    numbers = asset_numbers if asset_numbers is not None else list(range(1, len(file) + 1))
    if (
        len(numbers) != len(file)
        or numbers != sorted(set(numbers))
        or not (1 <= numbers[0] <= numbers[-1] <= MAX_TASK_ASSETS)
    ):
        raise HTTPException(
            status_code=400, detail="素材编号必须按 1–5 的顺序提交，每个编号只能使用一次"
        )
    missing = mentioned_assets(prompt) - set(numbers)
    if missing:
        labels = "、".join(f"图 {number}" for number in sorted(missing))
        raise HTTPException(status_code=400, detail=f"创意引用了未上传的素材：{labels}")

    uploads: list[tuple[int, str, Asset, bytes]] = []
    for number, upload in zip(numbers, file, strict=True):
        filename = upload.filename or "未命名文件"
        raw = upload.file.read(_MAX_FILE_BYTES + 1)
        if len(raw) > _MAX_FILE_BYTES:
            raise HTTPException(status_code=400, detail=f"{filename}：文件大小不能超过 5 MB")
        try:
            mime_type, suffix = validate_upload(raw, PurePath(filename).suffix.lower())
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=f"{filename}：{exc}") from exc
        asset_id = uuid4()
        asset = Asset(
            id=asset_id,
            user_id=current_user.id,
            storage_key=f"assets/{asset_id}{suffix}",
            mime_type=mime_type,
            size_bytes=len(raw),
        )
        uploads.append((number, filename, asset, raw))
    # The game row starts as a placeholder; packer fills in the generated metadata.
    game = Game(
        owner_id=current_user.id,
        title=_PLACEHOLDER_TITLE,
        description="",
        tags=[],
        cover_key=None,
    )
    db.add_all([game, *(asset for _, _, asset, _ in uploads)])
    db.flush()

    # The task owns its inputs; nothing about them is inferred from the game row.
    task = GenerationTask(
        game_id=game.id,
        creator_id=current_user.id,
        prompt=prompt,
        input_asset_key=uploads[0][2].storage_key if len(uploads) == 1 else None,
        status="pending",
    )
    db.add(task)
    db.flush()
    task_id = task.id
    attempted_keys: list[str] = []
    try:
        for number, filename, asset, raw in uploads:
            db.add(
                GenerationTaskAsset(
                    task_id=task_id, asset_number=number, asset_id=asset.id, filename=filename
                )
            )
            attempted_keys.append(asset.storage_key)
            storage.put_object(
                settings.minio_bucket,
                asset.storage_key,
                io.BytesIO(raw),
                length=len(raw),
                content_type=asset.mime_type,
            )
        db.commit()
    except Exception:
        for key in attempted_keys:
            try:
                storage.remove_object(settings.minio_bucket, key)
            except Exception:
                logger.exception("Could not clean up task upload %s", key)
        raise

    return CreateTaskOut(task_id=task_id)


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

    assets = [
        TaskAssetOut(number=row.asset_number, filename=row.filename)
        for row in db.scalars(
            select(GenerationTaskAsset)
            .where(GenerationTaskAsset.task_id == task.id)
            .order_by(GenerationTaskAsset.asset_number)
        )
    ]
    if not assets and task.input_asset_key:
        assets.append(TaskAssetOut(number=1, filename=None))

    return TaskOut(
        assets=assets,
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
