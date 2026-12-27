"""Execute local canvas nodes (tools / sketch / white-model latch) for MCP."""
from __future__ import annotations

import time
from typing import Any, Callable

import canvas_ops
import incoming_media
import look_ops
import run_plan
from phase4_jobs import dispatch_phase4_op

LATCH_POLL_SEC = 0.4
LATCH_DEFAULT_TIMEOUT_SEC = 90.0

UNSUPPORTED = {
    "gridEditor": "宫格编辑须在节点内完成槽位后由人导出",
    "videoEdit": "视频编辑须在灯箱内完成剪辑后由人导出",
    "imageCompare": "图像对比导出须在节点内完成",
    "imageEdit": "图像编辑须在节点内完成",
}


def _as_dict(raw: Any) -> dict[str, Any]:
    return dict(raw) if isinstance(raw, dict) else {}


def _fail(message: str, **extra: Any) -> dict[str, Any]:
    out: dict[str, Any] = {"ok": False, "message": message}
    out.update(extra)
    return out


def _load_node(canvas_id: int, node_id: str) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    doc, row = canvas_ops.load_flow(int(canvas_id))
    nodes = [n for n in doc["nodes"] if isinstance(n, dict)]
    node = next((n for n in nodes if str(n.get("id") or "") == str(node_id)), None)
    if node is None:
        raise ValueError(f"节点不存在: {node_id}")
    return doc, row, node


def _incoming_slots(canvas_id: int, node_id: str) -> list[dict[str, Any]]:
    doc, _row = canvas_ops.load_flow(int(canvas_id))
    return incoming_media.list_incoming_media(
        [n for n in doc["nodes"] if isinstance(n, dict)],
        [e for e in doc["edges"] if isinstance(e, dict)],
        str(node_id),
    )


def _slot_asset_ids(slots: list[dict[str, Any]]) -> list[int]:
    ids: list[int] = []
    for slot in slots:
        raw = slot.get("assetId") if "assetId" in slot else slot.get("asset_id")
        try:
            aid = int(raw) if raw not in (None, "") else 0
        except (TypeError, ValueError):
            aid = 0
        if aid > 0 and aid not in ids:
            ids.append(aid)
    return ids


def tool_op_params(ntype: str, data: dict[str, Any], asset_ids: list[int], canvas_id: int) -> tuple[str, dict[str, Any]]:
    if not asset_ids:
        raise ValueError("缺少输入素材")
    base: dict[str, Any] = {"asset_ids": asset_ids, "canvas_id": int(canvas_id)}
    if ntype == "resize":
        preset = str(data.get("sizePreset") or "custom").strip() or "custom"
        fit = str(data.get("fit") or "cover").strip() or "cover"
        if preset != "custom":
            base.update({"aspect": preset, "edge": str(data.get("edge") or "long"), "fit": fit})
        else:
            base.update(
                {
                    "width": int(data.get("width") or 1024),
                    "height": int(data.get("height") or 1024),
                    "fit": fit,
                }
            )
        return "image_resize", base
    if ntype == "combine":
        direction = "vertical" if str(data.get("direction") or "") == "vertical" else "horizontal"
        base["direction"] = direction
        return "image_combine", base
    if ntype == "gridCrop":
        base["rows"] = int(data.get("rows") or 2)
        base["cols"] = int(data.get("cols") or 2)
        if data.get("hSplits") is not None:
            base["h_splits"] = data.get("hSplits")
        if data.get("vSplits") is not None:
            base["v_splits"] = data.get("vSplits")
        return "image_grid_crop", base
    if ntype == "framePair":
        return "video_frame_pair", base
    raise ValueError(f"不支持的工具类型: {ntype}")


def run_tool_node(canvas_id: int, node_id: str) -> dict[str, Any]:
    _doc, _row, node = _load_node(canvas_id, node_id)
    ntype = str(node.get("type") or "")
    data = _as_dict(node.get("data"))
    slots = _incoming_slots(canvas_id, node_id)
    op, params = tool_op_params(ntype, data, _slot_asset_ids(slots), canvas_id)
    result = dispatch_phase4_op(op, params)
    if not result.get("ok"):
        raise ValueError(str(result.get("message") or result.get("error_code") or "工具运行失败"))
    files = result.get("files")
    applied = canvas_ops.apply_files_to_node(
        canvas_id,
        node_id,
        files if isinstance(files, list) else [],
        ntype=ntype,
        source=ntype,
    )
    applied["mode"] = "job"
    applied["type"] = ntype
    return applied


def run_sketch_node(canvas_id: int, node_id: str, *, spawn: str) -> dict[str, Any]:
    return canvas_ops.apply_sketch_raster(canvas_id, node_id, spawn=spawn)


def latch_timeout_sec(data: dict[str, Any] | None) -> float:
    try:
        dur = float((data or {}).get("durationSec") or 0)
    except (TypeError, ValueError):
        dur = 0.0
    return max(LATCH_DEFAULT_TIMEOUT_SEC, dur + 30.0)


