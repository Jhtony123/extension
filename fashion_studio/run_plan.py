"""Upstream pipeline plan for canvas_run_node / canvas_run_generate.

Mirrors ui-src/src/lib/runPipelinePlan.ts for tools + sketch + white-model latch.
Policy A: empty runninghub / comfyui / lightbox nodes block. Empty generate
engines also block on the MCP path (do not cascade paid jobs).
"""
from __future__ import annotations

from typing import Any

import incoming_media
import pipeline_policy

_MCP = pipeline_policy.load_pipeline_profile("mcp")
PIPELINE_RUNNABLE = _MCP["runnable"]
PIPELINE_PASSTHROUGH = _MCP["passthrough"]
PIPELINE_LATCH = _MCP["latch"]
PIPELINE_MANUAL = _MCP["manual"]
SKETCH_TYPE = "sketchBoard"
WM_TYPE = "whiteModelMotion"
TOOL_TYPES = PIPELINE_RUNNABLE - {SKETCH_TYPE}
MANUAL_MESSAGES: dict[str, str] = {
    "runninghub": "上游 RunningHub 节点尚未生成，请先对该节点授权运行",
    "comfyui": "上游 ComfyUI 节点尚未生成，请先对该节点授权运行",
    "gridEditor": "上游宫格编辑尚未导出，请先在节点内完成",
    "videoEdit": "上游视频编辑尚未导出，请先在节点内完成",
    "aiGenerate": "上游生图尚未生成，请先对该节点授权出图",
    "aiVideoGenerate": "上游视频尚未生成，请先对该节点授权出片",
    "aiTts": "上游语音尚未生成，请先对该节点授权合成",
}


def _as_dict(raw: Any) -> dict[str, Any]:
    return dict(raw) if isinstance(raw, dict) else {}


def _files_have_path(data: dict[str, Any]) -> bool:
    for key in ("files", "resultFiles"):
        raw = data.get(key)
        if not isinstance(raw, list):
            continue
        for item in raw:
            if isinstance(item, dict) and str(item.get("path") or "").strip():
                return True
    return False


def node_has_real_media(ntype: str | None, data: dict[str, Any] | None) -> bool:
    d = data or {}
    for key in ("mediaUrl", "imageUrl", "resultUrl"):
        if isinstance(d.get(key), str) and str(d.get(key)).strip():
            return True
    for key in ("assetId", "resultAssetId"):
        raw = d.get(key)
        try:
            if raw not in (None, "") and int(raw) > 0:
                return True
        except (TypeError, ValueError):
            pass
    urls = d.get("imageUrls")
    if isinstance(urls, list) and any(isinstance(u, str) and u.strip() for u in urls):
        return True
    if _files_have_path(d):
        return True
    if ntype in incoming_media.BATCH_TYPES:
        if incoming_media.look_ref_slots(str(ntype), d):
            return True
        if incoming_media.look_ref_slots(str(ntype), d, 0):
            return True
    return False


def _media_incoming(target_id: str, edges: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        e
        for e in edges
        if str(e.get("target") or "") == target_id and not incoming_media.is_prompt_edge(e)
    ]


def _topo_layers(need_run: set[str], edges: list[dict[str, Any]]) -> list[list[str]]:
    indeg = {nid: 0 for nid in need_run}
    outs: dict[str, list[str]] = {nid: [] for nid in need_run}
    for edge in edges:
        src = str(edge.get("source") or "")
        dst = str(edge.get("target") or "")
        if src not in need_run or dst not in need_run:
            continue
        if incoming_media.is_prompt_edge(edge):
            continue
        outs[src].append(dst)
        indeg[dst] = indeg.get(dst, 0) + 1
    layers: list[list[str]] = []
    ready = [nid for nid in need_run if indeg.get(nid, 0) == 0]
    placed: set[str] = set()
    while ready:
        layers.append(list(ready))
        nxt: list[str] = []
        for nid in ready:
            placed.add(nid)
            for dst in outs.get(nid) or []:
                indeg[dst] = indeg.get(dst, 0) - 1
                if indeg[dst] == 0 and dst not in placed:
                    nxt.append(dst)
        ready = nxt
    return layers


def plan_upstream(
    target_id: str,
    nodes: list[Any],
    edges: list[Any],
) -> dict[str, Any]:
    node_list = [n for n in nodes if isinstance(n, dict)]
    edge_list = [e for e in edges if isinstance(e, dict)]
    by_id = {str(n.get("id") or ""): n for n in node_list}
    blocked: list[dict[str, str]] = []
    need_run: set[str] = set()
    visiting: set[str] = set()
    visited: set[str] = set()

    def walk(nid: str) -> None:
        if nid == target_id or nid in visited:
            return
        if nid in visiting:
            blocked.append({"node_id": nid, "reason": "画布连线存在循环，无法按流水线运行"})
            return
        node = by_id.get(nid)
        if node is None:
            return
        visiting.add(nid)
        ntype = str(node.get("type") or "")
        data = _as_dict(node.get("data"))
        if node_has_real_media(ntype, data):
            visiting.discard(nid)
            visited.add(nid)
            return
        incoming = _media_incoming(nid, edge_list)
        if ntype in PIPELINE_MANUAL:
            blocked.append(
                {
                    "node_id": nid,
                    "reason": MANUAL_MESSAGES.get(ntype)
                    or f"上游「{ntype or '节点'}」没有可用输出，且无法自动运行",
                }
            )
            visiting.discard(nid)
            visited.add(nid)
            return
        if ntype in PIPELINE_PASSTHROUGH or (
            ntype not in PIPELINE_RUNNABLE
            and ntype not in PIPELINE_LATCH
            and incoming
        ):
            for edge in incoming:
                walk(str(edge.get("source") or ""))
            visiting.discard(nid)
            visited.add(nid)
            return
        if ntype in PIPELINE_RUNNABLE or ntype in PIPELINE_LATCH:
            for edge in incoming:
                walk(str(edge.get("source") or ""))
            need_run.add(nid)
            visiting.discard(nid)
            visited.add(nid)
            return
        if ntype == "mediaInput":
            blocked.append({"node_id": nid, "reason": "上游参考图没有素材，请先上传或更换图片"})
        elif not incoming:
            blocked.append(
                {
                    "node_id": nid,
                    "reason": f"上游「{ntype or '节点'}」没有可用输出，且没有输入连线",
                }
            )
        else:
            blocked.append(
                {
                    "node_id": nid,
                    "reason": f"上游「{ntype or '节点'}」没有可用输出，且无法自动运行",
                }
            )
        visiting.discard(nid)
        visited.add(nid)

    for edge in _media_incoming(target_id, edge_list):
        walk(str(edge.get("source") or ""))

    layers = _topo_layers(need_run, edge_list)
    placed = {nid for layer in layers for nid in layer}
    cycle_reason = "画布连线存在循环，无法按流水线运行"
    blocked_ids = {b["node_id"] for b in blocked}
    for nid in need_run:
        if nid not in placed and nid not in blocked_ids:
            blocked.append({"node_id": nid, "reason": cycle_reason})
            blocked_ids.add(nid)

    return {
        "layers": layers,
        "blocked": blocked,
    }
