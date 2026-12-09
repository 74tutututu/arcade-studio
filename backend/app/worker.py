"""Generation worker: hand-rolled state machine (ADR-0002).

planner -> implementer -> validator -> repair (<= 2) -> packer

``process_task`` runs one task to a terminal state and is what tests call directly.
``main`` polls pending tasks every 2 seconds.

The task and its numbered associations own the inputs. The game row only ever holds
generated metadata, which packer writes after the bundle is uploaded.
"""

from __future__ import annotations

import base64
import io
import json
import logging
import os
import re
import signal
import sys
import time
import traceback
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from html.parser import HTMLParser
from pathlib import Path
from threading import Event
from types import FrameType
from typing import TypeVar
from uuid import UUID, uuid4

from minio import Minio
from minio.error import S3Error
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session as DbSession
from sqlalchemy.orm import sessionmaker
from urllib3.exceptions import HTTPError

from app.asset_processing import (
    TRIM_WHITE_BORDER,
    RecoloredAsset,
    normalize_to_png,
    prepare_png,
    vision_contact_sheet,
    vision_png,
)
from app.asset_selection import mentioned_assets
from app.config import Settings
from app.database import create_database_engine
from app.health import dependencies_ready
from app.llm.client import LLMClient, MockLLMClient, OpenAIClient
from app.models import AgentStep, Asset, Game, GameVersion, GenerationTask, GenerationTaskAsset
from app.multi_asset_planning import (
    MULTI_ASSET_INSTRUCTIONS,
    ImageChoice,
    image_instructions,
    parse_image_choices,
)
from app.storage import create_storage_client

HEARTBEAT_PATH = Path("/tmp/arcade-worker-heartbeat")
POLL_SECONDS = 2
MAX_REPAIRS = 2
RUNNING_LEASE = timedelta(minutes=5)  # reclaim a task abandoned by a dead worker
LLM_ATTEMPTS = 2  # one call plus one retry on model failure
SUMMARY_LIMIT = 2000
ASSET_PATH = "assets/player.png"
PNG_DATA_URL_PREFIX = "data:image/png;base64,"
SPEC_FIELDS = ("title", "hint", "mechanics", "win_condition", "asset_usage")

logger = logging.getLogger(__name__)
T = TypeVar("T")

# window.parent.postMessage and bare parent.postMessage are both acceptable.
_POSTMESSAGE = re.compile(r"(window\.)?parent\.postMessage")
_INLINE_PNG = re.compile(re.escape(PNG_DATA_URL_PREFIX) + r"[a-z0-9+/]+={0,2}", re.IGNORECASE)


# ---------------------------------------------------------------------------
# LLM factory
# ---------------------------------------------------------------------------


def build_llm_client(settings: Settings) -> LLMClient:
    if os.environ.get("LLM_MOCK", "").strip() == "1":
        logger.info("LLM_MOCK=1: using MockLLMClient")
        return MockLLMClient(valid=True)
    return OpenAIClient(
        api_key=settings.llm_api_key.get_secret_value(),
        model=settings.llm_model,
        base_url=settings.llm_base_url,
        timeout=settings.llm_timeout,
        reasoning_effort=settings.llm_reasoning_effort or None,
        max_tokens=settings.llm_max_tokens,
    )


# ---------------------------------------------------------------------------
# Deterministic validator
# ---------------------------------------------------------------------------


def _redact_inline_png(text: str) -> str:
    return _INLINE_PNG.sub("[inline PNG omitted]", text)


def _summary(text: str) -> str:
    return _redact_inline_png(text)[:SUMMARY_LIMIT]


def validate_html(html: str) -> list[str]:
    """Runtime-contract checks on the entry document; empty list means pass."""
    if not html.strip():
        return ["Entry index.html is missing or empty"]
    errors: list[str] = []
    if "<html" not in html.lower():
        errors.append("Entry index.html is missing the <html> tag")
    if not _POSTMESSAGE.search(html):
        errors.append("Entry index.html never calls parent.postMessage (GAME_OVER contract)")
    try:
        parser = HTMLParser()
        parser.feed(html)
        parser.close()
    except Exception as exc:  # noqa: BLE001 - any parser failure is a validation error
        errors.append(f"Entry index.html could not be parsed: {exc}")
    return errors


