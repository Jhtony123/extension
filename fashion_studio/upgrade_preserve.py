"""Salvage user model rows + defaults from the old package before store swap.

User overlay already lives in data/extensions/fashion_studio/
(models.json / settings.json / secrets.json / custom_node/). This hook also
harvests anything still written into the *old* package ``config.json``
(legacy in-tree edits) without overwriting an existing overlay row.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

_MEDIA_BLOCKS = (
    ("image", "image_provider", "image_default_provider"),
    ("video", "video_provider", "video_default_provider"),
    ("tts", "tts_provider", "tts_default_provider"),
    ("asr", "asr_provider", "asr_default_provider"),
)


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


def _block(raw: dict[str, Any], key: str) -> dict[str, Any]:
    block = raw.get(key)
    if isinstance(block, dict):
        return block
    extras = raw.get("extras")
    if isinstance(extras, dict):
        nested = extras.get(key)
        if isinstance(nested, dict):
            return nested
    return {}


def _providers(block: dict[str, Any]) -> dict[str, dict[str, Any]]:
    raw = block.get("providers")
    if not isinstance(raw, dict):
        return {}
    out: dict[str, dict[str, Any]] = {}
    for pid, row in raw.items():
        rid = str(pid or "").strip()
        if rid and isinstance(row, dict):
            out[rid] = dict(row)
    return out


def _row_fingerprint(row: dict[str, Any]) -> str:
    keys = ("model", "endpoint", "enabled", "adapter", "workspace_id", "base_url")
    slim = {k: row.get(k) for k in keys}
    extras = row.get("extras")
    if isinstance(extras, dict):
        slim["extras"] = extras
    return json.dumps(slim, sort_keys=True, ensure_ascii=False)


def _load_overlay_models(path: Path) -> list[dict[str, Any]]:
    raw = _read_json(path)
    items = raw.get("models")
    if not isinstance(items, list):
        return []
    return [item for item in items if isinstance(item, dict) and str(item.get("id") or "").strip()]


def _save_overlay_models(path: Path, rows: list[dict[str, Any]]) -> None:
    _write_json(path, {"version": 1, "models": rows})


def harvest_config_models(
    *,
    old_config: Path,
    new_config: Path,
    overlay_path: Path,
) -> list[str]:
    """Append old-only / old-changed providers into models.json. Existing ids win."""
    old_raw = _read_json(old_config)
    new_raw = _read_json(new_config)
    overlay = _load_overlay_models(overlay_path)
    have = {str(row.get("id") or "").strip() for row in overlay}
    added: list[str] = []
    for media, key, _setting in _MEDIA_BLOCKS:
        old_p = _providers(_block(old_raw, key))
        new_p = _providers(_block(new_raw, key))
        for pid, row in old_p.items():
            if pid in have:
                continue
            bundled = new_p.get(pid)
            if bundled is not None and _row_fingerprint(row) == _row_fingerprint(bundled):
                continue
            origin = "preset" if bundled is not None else "user"
            overlay.append(
                {
                    "id": pid,
                    "origin": origin,
                    "media": media,
                    "adapter": str(row.get("adapter") or ""),
                    "model": str(row.get("model") or pid),
                    "endpoint": str(row.get("endpoint") or ""),
                    "enabled": True if row.get("enabled") is None else bool(row.get("enabled")),
                    "secret_slot": str(row.get("secret_slot") or row.get("api_key_logical") or ""),
                    "extras": dict(row.get("extras") or {}) if isinstance(row.get("extras"), dict) else {},
                }
            )
            have.add(pid)
            added.append(pid)
    if added:
        _save_overlay_models(overlay_path, overlay)
    return added


def harvest_config_defaults(
    *,
    old_config: Path,
    new_config: Path,
    settings_path: Path,
) -> list[str]:
    """If the old package default differs and settings.json has no value, keep the old default."""
    old_raw = _read_json(old_config)
    new_raw = _read_json(new_config)
    settings = _read_json(settings_path)
    changed: list[str] = []
    for _media, key, setting_key in _MEDIA_BLOCKS:
        if str(settings.get(setting_key) or "").strip():
            continue
        old_default = str(_block(old_raw, key).get("default") or "").strip()
        new_default = str(_block(new_raw, key).get("default") or "").strip()
        if old_default and old_default != new_default:
            settings[setting_key] = old_default
            changed.append(setting_key)
    if changed:
        _write_json(settings_path, settings)
    return changed


def preserve_before_swap(
    *,
    old_plugin: Path,
    new_plugin: Path,
    data_root: Path,
) -> dict[str, Any]:
    models = harvest_config_models(
        old_config=old_plugin / "config.json",
        new_config=new_plugin / "config.json",
        overlay_path=data_root / "models.json",
    )
    defaults = harvest_config_defaults(
        old_config=old_plugin / "config.json",
        new_config=new_plugin / "config.json",
        settings_path=data_root / "settings.json",
    )
    return {"models": models, "defaults": defaults}


def preserve_on_boot(*, plugin_dir: Path, data_root: Path) -> dict[str, Any]:
    """Copy leftover in-tree overlays/custom_node into data/ (never overwrite)."""
    from extensions.preserve_user_data import copy_custom_nodes, merge_overlay_json

    return {
        "overlay": merge_overlay_json(plugin_dir, data_root),
        "custom_nodes": copy_custom_nodes(plugin_dir, data_root),
    }
