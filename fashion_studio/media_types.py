from __future__ import annotations

import mimetypes
import tempfile
from pathlib import Path
from typing import Any, Literal, Optional

MediaKind = Literal["image", "video", "audio"]

# Model-bound send only. Library / local tools keep originals.
# 2K stills (long edge); 1080P video in either orientation.
MODEL_IMAGE_MAX_EDGE = 2048
MODEL_VIDEO_MAX_LONG = 1920
MODEL_VIDEO_MAX_SHORT = 1080

_IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
_VIDEO_EXT = {".mp4", ".webm", ".mov"}
_AUDIO_EXT = {".mp3", ".wav", ".m4a", ".aac", ".flac"}


def guess_media_kind(filename: str = "", mime: str | None = None) -> Optional[MediaKind]:
    m = (mime or "").split(";")[0].strip().lower()
    if m.startswith("image/"):
        return "image"
    if m.startswith("video/"):
        return "video"
    if m.startswith("audio/"):
        return "audio"
    ext = ("." + filename.rsplit(".", 1)[-1].lower()) if "." in filename else ""
    if ext in _IMAGE_EXT:
        return "image"
    if ext in _VIDEO_EXT:
        return "video"
    if ext in _AUDIO_EXT:
        return "audio"
    return None


def sniff_media_header(raw: bytes) -> tuple[MediaKind, str, str] | None:
    """Kind, suffix, and mime from the file header. Extension is ignored."""
    if raw.startswith(b"fLaC"):
        return "audio", ".flac", "audio/flac"
    if raw.startswith(b"ID3"):
        return "audio", ".mp3", "audio/mpeg"
    if raw.startswith(b"OggS"):
        return "audio", ".ogg", "audio/ogg"
    if raw.startswith(b"RIFF") and len(raw) >= 12 and raw[8:12] == b"WAVE":
        return "audio", ".wav", "audio/wav"
    if raw.startswith(b"RIFF") and len(raw) >= 12 and raw[8:12] == b"WEBP":
        return "image", ".webp", "image/webp"
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image", ".png", "image/png"
    if raw.startswith(b"\xff\xd8\xff"):
        return "image", ".jpg", "image/jpeg"
    if raw.startswith((b"GIF87a", b"GIF89a")):
        return "image", ".gif", "image/gif"
    if len(raw) >= 12 and raw[4:8] == b"ftyp":
        brand = raw[8:12]
        if brand in {b"M4A ", b"M4B ", b"mp4a"}:
            return "audio", ".m4a", "audio/mp4"
        return "video", ".mp4", "video/mp4"
    return None


def is_allowed_media(filename: str, mime: str | None = None) -> bool:
    return guess_media_kind(filename, mime) is not None


def resolve_upload_meta(
    asset: dict[str, Any] | None = None,
    *,
    path_name: str = "",
    data_header: str = "",
    fallback_filename: str = "asset.bin",
) -> tuple[str, str]:
    """Pick real mime + filename for RH binary upload (no hard-coded png)."""
    asset = asset or {}
    fname = str(asset.get("filename") or path_name or fallback_filename or "asset.bin").strip()
    if not fname:
        fname = "asset.bin"
    mime_from_header = ""
    if data_header and ":" in data_header:
        mime_from_header = data_header.split(":", 1)[1].split(";")[0].strip()
    mime = (
        str(asset.get("mime_type") or "").strip()
        or mime_from_header
        or mimetypes.guess_type(fname)[0]
        or mimetypes.guess_type(path_name)[0]
        or "application/octet-stream"
    )
    return mime, fname


def _even_px(n: int) -> int:
    v = max(2, int(n))
    return v if v % 2 == 0 else v - 1


def fit_model_image_size(width: int, height: int) -> tuple[int, int]:
    """Keep aspect; clamp long edge to 2K."""
    w, h = int(width), int(height)
    if w <= 0 or h <= 0:
        return w, h
    if max(w, h) <= MODEL_IMAGE_MAX_EDGE:
        return w, h
    if w >= h:
        return MODEL_IMAGE_MAX_EDGE, max(1, int(round(h * MODEL_IMAGE_MAX_EDGE / w)))
    return max(1, int(round(w * MODEL_IMAGE_MAX_EDGE / h))), MODEL_IMAGE_MAX_EDGE


