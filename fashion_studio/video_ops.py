"""ffmpeg-based video ops for Fashion Studio (frame pair + light video edit)."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any, Sequence

from PIL import Image

import ffmpeg_bin
from image_ops import ImageOpFile


class DependencyMissing(Exception):
    """Raised when ffmpeg (or another required dependency) is unavailable."""


def _resolve_ffmpeg() -> str | None:
    return ffmpeg_bin.resolve_ffmpeg()


def _resolve_ffprobe() -> str | None:
    return ffmpeg_bin.resolve_ffprobe()


def probe_ffmpeg() -> bool:
    return _resolve_ffmpeg() is not None


def _ensure_out_dir(out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)


def _atomic_replace(tmp: Path, dest: Path) -> None:
    _ensure_out_dir(dest.parent)
    tmp.replace(dest)


def _temp_output_path(dest: Path) -> Path:
    """Sibling temp path that keeps the real media suffix (ffmpeg muxer needs it).

    ``foo.mp4.tmp`` is wrong: ffmpeg treats extension as ``.tmp`` and fails muxer init.
    """
    return dest.with_name(f".{dest.stem}.writing{dest.suffix}")


def _extract_frame(
    ffmpeg: str,
    src: Path,
    dest: Path,
    *,
    seek_before_input: list[str],
    timeout_sec: float = 30.0,
) -> None:
    _ensure_out_dir(dest.parent)
    tmp = _temp_output_path(dest)
    if tmp.exists():
        tmp.unlink()

    cmd = [
        ffmpeg,
        "-nostdin",
        "-y",
        *seek_before_input,
        "-i",
        str(src),
        "-an",
        "-frames:v",
        "1",
        "-f",
        "image2",
        str(tmp),
    ]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            timeout=timeout_sec,
            check=False,
            stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        if tmp.exists():
            tmp.unlink(missing_ok=True)
        raise RuntimeError("ffmpeg frame extraction failed") from exc

    if proc.returncode != 0 or not tmp.is_file() or tmp.stat().st_size == 0:
        if tmp.exists():
            tmp.unlink(missing_ok=True)
        raise RuntimeError("ffmpeg frame extraction failed")

    _atomic_replace(tmp, dest)


def _file_result(path: Path, *, role: str) -> ImageOpFile:
    with Image.open(path) as im:
        w, h = im.size
    return ImageOpFile(
        path=str(path),
        mime="image/png",
        width=w,
        height=h,
        role=role,
    )


def video_frame_pair(src: Path, out_dir: Path) -> tuple[ImageOpFile, ImageOpFile]:
    if not probe_ffmpeg():
        raise DependencyMissing("ffmpeg is not available")

    ffmpeg = _resolve_ffmpeg()
    if not ffmpeg:
        raise DependencyMissing("ffmpeg is not available")

    _ensure_out_dir(out_dir)
    start_dest = out_dir / f"{src.stem}_start.png"
    end_dest = out_dir / f"{src.stem}_end.png"

    _extract_frame(ffmpeg, src, start_dest, seek_before_input=["-ss", "0"])
    _extract_frame(ffmpeg, src, end_dest, seek_before_input=["-sseof", "-1"])

    return _file_result(start_dest, role="start"), _file_result(end_dest, role="end")


def compute_segments(
    in_ms: int,
    out_ms: int,
    cut_ms: list[int] | None = None,
) -> list[tuple[int, int]]:
    """Split [in_ms, out_ms] by cut points. Cuts outside the range are ignored."""
    start = max(0, int(in_ms))
    end = int(out_ms)
    if end <= start:
        raise ValueError("out_ms must be greater than in_ms")

    cuts: list[int] = []
    for raw in cut_ms or []:
        try:
            c = int(raw)
        except (TypeError, ValueError):
            continue
        if start < c < end and c not in cuts:
            cuts.append(c)
    cuts.sort()

    points = [start, *cuts, end]
    return [(points[i], points[i + 1]) for i in range(len(points) - 1)]


def _ms_to_sec(ms: int) -> str:
    return f"{max(0, int(ms)) / 1000.0:.3f}"


def _probe_video_meta(src: Path) -> dict[str, Any]:
    """Return width/height/duration_ms/has_video via ffprobe when available."""
    ffprobe = _resolve_ffprobe()
    if not ffprobe:
        return {}
    cmd = [
        ffprobe,
        "-v",
        "error",
        "-show_entries",
        "stream=codec_type,width,height,duration:format=duration",
        "-of",
        "json",
        str(src),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=30.0, check=False, text=True)
    except (OSError, subprocess.TimeoutExpired):
        return {}
    if proc.returncode != 0 or not proc.stdout:
        return {}
    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return {}
    streams = data.get("streams") if isinstance(data, dict) else None
    if not isinstance(streams, list):
        streams = []
    fmt = data.get("format") if isinstance(data, dict) else {}
    video = next((s for s in streams if s.get("codec_type") == "video"), None) or {}
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None) or {}
    width = video.get("width")
    height = video.get("height")
    dur_s = video.get("duration") or audio.get("duration") or (fmt or {}).get("duration")
    out: dict[str, Any] = {"has_video": False, "has_audio": bool(audio)}
    try:
        if width is not None:
            out["width"] = int(width)
        if height is not None:
            out["height"] = int(height)
        if int(out.get("width") or 0) > 0 and int(out.get("height") or 0) > 0:
            out["has_video"] = True
    except (TypeError, ValueError):
        pass
    try:
        if dur_s is not None:
            out["duration_ms"] = int(float(dur_s) * 1000)
    except (TypeError, ValueError):
        pass
    return out


def _normalize_crop(crop: dict[str, Any] | None) -> dict[str, float] | None:
    if not crop or not isinstance(crop, dict):
        return None
    try:
        x = float(crop.get("x", 0))
        y = float(crop.get("y", 0))
        w = float(crop.get("w", 1))
        h = float(crop.get("h", 1))
    except (TypeError, ValueError) as exc:
        raise ValueError("crop must have numeric x,y,w,h") from exc
    x = max(0.0, min(1.0, x))
    y = max(0.0, min(1.0, y))
    w = max(0.01, min(1.0 - x, w))
    h = max(0.01, min(1.0 - y, h))
    # Full-frame crop is a no-op
    if abs(x) < 1e-6 and abs(y) < 1e-6 and abs(w - 1.0) < 1e-6 and abs(h - 1.0) < 1e-6:
        return None
    return {"x": x, "y": y, "w": w, "h": h}


def _build_vf(
    *,
    src_w: int | None,
    src_h: int | None,
    crop: dict[str, float] | None,
    width: int | None,
    height: int | None,
    fps: float | None,
) -> str | None:
    filters: list[str] = []
    if crop and src_w and src_h:
        cw = max(2, int(round(src_w * crop["w"])))
        ch = max(2, int(round(src_h * crop["h"])))
        cx = max(0, min(src_w - cw, int(round(src_w * crop["x"]))))
        cy = max(0, min(src_h - ch, int(round(src_h * crop["y"]))))
        # even dimensions for yuv420
        cw -= cw % 2
        ch -= ch % 2
        if cw >= 2 and ch >= 2:
            filters.append(f"crop={cw}:{ch}:{cx}:{cy}")
    if width and height:
        tw = max(2, int(width) - (int(width) % 2))
        th = max(2, int(height) - (int(height) % 2))
        filters.append(f"scale={tw}:{th}")
    elif width:
        tw = max(2, int(width) - (int(width) % 2))
        filters.append(f"scale={tw}:-2")
    elif height:
        th = max(2, int(height) - (int(height) % 2))
        filters.append(f"scale=-2:{th}")
    if fps is not None and float(fps) > 0:
        filters.append(f"fps={float(fps):.3f}")
    return ",".join(filters) if filters else None


def _run_ffmpeg(cmd: list[str], *, timeout_sec: float) -> None:
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=timeout_sec, check=False)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("ffmpeg video edit timed out") from exc
    except OSError as exc:
        raise RuntimeError("ffmpeg video edit failed") from exc
    if proc.returncode != 0:
        err = (proc.stderr or b"").decode("utf-8", errors="replace")[-400:]
        raise RuntimeError(f"ffmpeg video edit failed: {err}")


def _normalize_segments(
    segments_raw: list[Any] | None,
    *,
    in_ms: int,
    out_ms: int | None,
    cut_ms: list[int] | None,
    duration_ms: int | None,
) -> list[tuple[int, int]]:
    """Prefer explicit segments; else derive from in/out/cuts."""
    parsed: list[tuple[int, int]] = []
    if isinstance(segments_raw, list) and segments_raw:
        for item in segments_raw:
            if isinstance(item, (list, tuple)) and len(item) >= 2:
                a, b = int(item[0]), int(item[1])
            elif isinstance(item, dict):
                a = int(item.get("startMs", item.get("start_ms", item.get("start", 0))))
                b = int(item.get("endMs", item.get("end_ms", item.get("end", 0))))
            else:
                continue
            if b > a >= 0:
                parsed.append((a, b))
        if parsed:
            return parsed

    end_ms = int(out_ms) if out_ms is not None else int(duration_ms or 0)
    if end_ms <= 0:
        raise ValueError("out_ms or segments required when duration cannot be probed")
    start_ms = max(0, int(in_ms))
    if end_ms <= start_ms:
        raise ValueError("out_ms must be greater than in_ms")
    return compute_segments(start_ms, end_ms, cut_ms)


def _export_audio_segment(
    ffmpeg: str,
    src: Path,
    dest: Path,
    *,
    seg_in: int,
    seg_out: int,
    timeout_sec: float,
    role: str,
) -> ImageOpFile:
    tmp = _temp_output_path(dest)
    if tmp.exists():
        tmp.unlink()
    dur_sec = max(0.001, (seg_out - seg_in) / 1000.0)
    cmd = [
        ffmpeg,
        "-y",
        "-ss",
        _ms_to_sec(seg_in),
        "-i",
        str(src),
        "-t",
        f"{dur_sec:.3f}",
        "-vn",
        "-c:a",
        "aac",
        "-f",
        "ipod",
        str(tmp),
    ]
    _run_ffmpeg(cmd, timeout_sec=timeout_sec)
    if not tmp.is_file() or tmp.stat().st_size == 0:
        tmp.unlink(missing_ok=True)
        raise RuntimeError("ffmpeg produced empty audio file")
    _atomic_replace(tmp, dest)
    return ImageOpFile(
        path=str(dest),
        mime="audio/mp4",
        width=None,
        height=None,
        role=role,
    )


def _even_dim(n: int) -> int:
    n = max(2, int(n))
    return n - (n % 2)


def classify_media_sources(
    items: list[tuple[Path, dict[str, Any]]],
) -> tuple[list[tuple[Path, dict[str, Any]]], list[tuple[Path, dict[str, Any]]]]:
    """Split probed files into video streams vs audio-only."""
    videos: list[tuple[Path, dict[str, Any]]] = []
    audios: list[tuple[Path, dict[str, Any]]] = []
    for path, meta in items:
        if meta.get("has_video"):
            videos.append((path, meta))
        elif meta.get("has_audio"):
            audios.append((path, meta))
    return videos, audios


def _source_duration_sec(meta: dict[str, Any]) -> float:
    ms = meta.get("duration_ms")
    try:
        if ms is not None and int(ms) > 0:
            return max(0.05, int(ms) / 1000.0)
    except (TypeError, ValueError):
        pass
    return 1.0


def _merge_edit_sources(
    ffmpeg: str,
    sources: list[Path],
    out_dir: Path,
    *,
    timeout_sec: float,
) -> Path:
    """Concat videos in order; mix extra audio-only files onto the result."""
    probed = [(Path(p), _probe_video_meta(Path(p))) for p in sources]
    videos, audios = classify_media_sources(probed)
    if not videos and not audios:
        raise ValueError("没有可合并的视频或音频")
    _ensure_out_dir(out_dir)
    if not videos:
        dest = out_dir / "merged.m4a"
        _concat_audio_only(ffmpeg, audios, dest, timeout_sec=timeout_sec)
        return dest
    if len(videos) == 1 and not audios:
        return videos[0][0]
    dest = out_dir / "merged.mp4"
    _concat_videos_and_mix_audio(
        ffmpeg,
        videos,
        audios,
        dest,
        timeout_sec=timeout_sec,
    )
    return dest


def _concat_audio_only(
    ffmpeg: str,
    audios: list[tuple[Path, dict[str, Any]]],
    dest: Path,
    *,
    timeout_sec: float,
) -> None:
    if len(audios) == 1:
        cmd = [
            ffmpeg,
            "-y",
            "-i",
            str(audios[0][0]),
            "-vn",
            "-c:a",
            "aac",
            "-f",
            "ipod",
            str(_temp_output_path(dest)),
        ]
        tmp = Path(cmd[-1])
        if tmp.exists():
            tmp.unlink()
        _run_ffmpeg(cmd, timeout_sec=timeout_sec)
        if not tmp.is_file() or tmp.stat().st_size == 0:
            tmp.unlink(missing_ok=True)
            raise RuntimeError("ffmpeg produced empty merged audio")
        _atomic_replace(tmp, dest)
        return
    inputs: list[str] = []
    for path, _meta in audios:
        inputs.extend(["-i", str(path)])
    labels = "".join(f"[{i}:a]" for i in range(len(audios)))
    filt = f"{labels}concat=n={len(audios)}:v=0:a=1[aout]"
    tmp = _temp_output_path(dest)
    if tmp.exists():
        tmp.unlink()
    cmd = [
        ffmpeg,
        "-y",
        *inputs,
        "-filter_complex",
        filt,
        "-map",
        "[aout]",
        "-c:a",
        "aac",
        "-f",
        "ipod",
        str(tmp),
    ]
    _run_ffmpeg(cmd, timeout_sec=timeout_sec)
    if not tmp.is_file() or tmp.stat().st_size == 0:
        tmp.unlink(missing_ok=True)
        raise RuntimeError("ffmpeg produced empty merged audio")
    _atomic_replace(tmp, dest)


def _concat_videos_and_mix_audio(
    ffmpeg: str,
    videos: list[tuple[Path, dict[str, Any]]],
    audios: list[tuple[Path, dict[str, Any]]],
    dest: Path,
    *,
    timeout_sec: float,
) -> None:
    first_meta = videos[0][1]
    tw = _even_dim(int(first_meta.get("width") or 1280))
    th = _even_dim(int(first_meta.get("height") or 720))
    fps = 30.0
    vf = (
        f"scale={tw}:{th}:force_original_aspect_ratio=decrease,"
        f"pad={tw}:{th}:(ow-iw)/2:(oh-ih)/2,fps={fps:.3f},setsar=1,format=yuv420p"
    )
    af = "aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo"

    cmd: list[str] = [ffmpeg, "-y"]
    for path, _meta in videos:
        cmd.extend(["-i", str(path)])
    extra_offset = len(videos)
    for path, _meta in audios:
        cmd.extend(["-i", str(path)])

    parts: list[str] = []
    concat_pads: list[str] = []
    for i, (_path, meta) in enumerate(videos):
        parts.append(f"[{i}:v]{vf}[v{i}]")
        if meta.get("has_audio"):
            parts.append(f"[{i}:a]{af}[a{i}]")
        else:
            dur = _source_duration_sec(meta)
            parts.append(
                f"aevalsrc=0:d={dur:.3f}:s=44100,{af},asetpts=PTS-STARTPTS[a{i}]"
            )
        concat_pads.append(f"[v{i}][a{i}]")
    vout = "[v0]"
    aout = "[a0]"
    if len(videos) > 1:
        parts.append(
            f"{''.join(concat_pads)}concat=n={len(videos)}:v=1:a=1[vout][aout]"
        )
        vout = "[vout]"
        aout = "[aout]"

    map_audio = aout
    if audios:
        mix_in = aout + "".join(
            f"[{extra_offset + j}:a]" for j in range(len(audios))
        )
        parts.append(
            f"{mix_in}amix=inputs={1 + len(audios)}:duration=first:dropout_transition=0[amix]"
        )
        map_audio = "[amix]"

    tmp = _temp_output_path(dest)
    if tmp.exists():
        tmp.unlink()
    cmd.extend(
        [
            "-filter_complex",
            ";".join(parts),
            "-map",
            vout,
            "-map",
            map_audio,
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "23",
            "-c:a",
            "aac",
            "-f",
            "mp4",
            "-movflags",
            "+faststart",
            str(tmp),
        ]
    )
    _run_ffmpeg(cmd, timeout_sec=timeout_sec)
    if not tmp.is_file() or tmp.stat().st_size == 0:
        tmp.unlink(missing_ok=True)
        raise RuntimeError("ffmpeg produced empty merged video")
    _atomic_replace(tmp, dest)


def video_edit_export(
    src: Path | Sequence[Path],
    out_dir: Path,
    *,
    in_ms: int = 0,
    out_ms: int | None = None,
    cut_ms: list[int] | None = None,
    segments: list[Any] | None = None,
    crop: dict[str, Any] | None = None,
    width: int | None = None,
    height: int | None = None,
    fps: float | None = None,
    extract_audio: bool = False,
    include_audio: bool = True,
    audio_only: bool = False,
    timeout_sec: float = 600.0,
) -> list[ImageOpFile]:
    """Export trimmed/cropped/scaled video segments (+ optional audio).

    When ``audio_only`` (or source has no video stream), export audio clips only.
    Multiple sources: concat videos in order, then mix extra audio-only files.
    """
    if not probe_ffmpeg():
        raise DependencyMissing("ffmpeg is not available")
    ffmpeg = _resolve_ffmpeg()
    if not ffmpeg:
        raise DependencyMissing("ffmpeg is not available")
    if isinstance(src, Path):
        sources = [src]
    else:
        sources = [Path(p) for p in src]
    if not sources:
        raise ValueError("source media required")
    for item in sources:
        if not item.is_file():
            raise FileNotFoundError(f"source media not found: {item}")

    work = sources[0]
    if len(sources) > 1:
        work = _merge_edit_sources(
            ffmpeg,
            sources,
            out_dir,
            timeout_sec=timeout_sec,
        )

    meta = _probe_video_meta(Path(work))
    src = work
    src_w = meta.get("width")
    src_h = meta.get("height")
    duration_ms = meta.get("duration_ms")
    has_video = bool(meta.get("has_video"))
    only_audio = bool(audio_only) or not has_video

    segment_list = _normalize_segments(
        segments,
        in_ms=in_ms,
        out_ms=out_ms,
        cut_ms=cut_ms,
        duration_ms=duration_ms if isinstance(duration_ms, int) else None,
    )
    if not segment_list:
        raise ValueError("at least one segment is required")

    audio_span_start = min(s for s, _ in segment_list)
    audio_span_end = max(e for _, e in segment_list)

    _ensure_out_dir(out_dir)
    results: list[ImageOpFile] = []

    if only_audio:
        per_seg_timeout = max(60.0, timeout_sec / max(1, len(segment_list)))
        for idx, (seg_in, seg_out) in enumerate(segment_list):
            dest = out_dir / f"seg_{idx}.m4a"
            results.append(
                _export_audio_segment(
                    ffmpeg,
                    Path(src),
                    dest,
                    seg_in=seg_in,
                    seg_out=seg_out,
                    timeout_sec=per_seg_timeout,
                    role=f"segment_{idx}",
                )
            )
        return results

    norm_crop = _normalize_crop(crop)
    vf = _build_vf(
        src_w=src_w if isinstance(src_w, int) else None,
        src_h=src_h if isinstance(src_h, int) else None,
        crop=norm_crop,
        width=width,
        height=height,
        fps=fps,
    )

    do_extract = bool(extract_audio and include_audio)
    per_seg_timeout = max(60.0, timeout_sec / max(1, len(segment_list) + (1 if do_extract else 0)))

    for idx, (seg_in, seg_out) in enumerate(segment_list):
        # Short ASCII names: avoid long/CJK stems confusing Windows ffmpeg paths.
        dest = out_dir / f"seg_{idx}.mp4"
        tmp = _temp_output_path(dest)
        if tmp.exists():
            tmp.unlink()
        dur_sec = max(0.001, (seg_out - seg_in) / 1000.0)
        cmd = [
            ffmpeg,
            "-y",
            "-ss",
            _ms_to_sec(seg_in),
            "-i",
            str(src),
            "-t",
            f"{dur_sec:.3f}",
        ]
        if vf:
            cmd.extend(["-vf", vf])
        cmd.extend(
            [
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                "23",
            ]
        )
        if include_audio:
            cmd.extend(["-c:a", "aac"])
        else:
            cmd.append("-an")
        # Force mp4 container so muxer does not depend on temp filename quirks.
        cmd.extend(["-f", "mp4", "-movflags", "+faststart", str(tmp)])
        _run_ffmpeg(cmd, timeout_sec=per_seg_timeout)
        if not tmp.is_file() or tmp.stat().st_size == 0:
            tmp.unlink(missing_ok=True)
            raise RuntimeError("ffmpeg produced empty video segment")
        _atomic_replace(tmp, dest)

        out_w = width
        out_h = height
        if out_w is None or out_h is None:
            seg_meta = _probe_video_meta(dest)
            out_w = out_w or seg_meta.get("width")
            out_h = out_h or seg_meta.get("height")
        results.append(
            ImageOpFile(
                path=str(dest),
                mime="video/mp4",
                width=int(out_w) if out_w else None,
                height=int(out_h) if out_h else None,
                role=f"segment_{idx}",
            )
        )

    if do_extract:
        audio_dest = out_dir / "audio.m4a"
        results.append(
            _export_audio_segment(
                ffmpeg,
                Path(src),
                audio_dest,
                seg_in=audio_span_start,
                seg_out=audio_span_end,
                timeout_sec=per_seg_timeout,
                role="audio",
            )
        )

    return results


def video_edit_export_frame(
    src: Path,
    out_dir: Path,
    *,
    at_ms: int,
    crop: dict[str, Any] | None = None,
    timeout_sec: float = 60.0,
) -> ImageOpFile:
    if not probe_ffmpeg():
        raise DependencyMissing("ffmpeg is not available")
    ffmpeg = _resolve_ffmpeg()
    if not ffmpeg:
        raise DependencyMissing("ffmpeg is not available")
    if not Path(src).is_file():
        raise FileNotFoundError(f"source media not found: {src}")
    meta = _probe_video_meta(Path(src))
    if not meta.get("has_video"):
        raise ValueError("source has no video stream")
    duration_ms = meta.get("duration_ms")
    seek_ms = max(0, int(at_ms))
    if isinstance(duration_ms, int) and duration_ms > 0:
        seek_ms = min(seek_ms, max(0, duration_ms - 1))
    _ensure_out_dir(out_dir)
    dest = out_dir / "frame.png"
    raw = out_dir / ".frame.raw.png"
    if raw.exists():
        raw.unlink()
    _extract_frame(
        ffmpeg,
        Path(src),
        raw,
        seek_before_input=["-ss", _ms_to_sec(seek_ms)],
        timeout_sec=timeout_sec,
    )
    norm = _normalize_crop(crop)
    src_w = meta.get("width")
    src_h = meta.get("height")
    with Image.open(raw) as im:
        frame = im.convert("RGB")
        if norm and isinstance(src_w, int) and isinstance(src_h, int) and src_w > 0 and src_h > 0:
            cw = max(1, int(round(src_w * norm["w"])))
            ch = max(1, int(round(src_h * norm["h"])))
            cx = max(0, min(src_w - cw, int(round(src_w * norm["x"]))))
            cy = max(0, min(src_h - ch, int(round(src_h * norm["y"]))))
            # Prefer crop on actual frame pixels if size matches probe
            fw, fh = frame.size
            if fw == src_w and fh == src_h:
                frame = frame.crop((cx, cy, cx + cw, cy + ch))
            else:
                sx = fw / float(src_w)
                sy = fh / float(src_h)
                frame = frame.crop(
                    (
                        int(round(cx * sx)),
                        int(round(cy * sy)),
                        int(round((cx + cw) * sx)),
                        int(round((cy + ch) * sy)),
                    )
                )
        if dest.exists():
            dest.unlink()
        frame.save(dest, format="PNG")
        w, h = frame.size
    raw.unlink(missing_ok=True)
    return ImageOpFile(path=str(dest), mime="image/png", width=w, height=h, role="frame")
