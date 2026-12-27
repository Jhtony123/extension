"""Compile image-annotate DSL (normalized 0..1, origin top-left)."""
from __future__ import annotations

from typing import Any

from pathlib import Path

OPS = frozenset({"path", "line", "rect", "ellipse", "text"})
MIN_WIDTH = 0.5
MAX_WIDTH = 48.0
MIN_FONT = 10.0
MAX_FONT = 64.0
MAX_MARKS = 32
MAX_TEXT = 120
BASE_EDGE = 1024.0

ANNOTATE_REF_PROMPT = (
    "图1 上的圈选与文字是局部修改指示：只改标注区域，"
    "其余构图、身份、服装与背景保持不变。"
)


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


def _font_size(item: dict[str, Any]) -> float:
    raw = item.get("fontSize")
    if raw is None:
        raw = item.get("size")
        if isinstance(raw, (list, tuple, dict)):
            raw = None
    return _font(raw)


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
    return "#f43f5e"


def _width(raw: Any, default: float = 8.0) -> float:
    try:
        num = float(raw)
    except (TypeError, ValueError):
        num = default
    return max(MIN_WIDTH, min(MAX_WIDTH, num))


def _font(raw: Any) -> float:
    try:
        num = float(raw)
    except (TypeError, ValueError):
        num = 18.0
    return max(MIN_FONT, min(MAX_FONT, num))


def _text(raw: Any) -> str:
    return str(raw or "").replace("\r", "").strip()[:MAX_TEXT]


def _note(raw: Any) -> str:
    return str(raw or "").replace("\r", "").strip()[:500]


def _compile_mark(item: dict[str, Any], index: int) -> dict[str, Any]:
    op = str(item.get("op") or "").strip().lower()
    if op not in OPS:
        raise ValueError(f"annotateDsl 未知 op: {op or '(空)'}，须为 path/line/rect/ellipse/text")
    color = _color(item.get("color"))
    width = _stroke_width(item)
    mark_id = str(item.get("id") or "").strip() or f"m{index + 1}"
    if op == "path":
        raw_pts = item.get("points")
        if not isinstance(raw_pts, list) or len(raw_pts) < 2:
            raise ValueError("annotateDsl path 至少需要 2 个点")
        pts = [_pair(p) for p in raw_pts]
        clean = [list(p) for p in pts if p is not None]
        if len(clean) < 2:
            raise ValueError("annotateDsl path 点不合法")
        return {"id": mark_id, "op": "path", "points": clean, "color": color, "width": width}
    if op == "line":
        a = _pair(item.get("from"))
        b = _pair(item.get("to"))
        if a is None or b is None:
            raise ValueError("annotateDsl line 需要 from/to")
        return {
            "id": mark_id,
            "op": "line",
            "from": [a[0], a[1]],
            "to": [b[0], b[1]],
            "color": color,
            "width": width,
        }
    if op == "rect":
        at, size = _rect_at_size(item)
        if at is None or size is None:
            raise ValueError(
                "annotateDsl rect 需要 at 与 size："
                "at 为 [x,y] 或 {x,y}，size 为 [w,h] 或 {w,h}/{width,height}，"
                "也可平铺 x,y,w,h"
            )
        w, h = size
        mark: dict[str, Any] = {
            "id": mark_id,
            "op": "rect",
            "at": [at[0], at[1]],
            "size": [max(0.0, min(1.0, w)), max(0.0, min(1.0, h))],
            "color": color,
            "width": width,
        }
        caption = _text(item.get("text"))
        if caption:
            mark["text"] = caption
        return mark
    if op == "ellipse":
        at = _at_point(item)
        if at is None:
            raise ValueError("annotateDsl ellipse 需要 at")
        rx_raw = item.get("rx")
        ry_raw = item.get("ry")
        if rx_raw is None or ry_raw is None:
            raise ValueError("annotateDsl ellipse 需要 rx/ry")
        try:
            rx = abs(float(rx_raw))
            ry = abs(float(ry_raw))
        except (TypeError, ValueError) as exc:
            raise ValueError("annotateDsl ellipse 需要 rx/ry") from exc
        if rx <= 0 or ry <= 0:
            raise ValueError("annotateDsl ellipse 需要 rx/ry")
        return {
            "id": mark_id,
            "op": "ellipse",
            "at": [at[0], at[1]],
            "rx": min(1.0, rx),
            "ry": min(1.0, ry),
            "color": color,
            "width": width,
        }
    at = _at_point(item)
    text = _text(item.get("text"))
    if at is None or not text:
        raise ValueError("annotateDsl text 需要 at/text")
    return {
        "id": mark_id,
        "op": "text",
        "at": [at[0], at[1]],
        "text": text,
        "color": color,
        "fontSize": _font_size(item),
    }


