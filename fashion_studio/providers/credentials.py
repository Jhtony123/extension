"""Fashion Studio 插件级 Provider API Key：仅本地 secrets + 前缀路由元数据。"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from extensions.paths import plugin_data_root

LOGICAL_DASHSCOPE = "dashscope"
LOGICAL_RUNNINGHUB = "runninghub"
LOGICAL_KEYS: tuple[str, ...] = (LOGICAL_DASHSCOPE, LOGICAL_RUNNINGHUB)
_SLOT_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")

Source = Literal["plugin", "global", "none"]
Channel = Literal["token_plan", "payg"]

_PROVIDER_LOGICAL: dict[str, str] = {
    "bailian_qwen_image_3_pro": LOGICAL_DASHSCOPE,
    "bailian_wan3_video": LOGICAL_DASHSCOPE,
    "runninghub": LOGICAL_RUNNINGHUB,
}

_MULTIMODAL_GEN_SUFFIX = "/services/aigc/multimodal-generation/generation"
_VIDEO_SYNTHESIS_SUFFIX = "/services/aigc/video-generation/video-synthesis"
_TASKS_SUFFIX = "/tasks"
_UPLOADS_SUFFIX = "/uploads"


@dataclass(frozen=True)
class ResolvedKey:
    api_key: str
    source: Source
    hint: str
    channel: Channel | None


def is_secret_slot(logical_key: str) -> bool:
    return bool(_SLOT_RE.match(str(logical_key or "").strip()))


def logical_key_for_provider(provider_name: str) -> str | None:
    name = (provider_name or "").strip()
    if name in _PROVIDER_LOGICAL:
        return _PROVIDER_LOGICAL[name]
    try:
        from .model_bus import get_model

        row = get_model(name)
        slot = str((row or {}).get("secret_slot") or "").strip()
        if slot:
            return slot
    except Exception:  # noqa: BLE001 — bus optional during early import
        pass
    if name.startswith("bailian_") or "qwen" in name or "wan" in name:
        return LOGICAL_DASHSCOPE
    if name == "runninghub" or name.startswith("rh_"):
        return LOGICAL_RUNNINGHUB
    return None


def secrets_path(*, plugin_name: str = "fashion_studio") -> Path:
    return plugin_data_root(plugin_name) / "secrets.json"


def settings_path(*, plugin_name: str = "fashion_studio") -> Path:
    return plugin_data_root(plugin_name) / "settings.json"


SETTING_WAN_WORKSPACE_ID = "wan_workspace_id"
SETTING_WAN_REGION = "wan_region"
SETTING_COMFY_BASE_URL = "comfy_base_url"
SETTING_IMAGE_DEFAULT = "image_default_provider"
SETTING_VIDEO_DEFAULT = "video_default_provider"
SETTING_TTS_DEFAULT = "tts_default_provider"
SETTING_ASR_DEFAULT = "asr_default_provider"
SETTING_LIBRARY_ROOT = "library_root"
SETTING_ASSETS_WIPED = "library_assets_wiped"
_DEFAULT_WAN_REGION = "cn-beijing"
PLUGIN_SETTING_KEYS = frozenset(
    {
        SETTING_WAN_WORKSPACE_ID,
        SETTING_WAN_REGION,
        SETTING_COMFY_BASE_URL,
        SETTING_IMAGE_DEFAULT,
        SETTING_VIDEO_DEFAULT,
        SETTING_TTS_DEFAULT,
        SETTING_ASR_DEFAULT,
        SETTING_LIBRARY_ROOT,
        SETTING_ASSETS_WIPED,
    }
)


def load_plugin_settings(*, plugin_name: str = "fashion_studio") -> dict[str, str]:
    path = settings_path(plugin_name=plugin_name)
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(raw, dict):
        return {}
    out: dict[str, str] = {}
    for key, val in raw.items():
        sk = str(key or "").strip()
        sv = str(val or "").strip()
        if sk and sv:
            out[sk] = sv
    return out


def save_plugin_setting(
    key: str,
    value: str | None,
    *,
    plugin_name: str = "fashion_studio",
) -> None:
    sk = str(key or "").strip()
    if not sk:
        raise ValueError("设置项 key 不能为空")
    current = load_plugin_settings(plugin_name=plugin_name)
    trimmed = str(value or "").strip()
    if trimmed:
        current[sk] = trimmed
    else:
        current.pop(sk, None)
    path = settings_path(plugin_name=plugin_name)
    path.parent.mkdir(parents=True, exist_ok=True)
    if current:
        path.write_text(
            json.dumps(current, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    elif path.is_file():
        path.unlink()


def resolve_wan_workspace(
    *,
    config_workspace_id: str = "",
    plugin_name: str = "fashion_studio",
) -> tuple[str, str]:
    """Return (workspace_id, region). Plugin settings override config.json."""
    settings = load_plugin_settings(plugin_name=plugin_name)
    ws = (
        settings.get(SETTING_WAN_WORKSPACE_ID, "").strip()
        or str(config_workspace_id or "").strip()
    )
    region = (
        settings.get(SETTING_WAN_REGION, "").strip()
        or _DEFAULT_WAN_REGION
    )
    return ws, region


def wan_maas_endpoints(workspace_id: str, region: str = _DEFAULT_WAN_REGION) -> tuple[str, str]:
    """Official wan3.0 hosts: https://{WorkspaceId}.{region}.maas.aliyuncs.com/..."""
    ws = str(workspace_id or "").strip()
    reg = str(region or _DEFAULT_WAN_REGION).strip() or _DEFAULT_WAN_REGION
    if not ws:
        return "", ""
    root = f"https://{ws}.{reg}.maas.aliyuncs.com/api/v1"
    return (
        f"{root}{_VIDEO_SYNTHESIS_SUFFIX}",
        f"{root}{_TASKS_SUFFIX}",
    )