def validate_bundle(
    html: str, asset_paths: list[str], storage: Minio, bucket: str, asset_keys: list[str]
) -> list[str]:
    errors = validate_html(html)
    entry = re.sub(r"<!--.*?-->", "", html, flags=re.DOTALL)
    for path in asset_paths:
        # A path in the manifest or an HTML comment alone cannot load an image.
        if path not in entry:
            errors.append(f"Entry index.html never references the declared asset {path}")
    for key in asset_keys:
        try:
            storage.stat_object(bucket, key)
        except S3Error:
            errors.append(f"Declared asset is missing from storage: {key}")
    return errors


# ---------------------------------------------------------------------------
# LLM output parsing and prompts
# ---------------------------------------------------------------------------

_FENCE = re.compile(r"^\s*```[a-zA-Z]*\s*\n(.*?)\n\s*```\s*$", re.DOTALL)
_ASSET_COLOR = re.compile(r"#[0-9a-fA-F]{6}")
_ASSET_COLOR_IN_TEXT = re.compile(r"#[0-9a-fA-F]{6}(?![0-9a-fA-F])")
_IDEA_CLAUSE = re.compile(r"[。！？；;!?\n]+")
_NUMBERED_CLAUSE = re.compile(
    r"[,，]\s*(?=(?:图片?|images?|assets?|第)\s*#?\s*[0-9０-９一二三四五])", re.I
)
_KEEP_COLOR = re.compile(
    r"不要|不得|别把|不改|无需改|保留.{0,12}原色|保持.{0,12}原色|"
    r"\b(?:don't|do not|never)\b|\b(?:keep|preserve)\b.{0,28}\boriginal colou?r",
    re.IGNORECASE,
)
_RECOLOR_INTENT = re.compile(
    r"改成|改为|改色|做成|换成|换色|染成|染色|着色|重绘|变成|颜色版本|色版本|色变体|"
    r"\b(?:recolou?r|tint|dye|colour variants?|color variants?|change.{0,36}colou?r)\b",
    re.IGNORECASE,
)
_GAME_DECORATION = re.compile(r"底牌|底色|卡底|背景色|\b(?:tile backs?|background colou?r)\b", re.I)
MAX_ASSET_COLORS = 6


def strip_fences(text: str) -> str:
    match = _FENCE.match(text)
    return match.group(1) if match else text.strip()


def _explicit_color_source(source: str, idea: str, color: str, number: int | None = None) -> bool:
    # Check context as well as the excerpt so a model cannot drop a preceding negation.
    source_text = source.strip().rstrip("。！？；;!?")
    if not _RECOLOR_INTENT.search(source_text) or _GAME_DECORATION.search(source_text):
        return False
    clauses = _IDEA_CLAUSE.split(idea)
    if number is not None:
        clauses = [part for clause in clauses for part in _NUMBERED_CLAUSE.split(clause)]
        if number not in mentioned_assets(source_text):
            return False
    for clause in clauses:
        if source_text.casefold() not in clause.casefold() or _KEEP_COLOR.search(clause):
            continue
        explicit_hexes = {value.lower() for value in _ASSET_COLOR_IN_TEXT.findall(clause)}
        if not explicit_hexes or color.lower() in explicit_hexes:
            return True
    return False


def parse_spec(text: str, idea: str) -> tuple[dict[str, str], list[str]]:
    data = json.loads(strip_fences(text))
    return _spec_fields(data), _parse_asset_colors(
        data.get("asset_recolors") if isinstance(data, dict) else None, idea
    )


