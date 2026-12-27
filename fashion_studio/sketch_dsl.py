"""Compile 2D sketch-board DSL → polyline strokes (normalized 0..1)."""
from __future__ import annotations

import math
from pathlib import Path
from typing import Any

SKETCH_RATIOS = ("1:1", "4:3", "3:4", "16:9", "9:16")
SKETCH_RESOLUTIONS = ("720P", "1K", "2K", "4K")
SKETCH_SHORT_EDGE = {"720P": 720, "1K": 1024, "2K": 2048, "4K": 4096}
RATIO_SIZE = {
    "1:1": (1024, 1024),
    "4:3": (1024, 768),
    "3:4": (768, 1024),
    "16:9": (1280, 720),
    "9:16": (720, 1280),
}
OPS = frozenset({"path", "line", "rect", "ellipse"})
MIN_WIDTH = 0.5
MAX_WIDTH = 48.0
ELLIPSE_SEGS = 48

SKETCH_REF_PROMPT = (
    "图1 是线稿：保持构图、轮廓与透视，补全材质、光影与细节；"
    "不要把线稿当最终画风。"
)


def default_node_payload() -> dict[str, Any]:
    return {
        "label": "画板",
        "ratio": "1:1",
        "background": "#ffffff",
        "resolution": "1K",
        "alpha": False,
        "strokes": [],
        "dslStrokes": [],
        "mediaKind": "image",
        "promptText": SKETCH_REF_PROMPT,
        "prompt": SKETCH_REF_PROMPT,
    }


def _clamp01(value: Any) -> float:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return 0.0
    if num < 0:
        return 0.0
    if num > 1:
        return 1.0
    return num


def _pair(raw: Any) -> tuple[float, float] | None:
    """Accept [x, y], {x,y}, {w,h}, or {width,height}. Canonical form is a pair."""
    if isinstance(raw, (list, tuple)) and len(raw) >= 2:
        return _clamp01(raw[0]), _clamp01(raw[1])
    if isinstance(raw, dict):
        x = raw.get("x", raw.get("w", raw.get("width")))
        y = raw.get("y", raw.get("h", raw.get("height")))
        if x is None or y is None:
            return None
        return _clamp01(x), _clamp01(y)
    return None


def _at_point(item: dict[str, Any]) -> tuple[float, float] | None:
    pair = _pair(item.get("at"))
    if pair is None and item.get("x") is not None and item.get("y") is not None:
        return _clamp01(item.get("x")), _clamp01(item.get("y"))
    return pair


def _rect_at_size(item: dict[str, Any]) -> tuple[tuple[float, float] | None, tuple[float, float] | None]:
    at = _pair(item.get("at"))
    size = _pair(item.get("size"))
    if at is None and item.get("x") is not None and item.get("y") is not None:
        at = (_clamp01(item.get("x")), _clamp01(item.get("y")))
    if size is None:
        w = item.get("w", item.get("width"))
        h = item.get("h", item.get("height"))
        if w is not None and h is not None:
            size = (_clamp01(w), _clamp01(h))
    return at, size


def _stroke_width(item: dict[str, Any]) -> float:
    raw = item.get("width")
    if raw is None:
        raw = item.get("stroke")
    return _width(raw)


def _color(raw: Any) -> str:
    text = str(raw or "").strip()
    if len(text) == 7 and text.startswith("#"):
        hexpart = text[1:]
        if all(c in "0123456789abcdefABCDEF" for c in hexpart):
            return "#" + hexpart.lower()
    if len(text) == 4 and text.startswith("#"):
        hexpart = text[1:]
        if all(c in "0123456789abcdefABCDEF" for c in hexpart):
            return "#" + "".join(ch * 2 for ch in hexpart.lower())
    return "#111111"


def _width(raw: Any) -> float:
    try:
        num = float(raw)
    except (TypeError, ValueError):
        num = 2.0
    return max(MIN_WIDTH, min(MAX_WIDTH, num))


