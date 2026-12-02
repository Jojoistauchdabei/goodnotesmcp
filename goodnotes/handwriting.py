"""Handwriting support: ink strokes and images to recognized text."""

from __future__ import annotations

import base64
import io
import os
from collections.abc import Iterable

from PIL import Image, ImageDraw

PAGE_SIZE = (834.24, 1078.825)
MAX_IMAGE_DIM = 1600
DEFAULT_HANDWRITING_MODEL = "microsoft/trocr-base-handwritten"
MAX_NEW_TOKENS = 64


def _is_command(c) -> bool:
    return (
        isinstance(c, tuple)
        and len(c) >= 2
        and isinstance(c[0], str)
        and len(c[0]) == 1
        and c[0].upper() in ("M", "L", "Q")
    )


def _flatten(commands) -> list[list[tuple[float, float]]]:
    subs: list[list[tuple[float, float]]] = []
    cur: list[tuple[float, float]] = []
    started = False
    for cmd in commands or []:
        kind = str(cmd[0]).upper()
        parts = list(cmd[1:])
        if kind == "M":
            cur = [(float(parts[0][0]), float(parts[0][1]))]
            subs.append(cur)
            started = True
        elif not started:
            continue
        elif kind == "L":
            cur.append((float(parts[0][0]), float(parts[0][1])))
        elif kind == "Q":
            c = (float(parts[0][0]), float(parts[0][1]))
            e = (float(parts[1][0]), float(parts[1][1])) if len(parts) > 1 else c
            start = cur[-1]
            steps = 16
            for i in range(1, steps + 1):
                t = i / steps
                mt = 1 - t
                cur.append((mt * mt * start[0] + 2 * mt * t * c[0] + t * t * e[0],
                            mt * mt * start[1] + 2 * mt * t * c[1] + t * t * e[1]))
    return subs


def _command_seq(item) -> list:
    cmds = getattr(item, "commands", None)
    if cmds is not None:
        return cmds
    if _is_command(item):
        return [item]
    if isinstance(item, (list, tuple)) and item and _is_command(item[0]):
        return item
    return []


def strokes_to_image(strokes: Iterable, size: tuple[float, float] = PAGE_SIZE,
                    color: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 1.0),
                    thickness: float = 1.5, max_dim: float = MAX_IMAGE_DIM) -> bytes:
    """Render ink strokes (Stroke instances or raw M/L/Q command lists) to a PNG."""
    w, h = size
    scale = max_dim / max(w, h)
    img = Image.new("RGBA", (round(w * scale), round(h * scale)), (255, 255, 255, 255))
    draw = ImageDraw.Draw(img)
    ink = (round(float(color[0]) * 255), round(float(color[1]) * 255), round(float(color[2]) * 255), 255)
    width = max(float(thickness) * scale, 0.5)
    for s in strokes or []:
        cmds = _command_seq(s)
        for sub in _flatten(cmds):
            pts = sub if len(sub) > 1 else sub + [sub[0]]
            pts = [(round(x), round(y)) for x, y in pts]
            draw.line(pts + [pts[0]], fill=ink, width=round(width), joint="curve")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def image_bytes_from_base64(image: str) -> bytes:
    """Decode a base64 image (plain or data URI) to bytes."""
    s = (image or "").strip()
    if s.lower().startswith("data:"):
        s = s.split(",", 1)[1]
    return base64.b64decode(s)


def handwriting_model_id() -> str:
    return os.environ.get("HANDOWRITING_MODEL", DEFAULT_HANDWRITING_MODEL)


_PIPELINES: dict[str, object] = {}


def _get_pipeline(model_id: str):
    cached = _PIPELINES.get(model_id)
    if cached is None:
        from transformers import pipeline

        cached = pipeline("image-to-text", model=model_id)
        _PIPELINES[model_id] = cached
    return cached


def image_to_text(image_bytes: bytes, model_id: str | None = None) -> str:
    """Recognize handwriting in a PNG/JPEG image with a pretrained handwriting model."""
    from PIL import Image

    pipe = _get_pipeline(model_id or handwriting_model_id())
    image = Image.open(io.BytesIO(image_bytes)).convert("RGB")
    outputs = pipe(image, max_new_tokens=MAX_NEW_TOKENS)
    text = outputs[0].get("generated_text", "") if outputs else ""
    return (text or "").strip()