def _spec_fields(data: object) -> dict[str, str]:
    if not isinstance(data, dict):
        raise ValueError("spec must be a JSON object")
    missing = [field for field in SPEC_FIELDS if not str(data.get(field, "")).strip()]
    if missing:
        raise ValueError(f"spec is missing fields: {', '.join(missing)}")
    spec = {field: str(data[field]).strip() for field in SPEC_FIELDS}
    if data.get("asset_treatment") == TRIM_WHITE_BORDER:
        spec["asset_treatment"] = TRIM_WHITE_BORDER
    return spec


def _parse_asset_colors(raw_recolors: object, idea: str, number: int | None = None) -> list[str]:
    colors: list[str] = []
    if isinstance(raw_recolors, list):
        for recolor in raw_recolors:
            if not isinstance(recolor, dict):
                continue
            color, source = recolor.get("color"), recolor.get("source")
            if (
                isinstance(color, str)
                and _ASSET_COLOR.fullmatch(color)
                and isinstance(source, str)
                and source.strip()
                and _explicit_color_source(source.strip(), idea, color, number)
                and color.lower() not in colors
            ):
                colors.append(color.lower())
                if len(colors) == MAX_ASSET_COLORS:
                    break
    return colors


# Each system prompt names its agent role; MockLLMClient dispatches on "planner".
PLANNER_SYSTEM = (
    "You are the planner agent of a browser mini-game generator. Turn the creator's idea "
    "into a gameplay spec. Reply with one JSON object only, with string fields: title, "
    "hint (one line telling the player how to play and win, in the creator's language), "
    "mechanics, win_condition, asset_usage. Keep numeric rules from the idea exact "
    "(time limits, counts)."
)

ASSET_RECOLOR_INSTRUCTIONS = (
    " If the creator explicitly asks to recolor the uploaded image itself, include "
    "asset_recolors: an array of objects with color (a #RRGGBB hex value) and source "
    "(copy a complete affirmative recoloring phrase from the creator's idea, including the "
    "action and colors, in its original language). Include only explicitly requested colors "
    "and preserve any exact hex value. For example, use color #0055FF and source "
    "'猫图改成蓝色和紫色' for the blue variant if that exact phrase appears in the idea. "
    "Keep asset_recolors empty for original colors, "
    "decorations, tile backgrounds, or when the idea does not request a recolored image."
)

IMPLEMENTER_SYSTEM = (
    "You are the implementer agent of a browser mini-game generator. Write one complete, "
    "self-contained index.html (inline CSS and JS, no external network requests). "
    "Load the bundled PNGs and display them during gameplay as directed by the supplied "
    "paths and asset_usage. When the game ends (win or lose) call "
    "window.parent.postMessage({ type: 'GAME_OVER', score: <number>, won: <boolean> }, '*'). "
    "Show the hint on screen. "
    "Keep the code concise; implement the core gameplay first and skip non-essential "
    "visual polish. "
    "Reply with the HTML document only."
)

ORIGINAL_PLAYER_INSTRUCTION = (
    " When the creator's idea or gameplay spec assigns the uploaded image to the player character: "
    f"You MUST load and display the player image from '{ASSET_PATH}' "
    "in the game canvas, as the main character sprite."
)
RECOLORED_PLAYER_INSTRUCTION = (
    " If the creator requested a recolored player character, draw the matching bundled "
    "recolored PNG as the main character sprite in the game canvas."
)


def implementer_prompt(
    spec: dict[str, str],
    idea: str,
    asset_path: str | None,
    variants: tuple[RecoloredAsset, ...],
) -> str:
    parts = [
        "Gameplay spec:\n" + json.dumps(spec, ensure_ascii=False, indent=2),
        f"Creator idea:\n{idea}",
    ]
    if asset_path:
        parts.append(
            f"The base PNG is available at the relative path '{asset_path}'.\n"
            f"Planner asset_usage: {spec['asset_usage']}"
        )
    if variants:
        paths = "\n".join(f"- {variant.color}: '{variant.path}'" for variant in variants)
        parts.append(
            "The game bundle contains these pre-recolored PNGs. Load each by its exact path "
            "and display it for the matching gameplay color. Use the colors already in the "
            "PNG files. Use the base image for any original-color version. "
            "Use the literal relative paths below so that each reference can be validated.\n"
            + paths
        )
    return "\n\n".join(parts)