def wait_latch_media(
    canvas_id: int,
    node_id: str,
    *,
    timeout_sec: float | None = None,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.time,
) -> dict[str, Any]:
    cid = int(canvas_id)
    nid = str(node_id)
    try:
        _doc, _row, node = _load_node(cid, nid)
    except ValueError as exc:
        return _fail(str(exc), code="upstream_no_output")
    data = _as_dict(node.get("data"))
    limit = float(timeout_sec if timeout_sec is not None else latch_timeout_sec(data))
    deadline = clock() + max(0.01, limit)
    while clock() < deadline:
        try:
            _doc, _row, node = _load_node(cid, nid)
        except ValueError as exc:
            return _fail(str(exc), code="upstream_no_output")
        ntype = str(node.get("type") or "")
        data = _as_dict(node.get("data"))
        status = str(data.get("status") or data.get("runStatus") or "")
        if status == "failed":
            return _fail(
                str(data.get("errorMessage") or "白模录制失败"),
                code="latch_failed",
                canvas_id=cid,
                node_id=nid,
                type=ntype,
            )
        if run_plan.node_has_real_media(ntype, data):
            aid = 0
            try:
                aid = int(data.get("resultAssetId") or 0)
            except (TypeError, ValueError):
                aid = 0
            return {
                "ok": True,
                "canvas_id": cid,
                "node_id": nid,
                "type": ntype,
                "mode": "latch",
                "result_asset_id": aid,
            }
        sleep(LATCH_POLL_SEC)
    try:
        canvas_ops.fail_export_request(cid, nid, "白模录制超时，已清除闩锁。请打开画布后再试一次。")
    except ValueError:
        pass
    return _fail(
        "白模录制超时，已清除闩锁。请打开画布后再试一次。",
        code="latch_timeout",
        canvas_id=cid,
        node_id=nid,
    )


def latch_white_model(canvas_id: int, node_id: str, *, spawn: str) -> dict[str, Any]:
    if not canvas_ops.editor_is_mounted(canvas_id):
        return {
            "ok": False,
            "code": "editor_not_mounted",
            "canvas_id": int(canvas_id),
            "node_id": str(node_id),
            "open_hash": f"#/canvas?id={int(canvas_id)}",
            "message": "白模录制需要画布编辑器已打开。请打开该画布后再说一次「生成白模视频」。",
        }
    out = canvas_ops.set_export_request(canvas_id, node_id, spawn=spawn)
    out["summary"] = "已通知打开中的画布开始录制白模视频"
    return out


def run_upstream(canvas_id: int, node_id: str, *, spawn: str = "auto") -> dict[str, Any]:
    doc, _row = canvas_ops.load_flow(int(canvas_id))
    plan = run_plan.plan_upstream(
        str(node_id),
        [n for n in doc["nodes"] if isinstance(n, dict)],
        [e for e in doc["edges"] if isinstance(e, dict)],
    )
    if plan.get("blocked"):
        first = plan["blocked"][0]
        return _fail(
            str(first.get("reason") or "上游无法自动运行"),
            code="upstream_blocked",
            blocked=plan["blocked"],
        )
    ran: list[dict[str, Any]] = []
    for layer in plan.get("layers") or []:
        for nid in layer:
            one = run_local_node(canvas_id, str(nid), ensure_upstream=False, spawn=spawn)
            ran.append({"node_id": str(nid), "type": one.get("type"), "ok": bool(one.get("ok"))})
            if not one.get("ok"):
                one["upstream"] = ran
                return one
            if one.get("mode") == "latch":
                waited = wait_latch_media(canvas_id, str(nid))
                if not waited.get("ok"):
                    waited["upstream"] = ran
                    return waited
                one = waited
            try:
                _doc, _row, node = _load_node(canvas_id, str(nid))
            except ValueError as exc:
                return _fail(str(exc), code="upstream_no_output", upstream=ran)
            ntype = str(node.get("type") or "")
            if ntype in run_plan.PIPELINE_RUNNABLE or ntype in run_plan.PIPELINE_LATCH:
                if not run_plan.node_has_real_media(ntype, _as_dict(node.get("data"))):
                    return _fail(
                        f"上游「{ntype}」运行后仍没有输出",
                        code="upstream_no_output",
                        node_id=str(nid),
                        type=ntype,
                        upstream=ran,
                    )
    return {"ok": True, "upstream": ran}


def run_local_node(
    canvas_id: int,
    node_id: str,
    *,
    ensure_upstream: bool = True,
    spawn: str = "auto",
    generate_runner: Any = None,
) -> dict[str, Any]:
    cid = int(canvas_id)
    nid = str(node_id or "").strip()
    if not nid:
        return _fail("canvas_id 与 node_id 必填")
    try:
        _doc, _row, node = _load_node(cid, nid)
    except ValueError as exc:
        return _fail(str(exc))
    ntype = str(node.get("type") or "")
    if ensure_upstream:
        prepared = run_upstream(cid, nid, spawn=spawn)
        if not prepared.get("ok"):
            return prepared
        upstream_rows = prepared.get("upstream") or []
    else:
        upstream_rows = []

    if ntype in UNSUPPORTED:
        return _fail(UNSUPPORTED[ntype], type=ntype)
    try:
        if ntype in run_plan.TOOL_TYPES:
            out = run_tool_node(cid, nid)
        elif ntype == run_plan.SKETCH_TYPE:
            out = run_sketch_node(cid, nid, spawn=spawn)
        elif ntype == run_plan.WM_TYPE:
            out = latch_white_model(cid, nid, spawn=spawn)
        elif ntype in look_ops.ENGINE_TYPES or ntype in look_ops.BATCH_TYPES:
            runner = generate_runner
            if runner is None:
                return _fail("生成节点请用 canvas_run_generate")
            out = runner(canvas_id=cid, node_id=nid, ensure_upstream=False)
            if isinstance(out, dict):
                out = dict(out)
                out.setdefault("mode", "generate")
                out.setdefault("type", ntype)
        else:
            return _fail(f"节点类型 {ntype} 不支持 canvas_run_node", type=ntype)
    except ValueError as exc:
        return _fail(str(exc), type=ntype)
    if isinstance(out, dict):
        out.setdefault("upstream", upstream_rows)
    return out
