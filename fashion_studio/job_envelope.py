"""Pure Job Envelope v1 builders for the MCP admission face.

Callers still pass the dict to `_start_extension_job`. This module does not
start jobs, dispatch ops, or talk to the UI gate.
"""
from __future__ import annotations

from typing import Any


def build_ai_generate_job_params(
    canvas_id: int,
    node_id: str,
    *,
    prompt: str,
    data: dict[str, Any],
    asset_ids: list[int],
) -> dict[str, Any]:
    params: dict[str, Any] = {
        "module": str(data.get("module") or "edit").strip() or "edit",
        "prompt": prompt,
        "asset_ids": list(asset_ids),
        "reference_media": [
            {"asset_id": aid, "media_kind": "image"} for aid in asset_ids if aid > 0
        ],
        "size": str(data.get("size") or "1024*1024"),
        "count": 1,
        "batch": False,
        "prompt_extend": True,
        "canvas_id": int(canvas_id),
        "canvas_node_id": str(node_id),
        "node_type": "aiGenerate",
    }
    provider = str(data.get("provider") or "").strip()
    if provider:
        params["provider"] = provider
    return params


def build_video_generate_job_params(
    canvas_id: int,
    node_id: str,
    *,
    prompt: str,
    mode: str,
    media: list[dict[str, Any]],
    data: dict[str, Any],
    vars_: dict[str, Any],
) -> dict[str, Any]:
    job_params: dict[str, Any] = {
        "op": "video_generate",
        "module": str(data.get("module") or "video"),
        "prompt": prompt,
        "mode": mode,
        "media": media,
        "parameters": {
            "resolution": str(vars_.get("resolution") or data.get("resolution") or "720P"),
            "ratio": str(vars_.get("ratio") or data.get("ratio") or "adaptive"),
            "duration": vars_.get("duration") if vars_.get("duration") not in (None, "") else data.get("duration", 5),
            "audio": True,
            "watermark": False,
        },
        "canvas_id": int(canvas_id),
        "canvas_node_id": str(node_id),
        "node_type": "aiVideoGenerate",
    }
    provider = str(data.get("provider") or "").strip()
    if provider:
        job_params["provider"] = provider
    return job_params


def build_tts_generate_job_params(
    canvas_id: int,
    node_id: str,
    *,
    prompt: str,
    data: dict[str, Any],
    vars_: dict[str, Any],
    clone_ids: list[int],
) -> dict[str, Any]:
    job_params: dict[str, Any] = {
        "op": "tts_generate",
        "module": "tts",
        "prompt": prompt,
        "voice": str(vars_.get("voice") or data.get("voice") or ""),
        "canvas_id": int(canvas_id),
        "canvas_node_id": str(node_id),
        "node_type": "aiTts",
    }
    if clone_ids:
        job_params["reference_asset_id"] = clone_ids[0]
    return job_params


def build_custom_generate_job_params(
    canvas_id: int,
    node_id: str,
    *,
    spec: dict[str, Any],
    vars_: dict[str, Any],
    data: dict[str, Any],
    prompt: str,
) -> dict[str, Any]:
    raw_fields = data.get("fieldValues")
    field_values: dict[str, Any] = raw_fields if isinstance(raw_fields, dict) else {}
    job_params: dict[str, Any] = {
        "op": "custom_generate",
        "type": str(spec.get("type") or ""),
        "prompt": prompt,
        "fieldValues": field_values,
        "field_values": field_values,
        "canvas_id": int(canvas_id),
        "canvas_node_id": str(node_id),
        "node_type": str(spec.get("type") or ""),
    }
    provider = str(data.get("provider") or vars_.get("provider") or "").strip()
    if provider:
        job_params["provider"] = provider
    generate = spec.get("generate")
    generate_cfg: dict[str, Any] = generate if isinstance(generate, dict) else {}
    timeout_sec = generate_cfg.get("timeout_sec")
    if timeout_sec:
        job_params["timeout_sec"] = timeout_sec
    return job_params


def build_rh_submit_job_params(
    canvas_id: int,
    node_id: str,
    *,
    webapp_id: str,
    node_info_list: list[Any],
    instance_type: str | None,
    observe: bool = False,
    prompt: str = "",
) -> dict[str, Any]:
    # UI clicks stay on rh_submit (page polls). MCP must observe until files exist.
    params: dict[str, Any] = {
        "op": "rh_generate" if observe else "rh_submit",
        "webappId": webapp_id,
        "nodeInfoList": node_info_list,
        "instanceType": instance_type,
        "canvas_id": int(canvas_id),
        "canvas_node_id": str(node_id),
        "node_type": "runninghub",
    }
    text = str(prompt or "").strip()
    if text:
        params["prompt"] = text
    return params


def build_comfy_generate_job_params(
    canvas_id: int,
    node_id: str,
    *,
    catalog_id: str,
    field_values: dict[str, Any],
    node_info_list: list[Any] | None,
) -> dict[str, Any]:
    job_params: dict[str, Any] = {
        "op": "comfy_generate",
        "type": "comfyui",
        "marketAppId": catalog_id,
        "market_app_id": catalog_id,
        "canvas_id": int(canvas_id),
        "canvas_node_id": str(node_id),
        "node_type": "comfyui",
        "fieldValues": field_values,
        "field_values": field_values,
        **{str(k): v for k, v in field_values.items()},
    }
    if isinstance(node_info_list, list) and node_info_list:
        job_params["nodeInfoList"] = node_info_list
    return job_params