# ---------------------------------------------------------------------------
# State machine
# ---------------------------------------------------------------------------


class TaskFailed(Exception):
    pass


@dataclass
class _GameAssets:
    files: dict[str, tuple[str, bytes | None]]
    required_paths: list[str]
    instructions: str
    summary: str = ""


class _Run:
    """Executes one generation task; every step commits so pollers see progress."""

    def __init__(
        self,
        db: DbSession,
        task: GenerationTask,
        storage: Minio,
        settings: Settings,
        llm: LLMClient,
        model_name: str,
    ) -> None:
        self.db = db
        self.task = task
        self.storage = storage
        self.settings = settings
        self.llm = llm
        self.model_name = model_name
        self.image_url: str | None = None

    def begin(self, step_name: str) -> None:
        self.task.current_step = step_name
        self.db.commit()
        logger.info("task=%s step=%s started", self.task.id, step_name)

    def record(self, step_name: str, model: str | None, inp: str, out: str) -> None:
        self.db.add(
            AgentStep(
                task_id=self.task.id,
                step_name=step_name,
                model=model,
                input_summary=_summary(inp),
                output_summary=_summary(out),
            )
        )
        self.db.commit()

    def call_llm(self, step_name: str, system: str, prompt: str, parse: Callable[[str], T]) -> T:
        """A model error or unparsable output counts as one step failure; retry once."""
        last_error = ""
        for attempt in range(1, LLM_ATTEMPTS + 1):
            try:
                if self.image_url:
                    raw = self.llm.generate(system, prompt, image_url=self.image_url)
                else:
                    raw = self.llm.generate(system, prompt)
            except Exception as exc:  # noqa: BLE001 - provider errors vary by SDK
                last_error = _redact_inline_png(f"model call failed: {type(exc).__name__}: {exc}")
                self.record(step_name, self.model_name, prompt, f"attempt {attempt}: {last_error}")
                continue
            try:
                result = parse(raw)
            except ValueError as exc:  # json.JSONDecodeError is a ValueError
                last_error = _redact_inline_png(f"model output rejected: {exc}")
                self.record(
                    step_name, self.model_name, prompt, f"attempt {attempt}: {last_error}\n{raw}"
                )
                continue
            self.record(step_name, self.model_name, prompt, raw)
            return result
        raise TaskFailed(f"{step_name}: {last_error}")

    def run(self, prompt: str, assets: list[tuple[int, Asset]]) -> None:
        self.begin("planner")
        if len(assets) > 1:
            spec, game_assets = self.plan_numbered_assets(prompt, assets)
            implementer_system = IMPLEMENTER_SYSTEM
        else:
            spec, game_assets = self.plan_single_asset(prompt, assets[0][1] if assets else None)
            implementer_system = IMPLEMENTER_SYSTEM + (
                RECOLORED_PLAYER_INSTRUCTION
                if any(path != ASSET_PATH for path in game_assets.required_paths)
                else ORIGINAL_PLAYER_INSTRUCTION
            )

        self.begin("implementer")
        html = self.call_llm(
            "implementer", implementer_system, game_assets.instructions, strip_fences
        )
        asset_keys = list(dict.fromkeys(key for key, _ in game_assets.files.values()))
        repairs = 0
        while True:
            self.begin("validator")
            errors = validate_bundle(
                html,
                game_assets.required_paths,
                self.storage,
                self.settings.minio_bucket,
                asset_keys,
            )
            self.record(
                "validator",
                None,
                f"index.html ({len(html.encode())} bytes), assets={game_assets.required_paths}",
                "PASS" if not errors else "FAIL\n" + "\n".join(errors),
            )
            if not errors:
                break
            if repairs >= MAX_REPAIRS:
                raise TaskFailed(
                    f"validator: still failing after {MAX_REPAIRS} repairs: " + "; ".join(errors)
                )
            repairs += 1
            self.begin("repair")
            repair = (
                "\n\nYour previous index.html failed validation. "
                "Return a fixed, complete document. "
                "Errors:\n- " + "\n- ".join(errors)
            )
            html = self.call_llm(
                "repair", implementer_system, game_assets.instructions + repair, strip_fences
            )

        self.begin("packer")
        self.pack(spec, html, game_assets)

    def plan_single_asset(
        self, prompt: str, asset: Asset | None
    ) -> tuple[dict[str, str], _GameAssets]:
        asset_key = asset.storage_key if asset else None
        asset_path = ASSET_PATH if asset_key else None
        planner_system = (
            PLANNER_SYSTEM + ASSET_RECOLOR_INSTRUCTIONS if asset_key else PLANNER_SYSTEM
        )
        base_png = None
        if asset is not None and (self.settings.llm_vision or asset.mime_type != "image/png"):
            raw = self.read_asset(asset.storage_key)
            base_png = raw if asset.mime_type == "image/png" else normalize_to_png(raw)
        vision_view = (
            vision_png(base_png) if self.settings.llm_vision and base_png is not None else None
        )
        if vision_view is not None:
            self.image_url = PNG_DATA_URL_PREFIX + base64.b64encode(vision_view).decode("ascii")
            planner_system += (
                " Describe the visible features of the attached image in asset_usage "
                "and how the game will use it. Include asset_treatment as keep_original or "
                f"{TRIM_WHITE_BORDER}. Choose {TRIM_WHITE_BORDER} only when obvious outer white "
                "margin is separate from the subject and removing it helps the intended use. "
                "Choose keep_original for whole-image backgrounds, meaningful framing, "
                "uncertain edges, or when the creator wants the whole image."
            )
        spec, colors = self.call_llm(
            "planner",
            planner_system,
            f"Creator idea:\n{prompt}",
            lambda raw: parse_spec(raw, prompt),
        )
        treatment = spec.pop("asset_treatment", "keep_original")
        if not self.settings.llm_vision:
            treatment = "keep_original"
            if colors and asset_key and base_png is None:
                base_png = self.read_asset(asset_key)
        prepared = prepare_png(base_png, treatment, colors) if base_png is not None else None
        variants = prepared.variants if prepared else ()
        files: dict[str, tuple[str, bytes | None]] = {}
        if asset_key:
            files[ASSET_PATH] = (asset_key, prepared.png if prepared else None)
            files.update({variant.path: (asset_key, variant.png) for variant in variants})
        required_paths = [variant.path for variant in variants] if variants else list(files)
        if self.image_url is not None and prepared is not None and prepared.png is not base_png:
            self.image_url = PNG_DATA_URL_PREFIX + base64.b64encode(
                vision_png(prepared.png)
            ).decode("ascii")

        return spec, _GameAssets(
            files,
            required_paths,
            implementer_prompt(spec, prompt, asset_path, variants),
            prepared.summary if prepared else "",
        )

    def plan_numbered_assets(
        self, prompt: str, assets: list[tuple[int, Asset]]
    ) -> tuple[dict[str, str], _GameAssets]:
        originals = dict(assets)
        previews: dict[int, bytes] = {}
        if self.settings.llm_vision:
            previews = {number: self.read_png(asset) for number, asset in assets}
            sheet = vision_contact_sheet(list(previews.items()))
            self.image_url = PNG_DATA_URL_PREFIX + base64.b64encode(sheet).decode("ascii")

        def parse(raw: str) -> tuple[dict[str, str], list[ImageChoice]]:
            data = json.loads(strip_fences(raw))
            if not isinstance(data, dict):
                raise ValueError("spec must be a JSON object")
            spec = _spec_fields(data)
            choices = parse_image_choices(
                data.get("assets"), prompt, set(originals), self.settings.llm_vision
            )
            return spec, [
                ImageChoice(number, usage, treatment, _parse_asset_colors(colors, prompt, number))
                for number, usage, treatment, colors in choices
            ]

        numbers = ", ".join(f"Image {number}" for number in originals)
        vision_instructions = (
            " Describe each selected image's visible subject by its number on the contact sheet."
            if self.settings.llm_vision
            else " Use the creator's descriptions and image numbers to plan the assets."
        )
        spec, choices = self.call_llm(
            "planner",
            PLANNER_SYSTEM
            + ASSET_RECOLOR_INSTRUCTIONS
            + MULTI_ASSET_INSTRUCTIONS
            + vision_instructions,
            f"Available images in upload order: {numbers}\nCreator idea:\n{prompt}",
            parse,
        )
        # The implementer and repairs use the same explicit mapping to prepared files.
        self.image_url = None
        files: dict[str, tuple[str, bytes | None]] = {}
        required_paths: list[str] = []
        summaries: list[str] = []
        variants_by_path: list[str] = []
        for choice in choices:
            asset = originals[choice.number]
            base = previews.pop(choice.number, None) or self.read_png(asset)
            prepared = prepare_png(base, choice.treatment, choice.colors)
            files[choice.path] = (asset.storage_key, prepared.png)
            summaries.append(f"图 {choice.number} · {prepared.summary}")
            for variant in prepared.variants:
                path = variant.path_for(choice.path)
                files[path] = (asset.storage_key, variant.png)
                required_paths.append(path)
                variants_by_path.append(f"Image {choice.number}, {variant.color}: {path}")
            if not prepared.variants:
                required_paths.append(choice.path)

        instructions = "\n\n".join(
            [
                implementer_prompt(spec, prompt, None, ()),
                "Numbered assets from the planner. Load the literal relative paths by exact name "
                "and render each required image visibly in its assigned role during play:\n"
                + image_instructions(choices),
                "Required image paths: " + ", ".join(required_paths),
            ]
        )
        if variants_by_path:
            instructions += (
                "\n\nUse these pre-recolored PNGs visibly for the matching requested colors:\n"
                + "\n".join(variants_by_path)
            )
        return spec, _GameAssets(files, required_paths, instructions, "\n".join(summaries))

    def read_png(self, asset: Asset) -> bytes:
        raw = self.read_asset(asset.storage_key)
        return raw if asset.mime_type == "image/png" else normalize_to_png(raw)

    def read_asset(self, key: str) -> bytes:
        response = self.storage.get_object(self.settings.minio_bucket, key)
        try:
            return response.read()
        finally:
            response.close()
            response.release_conn()

    def pack(self, spec: dict[str, str], html: str, assets: _GameAssets) -> None:
        """Upload the bundle, then write the version and game metadata.

        Exactly one ``packer`` agent_step is recorded on success and on every failure
        branch, so "one row per executed step" holds even when packing aborts.
        """
        version_id = uuid4()
        prefix = f"games/{self.task.game_id}/{version_id}"
        try:
            summary = self._pack_bundle(spec, html, assets, version_id, prefix)
        except TaskFailed as exc:
            self.record("packer", None, prefix, f"FAILED: {exc}")
            raise
        self.record(
            "packer", None, prefix, f"{assets.summary}\n{summary}" if assets.summary else summary
        )

    def _pack_bundle(
        self,
        spec: dict[str, str],
        html: str,
        game_assets: _GameAssets,
        version_id: UUID,
        prefix: str,
    ) -> str:
        game = self.db.get(Game, self.task.game_id)
        if game is None:
            raise TaskFailed("packer: game row disappeared")
        uploaded: list[str] = []
        try:
            for path, (key, png) in game_assets.files.items():
                image = png if png is not None else self.read_asset(key)
                self._put(f"{prefix}/{path}", image, "image/png")
                uploaded.append(f"{prefix}/{path}")
            self._put(f"{prefix}/index.html", html.encode(), "text/html; charset=utf-8")
            uploaded.append(f"{prefix}/index.html")
            manifest = {
                "protocol_version": "1",
                "entry": "index.html",
                "title": spec["title"],
                "hint": spec["hint"],
                "assets": list(game_assets.files),
                "postMessage": True,
            }
            # Manifest last: its presence implies the rest of the bundle is complete.
            self._put(
                f"{prefix}/manifest.json",
                json.dumps(manifest, ensure_ascii=False, indent=2).encode(),
                "application/json",
            )
            uploaded.append(f"{prefix}/manifest.json")
        except (S3Error, HTTPError, OSError) as exc:
            done = ", ".join(uploaded) if uploaded else "no objects"
            raise TaskFailed(f"packer: upload failed after {done}: {exc}") from exc

        # Rows are written only after every object is in storage.
        self.db.add(
            GameVersion(
                id=version_id,
                game_id=game.id,
                manifest_key=f"{prefix}/manifest.json",
                status="draft",
            )
        )
        game.title = spec["title"][:200]
        game.description = spec["hint"]
        game.tags = ["AI 生成"]
        first_image = next(iter(game_assets.files), None)
        game.cover_key = f"{prefix}/{first_image}" if first_image else None
        self.task.status = "succeeded"
        self.task.error_summary = None
        self.db.commit()
        return "uploaded " + ", ".join(uploaded) + f"\ngame_version={version_id} (draft)"

    def _put(self, key: str, data: bytes, content_type: str) -> None:
        self.storage.put_object(
            self.settings.minio_bucket, key, io.BytesIO(data), len(data), content_type=content_type
        )


