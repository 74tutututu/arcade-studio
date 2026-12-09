"""Interpret the planner's per-image choices for multi-image tasks."""

import json
import re
from dataclasses import dataclass

from app.asset_processing import TRIM_WHITE_BORDER
from app.asset_selection import mentioned_assets

MULTI_ASSET_INSTRUCTIONS = (
    " The numbered images below correspond to the creator's 图 N / Image N references. "
    "Return an additional assets array listing only images that will be visibly used in play. "
    "Use the creator's full wording to distinguish assigned images from gameplay numbers, "
    "such as the seventh card or the number of slots. Include each available image assigned "
    "to gameplay. If a requested number was not uploaded, adapt the plan with the available "
    "images and explain the substitution in asset_usage. Select at least one available image. "
    "For each asset return: number (integer), usage (what it looks like when visible and exactly "
    "where/how to display it in play), treatment (keep_original or trim_white_border), "
    "and asset_recolors (the same array specified for recoloring, scoped to this image). "
    "Preserve the requested use, framing, transparency and colors. When vision is available, "
    "choose trim_white_border only for obvious separate white margins when cropping benefits "
    "the role. Keep the whole image for backgrounds or uncertain edges. Keep the input numbers."
)

_PRESERVE_FRAME = re.compile(
    r"(?:不[要许可得能]?|别)\s*(?:裁剪|裁边|裁切|裁掉)|(?:保留|保持).{0,8}(?:全图|整图|整张|边缘|边框|白边)"
    r"|\b(?:no cropping|(?:do not|don't|never)\s+crop|(?:keep|preserve).{0,12}"
    r"(?:whole|entire|full|framing|border))",
    re.IGNORECASE,
)


def _preserves_frame(idea: str, number: int) -> bool:
    for sentence in re.split(r"[。！？；;!?\n]+", idea):
        scope: set[int] = set()
        for clause in re.split(r"[,，]", sentence):
            scope = mentioned_assets(clause) or scope
            if _PRESERVE_FRAME.search(clause) and (not scope or number in scope):
                return True
    return False


@dataclass(frozen=True)
class ImageChoice:
    number: int
    usage: str
    treatment: str
    colors: list[str]

    @property
    def path(self) -> str:
        return f"assets/image-{self.number}.png"


def parse_image_choices(
    data: object, idea: str, numbers: set[int], vision: bool
) -> list[tuple[int, str, str, object]]:
    if not isinstance(data, list) or not data:
        raise ValueError("assets must select at least one uploaded image for visible gameplay")
    choices: dict[int, tuple[int, str, str, object]] = {}
    for row in data:
        if not isinstance(row, dict):
            raise ValueError("each assets entry must be an object")
        number = row.get("number")
        if type(number) is not int or number not in numbers or number in choices:
            raise ValueError("assets must use unique uploaded image numbers")
        usage = row.get("usage")
        if not isinstance(usage, str) or not usage.strip():
            raise ValueError(f"Image {number} is missing its in-game usage")
        treatment = "keep_original"
        if (
            vision
            and row.get("treatment") == TRIM_WHITE_BORDER
            and not _preserves_frame(idea, number)
        ):
            treatment = TRIM_WHITE_BORDER
        choices[number] = (number, usage.strip(), treatment, row.get("asset_recolors"))
    return [choices[number] for number in sorted(choices)]


def image_instructions(choices: list[ImageChoice]) -> str:
    return json.dumps(
        [{"number": row.number, "path": row.path, "usage": row.usage} for row in choices],
        ensure_ascii=False,
        indent=2,
    )
