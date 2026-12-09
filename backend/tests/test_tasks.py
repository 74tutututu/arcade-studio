"""Integration tests for POST/GET /api/tasks and the generation state machine (S3).

The worker is driven in-process through ``process_task`` with ``MockLLMClient`` so runs
are repeatable; PostgreSQL (isolated schema) and MinIO are the real Compose services.
"""

from __future__ import annotations

import base64
import json
import struct
import zlib
from datetime import UTC, datetime, timedelta
from io import BytesIO
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app import asset_processing
from app.config import Settings
from app.llm.client import MOCK_SPEC_JSON, MOCK_VALID_HTML, MockLLMClient
from app.main import create_app
from app.models import Asset, Game, GameVersion, GenerationTask, GenerationTaskAsset
from app.storage import create_storage_client
from app.worker import claim_next_task, process_task

pytestmark = pytest.mark.integration

CAT_PROMPT = "用我的猫图做主角，30 秒内接到 3 条鱼就赢"
FIVE_MB = 5 * 1024 * 1024
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def _png_chunk(kind: bytes, data: bytes) -> bytes:
    body = kind + data
    return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))


def _png(width: int = 2, height: int = 2, white_border: int = 0) -> bytes:
    white = b"\xff\xff\xff"
    rows = b"".join(
        b"\x00"
        + (
            white * width
            if y < white_border or y >= height - white_border
            else white * white_border
            + b"\xff\x80\x00" * (width - 2 * white_border)
            + white * white_border
        )
        for y in range(height)
    )
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + _png_chunk(b"IDAT", zlib.compress(rows))
        + _png_chunk(b"IEND", b"")
    )


class _FailingLLM:
    """Simulates a provider timeout on every call."""

    def __init__(self) -> None:
        self.calls = 0

    def generate(self, system: str, prompt: str) -> str:
        self.calls += 1
        raise TimeoutError("simulated model timeout")


class _LongOutputLLM:
    """Plans normally, then returns a valid game padded well past the 2000-char summary cap."""

    def generate(self, system: str, prompt: str) -> str:
        if "planner" in system.lower():
            return MOCK_SPEC_JSON
        return "<!-- " + "x" * 3000 + " -->\n" + MOCK_VALID_HTML


class _WriteFailingStorage:
    """Delegates reads to the real MinIO client but fails every upload."""

    def __init__(self, inner) -> None:
        self._inner = inner

    def put_object(self, *args, **kwargs):
        raise OSError("simulated object storage write failure")

    def __getattr__(self, name: str):
        return getattr(self._inner, name)


@pytest.fixture
def env(migrated_database):
    engine, environment = migrated_database
    # Real MinIO credentials come from the container env; only the DB schema is isolated.
    settings = Settings(database_url=environment["DATABASE_URL"], debug=True, llm_vision=False)
    storage = create_storage_client(settings)
    factory = sessionmaker(bind=engine)
    created_prefixes: list[str] = []
    yield create_app(settings), engine, factory, storage, settings, created_prefixes
    for prefix in created_prefixes:
        for obj in storage.list_objects(settings.minio_bucket, prefix=prefix, recursive=True):
            storage.remove_object(settings.minio_bucket, obj.object_name)


def _login(app) -> TestClient:
    client = TestClient(app)
    email = f"creator_{uuid4().hex[:8]}@example.test"
    credentials = {"email": email, "password": "pass123"}
    assert client.post("/api/auth/register", json=credentials).status_code == 201
    assert client.post("/api/auth/login", json=credentials).status_code == 200
    return client


def _submit(
    client: TestClient,
    prompt: str = CAT_PROMPT,
    data: bytes | None = None,
    name: str = "cat.png",
    mime: str = "image/png",
):
    return client.post(
        "/api/tasks",
        data={"prompt": prompt},
        files={"file": (name, data if data is not None else _png(), mime)},
    )


def _run(env, task_id: str, llm, storage=None) -> str:
    _, _, factory, real_storage, settings, prefixes = env
    with factory() as db:
        task = db.get(GenerationTask, UUID(task_id))
        assert task is not None
        prefixes.append(f"games/{task.game_id}/")
        if task.input_asset_key:
            prefixes.append(task.input_asset_key)
        prefixes.extend(
            db.scalars(
                select(Asset.storage_key)
                .join(GenerationTaskAsset)
                .where(GenerationTaskAsset.task_id == task.id)
            )
        )
    return process_task(
        UUID(task_id),
        session_factory=factory,
        storage=storage or real_storage,
        settings=settings,
        llm=llm,
    )


def _count_tasks(factory) -> int:
    with factory() as db:
        return len(db.execute(select(GenerationTask)).scalars().all())


def _read_object(storage, bucket, key) -> bytes:
    response = storage.get_object(bucket, key)
    try:
        return response.read()
    finally:
        response.close()
        response.release_conn()


# ---------------------------------------------------------------------------
# App isolation (one process, several apps)
# ---------------------------------------------------------------------------


def test_two_apps_keep_their_own_state(migrated_database):
    """Regression: create_app used to overwrite module globals, so building a second app
    repointed the first one's database and settings (tests then hit a dropped schema)."""
    _, environment = migrated_database
    first = create_app(Settings(database_url=environment["DATABASE_URL"], minio_bucket="bucket-a"))
    second = create_app(Settings(database_url=environment["DATABASE_URL"], minio_bucket="bucket-b"))
    assert first.state.settings.minio_bucket == "bucket-a"
    assert second.state.settings.minio_bucket == "bucket-b"
    assert first.state.session_factory is not second.state.session_factory


# ---------------------------------------------------------------------------
# POST /api/tasks guards
# ---------------------------------------------------------------------------


def test_unauthenticated_create_task_returns_401_and_writes_nothing(env):
    app, _, factory, *_ = env
    response = _submit(TestClient(app))
    assert response.status_code == 401
    assert _count_tasks(factory) == 0


