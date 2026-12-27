"""Generation history Job ops for Fashion Studio."""
from __future__ import annotations

import logging
from typing import Any, Callable

from providers import runninghub_client as rh
from storage import (
    clear_generation_tasks,
    find_generation_task,
    get_asset,
    get_task,
    insert_task,
    update_task,
)

from job_common import (
    _canonical_generation_module,
    _parse_task_row_id,
    _resolve_asset_local_path,
)

_RECORD_TASK_FIELDS = (
    "module",
    "status",
    "provider",
    "external_task_id",
    "local_job_id",
    "canvas_id",
    "canvas_node_id",
    "webapp_id",
    "output_asset_ids",
    "prompt_used",
    "params_json",
    "model_name",
    "error_message",
    "duration_ms",
    "template_id",
    "input_asset_ids",
)

_log = logging.getLogger("fashion_studio")


def _record_task_fields_from_params(params: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key in _RECORD_TASK_FIELDS:
        if key not in params:
            continue
        val = params.get(key)
        if val is None:
            continue
        if key == "module":
            val = _canonical_generation_module(str(val))
        out[key] = val
    return out


_LOCAL_JOB_GONE = "本地 Job 已过期或不存在，无法召回"
_SAVED_FILE_GONE = "结果文件已不在素材库，且本地任务已不在，无法再次下载"


def _recorded_output_ids(row: dict[str, Any]) -> list[Any]:
    out_ids = row.get("output_asset_ids") or []
    return out_ids if isinstance(out_ids, list) else []


def _task_has_usable_outputs(row: dict[str, Any]) -> bool:
    """Files already in the library can be recalled even if the row was marked failed."""
    out_ids = _recorded_output_ids(row)
    if not out_ids:
        return False
    for raw_id in out_ids:
        try:
            aid = int(raw_id)
        except (TypeError, ValueError):
            return False
        asset = get_asset(aid)
        if not asset:
            return False
        local = _resolve_asset_local_path(asset)
        if local is None or not local.is_file():
            return False
    return True


def _recall_backend(row: dict[str, Any], params: dict[str, Any]) -> str:
    """Pick the remote source for recall. Never treat Comfy/video ids as RH."""
    module = _canonical_generation_module(
        str(row.get("module") or params.get("module") or "")
    )
    provider = str(row.get("provider") or params.get("provider") or "").strip().lower()
    if module == "runninghub" or provider == "runninghub":
        return "rh"
    if module == "comfy_generate" or provider in {"comfyui", "comfy"}:
        return "comfy"
    if (
        module in {"ai_video_generate", "video"}
        or "wan" in provider
        or provider.endswith("_video")
    ):
        return "video"
    if module == "custom_generate":
        media = str(params.get("media") or "").strip().lower()
        backend = str(params.get("generateBackend") or params.get("backend") or "").strip().lower()
        if media == "video" or backend in {"video", "model_bus_video"}:
            return "video"
        if backend == "comfyui":
            return "comfy"
        return "local"
    # 仅在 module 未知时，才把独立的 comfyPromptId 当作 Comfy（避免前端误传劫持视频/生图）
    if not module and str(params.get("comfyPromptId") or "").strip():
        return "comfy"
    return "local"


def _display_rel_url(path: str | None) -> str | None:
    fp = str(path or "").replace("\\", "/").strip()
    if not fp:
        return None
    if fp.startswith("http://") or fp.startswith("https://") or fp.startswith("/"):
        return fp
    from urllib.parse import quote

    return f"/agent/extensions/fashion_studio/library?rel={quote(fp)}"


def _try_write_canvas(
    row: dict[str, Any],
    result_url: str | None,
    result_media_kind: str | None,
    asset_ids: list[Any],
) -> tuple[bool, str]:
    raw_cid = row.get("canvas_id")
    node_id = str(row.get("canvas_node_id") or "").strip()
    if raw_cid in (None, "") or not node_id or not result_url:
        return False, ""
    try:
        cid = int(raw_cid)
    except (TypeError, ValueError):
        return False, ""
    aid = None
    if isinstance(asset_ids, list) and asset_ids:
        try:
            aid = int(asset_ids[0])
        except (TypeError, ValueError):
            aid = None
    try:
        from canvas_ops import apply_generation_result_to_node, load_flow

        try:
            doc, _flow_row = load_flow(cid)
            node = next(
                (
                    n
                    for n in doc.get("nodes") or []
                    if isinstance(n, dict) and str(n.get("id") or "") == node_id
                ),
                None,
            )
            raw_data = node.get("data") if isinstance(node, dict) else None
            data = raw_data if isinstance(raw_data, dict) else {}
            batch_id = str(data.get("batchLookSourceId") or "").strip()
            if batch_id:
                import look_ops

                look_ops.align_batch_children(cid, batch_id)
        except Exception:
            _log.exception("look column align skipped canvas_id=%s node=%s", cid, node_id)

        apply_generation_result_to_node(
            cid,
            node_id,
            result_url=result_url,
            result_media_kind=result_media_kind,
            result_asset_id=aid,
        )
        return True, ""
    except Exception as exc:  # noqa: BLE001
        err = f"{type(exc).__name__}: {exc}"
        _log.exception(
            "history canvas writeback failed canvas_id=%s node=%s",
            raw_cid,
            node_id,
        )
        return False, err


def _wants_skip_canvas(params: dict[str, Any]) -> bool:
    """History-page recall stores the file only. Node recall still paints the canvas."""
    return bool(params.get("skip_canvas"))


def _recall_result_from_row(
    row: dict[str, Any],
    *,
    skip_canvas: bool = False,
) -> dict[str, Any]:
    out_ids = row.get("output_asset_ids") or []
    result_url: str | None = None
    result_media_kind: str | None = None
    if isinstance(out_ids, list) and out_ids:
        try:
            asset = get_asset(int(out_ids[0]))
        except (TypeError, ValueError):
            asset = None
        if asset:
            try:
                from library_paths import preview_url_for_asset

                result_url = preview_url_for_asset(int(out_ids[0]))
            except Exception:
                result_url = _display_rel_url(str(asset.get("file_path") or ""))
            result_media_kind = str(asset.get("media_kind") or "") or None
    if skip_canvas:
        patched, patch_err = False, ""
    else:
        patched, patch_err = _try_write_canvas(
            row, result_url, result_media_kind, out_ids if isinstance(out_ids, list) else []
        )
    out: dict[str, Any] = {
        "ok": True,
        "status": "success",
        "task": row,
        "output_asset_ids": out_ids if isinstance(out_ids, list) else [],
        "result_url": result_url,
        "result_media_kind": result_media_kind,
        "canvas_node_id": row.get("canvas_node_id"),
        "canvas_patched": patched,
        "message": "已有结果",
    }
    if patch_err:
        out["canvas_patch_error"] = patch_err
    return out


def _handle_record_generation_task(params: dict[str, Any]) -> dict[str, Any]:
    fields = _record_task_fields_from_params(params)
    tid = _parse_task_row_id(params, "task_row_id", "id")
    if tid is not None:
        if get_task(tid) is None:
            return {"ok": False, "message": "任务不存在"}
        if not fields:
            return {"ok": False, "message": "无有效更新字段"}
        update_task(tid, **fields)
        return {"ok": True, "id": tid}
    if "module" not in fields:
        return {"ok": False, "message": "module 必填"}
    new_id = insert_task(**fields)
    return {"ok": True, "id": new_id}


def _external_id_from_params(params: dict[str, Any]) -> str:
    for key in (
        "external_task_id",
        "taskId",
        "comfyPromptId",
        "prompt_id",
        "remote_task_id",
        "remoteTaskId",
    ):
        val = str(params.get(key) or "").strip()
        if val:
            return val
    return ""


def _local_id_from_params(params: dict[str, Any]) -> str:
    for key in ("local_job_id", "jobId", "job_id", "lastJobId"):
        val = str(params.get(key) or "").strip()
        if val:
            return val
    return ""


def _resolve_recall_row(params: dict[str, Any]) -> dict[str, Any] | None:
    tid = _parse_task_row_id(params, "task_row_id", "id", "history_task_id")
    ext = _external_id_from_params(params)
    local = _local_id_from_params(params)
    node_id = str(params.get("canvas_node_id") or "").strip()
    row = find_generation_task(
        task_id=tid,
        external_task_id=ext or None,
        local_job_id=local or None,
        canvas_node_id=node_id or None,
    )
    patch: dict[str, Any] = {}
    if row is not None:
        if ext and not str(row.get("external_task_id") or "").strip():
            patch["external_task_id"] = ext
        if local and not str(row.get("local_job_id") or "").strip():
            patch["local_job_id"] = local
        cid = str(params.get("canvas_id") or "").strip()
        if cid and not str(row.get("canvas_id") or "").strip():
            patch["canvas_id"] = cid
        if patch:
            update_task(int(row["id"]), **patch)
            return get_task(int(row["id"])) or {**row, **patch}
        return row
    if not ext and not local:
        return None
    module = _canonical_generation_module(str(params.get("module") or "ai_generate"))
    if not module:
        module = "ai_generate"
    new_id = insert_task(
        module=module,
        status="running",
        provider=str(params.get("provider") or "") or None,
        external_task_id=ext or None,
        local_job_id=local or None,
        canvas_id=str(params.get("canvas_id") or "") or None,
        canvas_node_id=node_id or None,
        webapp_id=str(params.get("webapp_id") or "") or None,
    )
    return get_task(new_id)


def _finish_recall(
    row: dict[str, Any],
    *,
    asset_ids: list[Any],
    result_url: str | None,
    result_media_kind: str | None,
    message: str = "done",
    skip_canvas: bool = False,
) -> dict[str, Any]:
    tid = int(row["id"])
    ids = asset_ids if isinstance(asset_ids, list) else []
    update_task(tid, status="done", output_asset_ids=ids, error_message="")
    fresh = get_task(tid) or row
    if skip_canvas:
        patched, patch_err = False, ""
    else:
        patched, patch_err = _try_write_canvas(fresh, result_url, result_media_kind, ids)
    out: dict[str, Any] = {
        "ok": True,
        "status": "success",
        "task": fresh,
        "output_asset_ids": ids,
        "result_url": result_url,
        "result_media_kind": result_media_kind,
        "canvas_node_id": fresh.get("canvas_node_id"),
        "canvas_patched": patched,
        "message": message,
    }
    if patch_err:
        out["canvas_patch_error"] = patch_err
    return out


def _persist_rh_outputs_for_recall(
    q: dict[str, Any],
    *,
    params: dict[str, Any] | None = None,
) -> tuple[list[int], list[str], list[str]]:
    from job_rh import _persist_rh_outputs

    return _persist_rh_outputs(q, params=params or {})


def _recall_comfy_prompt(
    prompt_id: str,
    params: dict[str, Any],
    progress: Callable[[int, str], None],
) -> dict[str, Any]:
    from comfy_generate import recall_comfy_by_prompt_id

    return recall_comfy_by_prompt_id(prompt_id, params, progress)


def _recall_video_remote(
    remote_task_id: str,
    params: dict[str, Any],
    progress: Callable[[int, str], None],
) -> dict[str, Any]:
    from job_generate import recall_video_by_remote_id

    return recall_video_by_remote_id(remote_task_id, params, progress)


def _handle_recall_rh(
    row: dict[str, Any],
    ext: str,
    progress: Callable[[int, str], None],
    *,
    skip_canvas: bool = False,
) -> dict[str, Any]:
    tid = int(row["id"])
    progress(20, "查询 RunningHub 任务…")
    webapp = str(row.get("webapp_id") or "")
    standard = webapp.startswith("std:")
    try:
        q = rh.query_standard_task(ext) if standard else rh.query_task(ext)
    except rh.RunningHubError as e:
        progress(100, "失败")
        return {"ok": False, "status": "failed", "message": str(e), "task": row}
    except Exception as e:  # noqa: BLE001
        progress(100, "失败")
        return {"ok": False, "status": "failed", "message": str(e), "task": row}

    rh_status = str(q.get("status") or "").upper()
    if rh_status in ("RUNNING", "QUEUED", "CREATE"):
        update_task(tid, status="running")
        fresh = get_task(tid) or row
        progress(100, "仍在执行")
        return {
            "ok": True,
            "status": "running",
            "task": fresh,
            "message": "远端仍在执行，请稍后召回",
        }

    if rh_status == "FAILED":
        err = str(q.get("failReason") or q.get("message") or "RunningHub 任务失败")
        update_task(tid, status="failed", error_message=err)
        fresh = get_task(tid) or row
        progress(100, "失败")
        return {"ok": False, "status": "failed", "task": fresh, "message": err}

    if rh_status != "SUCCESS":
        msg = f"未知 RunningHub 状态: {rh_status or 'UNKNOWN'}"
        progress(100, msg)
        return {"ok": False, "status": "failed", "task": row, "message": msg}

    progress(60, "下载 RunningHub 结果…")
    asset_ids, local_urls, media_kinds = _persist_rh_outputs_for_recall(
        q,
        params={
            **row,
            "node_type": "runninghub",
            "canvas_node_id": row.get("canvas_node_id"),
            "webapp_id": row.get("webapp_id"),
            "prompt": row.get("prompt_used"),
        },
    )
    progress(100, "完成")
    return _finish_recall(
        row,
        asset_ids=asset_ids,
        result_url=local_urls[0] if local_urls else None,
        result_media_kind=media_kinds[0] if media_kinds else None,
        skip_canvas=skip_canvas,
    )


def _peek_local_job(local: str) -> dict[str, Any] | None:
    from extensions.jobs import get_extension_job_manager

    job = get_extension_job_manager().get_job(local)
    return job if isinstance(job, dict) else None


def _defer_http_for_live_job(local: str) -> bool:
    """A live or already-saved local job must not start a second remote poll."""
    try:
        job = _peek_local_job(local)
    except Exception:
        return True
    if not isinstance(job, dict):
        return False
    status = str(job.get("status") or "")
    if status in {"queued", "running"}:
        return True
    if status == "success":
        raw_result = job.get("result")
        result = raw_result if isinstance(raw_result, dict) else {}
        if result.get("output_asset_ids") or result.get("asset_id") is not None:
            return True
    return False


def _handle_recall_local_job(
    row: dict[str, Any],
    local: str,
    progress: Callable[[int, str], None],
    *,
    skip_canvas: bool = False,
) -> dict[str, Any]:
    tid = int(row["id"])
    progress(20, "查询本地 Job…")
    try:
        from extensions.jobs import get_extension_job_manager

        job = get_extension_job_manager().get_job(local)
    except Exception as e:  # noqa: BLE001
        progress(100, "失败")
        return {
            "ok": False,
            "status": "failed",
            "task": row,
            "message": f"本地 Job 查询失败: {e}",
        }

    if not job:
        err = _SAVED_FILE_GONE if _recorded_output_ids(row) else _LOCAL_JOB_GONE
        # Keep a real provider error. Replace only a blank note or the generic expiry line.
        kept = str(row.get("error_message") or "").strip()
        if not kept or kept == _LOCAL_JOB_GONE:
            update_task(tid, status="failed", error_message=err)
        else:
            update_task(tid, status="failed")
            err = kept
        fresh = get_task(tid) or row
        progress(100, "失败")
        return {"ok": False, "status": "failed", "task": fresh, "message": err}

    job_status = str(job.get("status") or "")
    if job_status in ("queued", "running"):
        update_task(tid, status="running")
        fresh = get_task(tid) or row
        progress(100, "仍在执行")
        return {
            "ok": True,
            "status": "running",
            "task": fresh,
            "message": "本地任务仍在执行，请稍后召回",
        }

    raw_result = job.get("result")
    result: dict[str, Any] = raw_result if isinstance(raw_result, dict) else {}
    raw_params = job.get("params")
    job_params: dict[str, Any] = raw_params if isinstance(raw_params, dict) else {}
    remote = str(result.get("taskId") or result.get("task_id") or "").strip()
    op_name = str(job_params.get("op") or "").strip()
    node_type = str(job_params.get("node_type") or result.get("node_type") or "").strip().lower()
    module = str(row.get("module") or "").strip().lower()
    if (
        job_status == "success"
        and remote
        and (
            module == "runninghub"
            or node_type == "runninghub"
            or op_name in {"rh_submit", "rh_generate"}
        )
    ):
        preview_ids = result.get("output_asset_ids") or result.get("asset_ids") or []
        if not isinstance(preview_ids, list) or not preview_ids:
            update_task(
                tid,
                status="running",
                external_task_id=remote,
                provider="runninghub",
                error_message="",
            )
            fresh = get_task(tid) or {**row, "external_task_id": remote, "module": "runninghub"}
            return _handle_recall_rh(fresh, remote, progress, skip_canvas=skip_canvas)
    if job_status == "success" and result:
        out_ids = result.get("output_asset_ids") or []
        if not isinstance(out_ids, list):
            out_ids = []
        if not out_ids and result.get("asset_id") is not None:
            try:
                out_ids = [int(result["asset_id"])]
            except (TypeError, ValueError):
                out_ids = []
        update_fields: dict[str, Any] = {"status": "done", "error_message": ""}
        if out_ids:
            update_fields["output_asset_ids"] = out_ids
        update_task(tid, **update_fields)
        fresh = get_task(tid) or row
        recall_out = _recall_result_from_row(fresh, skip_canvas=skip_canvas)
        if not recall_out.get("result_url"):
            recall_out["result_url"] = _display_rel_url(
                str(result.get("video_url") or result.get("file_path") or result.get("filename") or "")
            )
        recall_out["message"] = "done"
        progress(100, "完成")
        return recall_out

    err = str(
        job.get("error_message")
        or job.get("message")
        or f"本地 Job 状态: {job_status or 'unknown'}"
    )
    update_task(tid, status="failed", error_message=err)
    fresh = get_task(tid) or row
    progress(100, "失败")
    return {"ok": False, "status": "failed", "task": fresh, "message": err}


def _recall_passthrough(out: dict[str, Any], row: dict[str, Any]) -> dict[str, Any]:
    """Keep an in-flight recall as running. Do not relabel it success."""
    status = str(out.get("status") or "").strip().lower()
    if status not in {"running", "queued"}:
        status = "success"
    return {**out, "status": status, "task": row}


def _http_recall_media(module: str) -> str:
    canon = _canonical_generation_module(module)
    if canon in {"ai_generate", "edit"}:
        return "image"
    if canon in {"ai_tts", "tts"}:
        return "tts"
    return ""


def _recall_http_model(
    row: dict[str, Any],
    remote_task_id: str,
    media: str,
    params: dict[str, Any],
    progress: Callable[[int, str], None],
    *,
    skip_canvas: bool = False,
) -> dict[str, Any] | None:
    """Re-poll an http_json image or speech task. None means this provider is not HTTP."""
    from model_http_run import try_http_model_generate

    provider = str(
        row.get("provider") or row.get("model_name") or params.get("provider") or ""
    ).strip()
    if not provider:
        return None
    progress(20, "查询远端任务…")
    recalled = {
        **params,
        "provider": provider,
        "remote_task_id": remote_task_id,
        "history_task_id": row.get("id"),
        "canvas_id": row.get("canvas_id") or params.get("canvas_id"),
        "canvas_node_id": row.get("canvas_node_id") or params.get("canvas_node_id"),
        "prompt": row.get("prompt_used") or params.get("prompt") or "",
    }
    try:
        out = try_http_model_generate(provider, media, recalled, progress, {})
    except Exception as exc:  # noqa: BLE001
        progress(100, "失败")
        return {"ok": False, "status": "failed", "message": str(exc), "task": row}
    if out is None:
        return None
    if str(out.get("status") or "") == "running":
        return _recall_passthrough(out, row)
    ids = list(out.get("output_asset_ids") or [])
    if not ids and out.get("asset_id") is not None:
        try:
            ids = [int(out["asset_id"])]
        except (TypeError, ValueError):
            ids = []
    if out.get("ok") and ids:
        kind = str(out.get("result_media_kind") or "") or {
            "image": "image",
            "video": "video",
            "tts": "audio",
        }.get(media, "image")
        progress(100, "完成")
        return _finish_recall(
            row,
            asset_ids=ids,
            result_url=str(out.get("result_url") or out.get("file_path") or "") or None,
            result_media_kind=kind,
            message=str(out.get("message") or "done"),
            skip_canvas=skip_canvas,
        )
    progress(100, "失败")
    fresh = get_task(int(row["id"])) if row.get("id") is not None else None
    return {**out, "task": fresh or row}


def _handle_recall_generation_task(
    params: dict[str, Any],
    *,
    progress: Callable[[int, str], None],
) -> dict[str, Any]:
    row = _resolve_recall_row(params)
    if row is None:
        return {"ok": False, "message": "id 或 taskId 必填"}
    skip_canvas = _wants_skip_canvas(params)

    if _task_has_usable_outputs(row):
        if str(row.get("status") or "") != "done":
            update_task(int(row["id"]), status="done", error_message="")
            row = get_task(int(row["id"])) or row
        progress(100, "已有结果")
        return _recall_result_from_row(row, skip_canvas=skip_canvas)

    ext = str(row.get("external_task_id") or "").strip() or _external_id_from_params(params)
    local = str(row.get("local_job_id") or "").strip() or _local_id_from_params(params)
    backend = _recall_backend(row, params)

    if backend == "rh" and ext:
        return _handle_recall_rh(row, ext, progress, skip_canvas=skip_canvas)
    if backend == "comfy" and ext:
        progress(20, "查询 ComfyUI 历史…")
        out = _recall_comfy_prompt(ext, {**params, **row, "history_task_id": row.get("id")}, progress)
        if out.get("ok") and (out.get("result_url") or out.get("output_asset_ids")):
            return _finish_recall(
                row,
                asset_ids=list(out.get("output_asset_ids") or []),
                result_url=out.get("result_url"),
                result_media_kind=out.get("result_media_kind"),
                message=str(out.get("message") or "done"),
                skip_canvas=skip_canvas,
            )
        if out.get("ok"):
            progress(100, str(out.get("message") or "仍在执行"))
            return _recall_passthrough(out, row)
        progress(100, "失败")
        return {**out, "task": row}
    defer_http = bool(local) and _defer_http_for_live_job(local)
    if backend == "video" and ext and not defer_http:
        progress(20, "查询视频任务…")
        out = _recall_video_remote(ext, {**params, **row, "history_task_id": row.get("id")}, progress)
        if out.get("ok") and (out.get("result_url") or out.get("video_url") or out.get("output_asset_ids")):
            return _finish_recall(
                row,
                asset_ids=list(out.get("output_asset_ids") or []),
                result_url=out.get("result_url") or out.get("video_url"),
                result_media_kind=out.get("result_media_kind") or "video",
                message=str(out.get("message") or "done"),
                skip_canvas=skip_canvas,
            )
        if out.get("ok"):
            progress(100, str(out.get("message") or "仍在执行"))
            return _recall_passthrough(out, row)
        progress(100, "失败")
        return {**out, "task": row}

    http_media = _http_recall_media(str(row.get("module") or params.get("module") or ""))
    if ext and http_media and not defer_http:
        http_out = _recall_http_model(
            row,
            ext,
            http_media,
            params,
            progress,
            skip_canvas=skip_canvas,
        )
        if http_out is not None:
            return http_out

    if local:
        return _handle_recall_local_job(row, local, progress, skip_canvas=skip_canvas)

    progress(100, "无法召回")
    return {"ok": False, "message": "无可用 taskId/jobId，无法召回", "task": row}


def _history_task_id_from_params(params: dict[str, Any]) -> int | None:
    return _parse_task_row_id(params, "history_task_id", "task_row_id")


def _generation_start_fields(params: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    fields: dict[str, Any] = {"status": "running", "error_message": ""}
    local_job = (
        str(params.get("local_job_id") or params.get("job_id") or ctx.get("job_id") or "")
        .strip()
    )
    if local_job:
        fields["local_job_id"] = local_job
    for key in (
        "canvas_id",
        "canvas_node_id",
        "provider",
        "prompt_used",
        "prompt",
        "template_id",
    ):
        if key not in params:
            continue
        val = params.get(key)
        if val is None or str(val).strip() == "":
            continue
        if key == "prompt":
            fields["prompt_used"] = str(val)
        else:
            fields[key] = val
    return fields


def _maybe_persist_done_task_to_canvas(
    task_id: int,
    fields: dict[str, Any],
) -> None:
    status = str(fields.get("status") or "").strip().lower()
    if status not in ("done", "success"):
        return
    out_ids = fields.get("output_asset_ids") or []
    if not isinstance(out_ids, list) or not out_ids:
        return
    row = get_task(task_id) or {}
    merged = {**row, **{k: v for k, v in fields.items() if v is not None}}
    result_url = None
    result_media_kind = None
    try:
        asset = get_asset(int(out_ids[0]))
    except (TypeError, ValueError):
        asset = None
    if asset:
        try:
            from library_paths import preview_url_for_asset

            result_url = preview_url_for_asset(int(out_ids[0]))
        except Exception:
            result_url = _display_rel_url(str(asset.get("file_path") or ""))
        result_media_kind = str(asset.get("media_kind") or "") or None
    if not result_url:
        return
    _try_write_canvas(merged, result_url, result_media_kind, out_ids)


def _write_generation_task(
    *,
    history_task_id: int | None,
    module: str,
    **fields: Any,
) -> int:
    canon = _canonical_generation_module(module)
    if history_task_id is not None:
        update_task(history_task_id, module=canon, **fields)
        tid = history_task_id
    else:
        tid = insert_task(module=canon, **fields)
    _maybe_persist_done_task_to_canvas(tid, fields)
    return tid


def _batch_history_final_fields(
    *,
    output_ids: list[int],
    errors: list[str],
) -> dict[str, Any]:
    """Single terminal status for a batch history row.

    Partial success (some outputs + some errors) settles as ``done`` with
    ``error_message`` summarizing failures — not ``failed``.
    """
    err_summary = "; ".join(errors[:3]) if errors else ""
    if output_ids:
        return {
            "status": "done",
            "output_asset_ids": list(output_ids),
            "error_message": err_summary,
        }
    return {
        "status": "failed",
        "error_message": err_summary or "no outputs",
    }


def dispatch_history_ops(
    op: str,
    params: dict[str, Any],
    progress: Callable[[int, str], None],
) -> dict[str, Any] | None:
    if op == "record_generation_task":
        out = _handle_record_generation_task(params)
        progress(100, "已记录" if out.get("ok") else "失败")
        return out

    if op in ("recall_generation_task", "get_task_result"):
        # get_task_result is the read/write SSOT; recall_generation_task is the alias.
        return _handle_recall_generation_task(params, progress=progress)

    if op == "clear_generation_tasks":
        deleted = clear_generation_tasks()
        progress(100, f"已清空 {deleted} 条")
        return {
            "ok": True,
            "status": "success",
            "deleted": deleted,
            "message": f"已清空 {deleted} 条生成历史",
        }

    return None
