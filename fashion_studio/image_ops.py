"""Pillow-based image operations for Fashion Studio phase-4 Job ops."""
from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from PIL import Image

_COMBINE_MAX = 12
# Finished stitch long edge. Uncapped fashion sources stitch to 10k–20k
# (100M+ pixels): LANCZOS + PNG encode takes tens of seconds, then the
# canvas main thread stalls decoding that bitmap.
_COMBINE_MAX_LONG_EDGE = 4096


@dataclass
class ImageOpFile:
    path: str
    mime: str
    width: int | None = None
    height: int | None = None
    role: str | None = None  # e.g. "start" | "end" | f"cell_{i}"


MIN_CROP_EDGE_PX = 32
DEFAULT_MIN_LONG_EDGE = 1024


class CropTooSmallError(ValueError):
    code = "crop_too_small"

    def __init__(self, message: str = "裁切区域太小") -> None:
        super().__init__(message)


def _validate_grid(rows: int, cols: int) -> None:
    if rows < 1 or cols < 1:
        raise ValueError("rows and cols must be positive")


def _ensure_out_dir(out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)


def _atomic_save(
    im: Image.Image,
    dest: Path,
    *,
    fmt: str = "PNG",
    compress_level: int | None = None,
) -> None:
    _ensure_out_dir(dest.parent)
    tmp = dest.with_suffix(dest.suffix + ".tmp")
    save_kw: dict[str, Any] = {}
    if fmt == "PNG" and compress_level is not None:
        save_kw["compress_level"] = compress_level
    im.save(tmp, format=fmt, **save_kw)
    tmp.replace(dest)


def _mime_for_path(path: Path) -> str:
    ext = path.suffix.lower()
    if ext in {".jpg", ".jpeg"}:
        return "image/jpeg"
    if ext == ".webp":
        return "image/webp"
    return "image/png"


def _open_rgb(path: Path) -> Image.Image:
    with Image.open(path) as im:
        return im.convert("RGB")


def _fit_long_edge_scale(width: int, height: int, max_edge: int) -> float:
    edge = max(width, height)
    if max_edge < 1 or edge <= max_edge:
        return 1.0
    return max_edge / edge


def _resize_exact(im: Image.Image, width: int, height: int) -> Image.Image:
    """Resize to exact pixels. Large downscales draft with BOX, then LANCZOS."""
    if im.size == (width, height):
        return im
    src = im
    sw, sh = src.size
    if sw >= width * 2 or sh >= height * 2:
        src = src.copy()
        src.thumbnail((max(width * 2, 1), max(height * 2, 1)), Image.Resampling.BOX)
    if src.size != (width, height):
        src = src.resize((width, height), Image.Resampling.LANCZOS)
    return src


def _resize_by_long_edge(im: Image.Image, long_edge: int) -> Image.Image:
    w, h = im.size
    edge = max(w, h)
    if edge <= long_edge:
        return im
    scale = long_edge / edge
    return im.resize(
        (max(1, round(w * scale)), max(1, round(h * scale))),
        Image.Resampling.LANCZOS,
    )


def _parse_aspect(raw: object) -> tuple[int, int] | None:
    text = str(raw or "").strip().replace("：", ":")
    if not text or text in ("custom", "auto"):
        return None
    parts = text.split(":")
    if len(parts) != 2:
        return None
    try:
        aw, ah = int(parts[0].strip()), int(parts[1].strip())
    except ValueError:
        return None
    if aw < 1 or ah < 1:
        return None
    return aw, ah


def target_size_from_aspect(
    src_w: int,
    src_h: int,
    aspect_w: int,
    aspect_h: int,
    edge: str,
) -> tuple[int, int]:
    """Map source pixels onto a named ratio via long/short-edge strategy."""
    src_long = max(1, src_w, src_h)
    src_short = max(1, min(src_w, src_h))
    out_long_r = max(aspect_w, aspect_h)
    out_short_r = max(1, min(aspect_w, aspect_h))
    landscape = aspect_w >= aspect_h
    mode = (edge or "long").strip().lower()
    if mode in ("short", "short_edge"):
        short = src_short
        long = max(1, round(short * out_long_r / out_short_r))
    else:
        long = src_long
        short = max(1, round(long * out_short_r / out_long_r))
    if landscape:
        return long, short
    return short, long


