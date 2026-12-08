"""Render seed_assets/cat.png: a cartoon cat on a transparent background.

No image library is used (the repo must not depend on Pillow); shapes are drawn
into a 4x supersampled RGBA buffer and box-filtered down, which gives the edges
their anti-aliasing. Re-run with ``python seed_assets/generate_cat.py``.

The same file is uploaded through the Create flow (S3) and later copied into
backend/static_games/game-c/assets/player.png by the seed.
"""
from __future__ import annotations

import math
import struct
import zlib
from pathlib import Path

SIZE = 512
SS = 4  # supersampling factor
S = SIZE * SS
OUT = Path(__file__).with_name("cat.png")

ORANGE = (242, 166, 90)
ORANGE_DARK = (217, 120, 47)
CREAM = (255, 226, 190)
CREAM_SOFT = (255, 240, 220)
PINK = (232, 121, 140)
PINK_SOFT = (250, 190, 200)
INK = (52, 38, 30)
WHISKER = (138, 90, 59)
EYE_WHITE = (255, 255, 255)
IRIS = (109, 196, 107)
SHADOW = (204, 162, 122)

buf = bytearray(S * S * 4)


# ---------------------------------------------------------------------------
# Raster primitives (all coordinates in 512-space; internally scaled by SS)
# ---------------------------------------------------------------------------


def _row(y: int, x0: int, x1: int, color: tuple[int, int, int, int]) -> None:
    if x0 < 0:
        x0 = 0
    if x1 >= S:
        x1 = S - 1
    if x1 < x0:
        return
    start = (y * S + x0) * 4
    buf[start : start + (x1 - x0 + 1) * 4] = bytes(color) * (x1 - x0 + 1)


def _blend_row(y: int, x0: int, x1: int, color: tuple[int, int, int, int]) -> None:
    """Row fill with source-over blending (used for the circle's soft rim)."""
    x0 = max(0, x0)
    x1 = min(S - 1, x1)
    a = color[3]
    if a == 255:
        _row(y, x0, x1, color)
        return
    for x in range(x0, x1 + 1):
        i = (y * S + x) * 4
        alpha = a / 255
        for c in range(3):
            buf[i + c] = int(buf[i + c] * (1 - alpha) + color[c] * alpha)
        buf[i + 3] = max(buf[i + 3], a)


def ellipse(cx: float, cy: float, rx: float, ry: float, color) -> None:
    y0 = max(0, int((cy - ry) * SS))
    y1 = min(S - 1, int((cy + ry) * SS) + 1)
    for py in range(y0, y1 + 1):
        dy = ((py + 0.5) / SS - cy) / ry
        k = 1.0 - dy * dy
        if k <= 0:
            continue
        dx = rx * math.sqrt(k)
        _row(py, int((cx - dx) * SS), int((cx + dx) * SS), color)


def circle(cx: float, cy: float, r: float, color) -> None:
    ellipse(cx, cy, r, r, color)


def polygon(points, color) -> None:
    ys = [p[1] for p in points]
    y0 = max(0, int(min(ys) * SS))
    y1 = min(S - 1, int(max(ys) * SS) + 1)
    n = len(points)
    for py in range(y0, y1 + 1):
        yc = (py + 0.5) / SS
        xs = []
        for i in range(n):
            ax, ay = points[i]
            bx, by = points[(i + 1) % n]
            if (ay <= yc < by) or (by <= yc < ay):
                t = (yc - ay) / (by - ay)
                xs.append(ax + t * (bx - ax))
        xs.sort()
        for i in range(0, len(xs) - 1, 2):
            _row(py, int(xs[i] * SS), int(xs[i + 1] * SS), color)


def _dist_to_segment(px: float, py: float, ax: float, ay: float, bx: float, by: float) -> float:
    dx, dy = bx - ax, by - ay
    length_sq = dx * dx + dy * dy
    t = 0.0 if length_sq == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / length_sq))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def stroke(points, width: float, color) -> None:
    """Polyline with round caps and joins."""
    r = width / 2
    for i in range(len(points) - 1):
        ax, ay = points[i]
        bx, by = points[i + 1]
        x0 = max(0, int((min(ax, bx) - r) * SS))
        x1 = min(S - 1, int((max(ax, bx) + r) * SS) + 1)
        y0 = max(0, int((min(ay, by) - r) * SS))
        y1 = min(S - 1, int((max(ay, by) + r) * SS) + 1)
        for py in range(y0, y1 + 1):
            yc = (py + 0.5) / SS
            runs = []
            inside = False
            start = 0
            for px in range(x0, x1 + 1):
                hit = _dist_to_segment((px + 0.5) / SS, yc, ax, ay, bx, by) <= r
                if hit and not inside:
                    start, inside = px, True
                elif not hit and inside:
                    runs.append((start, px - 1))
                    inside = False
            if inside:
                runs.append((start, x1))
            for a, b in runs:
                _row(py, a, b, color)


def bezier(p0, p1, p2, steps: int = 60):
    pts = []
    for i in range(steps + 1):
        t = i / steps
        u = 1 - t
        pts.append(
            (
                u * u * p0[0] + 2 * u * t * p1[0] + t * t * p2[0],
                u * u * p0[1] + 2 * u * t * p1[1] + t * t * p2[1],
            )
        )
    return pts