@pytest.mark.parametrize(
    ("name", "data", "mime"),
    [
        ("notes.txt", b"plain text, not an image", "text/plain"),
        ("fake.png", b"plain text pretending to be png", "image/png"),
        ("short-sig.png", PNG_SIGNATURE[:4] + b"rest of a file", "image/png"),
        ("huge.png", PNG_SIGNATURE + b"\x00" * FIVE_MB, "image/png"),
    ],
    ids=["txt", "png-mime-wrong-bytes", "png-prefix-only", "over-5mb"],
)
def test_invalid_upload_returns_400_and_writes_nothing(env, name, data, mime):
    app, _, factory, *_ = env
    client = _login(app)
    response = _submit(client, data=data, name=name, mime=mime)
    assert response.status_code == 400
    assert name in response.json()["detail"]
    assert _count_tasks(factory) == 0


@pytest.mark.parametrize("invalid_kind", ["corrupt-jpeg", "wrong-suffix", "animated-webp"])
def test_invalid_image_can_be_replaced_before_creating_a_task(env, invalid_kind):
    app, _, factory, _, _, prefixes = env
    client = _login(app)
    stream = BytesIO()
    if invalid_kind == "corrupt-jpeg":
        Image.new("RGB", (32, 16), "red").save(stream, format="JPEG")
        invalid = stream.getvalue()[:-25]
        name, mime = "damaged.jpeg", "image/jpeg"
    elif invalid_kind == "wrong-suffix":
        invalid = _png()
        name, mime = "fake.jpg", "image/jpeg"
    else:
        red = Image.new("RGB", (8, 8), "red")
        blue = Image.new("RGB", (8, 8), "blue")
        red.save(stream, format="WEBP", save_all=True, append_images=[blue], duration=100)
        invalid = stream.getvalue()
        name, mime = "animation.webp", "image/webp"

    response = _submit(client, data=invalid, name=name, mime=mime)
    assert response.status_code == 400
    assert name in response.json()["detail"]
    assert _count_tasks(factory) == 0

    replacement = _submit(client)
    assert replacement.status_code == 201
    assert _count_tasks(factory) == 1
    with factory() as db:
        prefixes.append(db.get(GenerationTask, UUID(replacement.json()["task_id"])).input_asset_key)


def test_exactly_five_megabytes_is_accepted(env):
    app, _, factory, _, _, prefixes = env
    client = _login(app)
    original = _png()
    extra = b"tEXtpadding\x00" + b"a" * (FIVE_MB - len(original) - 20)
    chunk = struct.pack(">I", len(extra) - 4) + extra + struct.pack(">I", zlib.crc32(extra))
    data = original[:-12] + chunk + original[-12:]
    assert len(data) == FIVE_MB
    response = _submit(client, data=data)
    assert response.status_code == 201
    with factory() as db:
        prefixes.append(db.get(GenerationTask, UUID(response.json()["task_id"])).input_asset_key)


@pytest.mark.parametrize("kind", ["valid", "corrupt-second-frame", "over-pixel-budget"])
def test_apng_upload_validates_each_frame_within_a_pixel_budget(env, monkeypatch, kind):
    app, _, factory, storage, settings, prefixes = env
    first = Image.new("RGB", (16, 16), "red")
    second = Image.new("RGB", first.size, "blue")
    stream = BytesIO()
    first.save(stream, format="PNG", save_all=True, append_images=[second], duration=100)
    data = stream.getvalue()
    if kind == "corrupt-second-frame":
        # Keep valid chunk CRCs and sequence numbers so only pixel decoding fails.
        offset = data.index(b"fdAT") - 4
        size = struct.unpack_from(">I", data, offset)[0]
        sequence = data[offset + 8 : offset + 12]
        broken_chunk = _png_chunk(b"fdAT", sequence + b"broken image data")
        data = data[:offset] + broken_chunk + data[offset + size + 12 :]
    elif kind == "over-pixel-budget":
        # Each frame fits individually, while their combined canvas area exceeds the budget.
        monkeypatch.setattr(asset_processing, "_MAX_ANIMATION_PIXELS", 511)

    response = _submit(_login(app), data=data, name="animation.png")
    if kind != "valid":
        assert response.status_code == 400
        assert "animation.png" in response.json()["detail"]
        assert _count_tasks(factory) == 0
        return

    assert response.status_code == 201
    with factory() as db:
        key = db.get(GenerationTask, UUID(response.json()["task_id"])).input_asset_key
    prefixes.append(key)
    assert _read_object(storage, settings.minio_bucket, key) == data


def test_create_task_stores_inputs_on_the_task_row(env):
    app, _, factory, storage, settings, prefixes = env
    client = _login(app)
    response = _submit(client)
    assert response.status_code == 201
    task_id = response.json()["task_id"]

    detail = client.get(f"/api/tasks/{task_id}").json()
    assert detail["status"] == "pending"
    assert detail["steps"] == []
    # Nothing is previewable until packer has produced a draft.
    assert detail["draft_version_id"] is None
    assert detail["preview_manifest_url"] is None

    with factory() as db:
        task = db.get(GenerationTask, UUID(task_id))
        assert task.prompt == CAT_PROMPT
        asset = db.execute(
            select(Asset).where(Asset.storage_key == task.input_asset_key)
        ).scalar_one()
        assert asset.storage_key.startswith("assets/") and asset.storage_key.endswith(".png")
        assert asset.size_bytes == len(_png())
        # The game row carries no task input, only placeholders.
        game = db.get(Game, task.game_id)
        assert game.title == "生成中"
        assert game.description == ""
        assert game.cover_key is None
    prefixes.append(asset.storage_key)
    assert storage.stat_object(settings.minio_bucket, asset.storage_key).size == len(_png())


# ---------------------------------------------------------------------------
# State machine: success path
# ---------------------------------------------------------------------------


