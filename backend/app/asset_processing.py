"""Prepare an optional PNG derivative for a game bundle."""

from dataclasses import dataclass
from io import BytesIO

from PIL import Image, ImageChops

TRIM_WHITE_BORDER = "trim_white_border"
_MAX_PROCESSING_PIXELS = 12_000_000
_PNG_BIT_DEPTH_OFFSET = 24


@dataclass(frozen=True)
class PreparedAsset:
    png: bytes
    summary: str


def prepare_png(original: bytes, treatment: str) -> PreparedAsset:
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
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError):
        return PreparedAsset(original, "素材处理：保留原图（图片无法安全处理）")