def _require_box(width: int | None, height: int | None) -> tuple[int, int]:
    if width is None or height is None or width < 1 or height < 1:
        raise ValueError("width and height must be positive for fit modes")
    return int(width), int(height)


def _resize_cover(im: Image.Image, tw: int, th: int) -> Image.Image:
    """Scale to cover box, center-crop to exact W×H (keep aspect)."""
    sw, sh = im.size
    scale = max(tw / sw, th / sh)
    nw, nh = max(1, round(sw * scale)), max(1, round(sh * scale))
    scaled = im.resize((nw, nh), Image.Resampling.LANCZOS)
    left = max(0, (nw - tw) // 2)
    top = max(0, (nh - th) // 2)
    return scaled.crop((left, top, left + tw, top + th))


def _resize_contain(im: Image.Image, tw: int, th: int) -> Image.Image:
    """Scale to fit inside box, pad to exact W×H (keep aspect)."""
    sw, sh = im.size
    scale = min(tw / sw, th / sh)
    nw, nh = max(1, round(sw * scale)), max(1, round(sh * scale))
    scaled = im.resize((nw, nh), Image.Resampling.LANCZOS)
    canvas = Image.new("RGB", (tw, th), (0, 0, 0))
    canvas.paste(scaled, ((tw - nw) // 2, (th - nh) // 2))
    return canvas


def _resize_inside(im: Image.Image, tw: int, th: int) -> Image.Image:
    """Scale down to fit inside box; no pad; output may be smaller than W×H."""
    sw, sh = im.size
    if sw <= tw and sh <= th:
        return im
    scale = min(tw / sw, th / sh)
    return im.resize(
        (max(1, round(sw * scale)), max(1, round(sh * scale))),
        Image.Resampling.LANCZOS,
    )


def _resize_fill(im: Image.Image, tw: int, th: int) -> Image.Image:
    """Stretch to exact W×H (may distort)."""
    return im.resize((tw, th), Image.Resampling.LANCZOS)


def _file_result(path: Path, *, role: str | None = None) -> ImageOpFile:
    with Image.open(path) as im:
        w, h = im.size
    return ImageOpFile(
        path=str(path),
        mime=_mime_for_path(path),
        width=w,
        height=h,
        role=role,
    )


def image_resize(
    src: Path,
    out_dir: Path,
    *,
    width: int | None,
    height: int | None,
    fit: str,
    long_edge: int | None = None,
    aspect: object | None = None,
    edge: str | None = None,
) -> ImageOpFile:
    """Resize with sharp-like fit: cover | contain | inside | fill.

    Ratio mode: ``aspect`` (e.g. ``16:9``) + ``edge`` (long|short) sizes the
    box from the source photo, then fit fills that box.
    Legacy: when only ``long_edge`` is set (no box), scale by long edge.
    """
    im = _open_rgb(src)
    mode = (fit or "cover").strip().lower()
    parsed = _parse_aspect(aspect)

    if parsed is not None:
        tw, th = target_size_from_aspect(
            im.size[0], im.size[1], parsed[0], parsed[1], edge or "long"
        )
    elif (width is None or height is None) and long_edge is not None and long_edge > 0:
        im = _resize_by_long_edge(im, int(long_edge))
        dest = out_dir / f"{src.stem}_resize.png"
        _atomic_save(im, dest)
        return _file_result(dest)
    else:
        tw, th = _require_box(width, height)

    if mode == "cover":
        im = _resize_cover(im, tw, th)
    elif mode == "contain":
        im = _resize_contain(im, tw, th)
    elif mode == "inside":
        im = _resize_inside(im, tw, th)
    elif mode == "fill":
        im = _resize_fill(im, tw, th)
    else:
        raise ValueError(f"unsupported fit: {fit}")

    dest = out_dir / f"{src.stem}_resize.png"
    _atomic_save(im, dest)
    return _file_result(dest)


def image_combine(
    srcs: list[Path],
    out_dir: Path,
    *,
    direction: Literal["horizontal", "vertical"],
) -> ImageOpFile:
    """Flush stitch like T8: scale to shared edge, then paste with no cell gaps.

    horizontal — unify height to max(H), keep aspect, place left→right flush.
    vertical   — unify width to max(W), keep aspect, place top→bottom flush.
    """
    if len(srcs) < 2:
        raise ValueError("at least two source images required")
    if len(srcs) > _COMBINE_MAX:
        raise ValueError("budget_exceeded")

    images = [_open_rgb(p) for p in srcs]
    if direction == "horizontal":
        target_h = max(im.height for im in images)
        est_w = sum(
            max(1, round(im.width * target_h / max(1, im.height))) for im in images
        )
        scale = _fit_long_edge_scale(est_w, target_h, _COMBINE_MAX_LONG_EDGE)
        if scale < 1:
            target_h = max(1, round(target_h * scale))
        scaled: list[Image.Image] = []
        for im in images:
            w = max(1, round(im.width * target_h / max(1, im.height)))
            scaled.append(_resize_exact(im, w, target_h))
        total_w = sum(im.width for im in scaled)
        canvas = Image.new("RGB", (total_w, target_h), (0, 0, 0))
        x = 0
        for im in scaled:
            canvas.paste(im, (x, 0))
            x += im.width
    else:
        target_w = max(im.width for im in images)
        est_h = sum(
            max(1, round(im.height * target_w / max(1, im.width))) for im in images
        )
        scale = _fit_long_edge_scale(target_w, est_h, _COMBINE_MAX_LONG_EDGE)
        if scale < 1:
            target_w = max(1, round(target_w * scale))
        scaled = []
        for im in images:
            h = max(1, round(im.height * target_w / max(1, im.width)))
            scaled.append(_resize_exact(im, target_w, h))
        total_h = sum(im.height for im in scaled)
        canvas = Image.new("RGB", (target_w, total_h), (0, 0, 0))
        y = 0
        for im in scaled:
            canvas.paste(im, (0, y))
            y += im.height

    dest = out_dir / "combine.png"
    # compress_level=1: pixel-identical to default PNG, much faster on large canvases.
    _atomic_save(canvas, dest, compress_level=1)
    return _file_result(dest)


def _parse_unit_splits(raw: object, expected: int) -> list[float] | None:
    """Interior cut fractions in (0, 1), strictly increasing. None → even split."""
    if raw in (None, "", []):
        return None
    if expected <= 0:
        return None
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return None
        if text.startswith("["):
            import json

            raw = json.loads(text)
        else:
            raw = [p for p in text.split(",") if p.strip()]
    if not isinstance(raw, (list, tuple)):
        raise ValueError("h_splits/v_splits must be a list of fractions")
    if len(raw) != expected:
        raise ValueError(f"expected {expected} splits, got {len(raw)}")
    vals = [float(x) for x in raw]
    prev = 0.0
    for v in vals:
        if not (prev < v < 1.0):
            raise ValueError("splits must be strictly increasing in (0, 1)")
        prev = v
    return vals


def _axis_edges(size: int, count: int, splits: list[float] | None) -> list[int]:
    if count < 1:
        raise ValueError("count must be positive")
    if not splits:
        cell = size // count
        return [i * cell for i in range(count)] + [size]
    edges = [0]
    for frac in splits:
        edges.append(int(round(frac * size)))
    edges.append(size)
    edges[0] = 0
    edges[-1] = size
    for i in range(1, len(edges)):
        if edges[i] <= edges[i - 1]:
            edges[i] = min(size, edges[i - 1] + 1)
    for i in range(len(edges) - 2, -1, -1):
        if edges[i] >= edges[i + 1]:
            edges[i] = max(0, edges[i + 1] - 1)
    edges[0] = 0
    edges[-1] = size
    return edges


def _grid_cells(
    src: Path,
    out_dir: Path,
    *,
    rows: int,
    cols: int,
    prefix: str,
    h_splits: list[float] | None = None,
    v_splits: list[float] | None = None,
) -> list[ImageOpFile]:
    _validate_grid(rows, cols)
    im = _open_rgb(src)
    ys = _axis_edges(im.height, rows, h_splits)
    xs = _axis_edges(im.width, cols, v_splits)
    results: list[ImageOpFile] = []
    idx = 0
    for row in range(rows):
        for col in range(cols):
            left, right = xs[col], xs[col + 1]
            upper, lower = ys[row], ys[row + 1]
            cell = im.crop((left, upper, right, lower))
            role = f"cell_{idx}"
            dest = out_dir / f"{prefix}_{role}.png"
            _atomic_save(cell, dest)
            results.append(_file_result(dest, role=role))
            idx += 1
    return results


def image_grid_crop(
    src: Path,
    out_dir: Path,
    *,
    rows: int,
    cols: int,
    h_splits: object = None,
    v_splits: object = None,
) -> list[ImageOpFile]:
    h = _parse_unit_splits(h_splits, rows - 1)
    v = _parse_unit_splits(v_splits, cols - 1)
    return _grid_cells(
        src, out_dir, rows=rows, cols=cols, prefix="crop", h_splits=h, v_splits=v
    )


def normalize_region_box(
    src_w: int,
    src_h: int,
    x: float,
    y: float,
    w: float,
    h: float,
) -> dict[str, Any]:
    """Clamp a normalized box to the image; map to inclusive-exclusive pixel box."""
    nx = max(0.0, min(1.0, float(x)))
    ny = max(0.0, min(1.0, float(y)))
    nw = max(0.0, min(1.0 - nx, float(w)))
    nh = max(0.0, min(1.0 - ny, float(h)))
    sw = max(1, int(src_w))
    sh = max(1, int(src_h))
    left = int(round(nx * sw))
    top = int(round(ny * sh))
    right = int(round((nx + nw) * sw))
    bottom = int(round((ny + nh) * sh))
    left = max(0, min(sw - 1, left))
    top = max(0, min(sh - 1, top))
    right = max(left + 1, min(sw, right))
    bottom = max(top + 1, min(sh, bottom))
    pw = right - left
    ph = bottom - top
    if min(pw, ph) < MIN_CROP_EDGE_PX:
        raise CropTooSmallError("crop_too_small")
    return {
        "x": nx,
        "y": ny,
        "w": nw,
        "h": nh,
        "left": left,
        "top": top,
        "right": right,
        "bottom": bottom,
        "pixel_w": pw,
        "pixel_h": ph,
    }


def image_region_crop(
    src: Path,
    out_dir: Path,
    *,
    x: float,
    y: float,
    w: float,
    h: float,
    min_long_edge: int | None = DEFAULT_MIN_LONG_EDGE,
) -> tuple[ImageOpFile, dict[str, Any]]:
    """Crop a normalized region, then Lanczos-upscale if the long edge is short."""
    im = _open_rgb(src)
    sw, sh = im.size
    crop = normalize_region_box(sw, sh, x, y, w, h)
    cropped = im.crop((crop["left"], crop["top"], crop["right"], crop["bottom"]))
    pw = int(crop["pixel_w"])
    ph = int(crop["pixel_h"])
    want = DEFAULT_MIN_LONG_EDGE if min_long_edge is None else int(min_long_edge)
    long_edge = max(pw, ph)
    if want > 0 and long_edge < want:
        scale = want / long_edge
        cropped = cropped.resize(
            (max(1, round(pw * scale)), max(1, round(ph * scale))),
            Image.Resampling.LANCZOS,
        )
    _ensure_out_dir(out_dir)
    dest = Path(out_dir) / f"{src.stem}_crop_{uuid.uuid4().hex[:8]}.png"
    _atomic_save(cropped, dest)
    return _file_result(dest, role="crop"), crop


def image_grid_split(src: Path, out_dir: Path, *, rows: int, cols: int) -> list[ImageOpFile]:
    return _grid_cells(src, out_dir, rows=rows, cols=cols, prefix="split")


def _parse_bg_rgb(background: str | tuple[int, int, int] | None) -> tuple[int, int, int]:
    if isinstance(background, tuple) and len(background) == 3:
        return (
            max(0, min(255, int(background[0]))),
            max(0, min(255, int(background[1]))),
            max(0, min(255, int(background[2]))),
        )
    raw = str(background or "").strip()
    if raw.startswith("#") and len(raw) == 7:
        try:
            return (int(raw[1:3], 16), int(raw[3:5], 16), int(raw[5:7], 16))
        except ValueError:
            pass
    if raw.startswith("#") and len(raw) == 4:
        try:
            return (
                int(raw[1] * 2, 16),
                int(raw[2] * 2, 16),
                int(raw[3] * 2, 16),
            )
        except ValueError:
            pass
    return (0, 0, 0)


def image_grid_compose(
    srcs: Sequence[Path | None],
    out_dir: Path,
    *,
    rows: int,
    cols: int,
    width: int | None = None,
    height: int | None = None,
    gap: int = 0,
    background: str | tuple[int, int, int] | None = None,
) -> ImageOpFile:
    """Compose a grid.

    Legacy: all ``srcs`` are Paths, ``width``/``height`` omitted → cell size =
    max input dims (existing tests).

    Canvas mode (grid editor): pass ``width``/``height`` and/or ``None`` cells;
    empty cells keep ``background``.
    """
    _validate_grid(rows, cols)
    expected = rows * cols
    if len(srcs) != expected:
        raise ValueError(f"expected {expected} cells, got {len(srcs)}")

    gap_i = max(0, int(gap or 0))
    bg = _parse_bg_rgb(background)
    use_canvas = width is not None or height is not None or any(p is None for p in srcs)

    if not use_canvas:
        paths = [p for p in srcs if p is not None]
        if len(paths) != expected:
            raise ValueError(f"expected {expected} images, got {len(paths)}")
        images = [_open_rgb(p) for p in paths]
        cell_w = max(im.width for im in images)
        cell_h = max(im.height for im in images)
        canvas = Image.new("RGB", (cell_w * cols, cell_h * rows), bg)
        for idx, im in enumerate(images):
            row = idx // cols
            col = idx % cols
            x = col * cell_w + (cell_w - im.width) // 2
            y = row * cell_h + (cell_h - im.height) // 2
            canvas.paste(im, (x, y))
        dest = out_dir / "grid_compose.png"
        _atomic_save(canvas, dest)
        return _file_result(dest)

    out_w = int(width) if width is not None else 1200
    out_h = int(height) if height is not None else 1200
    if out_w < 1 or out_h < 1:
        raise ValueError("width and height must be positive")

    total_gap_w = gap_i * max(0, cols - 1)
    total_gap_h = gap_i * max(0, rows - 1)
    cell_w = max(1, (out_w - total_gap_w) // cols)
    cell_h = max(1, (out_h - total_gap_h) // rows)
    canvas = Image.new("RGB", (out_w, out_h), bg)

    for idx, path in enumerate(srcs):
        row = idx // cols
        col = idx % cols
        cell_x = col * (cell_w + gap_i)
        cell_y = row * (cell_h + gap_i)
        if path is None:
            continue
        im = _open_rgb(path)
        # contain into cell, keep transparency-free paste on bg
        scale = min(cell_w / max(1, im.width), cell_h / max(1, im.height))
        nw = max(1, round(im.width * scale))
        nh = max(1, round(im.height * scale))
        scaled = im.resize((nw, nh), Image.Resampling.LANCZOS)
        px = cell_x + (cell_w - nw) // 2
        py = cell_y + (cell_h - nh) // 2
        canvas.paste(scaled, (px, py))

    dest = out_dir / "grid_compose.png"
    _atomic_save(canvas, dest)
    return _file_result(dest)
