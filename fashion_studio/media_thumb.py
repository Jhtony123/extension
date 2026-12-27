"""Extract a JPEG poster thumbnail for video assets (fail soft)."""
from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from typing import Any

from ffmpeg_bin import resolve_ffmpeg

def _resolve_ffmpeg() -> str | None:
    return resolve_ffmpeg()


def jpeg_is_mostly_black(path: Path) -> bool:
    """True when a JPEG is a blank/near-black frame (typical clip opener)."""
    from agent.media.video_still import jpeg_is_mostly_black as impl

    return impl(path)


def poster_seek_seconds(duration_ms: int | None) -> tuple[float, ...]:
    """Seek points that skip a black opener; last resort is the thumbnail filter."""
    from agent.media.video_still import poster_seek_seconds as impl

    return impl(duration_ms)


def thumb_file_usable(rel: str | None) -> bool:
    """True when a stored thumbnail_path points at a non-empty, non-black JPEG."""
    raw = str(rel or "").strip()
    if not raw:
        return False
    dest: Path | None = None
    try:
        from library_paths import resolve_rel_under_roots

        dest = resolve_rel_under_roots(raw)
    except Exception:
        dest = None
    if dest is None:
        try:
            from asset_link import PLUGIN_NAME
            from extensions.paths import plugin_files_dir

            dest = plugin_files_dir(PLUGIN_NAME) / Path(raw).name
        except Exception:
            return False
    try:
        if not dest.is_file() or dest.stat().st_size <= 32:
            return False
        return not jpeg_is_mostly_black(dest)
    except Exception:
        return False


def _save_rgb_jpeg(
    src_img: Path, dest: Path, *, max_edge: int, reject_black: bool = True
) -> bool:
    try:
        from PIL import Image

        dest.parent.mkdir(parents=True, exist_ok=True)
        box = (max(32, max_edge), max(32, max_edge))
        with Image.open(src_img) as im:
            # JPEG draft() downsamples while reading — critical on LAN NAS 4–8K.
            try:
                im.draft("RGB", box)
            except Exception:
                pass
            rgb = im.convert("RGB")
            rgb.thumbnail(box)
            rgb.save(dest, "JPEG", quality=80)
        if not dest.is_file() or dest.stat().st_size <= 32:
            return False
        if reject_black and jpeg_is_mostly_black(dest):
            return False
        return True
    except Exception:
        return False


IMAGE_THUMB_MAX_EDGE = 512
_THUMB_GATE = threading.Semaphore(2)


def image_thumb_usable(rel: str | None) -> bool:
    """Still-image thumbs may be dark studio shots; do not reject near-black JPEGs."""
    raw = str(rel or "").strip()
    if not raw:
        return False
    dest: Path | None = None
    try:
        from library_paths import resolve_rel_under_roots

        dest = resolve_rel_under_roots(raw)
    except Exception:
        dest = None
    if dest is None:
        try:
            from asset_link import PLUGIN_NAME
            from extensions.paths import plugin_files_dir

            dest = plugin_files_dir(PLUGIN_NAME) / Path(raw).name
        except Exception:
            return False
    try:
        return dest.is_file() and dest.stat().st_size > 32
    except OSError:
        return False


def ensure_image_thumb(asset: dict[str, Any]) -> str | None:
    """Create/return a JPEG preview under ``_thumbs/`` for a still image."""
    kind = str(asset.get("media_kind") or "").strip().lower()
    if kind and kind not in ("image", ""):
        return None
    existing = str(asset.get("thumbnail_path") or "").strip()
    if image_thumb_usable(existing):
        return existing
    from asset_link import resolve_fs_asset_path
    from library_paths import video_thumb_dest
    from storage import get_asset, update_asset

    try:
        aid = int(asset.get("id") or 0)
    except (TypeError, ValueError):
        return None
    if aid <= 0:
        return None
    with _THUMB_GATE:
        fresh = get_asset(aid) or asset
        existing = str(fresh.get("thumbnail_path") or existing).strip()
        if image_thumb_usable(existing):
            return existing
        local = resolve_fs_asset_path(fresh)
        if local is None or not local.is_file():
            return None
        filename = str(fresh.get("filename") or local.stem)
        stem = Path(filename).stem or f"asset_{aid}"
        rel, dest = video_thumb_dest(
            asset_id=aid, stem=stem, existing=existing, source_path=local
        )
        if not _save_rgb_jpeg(local, dest, max_edge=IMAGE_THUMB_MAX_EDGE, reject_black=False):
            return None
        update_asset(aid, thumbnail_path=rel)
        return rel


