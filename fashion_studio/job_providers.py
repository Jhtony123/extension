"""Provider settings / secrets / list / TTS preview Job ops."""
from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, Callable

from extensions.paths import plugin_files_dir
from providers import runninghub_client as rh
from providers.registry import ProviderRegistry
from providers.video_registry import VideoProviderRegistry

from job_common import (
    PLUGIN_NAME,
    _as_dict,
    _fashion_prompt_extend,
    _load_image_provider_block,
    _load_video_provider_block,
)


def _handle_list_providers(progress: Callable[[int, str], None]) -> dict[str, Any]:
    from providers.credentials import (
        logical_key_for_provider,
        resolve_provider_api_key,
    )

    progress(50, "读取供应商")
    block = _load_image_provider_block()
    providers_cfg = _as_dict(block.get("providers"))

    def _key_fields(provider_name: str, env_key: str) -> dict[str, Any]:
        logical = logical_key_for_provider(provider_name)
        if logical:
            resolved = resolve_provider_api_key(logical)
            return {
                "api_key_env": env_key,
                "api_key_logical": logical,
                "configured": bool(resolved.api_key),
                "api_key_configured": bool(resolved.api_key),
                "key_source": resolved.source,
                "key_hint": resolved.hint,
                "channel": resolved.channel,
            }
        return {
            "api_key_env": env_key,
            "api_key_logical": None,
            "configured": False,
            "api_key_configured": False,
            "key_source": "none",
            "key_hint": "",
            "channel": None,
        }

    def _bus_rows() -> dict[str, dict[str, Any]]:
        try:
            from providers.model_bus import list_public_models
        except Exception:  # noqa: BLE001
            return {}
        found: dict[str, dict[str, Any]] = {}
        for row in list_public_models().get("models") or []:
            if isinstance(row, dict):
                rid = str(row.get("id") or "").strip()
                if rid:
                    found[rid] = row
        return found

    def _extras_of(row: dict[str, Any]) -> dict[str, Any]:
        raw_extras = row.get("extras")
        if isinstance(raw_extras, dict):
            return raw_extras
        return {}

    def _bus_title(row: dict[str, Any], fallback: str) -> str:
        extras = _extras_of(row)
        custom = str(extras.get("display_name") or extras.get("title") or "").strip()
        if custom:
            return custom
        model = str(row.get("model") or "").strip()
        return model or fallback

    def _merge_bus(item: dict[str, Any], row: dict[str, Any]) -> dict[str, Any]:
        extras = _extras_of(row)
        title = _bus_title(row, str(item.get("label") or item.get("name") or ""))
        item["label"] = title
        item["display_name"] = title
        if row.get("model"):
            item["model"] = row.get("model")
            item["model_id"] = row.get("model")
        ui_raw = extras.get("ui_fields")
        input_raw = extras.get("inputs")
        ui_fields = ui_raw if isinstance(ui_raw, list) else []
        inputs = input_raw if isinstance(input_raw, dict) else {}
        if ui_fields:
            item["ui_fields"] = ui_fields
        if inputs:
            item["inputs"] = inputs
        if "enabled" in row:
            item["enabled"] = bool(row.get("enabled", True))
        return item

    bus_rows = _bus_rows()

    listed = []
    for name, p in ProviderRegistry._providers.items():
        caps = p.get_capabilities()
        cfg = _as_dict(providers_cfg.get(name))
        env_key = str(cfg.get("api_key_env") or "DASHSCOPE_API_KEY")
        bus = bus_rows.get(name)
        title = _bus_title(bus, str(caps.name or name)) if bus else str(caps.name or name)
        row = {
                "name": name,
                "label": title,
                "display_name": title,
                "model": caps.model_id,
                "model_id": caps.model_id,
                "media_kind": "image",
                "capabilities": [c.value for c in caps.capabilities],
                "supported_sizes": caps.supported_sizes,
                "max_reference_images": caps.max_reference_images,
                "prompt_language": caps.prompt_language,
                "notes": caps.notes,
                "enabled": bool(cfg.get("enabled", True)),
                **_key_fields(name, env_key),
            }
        if bus:
            row = _merge_bus(row, bus)
        listed.append(row)
    # 配置中未注册的也列出（runninghub 下方统一补一条，避免重复）
    for name, raw_cfg in providers_cfg.items():
        if name in ProviderRegistry._providers or name in bus_rows or not isinstance(raw_cfg, dict):
            continue
        if name == "runninghub":
            continue
        env_key = str(raw_cfg.get("api_key_env") or "")
        listed.append(
            {
                "name": name,
                "label": name,
                "display_name": name,
                "model": raw_cfg.get("model") or "",
                "model_id": raw_cfg.get("model") or "",
                "media_kind": "image",
                "capabilities": [],
                "supported_sizes": [],
                "max_reference_images": 0,
                "prompt_language": "",
                "notes": "未启用 / 未注册实现",
                "enabled": bool(raw_cfg.get("enabled", False)),
                **_key_fields(name, env_key),
            }
        )
    # RunningHub 状态行（去重：配置项与专用行只保留一条）
    listed = [p for p in listed if str(p.get("name") or "") != "runninghub"]
    listed.append(
        {
            "name": "runninghub",
            "label": "RunningHub AI 应用",
            "display_name": "RunningHub AI 应用",
            "model": "ai-app",
            "model_id": "ai-app",
            "media_kind": "image",
            "capabilities": ["workflow"],
            "supported_sizes": [],
            "max_reference_images": 8,
            "prompt_language": "zh",
            "notes": "画布 RunningHub 节点；可在插件设置单独配置 Key",
            "enabled": True,
            **_key_fields("runninghub", rh.API_KEY_ENV),
        }
    )
    # 视频供应商
    vblock = _load_video_provider_block()
    vcfg = _as_dict(vblock.get("providers"))
    for name, p in VideoProviderRegistry._providers.items():
        caps = p.get_capabilities()
        cfg = _as_dict(vcfg.get(name))
        env_key = str(cfg.get("api_key_env") or "DASHSCOPE_API_KEY")
        bus = bus_rows.get(name)
        title = _bus_title(bus, str(caps.name or name)) if bus else str(caps.name or name)
        row = {
                "name": name,
                "label": title,
                "display_name": title,
                "model": caps.model_id,
                "model_id": caps.model_id,
                "media_kind": "video",
                "capabilities": list(caps.modes or []),
                "supported_sizes": [],
                "max_reference_images": 10,
                "prompt_language": "zh",
                "notes": caps.notes,
                "enabled": bool(cfg.get("enabled", True)),
                **_key_fields(name, env_key),
            }
        if bus:
            row = _merge_bus(row, bus)
        listed.append(row)
    from providers.channel_bridge import canvas_default_provider
    try:
        from providers.model_bus import list_public_models

        seen = {str(p.get("name") or "") for p in listed}
        for row in list_public_models().get("models") or []:
            rid = str(row.get("id") or "")
            if not rid or rid in seen:
                continue
            extras = row.get("extras") if isinstance(row.get("extras"), dict) else {}
            title = (
                str(extras.get("display_name") or extras.get("title") or "").strip()
                or str(row.get("model") or rid)
            )
            ui_fields = extras.get("ui_fields") if isinstance(extras.get("ui_fields"), list) else []
            inputs = extras.get("inputs") if isinstance(extras.get("inputs"), dict) else {}
            listed.append(
                {
                    "name": rid,
                    "label": title,
                    "display_name": title,
                    "model": row.get("model") or "",
                    "model_id": row.get("model") or "",
                    "media_kind": row.get("media") or "image",
                    "ui_fields": ui_fields,
                    "inputs": inputs,
                    "capabilities": [],
                    "supported_sizes": [],
                    "max_reference_images": 0,
                    "prompt_language": "",
                    "notes": f"{row.get('adapter')} · {row.get('runtime')}",
                    "enabled": bool(row.get("enabled", True)),
                    "api_key_logical": row.get("secret_slot"),
                    "configured": bool(row.get("key_configured")),
                    "api_key_configured": bool(row.get("key_configured")),
                    "key_source": row.get("key_source") or "none",
                    "key_hint": row.get("key_hint") or "",
                    "channel": row.get("channel"),
                }
            )
            seen.add(rid)
    except Exception:  # noqa: BLE001
        pass

    progress(100, "完成")
    return {
        "ok": True,
        "status": "success",
        "default": canvas_default_provider("image"),
        "default_video": canvas_default_provider("video"),
        "default_tts": canvas_default_provider("tts"),
        "default_asr": canvas_default_provider("asr"),
        "providers": listed,
        "row_count": len(listed),
    }