def _ratio(raw: Any) -> str:
    text = str(raw or "").strip()
    return text if text in SKETCH_RATIOS else "1:1"


def _resolution(raw: Any) -> str:
    text = str(raw or "").strip().upper()
    if text in {"720", "720P"}:
        return "720P"
    return text if text in SKETCH_RESOLUTIONS else "1K"


def export_size(ratio: Any, resolution: Any) -> tuple[int, int]:
    """Keep 画幅; named resolution is the short edge (16:9 720P → 1280×720)."""
    parsed = _ratio(ratio)
    parts = parsed.split(":")
    rw, rh = int(parts[0]), int(parts[1])
    short = SKETCH_SHORT_EDGE[_resolution(resolution)]
    if rw == rh:
        return short, short
    if rw > rh:
        return int(round(short * rw / rh)), short
    return short, int(round(short * rh / rw))


def _bg(raw: Any) -> str:
    text = str(raw or "").strip()
    if text.lower() in {"transparent", "none"}:
        return "#ffffff"
    return _color(text) if text else "#ffffff"


def _stroke(points: list[tuple[float, float]], color: str, width: float) -> dict[str, Any]:
    return {
        "tool": "pen",
        "color": color,
        "width": width,
        "points": [[x, y] for x, y in points],
    }


def _ellipse_points(cx: float, cy: float, rx: float, ry: float) -> list[tuple[float, float]]:
    rx = max(0.001, min(1.0, abs(rx)))
    ry = max(0.001, min(1.0, abs(ry)))
    pts: list[tuple[float, float]] = []
    for i in range(ELLIPSE_SEGS + 1):
        ang = (i / ELLIPSE_SEGS) * math.tau
        pts.append((_clamp01(cx + math.cos(ang) * rx), _clamp01(cy + math.sin(ang) * ry)))
    return pts


def _compile_op(item: dict[str, Any]) -> dict[str, Any]:
    op = str(item.get("op") or "").strip().lower()
    if op not in OPS:
        raise ValueError(f"sketchDsl 未知 op: {op or '(空)'}，须为 path/line/rect/ellipse")
    color = _color(item.get("color"))
    width = _stroke_width(item)
    if op == "path":
        raw_pts = item.get("points")
        if not isinstance(raw_pts, list) or len(raw_pts) < 2:
            raise ValueError("sketchDsl path 至少需要 2 个点")
        pts = [_pair(p) for p in raw_pts]
        clean = [p for p in pts if p is not None]
        if len(clean) < 2:
            raise ValueError("sketchDsl path 点不合法")
        return _stroke(clean, color, width)
    if op == "line":
        a = _pair(item.get("from"))
        b = _pair(item.get("to"))
        if a is None or b is None:
            raise ValueError("sketchDsl line 需要 from/to")
        return _stroke([a, b], color, width)
    if op == "rect":
        at, size = _rect_at_size(item)
        if at is None or size is None:
            raise ValueError(
                "sketchDsl rect 需要 at 与 size："
                "at 为 [x,y] 或 {x,y}，size 为 [w,h] 或 {w,h}/{width,height}，"
                "也可平铺 x,y,w,h"
            )
        x, y = at
        w, h = size
        return _stroke(
            [(x, y), (x + w, y), (x + w, y + h), (x, y + h), (x, y)],
            color,
            width,
        )
    at = _at_point(item)
    if at is None:
        raise ValueError("sketchDsl ellipse 需要 at")
    rx_raw = item.get("rx")
    ry_raw = item.get("ry")
    if rx_raw is None or ry_raw is None:
        raise ValueError("sketchDsl ellipse 需要 rx/ry")
    try:
        rx = float(rx_raw)
        ry = float(ry_raw)
    except (TypeError, ValueError) as exc:
        raise ValueError("sketchDsl ellipse 需要 rx/ry") from exc
    return _stroke(_ellipse_points(at[0], at[1], rx, ry), color, width)


