"""Server-side React Flow graph ops for fashion_studio canvases."""
from __future__ import annotations

import copy
import json
import re
import uuid
from pathlib import Path
from typing import Any

import custom_nodes
import incoming_media
import node_contract
from storage import (
    _require_lastrowid,
    asset_display_title,
    get_asset,
    get_canvas_snapshot,
    get_rh_app,
    insert_canvas_snapshot,
    list_canvas_snapshots,
    read_connection,
    reconcile_mislabeled_media_files,
    write_connection,
)

NODE_TYPES = (
    "mediaInput",
    "mediaOutput",
    "aiGenerate",
    "aiVideoGenerate",
    "aiTts",
    "imageOutput",
    "textNote",
    "imageEdit",
    "runninghub",
    "comfyui",
    "imageCompare",
    "framePair",
    "videoEdit",
    "resize",
    "combine",
    "gridCrop",
    "gridEditor",
    "cinematic",
    "videoMotion",
    "multiAngleVisual",
    "portraitMaster",
    "poseMaster",
    "textJoin",
    "sceneBrief",
    "batchLook",
    "batchMultiLook",
    "dataTable",
    "whiteModelMotion",
    "sketchBoard",
)

_TOOLBOX = {
    "cinematic",
    "videoMotion",
    "whiteModelMotion",
    "sketchBoard",
    "multiAngleVisual",
    "portraitMaster",
    "poseMaster",
    "textJoin",
    "textNote",
    "sceneBrief",
    "batchLook",
    "batchMultiLook",
    "dataTable",
}
_TOOLS = {
    "resize",
    "combine",
    "gridCrop",
    "gridEditor",
    "framePair",
    "videoEdit",
    "imageCompare",
}

_PROMPT_SOURCES = {
    "textNote",
    "textJoin",
    "cinematic",
    "videoMotion",
    "multiAngleVisual",
    "portraitMaster",
    "poseMaster",
    "sceneBrief",
}
_PROMPT_TARGETS = {
    "aiGenerate",
    "aiVideoGenerate",
    "aiTts",
    "runninghub",
    "comfyui",
    "textJoin",
    "batchLook",
    "batchMultiLook",
}
_MEDIA_TYPES = {
    "mediaInput",
    "mediaOutput",
    "aiGenerate",
    "aiVideoGenerate",
    "aiTts",
    "imageOutput",
    "imageEdit",
    "runninghub",
    "comfyui",
    "imageCompare",
    "framePair",
    "videoEdit",
    "resize",
    "combine",
    "gridCrop",
    "gridEditor",
    "multiAngleVisual",
    "sceneBrief",
    "batchLook",
    "batchMultiLook",
}
_MEDIA_OUT_ONLY: set[str] = {"whiteModelMotion", "sketchBoard"}


def _as_dict(raw: Any) -> dict[str, Any]:
    if raw is None or raw == "":
        return {}
    if isinstance(raw, dict):
        return dict(raw)
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def _as_list(raw: Any) -> list[Any]:
    return list(raw) if isinstance(raw, list) else []


def parse_flow(raw: Any) -> dict[str, Any]:
    doc = _as_dict(raw)
    nodes = doc.get("nodes")
    edges = doc.get("edges")
    return {
        "nodes": list(nodes) if isinstance(nodes, list) else [],
        "edges": list(edges) if isinstance(edges, list) else [],
        "viewport": doc.get("viewport")
        if isinstance(doc.get("viewport"), dict)
        else {"x": 0, "y": 0, "zoom": 1},
    }


def dump_flow(doc: dict[str, Any]) -> str:
    return json.dumps(
        {
            "nodes": list(doc.get("nodes") or []),
            "edges": list(doc.get("edges") or []),
            "viewport": doc.get("viewport") or {"x": 0, "y": 0, "zoom": 1},
        },
        ensure_ascii=False,
    )


def _custom_spec(node_type: str) -> dict[str, Any] | None:
    if node_type in NODE_TYPES:
        return None
    return custom_nodes.get_spec(node_type)


def is_known_type(node_type: str) -> bool:
    return node_type in NODE_TYPES or _custom_spec(node_type) is not None


def _prompt_out(node_type: str) -> bool:
    spec = _custom_spec(node_type)
    if spec:
        return bool(spec.get("prompt_out"))
    return node_type in _PROMPT_SOURCES


def _prompt_in(node_type: str) -> bool:
    spec = _custom_spec(node_type)
    if spec:
        return bool(spec.get("prompt_in"))
    return node_type in _PROMPT_TARGETS


def _media_out(node_type: str) -> bool:
    spec = _custom_spec(node_type)
    if spec:
        return bool(spec.get("media_out"))
    return node_type in _MEDIA_TYPES or node_type in _MEDIA_OUT_ONLY


def _media_in(node_type: str) -> bool:
    spec = _custom_spec(node_type)
    if spec:
        return bool(spec.get("media_in"))
    return node_type in _MEDIA_TYPES or node_type == "multiAngleVisual"


def _node_ports(node_type: str) -> dict[str, bool]:
    return node_contract.ports_for(
        node_type,
        media_in=_media_in(node_type),
        media_out=_media_out(node_type),
        prompt_in=_prompt_in(node_type),
        prompt_out=_prompt_out(node_type),
    )


def connect_kind_error(src_t: str, dst_t: str, kind: str) -> str | None:
    """Return lint code if this edge kind is illegal, else None."""
    if kind == "prompt":
        if not _prompt_out(src_t) or not _prompt_in(dst_t):
            return "bad_prompt_edge"
        return None
    if src_t == "mediaInput" and dst_t in _BATCH_TYPES:
        return "batch_media_input"
    if not _media_out(src_t) or not _media_in(dst_t):
        return "bad_media_edge"
    return None


def node_size(node_type: str) -> tuple[int, int]:
    spec = _custom_spec(node_type)
    if spec:
        return int(spec.get("width") or 300), int(spec.get("height") or 340)
    if node_type == "batchLook":
        return 360, 620
    if node_type == "batchMultiLook":
        return 400, 720
    if node_type == "whiteModelMotion":
        return 340, 480
    if node_type == "sketchBoard":
        return 340, 480
    if node_type == "textNote":
        return 220, 180
    if node_type == "dataTable":
        return 720, 420
    if node_type == "textJoin":
        return 248, 260
    if node_type in _TOOLBOX:
        return 300, 340
    if node_type in _TOOLS:
        return 200, 220
    return 280, 240


def default_node_data(node_type: str) -> dict[str, Any]:
    spec = _custom_spec(node_type)
    if spec:
        return custom_nodes.default_node_data(spec)
    base: dict[str, Any] = {"handleLayout": "lr", "tags": []}
    if node_type == "mediaInput":
        base.update({"label": "上传素材", "mediaKind": "image"})
    elif node_type in {"mediaOutput", "imageOutput"}:
        base.update({"label": "输出素材", "mediaKind": "image", "librarySave": "idle"})
    elif node_type == "aiGenerate":
        base.update(
            {
                "status": "idle",
                "prompt": "",
                "promptText": "",
                "acceptsPrompt": True,
                "promptLocked": False,
                "size": "1024*1024",
                "aspect": "auto",
                "quality": "medium",
                "resolution": "1k",
            }
        )
    elif node_type == "aiVideoGenerate":
        base.update(
            {
                "status": "idle",
                "prompt": "",
                "promptText": "",
                "acceptsPrompt": True,
                "resolution": "720P",
                "duration": 5,
                "ratio": "adaptive",
                "mode": "t2v",
            }
        )
    elif node_type == "aiTts":
        base.update(
            {
                "status": "idle",
                "prompt": "",
                "promptText": "",
                "acceptsPrompt": True,
                "voice": "",
            }
        )
    elif node_type == "textNote":
        base.update({"text": "", "promptText": "", "prompt": ""})
    elif node_type == "dataTable":
        import table_ops

        base.update(table_ops.default_table())
    elif node_type == "imageEdit":
        base.update({"status": "idle", "editType": "adjust"})
    elif node_type == "resize":
        base.update(
            {
                "status": "idle",
                "sizePreset": "custom",
                "width": 1024,
                "height": 1024,
                "edge": "long",
                "fit": "cover",
            }
        )
    elif node_type == "combine":
        base.update({"status": "idle", "direction": "horizontal"})
    elif node_type == "gridCrop":
        base.update({"status": "idle", "rows": 2, "cols": 2})
    elif node_type == "videoEdit":
        base.update({"status": "idle", "inMs": 0, "outMs": 0})
    elif node_type == "runninghub":
        base.update({"status": "idle", "appName": ""})
    elif node_type == "comfyui":
        base.update(
            {
                "source": "comfyui",
                "status": "idle",
                "fieldValues": {},
                "nodeInfoList": [],
                "prompt": "",
                "promptText": "",
                "acceptsPrompt": True,
                "promptLocked": False,
            }
        )
    elif node_type == "sceneBrief":
        base.update(
            {
                "label": "场景出图",
                "productInfo": "",
                "style": "",
                "size": "1024*1024",
                "resolution": "1k",
                "extra": "",
                "variants": [],
                "selected": [],
                "promptText": "",
                "prompt": "",
            }
        )
    elif node_type == "batchLook":
        base.update(
            {
                "label": "single-look批量生成",
                "systemPrompt": "",
                "refAssetIds": [],
                "refRoles": [],
                "refKinds": [],
                "looks": [""],
                "selected": [],
                "jobGapSec": 3,
                "runStrategy": "stagger",
                "runConcurrency": 5,
                "lookRetry": 2,
                "runLimit": "all",
                "acceptsPrompt": True,
                "promptText": "",
                "promptLocked": False,
            }
        )
    elif node_type == "batchMultiLook":
        base.update(
            {
                "label": "multi-look批量生成",
                "systemPrompt": "",
                "refAssetIds": [],
                "refRoles": [],
                "refKinds": [],
                "lookRefAssetIds": [],
                "lookRefRoles": [],
                "lookRefKinds": [],
                "looks": [""],
                "selected": [],
                "jobGapSec": 3,
                "runStrategy": "stagger",
                "runConcurrency": 5,
                "lookRetry": 2,
                "runLimit": "all",
                "acceptsPrompt": True,
                "promptText": "",
                "promptLocked": False,
            }
        )
    elif node_type == "whiteModelMotion":
        import wm_dsl

        payload = wm_dsl.default_node_payload()
        base.update(payload)
    elif node_type == "sketchBoard":
        import sketch_dsl

        payload = sketch_dsl.default_node_payload()
        base.update(payload)
    else:
        base.update({"status": "idle"})
    return base


def _new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:10]}"


_PLACE_GAP = 48.0
_PLACE_PAD = 24.0


def _node_rect(node: dict[str, Any]) -> tuple[float, float, float, float]:
    pos = _as_dict(node.get("position"))
    return (
        float(pos.get("x") or 0),
        float(pos.get("y") or 0),
        max(1.0, float(node.get("width") or 200)),
        max(1.0, float(node.get("height") or 160)),
    )


def _rects_overlap(
    ax: float,
    ay: float,
    aw: float,
    ah: float,
    bx: float,
    by: float,
    bw: float,
    bh: float,
    *,
    pad: float = _PLACE_PAD,
) -> bool:
    return not (
        ax + aw + pad <= bx
        or bx + bw + pad <= ax
        or ay + ah + pad <= by
        or by + bh + pad <= ay
    )