def test_jpeg_upload_retains_original_and_corrects_orientation_in_the_game_bundle(env):
    app, _, factory, storage, settings, _ = env
    settings.llm_vision = True
    image = Image.new("RGB", (32, 16), "blue")
    image.paste("red", (0, 0, 16, 16))
    exif = image.getexif()
    exif[274] = 6
    stream = BytesIO()
    image.save(stream, format="JPEG", exif=exif, quality=95)
    original = stream.getvalue()
    model_images = []

    class ObservingModel(MockLLMClient):
        def generate(self, system, prompt, *, image_url=None):
            assert image_url.startswith("data:image/png;base64,")
            model_images.append(base64.b64decode(image_url.split(",", 1)[1]))
            return super().generate(system, prompt, image_url=image_url)

    client = _login(app)
    response = _submit(client, data=original, name="cat.jpeg", mime="image/jpeg")
    assert response.status_code == 201
    task_id = response.json()["task_id"]
    assert _run(env, task_id, ObservingModel(valid=True)) == "succeeded"

    with factory() as db:
        task = db.get(GenerationTask, UUID(task_id))
        asset = db.scalar(select(Asset).where(Asset.storage_key == task.input_asset_key))
        assert asset.mime_type == "image/jpeg"
        assert asset.storage_key.endswith(".jpg")
        original_key = asset.storage_key
    bucket = settings.minio_bucket
    assert storage.stat_object(bucket, original_key).content_type == "image/jpeg"
    assert _read_object(storage, bucket, original_key) == original

    detail = client.get(f"/api/tasks/{task_id}").json()
    assert detail["status"] == "succeeded"
    manifest_key = detail["preview_manifest_url"].split(f"/{bucket}/", 1)[1]
    prefix = manifest_key.rsplit("/", 1)[0]
    manifest = json.loads(_read_object(storage, bucket, manifest_key))
    assert manifest["assets"] == ["assets/player.png"]
    game_png = _read_object(storage, bucket, f"{prefix}/assets/player.png")
    assert model_images == [game_png, game_png]
    with Image.open(BytesIO(game_png)) as bundled:
        assert bundled.format == "PNG" and bundled.size == (16, 32)
        top, bottom = bundled.getpixel((8, 4)), bundled.getpixel((8, 27))
        assert top[0] > 220 and top[2] < 30
        assert bottom[0] < 30 and bottom[2] > 220


@pytest.mark.parametrize("format", ["JPEG", "PNG"], ids=["large-jpeg", "large-png16"])
def test_large_asset_uses_a_bounded_vision_preview_without_shrinking_the_bundle(env, format):
    app, _, factory, storage, settings, _ = env
    settings.llm_vision = True
    size = (1200, 800)
    if format == "JPEG":
        image = Image.new("RGB", size, (30, 80, 145))
        name, mime = "landscape.jpg", "image/jpeg"
    else:
        image = Image.new("I;16", size, 12000)
        name, mime = "landscape.png", "image/png"
    stream = BytesIO()
    image.save(stream, format=format)
    original = stream.getvalue()
    previews = []

    class ObservingModel(MockLLMClient):
        def generate(self, system, prompt, *, image_url=None):
            assert image_url.startswith("data:image/png;base64,")
            previews.append(base64.b64decode(image_url.split(",", 1)[1], validate=True))
            if len(previews) == 2:
                return "<html></html>"
            return super().generate(system, prompt, image_url=image_url)

    client = _login(app)
    response = _submit(client, data=original, name=name, mime=mime)
    assert response.status_code == 201
    task_id = response.json()["task_id"]
    assert _run(env, task_id, ObservingModel(valid=True)) == "succeeded"

    assert len(previews) == 3
    for preview in previews:
        assert len(preview) <= 2_500_000
        with Image.open(BytesIO(preview)) as model_image:
            assert model_image.size == (768, 512)
            assert model_image.format == "PNG"
            if format == "PNG":
                assert model_image.getpixel((0, 0)) == (46, 46, 46)
    with factory() as db:
        original_key = db.get(GenerationTask, UUID(task_id)).input_asset_key
    bucket = settings.minio_bucket
    assert _read_object(storage, bucket, original_key) == original

    detail = client.get(f"/api/tasks/{task_id}").json()
    manifest_key = detail["preview_manifest_url"].split(f"/{bucket}/", 1)[1]
    player_key = manifest_key.replace("manifest.json", "assets/player.png")
    game_png = _read_object(storage, bucket, player_key)
    with Image.open(BytesIO(game_png)) as bundled:
        assert bundled.format == "PNG" and bundled.size == size
    if format == "PNG":
        assert game_png == original


def test_static_webp_keeps_transparency_in_a_text_only_game(env):
    app, _, factory, storage, settings, _ = env
    image = Image.new("RGBA", (8, 8), (255, 0, 0, 0))
    image.putpixel((1, 1), (30, 80, 145, 128))
    stream = BytesIO()
    image.save(stream, format="WEBP", lossless=True)
    original = stream.getvalue()

    client = _login(app)
    response = _submit(client, data=original, name="cat.webp", mime="image/webp")
    assert response.status_code == 201
    task_id = response.json()["task_id"]
    assert _run(env, task_id, MockLLMClient(valid=True)) == "succeeded"

    with factory() as db:
        task = db.get(GenerationTask, UUID(task_id))
        asset = db.scalar(select(Asset).where(Asset.storage_key == task.input_asset_key))
        assert asset.mime_type == "image/webp"
        original_key = asset.storage_key
    bucket = settings.minio_bucket
    assert storage.stat_object(bucket, original_key).content_type == "image/webp"
    assert _read_object(storage, bucket, original_key) == original

    detail = client.get(f"/api/tasks/{task_id}").json()
    manifest_key = detail["preview_manifest_url"].split(f"/{bucket}/", 1)[1]
    prefix = manifest_key.rsplit("/", 1)[0]
    game_png = _read_object(storage, bucket, f"{prefix}/assets/player.png")
    with Image.open(BytesIO(game_png)) as bundled:
        assert bundled.format == "PNG"
        assert bundled.getpixel((0, 0))[3] == 0
        assert bundled.getpixel((1, 1)) == (30, 80, 145, 128)


