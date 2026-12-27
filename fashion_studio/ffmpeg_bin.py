"""Resolve ffmpeg/ffprobe the same way Settings health-check does.

Video-edit / thumbs / probe previously used ``shutil.which("ffmpeg")`` only.
Settings uses ``agent.utils.ffmpeg_path`` (bundled ``tools/ffmpeg/`` +
imageio-ffmpeg). On macOS those often diverge: imageio's binary is not named
``ffmpeg``, and a sidecar file without +x is invisible to ``which``.
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path


def resolve_ffmpeg() -> str | None:
    try:
        from agent.utils.ffmpeg_path import resolve_ffmpeg_executable

        found = resolve_ffmpeg_executable()
        if found:
            return found
    except Exception:
        pass
    env = (os.environ.get("AI_RPA_FFMPEG") or "").strip()
    if env and Path(env).is_file():
        return env
    return shutil.which("ffmpeg") or shutil.which("ffmpeg.exe")


def resolve_ffprobe() -> str | None:
    try:
        from agent.utils.ffmpeg_path import resolve_ffprobe_executable

        found = resolve_ffprobe_executable()
        if found:
            return found
    except Exception:
        pass
    env = (os.environ.get("AI_RPA_FFPROBE") or "").strip()
    if env and Path(env).is_file():
        return env
    ffmpeg = resolve_ffmpeg()
    if ffmpeg:
        p = Path(ffmpeg)
        sibling = p.with_name("ffprobe.exe" if p.suffix.lower() == ".exe" else "ffprobe")
        if sibling.is_file():
            return str(sibling)
    return shutil.which("ffprobe") or shutil.which("ffprobe.exe")