def _resolve_free_slot(
    start_x: float,
    start_y: float,
    width: float,
    height: float,
    nodes: list[dict[str, Any]],
    *,
    shift: str = "right",
) -> dict[str, float]:
    """Stay in a short column beside the anchor. Do not walk across the canvas."""
    occupied = [
        _node_rect(node) for node in nodes if isinstance(node, dict)
    ]
    origin_x = float(round(start_x))
    origin_y = float(round(start_y))
    step_y = float(height) + 16.0
    step_x = float(width) + _PLACE_GAP
    direction = -1.0 if shift == "left" else 1.0
    for col in range(4):
        for row in range(8):
            x = origin_x + direction * col * step_x
            y = origin_y + row * step_y
            if not any(
                _rects_overlap(x, y, width, height, ox, oy, ow, oh)
                for ox, oy, ow, oh in occupied
            ):
                return {"x": x, "y": y}
    return {"x": origin_x, "y": origin_y}


def _place(nodes: list[dict[str, Any]], width: int, height: int) -> dict[str, float]:
    if not nodes:
        return {"x": 120.0, "y": 100.0}
    max_x = -1e9
    y_sum = 0.0
    n = 0
    for node in nodes:
        if not isinstance(node, dict):
            continue
        x, y, w, _h = _node_rect(node)
        max_x = max(max_x, x + w)
        y_sum += y
        n += 1
    preferred_x = max_x + _PLACE_GAP
    preferred_y = (y_sum / n if n else 100.0)
    return _resolve_free_slot(
        preferred_x, preferred_y, float(width), float(height), nodes
    )


def _place_upstream(
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
    target_id: str,
    width: int,
    height: int,
) -> dict[str, float]:
    """Sit a new media carrier to the left of the consumer, avoiding overlaps."""
    target = _find_node(nodes, target_id)
    if target is None:
        return _place(nodes, width, height)
    pos = _as_dict(target.get("position"))
    incoming = sum(
        1
        for edge in edges
        if isinstance(edge, dict) and str(edge.get("target") or "") == target_id
    )
    preferred_x = float(pos.get("x") or 0) - float(width) - _PLACE_GAP
    preferred_y = float(pos.get("y") or 0) + min(incoming, 4) * (float(height) + 16.0)
    return _resolve_free_slot(
        preferred_x,
        preferred_y,
        float(width),
        float(height),
        nodes,
        shift="left",
    )


def _place_downstream(
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
    source_id: str,
    width: int,
    height: int,
) -> dict[str, float]:
    """Sit a new node to the right of the source, avoiding overlaps."""
    source = _find_node(nodes, source_id)
    if source is None:
        return _place(nodes, width, height)
    pos = _as_dict(source.get("position"))
    outgoing = sum(
        1
        for edge in edges
        if isinstance(edge, dict) and str(edge.get("source") or "") == source_id
    )
    sw = float(source.get("width") or 200)
    preferred_x = float(pos.get("x") or 0) + sw + _PLACE_GAP
    preferred_y = float(pos.get("y") or 0) + min(outgoing, 4) * (float(height) + 16.0)
    return _resolve_free_slot(
        preferred_x, preferred_y, float(width), float(height), nodes
    )


def hydrate_media_from_asset(data: dict[str, Any], asset_id: int) -> dict[str, Any]:
    """Fill mediaUrl/kind so a mediaInput preview is not a broken stub."""
    row = get_asset(int(asset_id))
    if not row:
        raise ValueError(f"素材不存在: {asset_id}")
    kind = str(row.get("media_kind") or "image").strip().lower()
    if kind not in {"image", "video", "audio"}:
        kind = "image"
    from library_paths import preview_url_for_asset

    path = str(row.get("origin_path") or row.get("file_path") or row.get("thumbnail_path") or "").strip()
    out = dict(data)
    out["assetId"] = int(asset_id)
    out["mediaKind"] = kind
    url = preview_url_for_asset(int(asset_id))
    out["mediaUrl"] = url
    out["imageUrl"] = url
    if path:
        out["filePath"] = path
    name = asset_display_title(row)
    current_label = str(out.get("label") or "").strip()
    filename = str(row.get("filename") or "").strip()
    if name and current_label in {"", "上传素材", "输出素材", filename}:
        out["label"] = name
    return out


def _find_node(nodes: list[Any], node_id: str) -> dict[str, Any] | None:
    for node in nodes:
        if isinstance(node, dict) and str(node.get("id") or "") == node_id:
            return node
    return None


_DEFAULT_PROMPT_CHARS = 240
_MAX_PROMPT_CHARS = 4000
_GRAPH_INCLUDE_KEYS = frozenset(
    {"looks", "sceneDsl", "sketchDsl", "annotateDsl", "refAssetIds", "lookRefAssetIds", "table"}
)
_GRAPH_CORE_ALWAYS = frozenset({"id", "type"})


def clamp_prompt_chars(value: Any, default: int = _DEFAULT_PROMPT_CHARS) -> int:
    if value is None or value == "":
        return default
    try:
        return max(1, min(int(value), _MAX_PROMPT_CHARS))
    except (TypeError, ValueError):
        return default


def summarize_node(
    node: dict[str, Any],
    *,
    incoming: list[dict[str, Any]] | None = None,
    include: set[str] | frozenset[str] | None = None,
    fields: set[str] | frozenset[str] | None = None,
    prompt_chars: int = _DEFAULT_PROMPT_CHARS,
) -> dict[str, Any]:
    data = _as_dict(node.get("data"))
    pos = _as_dict(node.get("position"))
    prompt = str(data.get("prompt") or data.get("promptText") or data.get("text") or "")
    chars = clamp_prompt_chars(prompt_chars)
    out: dict[str, Any] = {
        "id": node.get("id"),
        "type": node.get("type"),
        "x": pos.get("x"),
        "y": pos.get("y"),
        "label": data.get("label") or data.get("appName") or "",
        "prompt": prompt[:chars],
        "status": data.get("status"),
        "asset_id": data.get("assetId") or data.get("resultAssetId"),
        "media_kind": data.get("mediaKind"),
    }
    if len(prompt) > chars:
        out["prompt_len"] = len(prompt)
    if incoming:
        out["incomingMedia"] = incoming
    extra = {str(k).strip() for k in (include or set()) if str(k).strip() in _GRAPH_INCLUDE_KEYS}
    if "looks" in extra:
        raw_looks = data.get("looks")
        out["looks"] = list(raw_looks) if isinstance(raw_looks, list) else []
    if "sceneDsl" in extra:
        out["sceneDsl"] = data.get("sceneDsl") if data.get("sceneDsl") not in (None,) else {}
    if "sketchDsl" in extra:
        out["sketchDsl"] = data.get("sketchDsl") if data.get("sketchDsl") not in (None,) else {}
    annotate_raw = data.get("annotateDsl")
    if isinstance(annotate_raw, dict):
        marks = annotate_raw.get("marks")
        n_marks = len(marks) if isinstance(marks, list) else 0
        if n_marks:
            out["annotate_marks"] = n_marks
            note = str(annotate_raw.get("note") or "").strip()
            if note:
                out["annotate_note"] = note[:120]
        if "annotateDsl" in extra:
            out["annotateDsl"] = annotate_raw
    elif "annotateDsl" in extra:
        out["annotateDsl"] = {}
    if "refAssetIds" in extra:
        raw_refs = data.get("refAssetIds")
        out["refAssetIds"] = list(raw_refs) if isinstance(raw_refs, list) else []
    if "lookRefAssetIds" in extra:
        raw_look_refs = data.get("lookRefAssetIds")
        out["lookRefAssetIds"] = list(raw_look_refs) if isinstance(raw_look_refs, list) else []
    if "table" in extra and str(node.get("type") or "") == "dataTable":
        import table_ops

        tbl = table_ops.normalize_table(data)
        out["table"] = {
            "columns": [{"id": c["id"], "name": c["name"], "type": c["type"]} for c in tbl["columns"]],
            "rowCount": len(tbl["rows"]),
            "nonempty": len(table_ops.nonempty_rows(tbl)),
            "preview": [
                {
                    "id": r.get("id"),
                    "prompt": str(table_ops.storyboard_of_row(r, tbl["columns"]).get("prompt") or "")[:chars],
                }
                for r in tbl["rows"][:3]
            ],
        }
    if fields:
        keep = _GRAPH_CORE_ALWAYS | {str(k).strip() for k in fields if str(k).strip()}
        out = {k: v for k, v in out.items() if k in keep}
    return out


def summarize_edge(edge: dict[str, Any]) -> dict[str, Any]:
    data = _as_dict(edge.get("data"))
    kind = data.get("kind") or (
        "prompt" if edge.get("sourceHandle") == "prompt" else "media"
    )
    return {
        "id": edge.get("id"),
        "source": edge.get("source"),
        "target": edge.get("target"),
        "kind": kind,
    }


def get_canvas_row(canvas_id: int) -> dict[str, Any] | None:
    with read_connection() as conn:
        row = conn.execute(
            "SELECT id, group_id, name, flow_json, metadata, thumbnail_path, "
            "version, created_at, updated_at FROM ext_fs_canvases WHERE id = ?",
            (canvas_id,),
        ).fetchone()
        return dict(row) if row else None


def list_canvas_rows(*, group_id: int | None = None, limit: int = 50) -> list[dict[str, Any]]:
    clauses = ["1=1"]
    params: list[Any] = []
    if group_id is not None:
        clauses.append("group_id = ?")
        params.append(group_id)
    params.append(max(1, min(int(limit), 200)))
    sql = (
        "SELECT id, group_id, name, thumbnail_path, version, created_at, updated_at "
        f"FROM ext_fs_canvases WHERE {' AND '.join(clauses)} "
        "ORDER BY updated_at DESC LIMIT ?"
    )
    with read_connection() as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def insert_canvas(
    *,
    name: str = "",
    group_id: int | None = None,
    flow: dict[str, Any] | None = None,
) -> int:
    label = str(name or "").strip()
    if not label:
        raise ValueError("画布名称不能为空")
    from library_paths import (
        assert_canvas_name_available,
        is_untitled_canvas_name,
        require_library_root,
        sync_canvas_output_dir,
    )

    if is_untitled_canvas_name(label):
        raise ValueError("请使用正式名称，不能使用「未命名画布」")
    require_library_root()
    assert_canvas_name_available(label)
    payload = dump_flow(flow or parse_flow(None))
    with write_connection() as conn:
        cur = conn.execute(
            "INSERT INTO ext_fs_canvases (group_id, name, flow_json, metadata) "
            "VALUES (?, ?, ?, '{}')",
            (group_id, label, payload),
        )
        cid = _require_lastrowid(cur)
    sync_canvas_output_dir(int(cid), label)
    return cid