@pytest.mark.parametrize("vision_enabled", [True, False])
def test_player_asset_reaches_implementer_and_repair(env, vision_enabled):
    idea = "用我的猫图做主角，30 秒内接到 5 条鱼就赢。{玩家角色}"
    asset_usage = "猫头贴图"

    class RecordingModel(MockLLMClient):
        def __init__(self):
            super().__init__()
            self.requests = []

        def generate(self, system, prompt, *, image_url=None):
            self.requests.append((system, prompt, image_url))
            if len(self.requests) == 1:
                spec = json.loads(MOCK_SPEC_JSON)
                spec["asset_usage"] = asset_usage
                spec["win_condition"] = "接到 5 条鱼"
                return json.dumps(spec, ensure_ascii=False)
            if len(self.requests) == 2:
                return "<html></html>"
            return super().generate(system, prompt)

    app, _, _, _, settings, _ = env
    settings.llm_vision = vision_enabled
    client = _login(app)
    data = _png()
    task_id = _submit(client, prompt=idea, data=data).json()["task_id"]
    model = RecordingModel()
    assert _run(env, task_id, model) == "succeeded"
    data_url = "data:image/png;base64," + base64.b64encode(data).decode()
    assert [image_url for _, _, image_url in model.requests] == [
        data_url if vision_enabled else None
    ] * 3
    for system, prompt, _ in model.requests[1:]:
        assert (
            "You MUST load and display the player image from 'assets/player.png' "
            "in the game canvas, as the main character sprite"
        ) in system
        assert f"Creator idea:\n{idea}" in prompt
        assert f"Planner asset_usage: {asset_usage}" in prompt
        assert "relative path 'assets/player.png'" in prompt
    detail = client.get(f"/api/tasks/{task_id}").json()
    assert "var TARGET = 5;" in next(
        step["output_summary"] for step in detail["steps"] if step["step_name"] == "repair"
    )
    assert data_url not in json.dumps(detail)


def test_vision_failure_redacts_png_echoes_in_task_details_and_logs(env, caplog):
    class EchoingModel:
        def __init__(self):
            self.calls = 0

        def generate(self, system, prompt, *, image_url=None):
            self.calls += 1
            if self.calls == 1:
                return f"Invalid planner output: {image_url}"
            raise ValueError(f"Image was rejected: {image_url}; check PNG format")

    app, _, _, _, settings, _ = env
    settings.llm_vision = True
    client = _login(app)
    data = _png()
    task_id = _submit(client, data=data).json()["task_id"]

    assert _run(env, task_id, EchoingModel()) == "failed"

    detail = client.get(f"/api/tasks/{task_id}").json()
    assert "planner: model call failed: ValueError" in detail["error_summary"]
    assert "check PNG format" in detail["error_summary"]
    assert "Invalid planner output:" in detail["steps"][0]["output_summary"]
    assert "Image was rejected:" in detail["steps"][1]["output_summary"]
    assert task_id in caplog.text
    encoded_prefix = base64.b64encode(data).decode()[:32]
    assert encoded_prefix not in json.dumps(detail)
    assert encoded_prefix not in caplog.text


@pytest.mark.parametrize(
    ("idea", "decision", "border", "expected_size", "summary"),
    [
        (CAT_PROMPT, "trim_white_border", 3, (10, 10), "已裁剪外缘留白"),
        ("用整张图片作为背景", "keep_original", 3, (16, 16), "保留原图"),
        (CAT_PROMPT, "trim_white_border", 0, (16, 16), "未检测到可裁剪的外缘留白"),
        (CAT_PROMPT, "trim_white_border", None, (16, 16), "16 位 PNG"),
    ],
)
def test_generation_bundles_asset_after_planning_its_use(
    env, idea, decision, border, expected_size, summary
):
    generated_images = []

    class AssetPlanningModel(MockLLMClient):
        def generate(self, system, prompt, *, image_url=None):
            if "planner" in system.lower():
                assert image_url == "data:image/png;base64," + base64.b64encode(original).decode()
                spec = json.loads(MOCK_SPEC_JSON)
                spec["asset_treatment"] = decision
                return json.dumps(spec)
            assert "relative path 'assets/player.png'" in prompt
            prefix, _, encoded = image_url.partition(",")
            assert prefix == "data:image/png;base64"
            generated_images.append(base64.b64decode(encoded))
            if len(generated_images) == 1:
                return "<html></html>"
            return super().generate(system, prompt)

    app, _, factory, storage, settings, _ = env
    settings.llm_vision = True
    client = _login(app)
    if border is None:
        image = Image.new("I;16", (16, 16), 32000)
        image.putpixel((8, 8), 10)
        buffer = BytesIO()
        image.save(buffer, format="PNG")
        original = buffer.getvalue()
    else:
        original = _png(16, 16, white_border=border)
    task_id = _submit(client, prompt=idea, data=original).json()["task_id"]
    assert _run(env, task_id, AssetPlanningModel()) == "succeeded"

    detail = client.get(f"/api/tasks/{task_id}").json()
    assert summary in detail["steps"][-1]["output_summary"]
    manifest_url = detail["preview_manifest_url"]
    image_key = manifest_url.split(f"/{settings.minio_bucket}/", 1)[1].replace(
        "manifest.json", "assets/player.png"
    )
    with factory() as db:
        original_key = db.get(GenerationTask, UUID(task_id)).input_asset_key

    def read_png(key):
        response = storage.get_object(settings.minio_bucket, key)
        try:
            return response.read()
        finally:
            response.close()
            response.release_conn()

    bundled_png = read_png(image_key)
    assert read_png(original_key) == original
    assert generated_images == [bundled_png, bundled_png]
    with Image.open(BytesIO(bundled_png)) as bundled:
        assert bundled.size == expected_size
        if expected_size == (10, 10):
            assert bundled.getextrema() == ((255, 255), (128, 128), (0, 0))
        else:
            assert bundled_png == original


