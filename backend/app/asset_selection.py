"""Upload slot limit and explicit image references for per-image treatments."""

import re
import unicodedata

MAX_TASK_ASSETS = 5

_NUMBER = r"[0-9]+|[一二三四五六七八九十]"
_REFERENCE = re.compile(
    rf"(?:图片?|(?<!\w)images?|(?<!\w)assets?)\s*#?\s*(?P<number>{_NUMBER})"
    rf"(?P<more>(?:\s*(?:、|和|及|and|,)\s*#?(?:{_NUMBER}))*)"
    rf"|第\s*(?P<ordinal>{_NUMBER})\s*张(?:图|图片)?",
    re.IGNORECASE,
)
_NUMBERS = re.compile(_NUMBER)
_CHINESE_NUMBERS = {name: index for index, name in enumerate("一二三四五六七八九十", 1)}


def mentioned_assets(text: str) -> set[int]:
    numbers: set[int] = set()
    for match in _REFERENCE.finditer(unicodedata.normalize("NFKC", text)):
        digits = match["ordinal"] or match["number"] + match["more"]
        for number in _NUMBERS.findall(digits):
            if number in _CHINESE_NUMBERS:
                numbers.add(_CHINESE_NUMBERS[number])
            elif len(number.lstrip("0")) <= 2:
                numbers.add(int(number.lstrip("0") or "0"))
            else:
                # Any number in this range exceeds the available upload slots.
                numbers.add(MAX_TASK_ASSETS + 1)
    return numbers
