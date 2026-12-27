"""本地媒体文件元数据探测（入库前）；失败时仅回退 kind+mime，不抛错。"""
from __future__ import annotations

import json
import mimetypes
import struct
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from media_types import MediaKind, guess_media_kind


@dataclass(frozen=True)
class MediaProbeResult:
    media_kind: Optional[MediaKind]
    mime_type: Optional[str]
    width: Optional[int] = None
    height: Optional[int] = None
    duration_ms: Optional[int] = None
    codec: Optional[str] = None


def _guess_mime(path: Path) -> Optional[str]:
    return mimetypes.guess_type(path.name)[0]


def _parse_png_ihdr(data: bytes) -> tuple[int, int] | None:
    if len(data) < 24 or data[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    if data[12:16] != b"IHDR":
        return None
    try:
        width, height = struct.unpack(">II", data[16:24])
    except struct.error:
        return None
    if width <= 0 or height <= 0:
        return None
    return width, height


def _parse_jpeg_sof(data: bytes) -> tuple[int, int] | None:
    if len(data) < 4 or data[:2] != b"\xff\xd8":
        return None
    i = 2
    n = len(data)
    while i + 3 < n:
        if data[i] != 0xFF:
            i += 1
            continue
        marker = data[i + 1]
        i += 2
        if marker in (0xD8, 0xD9, 0x00, 0x01) or 0xD0 <= marker <= 0xD7:
            continue
        if i + 1 >= n:
            break
        seglen = struct.unpack(">H", data[i : i + 2])[0]
        if seglen < 2:
            break
        if marker in (
            0xC0,
            0xC1,
            0xC2,
            0xC3,
            0xC5,
            0xC6,
            0xC7,
            0xC9,
            0xCA,
            0xCB,
            0xCD,
            0xCE,
            0xCF,
        ):
            if i + 7 <= n and seglen >= 7:
                height = struct.unpack(">H", data[i + 3 : i + 5])[0]
                width = struct.unpack(">H", data[i + 5 : i + 7])[0]
                if width > 0 and height > 0:
                    return width, height
            return None
        i += seglen
    return None


def _read_prefix(path: Path, nbytes: int) -> bytes:
    with path.open("rb") as fh:
        return fh.read(max(0, int(nbytes)))


def _duration_ms_from_ffprobe(payload: dict) -> Optional[int]:
    fmt = payload.get("format") or {}
    dur = fmt.get("duration")
    if dur is None:
        return None
    try:
        return int(float(dur) * 1000)
    except (TypeError, ValueError):
        return None


def _ffprobe_bin() -> str | None:
    from ffmpeg_bin import resolve_ffprobe

    return resolve_ffprobe()


def _ffprobe(path: Path) -> dict | None:
    probe = _ffprobe_bin()
    if not probe:
        return None
    try:
        proc = subprocess.run(
            [
                probe,
                "-v",
                "quiet",
                "-print_format",
                "json",
                "-show_streams",
                "-show_format",
                str(path),
            ],
            capture_output=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0 or not proc.stdout:
        return None
    try:
        data = json.loads(proc.stdout.decode("utf-8", errors="replace"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _probe_ffprobe(path: Path, kind: MediaKind) -> tuple[Optional[int], Optional[int], Optional[int], Optional[str]]:
    payload = _ffprobe(path)
    if not payload:
        return None, None, None, None

    streams = payload.get("streams") or []
    if not isinstance(streams, list):
        streams = []

    target = None
    want_type = "video" if kind == "video" else "audio"
    for stream in streams:
        if isinstance(stream, dict) and stream.get("codec_type") == want_type:
            target = stream
            break
    if target is None and streams:
        first = streams[0]
        target = first if isinstance(first, dict) else None

    width = height = codec = None
    if isinstance(target, dict):
        w = target.get("width")
        h = target.get("height")
        if isinstance(w, int) and w > 0:
            width = w
        if isinstance(h, int) and h > 0:
            height = h
        c = target.get("codec_name")
        if isinstance(c, str) and c.strip():
            codec = c.strip()

    duration_ms = _duration_ms_from_ffprobe(payload)
    return width, height, duration_ms, codec


def probe_media_file(
    path: str | Path,
    *,
    lightweight: bool = False,
) -> MediaProbeResult:
    """Read only headers when possible. Never slurp a 4–8K original into RAM.

    ``lightweight=True`` skips ffprobe (LAN NAS / link ingest).
    """
    p = Path(path)
    mime = _guess_mime(p)
    kind = guess_media_kind(p.name, mime)
    prefix = b""
    if p.is_file():
        try:
            prefix = _read_prefix(p, 64)
        except OSError:
            prefix = b""
    from media_types import sniff_media_header

    sniffed = sniff_media_header(prefix)
    if sniffed:
        kind, _suffix, mime = sniffed

    if not p.is_file():
        return MediaProbeResult(media_kind=kind, mime_type=mime)

    width = height = duration_ms = codec = None

    try:
        suffix = p.suffix.lower()
        if kind == "image" and suffix == ".png":
            dims = _parse_png_ihdr(_read_prefix(p, 24))
            if dims:
                width, height = dims
        elif kind == "image" and suffix in (".jpg", ".jpeg"):
            dims = _parse_jpeg_sof(_read_prefix(p, 131072))
            if dims:
                width, height = dims
        elif kind in ("video", "audio") and not lightweight:
            width, height, duration_ms, codec = _probe_ffprobe(p, kind)
    except OSError:
        pass

    return MediaProbeResult(
        media_kind=kind,
        mime_type=mime,
        width=width,
        height=height,
        duration_ms=duration_ms,
        codec=codec,
    )