@pytest.mark.parametrize(
    ("idea", "source", "model_colors", "extra_colors", "monochrome"),
    [
        (
            "同一张猫图做三消棋子，把猫图做成蓝色和紫色，另有原色棋子",
            "把猫图做成蓝色和紫色",
            ["#0055FF", "#A020F0"],
            ["0055ff", "a020f0"],
            False,
        ),
        (
            "用猫图做棋子。猫图本身改成橙色 #FF7800、蓝色 #0055FF、紫色 #A020F0 三种颜色版本。",
            "猫图本身改成橙色 #FF7800、蓝色 #0055FF、紫色 #A020F0 三种颜色版本。",
            ["#FF7800", "#0055FF", "#A020F0"],
            ["ff7800", "0055ff", "a020f0"],
            False,
        ),
        ("将上传的图标改为蓝色 #0055FF", "图标改为蓝色 #0055FF", ["#0055FF"], ["0055ff"], True),
        ("将上传的图标改为蓝色#0055FF", "图标改为蓝色", ["#FF0000"], [], False),
        ("猫保留原色，底牌改成蓝色", "底牌改成蓝色", ["#0055FF"], [], False),
        ("不要把猫图改成蓝色", "猫图改成蓝色", ["#0055FF"], [], False),
    ],
)
def test_explicit_asset_colors_are_bundled_and_original_is_preserved(
    env, idea, source, model_colors, extra_colors, monochrome
):
    paths = [f"assets/player-{hex_color}.png" for hex_color in extra_colors]
    implementation_prompts = []

    class RecolorPlanningModel(MockLLMClient):
        def generate(self, system, prompt, *, image_url=None):
            if "planner" in system.lower():
                spec = json.loads(MOCK_SPEC_JSON)
                spec["asset_recolors"] = [
                    *[{"color": color, "source": source} for color in model_colors],
                    {"color": "#00FF00", "source": "猫图改成绿色"},
                ]
                return json.dumps(spec)
            implementation_prompts.append(prompt)
            assert "assets/player-00ff00.png" not in prompt
            if not paths:
                assert "main character sprite" in system
                assert "pre-recolored PNGs" not in prompt
                return MOCK_VALID_HTML
            assert "draw the matching bundled recolored PNG" in system
            assert all(path in prompt for path in paths)
            if len(implementation_prompts) == 1:
                return MOCK_VALID_HTML
            return MOCK_VALID_HTML.replace(
                "</html>",
                "".join(f'<img src="{path}">' for path in paths) + "</html>",
            )

    app, _, factory, storage, settings, _ = env
    settings.llm_vision = True
    client = _login(app)
    body_pixel = (255, 255, 255, 255) if monochrome else (255, 128, 0, 255)
    image = Image.new("RGBA", (4, 4), body_pixel)
    image.putpixel((0, 0), (10, 8, 6, 0))
    if not monochrome:
        image.putpixel((1, 0), (60, 30, 0, 255))
    output = BytesIO()
    image.save(output, format="PNG")
    original = output.getvalue()
    task_id = _submit(client, prompt=idea, data=original).json()["task_id"]
    assert _run(env, task_id, RecolorPlanningModel()) == "succeeded"

    detail = client.get(f"/api/tasks/{task_id}").json()
    if paths:
        assert f"已生成 {len(paths)} 个改色版本" in detail["steps"][-1]["output_summary"]
        assert len(implementation_prompts) == 2
        assert "never references the declared asset" in implementation_prompts[1]
    manifest_key = detail["preview_manifest_url"].split(f"/{settings.minio_bucket}/", 1)[1]
    prefix = manifest_key.rsplit("/", 1)[0]
    with factory() as db:
        upload_key = db.get(GenerationTask, UUID(task_id)).input_asset_key

    def read_object(key):
        response = storage.get_object(settings.minio_bucket, key)
        try:
            return response.read()
        finally:
            response.close()
            response.release_conn()

    manifest = json.loads(read_object(manifest_key))
    assert manifest["assets"] == ["assets/player.png", *paths]
    assert read_object(upload_key) == read_object(f"{prefix}/assets/player.png") == original
    for path in manifest["assets"][1:]:
        with Image.open(BytesIO(read_object(f"{prefix}/{path}"))) as variant:
            assert variant.size == image.size
            assert variant.getchannel("A").tobytes() == image.getchannel("A").tobytes()
            bright = variant.getpixel((2, 2))
            dark = variant.getpixel((1, 0))
            if monochrome:
                assert bright == (0, 85, 255, 255)
                continue
            assert sum(bright[:3]) > sum(dark[:3])
            expected_channel_order = {
                "0055ff": (0, 1, 2),
                "a020f0": (1, 0, 2),
                "ff7800": (2, 1, 0),
            }
            low, mid, high = expected_channel_order[path.removesuffix(".png").rsplit("-", 1)[1]]
            assert bright[low] < bright[mid] < bright[high]


def test_task_succeeds_with_draft_version_and_bundle_in_storage(env):
    app, _, factory, storage, settings, _ = env
    client = _login(app)
    task_id = _submit(client).json()["task_id"]

    assert _run(env, task_id, MockLLMClient(valid=True)) == "succeeded"

    detail = client.get(f"/api/tasks/{task_id}").json()
    assert detail["status"] == "succeeded"
    assert detail["current_step"] == "packer"
    assert detail["error_summary"] is None
    assert [s["step_name"] for s in detail["steps"]] == [
        "planner",
        "implementer",
        "validator",
        "packer",
    ]
    assert detail["steps"][0]["model"] == "mock"
    assert CAT_PROMPT in detail["steps"][0]["input_summary"]
    assert detail["steps"][2]["output_summary"] == "PASS"
    assert all(len(s["input_summary"]) <= 2000 for s in detail["steps"])

    with factory() as db:
        versions = (
            db.execute(select(GameVersion).where(GameVersion.game_id == UUID(detail["game_id"])))
            .scalars()
            .all()
        )
        assert [v.status for v in versions] == ["draft"]
        manifest_key = versions[0].manifest_key
        version_id = versions[0].id
        game = db.get(Game, UUID(detail["game_id"]))
        assert game.title == "猫接鱼"
        assert game.description == "方向键控制猫，接到 3 条鱼获胜"
        assert game.cover_key == manifest_key.replace("manifest.json", "assets/player.png")

    # H3: the task detail carries a preview handle for the Create flow.
    assert detail["draft_version_id"] == str(version_id)
    assert detail["preview_manifest_url"].endswith(manifest_key)
    public_endpoint = str(settings.minio_public_endpoint).rstrip("/")
    assert (
        detail["preview_manifest_url"]
        == f"{public_endpoint}/{settings.minio_bucket}/{manifest_key}"
    )

    bucket = settings.minio_bucket
    manifest = json.loads(storage.get_object(bucket, manifest_key).read())
    assert manifest["protocol_version"] == "1"
    assert manifest["entry"] == "index.html"
    assert manifest["assets"] == ["assets/player.png"]
    assert manifest["postMessage"] is True
    prefix = manifest_key.rsplit("/", 1)[0]
    entry = storage.get_object(bucket, f"{prefix}/index.html").read().decode()
    assert "window.parent.postMessage" in entry
    assert storage.get_object(bucket, f"{prefix}/assets/player.png").read() == _png()


