"""LLMClient protocol, OpenAI implementation, and the local fixture client.

``MockLLMClient`` reproduces the model boundary without a provider: it reads the
numeric goals out of the creator's idea (how many, how long) and returns a fixed,
self-contained "cat catches fish" game bundle. Everything around it is real —
HTTP, storage, the validator, the state machine and the database.

Scope of the mock (also stated in docs/system-design.md):
  * it ignores free-form styling/mechanics requests; the genre is always the
    cat-and-fish template,
  * it understands only two numbers (fish target, seconds),
  * it never calls a provider.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Literal, Protocol, runtime_checkable

logger = logging.getLogger(__name__)

DEFAULT_TARGET = 3
DEFAULT_SECONDS = 30
MAX_TARGET = 20
MIN_SECONDS, MAX_SECONDS = 5, 120

_TARGET_PATTERN = re.compile(r"(\d+)\s*(?:条|只|个)")
_SECONDS_PATTERN = re.compile(r"(\d+)\s*秒")

# ---------------------------------------------------------------------------
# Shared fixtures used by MockLLMClient and by the tests
# ---------------------------------------------------------------------------


def _clamp(value: int, low: int, high: int) -> int:
    return max(low, min(high, value))


def spec_from_idea(idea: str) -> dict[str, str]:
    """Deterministic planner output: keep the idea's numbers, fix everything else."""
    target_match = _TARGET_PATTERN.search(idea)
    seconds_match = _SECONDS_PATTERN.search(idea)
    target = _clamp(int(target_match.group(1)), 1, MAX_TARGET) if target_match else DEFAULT_TARGET
    seconds = (
        _clamp(int(seconds_match.group(1)), MIN_SECONDS, MAX_SECONDS)
        if seconds_match
        else DEFAULT_SECONDS
    )
    return {
        "title": "猫接鱼",
        "hint": f"方向键控制猫，接到 {target} 条鱼获胜",
        "mechanics": f"方向键左右移动猫，{seconds} 秒倒计时",
        "win_condition": f"接到 {target} 条鱼",
        "asset_usage": "猫作为玩家角色，接住下落的鱼",
    }


MOCK_SPEC = spec_from_idea("")
MOCK_SPEC_JSON = json.dumps(MOCK_SPEC, ensure_ascii=False)