def compile_annotate_dsl(raw: Any) -> dict[str, Any]:
    if raw is None or raw == "":
        data: dict[str, Any] = {}
    elif isinstance(raw, dict):
        data = dict(raw)
    else:
        raise ValueError("annotateDsl 必须是对象")
    marks_raw = data.get("marks")
    if marks_raw is None:
        marks_raw = []
    if not isinstance(marks_raw, list):
        raise ValueError("annotateDsl.marks 必须是数组")
    if len(marks_raw) > MAX_MARKS:
        raise ValueError(f"annotateDsl.marks 最多 {MAX_MARKS} 条")
    marks: list[dict[str, Any]] = []
    for i, item in enumerate(marks_raw):
        if not isinstance(item, dict):
            raise ValueError(f"annotateDsl.marks[{i}] 必须是对象")
        marks.append(_compile_mark(item, i))
    out: dict[str, Any] = {"marks": marks}
    note = _note(data.get("note"))
    if note:
        out["note"] = note
    return out


def flag(raw: Any, default: bool) -> bool:
    if raw is None or raw == "":
        return default
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, (int, float)):
        return bool(raw)
    return str(raw).strip().lower() not in {"0", "false", "no", "off"}


def intent_flags(
    raw: Any,
    *,
    apply_default: bool = True,
    redraw_default: bool = True,
    run_default: bool = True,
) -> tuple[bool, bool, bool]:
    data = raw if isinstance(raw, dict) else {}
    apply = flag(data.get("apply"), apply_default)
    redraw = flag(data.get("redraw"), redraw_default)
    run = flag(data.get("run"), run_default)
    if not apply:
        redraw = False
        run = False
    elif not redraw:
        run = False
    return apply, redraw, run


def burned_dsl(raw: Any) -> dict[str, Any]:
    note = ""
    if isinstance(raw, dict):
        note = _note(raw.get("note"))
    out: dict[str, Any] = {"marks": []}
    if note:
        out["note"] = note
    return out


def _rgb(color: str) -> tuple[int, int, int]:
    text = _color(color)
    return int(text[1:3], 16), int(text[3:5], 16), int(text[5:7], 16)


def _stroke_px(width: float, min_edge: int) -> int:
    return max(1, int(round((float(width) / BASE_EDGE) * min_edge)))


def _font_px(size: float, min_edge: int) -> int:
    return max(10, int(round((float(size) / BASE_EDGE) * min_edge)))


def rasterize_marks(src: Any, dest: Any, dsl: dict[str, Any]) -> None:
    """Burn compiled annotateDsl marks onto a still image (PNG dest)."""
    from PIL import Image, ImageDraw, ImageFont

    src_path = Path(src)
    dest_path = Path(dest)
    compiled = compile_annotate_dsl(dsl)
    with Image.open(src_path) as im:
        canvas = im.convert("RGBA")
    w, h = canvas.size
    if w < 1 or h < 1:
        raise ValueError("annotateDsl 源图无效")
    min_edge = min(w, h)
    draw = ImageDraw.Draw(canvas)
    for mark in compiled["marks"]:
        op = mark["op"]
        rgb = _rgb(str(mark.get("color") or ""))
        color = (*rgb, 255)
        if op == "path":
            # Flat [x, y, x, y, ...]. Pillow's Coords union rejects list[tuple[float, float]].
            pts = [
                coord
                for p in mark["points"]
                for coord in (float(p[0]) * w, float(p[1]) * h)
            ]
            if len(pts) >= 4:
                draw.line(pts, fill=color, width=_stroke_px(mark["width"], min_edge))
            continue
        if op == "line":
            a = mark["from"]
            b = mark["to"]
            draw.line(
                [
                    float(a[0]) * w,
                    float(a[1]) * h,
                    float(b[0]) * w,
                    float(b[1]) * h,
                ],
                fill=color,
                width=_stroke_px(mark["width"], min_edge),
            )
            continue
        if op == "rect":
            x, y = mark["at"]
            rw, rh = mark["size"]
            box = [
                float(x) * w,
                float(y) * h,
                (float(x) + float(rw)) * w,
                (float(y) + float(rh)) * h,
            ]
            draw.rectangle(box, outline=color, width=_stroke_px(mark["width"], min_edge))
            caption = str(mark.get("text") or "").strip()
            if caption:
                fy = max(_font_px(18, min_edge), float(y) * h - 4)
                draw.text((float(x) * w, fy), caption, fill=color, font=ImageFont.load_default())
            continue
        if op == "ellipse":
            cx, cy = mark["at"]
            rx = float(mark["rx"]) * w
            ry = float(mark["ry"]) * h
            box = [cx * w - rx, cy * h - ry, cx * w + rx, cy * h + ry]
            draw.ellipse(box, outline=color, width=_stroke_px(mark["width"], min_edge))
            continue
        tx, ty = mark["at"]
        draw.text(
            (float(tx) * w, float(ty) * h),
            str(mark.get("text") or ""),
            fill=color,
            font=ImageFont.load_default(),
        )
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.convert("RGB").save(dest_path, format="PNG")


def mark_count(raw: Any) -> int:
    if not isinstance(raw, dict):
        return 0
    marks = raw.get("marks")
    if not isinstance(marks, list):
        return 0
    return len(marks)