def test_owner_can_preview_draft_version_but_strangers_cannot(env):
    app, *_ = env
    client = _login(app)
    task_id = _submit(client).json()["task_id"]
    assert _run(env, task_id, MockLLMClient(valid=True)) == "succeeded"
    detail = client.get(f"/api/tasks/{task_id}").json()
    url = f"/api/games/{detail['game_id']}/versions/{detail['draft_version_id']}"

    owner_view = client.get(url)
    assert owner_view.status_code == 200
    assert owner_view.json()["status"] == "draft"
    assert owner_view.json()["manifest_url"] == detail["preview_manifest_url"]

    stranger = _login(app)
    assert stranger.get(url).status_code == 404
    assert TestClient(app).get(url).status_code == 401


def test_task_detail_keeps_its_version_after_publish(env):
    """S4: after publishing, the task still points at the version the author previewed."""
    app, *_ = env
    client = _login(app)
    task_id = _submit(client).json()["task_id"]
    assert _run(env, task_id, MockLLMClient(valid=True)) == "succeeded"

    before = client.get(f"/api/tasks/{task_id}").json()
    assert before["version_status"] == "draft"
    assert before["version_id"] == before["draft_version_id"]
    assert before["preview_manifest_url"] is not None

    assert client.post(f"/api/games/{before['game_id']}/publish").status_code == 200

    after = client.get(f"/api/tasks/{task_id}").json()
    assert after["version_status"] == "published"
    assert after["version_id"] == before["version_id"]
    assert after["preview_manifest_url"] == before["preview_manifest_url"]
    assert after["draft_version_id"] is None


# ---------------------------------------------------------------------------
# State machine: failure paths
# ---------------------------------------------------------------------------


def _assert_no_version(factory, game_id: str) -> None:
    with factory() as db:
        assert (
            db.execute(select(GameVersion).where(GameVersion.game_id == UUID(game_id)))
            .scalars()
            .all()
            == []
        )


def test_task_fails_after_two_repairs_without_draft_version(env):
    app, _, factory, storage, settings, _ = env
    client = _login(app)
    task_id = _submit(client).json()["task_id"]

    assert _run(env, task_id, MockLLMClient(valid=False)) == "failed"

    detail = client.get(f"/api/tasks/{task_id}").json()
    assert detail["status"] == "failed"
    assert "postMessage" in detail["error_summary"]
    assert detail["draft_version_id"] is None
    names = [s["step_name"] for s in detail["steps"]]
    assert names == [
        "planner",
        "implementer",
        "validator",
        "repair",
        "validator",
        "repair",
        "validator",
    ]
    validator_outputs = [
        s["output_summary"] for s in detail["steps"] if s["step_name"] == "validator"
    ]
    assert all(o.startswith("FAIL") and "postMessage" in o for o in validator_outputs)
    _assert_no_version(factory, detail["game_id"])
    prefix = f"games/{detail['game_id']}/"
    assert list(storage.list_objects(settings.minio_bucket, prefix=prefix)) == []


def test_missing_uploaded_asset_fails_validation(env):
    """Manifest declares an asset the store no longer has: validator must refuse it."""
    app, _, factory, storage, settings, _ = env
    client = _login(app)
    task_id = _submit(client).json()["task_id"]
    with factory() as db:
        key = db.get(GenerationTask, UUID(task_id)).input_asset_key
    storage.remove_object(settings.minio_bucket, key)

    assert _run(env, task_id, MockLLMClient(valid=True)) == "failed"

    detail = client.get(f"/api/tasks/{task_id}").json()
    assert "missing from storage" in detail["error_summary"]
    assert [s["step_name"] for s in detail["steps"]].count("validator") == 3
    _assert_no_version(factory, detail["game_id"])


def test_game_that_never_references_the_uploaded_image_fails(env):
    """Acceptance S3: the uploaded picture must appear in the game, not just the manifest."""
    app, _, factory, *_ = env
    client = _login(app)
    task_id = _submit(client).json()["task_id"]
    no_cat = MOCK_VALID_HTML.replace("assets/player.png", "nothing-here.png")

    assert _run(env, task_id, MockLLMClient(valid=True, html=no_cat)) == "failed"

    detail = client.get(f"/api/tasks/{task_id}").json()
    assert "never references the declared asset" in detail["error_summary"]
    _assert_no_version(factory, detail["game_id"])


def test_packer_upload_failure_writes_no_version_but_records_the_step(env):
    app, _, factory, storage, settings, _ = env
    client = _login(app)
    task_id = _submit(client).json()["task_id"]

    failing_storage = _WriteFailingStorage(storage)
    assert _run(env, task_id, MockLLMClient(valid=True), storage=failing_storage) == "failed"

    detail = client.get(f"/api/tasks/{task_id}").json()
    assert detail["status"] == "failed"
    assert "upload failed" in detail["error_summary"]
    packer_steps = [s for s in detail["steps"] if s["step_name"] == "packer"]
    assert len(packer_steps) == 1, "a failed packer still records exactly one step"
    assert packer_steps[0]["output_summary"].startswith("FAILED:")
    _assert_no_version(factory, detail["game_id"])
    prefix = f"games/{detail['game_id']}/"
    assert list(storage.list_objects(settings.minio_bucket, prefix=prefix)) == []