def process_task(
    task_id: UUID,
    *,
    session_factory: Callable[[], DbSession],
    storage: Minio,
    settings: Settings,
    llm: LLMClient,
) -> str:
    """Run one task to a terminal state and return that status.

    Never raises: a database hiccup or crash outside a step is logged and, when the
    database is reachable, recorded on the task so nothing is left ``running``.
    """
    try:
        return _process_task(
            task_id,
            session_factory=session_factory,
            storage=storage,
            settings=settings,
            llm=llm,
        )
    except Exception as exc:
        logger.error(
            "task=%s crashed outside the state machine\n%s",
            task_id,
            _redact_inline_png(traceback.format_exc()),
        )
        _mark_failed(task_id, session_factory, f"worker error: {type(exc).__name__}: {exc}")
        return "failed"


def _mark_failed(task_id: UUID, session_factory: Callable[[], DbSession], reason: str) -> None:
    """Best-effort failure record; swallows its own errors so the worker keeps running."""
    try:
        with session_factory() as db:
            task = db.get(GenerationTask, task_id)
            if task is None or task.status in ("succeeded", "failed"):
                return
            task.status = "failed"
            task.error_summary = _summary(reason)
            db.commit()
    except Exception:
        logger.error(
            "task=%s could not be marked failed\n%s",
            task_id,
            _redact_inline_png(traceback.format_exc()),
        )


