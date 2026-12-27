"""Phase-4 image/video Job op dispatch for Fashion Studio."""
from __future__ import annotations

import mimetypes
import shutil
import uuid
from pathlib import Path
from typing import Any, Callable

import image_ops
import video_ops
from extensions.paths import plugin_data_root, plugin_files_dir
from storage import get_asset

PLUGIN_NAME = "fashion_studio"

PHASE4_OPS = frozenset(
    {
        "probe_ffmpeg",
        "image_resize",
        "image_combine",
        "image_grid_crop",
        "image_grid_compose",
        "image_grid_split",
        "video_frame_pair",
        "video_edit_export",
        "video_edit_export_frame",
        "image_compare_export",
    }
)


def _ok(files: list[dict[str, Any]] | None = None, **extra: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "ok": True,
        "status": "success",
        "files": files or [],
    }
    payload.update(extra)
    return payload


def _fail(error_code: str, message: str = "", *, files: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {
        "ok": False,
        "status": "failed",
        "error_code": error_code,
        "files": files or [],
    }
    if message:
        out["message"] = message
    return out


_PHASE4_CANVAS_ID: Any = None


def _publish_flat_for_static(src: Path, canvas_id: Any = None) -> Path:
    """Copy tool output into the canvas folder with a unique name.

    Ops like ``image_grid_compose`` write a fixed basename (``grid_compose.png``)
    into the generate dir. Returning that path as-is made concurrent / sequential
    node runs overwrite each other and ``insert_asset`` collapse to one row.
    """
    from library_paths import resolve_generate_dir

    root = resolve_generate_dir(canvas_id if canvas_id is not None else _PHASE4_CANVAS_ID)
    root.mkdir(parents=True, exist_ok=True)
    root_r = root.resolve()
    try:
        src_r = src.resolve()
    except OSError:
        src_r = src
    if not src_r.is_file():
        raise FileNotFoundError(f"output missing: {src}")
    dest_name = src_r.name
    if src_r.parent == root_r and dest_name.startswith("p4_"):
        return src_r
    dest = root / f"p4_{uuid.uuid4().hex[:10]}_{dest_name}"
    if dest.resolve() == src_r:
        return src_r
    shutil.copy2(src_r, dest)
    return dest.resolve()


def _phase4_files_payload(items: list[image_ops.ImageOpFile] | image_ops.ImageOpFile) -> list[dict[str, Any]]:
    if isinstance(items, image_ops.ImageOpFile):
        items = [items]
    out: list[dict[str, Any]] = []
    staged: set[Path] = set()
    for f in items:
        src = Path(f.path)
        try:
            parent = src.resolve().parent
        except OSError:
            parent = src.parent
        if parent.name.startswith(".p4_"):
            staged.add(parent)
        published = _publish_flat_for_static(src)
        entry: dict[str, Any] = {"path": str(published), "mime": f.mime}
        if f.width is not None:
            entry["width"] = f.width
        if f.height is not None:
            entry["height"] = f.height
        if f.role is not None:
            entry["role"] = f.role
        out.append(entry)
    for folder in staged:
        shutil.rmtree(folder, ignore_errors=True)
    return out


def _ensure_under_plugin_root(resolved: Path, root: Path) -> Path:
    """Reject paths that escape the fashion_studio plugin data directory."""
    root_r = root.resolve()
    try:
        resolved.resolve().relative_to(root_r)
    except ValueError as exc:
        raise ValueError("path outside plugin data directory") from exc
    return resolved.resolve()


def _resolve_local_media_path(raw: str | Path | None) -> Path:
    if raw is None or str(raw).strip() == "":
        raise ValueError("path is required")
    path = Path(str(raw).strip())
    root = plugin_data_root(PLUGIN_NAME)
    root_r = root.resolve()
    candidates: list[Path] = []
    if path.is_absolute():
        candidates.append(path)
    else:
        candidates.extend(
            [
                root / path,
                root / "uploads" / path.name,
                plugin_files_dir(PLUGIN_NAME) / path.name,
                root / "files" / path.name,
            ]
        )
    from library_paths import path_is_allowed

    for c in candidates:
        try:
            resolved = c.resolve()
        except OSError:
            continue
        if not resolved.is_file():
            continue
        if path_is_allowed(resolved):
            return resolved
        try:
            return _ensure_under_plugin_root(resolved, root_r)
        except ValueError:
            if path.is_absolute():
                return resolved
            continue
    raise ValueError(f"file not found: {raw}")


def _resolve_asset_id(asset_id: Any) -> Path:
    try:
        aid = int(asset_id)
    except (TypeError, ValueError) as exc:
        raise ValueError("asset_id invalid") from exc
    asset = get_asset(aid)
    if not asset:
        raise ValueError(f"asset not found: {aid}")
    from asset_link import resolve_fs_asset_path

    hit = resolve_fs_asset_path(asset)
    if hit is not None:
        return hit
    file_path = str(asset.get("origin_path") or asset.get("file_path") or "").strip()
    if not file_path:
        raise ValueError(f"asset has no file_path: {aid}")
    return _resolve_local_media_path(file_path)


def _collect_paths(params: dict[str, Any]) -> list[Path]:
    paths_raw = params.get("paths")
    if paths_raw is not None:
        if not isinstance(paths_raw, (list, tuple)) or not paths_raw:
            raise ValueError("paths must be a non-empty list")
        return [_resolve_local_media_path(p) for p in paths_raw]

    asset_ids = params.get("asset_ids")
    if asset_ids is not None:
        if not isinstance(asset_ids, (list, tuple)) or not asset_ids:
            raise ValueError("asset_ids must be a non-empty list")
        return [_resolve_asset_id(a) for a in asset_ids]

    if params.get("path") not in (None, ""):
        return [_resolve_local_media_path(params.get("path"))]

    if params.get("asset_id") not in (None, ""):
        return [_resolve_asset_id(params.get("asset_id"))]

    raise ValueError("path/paths or asset_id/asset_ids required")


def _out_dir(params: dict[str, Any]) -> Path:
    raw = params.get("out_dir")
    if raw not in (None, ""):
        d = Path(str(raw))
        d.mkdir(parents=True, exist_ok=True)
        return d
    from library_paths import resolve_generate_dir

    base = resolve_generate_dir(params.get("canvas_id") or _PHASE4_CANVAS_ID)
    # Per-job staging so two grid/combine nodes cannot race on combine.png /
    # grid_compose.png before publish copies them to unique p4_* names.
    d = base / f".p4_{uuid.uuid4().hex[:12]}"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _optional_int(params: dict[str, Any], key: str) -> int | None:
    val = params.get(key)
    if val in (None, ""):
        return None
    return int(val)


def _map_exc(exc: BaseException) -> dict[str, Any]:
    if isinstance(exc, video_ops.DependencyMissing):
        return _fail("dependency_missing", str(exc) or "dependency missing")
    if isinstance(exc, ValueError):
        msg = str(exc)
        if "budget_exceeded" in msg:
            return _fail("budget_exceeded", msg)
        return _fail("validation_error", msg)
    if isinstance(exc, FileNotFoundError):
        return _fail("validation_error", str(exc))
    return _fail("job_failed", str(exc) or type(exc).__name__)


def _image_compare_export(srcs: list[Path], out_dir: Path) -> image_ops.ImageOpFile:
    """Minimal compare export: horizontal stitch of two images, or copy left alone."""
    if not srcs:
        raise ValueError("at least one source image required")
    if len(srcs) >= 2:
        return image_ops.image_combine(srcs[:2], out_dir, direction="horizontal")
    src = srcs[0]
    dest = out_dir / f"{src.stem}_compare.png"
    out_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dest)
    mime = mimetypes.guess_type(dest.name)[0] or "image/png"
    try:
        from PIL import Image

        with Image.open(dest) as im:
            w, h = im.size
    except OSError:
        w = h = None
    return image_ops.ImageOpFile(path=str(dest), mime=mime, width=w, height=h, role="left")