def save_canvas_flow_cas(
    canvas_id: int,
    doc: dict[str, Any],
    *,
    expected_version: int,
    name: str | None = None,
) -> dict[str, Any]:
    """Write flow only when row.version == expected_version."""
    payload = dump_flow(doc)
    label = str(name).strip() if name is not None and str(name).strip() else None
    with write_connection() as conn:
        row = conn.execute(
            "SELECT version FROM ext_fs_canvases WHERE id = ?",
            (canvas_id,),
        ).fetchone()
        if row is None:
            raise ValueError(f"画布不存在: {canvas_id}")
        current = int(row["version"] or 0)
        if current != int(expected_version):
            return {
                "ok": False,
                "conflict": True,
                "canvas_id": canvas_id,
                "version": current,
                "message": f"画布 version 冲突: 本地 {expected_version}，服务端 {current}",
            }
        if label is not None:
            cur = conn.execute(
                "UPDATE ext_fs_canvases SET name = ?, flow_json = ?, "
                "version = COALESCE(version, 1) + 1, updated_at = CURRENT_TIMESTAMP "
                "WHERE id = ? AND version = ?",
                (label, payload, canvas_id, current),
            )
        else:
            cur = conn.execute(
                "UPDATE ext_fs_canvases SET flow_json = ?, "
                "version = COALESCE(version, 1) + 1, updated_at = CURRENT_TIMESTAMP "
                "WHERE id = ? AND version = ?",
                (payload, canvas_id, current),
            )
        if cur.rowcount <= 0:
            latest = conn.execute(
                "SELECT version FROM ext_fs_canvases WHERE id = ?",
                (canvas_id,),
            ).fetchone()
            ver = int(latest["version"]) if latest else current
            return {
                "ok": False,
                "conflict": True,
                "canvas_id": canvas_id,
                "version": ver,
                "message": f"画布 version 冲突: 本地 {expected_version}，服务端 {ver}",
            }
        new_row = conn.execute(
            "SELECT version FROM ext_fs_canvases WHERE id = ?", (canvas_id,)
        ).fetchone()
        return {
            "ok": True,
            "canvas_id": canvas_id,
            "version": int(new_row["version"]) if new_row else current + 1,
        }


def save_canvas_flow(canvas_id: int, doc: dict[str, Any], *, name: str | None = None) -> int:
    payload = dump_flow(doc)
    with write_connection() as conn:
        if name is not None and str(name).strip():
            cur = conn.execute(
                "UPDATE ext_fs_canvases SET name = ?, flow_json = ?, "
                "version = COALESCE(version, 1) + 1, updated_at = CURRENT_TIMESTAMP "
                "WHERE id = ?",
                (str(name).strip(), payload, canvas_id),
            )
        else:
            cur = conn.execute(
                "UPDATE ext_fs_canvases SET flow_json = ?, "
                "version = COALESCE(version, 1) + 1, updated_at = CURRENT_TIMESTAMP "
                "WHERE id = ?",
                (payload, canvas_id),
            )
        if cur.rowcount <= 0:
            raise ValueError(f"画布不存在: {canvas_id}")
        row = conn.execute(
            "SELECT version FROM ext_fs_canvases WHERE id = ?", (canvas_id,)
        ).fetchone()
        return int(row["version"]) if row else 0


def rename_canvas(canvas_id: int, name: str) -> bool:
    from library_paths import (
        assert_canvas_name_available,
        is_untitled_canvas_name,
        sync_canvas_output_dir,
    )

    label = str(name or "").strip()
    if not label:
        raise ValueError("画布名称不能为空")
    if is_untitled_canvas_name(label):
        raise ValueError("请使用正式名称，不能使用「未命名画布」")
    assert_canvas_name_available(label, exclude_id=int(canvas_id))
    with write_connection() as conn:
        cur = conn.execute(
            "UPDATE ext_fs_canvases SET name = ?, "
            "version = COALESCE(version, 1) + 1, updated_at = CURRENT_TIMESTAMP "
            "WHERE id = ?",
            (label, canvas_id),
        )
        if cur.rowcount <= 0:
            return False
    sync_canvas_output_dir(int(canvas_id), label)
    return True


def delete_canvas(canvas_id: int) -> bool:
    """Drop the canvas row. Caller archives the folder first."""
    with write_connection() as conn:
        cur = conn.execute(
            "DELETE FROM ext_fs_canvases WHERE id = ?",
            (int(canvas_id),),
        )
        return cur.rowcount > 0


def load_flow(canvas_id: int) -> tuple[dict[str, Any], dict[str, Any]]:
    try:
        reconcile_mislabeled_media_files()
    except Exception:
        pass
    row = get_canvas_row(canvas_id)
    if not row:
        raise ValueError(f"画布不存在: {canvas_id}")
    return parse_flow(row.get("flow_json")), row


_CLONE_ENGINE_KEYS = (
    "marketAppId",
    "webappId",
    "appName",
    "instanceType",
    "provider",
    "size",
    "aspect",
    "quality",
    "module",
    "model",
    "resolution",
    "ratio",
    "duration",
    "mode",
    "voice",
)


def clone_engine_workflow(
    nodes: list[dict[str, Any]],
    source_id: str,
    node_type: str,
    data: dict[str, Any],
) -> dict[str, Any]:
    """Copy the supermarket workflow from an existing generate node. Caller prompt wins."""
    src = _find_node(nodes, source_id)
    if src is None:
        raise ValueError(f"克隆来源不存在: {source_id}")
    src_type = str(src.get("type") or "")
    if src_type != node_type:
        raise ValueError(f"克隆来源类型是 {src_type}，新节点是 {node_type}")
    src_data = _as_dict(src.get("data"))
    out = dict(data)
    for key in _CLONE_ENGINE_KEYS:
        if key in out and out.get(key) not in (None, ""):
            continue
        if src_data.get(key) not in (None, ""):
            out[key] = copy.deepcopy(src_data.get(key))
    if not isinstance(out.get("nodeInfoList"), list) and isinstance(src_data.get("nodeInfoList"), list):
        out["nodeInfoList"] = copy.deepcopy(src_data.get("nodeInfoList"))
    if not isinstance(out.get("fieldValues"), dict) and isinstance(src_data.get("fieldValues"), dict):
        out["fieldValues"] = copy.deepcopy(src_data.get("fieldValues"))
    if str(out.get("marketAppId") or "").strip():
        try:
            out = apply_listed_catalog(node_type, out)
        except ValueError:
            pass
    prompt = str(out.get("prompt") or out.get("promptText") or "").strip()
    if prompt:
        node_contract.lock_workflow_prompt(out, prompt)
    else:
        key = node_contract.rh_primary_prompt_field_key(out)
        values = out.get("fieldValues")
        if key and isinstance(values, dict):
            cleared = dict(values)
            cleared[key] = ""
            out["fieldValues"] = cleared
    return out


def add_node(
    canvas_id: int,
    node_type: str,
    *,
    x: float | None = None,
    y: float | None = None,
    data: dict[str, Any] | None = None,
    node_id: str | None = None,
    place_left_of: str | None = None,
    place_right_of: str | None = None,
    clone_from: str | None = None,
    touch: bool = True,
    nudge: bool = True,
) -> dict[str, Any]:
    if node_type == "imageOutput":
        node_type = "mediaOutput"
    if not is_known_type(node_type):
        raise ValueError(f"不支持的节点类型: {node_type}")
    doc, row = load_flow(canvas_id)
    nodes = [n for n in doc["nodes"] if isinstance(n, dict)]
    edges = [e for e in doc["edges"] if isinstance(e, dict)]
    nid = str(node_id or "").strip() or _new_id(node_type)
    if _find_node(nodes, nid):
        raise ValueError(f"节点已存在: {nid}")
    w, h = node_size(node_type)
    if x is not None and y is not None:
        # Look children pass nudge=False so the column is not scattered.
        if nudge:
            pos = _resolve_free_slot(float(x), float(y), float(w), float(h), nodes)
        else:
            pos = {"x": float(x), "y": float(y)}
    elif place_left_of:
        pos = _place_upstream(nodes, edges, str(place_left_of), w, h)
    elif place_right_of:
        pos = _place_downstream(nodes, edges, str(place_right_of), w, h)
    else:
        pos = _place(nodes, w, h)
    merged = default_node_data(node_type)
    if data:
        merged.update(data)
    if clone_from:
        merged = clone_engine_workflow(nodes, str(clone_from), node_type, merged)
    raw_aid = merged.get("assetId")
    if raw_aid not in (None, "", 0) and node_type in {"mediaInput", "mediaOutput"}:
        merged = hydrate_media_from_asset(merged, int(raw_aid))
    if touch:
        import agent_presence

        agent_presence.stamp_data(merged)
    node = {
        "id": nid,
        "type": node_type,
        "position": pos,
        "width": w,
        "height": h,
        "style": {"width": w, "height": h},
        "data": merged,
    }
    nodes.append(node)
    doc["nodes"] = nodes
    version = save_canvas_flow(canvas_id, doc)
    return {
        "ok": True,
        "canvas_id": canvas_id,
        "node": summarize_node(node),
        "version": version,
        "name": row.get("name"),
    }


def update_node(
    canvas_id: int,
    node_id: str,
    *,
    data: dict[str, Any] | None = None,
    x: float | None = None,
    y: float | None = None,
) -> dict[str, Any]:
    doc, row = load_flow(canvas_id)
    nodes = [n for n in doc["nodes"] if isinstance(n, dict)]
    node = _find_node(nodes, node_id)
    if node is None:
        raise ValueError(f"节点不存在: {node_id}")
    if x is not None or y is not None:
        pos = dict(node.get("position") or {}) if isinstance(node.get("position"), dict) else {}
        if x is not None:
            pos["x"] = float(x)
        if y is not None:
            pos["y"] = float(y)
        node["position"] = pos
    if data:
        current = dict(node.get("data") or {}) if isinstance(node.get("data"), dict) else {}
        current.update(data)
        import agent_presence

        agent_presence.stamp_data(current)
        node["data"] = current
    doc["nodes"] = nodes
    version = save_canvas_flow(canvas_id, doc)
    return {
        "ok": True,
        "canvas_id": canvas_id,
        "node": summarize_node(node),
        "version": version,
        "name": row.get("name"),
    }


def delete_node(canvas_id: int, node_id: str) -> dict[str, Any]:
    doc, row = load_flow(canvas_id)
    nodes = [
        n
        for n in doc["nodes"]
        if isinstance(n, dict) and str(n.get("id") or "") != node_id
    ]
    if len(nodes) == len([n for n in doc["nodes"] if isinstance(n, dict)]):
        raise ValueError(f"节点不存在: {node_id}")
    edges = [
        e
        for e in doc["edges"]
        if isinstance(e, dict)
        and str(e.get("source") or "") != node_id
        and str(e.get("target") or "") != node_id
    ]
    doc["nodes"] = nodes
    doc["edges"] = edges
    version = save_canvas_flow(canvas_id, doc)
    return {
        "ok": True,
        "canvas_id": canvas_id,
        "deleted": node_id,
        "version": version,
        "name": row.get("name"),
    }


_IMAGE_COMPARE_LAYERS = ("layer-1", "layer-2")


def _image_compare_layer_handle(handle: Any) -> str | None:
    raw = str(handle or "").strip()
    return raw if raw in _IMAGE_COMPARE_LAYERS else None