def _process_task(
    task_id: UUID,
    *,
    session_factory: Callable[[], DbSession],
    storage: Minio,
    settings: Settings,
    llm: LLMClient,
) -> str:
    model_name = "mock" if isinstance(llm, MockLLMClient) else settings.llm_model
    with session_factory() as db:
        task = db.get(GenerationTask, task_id)
        if task is None:
            raise ValueError(f"Unknown task {task_id}")
        if task.status in ("succeeded", "failed"):
            return task.status
        task.status = "running"
        db.commit()

        # Inputs belong to the task, never to the game row.
        prompt = task.prompt
        assets = [
            (number, asset)
            for number, asset in db.execute(
                select(GenerationTaskAsset.asset_number, Asset)
                .join(Asset, GenerationTaskAsset.asset_id == Asset.id)
                .where(GenerationTaskAsset.task_id == task.id, Asset.user_id == task.creator_id)
                .order_by(GenerationTaskAsset.asset_number)
            ).tuples()
        ]
        if not assets and task.input_asset_key:
            legacy = db.scalar(
                select(Asset).where(
                    Asset.storage_key == task.input_asset_key, Asset.user_id == task.creator_id
                )
            )
            if legacy:
                assets.append((1, legacy))

        try:
            _Run(db, task, storage, settings, llm, model_name).run(prompt, assets)
        except Exception as exc:
            db.rollback()
            current = db.get(GenerationTask, task_id)
            if current is None:
                raise
            reason = (
                str(exc)
                if isinstance(exc, TaskFailed)
                else (f"{current.current_step}: unexpected error: {type(exc).__name__}: {exc}")
            )
            current.status = "failed"
            current.error_summary = _summary(reason)
            db.commit()
            if isinstance(exc, TaskFailed):
                logger.warning("task=%s failed: %s", task_id, _redact_inline_png(reason))
            else:
                logger.error(
                    "task=%s crashed\n%s", task_id, _redact_inline_png(traceback.format_exc())
                )
            return "failed"
        return task.status


