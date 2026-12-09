"""Validate uploaded images and prepare PNGs for a game bundle."""

from dataclasses import dataclass, replace
from io import BytesIO

from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageOps

TRIM_WHITE_BORDER = "trim_white_border"
_UPLOAD_FORMATS = {
    "PNG": ("image/png", ".png", {".png"}),
    "JPEG": ("image/jpeg", ".jpg", {".jpg", ".jpeg"}),
    "WEBP": ("image/webp", ".webp", {".webp"}),
}
_MAX_UPLOAD_PIXELS = 16_000_000
_MAX_ANIMATION_PIXELS = 64_000_000
_VISION_PREVIEW_LONG_EDGE = 768
_VISION_PREVIEW_MAX_BYTES = 2_500_000
_MAX_PROCESSING_PIXELS = 12_000_000
_PNG_BIT_DEPTH_OFFSET = 24


def vision_png(original: bytes) -> bytes:
    """Make a bounded model-only PNG preview, preserving bytes for small inputs."""
    with Image.open(BytesIO(original), formats=["PNG"]) as image:
        if (
            len(original) <= _VISION_PREVIEW_MAX_BYTES
            and max(image.size) <= _VISION_PREVIEW_LONG_EDGE
        ):
            return original

        preview = ImageOps.exif_transpose(image)
        if preview.mode == "I;16":
            # Convert across the 16-bit range instead of clipping all values above 255.
            preview = preview.convert("I").point(lambda sample: sample * (1 / 257)).convert("L")
        mode = "RGBA" if "A" in preview.getbands() or "transparency" in preview.info else "RGB"
        preview = preview.convert(mode)
        preview.thumbnail(
            (_VISION_PREVIEW_LONG_EDGE, _VISION_PREVIEW_LONG_EDGE), Image.Resampling.LANCZOS
        )
        # A 768 px square RGBA preview stays below 2.5 MB even with PNG overhead.
        preview.info.clear()
        output = BytesIO()
        preview.save(output, format="PNG")
        return output.getvalue()


