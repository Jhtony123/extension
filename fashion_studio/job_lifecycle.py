"""MCP cancel / recall / current-canvas for fashion_studio (not page clicks)."""
from __future__ import annotations

from typing import Any

import canvas_ops
import look_ops
from storage import update_task

USER_CANCEL_MESSAGE = "已取消"


def cancel_local_job(job_id: str) -> dict[str, Any]:
    jid = str(job_id or "").strip()
    if not jid:
        return {"ok": False, "code": "job_not_found"}
    try:
        from extensions.jobs import get_extension_job_manager

        return get_extension_job_manager().cancel_job(jid)
    except KeyError:
        return {"ok": False, "code": "job_not_found"}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "message": str(exc)}


def cancel_remote(kind: str, params: dict[str, Any]) -> dict[str, Any]:
    """Best-effort remote cancel. Failures must not block local cancel."""
    try:
        if kind == "rh":
            from providers import runninghub_client as rh

            tid = str(params.get("taskId") or params.get("remote_task_id") or "").strip()
            if not tid:
                return {"ok": False}
            return rh.cancel_task(tid)
        if kind == "comfy":
            from comfy_generate import run_comfy_cancel

            ev = None
            return run_comfy_cancel(params, lambda *_a, **_k: None, ev) or {"ok": True}
        if kind == "video":
            from job_generate import _dispatch_video_ops

            return _dispatch_video_ops("video_cancel", params, lambda *_a, **_k: None, {}) or {
                "ok": True
            }
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "message": str(exc)}
    return {"ok": False}


def _runtime_ids(data: dict[str, Any]) -> dict[str, Any]:
    job_id = str(data.get("jobId") or data.get("lastJobId") or "").strip()
    remote = str(data.get("remoteTaskId") or data.get("taskId") or "").strip()
    comfy = str(data.get("comfyPromptId") or "").strip()
    hist = data.get("historyTaskId")
    try:
        history_id = int(hist) if hist not in (None, "") else None
    except (TypeError, ValueError):
        history_id = None
    return {
        "job_id": job_id,
        "remote_task_id": remote,
        "comfy_prompt_id": comfy,
        "history_task_id": history_id,
    }


def _stamp_cancelled(canvas_id: int, node_id: str) -> None:
    canvas_ops.merge_node_data(
        int(canvas_id),
        str(node_id),
        {
            "status": "failed",
            "runStatus": "failed",
            "errorMessage": USER_CANCEL_MESSAGE,
        },
    )


def _cancel_one(canvas_id: int, node_id: str, ntype: str, data: dict[str, Any]) -> list[str]:
    ids = _runtime_ids(data)
    cancelled: list[str] = []
    if ids["job_id"]:
        local = cancel_local_job(ids["job_id"])
        if local.get("ok") is not False:
            cancelled.append("local")
        elif local.get("code") == "job_not_found":
            cancelled.append("local")
    if ntype == "runninghub" and ids["remote_task_id"]:
        if cancel_remote("rh", {"taskId": ids["remote_task_id"]}).get("ok"):
            cancelled.append("rh")
    if (ntype == "comfyui" or ids["comfy_prompt_id"]) and ids["comfy_prompt_id"]:
        if cancel_remote(
            "comfy",
            {"prompt_id": ids["comfy_prompt_id"], "canvas_node_id": node_id},
        ).get("ok"):
            cancelled.append("comfy")
    if ntype == "aiVideoGenerate" and ids["remote_task_id"]:
        if cancel_remote("video", {"remote_task_id": ids["remote_task_id"]}).get("ok"):
            cancelled.append("video")
    if ids["history_task_id"] is not None:
        update_task(int(ids["history_task_id"]), status="failed", error_message="cancelled")
    if cancelled or ids["job_id"] or ids["remote_task_id"] or ids["comfy_prompt_id"]:
        _stamp_cancelled(canvas_id, node_id)
        if "local" not in cancelled and ids["job_id"]:
            cancelled.append("local")
    return cancelled