def fit_model_video_size(width: int, height: int) -> tuple[int, int]:
    """Keep aspect; fit 1080P box (1920×1080 landscape, 1080×1920 portrait)."""
    w, h = int(width), int(height)
    if w <= 0 or h <= 0:
        return w, h
    if w >= h:
        box_w, box_h = MODEL_VIDEO_MAX_LONG, MODEL_VIDEO_MAX_SHORT
    else:
        box_w, box_h = MODEL_VIDEO_MAX_SHORT, MODEL_VIDEO_MAX_LONG
    if w <= box_w and h <= box_h:
        return _even_px(w), _even_px(h)
    scale = min(box_w / w, box_h / h)
    return _even_px(max(2, int(w * scale))), _even_px(max(2, int(h * scale)))


def _probe_video_wh(path: Path) -> tuple[int, int] | None:
    try:
        from ffmpeg_bin import resolve_ffprobe
    except Exception:
        return None
    probe = resolve_ffprobe()
    if not probe:
        return None
    import json
    import subprocess

    cmd = [
        probe,
        "-v",
        "error",
        "-select_streams",
        "v:0",
        "-show_entries",
        "stream=width,height",
        "-of",
        "json",
        str(path),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=30.0, check=False, text=True)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0 or not proc.stdout:
        return None
    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return None
    streams = data.get("streams") if isinstance(data, dict) else None
    if not isinstance(streams, list) or not streams:
        return None
    try:
        w = int(streams[0].get("width") or 0)
        h = int(streams[0].get("height") or 0)
    except (TypeError, ValueError):
        return None
    if w <= 0 or h <= 0:
        return None
    return w, h


def prepare_model_video(path: Path) -> Path:
    """Return original or a temp mp4 scaled to 1080P. Fail soft → original."""
    size = _probe_video_wh(path)
    if size is None:
        return path
    tw, th = fit_model_video_size(*size)
    if (tw, th) == (_even_px(size[0]), _even_px(size[1])) or (
        tw >= size[0] and th >= size[1]
    ):
        return path
    try:
        from ffmpeg_bin import resolve_ffmpeg
    except Exception:
        return path
    ffmpeg = resolve_ffmpeg()
    if not ffmpeg:
        return path
    import subprocess

    dest = Path(tempfile.mkstemp(prefix="fs_model_vid_", suffix=".mp4")[1])
    cmd = [
        ffmpeg,
        "-y",
        "-i",
        str(path),
        "-vf",
        f"scale={tw}:{th}",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "20",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-movflags",
        "+faststart",
        str(dest),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=180.0, check=False)
    except (OSError, subprocess.TimeoutExpired):
        dest.unlink(missing_ok=True)
        return path
    if proc.returncode != 0 or not dest.is_file() or dest.stat().st_size <= 32:
        dest.unlink(missing_ok=True)
        return path
    return dest


def bytes_for_model_image(path: Path, *, filename: str, mime: str) -> tuple[bytes, str, str]:
    """Read a still for model upload. Keep aspect; clamp long edge to 2K."""
    raw = path.read_bytes()
    if not raw:
        raise ValueError("上传内容为空")
    suffix = Path(filename).suffix.lower()
    is_image = (mime or "").startswith("image/") or suffix in _IMAGE_EXT
    if not is_image:
        return raw, filename, mime or "application/octet-stream"
    try:
        from io import BytesIO

        from PIL import Image

        with Image.open(path) as im:
            tw, th = fit_model_image_size(*im.size)
            if (tw, th) == im.size:
                return raw, filename, mime or "image/png"
            rgb = im.convert("RGB")
            rgb = rgb.resize((tw, th), Image.Resampling.LANCZOS)
            buf = BytesIO()
            rgb.save(buf, "JPEG", quality=90)
        stem = Path(filename).stem or "image"
        return buf.getvalue(), f"{stem}.jpg", "image/jpeg"
    except Exception:
        return raw, filename, mime or "image/png"


def bytes_for_model_media(path: Path, *, filename: str, mime: str) -> tuple[bytes, str, str]:
    """Image → 2K JPEG when needed; video → 1080P mp4 when needed; else as-is."""
    kind = guess_media_kind(filename, mime) or guess_media_kind(path.name, mime)
    if kind == "video" or Path(filename).suffix.lower() in _VIDEO_EXT:
        dest = prepare_model_video(path)
        scaled = dest != path
        raw = dest.read_bytes()
        if scaled:
            dest.unlink(missing_ok=True)
        if not raw:
            raise ValueError("上传内容为空")
        stem = Path(filename).stem or "video"
        return raw, f"{stem}.mp4" if scaled else filename, "video/mp4"
    return bytes_for_model_image(path, filename=filename, mime=mime)