def backdrop(cx: float, cy: float, r: float) -> None:
    """Soft cream disc behind the cat; everything outside stays transparent."""
    for py in range(S):
        yc = (py + 0.5) / SS
        for px in range(S):
            xc = (px + 0.5) / SS
            d = math.hypot(xc - cx, yc - cy) / r
            if d >= 1:
                continue
            t = min(1.0, d * d)
            color = tuple(
                int(CREAM_SOFT[c] * (1 - t) + (246, 214, 176)[c] * t) for c in range(3)
            )
            alpha = 255 if d < 0.97 else int(255 * (1 - (d - 0.97) / 0.03))
            i = (py * S + px) * 4
            buf[i : i + 3] = bytes(color)
            buf[i + 3] = alpha


# ---------------------------------------------------------------------------
# The cat
# ---------------------------------------------------------------------------


def draw() -> None:
    backdrop(256, 250, 252)

    # Shadow and tail, both behind the body.
    ellipse(256, 470, 118, 20, (*SHADOW, 90))
    stroke(bezier((180, 430), (392, 486), (438, 344)), 44, (*ORANGE_DARK, 255))
    stroke(bezier((180, 430), (392, 486), (438, 344)), 12, (*CREAM, 130))
    stroke(bezier((432, 372), (430, 352), (418, 344)), 40, (*ORANGE_DARK, 255))

    # Body and belly.
    ellipse(256, 372, 108, 104, (*ORANGE, 255))
    ellipse(256, 398, 62, 68, (*CREAM, 255))
    ellipse(214, 462, 32, 21, (*CREAM_SOFT, 255))
    ellipse(298, 462, 32, 21, (*CREAM_SOFT, 255))
    for x0, x1 in ((160, 196), (352, 316)):
        stroke([(x0, 338), (x1, 350)], 15, (*ORANGE_DARK, 255))

    # Ears, then head over their base.
    polygon([(176, 176), (148, 58), (256, 122)], (*ORANGE, 255))
    polygon([(336, 176), (364, 58), (256, 122)], (*ORANGE, 255))
    polygon([(188, 156), (170, 92), (232, 130)], (*PINK_SOFT, 255))
    polygon([(324, 156), (342, 92), (280, 130)], (*PINK_SOFT, 255))
    ellipse(256, 230, 104, 98, (*ORANGE, 255))

    # Forehead and cheek stripes.
    stroke([(228, 172), (236, 142)], 13, (*ORANGE_DARK, 255))
    stroke([(256, 168), (256, 134)], 13, (*ORANGE_DARK, 255))
    stroke([(284, 172), (276, 142)], 13, (*ORANGE_DARK, 255))
    stroke([(176, 206), (202, 212)], 10, (*ORANGE_DARK, 255))
    stroke([(336, 206), (310, 212)], 10, (*ORANGE_DARK, 255))

    # Eyes.
    for ex in (214, 298):
        ellipse(ex, 236, 34, 36, (*INK, 255))
        ellipse(ex, 236, 30, 32, (*EYE_WHITE, 255))
        ellipse(ex, 238, 22, 26, (*IRIS, 255))
        ellipse(ex, 240, 9, 22, (*INK, 255))
        circle(ex - 9, 224, 7, (*EYE_WHITE, 255))
        circle(ex + 8, 250, 3, (*EYE_WHITE, 235))

    # Muzzle, nose, mouth.
    ellipse(236, 288, 22, 15, (*CREAM, 255))
    ellipse(276, 288, 22, 15, (*CREAM, 255))
    polygon([(256, 272), (242, 258), (270, 258)], (*PINK, 255))
    ellipse(256, 270, 14, 11, (*PINK, 255))
    stroke([(256, 281), (256, 292)], 5, (*INK, 255))
    stroke([(256, 292), (238, 300), (232, 292)], 5, (*INK, 255))
    stroke([(256, 292), (274, 300), (280, 292)], 5, (*INK, 255))

    # Whiskers.
    for y0, y1, x1 in ((276, 262, 118), (284, 284, 112), (292, 306, 120)):
        stroke([(206, y0), (x1, y1)], 3, (*WHISKER, 255))
        stroke([(306, y0), (512 - x1, y1)], 3, (*WHISKER, 255))


def downsample() -> bytes:
    out = bytearray(SIZE * SIZE * 4)
    area = SS * SS
    for y in range(SIZE):
        for x in range(SIZE):
            r = g = b = a = 0
            for sy in range(SS):
                base = ((y * SS + sy) * S + x * SS) * 4
                for sx in range(SS):
                    i = base + sx * 4
                    alpha = buf[i + 3]
                    # Accumulate premultiplied by alpha: the correct filter for
                    # straight-alpha pixels, so edges keep their colour.
                    r += buf[i] * alpha
                    g += buf[i + 1] * alpha
                    b += buf[i + 2] * alpha
                    a += alpha
            o = (y * SIZE + x) * 4
            if a == 0:
                out[o : o + 4] = b"\x00\x00\x00\x00"
                continue
            out[o] = min(255, r // a)
            out[o + 1] = min(255, g // a)
            out[o + 2] = min(255, b // a)
            out[o + 3] = a // area
    return bytes(out)


def write_png(path: Path, rgba: bytes) -> None:
    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    stride = SIZE * 4
    raw = b"".join(b"\x00" + rgba[y * stride : (y + 1) * stride] for y in range(SIZE))
    png = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", SIZE, SIZE, 8, 6, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw, 9))
        + chunk(b"IEND", b"")
    )
    path.write_bytes(png)


if __name__ == "__main__":
    draw()
    write_png(OUT, downsample())
    print(f"wrote {OUT} ({OUT.stat().st_size} bytes)")
