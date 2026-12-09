"""Prepare an optional PNG derivative for a game bundle."""

from dataclasses import dataclass, replace
from io import BytesIO

from PIL import Image, ImageChops, ImageOps

TRIM_WHITE_BORDER = "trim_white_border"
_MAX_PROCESSING_PIXELS = 12_000_000
_PNG_BIT_DEPTH_OFFSET = 24


@dataclass(frozen=True)
class RecoloredAsset:
    color: str
    png: bytes

    @property
    def path(self) -> str:
        return f"assets/player-{self.color[1:]}.png"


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