def test_long_model_output_is_truncated_in_agent_steps(env):
    app, *_ = env
    client = _login(app)
    task_id = _submit(client).json()["task_id"]

    assert _run(env, task_id, _LongOutputLLM()) == "succeeded"

    detail = client.get(f"/api/tasks/{task_id}").json()
    implementer = next(s for s in detail["steps"] if s["step_name"] == "implementer")
    assert len(implementer["output_summary"]) == 2000
    assert all(len(s["output_summary"]) <= 2000 for s in detail["steps"])


def test_model_failure_is_retried_once_then_task_fails(env):
    app, _, factory, *_ = env
    client = _login(app)
    task_id = _submit(client).json()["task_id"]
    llm = _FailingLLM()

    assert _run(env, task_id, llm) == "failed"

    assert llm.calls == 2
    detail = client.get(f"/api/tasks/{task_id}").json()
    assert detail["current_step"] == "planner"
    assert "planner" in detail["error_summary"] and "TimeoutError" in detail["error_summary"]
    assert [s["step_name"] for s in detail["steps"]] == ["planner", "planner"]
    _assert_no_version(factory, detail["game_id"])


# ---------------------------------------------------------------------------
# Task claiming (worker crash recovery)
# ---------------------------------------------------------------------------


def test_stuck_running_task_is_reclaimed_after_its_lease_expires(env):
    app, _, factory, *_ = env
    client = _login(app)
    task_id = _submit(client).json()["task_id"]

    with factory() as db:
        task = db.get(GenerationTask, UUID(task_id))
        task.status = "running"
        task.updated_at = datetime.now(UTC) - timedelta(minutes=6)
        db.commit()
        assert claim_next_task(factory) == task.id
        # Freshly claimed tasks hold a live lease and are not handed out again.
        assert claim_next_task(factory) is None


# ---------------------------------------------------------------------------
# GET /api/tasks/:id ownership
# ---------------------------------------------------------------------------


def test_other_user_cannot_view_task(env):
    app, *_ = env
    owner = _login(app)
    task_id = _submit(owner).json()["task_id"]
    stranger = _login(app)
    assert stranger.get(f"/api/tasks/{task_id}").status_code == 404
    assert TestClient(app).get(f"/api/tasks/{task_id}").status_code == 401
    assert owner.get(f"/api/tasks/{uuid4()}").status_code == 404


@pytest.mark.parametrize(
    ("invalid", "filename"),
    [
        (("corrupt.jpg", b"not an image", "image/jpeg"), "corrupt.jpg"),
        (("fake.webp", _png(), "image/webp"), "fake.webp"),
        (("big.png", b"\0" * (FIVE_MB + 1), "image/png"), "big.png"),
        (None, "sixth.png"),
    ],
    ids=["corrupt", "wrong-format", "oversize", "too-many"],
)
def test_invalid_batch_preserves_storage_and_creates_no_task(env, invalid, filename):
    app, _, factory, storage, settings, _ = env
    client = _login(app)

    def snapshot():
        with factory() as db:
            ids = [set(db.scalars(select(model.id))) for model in (Asset, Game, GenerationTask)]
        objects = {
            obj.object_name
            for obj in storage.list_objects(settings.minio_bucket, prefix="assets/", recursive=True)
        }
        return ids, objects

    before = snapshot()
    files = [("file", ("cat.png", _png(), "image/png"))]
    if invalid:
        files.append(("file", invalid))
    else:
        files *= 5
        files.append(("file", ("sixth.png", _png(), "image/png")))
    response = client.post("/api/tasks", data={"prompt": CAT_PROMPT}, files=files)
    assert response.status_code == 400
    assert filename in response.json()["detail"]
    assert snapshot() == before


def test_second_upload_failure_rolls_back_batch_and_removes_objects(env, monkeypatch):
    app, _, factory, storage, settings, _ = env
    client = _login(app)
    put = storage.put_object
    attempted = []

    def write_one_then_fail(bucket, key, *args, **kwargs):
        attempted.append(key)
        if len(attempted) == 2:
            raise OSError("second upload failed")
        return put(bucket, key, *args, **kwargs)

    monkeypatch.setattr(storage, "put_object", write_one_then_fail)
    from app.deps import get_storage

    app.dependency_overrides[get_storage] = lambda: storage
    with pytest.raises(OSError, match="second upload failed"):
        upload = ("file", ("cat.png", _png(), "image/png"))
        client.post("/api/tasks", data={"prompt": CAT_PROMPT}, files=[upload, upload])
    with factory() as db:
        assert not any(
            db.scalars(select(model.id)).first() for model in (Asset, Game, GenerationTask)
        )
    for key in attempted:
        assert not list(storage.list_objects(settings.minio_bucket, prefix=key))