GAME_TEMPLATE = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>猫接鱼</title>
<style>
  html, body { margin: 0; height: 100%; background: #0b1220; overflow: hidden; }
  canvas { display: block; width: 100%; height: 100%; touch-action: none; }
</style>
</head>
<body>
<canvas id="game"></canvas>
<script>
(function () {
  var TARGET = __TARGET__;
  var LIMIT = __SECONDS__;
  var canvas = document.getElementById('game');
  var ctx = canvas.getContext('2d');
  var W = 480, H = 640, DPR = 1;

  function resize() {
    DPR = Math.min(2, window.devicePixelRatio || 1);
    W = canvas.clientWidth || 480;
    H = canvas.clientHeight || 640;
    canvas.width = Math.round(W * DPR);
    canvas.height = Math.round(H * DPR);
    ctx.setTransform(DPR, 0, 0, DPR, 0, 0);
  }
  window.addEventListener('resize', resize);
  resize();

  var cat = new Image();
  var catReady = false;
  cat.onload = function () { catReady = true; };
  cat.src = 'assets/player.png';

  var player = { x: W / 2, y: H - 96, r: 34, speed: 430, dir: 0 };
  var fish = [], caught = 0, elapsed = 0, spawnIn = 0.4, ended = false, last = 0, flash = 0;
  var hint = '← → 移动，接住 ' + TARGET + ' 条鱼';

  function spawn() {
    fish.push({
      x: 40 + Math.random() * Math.max(40, W - 80),
      y: -24,
      vy: 105 + Math.random() * 60,
      size: 15 + Math.random() * 5,
      phase: Math.random() * 6.28,
      hue: Math.floor(Math.random() * 40) + 15
    });
  }

  function end(won) {
    if (ended) return;
    ended = true;
    // Runtime contract: the host shows the result overlay and offers a replay.
    window.parent.postMessage({ type: 'GAME_OVER', score: caught, won: won }, '*');
  }

  function step(dt) {
    if (ended) return;
    elapsed += dt;
    spawnIn -= dt;
    if (spawnIn <= 0) { spawn(); spawnIn = 0.7 + Math.random() * 0.6; }

    var nextX = player.x + player.dir * player.speed * dt;
    player.x = Math.max(player.r, Math.min(W - player.r, nextX));

    for (var i = fish.length - 1; i >= 0; i--) {
      var f = fish[i];
      f.y += f.vy * dt;
      f.phase += dt * 3;
      if (Math.hypot(f.x - player.x, f.y - player.y) < player.r + f.size * 0.8) {
        fish.splice(i, 1);
        caught += 1;
        flash = 1;
        continue;
      }
      if (f.y > H + 40) fish.splice(i, 1);
    }

    if (caught >= TARGET) end(true);
    else if (elapsed >= LIMIT) end(false);
  }

  function drawFish(f) {
    ctx.save();
    ctx.translate(f.x, f.y + Math.sin(f.phase) * 2);
    ctx.fillStyle = 'hsl(' + f.hue + ', 88%, 60%)';
    ctx.beginPath();
    ctx.ellipse(0, 0, f.size * 1.25, f.size * 0.8, 0, 0, Math.PI * 2);
    ctx.fill();
    ctx.beginPath();
    ctx.moveTo(-f.size * 1.1, 0);
    ctx.lineTo(-f.size * 2.0, -f.size * 0.75);
    ctx.lineTo(-f.size * 2.0, f.size * 0.75);
    ctx.closePath();
    ctx.fill();
    ctx.fillStyle = '#0b1220';
    ctx.beginPath();
    ctx.arc(f.size * 0.55, -f.size * 0.18, f.size * 0.15, 0, Math.PI * 2);
    ctx.fill();
    ctx.restore();
  }

  function drawCat() {
    ctx.save();
    ctx.beginPath();
    ctx.ellipse(player.x, player.y + player.r * 0.55,
      player.r * 1.05, player.r * 0.35, 0, 0, Math.PI * 2);
    ctx.fillStyle = 'rgba(0,0,0,0.35)';
    ctx.fill();
    if (catReady) {
      ctx.drawImage(cat, player.x - player.r, player.y - player.r, player.r * 2, player.r * 2);
    } else {
      ctx.beginPath();
      ctx.arc(player.x, player.y, player.r, 0, Math.PI * 2);
      ctx.fillStyle = '#f2a65a';
      ctx.fill();
    }
    ctx.restore();
  }

  function drawHud() {
    var left = Math.max(0, Math.ceil(LIMIT - elapsed));
    ctx.save();
    ctx.fillStyle = 'rgba(11,18,32,0.72)';
    ctx.fillRect(0, 0, W, 54);
    ctx.fillStyle = '#e6edf7';
    ctx.font = '600 18px system-ui, sans-serif';
    ctx.textBaseline = 'middle';
    ctx.fillText('接到 ' + caught + ' / ' + TARGET + ' 条', 16, 27);
    ctx.fillStyle = left <= 5 ? '#f87171' : '#a3e635';
    ctx.textAlign = 'right';
    ctx.fillText(left + ' 秒', W - 16, 27);
    ctx.textAlign = 'center';
    ctx.fillStyle = 'rgba(230,237,247,0.7)';
    ctx.font = '14px system-ui, sans-serif';
    ctx.fillText(hint, W / 2, H - 18);
    ctx.restore();
    if (flash > 0) {
      ctx.save();
      ctx.globalAlpha = flash * 0.25;
      ctx.fillStyle = '#a3e635';
      ctx.fillRect(0, 0, W, H);
      ctx.restore();
      flash = Math.max(0, flash - 0.06);
    }
  }

  function drawEnd() {
    ctx.save();
    ctx.fillStyle = 'rgba(8,12,22,0.82)';
    ctx.fillRect(0, 0, W, H);
    ctx.textAlign = 'center';
    ctx.fillStyle = caught >= TARGET ? '#a3e635' : '#f87171';
    ctx.font = '700 34px system-ui, sans-serif';
    ctx.fillText(caught >= TARGET ? '时间到之前就接够了！' : '时间到，没接够', W / 2, H / 2 - 12);
    ctx.fillStyle = '#e6edf7';
    ctx.font = '600 22px system-ui, sans-serif';
    ctx.fillText('接到 ' + caught + ' / ' + TARGET + ' 条', W / 2, H / 2 + 34);
    ctx.restore();
  }

  function frame(now) {
    if (!last) last = now;
    var dt = Math.min(0.05, (now - last) / 1000);
    last = now;
    step(dt);
    ctx.clearRect(0, 0, W, H);
    var sky = ctx.createLinearGradient(0, 0, 0, H);
    sky.addColorStop(0, '#0f1e33');
    sky.addColorStop(1, '#1b2a45');
    ctx.fillStyle = sky;
    ctx.fillRect(0, 0, W, H);
    for (var i = 0; i < fish.length; i++) drawFish(fish[i]);
    drawCat();
    drawHud();
    if (ended) drawEnd();
    requestAnimationFrame(frame);
  }

  var keys = { ArrowLeft: -1, a: -1, A: -1, ArrowRight: 1, d: 1, D: 1 };
  document.addEventListener('keydown', function (e) {
    if (e.key in keys) { player.dir = keys[e.key]; e.preventDefault(); }
  });
  document.addEventListener('keyup', function (e) {
    if (e.key in keys) { player.dir = 0; }
  });
  canvas.addEventListener('pointermove', function (e) {
    var rect = canvas.getBoundingClientRect();
    player.x = Math.max(player.r, Math.min(W - player.r, e.clientX - rect.left));
  });

  player.x = W / 2;
  requestAnimationFrame(frame);
})();
</script>
</body>
</html>"""


def render_game_html(target: int = DEFAULT_TARGET, seconds: int = DEFAULT_SECONDS) -> str:
    """The fixture game with the goals the planner extracted from the idea."""
    return GAME_TEMPLATE.replace("__TARGET__", str(target)).replace("__SECONDS__", str(seconds))


MOCK_VALID_HTML = render_game_html()

MOCK_INVALID_HTML = """<!DOCTYPE html>
<html>
<head><title>Bad Game</title></head>
<body><p>This game has no postMessage call.</p></body>
</html>"""


# ---------------------------------------------------------------------------
# Protocol
# ---------------------------------------------------------------------------


@runtime_checkable
class LLMClient(Protocol):
    def generate(self, system: str, prompt: str, *, image_url: str | None = None) -> str: ...


# ---------------------------------------------------------------------------
# OpenAI implementation
# ---------------------------------------------------------------------------


class OpenAIClient:
    def __init__(
        self,
        api_key: str,
        model: str,
        base_url: str | None = None,
        timeout: int = 300,
        reasoning_effort: Literal["low", "medium", "high"] | None = None,
        max_tokens: int = 8192,
    ) -> None:
        try:
            from openai import OpenAI
        except ImportError as exc:
            raise ImportError("openai package is required: pip install openai") from exc
        # Retries belong to the state machine (one retry per step), not the SDK.
        self._client = OpenAI(
            api_key=api_key,
            timeout=timeout,
            max_retries=0,
            base_url=base_url or None,
        )
        self._model = model
        self._reasoning_effort = reasoning_effort
        self._max_tokens = max_tokens

    def generate(self, system: str, prompt: str, *, image_url: str | None = None) -> str:
        from openai import omit
        from openai.types.chat import ChatCompletionUserMessageParam

        user_message: ChatCompletionUserMessageParam = {"role": "user", "content": prompt}
        if image_url:
            user_message["content"] = [
                {"type": "text", "text": prompt},
                {"type": "image_url", "image_url": {"url": image_url}},
            ]
        response = self._client.chat.completions.create(
            model=self._model,
            messages=[
                {"role": "system", "content": system},
                user_message,
            ],
            temperature=0.7,
            reasoning_effort=self._reasoning_effort or omit,
            max_tokens=self._max_tokens,
            stream=True,
        )
        chunks: list[str] = []
        with response:
            for chunk in response:
                if not chunk.choices:
                    continue
                choice = chunk.choices[0]
                if choice.finish_reason == "length":
                    raise ValueError("model output reached the token limit")
                if choice.delta.content:
                    chunks.append(choice.delta.content)
        return "".join(chunks)


# ---------------------------------------------------------------------------
# Fixture implementation (tests and local demos without a provider key)
# ---------------------------------------------------------------------------


def _spec_from_implementer_prompt(prompt: str) -> dict[str, str]:
    """Read back the planner's JSON that the worker pasted into the implementer prompt."""
    start = prompt.find("{")
    if start == -1:
        return dict(MOCK_SPEC)
    try:
        data, _ = json.JSONDecoder().raw_decode(prompt[start:])
    except json.JSONDecodeError:
        return dict(MOCK_SPEC)
    return data if isinstance(data, dict) else dict(MOCK_SPEC)


def _first_number(text: str, default: int) -> int:
    match = re.search(r"\d+", text)
    return int(match.group(0)) if match else default


class MockLLMClient:
    """Deterministic stand-in for the model: planner extracts numbers, implementer
    returns the cat-and-fish template rendered with those numbers.

    ``valid`` controls whether the HTML output passes validator checks; set it to False
    to exercise the repair-then-fail path. ``html`` replaces the implementer output when
    a test needs a specific defect.
    """

    def __init__(self, valid: bool = True, html: str | None = None) -> None:
        self._valid = valid
        self._html = html
        self._call_count = 0

    def generate(self, system: str, prompt: str, *, image_url: str | None = None) -> str:
        self._call_count += 1
        # The worker embeds the agent role in the system prompt; the mock
        # dispatches on that marker so planner/implementer get distinct outputs.
        if "planner" in system.lower():
            return json.dumps(spec_from_idea(prompt), ensure_ascii=False)
        if self._html is not None:
            return self._html
        if not self._valid:
            return MOCK_INVALID_HTML
        spec = _spec_from_implementer_prompt(prompt)
        target = _first_number(str(spec.get("win_condition", "")), DEFAULT_TARGET)
        seconds = _first_number(str(spec.get("mechanics", "")), DEFAULT_SECONDS)
        return render_game_html(
            target=_clamp(target, 1, MAX_TARGET),
            seconds=_clamp(seconds, MIN_SECONDS, MAX_SECONDS),
        )
