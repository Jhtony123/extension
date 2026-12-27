"""Fashion Studio ASR: plugin-local model + plugin Key. Never reads Settings Center."""
from __future__ import annotations

from pathlib import Path
from typing import Any


class AsrOpError(RuntimeError):
    def __init__(self, message: str, *, code: str = "asr_failed"):
        super().__init__(message)
        self.code = code


def _plugin_asr_runtime() -> dict[str, Any]:
    from providers.model_bus import resolve_runtime

    return resolve_runtime("asr")


def require_plugin_asr_key() -> dict[str, Any]:
    runtime = _plugin_asr_runtime()
    if not str(runtime.get("api_key") or "").strip():
        raise AsrOpError("未配置百炼 API Key（请在插件设置中填写）", code="missing_key")
    return runtime


def _language_hints(runtime: dict[str, Any], override: list[str] | None) -> list[str] | None:
    if override:
        return [str(x).strip() for x in override if str(x).strip()]
    extras_raw = runtime.get("extras")
    extras: dict[str, Any] = {}
    if isinstance(extras_raw, dict):
        extras = extras_raw
    raw = extras.get("language_hints")
    if isinstance(raw, list):
        hints = [str(x).strip() for x in raw if str(x).strip()]
        return hints or None
    if isinstance(raw, str) and raw.strip():
        hints = [part.strip() for part in raw.split(",") if part.strip()]
        return hints or None
    return None


def transcribe_wav(
    wav_path: Path,
    *,
    language_hints: list[str] | None = None,
) -> dict[str, Any]:
    from agent.asr.agentscope_asr import transcribe_wav_dashscope
    from agent.asr.errors import AsrTranscriptionError

    src = Path(wav_path)
    if not src.is_file():
        raise AsrOpError("转写音频不存在", code="missing_audio")
    runtime = require_plugin_asr_key()
    try:
        segments = transcribe_wav_dashscope(
            src,
            model=str(runtime.get("model") or "") or None,
            api_key=str(runtime["api_key"]),
            language_hints=_language_hints(runtime, language_hints),
        )
    except AsrTranscriptionError as exc:
        raise AsrOpError(str(exc), code="transcribe_failed") from exc
    rows = []
    for item in segments:
        rows.append(
            {
                "text": getattr(item, "text", "") or "",
                "start": getattr(item, "start", None),
                "end": getattr(item, "end", None),
            }
        )
    text = "".join(str(row.get("text") or "") for row in rows).strip()
    return {
        "ok": True,
        "status": "success",
        "provider": runtime.get("id"),
        "model": runtime.get("model"),
        "segments": rows,
        "text": text,
        "row_count": len(rows),
    }