# ---------------------------------------------------------------------------
# Poll loop
# ---------------------------------------------------------------------------


def claim_next_task(session_factory: Callable[[], DbSession]) -> UUID | None:
    """Claim the oldest pending task, or a running task whose lease has expired.

    A worker that dies mid-task leaves the row ``running``; once RUNNING_LEASE has
    passed another worker picks it up instead of the task being stuck forever.
    """
    now = datetime.now(UTC)
    stale_before = now - RUNNING_LEASE
    with session_factory() as db:
        task = db.execute(
            select(GenerationTask)
            .where(
                or_(
                    GenerationTask.status == "pending",
                    and_(
                        GenerationTask.status == "running",
                        GenerationTask.updated_at < stale_before,
                    ),
                )
            )
            .order_by(GenerationTask.created_at)
            .limit(1)
            .with_for_update(skip_locked=True)
        ).scalar_one_or_none()
        if task is None:
            return None
        task.status = "running"
        # Refresh the lease explicitly: reassigning the same status emits no UPDATE.
        task.updated_at = now
        task_id = task.id
        db.commit()
        return task_id


def heartbeat_is_fresh() -> bool:
    try:
        return 0 <= time.time() - float(HEARTBEAT_PATH.read_text()) < 20
    except (OSError, ValueError):
        return False