def _as_str_dict(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        return {}
    return {str(k): v for k, v in raw.items()}


def _node_data(node: dict[Any, Any]) -> dict[str, Any]:
    return _as_str_dict(node.get("data"))


def _look_children(doc: dict[str, Any], batch_id: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for node in doc.get("nodes") or []:
        if not isinstance(node, dict):
            continue
        if look_ops.is_look_child(_node_data(node), batch_id):
            out.append(node)
    return out


def should_cancel_look_child(status: str) -> bool:
    """Look「取消剩余」只停进行中的子节点；残留 jobId/lastJobId 不构成取消条件。"""
    return str(status or "") in {"running", "loading"}


def cancel_node(canvas_id: int, node_id: str) -> dict[str, Any]:
    cid = int(canvas_id)
    nid = str(node_id or "").strip()
    try:
        contract = canvas_ops.get_node_contract(cid, nid)
    except ValueError as exc:
        return {"ok": False, "message": str(exc)}
    ntype = str(contract.get("type") or "")
    doc, _row = canvas_ops.load_flow(cid)
    node = next((n for n in doc["nodes"] if isinstance(n, dict) and str(n.get("id")) == nid), None)
    if node is None:
        return {"ok": False, "message": f"节点不存在: {nid}"}
    data = _node_data(node)
    cancelled: list[str] = []
    children: list[str] = []
    if ntype in look_ops.BATCH_TYPES:
        for child in _look_children(doc, nid):
            child_id = str(child.get("id") or "")
            child_data = _node_data(child)
            status = str(child_data.get("status") or child_data.get("runStatus") or "")
            if not should_cancel_look_child(status):
                continue
            got = _cancel_one(cid, child_id, str(child.get("type") or ""), child_data)
            if got:
                cancelled.extend(got)
                children.append(child_id)
    else:
        cancelled = _cancel_one(cid, nid, ntype, data)
    if not cancelled:
        return {
            "ok": False,
            "code": "nothing_to_cancel",
            "message": "没有进行中的任务可取消",
            "canvas_id": cid,
            "node_id": nid,
        }
    unique = list(dict.fromkeys(cancelled))
    out: dict[str, Any] = {
        "ok": True,
        "canvas_id": cid,
        "node_id": nid,
        "cancelled": unique,
        "summary": "已取消",
    }
    if children:
        out["children"] = children
    ids = _runtime_ids(data)
    if ids["job_id"]:
        out["job_id"] = ids["job_id"]
    return out


def _ids_from_node(canvas_id: int, node_id: str) -> dict[str, Any]:
    try:
        contract = canvas_ops.get_node_contract(int(canvas_id), str(node_id))
    except ValueError:
        return {}
    return _runtime_ids(_as_str_dict(contract.get("runtime")))


def recall_node(
    *,
    canvas_id: int | None,
    node_id: str,
    task_id: int | None = None,
    job_id: str = "",
    start_job,
) -> dict[str, Any]:
    import job_history

    nid = str(node_id or "").strip()
    params: dict[str, Any] = {}
    if canvas_id is not None:
        params["canvas_id"] = int(canvas_id)
    if nid:
        params["canvas_node_id"] = nid
        extra = _ids_from_node(int(canvas_id), nid) if canvas_id is not None else {}
        if extra.get("job_id") and not job_id:
            job_id = str(extra["job_id"])
        if extra.get("remote_task_id"):
            params["external_task_id"] = extra["remote_task_id"]
        if extra.get("comfy_prompt_id"):
            params["comfyPromptId"] = extra["comfy_prompt_id"]
        if extra.get("history_task_id") is not None and task_id is None:
            task_id = int(extra["history_task_id"])
    if task_id is not None:
        params["id"] = int(task_id)
        params["task_row_id"] = int(task_id)
    if job_id:
        params["local_job_id"] = str(job_id)
        params["job_id"] = str(job_id)

    row = job_history._resolve_recall_row(params)
    if row is None:
        return {
            "ok": False,
            "code": "not_recallable",
            "message": "无可用 taskId/jobId，无法召回",
        }
    tid = int(row["id"])
    if job_history._task_has_usable_outputs(row):
        assets = row.get("output_asset_ids") or []
        return {
            "ok": True,
            "already_present": True,
            "task_id": tid,
            "output_asset_ids": assets,
            "result_url": job_history._recall_result_from_row(row).get("result_url"),
            "summary": "结果已在库，不必召回",
        }
    if not str(row.get("external_task_id") or "").strip() and not str(
        row.get("local_job_id") or ""
    ).strip():
        return {
            "ok": False,
            "code": "not_recallable",
            "message": "无可用 taskId/jobId，无法召回",
            "task_id": tid,
        }
    job_params = {
        "op": "recall_generation_task",
        "id": tid,
        "task_row_id": tid,
        "canvas_id": params.get("canvas_id"),
        "canvas_node_id": nid or row.get("canvas_node_id"),
        "local_job_id": row.get("local_job_id"),
        "external_task_id": row.get("external_task_id"),
    }
    started = start_job(job_params, int(canvas_id or 0), nid or str(row.get("canvas_node_id") or ""))
    if not started.get("ok"):
        return started
    started["already_present"] = False
    started["task_id"] = tid
    started["summary"] = "已提交召回"
    return started


def current_canvas(*, now: float | None = None) -> dict[str, Any]:
    mounted = canvas_ops.list_mounted_editors(now=now)
    if not mounted:
        return {
            "ok": False,
            "code": "none_mounted",
            "mounted": [],
            "message": "没有打开中的画布",
        }
    top = mounted[0]
    return {
        "ok": True,
        "canvas_id": top["canvas_id"],
        "name": top.get("name"),
        "open_hash": top.get("open_hash"),
        "mounted": mounted,
        "summary": f"打开中：{top.get('name')}",
    }