def _image_compare_slot_map(
    edges: list[dict[str, Any]], target_id: str,
) -> dict[str, dict[str, Any]]:
    assigned: dict[str, dict[str, Any]] = {}
    unassigned: list[dict[str, Any]] = []
    for edge in edges:
        if str(edge.get("target") or "") != target_id:
            continue
        if incoming_media.is_prompt_edge(edge):
            continue
        slot = _image_compare_layer_handle(edge.get("targetHandle"))
        if slot and slot not in assigned:
            assigned[slot] = edge
        else:
            unassigned.append(edge)
    for edge in unassigned:
        for slot in _IMAGE_COMPARE_LAYERS:
            if slot not in assigned:
                assigned[slot] = edge
                break
    return assigned


def _next_image_compare_layer(
    edges: list[dict[str, Any]], target_id: str,
) -> str | None:
    occupied = _image_compare_slot_map(edges, target_id)
    for slot in _IMAGE_COMPARE_LAYERS:
        if slot not in occupied:
            return slot
    return None


def connect_nodes(
    canvas_id: int,
    source: str,
    target: str,
    *,
    kind: str = "media",
    source_handle: str | None = None,
    extra_data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    doc, row = load_flow(canvas_id)
    nodes = [n for n in doc["nodes"] if isinstance(n, dict)]
    src = _find_node(nodes, source)
    dst = _find_node(nodes, target)
    if src is None or dst is None:
        raise ValueError("source 或 target 节点不存在")
    src_t = str(src.get("type") or "")
    dst_t = str(dst.get("type") or "")
    edge_kind = "prompt" if str(kind).strip().lower() == "prompt" else "media"
    if edge_kind == "media" and src_t == "mediaInput" and dst_t in _BATCH_SLOT_TYPES:
        src_data = _as_dict(src.get("data"))
        raw_aid = src_data.get("assetId")
        if raw_aid in (None, "", 0):
            asset_id = 0
        else:
            try:
                asset_id = int(raw_aid)
            except (TypeError, ValueError):
                asset_id = 0
        if asset_id <= 0:
            raise ValueError(
                "batchLook / batchMultiLook 不要外挂 mediaInput。"
                "请 insert_asset 后 canvas_patch_node 写 refAssetIds 或 lookRefAssetIds。"
            )
        return fold_media_into_batch_slots(
            canvas_id,
            target,
            asset_id,
            delete_source_id=source,
        )
    if edge_kind == "prompt":
        if not _prompt_out(src_t) or not _prompt_in(dst_t):
            raise ValueError(f"无法建立 prompt 连线: {src_t} → {dst_t}")
        source_handle, target_handle = "prompt", "image"
        edges = [e for e in doc["edges"] if isinstance(e, dict)]
    else:
        if not _media_out(src_t) or not _media_in(dst_t):
            raise ValueError(f"无法建立 media 连线: {src_t} → {dst_t}")
        edges = [e for e in doc["edges"] if isinstance(e, dict)]
        source_handle = str(source_handle).strip() if source_handle else "image"
        if dst_t == "imageCompare":
            nxt = _next_image_compare_layer(edges, target)
            if not nxt:
                raise ValueError("图像对比节点图层已满（图层1 / 图层2）")
            target_handle = nxt
        else:
            target_handle = "image"
    eid = f"e-{source}-{target}-{edge_kind}"
    if source_handle and str(source_handle) not in {"image", "prompt"}:
        eid = f"e-{source}-{target}-{source_handle}-{edge_kind}"
    for edge in edges:
        same = str(edge.get("source")) == source and str(edge.get("target")) == target
        existing_kind = (edge.get("data") or {}).get("kind") if isinstance(edge.get("data"), dict) else None
        same_handle = str(edge.get("sourceHandle") or "") == str(source_handle or "")
        if same and (existing_kind or "media") == edge_kind and (
            str(source_handle or "") in {"", "image"} or same_handle
        ):
            return {
                "ok": True,
                "already": True,
                "edge": summarize_edge(edge),
                "canvas_id": canvas_id,
                "version": row.get("version"),
            }
    edge_data: dict[str, Any] = {"kind": edge_kind}
    if extra_data:
        edge_data.update(extra_data)
        edge_data["kind"] = edge_kind
    if edge_kind == "media":
        import look_ops

        shared = look_ops.foreign_look_on_engine(nodes, edges, source, target)
        if shared:
            raise ValueError(shared)
    edge = {
        "id": eid,
        "source": source,
        "target": target,
        "sourceHandle": source_handle,
        "targetHandle": target_handle,
        "data": edge_data,
    }
    edges.append(edge)
    doc["edges"] = edges
    version = save_canvas_flow(canvas_id, doc)
    return {
        "ok": True,
        "canvas_id": canvas_id,
        "edge": summarize_edge(edge),
        "version": version,
        "name": row.get("name"),
    }


def disconnect_nodes(
    canvas_id: int,
    *,
    edge_id: str | None = None,
    source: str | None = None,
    target: str | None = None,
) -> dict[str, Any]:
    doc, row = load_flow(canvas_id)
    before = [e for e in doc["edges"] if isinstance(e, dict)]
    kept: list[dict[str, Any]] = []
    removed: list[str] = []
    for edge in before:
        hit = False
        if edge_id and str(edge.get("id") or "") == edge_id:
            hit = True
        elif source and target and str(edge.get("source")) == source and str(edge.get("target")) == target:
            hit = True
        if hit:
            removed.append(str(edge.get("id") or ""))
        else:
            kept.append(edge)
    if not removed:
        raise ValueError("未找到要删除的连线")
    doc["edges"] = kept
    version = save_canvas_flow(canvas_id, doc)
    return {
        "ok": True,
        "canvas_id": canvas_id,
        "deleted_edges": removed,
        "version": version,
        "name": row.get("name"),
    }


def graph_summary(
    canvas_id: int,
    *,
    include: set[str] | frozenset[str] | None = None,
    fields: set[str] | frozenset[str] | None = None,
    prompt_chars: int | None = None,
) -> dict[str, Any]:
    doc, row = load_flow(canvas_id)
    raw_nodes = [n for n in doc["nodes"] if isinstance(n, dict)]
    raw_edges = [e for e in doc["edges"] if isinstance(e, dict)]
    chars = clamp_prompt_chars(prompt_chars)
    nodes = [
        summarize_node(
            n,
            incoming=incoming_media.list_incoming_media(
                raw_nodes, raw_edges, str(n.get("id") or "")
            )
            or None,
            include=include,
            fields=fields,
            prompt_chars=chars,
        )
        for n in raw_nodes
    ]
    edges = [summarize_edge(e) for e in raw_edges]
    return {
        "ok": True,
        "canvas_id": canvas_id,
        "name": row.get("name"),
        "group_id": row.get("group_id"),
        "version": row.get("version"),
        "node_count": len(nodes),
        "edge_count": len(edges),
        "nodes": nodes,
        "edges": edges,
        "prompt_chars": chars,
        "open_hash": f"#/canvas?id={canvas_id}",
    }


_GENERATE_TYPES = frozenset(
    {"aiGenerate", "aiVideoGenerate", "aiTts", "runninghub", "comfyui"}
)
_BATCH_TYPES = frozenset({"batchLook", "batchMultiLook"})
_PROMPT_TOKEN_RE = re.compile(r"(图|视频|音频)(\d+)")


def _issue(
    level: str,
    code: str,
    message: str,
    *,
    node_id: str | None = None,
    edge_id: str | None = None,
) -> dict[str, Any]:
    out = {"level": level, "code": code, "message": message}
    if node_id:
        out["node_id"] = node_id
    if edge_id:
        out["edge_id"] = edge_id
    return out


def _asset_ids_from(raw: Any) -> list[int]:
    return incoming_media._int_ids(raw)


def _flag_source_missing(issues: list[dict[str, Any]], raw_id: Any, node_id: str) -> None:
    for aid in _asset_ids_from(raw_id):
        row = get_asset(aid)
        if row is None or row.get("source_missing"):
            issues.append(
                _issue(
                    "warning",
                    "source_missing",
                    f"素材 {aid} 不存在或源文件缺失",
                    node_id=node_id,
                )
            )


def _batch_wired_to_engine(
    node_id: str,
    raw_nodes: list[dict[str, Any]],
    raw_edges: list[dict[str, Any]],
) -> bool:
    for edge in raw_edges:
        if str(edge.get("source") or "") != node_id:
            continue
        if str(_as_dict(edge.get("data")).get("kind") or "media") == "prompt":
            continue
        dst = _find_node(raw_nodes, str(edge.get("target") or ""))
        dst_t = str((dst or {}).get("type") or "")
        if dst_t in _GENERATE_TYPES:
            return True
    return False


def validate_canvas(canvas_id: int) -> dict[str, Any]:
    doc, row = load_flow(canvas_id)
    raw_nodes = [n for n in doc["nodes"] if isinstance(n, dict)]
    raw_edges = [e for e in doc["edges"] if isinstance(e, dict)]
    ids = {str(n.get("id") or "") for n in raw_nodes}
    issues: list[dict[str, Any]] = []
    for node in raw_nodes:
        nid = str(node.get("id") or "")
        ntype = str(node.get("type") or "")
        if not is_known_type(ntype):
            issues.append(_issue("error", "unknown_type", f"未知节点类型: {ntype}", node_id=nid))
            continue
        data = _as_dict(node.get("data"))
        if ntype in _GENERATE_TYPES:
            prompt = str(data.get("prompt") or data.get("promptText") or data.get("text") or "")
            if not prompt.strip():
                issues.append(
                    _issue("warning", "empty_prompt", "生成节点提示词为空", node_id=nid)
                )
            else:
                incoming = incoming_media.list_incoming_media(raw_nodes, raw_edges, nid)
                have = {str(s.get("token") or "") for s in incoming if s.get("token")}
                mentioned = {m.group(0) for m in _PROMPT_TOKEN_RE.finditer(prompt)}
                missing = sorted(t for t in mentioned if t not in have)
                if missing:
                    issues.append(
                        _issue(
                            "error",
                            "bad_prompt_token",
                            f"提示词用了 {', '.join(missing)} 但没有对应 incomingMedia",
                            node_id=nid,
                        )
                    )
        if ntype == "mediaInput":
            aid = data.get("assetId") or data.get("asset_id")
            _flag_source_missing(issues, aid, nid)
        if ntype == "batchLook":
            refs = [str(x).strip() for x in (data.get("refAssetIds") or []) if str(x).strip()]
            looks = _as_list(data.get("looks"))
            if looks and not refs:
                issues.append(
                    _issue("warning", "missing_batch_refs", "batchLook 有 looks 但 refAssetIds 为空", node_id=nid)
                )
            for raw_id in refs:
                _flag_source_missing(issues, raw_id, nid)
            if looks and not _batch_wired_to_engine(nid, raw_nodes, raw_edges):
                issues.append(
                    _issue("warning", "batch_unconnected", "batchLook 有 looks 但未接到生成节点", node_id=nid)
                )
        if ntype == "batchMultiLook":
            looks = _as_list(data.get("looks"))
            rows = _as_list(data.get("lookRefAssetIds"))
            if looks and len(rows) != len(looks):
                issues.append(
                    _issue(
                        "warning",
                        "look_ref_len",
                        f"lookRefAssetIds 行数 {len(rows)} 与 looks {len(looks)} 不对齐",
                        node_id=nid,
                    )
                )
            for raw_id in rows:
                _flag_source_missing(issues, raw_id, nid)
            if looks and not _batch_wired_to_engine(nid, raw_nodes, raw_edges):
                issues.append(
                    _issue(
                        "warning",
                        "batch_unconnected",
                        "batchMultiLook 有 looks 但未接到生成节点",
                        node_id=nid,
                    )
                )
        if ntype == "dataTable":
            import table_ops

            tbl = table_ops.normalize_table(data)
            filled = table_ops.nonempty_rows(tbl)
            for row in filled:
                for aid in table_ops.row_asset_ids(row, tbl["columns"]):
                    _flag_source_missing(issues, aid, nid)
                shot = table_ops.storyboard_of_row(row, tbl["columns"])
                prompt = str(shot.get("prompt") or "")
                refs = shot.get("refAssetIds") or []
                mentioned = {m.group(0) for m in _PROMPT_TOKEN_RE.finditer(prompt)}
                kinds: list[str] = []
                for raw_id in refs:
                    asset = get_asset(int(raw_id)) if str(raw_id).isdigit() else None
                    kind = str((asset or {}).get("media_kind") or "image")
                    kinds.append(kind if kind in {"image", "video", "audio"} else "image")
                have = table_ops.tokens_for_kinds(kinds)
                missing = sorted(t for t in mentioned if t not in have)
                if missing:
                    issues.append(
                        _issue(
                            "error",
                            "bad_prompt_token",
                            f"行 {row.get('id')} 用了 {', '.join(missing)} 但该行参考不足",
                            node_id=nid,
                        )
                    )
    for edge in raw_edges:
        eid = str(edge.get("id") or "")
        src = str(edge.get("source") or "")
        dst = str(edge.get("target") or "")
        kind = str(_as_dict(edge.get("data")).get("kind") or "media")
        if src not in ids or dst not in ids:
            issues.append(
                _issue("error", "dangling_edge", f"连线端点不存在: {src} → {dst}", edge_id=eid)
            )
            continue
        src_node = _find_node(raw_nodes, src)
        dst_node = _find_node(raw_nodes, dst)
        src_t = str((src_node or {}).get("type") or "")
        dst_t = str((dst_node or {}).get("type") or "")
        code = connect_kind_error(src_t, dst_t, kind)
        if code == "bad_prompt_edge":
            issues.append(
                _issue("error", "bad_prompt_edge", f"非法 prompt 连线: {src_t} → {dst_t}", edge_id=eid)
            )
        elif code == "batch_media_input":
            issues.append(
                _issue(
                    "error",
                    "batch_media_input",
                    "禁止 mediaInput → batch/表格；参考写节点栏或表格单元格",
                    edge_id=eid,
                )
            )
        elif code == "bad_media_edge":
            issues.append(
                _issue("error", "bad_media_edge", f"非法 media 连线: {src_t} → {dst_t}", edge_id=eid)
            )
    import look_ops

    for engine_id in look_ops.engines_with_multiple_looks(raw_nodes, raw_edges):
        issues.append(
            _issue(
                "error",
                "look_engine_shared",
                look_ops.SHARED_LOOK_ENGINE_MESSAGE,
                node_id=engine_id,
            )
        )
    errors = sum(1 for i in issues if i["level"] == "error")
    warnings = sum(1 for i in issues if i["level"] == "warning")
    return {
        "ok": True,
        "canvas_id": canvas_id,
        "name": row.get("name"),
        "version": row.get("version"),
        "error_count": errors,
        "warning_count": warnings,
        "issues": issues,
    }


def snapshot_canvas(canvas_id: int, *, note: str = "") -> dict[str, Any]:
    doc, row = load_flow(canvas_id)
    snap_id = insert_canvas_snapshot(
        canvas_id,
        dump_flow(doc),
        version=int(row.get("version") or 0),
        note=note,
    )
    return {
        "ok": True,
        "canvas_id": canvas_id,
        "snapshot_id": snap_id,
        "version": row.get("version"),
        "note": str(note or "").strip(),
    }


def list_snapshots(canvas_id: int, *, limit: int = 20) -> dict[str, Any]:
    load_flow(canvas_id)
    rows = list_canvas_snapshots(canvas_id, limit=limit)
    return {"ok": True, "canvas_id": canvas_id, "rows": rows, "count": len(rows)}


def restore_snapshot(
    snapshot_id: int,
    *,
    canvas_id: int | None = None,
    expected_version: int | None = None,
) -> dict[str, Any]:
    snap = get_canvas_snapshot(int(snapshot_id))
    if not snap:
        raise ValueError(f"快照不存在: {snapshot_id}")
    cid = int(snap["canvas_id"])
    if canvas_id is not None and int(canvas_id) != cid:
        raise ValueError(f"快照不属于画布 {canvas_id}")
    doc = parse_flow(snap.get("flow_json"))
    if expected_version is not None:
        cas = save_canvas_flow_cas(cid, doc, expected_version=int(expected_version))
        if not cas.get("ok"):
            raise ValueError(str(cas.get("message") or "restore version 冲突"))
        version = int(cas.get("version") or 0)
    else:
        version = save_canvas_flow(cid, doc)
    return {
        "ok": True,
        "canvas_id": cid,
        "snapshot_id": int(snapshot_id),
        "version": version,
        "note": snap.get("note") or "",
    }


_REF_ROLES = ("hero", "pairing", "model", "style")


def _batch_role_at(index: int) -> str:
    if index <= 0:
        return "hero"
    if index == 1:
        return "pairing"
    if index == 2:
        return "model"
    if index == 3:
        return "style"
    return "pairing"


def _asset_media_kind(asset_id: str) -> str:
    try:
        aid = int(str(asset_id).strip())
    except (TypeError, ValueError):
        return "image"
    if aid <= 0:
        return "image"
    row = get_asset(aid) or {}
    kind = str(row.get("media_kind") or "image").strip().lower()
    return kind if kind in {"image", "video", "audio"} else "image"


_BATCH_SLOT_TYPES = {"batchLook", "batchMultiLook"}


def append_asset_to_batch_slots(
    node_type: str,
    data: dict[str, Any],
    asset_id: int,
) -> dict[str, Any]:
    """Put one library id into the node's own slots (no upstream mediaInput)."""
    aid = str(int(asset_id))
    if int(asset_id) <= 0:
        raise ValueError("asset_id 无效")
    out = dict(data)
    if node_type == "batchLook":
        ids = [str(x).strip() for x in (out.get("refAssetIds") or []) if str(x).strip()]
        if aid not in ids:
            ids.append(aid)
        out["refAssetIds"] = ids
        return enrich_batch_ref_slots(node_type, out)
    if node_type != "batchMultiLook":
        raise ValueError(f"不是批量节点: {node_type}")
    raw_looks = out.get("looks")
    looks = raw_looks if isinstance(raw_looks, list) else []
    n_looks = max(len(looks), 1)
    rows = [str(x) for x in (out.get("lookRefAssetIds") or [])]
    while len(rows) < n_looks:
        rows.append("")
    empty = next((i for i, row in enumerate(rows) if not str(row).strip()), None)
    if empty is None:
        def _count(index: int) -> int:
            return len([p for p in str(rows[index]).split(",") if p.strip()])

        empty = min(range(len(rows)), key=_count)
    parts = [p.strip() for p in str(rows[empty]).split(",") if p.strip()]
    if aid not in parts:
        parts.append(aid)
    rows[empty] = ",".join(parts)
    out["lookRefAssetIds"] = rows
    return enrich_batch_ref_slots(node_type, out)


def fold_media_into_batch_slots(
    canvas_id: int,
    target_id: str,
    asset_id: int,
    *,
    delete_source_id: str | None = None,
) -> dict[str, Any]:
    """Write a library id into batchLook / batchMultiLook slots."""
    doc, row = load_flow(canvas_id)
    nodes = [n for n in doc["nodes"] if isinstance(n, dict)]
    dst = _find_node(nodes, target_id)
    if dst is None:
        raise ValueError(f"节点不存在: {target_id}")
    dst_t = str(dst.get("type") or "")
    if dst_t not in _BATCH_SLOT_TYPES:
        raise ValueError(f"不是批量节点: {dst_t}")
    dst["data"] = append_asset_to_batch_slots(dst_t, _as_dict(dst.get("data")), int(asset_id))
    src_id = str(delete_source_id or "").strip()
    if src_id:
        nodes = [n for n in nodes if str(n.get("id") or "") != src_id]
        edges = [
            e
            for e in doc["edges"]
            if isinstance(e, dict)
            and str(e.get("source") or "") != src_id
            and str(e.get("target") or "") != src_id
        ]
        doc["edges"] = edges
    doc["nodes"] = nodes
    version = save_canvas_flow(canvas_id, doc)
    schema = node_contract.schema_for(dst_t)
    vars_ = node_contract.extract_vars(_as_dict(dst.get("data")), schema)
    return {
        "ok": True,
        "folded": True,
        "canvas_id": canvas_id,
        "target": target_id,
        "deleted": src_id or None,
        "vars": vars_,
        "version": version,
        "name": row.get("name"),
        "message": (
            f"已写入 {dst_t} 节点内素材栏，未保留上游 mediaInput。"
            "以后请 insert_asset 后 canvas_patch_node 写 "
            "refAssetIds / lookRefAssetIds。"
        ),
    }


def try_fold_new_media_into_batch(
    canvas_id: int,
    target_id: str,
    asset_id: int | None,
) -> dict[str, Any] | None:
    """If connect_to is a batch node, write the asset into slots and skip mediaInput."""
    doc, _row = load_flow(canvas_id)
    dst = _find_node([n for n in doc["nodes"] if isinstance(n, dict)], target_id)
    if dst is None:
        return None
    if str(dst.get("type") or "") not in _BATCH_SLOT_TYPES:
        return None
    if asset_id is None or int(asset_id) <= 0:
        raise ValueError(
            "batchLook / batchMultiLook 不要外挂 mediaInput。"
            "请 insert_asset 后 canvas_patch_node 写 refAssetIds 或 lookRefAssetIds。"
        )
    return fold_media_into_batch_slots(canvas_id, target_id, int(asset_id))


def enrich_batch_ref_slots(node_type: str, data: dict[str, Any]) -> dict[str, Any]:
    """Fill missing roles/kinds after an agent writes slot ids."""
    out = dict(data)
    if node_type == "batchLook":
        ids = [str(x).strip() for x in (out.get("refAssetIds") or []) if str(x).strip()]
        roles = [str(x).strip() for x in (out.get("refRoles") or [])]
        kinds = [str(x).strip() for x in (out.get("refKinds") or [])]
        while len(roles) < len(ids):
            roles.append(_batch_role_at(len(roles)))
        while len(kinds) < len(ids):
            kinds.append(_asset_media_kind(ids[len(kinds)]))
        out["refAssetIds"] = ids
        out["refRoles"] = [
            r if r in _REF_ROLES else _batch_role_at(i) for i, r in enumerate(roles[: len(ids)])
        ]
        out["refKinds"] = [
            k if k in {"image", "video", "audio"} else _asset_media_kind(ids[i])
            for i, k in enumerate(kinds[: len(ids)])
        ]
        return out
    if node_type == "batchMultiLook":
        id_rows = [str(x) for x in (out.get("lookRefAssetIds") or [])]
        role_rows = [str(x) for x in (out.get("lookRefRoles") or [])]
        kind_rows = [str(x) for x in (out.get("lookRefKinds") or [])]
        next_roles: list[str] = []
        next_kinds: list[str] = []
        for i, raw in enumerate(id_rows):
            ids = [p.strip() for p in raw.split(",") if p.strip()]
            roles = [
                p.strip()
                for p in (role_rows[i] if i < len(role_rows) else "").split(",")
                if p.strip()
            ]
            kinds = [
                p.strip()
                for p in (kind_rows[i] if i < len(kind_rows) else "").split(",")
                if p.strip()
            ]
            while len(roles) < len(ids):
                roles.append(_batch_role_at(len(roles)))
            while len(kinds) < len(ids):
                kinds.append(_asset_media_kind(ids[len(kinds)]))
            next_roles.append(
                ",".join(
                    (r if r in _REF_ROLES else _batch_role_at(j))
                    for j, r in enumerate(roles[: len(ids)])
                )
            )
            next_kinds.append(
                ",".join(
                    k if k in {"image", "video", "audio"} else _asset_media_kind(ids[j])
                    for j, k in enumerate(kinds[: len(ids)])
                )
            )
        out["lookRefAssetIds"] = id_rows
        out["lookRefRoles"] = next_roles
        out["lookRefKinds"] = next_kinds
    return out


def _vars_with_incoming(
    ntype: str,
    vars_: dict[str, Any],
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
    node_id: str,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    slots = incoming_media.list_incoming_media(nodes, edges, node_id)
    out = dict(vars_)
    out["incomingMedia"] = slots
    if ntype not in {"runninghub", "comfyui"}:
        out = incoming_media.hydrate_incoming_vars(out, slots)
        out["incomingMedia"] = slots
    return out, slots


_RUNTIME_KEYS = (
    "status",
    "runStatus",
    "resultUrl",
    "resultAssetId",
    "resultMediaKind",
    "errorMessage",
    "lastErrorCode",
    "historyTaskId",
    "jobId",
    "lastJobId",
    "comfyPromptId",
    "remoteTaskId",
    "taskId",
)


def extract_runtime(data: dict[str, Any]) -> dict[str, Any]:
    """Readonly job/result snapshot. Never part of the writable NVC whitelist."""
    out: dict[str, Any] = {}
    for key in _RUNTIME_KEYS:
        if key not in data:
            continue
        value = data.get(key)
        if value in (None, ""):
            continue
        out[key] = value
    return out


def get_node_contract(canvas_id: int, node_id: str) -> dict[str, Any]:
    doc, row = load_flow(canvas_id)
    nodes = [n for n in doc["nodes"] if isinstance(n, dict)]
    edges = [e for e in doc["edges"] if isinstance(e, dict)]
    node = _find_node(nodes, node_id)
    if node is None:
        raise ValueError(f"节点不存在: {node_id}")
    ntype = str(node.get("type") or "")
    data = _as_dict(node.get("data"))
    schema = node_contract.schema_for_node(ntype, data)
    pos = _as_dict(node.get("position"))
    vars_, slots = _vars_with_incoming(
        ntype,
        node_contract.extract_vars(data, schema),
        nodes,
        edges,
        node_id,
    )
    return {
        "ok": True,
        "canvas_id": canvas_id,
        "node_id": node_id,
        "type": ntype,
        "version": row.get("version"),
        "name": row.get("name"),
        "label": data.get("label") or data.get("appName") or "",
        "x": pos.get("x"),
        "y": pos.get("y"),
        "vars": vars_,
        "runtime": extract_runtime(data),
        "incomingMedia": slots,
        "schema": schema,
        "ports": _node_ports(ntype),
    }


_SLIM_LOOKS_BUDGET = 4000
_SLIM_LOOK_PREVIEW = 96


def slim_patch_ack_vars(vars_: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """Keep short looks intact; preview long looks so patch acks stay under archive."""
    extra: dict[str, Any] = {}
    looks = vars_.get("looks")
    if not isinstance(looks, list):
        return vars_, extra
    texts = [str(x) for x in looks]
    extra["looks_count"] = len(texts)
    extra["looks_chars"] = [len(t) for t in texts]
    total = sum(len(t) for t in texts)
    if total <= _SLIM_LOOKS_BUDGET:
        return vars_, extra
    slim = dict(vars_)
    slim["looks"] = [
        (t[:_SLIM_LOOK_PREVIEW] + "…") if len(t) > _SLIM_LOOK_PREVIEW else t
        for t in texts
    ]
    extra["looks_truncated"] = True
    extra["hint"] = (
        "looks 已写入。ack 只含预览；不要重读整表，也不要跟 archive。"
        "单条核对用 canvas_get_node 后只看 looks[i]。"
    )
    return slim, extra


def patch_reject_payload(canvas_id: int, node_id: str, message: str) -> dict[str, Any]:
    """Attach writable NVC keys so Agent can correct a rejected patch."""
    out: dict[str, Any] = {
        "ok": False,
        "message": message,
        "canvas_id": canvas_id,
        "node_id": node_id,
    }
    try:
        doc, _row = load_flow(canvas_id)
    except ValueError:
        return out
    nodes = [n for n in doc["nodes"] if isinstance(n, dict)]
    node = _find_node(nodes, node_id)
    if node is None:
        return out
    ntype = str(node.get("type") or "")
    data = _as_dict(node.get("data"))
    schema = node_contract.schema_for_node(ntype, data)
    out["type"] = ntype
    out["writable_keys"] = node_contract.writable_ids(schema)
    return out


def patch_node_vars(
    canvas_id: int,
    node_id: str,
    patch: dict[str, Any],
    *,
    allow_table_replace: bool = False,
) -> dict[str, Any]:
    if not isinstance(patch, dict) or not patch:
        raise ValueError("patch 必须是非空对象")
    doc, row = load_flow(canvas_id)
    nodes = [n for n in doc["nodes"] if isinstance(n, dict)]
    node = _find_node(nodes, node_id)
    if node is None:
        raise ValueError(f"节点不存在: {node_id}")
    ntype = str(node.get("type") or "")
    current = _as_dict(node.get("data"))
    if ntype == "dataTable":
        import table_ops

        next_data = table_ops.apply_table_patch(
            current, patch, allow_replace=allow_table_replace
        )
    else:
        working = dict(current)
        if ntype in {"runninghub", "comfyui"} and "marketAppId" in patch:
            working["marketAppId"] = patch.get("marketAppId")
            working = apply_listed_catalog(ntype, working)
        schema = node_contract.schema_for_node(ntype, working)
        next_data = node_contract.apply_patch(working, schema, patch)
    if ntype in {"mediaInput", "mediaOutput"} and "assetId" in patch:
        next_data = hydrate_media_from_asset(next_data, int(next_data["assetId"]))
    if ntype in {"batchLook", "batchMultiLook"}:
        next_data = enrich_batch_ref_slots(ntype, next_data)
    raw_ann = patch.get("annotateDsl")
    if isinstance(raw_ann, dict) and "apply" in raw_ann:
        import annotate_dsl as _ann

        if _ann.flag(raw_ann.get("apply"), True):
            next_data = apply_annotate_to_data(canvas_id, ntype, next_data)
    import agent_presence

    agent_presence.stamp_data(next_data)
    node["data"] = next_data
    doc["nodes"] = nodes
    version = save_canvas_flow(canvas_id, doc)
    edges = [e for e in doc["edges"] if isinstance(e, dict)]
    schema = node_contract.schema_for_node(ntype, _as_dict(node.get("data")))
    fresh, slots = _vars_with_incoming(
        ntype,
        node_contract.extract_vars(_as_dict(node.get("data")), schema),
        nodes,
        edges,
        node_id,
    )
    slimmed, extra = slim_patch_ack_vars(fresh)
    return {
        "ok": True,
        "canvas_id": canvas_id,
        "node_id": node_id,
        "type": ntype,
        "version": version,
        "vars": slimmed,
        "runtime": extract_runtime(_as_dict(node.get("data"))),
        "incomingMedia": slots,
        "name": row.get("name"),
        **extra,
    }


def _parse_catalog_node_info(raw: Any) -> list[dict[str, Any]]:
    if isinstance(raw, list):
        return [x for x in raw if isinstance(x, dict)]
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            return []
        if isinstance(parsed, list):
            return [x for x in parsed if isinstance(x, dict)]
    return []


def apply_listed_catalog(ntype: str, data: dict[str, Any]) -> dict[str, Any]:
    """Bind a listed supermarket row. Agent may only patch marketAppId from list_workflows."""
    catalog_id = str(data.get("marketAppId") or "").strip()
    if not catalog_id:
        return data
    row = get_rh_app(catalog_id)
    if not row:
        raise ValueError("超市行不存在。先 canvas_list_workflows 选用已有行，不要编造 id")
    listed = row.get("listed")
    try:
        listed_i = int(listed) if listed not in (None, "") else 1
    except (TypeError, ValueError):
        listed_i = 1
    if listed_i == 0:
        raise ValueError("该工作流未上架，不能选用")
    source = str(row.get("source") or "runninghub").strip().lower() or "runninghub"
    if ntype == "runninghub" and source != "runninghub":
        raise ValueError("请选用 RunningHub 超市行")
    if ntype == "comfyui" and source != "comfyui":
        raise ValueError("请选用 Comfy 超市行")
    out = dict(data)
    out["marketAppId"] = catalog_id
    if ntype not in {"runninghub", "comfyui"}:
        return out
    title = str(row.get("title") or "").strip()
    if title:
        out["appName"] = title
        if not str(out.get("label") or "").strip():
            out["label"] = title
    if ntype == "runninghub":
        webapp = str(row.get("webapp_id") or row.get("webappId") or "").strip()
        import rh_api_import

        kind, ident = rh_api_import.split_catalog_webapp(webapp)
        if kind == "standard":
            if not ident:
                raise ValueError("标准模型接口路径为空")
            out["rhApiKind"] = "standard"
            out["apiEndpoint"] = ident
            out["webappId"] = ""
        else:
            out["rhApiKind"] = "ai_app"
            out["apiEndpoint"] = ""
            if ident:
                out["webappId"] = ident
    info = _parse_catalog_node_info(row.get("node_info_json"))
    if info:
        out["nodeInfoList"] = info
        if not isinstance(out.get("fieldValues"), dict) or not out.get("fieldValues"):
            import rh_submit_plan

            out["fieldValues"] = rh_submit_plan.seed_rh_field_values(info)
    return out


def merge_node_data(canvas_id: int, node_id: str, extra: dict[str, Any]) -> dict[str, Any]:
    """Internal merge of node.data keys (Look child prompt/fieldValues)."""
    if not extra:
        raise ValueError("extra 必须是非空对象")
    doc, row = load_flow(canvas_id)
    nodes = [n for n in doc["nodes"] if isinstance(n, dict)]
    node = _find_node(nodes, node_id)
    if node is None:
        raise ValueError(f"节点不存在: {node_id}")
    data = _as_dict(node.get("data"))
    data.update(extra)
    node["data"] = data
    doc["nodes"] = nodes
    version = save_canvas_flow(canvas_id, doc)
    return {"ok": True, "canvas_id": canvas_id, "node_id": node_id, "version": version}


def _display_generation_url(path: str | None) -> str:
    raw = str(path or "").replace("\\", "/").strip()
    if not raw:
        return ""
    if raw.startswith("http://") or raw.startswith("https://") or raw.startswith("/"):
        return raw
    from library_paths import preview_url_for_path

    candidate = Path(raw)
    if candidate.is_file():
        return preview_url_for_path(candidate)
    hit = None
    try:
        from library_paths import resolve_rel_under_roots

        hit = resolve_rel_under_roots(raw)
    except Exception:
        hit = None
    if hit is not None:
        return preview_url_for_path(hit)
    from urllib.parse import quote

    return f"/agent/extensions/fashion_studio/library?rel={quote(raw)}"


def apply_generation_result_to_node(
    canvas_id: int | str,
    node_id: str,
    *,
    result_url: str | None,
    result_media_kind: str | None = None,
    result_asset_id: int | None = None,
    status: str = "done",
) -> dict[str, Any]:
    """Write runtime preview fields onto a canvas node (bypass NVC whitelist)."""
    cid = int(canvas_id)
    nid = str(node_id or "").strip()
    if not nid:
        raise ValueError("node_id 必填")
    doc, row = load_flow(cid)
    nodes = [n for n in doc["nodes"] if isinstance(n, dict)]
    node = _find_node(nodes, nid)
    if node is None:
        raise ValueError(f"节点不存在: {nid}")
    data = _as_dict(node.get("data"))
    data["status"] = status or "done"
    data["runStatus"] = data["status"]
    data["errorMessage"] = ""
    url = ""
    if result_asset_id is not None:
        try:
            from library_paths import preview_url_for_asset

            url = preview_url_for_asset(int(result_asset_id))
        except Exception:
            url = ""
    if not url:
        url = _display_generation_url(result_url)
    if url:
        data["resultUrl"] = url
    kind = str(result_media_kind or "").strip()
    if kind:
        data["resultMediaKind"] = kind
    if result_asset_id is not None:
        try:
            data["resultAssetId"] = int(result_asset_id)
        except (TypeError, ValueError):
            pass
    owner = str(data.get("jobId") or data.get("lastJobId") or "").strip()
    if owner:
        data["resultJobId"] = owner
    node["data"] = data
    doc["nodes"] = nodes
    version = save_canvas_flow(cid, doc)
    return {
        "ok": True,
        "canvas_id": cid,
        "node_id": nid,
        "version": version,
        "name": row.get("name"),
    }


def _still_image_path(data: dict[str, Any]) -> tuple[Path | None, str]:
    from urllib.parse import parse_qs, unquote, urlparse

    from library_paths import resolve_rel_under_roots

    field = "resultUrl"
    if data.get("mediaUrl") and not data.get("resultUrl"):
        field = "mediaUrl"
    elif data.get("imageUrl") and not data.get("resultUrl") and not data.get("mediaUrl"):
        field = "imageUrl"

    aid_raw = data.get("resultAssetId") if field == "resultUrl" else data.get("assetId")
    if aid_raw in (None, "", 0):
        aid_raw = data.get("resultAssetId") or data.get("assetId")
    try:
        aid = int(aid_raw) if aid_raw not in (None, "", 0) else 0
    except (TypeError, ValueError):
        aid = 0
    if aid > 0:
        row = get_asset(aid)
        if row:
            p = Path(str(row.get("file_path") or row.get("origin_path") or "").strip())
            if p.is_file():
                return p, field

    files = data.get("files")
    if isinstance(files, list) and files and isinstance(files[0], dict):
        p = Path(str(files[0].get("path") or "").strip())
        if p.is_file():
            return p, "resultUrl"

    for key in ("filePath", "path"):
        raw = str(data.get(key) or "").strip()
        if not raw:
            continue
        p = Path(raw)
        if p.is_file():
            return p, field

    for key in ("resultUrl", "mediaUrl", "imageUrl"):
        url = str(data.get(key) or "").strip()
        if not url:
            continue
        qs = parse_qs(urlparse(url).query)
        aid_s = (qs.get("asset_id") or [""])[0]
        try:
            aid2 = int(aid_s) if aid_s else 0
        except (TypeError, ValueError):
            aid2 = 0
        if aid2 > 0:
            row = get_asset(aid2)
            if row:
                p = Path(str(row.get("file_path") or row.get("origin_path") or "").strip())
                if p.is_file():
                    return p, key if key != "resultUrl" else field
        rel = unquote((qs.get("rel") or [""])[0] or "")
        if rel:
            hit = resolve_rel_under_roots(rel)
            if hit is not None and hit.is_file():
                return hit, key if key != "resultUrl" else field
    return None, field


def _annotate_prev_snapshot(data: dict[str, Any]) -> dict[str, Any]:
    prev: dict[str, Any] = {}
    for key in ("mediaUrl", "imageUrl", "resultUrl"):
        val = data.get(key)
        if isinstance(val, str) and val.strip():
            prev[key] = val
    for key in ("assetId", "resultAssetId"):
        raw = data.get(key)
        if raw in (None, ""):
            continue
        try:
            prev[key] = int(raw)
        except (TypeError, ValueError):
            continue
    files = data.get("files")
    if isinstance(files, list) and files:
        prev["files"] = files
    return prev


def apply_annotate_to_data(
    canvas_id: int,
    ntype: str,
    data: dict[str, Any],
    *,
    require_marks: bool = True,
) -> dict[str, Any]:
    """Rasterize annotateDsl onto the node still, insert asset, clear marks."""
    import annotate_dsl
    from library_paths import preview_url_for_asset, resolve_generate_dir
    from storage import insert_asset as _insert_asset

    compiled = annotate_dsl.compile_annotate_dsl(data.get("annotateDsl") or {"marks": []})
    marks = compiled.get("marks") if isinstance(compiled, dict) else []
    if not isinstance(marks, list) or not marks:
        if require_marks:
            raise ValueError("没有可应用的标注")
        return dict(data)

    src, field = _still_image_path(data)
    if src is None:
        raise ValueError("节点上没有可标注的静帧")

    try:
        folder = resolve_generate_dir(canvas_id)
    except Exception:
        folder = src.parent
    stem = src.stem
    if stem.endswith("_marked"):
        stem = stem[: -len("_marked")]
    dest = folder / f"{stem}_marked.png"
    try:
        same = dest.resolve() == src.resolve()
    except OSError:
        same = False
    if same or dest.exists():
        dest = folder / f"{stem}_marked_{uuid.uuid4().hex[:8]}.png"

    annotate_dsl.rasterize_marks(src, dest, compiled)
    aid = _insert_asset(
        filename=dest.name,
        file_path=str(dest),
        origin_path=str(dest),
        mime_type="image/png",
        media_kind="image",
        source="image_annotate",
        canvas_id=int(canvas_id),
        file_size=int(dest.stat().st_size) if dest.is_file() else None,
    )
    url = preview_url_for_asset(int(aid))
    out = dict(data)
    if not isinstance(out.get("annotatePrev"), dict):
        snap = _annotate_prev_snapshot(data)
        if snap:
            out["annotatePrev"] = snap
    if ntype in {"mediaInput", "mediaOutput"} or field == "mediaUrl":
        out["mediaUrl"] = url
        out["imageUrl"] = url
        out["assetId"] = int(aid)
        out["mediaKind"] = "image"
        out["filePath"] = str(dest)
    else:
        out["resultUrl"] = url
        out["resultAssetId"] = int(aid)
        out["files"] = [{"path": str(dest), "role": "annotated"}]
        if field == "imageUrl":
            out["imageUrl"] = url
            out["assetId"] = int(aid)
    out["annotateDsl"] = annotate_dsl.burned_dsl(compiled)
    return out


def apply_node_annotate(canvas_id: int, node_id: str, *, require_marks: bool = True) -> dict[str, Any]:
    doc, row = load_flow(int(canvas_id))
    nodes = [n for n in doc["nodes"] if isinstance(n, dict)]
    node = _find_node(nodes, str(node_id or "").strip())
    if node is None:
        raise ValueError(f"节点不存在: {node_id}")
    ntype = str(node.get("type") or "")
    next_data = apply_annotate_to_data(
        int(canvas_id), ntype, _as_dict(node.get("data")), require_marks=require_marks
    )
    node["data"] = next_data
    doc["nodes"] = nodes
    version = save_canvas_flow(int(canvas_id), doc)
    return {
        "ok": True,
        "canvas_id": int(canvas_id),
        "node_id": str(node_id),
        "type": ntype,
        "version": version,
        "name": row.get("name"),
        "asset_id": next_data.get("resultAssetId") or next_data.get("assetId"),
        "annotateDsl": next_data.get("annotateDsl"),
    }


def stamp_job_on_node(canvas_id: int, node_id: str, job_id: str) -> dict[str, Any]:
    cid = int(canvas_id)
    nid = str(node_id or "").strip()
    jid = str(job_id or "").strip()
    if not nid or not jid:
        raise ValueError("node_id 与 job_id 必填")
    doc, row = load_flow(cid)
    nodes = [n for n in doc["nodes"] if isinstance(n, dict)]
    node = _find_node(nodes, nid)
    if node is None:
        raise ValueError(f"节点不存在: {nid}")
    data = _as_dict(node.get("data"))
    prev_job = str(data.get("jobId") or data.get("lastJobId") or "").strip()
    owner = str(data.get("resultJobId") or "").strip()
    has_preview = bool(data.get("resultUrl") or data.get("resultAssetId"))
    if has_preview and not owner:
        data["resultJobId"] = prev_job or "previous"
    data["jobId"] = jid
    data["lastJobId"] = jid
    data["status"] = "running"
    data["runStatus"] = "running"
    data["errorMessage"] = ""
    node["data"] = data
    doc["nodes"] = nodes
    version = save_canvas_flow(cid, doc)
    return {
        "ok": True,
        "canvas_id": cid,
        "node_id": nid,
        "job_id": jid,
        "version": version,
        "name": row.get("name"),
    }


_EDITOR_HEARTBEAT: dict[int, float] = {}
_EDITOR_HEARTBEAT_TTL_SEC = 20.0


def _presence_path() -> Path:
    import storage as storage_mod

    return Path(storage_mod.db_path()).with_name("editor_presence.json")


def _read_presence_disk() -> dict[int, float]:
    path = _presence_path()
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(raw, dict):
        return {}
    out: dict[int, float] = {}
    for key, val in raw.items():
        try:
            out[int(key)] = float(val)
        except (TypeError, ValueError):
            continue
    return out


def _write_presence_disk() -> None:
    path = _presence_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({str(k): v for k, v in _EDITOR_HEARTBEAT.items()}),
            encoding="utf-8",
        )
    except OSError:
        return


def touch_editor(canvas_id: int) -> dict[str, Any]:
    import time

    cid = int(canvas_id)
    _EDITOR_HEARTBEAT[cid] = time.time()
    _write_presence_disk()
    return {"ok": True, "canvas_id": cid, "mounted": True}


def clear_editor(canvas_id: int) -> dict[str, Any]:
    cid = int(canvas_id)
    _EDITOR_HEARTBEAT.pop(cid, None)
    _write_presence_disk()
    return {"ok": True, "canvas_id": cid, "mounted": False}


def editor_is_mounted(canvas_id: int, *, now: float | None = None) -> bool:
    import time

    cid = int(canvas_id)
    ts = _EDITOR_HEARTBEAT.get(cid, 0.0)
    if ts <= 0:
        ts = _read_presence_disk().get(cid, 0.0)
        if ts > 0:
            _EDITOR_HEARTBEAT[cid] = ts
    if ts <= 0:
        return False
    stamp = time.time() if now is None else now
    return (stamp - ts) < _EDITOR_HEARTBEAT_TTL_SEC


def list_mounted_editors(*, now: float | None = None) -> list[dict[str, Any]]:
    """Canvases whose editor heartbeat is still live (newest first)."""
    disk = _read_presence_disk()
    for cid, ts in disk.items():
        prev = _EDITOR_HEARTBEAT.get(cid, 0.0)
        if ts > prev:
            _EDITOR_HEARTBEAT[cid] = ts
    out: list[dict[str, Any]] = []
    for cid in list(_EDITOR_HEARTBEAT):
        if not editor_is_mounted(cid, now=now):
            continue
        row = get_canvas_row(cid)
        if row is None:
            continue
        out.append(
            {
                "canvas_id": cid,
                "name": row.get("name"),
                "touched_at": float(_EDITOR_HEARTBEAT.get(cid) or 0),
                "open_hash": f"#/canvas?id={cid}",
            }
        )
    out.sort(key=lambda item: float(item.get("touched_at") or 0), reverse=True)
    return out


def reset_editor_presence_for_tests() -> None:
    _EDITOR_HEARTBEAT.clear()
    try:
        path = _presence_path()
        if path.is_file():
            path.unlink()
    except OSError:
        pass


def has_media_downstream(canvas_id: int, node_id: str) -> bool:
    doc, _row = load_flow(int(canvas_id))
    nid = str(node_id or "").strip()
    for edge in doc.get("edges") or []:
        if not isinstance(edge, dict):
            continue
        if str(edge.get("source") or "") != nid:
            continue
        if incoming_media.is_prompt_edge(edge):
            continue
        return True
    return False


def apply_files_to_node(
    canvas_id: int,
    node_id: str,
    files: list[dict[str, Any]],
    *,
    ntype: str,
    source: str,
) -> dict[str, Any]:
    from library_paths import preview_url_for_asset
    from storage import insert_asset as _insert_asset

    cid = int(canvas_id)
    nid = str(node_id or "").strip()
    if not files:
        raise ValueError("运行成功但没有输出文件")
    doc, row = load_flow(cid)
    nodes = [n for n in doc["nodes"] if isinstance(n, dict)]
    node = _find_node(nodes, nid)
    if node is None:
        raise ValueError(f"节点不存在: {nid}")
    data = _as_dict(node.get("data"))
    stored: list[dict[str, Any]] = []
    asset_ids: list[int] = []
    urls: list[str] = []
    for item in files:
        if not isinstance(item, dict):
            continue
        path = Path(str(item.get("path") or "").strip())
        if not path.is_file():
            continue
        aid = _insert_asset(
            filename=path.name,
            file_path=str(path),
            origin_path=str(path),
            mime_type=str(item.get("mime") or "image/png"),
            media_kind="image",
            source=source,
            canvas_id=cid,
            file_size=int(path.stat().st_size),
            width=item.get("width"),
            height=item.get("height"),
        )
        url = preview_url_for_asset(int(aid))
        stored.append({**item, "path": str(path), "assetId": int(aid)})
        asset_ids.append(int(aid))
        urls.append(url)
    if not asset_ids:
        raise ValueError("运行成功但输出文件无法入库")
    data["status"] = "done"
    data["runStatus"] = "done"
    data["errorMessage"] = ""
    data["resultUrl"] = urls[0]
    data["resultAssetId"] = asset_ids[0]
    data["files"] = stored
    data["librarySave"] = "saved"
    if ntype == "gridCrop":
        data["imageUrls"] = urls
    if ntype == "framePair":
        by_role = {str(f.get("role") or ""): i for i, f in enumerate(stored)}
        start_i = by_role.get("start", 0)
        end_i = by_role.get("end", 1 if len(urls) > 1 else 0)
        data["firstFrameUrl"] = urls[start_i] if start_i < len(urls) else urls[0]
        data["lastFrameUrl"] = urls[end_i] if end_i < len(urls) else urls[-1]
        data["imageUrls"] = [data["firstFrameUrl"], data["lastFrameUrl"]]
    node["data"] = data
    doc["nodes"] = nodes
    version = save_canvas_flow(cid, doc)
    return {
        "ok": True,
        "canvas_id": cid,
        "node_id": nid,
        "type": ntype,
        "version": version,
        "result_asset_id": asset_ids[0],
        "result_asset_ids": asset_ids,
        "name": row.get("name"),
    }


def apply_sketch_raster(
    canvas_id: int,
    node_id: str,
    *,
    spawn: str = "auto",
) -> dict[str, Any]:
    import sketch_dsl
    from library_paths import preview_url_for_asset, resolve_generate_dir
    from storage import insert_asset as _insert_asset

    cid = int(canvas_id)
    nid = str(node_id or "").strip()
    doc, row = load_flow(cid)
    nodes = [n for n in doc["nodes"] if isinstance(n, dict)]
    node = _find_node(nodes, nid)
    if node is None:
        raise ValueError(f"节点不存在: {nid}")
    if str(node.get("type") or "") != "sketchBoard":
        raise ValueError("canvas_run_node 画板栅格只用于 sketchBoard")
    data = _as_dict(node.get("data"))
    try:
        folder = resolve_generate_dir(cid)
    except Exception:
        folder = Path(".")
    dest = folder / f"sketch_{nid}_{uuid.uuid4().hex[:8]}.png"
    width, height = sketch_dsl.rasterize_sketch_png(
        dest,
        data,
        ratio=data.get("ratio"),
        resolution=data.get("resolution"),
        background=data.get("background"),
        alpha=bool(data.get("alpha")),
    )
    aid = _insert_asset(
        filename=dest.name,
        file_path=str(dest),
        origin_path=str(dest),
        mime_type="image/png",
        media_kind="image",
        source="sketch_board",
        canvas_id=cid,
        file_size=int(dest.stat().st_size) if dest.is_file() else None,
        width=width,
        height=height,
    )
    url = preview_url_for_asset(int(aid))
    data["resultUrl"] = url
    data["resultAssetId"] = int(aid)
    data["mediaKind"] = "image"
    data["promptText"] = sketch_dsl.SKETCH_REF_PROMPT
    data["prompt"] = sketch_dsl.SKETCH_REF_PROMPT
    data["status"] = "done"
    data["runStatus"] = "done"
    node["data"] = data
    doc["nodes"] = nodes
    save_canvas_flow(cid, doc)
    spawned = None
    want_spawn = spawn == "always" or (
        spawn == "auto" and not has_media_downstream(cid, nid)
    )
    if want_spawn:
        spawned = spawn_output_carrier(
            cid,
            nid,
            asset_id=int(aid),
            url=url,
            label="画板",
            prompt=sketch_dsl.SKETCH_REF_PROMPT,
            media_kind="image",
        )
    version = load_flow(cid)[1].get("version")
    return {
        "ok": True,
        "canvas_id": cid,
        "node_id": nid,
        "type": "sketchBoard",
        "mode": "raster",
        "result_asset_id": int(aid),
        "spawned_node_id": spawned,
        "version": version,
        "name": row.get("name"),
    }


def spawn_output_carrier(
    canvas_id: int,
    source_id: str,
    *,
    asset_id: int,
    url: str,
    label: str,
    prompt: str,
    media_kind: str,
) -> str:
    cid = int(canvas_id)
    sid = str(source_id)
    doc, _row = load_flow(cid)
    nodes = [n for n in doc["nodes"] if isinstance(n, dict)]
    source = _find_node(nodes, sid)
    if source is None:
        raise ValueError(f"节点不存在: {sid}")
    prev = _as_dict(source.get("data")).get("spawnedNodeIds")
    old_ids = [str(x) for x in prev] if isinstance(prev, list) else []
    for oid in old_ids:
        try:
            delete_node(cid, oid)
        except ValueError:
            pass
    added = add_node(
        cid,
        "mediaOutput",
        touch=False,
        place_right_of=sid,
        data={
            "assetId": int(asset_id),
            "mediaUrl": url,
            "mediaKind": media_kind,
            "label": label,
            "librarySave": "saved",
            "promptText": prompt,
        },
    )
    new_id = str((added.get("node") or {}).get("id") or "")
    if not new_id:
        raise ValueError("无法创建输出载体")
    connect_nodes(cid, sid, new_id, kind="media")
    doc, row = load_flow(cid)
    nodes = [n for n in doc["nodes"] if isinstance(n, dict)]
    source = _find_node(nodes, sid)
    if source is None:
        raise ValueError(f"节点不存在: {sid}")
    data = _as_dict(source.get("data"))
    data["spawnedNodeIds"] = [new_id]
    source["data"] = data
    doc["nodes"] = nodes
    save_canvas_flow(cid, doc)
    return new_id


def set_export_request(
    canvas_id: int,
    node_id: str,
    *,
    spawn: str = "auto",
) -> dict[str, Any]:
    cid = int(canvas_id)
    nid = str(node_id or "").strip()
    doc, row = load_flow(cid)
    nodes = [n for n in doc["nodes"] if isinstance(n, dict)]
    node = _find_node(nodes, nid)
    if node is None:
        raise ValueError(f"节点不存在: {nid}")
    data = _as_dict(node.get("data"))
    import time

    nonce = uuid.uuid4().hex
    data["exportRequest"] = {
        "nonce": nonce,
        "requestedAt": time.time(),
        "spawn": spawn,
    }
    data["status"] = "running"
    data["runStatus"] = "running"
    data["errorMessage"] = ""
    node["data"] = data
    doc["nodes"] = nodes
    version = save_canvas_flow(cid, doc)
    return {
        "ok": True,
        "canvas_id": cid,
        "node_id": nid,
        "type": str(node.get("type") or ""),
        "mode": "latch",
        "nonce": nonce,
        "version": version,
        "name": row.get("name"),
    }


def fail_export_request(canvas_id: int, node_id: str, message: str) -> dict[str, Any]:
    cid = int(canvas_id)
    nid = str(node_id or "").strip()
    doc, row = load_flow(cid)
    nodes = [n for n in doc["nodes"] if isinstance(n, dict)]
    node = _find_node(nodes, nid)
    if node is None:
        raise ValueError(f"节点不存在: {nid}")
    data = _as_dict(node.get("data"))
    data.pop("exportRequest", None)
    data["status"] = "failed"
    data["runStatus"] = "failed"
    data["errorMessage"] = str(message or "白模录制失败")
    node["data"] = data
    doc["nodes"] = nodes
    version = save_canvas_flow(cid, doc)
    return {
        "ok": False,
        "canvas_id": cid,
        "node_id": nid,
        "type": str(node.get("type") or ""),
        "mode": "latch",
        "version": version,
        "name": row.get("name"),
        "message": data["errorMessage"],
    }
