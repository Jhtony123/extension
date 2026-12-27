"""Plugin-local model config bus: bundled config.json ∪ overlay models.json."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Literal

from extensions.paths import plugin_data_root

from .credentials import (
    LOGICAL_DASHSCOPE,
    LOGICAL_RUNNINGHUB,
    SETTING_ASR_DEFAULT,
    SETTING_IMAGE_DEFAULT,
    SETTING_TTS_DEFAULT,
    SETTING_VIDEO_DEFAULT,
    ResolvedKey,
    load_plugin_settings,
    resolve_provider_api_key,
    save_plugin_secret,
    save_plugin_setting,
)

Media = Literal["image", "video", "tts", "asr"]
Origin = Literal["preset", "user"]
ALLOWED_MEDIA = frozenset({"image", "video", "tts", "asr"})
_SETTING_BY_MEDIA: dict[str, str] = {
    "image": SETTING_IMAGE_DEFAULT,
    "video": SETTING_VIDEO_DEFAULT,
    "tts": SETTING_TTS_DEFAULT,
    "asr": SETTING_ASR_DEFAULT,
}

_PLUGIN_DIR = Path(__file__).resolve().parent.parent
_CONFIG_PATH = _PLUGIN_DIR / "config.json"
_ID_RE = re.compile(r"^[a-z][a-z0-9_]{2,63}$")
_SLOT_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
_OVERLAY_MAX_MODELS = 128

ADAPTERS: dict[str, dict[str, Any]] = {
    "dashscope_aigc": {
        "id": "dashscope_aigc",
        "label": "阿里百炼 AIGC",
        "media": ["image", "video"],
        "secret_slot_default": LOGICAL_DASHSCOPE,
        "secret_required": True,
        "runtime": "bound",
        "fields": [
            {"id": "model", "required": True, "label": "型号"},
            {"id": "endpoint", "required": False, "label": "覆盖 URL"},
            {
                "id": "extras.workspace_id",
                "required": False,
                "label": "万相 WorkspaceId",
                "when_media": "video",
            },
        ],
        "example": {
            "id": "user_qwen_plus",
            "media": "image",
            "adapter": "dashscope_aigc",
            "model": "qwen-image-plus",
        },
    },
    "dashscope_tts": {
        "id": "dashscope_tts",
        "label": "阿里百炼 TTS",
        "media": ["tts"],
        "secret_slot_default": LOGICAL_DASHSCOPE,
        "secret_required": True,
        "runtime": "bound",
        "fields": [
            {"id": "model", "required": True, "label": "型号"},
            {"id": "extras.voice", "required": False, "label": "默认音色"},
            {
                "id": "extras.clone_target_model",
                "required": False,
                "label": "声音复刻目标型号",
            },
        ],
        "example": {
            "id": "user_qwen_tts",
            "media": "tts",
            "adapter": "dashscope_tts",
            "model": "qwen-audio-3.1-tts-flash",
        },
    },
    "dashscope_asr": {
        "id": "dashscope_asr",
        "label": "阿里百炼 ASR",
        "media": ["asr"],
        "secret_slot_default": LOGICAL_DASHSCOPE,
        "secret_required": True,
        "runtime": "bound",
        "fields": [
            {"id": "model", "required": True, "label": "型号"},
            {
                "id": "extras.language_hints",
                "required": False,
                "label": "语言提示（如 zh / en）",
            },
        ],
        "example": {
            "id": "user_paraformer",
            "media": "asr",
            "adapter": "dashscope_asr",
            "model": "qwen-audio-3.1-asr-flash-streaming",
        },
    },
    "runninghub": {
        "id": "runninghub",
        "label": "RunningHub",
        "media": ["image"],
        "secret_slot_default": LOGICAL_RUNNINGHUB,
        "secret_required": True,
        "runtime": "bound",
        "fields": [{"id": "model", "required": False, "label": "应用类型"}],
        "example": {
            "id": "runninghub",
            "media": "image",
            "adapter": "runninghub",
            "model": "ai-app",
        },
    },
    "comfyui": {
        "id": "comfyui",
        "label": "本机 ComfyUI",
        "media": ["image", "video"],
        "secret_slot_default": "",
        "secret_required": False,
        "runtime": "bound",
        "fields": [
            {"id": "extras.base_url", "required": False, "label": "Comfy 地址"},
        ],
        "example": {
            "id": "user_local_comfy",
            "media": "image",
            "adapter": "comfyui",
            "model": "workflow",
            "extras": {"base_url": "http://127.0.0.1:8188"},
        },
    },
    "http_json": {
        "id": "http_json",
        "label": "通用 HTTP JSON",
        "media": ["image", "video", "tts"],
        "secret_slot_default": "",
        "secret_required": False,
        "runtime": "bound",
        "fields": [
            {"id": "model", "required": True, "label": "型号"},
            {"id": "endpoint", "required": True, "label": "接口 URL 前缀"},
            {"id": "secret_slot", "required": False, "label": "密钥槽"},
        ],
        "example": {
            "id": "user_http_img",
            "media": "image",
            "adapter": "http_json",
            "model": "vendor-model",
            "endpoint": "https://api.example.com/v1",
            "secret_slot": "vendor_key",
        },
    },
}

_PRESET_ADAPTER: dict[str, str] = {
    "bailian_qwen_image_3_pro": "dashscope_aigc",
    "bailian_wan3_video": "dashscope_aigc",
    "runninghub": "runninghub",
    "qwen_audio_tts_plus": "dashscope_tts",
    "paraformer_realtime_v2": "dashscope_asr",
}


def models_overlay_path(*, plugin_name: str = "fashion_studio") -> Path:
    return plugin_data_root(plugin_name) / "models.json"


def model_schema() -> dict[str, Any]:
    return {
        "version": 1,
        "can_write_secret": True,
        "id_pattern": _ID_RE.pattern,
        "media": ["image", "video", "tts", "asr"],
        "adapters": [dict(spec) for spec in ADAPTERS.values()],
        "notes": [
            "密钥只写插件 secrets.json，不读设置中心。",
            "回显只有 key_configured / key_hint，不含明文。",
            "未知 adapter 可入库，runtime=registered_unbound，不能设为默认。",
            "ui_fields 枚举用 type=select。options 为字符串或 {label, value}；default 写 value，不写选项对象。",
        ],
    }


def _read_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return raw if isinstance(raw, dict) else {}


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _config_block(key: str) -> dict[str, Any]:
    raw = _read_json(_CONFIG_PATH)
    block = raw.get(key)
    if not isinstance(block, dict):
        extras = raw.get("extras") if isinstance(raw.get("extras"), dict) else {}
        block = extras.get(key) if isinstance(extras, dict) else None
    return dict(block) if isinstance(block, dict) else {}


def _infer_adapter(row_id: str, media: str, raw: dict[str, Any]) -> str:
    hinted = str(raw.get("adapter") or "").strip()
    if hinted:
        return hinted
    if row_id in _PRESET_ADAPTER:
        return _PRESET_ADAPTER[row_id]
    if media == "tts":
        return "dashscope_tts"
    if media == "asr":
        return "dashscope_asr"
    if row_id.startswith("bailian_") or "qwen" in row_id or "wan" in row_id:
        return "dashscope_aigc"
    if "runninghub" in row_id or "rh" == row_id:
        return "runninghub"
    if "comfy" in row_id:
        return "comfyui"
    return "unknown"


def _infer_secret_slot(adapter: str, raw: dict[str, Any]) -> str:
    slot = str(raw.get("secret_slot") or raw.get("api_key_logical") or "").strip()
    if slot:
        return slot
    spec = ADAPTERS.get(adapter) or {}
    return str(spec.get("secret_slot_default") or "")


def _runtime_for(adapter: str) -> str:
    spec = ADAPTERS.get(adapter)
    if spec and spec.get("runtime") == "bound":
        return "bound"
    return "registered_unbound"


def _normalize_row(
    raw: dict[str, Any],
    *,
    origin: Origin,
    media_hint: str = "",
) -> dict[str, Any]:
    rid = str(raw.get("id") or "").strip()
    if not _ID_RE.match(rid):
        raise ValueError(f"非法模型 id: {rid or '空'}")
    media = str(raw.get("media") or media_hint or "image").strip()
    if media not in ALLOWED_MEDIA:
        raise ValueError(f"非法 media: {media}")
    adapter = _infer_adapter(rid, media, raw)
    extras = raw.get("extras")
    extras_d = dict(extras) if isinstance(extras, dict) else {}
    ws = str(raw.get("workspace_id") or extras_d.get("workspace_id") or "").strip()
    if ws:
        extras_d["workspace_id"] = ws
    for key in (
        "upload_policy_url",
        "poll_interval_sec",
        "poll_timeout_sec",
        "task_query_base",
        "request_timeout_sec",
    ):
        if raw.get(key) not in (None, "") and key not in extras_d:
            extras_d[key] = raw.get(key)
    base_url = str(raw.get("base_url") or extras_d.get("base_url") or "").strip()
    if base_url:
        extras_d["base_url"] = base_url
    voice = str(raw.get("voice") or extras_d.get("voice") or "").strip()
    if voice:
        extras_d["voice"] = voice
    clone_target = str(
        raw.get("clone_target_model") or extras_d.get("clone_target_model") or ""
    ).strip()
    if clone_target:
        extras_d["clone_target_model"] = clone_target
    hints = raw.get("language_hints")
    if hints is None:
        hints = extras_d.get("language_hints")
    if isinstance(hints, list):
        extras_d["language_hints"] = [str(x).strip() for x in hints if str(x).strip()]
    elif isinstance(hints, str) and hints.strip():
        extras_d["language_hints"] = [part.strip() for part in hints.split(",") if part.strip()]
    enabled = raw.get("enabled")
    return {
        "id": rid,
        "origin": origin,
        "media": media,
        "adapter": adapter,
        "model": str(raw.get("model") or rid),
        "endpoint": str(raw.get("endpoint") or "").strip(),
        "enabled": True if enabled is None else bool(enabled),
        "secret_slot": _infer_secret_slot(adapter, raw),
        "extras": extras_d,
        "runtime": _runtime_for(adapter),
    }


def _bundled_models() -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for media, key in (
        ("image", "image_provider"),
        ("video", "video_provider"),
        ("tts", "tts_provider"),
        ("asr", "asr_provider"),
    ):
        block = _config_block(key)
        raw_providers = block.get("providers")
        providers: dict[str, Any] = {}
        if isinstance(raw_providers, dict):
            providers = raw_providers
        for pid, raw in providers.items():
            if not isinstance(raw, dict):
                continue
            row = {"id": pid, **raw}
            try:
                out.append(_normalize_row(row, origin="preset", media_hint=media))
            except ValueError:
                continue
    return out


def _load_overlay(*, plugin_name: str = "fashion_studio") -> list[dict[str, Any]]:
    raw = _read_json(models_overlay_path(plugin_name=plugin_name))
    items = raw.get("models")
    if not isinstance(items, list):
        return []
    out: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        try:
            origin = item.get("origin")
            out.append(
                _normalize_row(
                    item,
                    origin="preset" if origin == "preset" else "user",
                )
            )
        except ValueError:
            continue
    return out


def _save_overlay(rows: list[dict[str, Any]], *, plugin_name: str = "fashion_studio") -> None:
    slim = []
    for row in rows:
        slim.append(
            {
                "id": row["id"],
                "origin": row.get("origin") or "user",
                "media": row["media"],
                "adapter": row["adapter"],
                "model": row.get("model") or "",
                "endpoint": row.get("endpoint") or "",
                "enabled": bool(row.get("enabled", True)),
                "secret_slot": row.get("secret_slot") or "",
                "extras": row.get("extras") or {},
            }
        )
    _write_json(
        models_overlay_path(plugin_name=plugin_name),
        {"version": 1, "models": slim},
    )


_REQUEST_EXTRA_KEYS = ("request", "auth", "task", "response", "inputs", "upload", "ui_fields")


def _merge_preset_row(base: dict[str, Any], row: dict[str, Any]) -> dict[str, Any]:
    """Overlay edits a preset, but a row without an HTTP body keeps the bundled request."""
    keep = dict(base)
    overlay_raw = row.get("extras")
    overlay_extras = overlay_raw if isinstance(overlay_raw, dict) else {}
    base_raw = keep.get("extras")
    base_extras = base_raw if isinstance(base_raw, dict) else {}
    bundled_request = isinstance(base_extras.get("request"), dict)
    if bundled_request and not isinstance(overlay_extras.get("request"), dict):
        extras = dict(base_extras)
        for key, value in overlay_extras.items():
            if key not in _REQUEST_EXTRA_KEYS:
                extras[key] = value
        keep["extras"] = extras
        for field in ("model", "endpoint", "enabled", "secret_slot", "media"):
            if row.get(field) not in (None, ""):
                keep[field] = row[field]
    else:
        for field in ("model", "endpoint", "enabled", "secret_slot", "extras", "adapter", "media"):
            if field in row:
                keep[field] = row[field]
    keep["origin"] = "preset"
    keep["runtime"] = _runtime_for(str(keep.get("adapter") or ""))
    return keep


def list_merged_models(*, plugin_name: str = "fashion_studio") -> list[dict[str, Any]]:
    merged: dict[str, dict[str, Any]] = {}
    for row in _bundled_models():
        merged[row["id"]] = row
    for row in _load_overlay(plugin_name=plugin_name):
        base = merged.get(row["id"])
        if base and base.get("origin") == "preset":
            merged[row["id"]] = _merge_preset_row(base, row)
        else:
            merged[row["id"]] = {**row, "origin": "user"}
    return [_upgrade_known_media_preset(row) for row in merged.values()]


def _upgrade_known_media_preset(row: dict[str, Any]) -> dict[str, Any]:
    """Keep bundled speech presets on the current Bailian wire model.

    A saved overlay can still name Qwen-Audio 3.0 Plus or Paraformer realtime.
    Those voices and protocols are not interchangeable with the 3.1 replacements.
    """
    rid = str(row.get("id") or "")
    model = str(row.get("model") or "")
    if rid == "qwen_audio_tts_plus" and model in {
        "qwen-audio-3.0-tts-plus",
        "qwen-audio-3.0-tts",
        "qwen-audio-3.1-tts-plus",
    }:
        upgraded = dict(row)
        upgraded["model"] = "qwen-audio-3.1-tts-flash"
        extras = upgraded.get("extras")
        if isinstance(extras, dict) and str(extras.get("display_name") or "").startswith("千问音频 3."):
            extras = dict(extras)
            extras["display_name"] = "千问音频 3.1 TTS Flash"
            upgraded["extras"] = extras
        return upgraded
    if rid == "paraformer_realtime_v2" and model == "paraformer-realtime-v2":
        upgraded = dict(row)
        upgraded["model"] = "qwen-audio-3.1-asr-flash-streaming"
        return upgraded
    return row


def get_model(model_id: str, *, plugin_name: str = "fashion_studio") -> dict[str, Any] | None:
    rid = str(model_id or "").strip()
    for row in list_merged_models(plugin_name=plugin_name):
        if row["id"] == rid:
            return row
    return None


def _public_row(row: dict[str, Any], *, plugin_name: str = "fashion_studio") -> dict[str, Any]:
    slot = str(row.get("secret_slot") or "").strip()
    resolved = resolve_provider_api_key(slot, plugin_name=plugin_name) if slot else None
    out = dict(row)
    out["key_configured"] = bool(resolved and resolved.api_key)
    out["key_hint"] = resolved.hint if resolved else ""
    out["key_source"] = resolved.source if resolved else "none"
    out["channel"] = resolved.channel if resolved else None
    return out


def list_public_models(*, plugin_name: str = "fashion_studio") -> dict[str, Any]:
    models = [
        _public_row(row, plugin_name=plugin_name)
        for row in list_merged_models(plugin_name=plugin_name)
    ]
    return {
        "ok": True,
        "models": models,
        "default": canvas_default_id("image", plugin_name=plugin_name),
        "default_video": canvas_default_id("video", plugin_name=plugin_name),
        "default_tts": canvas_default_id("tts", plugin_name=plugin_name),
        "default_asr": canvas_default_id("asr", plugin_name=plugin_name),
        "row_count": len(models),
    }


def upsert_model(payload: dict[str, Any], *, plugin_name: str = "fashion_studio") -> dict[str, Any]:
    incoming = _normalize_row(payload, origin="user")
    spec = ADAPTERS.get(incoming["adapter"])
    if spec and incoming["media"] not in spec.get("media", []):
        raise ValueError(
            f"adapter {incoming['adapter']} 不支持 media={incoming['media']}"
        )
    if spec:
        for field in spec.get("fields") or []:
            if not field.get("required"):
                continue
            when = field.get("when_media")
            if when and when != incoming["media"]:
                continue
            fid = str(field.get("id") or "")
            if fid == "model" and not incoming.get("model"):
                raise ValueError("model 必填")
    existing = get_model(incoming["id"], plugin_name=plugin_name)
    if existing and existing.get("origin") == "preset":
        incoming["origin"] = "preset"
    overlay = [
        row
        for row in _load_overlay(plugin_name=plugin_name)
        if row["id"] != incoming["id"]
    ]
    if len(overlay) >= _OVERLAY_MAX_MODELS:
        raise ValueError(f"用户模型超过上限 {_OVERLAY_MAX_MODELS}")
    overlay.append(incoming)
    _save_overlay(overlay, plugin_name=plugin_name)
    saved = get_model(incoming["id"], plugin_name=plugin_name)
    if saved is None:
        raise ValueError("保存后读回失败")
    return saved


def _secret_slot_in_use(slot: str, *, plugin_name: str) -> bool:
    for row in list_merged_models(plugin_name=plugin_name):
        if str(row.get("secret_slot") or "").strip() == slot:
            return True
    return False


def remove_model(model_id: str, *, plugin_name: str = "fashion_studio") -> bool:
    rid = str(model_id or "").strip()
    current = get_model(rid, plugin_name=plugin_name)
    if current is None:
        return False
    if current.get("origin") == "preset":
        raise ValueError("不能删除预置模型（preset）")
    slot = str(current.get("secret_slot") or "").strip()
    overlay = [
        row for row in _load_overlay(plugin_name=plugin_name) if row["id"] != rid
    ]
    _save_overlay(overlay, plugin_name=plugin_name)
    # 下线：没有其它模型再用这个槽时，设置里的 API Key 一并去掉。
    if slot and not _secret_slot_in_use(slot, plugin_name=plugin_name):
        from .credentials import save_plugin_secret

        save_plugin_secret(slot, "", plugin_name=plugin_name)
    return True


def canvas_default_id(media: Media, *, plugin_name: str = "fashion_studio") -> str:
    from .channel_bridge import canvas_default_provider

    return canvas_default_provider(media)  # type: ignore[arg-type]


def set_default_model(
    media: str,
    model_id: str,
    *,
    plugin_name: str = "fashion_studio",
) -> dict[str, Any]:
    kind = str(media or "").strip()
    if kind not in ALLOWED_MEDIA:
        raise ValueError("media 必须是 image / video / tts / asr")
    row = get_model(model_id, plugin_name=plugin_name)
    if row is None:
        raise ValueError(f"找不到模型 {model_id}")
    if row.get("media") != kind:
        raise ValueError(f"模型 {model_id} 的 media 是 {row.get('media')}，不是 {kind}")
    if row.get("runtime") != "bound":
        raise ValueError(f"模型 {model_id} 尚未接通（runtime=unbound），不能设为默认")
    if row.get("enabled") is False:
        raise ValueError(f"模型 {model_id} 已禁用")
    key = _SETTING_BY_MEDIA[kind]
    save_plugin_setting(key, row["id"], plugin_name=plugin_name)
    return {
        "ok": True,
        "media": kind,
        "id": row["id"],
        "default": canvas_default_id("image", plugin_name=plugin_name),
        "default_video": canvas_default_id("video", plugin_name=plugin_name),
        "default_tts": canvas_default_id("tts", plugin_name=plugin_name),
        "default_asr": canvas_default_id("asr", plugin_name=plugin_name),
        "settings": load_plugin_settings(plugin_name=plugin_name),
    }


def resolve_runtime(
    media: str,
    *,
    plugin_name: str = "fashion_studio",
) -> dict[str, Any]:
    """Resolve the plugin default row + secret for a media kind. Never reads Settings Center."""
    kind = str(media or "").strip()
    if kind not in ALLOWED_MEDIA:
        raise ValueError("media 必须是 image / video / tts / asr")
    mid = canvas_default_id(kind, plugin_name=plugin_name)  # type: ignore[arg-type]
    row = get_model(mid, plugin_name=plugin_name)
    if row is None:
        raise ValueError(f"未配置 {kind} 模型")
    if row.get("enabled") is False:
        raise ValueError(f"模型 {mid} 已禁用")
    if row.get("runtime") != "bound":
        raise ValueError(f"模型 {mid} 尚未接通（runtime=unbound）")
    slot = str(row.get("secret_slot") or "").strip()
    resolved = (
        resolve_provider_api_key(slot, plugin_name=plugin_name)
        if slot
        else ResolvedKey(api_key="", source="none", hint="", channel=None)
    )
    extras_raw = row.get("extras")
    extras: dict[str, Any] = {}
    if isinstance(extras_raw, dict):
        extras = extras_raw
    return {
        "id": row["id"],
        "media": kind,
        "adapter": row.get("adapter") or "",
        "model": str(row.get("model") or ""),
        "endpoint": str(row.get("endpoint") or ""),
        "extras": extras,
        "secret_slot": slot,
        "api_key": resolved.api_key,
        "key_source": resolved.source,
        "key_hint": resolved.hint,
        "channel": resolved.channel,
        "row": row,
    }


def set_model_secret(
    secret_slot: str,
    value: str | None,
    *,
    plugin_name: str = "fashion_studio",
) -> dict[str, Any]:
    slot = str(secret_slot or "").strip()
    if not _SLOT_RE.match(slot):
        raise ValueError(f"非法 secret_slot: {secret_slot!r}")
    save_plugin_secret(slot, value, plugin_name=plugin_name)
    resolved = resolve_provider_api_key(slot, plugin_name=plugin_name)
    return {
        "ok": True,
        "secret_slot": slot,
        "cleared": not str(value or "").strip(),
        "configured": bool(resolved.api_key),
        "key_hint": resolved.hint,
        "source": resolved.source,
        "channel": resolved.channel,
    }


def row_to_provider_cfg(row: dict[str, Any]) -> dict[str, Any]:
    extras_raw = row.get("extras")
    extras: dict[str, Any] = {}
    if isinstance(extras_raw, dict):
        extras = extras_raw
    cfg: dict[str, Any] = {
        "enabled": bool(row.get("enabled", True)),
        "model": str(row.get("model") or ""),
        "endpoint": str(row.get("endpoint") or ""),
        "workspace_id": str(extras.get("workspace_id") or ""),
        "base_url": str(extras.get("base_url") or ""),
    }
    for key in (
        "upload_policy_url",
        "poll_interval_sec",
        "poll_timeout_sec",
        "task_query_base",
        "request_timeout_sec",
    ):
        if extras.get(key) not in (None, ""):
            cfg[key] = extras.get(key)
    return cfg