def vision_contact_sheet(images: list[tuple[int, bytes]]) -> bytes:
    """Combine all numbered inputs into one bounded, model-only PNG."""
    width, height = 256, 240
    columns = min(3, len(images))
    rows = (len(images) + columns - 1) // columns
    sheet = Image.new("RGB", (columns * width, rows * height), "#e2e8f0")
    draw = ImageDraw.Draw(sheet)
    label_font = ImageFont.load_default(size=22)
    for index, (number, png) in enumerate(images):
        x, y = index % columns * width, index // columns * height
        draw.rectangle((x + 4, y + 4, x + width - 5, y + height - 5), fill="#f8fafc")
        draw.text((x + 12, y + 7), f"Image {number}", font=label_font, fill="#0f172a")
        with Image.open(BytesIO(vision_png(png)), formats=["PNG"]) as image:
            preview = ImageOps.exif_transpose(image).convert("RGBA")
            preview.thumbnail((width - 24, height - 49), Image.Resampling.LANCZOS)
            sheet.paste(
                preview,
                (x + (width - preview.width) // 2, y + 39 + (height - 49 - preview.height) // 2),
                preview,
            )
    output = BytesIO()
    sheet.save(output, format="PNG")
    return output.getvalue()


def validate_upload(raw: bytes, suffix: str) -> tuple[str, str]:
    """Return the decoded media type and canonical suffix of a supported upload."""
    try:
        with Image.open(BytesIO(raw), formats=list(_UPLOAD_FORMATS)) as image:
            image_format = image.format
            if image_format is None:
                raise ValueError("请选择有效的 PNG、JPEG 或静态 WebP 图片")
            media_type, canonical_suffix, valid_suffixes = _UPLOAD_FORMATS[image_format]
            if suffix not in valid_suffixes:
                raise ValueError("文件后缀与图片实际格式不符")
            if image.width * image.height > _MAX_UPLOAD_PIXELS:
                raise ValueError("图片超过 1600 万像素上限")
            if image_format == "WEBP" and getattr(image, "is_animated", False):
                raise ValueError("请选择静态 WebP 图片")
            # PNG verifies chunk integrity separately from decoding its pixels.
            if image_format == "PNG":
                image.verify()
        with Image.open(BytesIO(raw), formats=[image_format]) as image:
            frame_count = getattr(image, "n_frames", 1)
            if image.width * image.height * frame_count > _MAX_ANIMATION_PIXELS:
                raise ValueError("APNG 所有帧累计超过 6400 万像素上限")
            for frame in range(frame_count):
                image.seek(frame)
                image.load()
    except Image.DecompressionBombError as exc:
        raise ValueError("图片超过 1600 万像素上限") from exc
    except (OSError, SyntaxError, EOFError) as exc:
        raise ValueError("请选择有效的 PNG、JPEG 或静态 WebP 图片") from exc
    return media_type, canonical_suffix


def normalize_to_png(original: bytes) -> bytes:
    """Encode a validated JPEG or static WebP for the model and game runtime."""
    with Image.open(BytesIO(original), formats=["JPEG", "WEBP"]) as source:
        image = ImageOps.exif_transpose(source)
        image = image.convert("RGBA" if "A" in image.getbands() else "RGB")
        image.info.clear()
        output = BytesIO()
        image.save(output, format="PNG")
        return output.getvalue()


@dataclass(frozen=True)
class RecoloredAsset:
    color: str
    png: bytes

    def path_for(self, base_path: str) -> str:
        return f"{base_path.removesuffix('.png')}-{self.color[1:]}.png"

    @property
    def path(self) -> str:
        return self.path_for("assets/player.png")


@dataclass(frozen=True)
class PreparedAsset:
    png: bytes
    summary: str
    variants: tuple[RecoloredAsset, ...] = ()


def prepare_png(original: bytes, treatment: str, colors: list[str]) -> PreparedAsset:
    prepared = _prepare_base_png(original, treatment)
    if not colors:
        return prepared
    try:
        with Image.open(BytesIO(prepared.png), formats=["PNG"]) as image:
            if (
                prepared.png[_PNG_BIT_DEPTH_OFFSET] == 16
                or getattr(image, "is_animated", False)
                or image.width * image.height > _MAX_PROCESSING_PIXELS
            ):
                return replace(
                    prepared, summary=f"{prepared.summary}。跳过改色（图片超出处理范围）"
                )
            rgba = image.convert("RGBA")
            brightness = ImageOps.grayscale(rgba)
            alpha = rgba.getchannel("A")
            # Ignore fully transparent pixels when deciding if the visible sprite has shading.
            visible_levels = sum(count > 0 for count in brightness.histogram(mask=alpha))
            variants = []
            for color in colors:
                # A midtone tint preserves shadows and highlights instead of flattening the sprite.
                if visible_levels == 1:
                    tinted = Image.new("RGB", image.size, color)
                else:
                    tinted = ImageOps.colorize(brightness, "#000000", "#ffffff", mid=color)
                tinted.putalpha(alpha)
                output = BytesIO()
                tinted.save(output, format="PNG")
                variants.append(RecoloredAsset(color, output.getvalue()))
    except (IndexError, OSError, SyntaxError, ValueError, Image.DecompressionBombError):
        return replace(prepared, summary=f"{prepared.summary}。跳过改色（图片无法安全处理）")
    return replace(
        prepared,
        summary=f"{prepared.summary}。已生成 {len(variants)} 个改色版本",
        variants=tuple(variants),
    )


def _prepare_base_png(original: bytes, treatment: str) -> PreparedAsset:
    if treatment != TRIM_WHITE_BORDER:
        return PreparedAsset(original, "素材处理：保留原图（按玩法使用整张图）")

    try:
        with Image.open(BytesIO(original), formats=["PNG"]) as image:
            # Pillow can quantize 16-bit RGB and grayscale into apparent 8-bit white.
            if original[_PNG_BIT_DEPTH_OFFSET] == 16:
                return PreparedAsset(original, "素材处理：保留原图（16 位 PNG）")
            if getattr(image, "is_animated", False) or (
                image.width * image.height > _MAX_PROCESSING_PIXELS
            ):
                return PreparedAsset(original, "素材处理：保留原图（动图或像素尺寸超出处理范围）")
            rgba = image.convert("RGBA")
            if rgba.getchannel("A").getextrema() != (255, 255):
                return PreparedAsset(original, "素材处理：保留原图（已有透明区域）")
            rgb = rgba.convert("RGB")
            white = Image.new("RGB", rgb.size, (255, 255, 255))
            # The bounding box excludes only complete outer rows/columns of opaque white.
            bounds = ImageChops.difference(rgb, white).getbbox()
            if bounds is None or bounds == (0, 0, image.width, image.height):
                return PreparedAsset(original, "素材处理：保留原图（未检测到可裁剪的外缘留白）")
            trimmed = image.crop(bounds)
            output = BytesIO()
            trimmed.save(output, format="PNG")
            summary = (
                f"素材处理：已裁剪外缘留白（{image.width}×{image.height} → "
                f"{trimmed.width}×{trimmed.height}）"
            )
            return PreparedAsset(output.getvalue(), summary)
    except (IndexError, OSError, SyntaxError, ValueError, Image.DecompressionBombError):
        return PreparedAsset(original, "素材处理：保留原图（图片无法安全处理）")