def load_plugin_secrets(*, plugin_name: str = "fashion_studio") -> dict[str, str]:
    path = secrets_path(plugin_name=plugin_name)
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(raw, dict):
        return {}
    out: dict[str, str] = {}
    for key, val in raw.items():
        sk = str(key or "").strip()
        sv = str(val or "").strip()
        if is_secret_slot(sk) and sv:
            out[sk] = sv
    return out


def save_plugin_secret(
    logical_key: str,
    value: str | None,
    *,
    plugin_name: str = "fashion_studio",
) -> None:
    key = str(logical_key or "").strip()
    if not is_secret_slot(key):
        raise ValueError(f"未知逻辑键: {logical_key!r}")
    current = load_plugin_secrets(plugin_name=plugin_name)
    trimmed = str(value or "").strip()
    if trimmed:
        current[key] = trimmed
    else:
        current.pop(key, None)
    path = secrets_path(plugin_name=plugin_name)
    path.parent.mkdir(parents=True, exist_ok=True)
    if current:
        path.write_text(
            json.dumps(current, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    elif path.is_file():
        path.unlink()


def key_hint(api_key: str | None) -> str:
    key = (api_key or "").strip()
    if not key:
        return ""
    if len(key) <= 4:
        return "****"
    return f"…{key[-4:]}"


def _channel_for(api_key: str) -> Channel | None:
    if not (api_key or "").strip():
        return None
    try:
        from agent.config.dashscope_channel import is_token_plan_key
    except Exception:  # noqa: BLE001
        return "token_plan" if api_key.strip().startswith("sk-sp-") else "payg"
    return "token_plan" if is_token_plan_key(api_key) else "payg"


def resolve_provider_api_key(
    logical_key: str,
    *,
    plugin_name: str = "fashion_studio",
) -> ResolvedKey:
    """Plugin secrets only — never Settings Center / env (2026-09-09 L2)."""
    key_id = str(logical_key or "").strip()
    if not is_secret_slot(key_id):
        return ResolvedKey(api_key="", source="none", hint="", channel=None)

    plugin = load_plugin_secrets(plugin_name=plugin_name).get(key_id, "").strip()
    if plugin:
        return ResolvedKey(
            api_key=plugin,
            source="plugin",
            hint=key_hint(plugin),
            channel=_channel_for(plugin) if key_id == LOGICAL_DASHSCOPE else None,
        )

    return ResolvedKey(api_key="", source="none", hint="", channel=None)


def list_secret_status(*, plugin_name: str = "fashion_studio") -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    slots: set[str] = set[str](LOGICAL_KEYS)
    slots.update(load_plugin_secrets(plugin_name=plugin_name).keys())
    try:
        from .model_bus import list_merged_models

        for row in list_merged_models(plugin_name=plugin_name):
            slot = str(row.get("secret_slot") or "").strip()
            if slot:
                slots.add(slot)
    except Exception:  # noqa: BLE001
        pass
    for key in sorted(slots):
        resolved = resolve_provider_api_key(key, plugin_name=plugin_name)
        out[key] = {
            "configured": bool(resolved.api_key),
            "source": resolved.source,
            "hint": resolved.hint,
            "channel": resolved.channel,
            "plugin_configured": key in load_plugin_secrets(plugin_name=plugin_name),
        }
    return out


def dashscope_http_base(api_key: str | None) -> str:
    try:
        from agent.config.dashscope_channel import resolve_dashscope_http_base_url

        return resolve_dashscope_http_base_url(api_key)
    except Exception:  # noqa: BLE001
        if (api_key or "").strip().startswith("sk-sp-"):
            return "https://token-plan.cn-beijing.maas.aliyuncs.com/api/v1"
        return "https://dashscope.aliyuncs.com/api/v1"


def dashscope_multimodal_generation_url(api_key: str | None) -> str:
    return dashscope_http_base(api_key).rstrip("/") + _MULTIMODAL_GEN_SUFFIX


def dashscope_uploads_url(api_key: str | None) -> str:
    return dashscope_http_base(api_key).rstrip("/") + _UPLOADS_SUFFIX


def dashscope_video_synthesis_url(api_key: str | None) -> str:
    return dashscope_http_base(api_key).rstrip("/") + _VIDEO_SYNTHESIS_SUFFIX


def dashscope_tasks_base_url(api_key: str | None) -> str:
    return dashscope_http_base(api_key).rstrip("/") + _TASKS_SUFFIX


def is_default_dashscope_uploads_url(url: str | None) -> bool:
    u = (url or "").strip().lower()
    if not u:
        return True
    return u.endswith("/api/v1/uploads") and (
        "dashscope.aliyuncs.com" in u or "token-plan." in u or "maas.aliyuncs.com" in u
    )