@pytest.mark.parametrize("vision", [True, False])
def test_numbered_images_keep_order_prepare_each_png_and_repair_missing_reference(env, vision):
    app, _, factory, storage, settings, _ = env
    client = _login(app)
    settings.llm_vision = vision
    png = _png(10, 10, white_border=2)
    jpeg = BytesIO()
    Image.new("RGB", (20, 12), "navy").save(jpeg, "JPEG")
    webp = BytesIO()
    Image.new("RGBA", (9, 9), (0, 0, 0, 0)).save(webp, "WEBP", lossless=True)
    inputs = [
        ("cat.png", png, "image/png"),
        ("sky.jpg", jpeg.getvalue(), "image/jpeg"),
        ("prop.webp", webp.getvalue(), "image/webp"),
    ]
    missing = client.post(
        "/api/tasks",
        data={"prompt": "图 2 做背景", "asset_numbers": ["1", "3", "5"]},
        files=[("file", item) for item in inputs],
    )
    assert missing.status_code == 400
    assert "图 2" in missing.json()["detail"]
    assert _count_tasks(factory) == 0

    response = client.post(
        "/api/tasks",
        data={
            "prompt": "图 1 当猫主角，图 3 做整张背景，保留边框。",
            "asset_numbers": ["1", "3", "5"],
        },
        files=[("file", item) for item in inputs],
    )
    assert response.status_code == 201
    task_id = response.json()["task_id"]
    assert client.get(f"/api/tasks/{task_id}").json()["assets"] == [
        {"number": number, "filename": file[0]}
        for number, file in zip((1, 3, 5), inputs, strict=True)
    ]

    class Model:
        def generate(self, system, prompt, *, image_url=None):
            if "planner agent" in system:
                assert "Image 1, Image 3, Image 5" in prompt
                assert bool(image_url) is vision
                if image_url:
                    with Image.open(BytesIO(base64.b64decode(image_url.split(",", 1)[1]))) as sheet:
                        assert sheet.size == (768, 240)
                return json.dumps(
                    {
                        **json.loads(MOCK_SPEC_JSON),
                        "assets": [
                            {"number": 3, "usage": "whole sky behind gameplay"},
                            {"number": 1, "usage": "cat player", "treatment": "trim_white_border"},
                        ],
                    }
                )
            assert image_url is None
            assert "assets/image-1.png" in prompt
            assert "assets/image-3.png" in prompt
            assert "assets/image-5.png" not in prompt
            html = MOCK_VALID_HTML.replace("assets/player.png", "assets/image-1.png")
            if "failed validation" in prompt:
                assert "never references the declared asset assets/image-3.png" in prompt
                return html.replace("</body>", '<img src="assets/image-3.png"></body>')
            return html + "<!-- assets/image-3.png -->"

    assert _run(env, task_id, Model()) == "succeeded"
    detail = client.get(f"/api/tasks/{task_id}").json()
    assert [s["step_name"] for s in detail["steps"]].count("repair") == 1
    with factory() as db:
        originals = (
            db.execute(
                select(Asset)
                .join(GenerationTaskAsset)
                .where(GenerationTaskAsset.task_id == UUID(task_id))
                .order_by(GenerationTaskAsset.asset_number)
            )
            .scalars()
            .all()
        )
        for original, (_, raw, mime) in zip(originals, inputs, strict=True):
            assert original.mime_type == mime
            assert _read_object(storage, settings.minio_bucket, original.storage_key) == raw
        version = db.get(GameVersion, UUID(detail["version_id"]))
        manifest = json.loads(_read_object(storage, settings.minio_bucket, version.manifest_key))
        prefix = version.manifest_key.rsplit("/", 1)[0]
    assert manifest["assets"] == ["assets/image-1.png", "assets/image-3.png"]
    for number, expected in [(1, (6, 6) if vision else (10, 10)), (3, (20, 12))]:
        raw = _read_object(storage, settings.minio_bucket, f"{prefix}/assets/image-{number}.png")
        with Image.open(BytesIO(raw)) as image:
            assert image.format == "PNG"
            assert image.size == expected


def test_planner_can_select_one_image_when_creator_has_no_numbered_requests(env):
    app, _, factory, storage, settings, _ = env
    client = _login(app)
    files = [("file", ("cat.png", _png(), "image/png"))] * 2

    class Model:
        def generate(self, system, prompt, **kwargs):
            if "planner agent" in system:
                return json.dumps(
                    {
                        **json.loads(MOCK_SPEC_JSON),
                        "assets": [{"number": 2, "usage": "player"}],
                    }
                )
            return MOCK_VALID_HTML.replace("assets/player.png", "assets/image-2.png")

    response = client.post("/api/tasks", data={"prompt": CAT_PROMPT}, files=files)
    assert response.status_code == 201
    task_id = response.json()["task_id"]
    assert _run(env, task_id, Model()) == "succeeded"
    detail = client.get(f"/api/tasks/{task_id}").json()
    with factory() as db:
        version = db.get(GameVersion, UUID(detail["version_id"]))
        manifest = json.loads(_read_object(storage, settings.minio_bucket, version.manifest_key))
    assert manifest["assets"] == ["assets/image-2.png"]


def test_multi_asset_recolor_is_scoped_to_the_image_named_in_the_idea(env):
    app, _, factory, storage, settings, _ = env
    client = _login(app)
    sprite = _png()
    upload = ("file", ("piece.png", sprite, "image/png"))
    source = "图 1 改成 #0055ff"

    class Model:
        def generate(self, system, prompt, **kwargs):
            if "planner agent" in system:
                return json.dumps(
                    {
                        **json.loads(MOCK_SPEC_JSON),
                        "assets": [
                            {
                                "number": number,
                                "usage": "display the piece in play",
                                "asset_recolors": [{"color": "#0055ff", "source": source}],
                            }
                            for number in (1, 2)
                        ],
                    }
                )
            assert "assets/image-1-0055ff.png" in prompt
            assert "assets/image-2-0055ff.png" not in prompt
            return MOCK_VALID_HTML.replace(
                "assets/player.png", "assets/image-1-0055ff.png"
            ).replace("</body>", '<img src="assets/image-2.png"></body>')

    response = client.post(
        "/api/tasks",
        data={"prompt": f"{source}，图 2 保留原色"},
        files=[upload, upload],
    )
    assert response.status_code == 201
    task_id = response.json()["task_id"]
    assert _run(env, task_id, Model()) == "succeeded"
    detail = client.get(f"/api/tasks/{task_id}").json()
    with factory() as db:
        version = db.get(GameVersion, UUID(detail["version_id"]))
        manifest = json.loads(_read_object(storage, settings.minio_bucket, version.manifest_key))
    assert manifest["assets"] == [
        "assets/image-1.png",
        "assets/image-1-0055ff.png",
        "assets/image-2.png",
    ]


def test_legacy_task_still_generates_with_unversioned_asset_reference(env):
    app, _, factory, _, _, _ = env
    client = _login(app)
    task_id = _submit(client).json()["task_id"]
    with factory.begin() as db:
        link = db.get(GenerationTaskAsset, (UUID(task_id), 1))
        db.delete(link)
    assert _run(env, task_id, MockLLMClient(valid=True)) == "succeeded"
    assert client.get(f"/api/tasks/{task_id}").json()["assets"] == [{"number": 1, "filename": None}]
