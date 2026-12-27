"""Image / video / TTS generation Job handlers."""
from __future__ import annotations

from typing import Any, Callable

from storage import get_asset

from job_common import (
    _parse_reference_media,
    _resolve_asset_local_path,
)


def _dispatch_video_ops(
    op: str,
    params: dict[str, Any],
    progress: Callable[[int, str], None],
    ctx: dict[str, Any],
) -> dict[str, Any] | None:
    if op == "video_generate":
        from providers.channel_bridge import canvas_default_provider

        fallback = canvas_default_provider("video")
        provider_name = str(params.get("provider") or fallback).strip() or fallback
        progress(5, f"初始化视频 Provider: {provider_name}")
        from model_dispatch import open_model
        from model_http_run import try_http_model_generate

        try:
            open_model(provider_name, "video")
        except ValueError as exc:
            progress(100, "失败")
            return {"ok": False, "status": "failed", "message": str(exc), "errors": [str(exc)]}
        routed = try_http_model_generate(provider_name, "video", params, progress, ctx)
        if routed is None:
            progress(100, "失败")
            return {
                "ok": False,
                "status": "failed",
                "message": "模型未配置 HTTP 请求",
                "errors": ["模型未配置 HTTP 请求"],
            }
        return routed

    if op == "video_cancel":
        remote_task_id = str(params.get("remote_task_id") or "").strip()
        progress(40, "取消视频任务…")
        progress(100, "已请求取消")
        return {
            "ok": True,
            "status": "success",
            "cancelled": False,
            "remote_task_id": remote_task_id,
            "message": "cancelled",
        }
    return None


def _resolve_tts_clone_asset_id(params: dict[str, Any]) -> int | None:
    clone_id = params.get("reference_asset_id") or params.get("clone_asset_id")
    try:
        clone_aid = int(clone_id) if clone_id not in (None, "") else None
    except (TypeError, ValueError):
        clone_aid = None
    if clone_aid is not None:
        return clone_aid
    for ref in _parse_reference_media(params.get("reference_media")):
        if str(getattr(ref, "media_kind", "") or "").lower() != "audio":
            continue
        if ref.asset_id is None:
            continue
        try:
            return int(ref.asset_id)
        except (TypeError, ValueError):
            continue
    return None


def recall_video_by_remote_id(
    remote_task_id: str,
    params: dict[str, Any],
    progress: Callable[[int, str], None],
) -> dict[str, Any]:
    """Re-query an already submitted video task and persist the file."""
    task_id = str(remote_task_id or "").strip()
    if not task_id:
        return {"ok": False, "status": "failed", "message": "remote_task_id 必填"}
    from providers.channel_bridge import canvas_default_provider

    fallback = canvas_default_provider("video")
    provider_name = str(params.get("provider") or fallback).strip() or fallback
    try:
        from model_dispatch import open_model
        from model_http_run import try_http_model_generate

        open_model(provider_name, "video")
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "status": "failed", "message": str(exc)}
    recalled = {**params, "provider": provider_name, "remote_task_id": task_id}
    return try_http_model_generate(provider_name, "video", recalled, progress, {}) or {
        "ok": False,
        "status": "failed",
        "message": "模型未配置 HTTP 请求",
        "remote_task_id": task_id,
    }


def _handle_tts_generate(
    params: dict[str, Any],
    progress: Callable[[int, str], None],
    ctx: dict[str, Any],
) -> dict[str, Any]:
    import tts_ops

    clone_aid = _resolve_tts_clone_asset_id(params)

    from providers.channel_bridge import canvas_default_provider

    tts_provider = str(params.get("provider") or "").strip() or canvas_default_provider("tts")
    from model_dispatch import open_model
    from model_http_run import try_http_model_generate

    try:
        open_model(tts_provider, "tts")
    except ValueError as exc:
        progress(100, "失败")
        return {"ok": False, "status": "failed", "message": str(exc), "errors": [str(exc)]}
    if clone_aid and clone_aid > 0:
        asset = get_asset(clone_aid)
        local = _resolve_asset_local_path(asset) if asset else None
        if local is None or not local.is_file():
            progress(100, "失败")
            return {
                "ok": False,
                "status": "failed",
                "message": "克隆音频文件不可用",
                "errors": ["克隆音频文件不可用"],
            }
        try:
            from providers.credentials import resolve_provider_api_key
            from providers.model_bus import get_model

            row = get_model(tts_provider) or {}
            slot = str(row.get("secret_slot") or "dashscope")
            key = str(getattr(resolve_provider_api_key(slot), "api_key", "") or "")
            params = {**params, "voice": tts_ops.enroll_cloned_voice(audio_path=local, api_key=key)}
        except tts_ops.TtsOpError as exc:
            progress(100, "失败")
            return {"ok": False, "status": "failed", "message": str(exc), "errors": [str(exc)]}
    routed = try_http_model_generate(tts_provider, "tts", params, progress, ctx)
    if routed is None:
        progress(100, "失败")
        return {
            "ok": False,
            "status": "failed",
            "message": "模型未配置 HTTP 请求",
            "errors": ["模型未配置 HTTP 请求"],
        }
    return routed


def _handle_image_generate(
    params: dict[str, Any],
    progress: Callable[[int, str], None],
    ctx: dict[str, Any],
) -> dict[str, Any]:
    from providers.channel_bridge import canvas_default_provider

    fallback = canvas_default_provider("image")
    provider_name = str(params.get("provider") or fallback).strip() or fallback
    progress(5, f"初始化 Provider: {provider_name}")
    from model_dispatch import open_model
    from model_http_run import try_http_model_generate

    try:
        open_model(provider_name, "image")
    except ValueError as exc:
        progress(100, "失败")
        return {"ok": False, "status": "failed", "message": str(exc), "errors": [str(exc)]}
    routed = try_http_model_generate(provider_name, "image", params, progress, ctx)
    if routed is None:
        progress(100, "失败")
        return {
            "ok": False,
            "status": "failed",
            "message": "模型未配置 HTTP 请求",
            "errors": ["模型未配置 HTTP 请求"],
        }
    return routed
