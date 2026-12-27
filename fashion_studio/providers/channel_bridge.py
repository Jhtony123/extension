"""Plugin-local canvas defaults: config.json + plugin settings only."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

from .credentials import (
    SETTING_ASR_DEFAULT,
    SETTING_IMAGE_DEFAULT,
    SETTING_TTS_DEFAULT,
    SETTING_VIDEO_DEFAULT,
    ResolvedKey,
    load_plugin_settings,
    logical_key_for_provider,
    resolve_provider_api_key,
)

Media = Literal["image", "video", "tts", "asr"]

_CONFIG_PATH = Path(__file__).resolve().parent.parent / "config.json"

_SETTING_KEY: dict[str, str] = {
    "image": SETTING_IMAGE_DEFAULT,
    "video": SETTING_VIDEO_DEFAULT,
    "tts": SETTING_TTS_DEFAULT,
    "asr": SETTING_ASR_DEFAULT,
}
_CONFIG_KEY: dict[str, str] = {
    "image": "image_provider",
    "video": "video_provider",
    "tts": "tts_provider",
    "asr": "asr_provider",
}


def _read_config() -> dict[str, Any]:
    try:
        raw = json.loads(_CONFIG_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return raw if isinstance(raw, dict) else {}


def _block_for(raw: dict[str, Any], key: str) -> dict[str, Any]:
    block = raw.get(key)
    if isinstance(block, dict):
        return block
    extras = raw.get("extras")
    if isinstance(extras, dict):
        nested = extras.get(key)
        if isinstance(nested, dict):
            return nested
    return {}


def _plugin_config_defaults() -> dict[str, str]:
    out: dict[str, str] = {}
    raw = _read_config()
    for media, key in _CONFIG_KEY.items():
        default = str(_block_for(raw, key).get("default") or "").strip()
        if default:
            out[media] = default
    return out


def canvas_default_provider(media: Media) -> str:
    kind = str(media or "").strip()
    setting_key = _SETTING_KEY.get(kind)
    if setting_key:
        try:
            override = str(load_plugin_settings().get(setting_key) or "").strip()
        except Exception:  # noqa: BLE001 — Job must not die if settings are unreadable
            override = ""
        if override:
            return override
    return _plugin_config_defaults().get(kind) or ""


def resolve_canvas_secret(provider_name: str) -> ResolvedKey:
    logical = logical_key_for_provider(provider_name)
    if not logical:
        return ResolvedKey(api_key="", source="none", hint="", channel=None)
    return resolve_provider_api_key(logical)
