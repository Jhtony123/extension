"""Job op custom_generate: model_bus + http_json custom nodes."""
from __future__ import annotations

import mimetypes
from pathlib import Path
from typing import Any, Callable

from custom_nodes import get_spec
from http_generate import build_variables, run_http_generate
from job_common import _build_asset_generation, _insert_probed_asset, _parse_task_row_id
from job_generate import _dispatch_video_ops, _handle_image_generate, _handle_tts_generate
from storage import insert_task, update_task
from providers.credentials import resolve_provider_api_key
from providers.model_bus import list_merged_models


def _field_values(params: dict[str, Any]) -> dict[str, str]:
    raw = params.get("fieldValues") or params.get("field_values") or {}
    if not isinstance(raw, dict):
        return {}
    return {str(k): "" if v is None else str(v) for k, v in raw.items()}


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _pick_model(spec: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]:
    gen = _as_dict(spec.get("generate"))
    media = str(gen.get("media") or "image").strip()
    allow = _as_list(gen.get("allow_model_ids"))
    allow_ids = {str(x).strip() for x in allow if str(x).strip()}
    wanted = str(params.get("provider") or params.get("model_id") or "").strip()
    rows = [
        row
        for row in list_merged_models()
        if str(row.get("media") or "") == media
        and row.get("enabled") is not False
        and str(row.get("runtime") or "") == "bound"
        and (not allow_ids or str(row.get("id") or "") in allow_ids)
    ]
    if wanted:
        hit = next((row for row in rows if row.get("id") == wanted), None)
        if hit is None:
            raise ValueError(f"模型不可用: {wanted}")
        return hit
    if not rows:
        raise ValueError("没有可切换的已绑定模型")
    return rows[0]


def handle_custom_generate(
    params: dict[str, Any],
    progress: Callable[[int, str], None],
    ctx: dict[str, Any] | None = None,
) -> dict[str, Any]:
    ctx = ctx or {}
    type_id = str(params.get("type") or params.get("spec_type") or "").strip()
    spec = get_spec(type_id)
    if spec is None:
        return {"ok": False, "status": "failed", "message": f"自定义节点不存在: {type_id or '?'}"}
    gen = _as_dict(spec.get("generate"))
    backend = str(gen.get("backend") or "").strip().lower()
    media = str(gen.get("media") or "image").strip().lower()
    if backend == "comfyui":
        return {"ok": False, "status": "failed", "message": "Comfy 节点请走 comfy_generate"}
    try:
        model_row = _pick_model(spec, params)
    except ValueError as exc:
        progress(100, f"失败：{exc}")
        return {"ok": False, "status": "failed", "message": str(exc)}
    fields = _field_values(params)
    prompt = str(params.get("prompt") or fields.get("prompt") or "").strip()
    timeout_sec = int(gen.get("timeout_sec") or params.get("timeout_sec") or 600)
    if backend == "model_bus":
        forwarded = dict(params)
        forwarded["provider"] = model_row["id"]
        forwarded["prompt"] = prompt
        forwarded["parameters"] = {**_as_dict(params.get("parameters")), **fields}
        progress(10, f"模型总线: {model_row['id']}")
        if media == "video":
            forwarded["op"] = "video_generate"
            out = _dispatch_video_ops("video_generate", forwarded, progress, ctx)
            return out or {"ok": False, "status": "failed", "message": "视频生成未处理"}
        if media == "tts":
            return _handle_tts_generate(forwarded, progress, ctx)
        return _handle_image_generate(forwarded, progress, ctx)

    if backend != "http_json":
        return {"ok": False, "status": "failed", "message": f"不支持的 backend: {backend}"}
    http = _as_dict(gen.get("http"))
    slot = str(model_row.get("secret_slot") or "").strip()
    resolved = resolve_provider_api_key(slot) if slot else None
    secret = resolved.api_key if resolved else ""
    variables = build_variables(
        prompt=prompt,
        model=str(model_row.get("model") or model_row.get("id") or ""),
        secret=secret,
        endpoint=str(model_row.get("endpoint") or ""),
        field_values=fields,
    )
    progress(20, "请求生成接口…")
    try:
        filename, abs_path = run_http_generate(
            http,
            media=media,
            variables=variables,
            extra_hosts=list(http.get("allowed_hosts") or []),
            timeout_sec=timeout_sec,
            cancel_event=ctx.get("cancel_event") if isinstance(ctx, dict) else None,
            canvas_id=params.get("canvas_id"),
        )
    except ValueError as exc:
        progress(100, f"失败：{exc}")
        return {"ok": False, "status": "failed", "message": str(exc), "errors": [str(exc)]}
    except Exception as exc:  # noqa: BLE001
        progress(100, f"失败：{exc}")
        return {"ok": False, "status": "failed", "message": str(exc), "errors": [str(exc)]}

    mime = mimetypes.guess_type(filename)[0]
    media_kind = {"image": "image", "video": "video", "tts": "audio"}.get(media, "image")
    asset_id = _insert_probed_asset(
        local_path=abs_path,
        filename=filename,
        file_path=str(Path(abs_path)),
        mime_type=mime,
        ai_metadata=_build_asset_generation(
            {
                **params,
                "provider": str(model_row.get("id") or ""),
                "prompt": prompt,
            },
            node_type=type_id,
            prompt=prompt,
            media_kind=media_kind,
        ),
    )
    hid = _parse_task_row_id(params, "history_task_id", "task_row_id")
    task_fields = {
        "module": "custom_generate",
        "status": "done",
        "provider": str(model_row.get("id") or ""),
        "canvas_id": str(params.get("canvas_id") or ""),
        "canvas_node_id": str(params.get("canvas_node_id") or ""),
        "output_asset_ids": [asset_id],
        "prompt_used": prompt,
        "params_json": {"type": type_id, "backend": backend, "media": media},
    }
    if hid is not None:
        update_task(hid, **task_fields)
        history_id = hid
    else:
        history_id = insert_task(**task_fields)
    progress(100, "完成")
    return {
        "ok": True,
        "status": "success",
        "asset_id": asset_id,
        "output_asset_ids": [asset_id],
        "filename": filename,
        "file_path": abs_path,
        "files": [{"path": abs_path, "file_path": abs_path}],
        "provider": model_row.get("id"),
        "canvas_id": params.get("canvas_id"),
        "canvas_node_id": params.get("canvas_node_id"),
        "history_task_id": history_id,
        "message": "done",
        "row_count": 1,
    }


def dispatch_custom_generate(
    op: str,
    params: dict[str, Any],
    progress: Callable[[int, str], None],
    ctx: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    if op != "custom_generate":
        return None
    return handle_custom_generate(params, progress, ctx)