def compile_sketch_dsl(raw: Any) -> dict[str, Any]:
    if raw is None or raw == "":
        data: dict[str, Any] = {}
    elif isinstance(raw, dict):
        data = dict(raw)
    else:
        raise ValueError("sketchDsl 必须是对象")
    strokes_raw = data.get("strokes")
    if strokes_raw is None:
        strokes_raw = []
    if not isinstance(strokes_raw, list):
        raise ValueError("sketchDsl.strokes 必须是数组")
    compiled: list[dict[str, Any]] = []
    for i, item in enumerate(strokes_raw):
        if not isinstance(item, dict):
            raise ValueError(f"sketchDsl.strokes[{i}] 必须是对象")
        compiled.append(_compile_op(item))
    return {
        "ratio": _ratio(data.get("ratio")),
        "background": _bg(data.get("background")),
        "strokes": compiled,
        "promptText": SKETCH_REF_PROMPT,
    }


def _stroke_layers(data: dict[str, Any]) -> list[list[dict[str, Any]]]:
    layers: list[list[dict[str, Any]]] = []
    for key in ("dslStrokes", "strokes"):
        raw = data.get(key)
        if not isinstance(raw, list):
            continue
        layer = [item for item in raw if isinstance(item, dict)]
        if layer:
            layers.append(layer)
    dsl = data.get("sketchDsl")
    if not layers and isinstance(dsl, dict):
        compiled = compile_sketch_dsl(dsl)
        strokes = compiled.get("strokes")
        if isinstance(strokes, list) and strokes:
            layers.append([s for s in strokes if isinstance(s, dict)])
    return layers


def _hex_rgb(raw: str) -> tuple[int, int, int]:
    text = _color(raw)
    return int(text[1:3], 16), int(text[3:5], 16), int(text[5:7], 16)


def rasterize_sketch_png(
    dest: Any,
    data: dict[str, Any],
    *,
    ratio: Any = None,
    resolution: Any = None,
    background: Any = None,
    alpha: bool = False,
) -> tuple[int, int]:
    """Paint DSL + hand strokes onto dest PNG. Returns (width, height)."""
    from PIL import Image, ImageDraw

    dest_path = Path(dest)
    w, h = export_size(ratio if ratio is not None else data.get("ratio"), resolution if resolution is not None else data.get("resolution"))
    bg = _bg(background if background is not None else data.get("background"))
    use_alpha = bool(alpha if alpha is not None else data.get("alpha"))
    if use_alpha:
        canvas = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    else:
        rgb = _hex_rgb(bg)
        canvas = Image.new("RGBA", (w, h), (*rgb, 255))
    draw = ImageDraw.Draw(canvas)
    scale = min(w, h) / 1024.0
    for layer in _stroke_layers(data):
        for stroke in layer:
            pts_raw = stroke.get("points")
            if not isinstance(pts_raw, list) or len(pts_raw) < 1:
                continue
            pts: list[tuple[float, float]] = []
            for item in pts_raw:
                pair = _pair(item)
                if pair:
                    pts.append((pair[0] * w, pair[1] * h))
            if not pts:
                continue
            width = max(0.5, _width(stroke.get("width")) * max(scale, 0.25))
            eraser = str(stroke.get("tool") or "") == "eraser"
            if eraser:
                color = (0, 0, 0, 0) if use_alpha else (*_hex_rgb(bg), 255)
            else:
                color = (*_hex_rgb(str(stroke.get("color") or "")), 255)
            if len(pts) == 1:
                pts = [pts[0], (pts[0][0] + 0.01, pts[0][1])]
            draw.line(pts, fill=color, width=max(1, int(round(width))), joint="curve")
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    if use_alpha:
        canvas.save(dest_path, "PNG")
    else:
        canvas.convert("RGB").save(dest_path, "PNG")
    return w, h