def _macos_quicklook_poster(src: Path, dest: Path, *, max_edge: int) -> bool:
    """Same generator Finder uses for desktop icons (qlmanage -t)."""
    if sys.platform != "darwin":
        return False
    out_dir = Path(tempfile.mkdtemp(prefix="fs_ql_"))
    try:
        proc = subprocess.run(
            [
                "qlmanage",
                "-t",
                "-s",
                str(max(64, int(max_edge))),
                "-o",
                str(out_dir),
                str(src),
            ],
            capture_output=True,
            timeout=15,
            check=False,
            stdin=subprocess.DEVNULL,
        )
        if proc.returncode != 0:
            return False
        png = next(
            (
                p
                for p in sorted(out_dir.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True)
                if p.is_file() and p.stat().st_size > 32
            ),
            None,
        )
        if not png:
            return False
        return _save_rgb_jpeg(png, dest, max_edge=max_edge)
    except (OSError, subprocess.TimeoutExpired):
        return False
    finally:
        shutil.rmtree(out_dir, ignore_errors=True)


def extract_video_first_frame(
    src: Path,
    dest: Path,
    *,
    max_edge: int = 256,
    timeout_sec: float = 12.0,
    duration_ms: int | None = None,
) -> bool:
    """Write a JPEG poster. Prefer Finder QuickLook on macOS; never keep a black frame."""
    if not src.is_file():
        return False

    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        dest.unlink(missing_ok=True)
    if _macos_quicklook_poster(src, dest, max_edge=max_edge):
        return True

    ffmpeg = _resolve_ffmpeg()
    if not ffmpeg:
        return False
    from agent.media.view_preview import write_video_still

    return write_video_still(
        ffmpeg,
        src,
        dest,
        max_edge=max_edge,
        timeout_sec=timeout_sec,
        duration_ms=duration_ms,
        plain_scale=True,
    )


def heal_missing_video_thumbs(rows: list[dict[str, Any]], *, limit: int = 8) -> int:
    """Extract poster thumbs for video rows that never got a usable (non-black) one."""
    if not rows or limit <= 0:
        return 0
    from asset_link import resolve_fs_asset_path
    from library_paths import video_thumb_dest
    from storage import update_asset

    filled = 0
    for row in rows:
        if filled >= limit:
            break
        if str(row.get("media_kind") or "") != "video":
            continue
        existing = str(row.get("thumbnail_path") or "")
        if thumb_file_usable(existing):
            continue
        try:
            aid = int(row.get("id") or 0)
        except (TypeError, ValueError):
            continue
        if aid <= 0:
            continue
        local = resolve_fs_asset_path(row)
        if not local or not local.is_file():
            continue
        filename = str(row.get("filename") or local.stem)
        stem = Path(filename).stem or f"asset_{aid}"
        rel, dest = video_thumb_dest(
            asset_id=aid, stem=stem, existing=existing, source_path=local
        )
        duration_ms = row.get("duration_ms")
        try:
            duration_ms = int(duration_ms) if duration_ms is not None else None
        except (TypeError, ValueError):
            duration_ms = None
        if not extract_video_first_frame(local, dest, duration_ms=duration_ms):
            continue
        update_asset(aid, thumbnail_path=rel)
        row["thumbnail_path"] = rel
        filled += 1
    return filled