def _handle_list_tts_voices(
    progress: Callable[[int, str], None],
    params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    import tts_ops

    refresh = bool((params or {}).get("refresh") or (params or {}).get("force"))
    progress(40, "更新 TTS 音色" if refresh else "读取 TTS 音色")
    try:
        provider = str((params or {}).get("provider") or "").strip()
        payload = asyncio.run(tts_ops.list_voices(refresh=refresh, provider_id=provider or None))
    except Exception as exc:  # noqa: BLE001
        progress(100, "失败")
        return {
            "ok": False,
            "status": "failed",
            "message": str(exc),
            "errors": [str(exc)],
        }
    progress(100, "完成")
    return payload


def _handle_tts_preview(
    progress: Callable[[int, str], None],
    params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    import tts_ops

    body = params or {}
    voice = str(body.get("voice") or "").strip() or None
    text = str(body.get("text") or body.get("prompt") or "").strip() or None
    progress(40, "合成试听")
    try:
        provider = str(body.get("provider") or "").strip() or None
        payload = asyncio.run(
            tts_ops.preview_voice(
                voice=voice,
                text=text,
                files_root=plugin_files_dir(PLUGIN_NAME),
                provider_id=provider,
            )
        )
    except Exception as exc:  # noqa: BLE001
        progress(100, "失败")
        return {
            "ok": False,
            "status": "failed",
            "message": str(exc),
            "errors": [str(exc)],
        }
    progress(100, "完成")
    return payload


def dispatch_settings_ops(
    op: str,
    params: dict[str, Any],
    progress: Callable[[int, str], None],
) -> dict[str, Any] | None:
    if op == "get_provider_secrets":
        from providers.credentials import list_secret_status

        progress(100, "完成")
        status = list_secret_status()
        return {
            "ok": True,
            "status": "success",
            "secrets": status,
            "row_count": len(status),
        }

    if op == "set_provider_secret":
        from providers.credentials import is_secret_slot, save_plugin_secret

        key = str(params.get("key") or "").strip()
        value = params.get("value")
        if not is_secret_slot(key):
            progress(100, "失败")
            return {
                "ok": False,
                "status": "failed",
                "message": f"未知逻辑键: {key!r}",
            }
        try:
            save_plugin_secret(key, None if value is None else str(value))
        except Exception as exc:  # noqa: BLE001
            progress(100, "失败")
            return {"ok": False, "status": "failed", "message": str(exc)}
        from providers.credentials import list_secret_status

        progress(100, "已保存")
        return {
            "ok": True,
            "status": "success",
            "key": key,
            "cleared": not str(value or "").strip(),
            "secrets": list_secret_status(),
        }

    if op == "get_plugin_settings":
        from providers.credentials import (
            PLUGIN_SETTING_KEYS,
            SETTING_COMFY_BASE_URL,
            SETTING_WAN_REGION,
            SETTING_WAN_WORKSPACE_ID,
            load_plugin_settings,
            resolve_wan_workspace,
        )

        settings = load_plugin_settings()
        vcfg = _as_dict(
            _as_dict(_load_video_provider_block().get("providers")).get(
                "bailian_wan3_video"
            )
        )
        ws, region = resolve_wan_workspace(
            config_workspace_id=str(vcfg.get("workspace_id") or "")
        )
        progress(100, "完成")
        return {
            "ok": True,
            "status": "success",
            "settings": settings,
            "wan_workspace_id": ws,
            "wan_region": region,
            "wan_workspace_from_plugin": bool(
                settings.get(SETTING_WAN_WORKSPACE_ID)
            ),
            "comfy_base_url": settings.get(SETTING_COMFY_BASE_URL, ""),
            "comfy_base_url_from_plugin": bool(settings.get(SETTING_COMFY_BASE_URL)),
            "keys": sorted(PLUGIN_SETTING_KEYS),
        }

    if op == "bind_library_root":
        from library_paths import bind_library_root, library_root

        try:
            out = bind_library_root(str(params.get("path") or ""))
        except Exception as exc:  # noqa: BLE001
            progress(100, "失败")
            return {"ok": False, "status": "failed", "message": str(exc)}
        progress(100, "已绑定")
        root = library_root()
        return {
            **out,
            "status": "success",
            "library_root": str(root) if root else "",
        }

    if op == "get_library_root":
        from library_paths import drop_unused_system_dirs, inbox_dir, library_root, recycle_orphan_thumbs

        root = library_root()
        if root is not None:
            try:
                drop_unused_system_dirs(root)
                recycle_orphan_thumbs(root)
            except Exception:
                import logging

                logging.getLogger("fashion_studio").exception(
                    "library_root cleanup failed"
                )
        progress(100, "完成")
        return {
            "ok": True,
            "status": "success",
            "bound": root is not None,
            "library_root": str(root) if root else "",
            "inbox": str(inbox_dir(create=False)) if root else "",
        }

    if op == "scan_library_root":
        from library_paths import scan_library_root

        try:
            out = scan_library_root()
        except Exception as exc:  # noqa: BLE001
            progress(100, "失败")
            return {"ok": False, "status": "failed", "message": str(exc)}
        progress(100, f"已扫描 {out.get('created') or 0}")
        return {**out, "status": "success"}

    if op == "reveal_library_path":
        from agent.utils.os_reveal import reveal_path_in_os
        from library_paths import library_root, path_is_allowed

        raw = str(params.get("path") or "").strip()
        target = Path(raw) if raw else library_root()
        if target is None:
            progress(100, "失败")
            return {"ok": False, "status": "failed", "message": "尚未绑定保存路径"}
        if not path_is_allowed(target) and target != library_root():
            progress(100, "失败")
            return {"ok": False, "status": "failed", "message": "路径不在已绑定目录内"}
        try:
            reveal_path_in_os(target)
        except Exception as exc:  # noqa: BLE001
            progress(100, "失败")
            return {"ok": False, "status": "failed", "message": str(exc)}
        progress(100, "已打开")
        return {"ok": True, "status": "success", "path": str(target)}

    if op == "set_plugin_setting":
        from providers.credentials import (
            PLUGIN_SETTING_KEYS,
            load_plugin_settings,
            save_plugin_setting,
        )

        key = str(params.get("key") or "").strip()
        value = params.get("value")
        allowed = set(PLUGIN_SETTING_KEYS)
        if key not in allowed:
            progress(100, "失败")
            return {
                "ok": False,
                "status": "failed",
                "message": f"未知设置项: {key!r}，可选 {sorted(allowed)}",
            }
        try:
            save_plugin_setting(key, None if value is None else str(value))
        except Exception as exc:  # noqa: BLE001
            progress(100, "失败")
            return {"ok": False, "status": "failed", "message": str(exc)}
        progress(100, "已保存")
        return {
            "ok": True,
            "status": "success",
            "key": key,
            "cleared": not str(value or "").strip(),
            "settings": load_plugin_settings(),
        }

    if op == "set_default_provider":
        from providers.model_bus import set_default_model

        media = str(params.get("media") or "image").strip() or "image"
        provider = str(params.get("provider") or "").strip()
        if not provider:
            progress(100, "失败")
            return {
                "ok": False,
                "status": "failed",
                "error_class": "invalid_schema",
                "message": "provider 不能为空",
            }
        try:
            out = set_default_model(media, provider)
        except ValueError as exc:
            progress(100, "失败")
            return {
                "ok": False,
                "status": "failed",
                "error_class": "invalid_schema",
                "message": str(exc),
            }
        except Exception as exc:  # noqa: BLE001
            progress(100, "失败")
            return {"ok": False, "status": "failed", "message": str(exc)}
        progress(100, "已保存")
        return {
            "ok": True,
            "status": "success",
            "media": media,
            "provider": provider,
            "effective_runtime": "plugin_settings",
            "drift_class": "none",
            **out,
        }

    if op == "list_providers":
        return _handle_list_providers(progress)
    if op == "list_tts_voices":
        return _handle_list_tts_voices(progress, params)
    if op == "tts_preview":
        return _handle_tts_preview(progress, params)
    if op == "test_provider":
        from providers.credentials import (
            logical_key_for_provider,
            resolve_provider_api_key,
        )

        from providers.channel_bridge import canvas_default_provider

        provider_name = str(
            params.get("provider") or canvas_default_provider("image")
        ).strip()
        if not provider_name:
            return {
                "ok": False,
                "status": "failed",
                "message": "未指定供应商",
            }
        progress(20, f"测试 {provider_name}")
        from providers.model_bus import get_model

        row = get_model(provider_name) or {}
        logical = str(row.get("secret_slot") or logical_key_for_provider(provider_name) or "")
        resolved = resolve_provider_api_key(logical) if logical else None
        key_ok = bool(getattr(resolved, "api_key", ""))
        if not key_ok:
            progress(100, "API Key 未配置")
            return {
                "ok": False,
                "status": "failed",
                "message": "未配置 API Key（请在插件设置中填写）",
                "api_key_configured": False,
                "key_source": getattr(resolved, "source", "none"),
            }
        progress(100, "连接检查完成")
        return {
            "ok": True,
            "status": "success",
            "message": "API Key 已配置",
            "api_key_configured": True,
            "key_source": getattr(resolved, "source", "plugin"),
            "channel": getattr(resolved, "channel", None),
            "provider": provider_name,
            "model": str(row.get("model") or ""),
        }

    # Prompt 增强：UI 对比用域扩展预览；真正出图时经 Provider 传 prompt_extend=true
    if op == "extend_prompt":
        original = str(params.get("prompt") or "").strip()
        if not original:
            progress(100, "prompt 为空")
            return {"ok": False, "status": "failed", "message": "prompt 不能为空"}
        progress(40, "扩展 Prompt…")
        enhanced = _fashion_prompt_extend(original)
        progress(100, "Prompt 已增强")
        return {
            "ok": True,
            "status": "success",
            "original_prompt": original,
            "enhanced_prompt": enhanced,
            "prompt_extend": True,
            "source": "fashion_domain_preview",
            "note": "出图时将向 qwen-image-3.0-pro 传递 parameters.prompt_extend=true",
            "row_count": 0,
            "message": "prompt extended",
        }

    return None
