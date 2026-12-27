"""Fashion Studio TTS: plugin-local model + plugin Key + optional DashScope voice clone."""
from __future__ import annotations

import base64
import mimetypes
import re
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path
from typing import Any

CLONE_TARGET_MODEL = "qwen3-tts-vc-2026-01-22"
ENROLL_MODEL = "qwen-voice-enrollment"
_MAX_CLONE_BYTES = 10 * 1024 * 1024
CLONE_MAX_SEC = 60
CLONE_TRIM_SEC = 20
CLONE_MIN_SEC = 3
_CLONE_ACCEPT_SUFFIX = {".mp3", ".wav", ".m4a"}

_AUDIO_SUFFIX = {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac"}
PREVIEW_TEXT = "你好，这是当前音色的试听。"
_PREVIEW_TEXT_MAX = 80


class TtsOpError(RuntimeError):
    def __init__(self, message: str, *, code: str = "tts_failed"):
        super().__init__(message)
        self.code = code


def mime_for_audio_path(path: Path) -> str:
    guessed = mimetypes.guess_type(path.name)[0] or ""
    if guessed.startswith("audio/"):
        return guessed
    suffix = path.suffix.lower()
    if suffix == ".mp3":
        return "audio/mpeg"
    if suffix == ".wav":
        return "audio/wav"
    if suffix == ".m4a":
        return "audio/mp4"
    if suffix == ".aac":
        return "audio/aac"
    if suffix == ".flac":
        return "audio/flac"
    return "audio/mpeg"


def audio_data_url(path: Path) -> str:
    raw = path.read_bytes()
    if not raw:
        raise TtsOpError("克隆音频为空", code="empty_audio")
    if len(raw) > _MAX_CLONE_BYTES:
        raise TtsOpError("克隆音频超过 10MB", code="audio_too_large")
    mime = mime_for_audio_path(path)
    return f"data:{mime};base64,{base64.b64encode(raw).decode('ascii')}"


def clone_target_model(configured: str | None = None) -> str:
    name = str(configured or "").strip()
    lower = name.lower()
    if "tts-vc" in lower or "tts_vc" in lower:
        return name
    return CLONE_TARGET_MODEL


def format_duration_zh(seconds: float) -> str:
    total = max(0, int(round(float(seconds))))
    minutes, secs = divmod(total, 60)
    if minutes:
        return f"{minutes} 分 {secs} 秒"
    return f"{secs} 秒"


def enroll_error_from_response(resp: Any) -> str:
    try:
        data = resp.json()
    except Exception:  # noqa: BLE001
        text = str(getattr(resp, "text", "") or "").strip()
        return text[:400] if text else f"HTTP {getattr(resp, 'status_code', '?')}"
    if isinstance(data, dict):
        for key in ("message", "msg", "code"):
            value = data.get(key)
            if value not in (None, ""):
                return str(value)
    return f"HTTP {getattr(resp, 'status_code', '?')}"


def probe_clone_duration_sec(path: Path) -> float | None:
    try:
        from media_probe import probe_media_file

        ms = probe_media_file(path).duration_ms
        if isinstance(ms, int) and ms > 0:
            return ms / 1000.0
    except Exception:  # noqa: BLE001
        return None
    return None


def _ffmpeg_bin() -> str | None:
    from ffmpeg_bin import resolve_ffmpeg

    return resolve_ffmpeg()


def prepare_clone_audio(path: Path, work_dir: Path) -> Path:
    """Reject too-short clips; trim/convert so DashScope enrollment stays within spec."""
    src = Path(path)
    duration = probe_clone_duration_sec(src)
    if duration is not None and duration < CLONE_MIN_SEC:
        raise TtsOpError(
            f"参考音频太短（{format_duration_zh(duration)}）。"
            f"百炼声音复刻至少需要约 {CLONE_MIN_SEC} 秒清晰人声，建议 10–20 秒。",
            code="audio_too_short",
        )
    need_trim = duration is not None and duration > CLONE_MAX_SEC
    need_convert = src.suffix.lower() not in _CLONE_ACCEPT_SUFFIX
    if not need_trim and not need_convert:
        return src

    ffmpeg = _ffmpeg_bin()
    if not ffmpeg:
        if need_trim:
            raise TtsOpError(
                f"参考音频过长（{format_duration_zh(duration or 0)}）。"
                f"百炼最长 {CLONE_MAX_SEC} 秒，建议 10–20 秒。"
                f"请裁切后重试，或安装 ffmpeg 以便自动截取前 {CLONE_TRIM_SEC} 秒。",
                code="audio_too_long",
            )
        return src

    dest = work_dir / f"clone_prep_{uuid.uuid4().hex[:8]}.mp3"
    cmd = [ffmpeg, "-y", "-i", str(src)]
    if need_trim:
        cmd += ["-t", str(CLONE_TRIM_SEC)]
    cmd += ["-vn", "-ac", "1", "-ar", "24000", "-c:a", "libmp3lame", "-q:a", "4", str(dest)]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=60, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise TtsOpError(f"无法预处理克隆音频：{exc}", code="audio_prep_failed") from exc
    if proc.returncode != 0 or not dest.is_file() or dest.stat().st_size <= 0:
        err = (proc.stderr or b"").decode("utf-8", errors="replace").strip()[-240:]
        raise TtsOpError(f"无法预处理克隆音频：{err or 'ffmpeg 失败'}", code="audio_prep_failed")
    return dest


def parse_enroll_voice(payload: dict[str, Any]) -> str:
    output = payload.get("output")
    if isinstance(output, dict):
        for key in ("voice", "voice_id"):
            voice = str(output.get(key) or "").strip()
            if voice:
                return voice
    for key in ("voice", "voice_id"):
        voice = str(payload.get(key) or "").strip()
        if voice:
            return voice
    raise TtsOpError("声音复刻未返回音色 ID", code="enroll_failed")


def validate_tts_ref_kinds(kinds: list[str]) -> str:
    audio = 0
    other = 0
    for kind in kinds:
        if kind == "audio":
            audio += 1
        elif kind in {"image", "video"}:
            other += 1
    if other:
        return "TTS 节点只接受音频素材作为声音克隆"
    if audio > 1:
        return "声音克隆只需 1 段参考音频"
    return ""


def publish_tts_audio(src: Path, files_root: Path) -> tuple[str, Path]:
    files_root.mkdir(parents=True, exist_ok=True)
    suffix = src.suffix.lower() if src.suffix.lower() in _AUDIO_SUFFIX else ".mp3"
    name = f"tts_{uuid.uuid4().hex[:12]}{suffix}"
    dest = files_root / name
    shutil.copy2(src, dest)
    return name, dest.resolve()


def enroll_cloned_voice(
    *,
    audio_path: Path,
    api_key: str,
    target_model: str | None = None,
) -> str:
    import httpx

    from agent.config.dashscope_channel import (
        apply_dashscope_sdk_endpoints,
        resolve_dashscope_http_base_url,
    )

    if not audio_path.is_file():
        raise TtsOpError("克隆音频不存在", code="missing_audio")
    apply_dashscope_sdk_endpoints(api_key)
    base = resolve_dashscope_http_base_url(api_key).rstrip("/")
    url = f"{base}/services/audio/tts/customization"
    model = clone_target_model(target_model)
    try:
        with tempfile.TemporaryDirectory() as tmp:
            prepared = prepare_clone_audio(Path(audio_path), Path(tmp))
            body = {
                "model": ENROLL_MODEL,
                "input": {
                    "action": "create",
                    "target_model": model,
                    "preferred_name": f"fs{uuid.uuid4().hex[:8]}",
                    "audio": {"data": audio_data_url(prepared)},
                },
            }
            resp = httpx.post(
                url,
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
                json=body,
                timeout=120,
            )
            if resp.status_code >= 400:
                raise TtsOpError(
                    f"声音复刻失败：{enroll_error_from_response(resp)}",
                    code="enroll_failed",
                )
            payload = resp.json()
    except TtsOpError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise TtsOpError(f"声音复刻失败：{exc}", code="enroll_failed") from exc
    if not isinstance(payload, dict):
        raise TtsOpError("声音复刻返回无效", code="enroll_failed")
    if payload.get("code") and str(payload.get("code")) not in {"", "0", "Success"}:
        msg = str(payload.get("message") or payload.get("code") or "enroll failed")
        raise TtsOpError(f"声音复刻失败：{msg}", code="enroll_failed")
    return parse_enroll_voice(payload)


def _plugin_tts_runtime() -> dict[str, Any]:
    from providers.model_bus import resolve_runtime

    return resolve_runtime("tts")


def require_plugin_tts_key() -> dict[str, Any]:
    runtime = _plugin_tts_runtime()
    if not str(runtime.get("api_key") or "").strip():
        raise TtsOpError("未配置百炼 API Key（请在插件设置中填写）", code="missing_key")
    return runtime


async def _synthesize_plugin_tts(
    *,
    text: str,
    dest: Path,
    voice: str | None,
    api_key: str,
    model: str,
) -> dict[str, Any]:
    from agent.tts.agentscope_tts import adapt_output_suffix, synthesize_dashscope_via_agentscope
    from agent.tts.voices import default_voice, normalize_voice

    chosen = str(voice or "").strip()
    if chosen:
        chosen = normalize_voice(chosen, backend="api", model=model)
    else:
        chosen = default_voice(backend="api", model=model)
    audio_bytes, media_type = await synthesize_dashscope_via_agentscope(
        text=text,
        model=model,
        voice=chosen,
        api_key=api_key,
    )
    if not audio_bytes:
        raise TtsOpError("合成没有返回音频", code="empty_audio")
    suffix = adapt_output_suffix(dest.suffix, media_type)
    out = dest if dest.suffix == suffix else dest.with_suffix(suffix)
    out.write_bytes(audio_bytes)
    return {
        "path": str(out),
        "voice": chosen,
        "model": model,
        "backend": "dashscope",
    }


def preview_filename(voice: str | None = None) -> str:
    raw = str(voice or "default").strip() or "default"
    safe = re.sub(r"[^\w.\-]+", "_", raw)[:48]
    return f"tts_preview_{safe}.mp3"


def preview_text(raw: str | None = None) -> str:
    trimmed = str(raw or "").strip() or PREVIEW_TEXT
    if len(trimmed) > _PREVIEW_TEXT_MAX:
        return trimmed[:_PREVIEW_TEXT_MAX]
    return trimmed


def audio_content_type(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix == ".mp3":
        return "audio/mpeg"
    if suffix == ".wav":
        return "audio/wav"
    if suffix in {".m4a", ".aac"}:
        return "audio/mp4"
    if suffix == ".ogg":
        return "audio/ogg"
    return mime_for_audio_path(path)


def _preview_http(provider_name: str, params: dict[str, Any]) -> tuple[str, str]:
    from model_http_run import execute_model_http

    _filename, path, _spec = execute_model_http(
        provider_name, "tts", params, lambda *_args: None
    )
    return _filename, path


async def preview_voice(
    *,
    voice: str | None = None,
    text: str | None = None,
    files_root: Path | None = None,
    provider_id: str | None = None,
) -> dict[str, Any]:
    """Short sample through the same HTTP body as speech generation."""
    from providers.channel_bridge import canvas_default_provider

    sample = preview_text(text)
    provider = str(provider_id or "").strip() or canvas_default_provider("tts")
    chosen = str(voice or "").strip()
    try:
        _filename, raw_path = _preview_http(
            provider,
            {"prompt": sample, "text": sample, "voice": chosen},
        )
        audio_path = Path(raw_path)
        if not audio_path.is_file() or audio_path.stat().st_size <= 0:
            raise TtsOpError("试听合成没有返回音频", code="empty_audio")
        file_path = ""
        if files_root is not None:
            root = Path(files_root)
            root.mkdir(parents=True, exist_ok=True)
            name = preview_filename(chosen)
            shutil.copy2(audio_path, root / name)
            file_path = f"files/{name}"
        payload = base64.b64encode(audio_path.read_bytes()).decode("ascii")
        return {
            "ok": True,
            "status": "success",
            "voice": chosen,
            "backend": "http_json",
            "model": provider,
            "content_type": audio_content_type(audio_path),
            "file_path": file_path,
            "audio_base64": payload,
            "message": f"试听成功 · {chosen or '默认音色'}",
        }
    except TtsOpError:
        raise
    except ValueError as exc:
        raise TtsOpError(str(exc), code="preview_failed") from exc


async def list_voices(*, refresh: bool = False, provider_id: str | None = None) -> dict[str, Any]:
    from agent.tts.voices import voices_for_settings_response

    if provider_id:
        from model_dispatch import tts_runtime

        runtime = tts_runtime(provider_id)
    else:
        runtime = _plugin_tts_runtime()
    extras_raw = runtime.get("extras")
    extras: dict[str, Any] = {}
    if isinstance(extras_raw, dict):
        extras = extras_raw
    model_name = str(runtime.get("model") or "") or None
    selected = str(extras.get("voice") or "").strip() or None
    api_key = str(runtime.get("api_key") or "").strip() or None
    payload = await voices_for_settings_response(
        backend="api",
        model=model_name,
        selected=selected,
        api_key=api_key,
        refresh=refresh,
    )
    return {
        "ok": True,
        "status": "success",
        "backend": payload.get("backend"),
        "model": payload.get("model"),
        "voices": payload.get("voices") or [],
        "selected_voice": payload.get("selected_voice") or "",
        "default_voice": payload.get("default_voice") or "",
        "source": payload.get("source") or "",
        "row_count": len(payload.get("voices") or []),
    }


async def synthesize_fashion_tts(
    *,
    text: str,
    output_path: Path,
    voice: str | None = None,
    clone_audio_path: Path | None = None,
    provider_id: str | None = None,
) -> dict[str, Any]:
    from agent.tts.agentscope_tts import (
        adapt_output_suffix,
        synthesize_dashscope_via_agentscope,
    )
    from agent.tts.errors import TtsSynthesisError

    trimmed = str(text or "").strip()

    dest = Path(output_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if provider_id:
        from model_dispatch import tts_runtime

        try:
            runtime = tts_runtime(provider_id)
        except ValueError as exc:
            raise TtsOpError(str(exc), code="missing_key") from exc
    else:
        runtime = require_plugin_tts_key()
    extras_raw = runtime.get("extras")
    extras: dict[str, Any] = {}
    if isinstance(extras_raw, dict):
        extras = extras_raw
    api_key = str(runtime["api_key"])

    try:
        if clone_audio_path is not None:
            target = clone_target_model(str(extras.get("clone_target_model") or "") or None)
            cloned = enroll_cloned_voice(
                audio_path=Path(clone_audio_path),
                api_key=api_key,
                target_model=target,
            )
            audio_bytes, media_type = await synthesize_dashscope_via_agentscope(
                text=trimmed,
                model=target,
                voice=cloned,
                api_key=api_key,
            )
            if not audio_bytes:
                raise TtsOpError("声音克隆合成返回空音频", code="empty_audio")
            suffix = adapt_output_suffix(dest.suffix, media_type)
            out = dest if dest.suffix == suffix else dest.with_suffix(suffix)
            out.write_bytes(audio_bytes)
            return {
                "path": str(out),
                "voice": cloned,
                "cloned": True,
                "model": target,
                "backend": "dashscope",
                "provider": runtime.get("id"),
            }

        meta = await _synthesize_plugin_tts(
            text=trimmed,
            dest=dest,
            voice=str(voice or extras.get("voice") or "").strip() or None,
            api_key=api_key,
            model=str(runtime.get("model") or ""),
        )
        return {
            "path": str(meta.get("path") or dest),
            "voice": meta.get("voice") or voice or "",
            "cloned": False,
            "model": meta.get("model"),
            "backend": meta.get("backend"),
            "provider": runtime.get("id"),
        }
    except TtsOpError:
        raise
    except (TtsSynthesisError, ValueError) as exc:
        raise TtsOpError(str(exc), code="synth_failed") from exc