def dispatch_phase4_op(
    op: str,
    params: dict[str, Any],
    *,
    progress: Callable[[int, str], None] | None = None,
) -> dict[str, Any]:
    """Dispatch a phase-4 Job op. Caller must ensure ``op`` is in PHASE4_OPS."""
    global _PHASE4_CANVAS_ID
    _PHASE4_CANVAS_ID = params.get("canvas_id")
    prog = progress or (lambda *_a, **_k: None)
    try:
        if op == "probe_ffmpeg":
            prog(50, "探测 ffmpeg…")
            available = bool(video_ops.probe_ffmpeg())
            prog(100, "完成")
            return _ok(files=[], available=available, message="ffmpeg available" if available else "ffmpeg missing")

        prog(20, f"执行 {op}…")
        out_dir = _out_dir(params)

        if op == "image_resize":
            srcs = _collect_paths(params)
            result = image_ops.image_resize(
                srcs[0],
                out_dir,
                width=_optional_int(params, "width"),
                height=_optional_int(params, "height"),
                fit=str(params.get("fit") or "cover"),
                long_edge=_optional_int(params, "long_edge"),
                aspect=params.get("aspect"),
                edge=str(params.get("edge") or "").strip() or None,
            )
            prog(100, "完成")
            return _ok(_phase4_files_payload(result))

        if op == "image_combine":
            srcs = _collect_paths(params)
            direction = str(params.get("direction") or "horizontal").strip().lower()
            # Accept common aliases from older UI / typos.
            if direction in ("v", "portrait", "column", "col"):
                direction = "vertical"
            if direction in ("h", "landscape", "row"):
                direction = "horizontal"
            if direction not in ("horizontal", "vertical"):
                raise ValueError("direction must be horizontal or vertical")
            result = image_ops.image_combine(srcs, out_dir, direction=direction)  # type: ignore[arg-type]
            prog(100, "完成")
            return _ok(_phase4_files_payload(result))

        if op == "image_grid_crop":
            srcs = _collect_paths(params)
            rows = int(params.get("rows") or 0)
            cols = int(params.get("cols") or 0)
            results = image_ops.image_grid_crop(
                srcs[0],
                out_dir,
                rows=rows,
                cols=cols,
                h_splits=params.get("h_splits"),
                v_splits=params.get("v_splits"),
            )
            prog(100, "完成")
            return _ok(_phase4_files_payload(results))

        if op == "image_grid_split":
            srcs = _collect_paths(params)
            rows = int(params.get("rows") or 0)
            cols = int(params.get("cols") or 0)
            results = image_ops.image_grid_split(srcs[0], out_dir, rows=rows, cols=cols)
            prog(100, "完成")
            return _ok(_phase4_files_payload(results))

        if op == "image_grid_compose":
            rows = int(params.get("rows") or 0)
            cols = int(params.get("cols") or 0)
            width = _optional_int(params, "width")
            height = _optional_int(params, "height")
            gap = int(params.get("gap") or 0)
            background = params.get("background")
            bg = str(background) if background not in (None, "") else None
            cells_raw = params.get("cells")
            if isinstance(cells_raw, list):
                expected = rows * cols
                if len(cells_raw) != expected:
                    raise ValueError(f"expected {expected} cells, got {len(cells_raw)}")
                cell_paths: list[Path | None] = []
                for cell in cells_raw:
                    if cell is None:
                        cell_paths.append(None)
                        continue
                    if isinstance(cell, (str, Path)):
                        cell_paths.append(_resolve_local_media_path(cell))
                        continue
                    if not isinstance(cell, dict):
                        raise ValueError("cells entries must be null, path, or object")
                    if cell.get("asset_id") not in (None, ""):
                        cell_paths.append(_resolve_asset_id(cell.get("asset_id")))
                    elif cell.get("path") not in (None, ""):
                        cell_paths.append(_resolve_local_media_path(cell.get("path")))
                    else:
                        cell_paths.append(None)
                if not any(p is not None for p in cell_paths):
                    raise ValueError("at least one cell image is required")
                result = image_ops.image_grid_compose(
                    cell_paths,
                    out_dir,
                    rows=rows,
                    cols=cols,
                    width=width,
                    height=height,
                    gap=gap,
                    background=bg,
                )
            else:
                srcs = _collect_paths(params)
                result = image_ops.image_grid_compose(
                    srcs,
                    out_dir,
                    rows=rows,
                    cols=cols,
                    width=width,
                    height=height,
                    gap=gap,
                    background=bg,
                )
            prog(100, "完成")
            return _ok(_phase4_files_payload(result))

        if op == "video_frame_pair":
            srcs = _collect_paths(params)
            start, end = video_ops.video_frame_pair(srcs[0], out_dir)
            prog(100, "完成")
            return _ok(_phase4_files_payload([start, end]))

        if op == "video_edit_export":
            srcs = _collect_paths(params)
            cut_raw = params.get("cut_ms") or params.get("cutMs") or []
            if not isinstance(cut_raw, (list, tuple)):
                raise ValueError("cut_ms must be a list")
            cut_ms = [int(x) for x in cut_raw]
            segs_raw = params.get("segments")
            if segs_raw is not None and not isinstance(segs_raw, list):
                raise ValueError("segments must be a list")
            crop = params.get("crop")
            if crop is not None and not isinstance(crop, dict):
                raise ValueError("crop must be an object")
            fps_raw = params.get("fps")
            fps = float(fps_raw) if fps_raw not in (None, "") else None
            extract = bool(params.get("extract_audio") or params.get("extractAudio"))
            include_audio = True
            if "include_audio" in params:
                include_audio = bool(params.get("include_audio"))
            elif "includeAudio" in params:
                include_audio = bool(params.get("includeAudio"))
            audio_only = bool(
                params.get("audio_only")
                if "audio_only" in params
                else params.get("audioOnly")
            )
            in_raw = params.get("in_ms")
            if in_raw in (None, ""):
                in_raw = params.get("inMs")
            in_ms = int(in_raw or 0)
            out_raw = params.get("out_ms")
            if out_raw in (None, ""):
                out_raw = params.get("outMs")
            out_ms = int(out_raw) if out_raw not in (None, "") else None
            results = video_ops.video_edit_export(
                srcs if len(srcs) > 1 else srcs[0],
                out_dir,
                in_ms=in_ms,
                out_ms=out_ms,
                cut_ms=cut_ms,
                segments=segs_raw if isinstance(segs_raw, list) else None,
                crop=crop if isinstance(crop, dict) else None,
                width=_optional_int(params, "width"),
                height=_optional_int(params, "height"),
                fps=fps,
                extract_audio=extract,
                include_audio=include_audio,
                audio_only=audio_only,
            )
            prog(100, "完成")
            return _ok(_phase4_files_payload(results))

        if op == "video_edit_export_frame":
            srcs = _collect_paths(params)
            crop = params.get("crop")
            if crop is not None and not isinstance(crop, dict):
                raise ValueError("crop must be an object")
            at_raw = params.get("at_ms")
            if at_raw in (None, ""):
                at_raw = params.get("atMs")
            at_ms = int(at_raw) if at_raw not in (None, "") else 0
            result = video_ops.video_edit_export_frame(
                srcs[0],
                out_dir,
                at_ms=at_ms,
                crop=crop if isinstance(crop, dict) else None,
            )
            prog(100, "完成")
            return _ok(_phase4_files_payload([result]))

        if op == "image_compare_export":
            srcs = _collect_paths(params)
            result = _image_compare_export(srcs, out_dir)
            prog(100, "完成")
            return _ok(_phase4_files_payload(result))

        return _fail("validation_error", f"unknown phase4 op: {op}")
    except Exception as exc:  # noqa: BLE001 — map to Job error_code
        prog(100, "失败")
        return _map_exc(exc)
    finally:
        _PHASE4_CANVAS_ID = None
