"""Send a generate job from the model row's HTTP configuration.

Image, video, and speech rows use the same engine as Kling: ``extras.request``,
``extras.auth``, and ``extras.task`` describe the call. There is no separate
Qwen, Wan, or speech sender.
"""
from __future__ import annotations

from typing import Any

from providers.model_bus import get_model


def open_model(provider_name: str, media: str) -> str:
    """Return ``http_json`` when this row can send a request."""
    name = str(provider_name or "").strip()
    if not name:
        raise ValueError("未指定模型")
    row = get_model(name)
    if not isinstance(row, dict):
        raise ValueError(f"找不到模型 {name}")
    if row.get("enabled", True) is False:
        raise ValueError(f"模型 {name} 已停用")
    adapter = str(row.get("adapter") or "").strip()
    row_media = str(row.get("media") or "").strip().lower()
    wanted = "tts" if media == "tts" else media
    allowed = {"tts", "audio"} if wanted == "tts" else {wanted}
    if row_media and row_media not in allowed:
        raise ValueError(f"模型 {name} 的媒体类型是 {row_media or '未知'}，不能用于当前节点")
    if adapter != "http_json":
        raise ValueError(f"模型 {name} 还没有 HTTP 请求配置，请用 http_json 写上 endpoint 和 extras.request")
    extras_raw = row.get("extras")
    extras = extras_raw if isinstance(extras_raw, dict) else {}
    request_raw = extras.get("request")
    request = request_raw if isinstance(request_raw, dict) else {}
    if not request.get("body_template") and not request.get("body"):
        raise ValueError(f"模型 {name} 未配置 extras.request.body_template")
    if not str(row.get("endpoint") or request.get("url") or "").strip():
        raise ValueError(f"模型 {name} 未配置 endpoint")
    return "http_json"


def tts_runtime(provider_name: str) -> dict[str, Any]:
    """Key and model for a speech row. Synthesis itself is the HTTP body."""
    from providers.credentials import resolve_provider_api_key

    name = str(provider_name or "").strip()
    row = get_model(name)
    if not isinstance(row, dict):
        raise ValueError(f"找不到模型 {name}")
    slot = str(row.get("secret_slot") or "dashscope").strip()
    resolved = resolve_provider_api_key(slot) if slot else None
    api_key = str(getattr(resolved, "api_key", "") or "").strip()
    if not api_key:
        raise ValueError("未配置百炼 API Key（请在插件设置中填写）")
    extras = row.get("extras") if isinstance(row.get("extras"), dict) else {}
    return {
        "id": row.get("id") or name,
        "model": str(row.get("model") or ""),
        "api_key": api_key,
        "extras": extras,
    }