def _beat() -> None:
    temporary_path = HEARTBEAT_PATH.with_suffix(".tmp")
    temporary_path.write_text(str(time.time()))
    temporary_path.replace(HEARTBEAT_PATH)


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    settings = Settings()
    engine = create_database_engine(settings)
    session_factory = sessionmaker(bind=engine)
    storage = create_storage_client(settings)
    llm = build_llm_client(settings)
    stopped = Event()

    def stop(signum: int, frame: FrameType | None) -> None:
        stopped.set()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    HEARTBEAT_PATH.unlink(missing_ok=True)
    logger.info("Worker started; polling every %ss", POLL_SECONDS)
    try:
        while not stopped.is_set():
            if not dependencies_ready(engine, storage, settings.minio_bucket):
                HEARTBEAT_PATH.unlink(missing_ok=True)
                stopped.wait(5)
                continue
            _beat()
            try:
                task_id = claim_next_task(session_factory)
            except Exception:
                logger.exception("Failed to claim a pending task")
                task_id = None
            if task_id is None:
                stopped.wait(POLL_SECONDS)
                continue
            logger.info("task=%s claimed", task_id)
            try:
                status = process_task(
                    task_id,
                    session_factory=session_factory,
                    storage=storage,
                    settings=settings,
                    llm=llm,
                )
            except Exception:
                # process_task is meant never to raise; if it does, keep polling.
                logger.exception("task=%s escaped process_task", task_id)
                continue
            logger.info("task=%s finished status=%s", task_id, status)
    finally:
        HEARTBEAT_PATH.unlink(missing_ok=True)
        engine.dispose()
        logger.info("Worker stopped")


if __name__ == "__main__":
    if "--healthcheck" in sys.argv:
        sys.exit(0 if heartbeat_is_fresh() else 1)
    main()
