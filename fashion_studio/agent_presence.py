"""Agent viewport latch + canvas metadata merge (do not clobber output_dir)."""
from __future__ import annotations

import json
import time
import uuid
from typing import Any

FOCUS_TTL_SEC = 60.0


def reset_for_tests() -> None:
    return


def _as_dict(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return dict(raw)
    text = str(raw or "").strip()
    if not text:
        return {}
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return {}
    return dict(parsed) if isinstance(parsed, dict) else {}


def read_metadata(canvas_id: int) -> dict[str, Any]:
    from storage import read_connection

    with read_connection() as conn:
        row = conn.execute(
            "SELECT metadata FROM ext_fs_canvases WHERE id = ?",
            (int(canvas_id),),
        ).fetchone()
    if row is None:
        raise ValueError(f"画布不存在: {canvas_id}")
    return _as_dict(row["metadata"] if hasattr(row, "keys") else row[0])


def merge_metadata(canvas_id: int, patch: dict[str, Any]) -> dict[str, Any]:
    from storage import write_connection

    cid = int(canvas_id)
    with write_connection() as conn:
        row = conn.execute(
            "SELECT metadata FROM ext_fs_canvases WHERE id = ?",
            (cid,),
        ).fetchone()
        if row is None:
            raise ValueError(f"画布不存在: {cid}")
        meta = _as_dict(row["metadata"] if hasattr(row, "keys") else row[0])
        for key, value in patch.items():
            if value is None:
                meta.pop(str(key), None)
            else:
                meta[str(key)] = value
        conn.execute(
            "UPDATE ext_fs_canvases SET metadata = ? WHERE id = ?",
            (json.dumps(meta, ensure_ascii=False), cid),
        )
    return meta


def stamp_data(data: dict[str, Any], *, now: float | None = None) -> dict[str, Any]:
    data["agentTouchedAt"] = int(now if now is not None else time.time())
    return data


def _normalize_ids(node_ids: Any) -> list[str]:
    if node_ids is None or node_ids == "":
        return []
    if isinstance(node_ids, (list, tuple)):
        return [str(x).strip() for x in node_ids if str(x).strip()]
    text = str(node_ids).strip()
    if text.startswith("["):
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            parsed = []
        if isinstance(parsed, list):
            return [str(x).strip() for x in parsed if str(x).strip()]
    return [part.strip() for part in text.replace(";", ",").split(",") if part.strip()]


def set_focus(
    canvas_id: int,
    node_ids: Any,
    *,
    now: float | None = None,
) -> dict[str, Any]:
    ids = _normalize_ids(node_ids)
    if not ids:
        return {"ok": False, "code": "missing_node", "message": "node_ids 必填"}
    stamp = float(now if now is not None else time.time())
    latch = {
        "nonce": uuid.uuid4().hex,
        "node_ids": ids,
        "requestedAt": stamp,
    }
    merge_metadata(canvas_id, {"agentFocus": latch})
    return {
        "ok": True,
        "canvas_id": int(canvas_id),
        "nonce": latch["nonce"],
        "node_ids": ids,
    }


def consume_focus(canvas_id: int, nonce: str) -> dict[str, Any]:
    mark = str(nonce or "").strip()
    if not mark:
        return {"ok": False, "code": "missing_nonce"}
    try:
        meta = read_metadata(canvas_id)
    except ValueError as exc:
        return {"ok": False, "message": str(exc)}
    raw = meta.get("agentFocus")
    if not isinstance(raw, dict):
        return {"ok": True, "canvas_id": int(canvas_id), "consumed": False}
    current = str(raw.get("nonce") or "").strip()
    if current != mark:
        return {"ok": True, "canvas_id": int(canvas_id), "consumed": False}
    raw["consumed"] = True
    merge_metadata(canvas_id, {"agentFocus": raw})
    return {"ok": True, "canvas_id": int(canvas_id), "consumed": True, "nonce": mark}


def peek_focus(canvas_id: int, *, now: float | None = None) -> dict[str, Any] | None:
    try:
        meta = read_metadata(canvas_id)
    except ValueError:
        return None
    raw = meta.get("agentFocus")
    if not isinstance(raw, dict):
        return None
    nonce = str(raw.get("nonce") or "").strip()
    ids = _normalize_ids(raw.get("node_ids"))
    if not nonce or not ids:
        return None
    if raw.get("consumed") is True:
        return None
    requested = raw.get("requestedAt")
    requested_at = 0.0
    if requested is not None:
        try:
            requested_at = float(requested)
        except (TypeError, ValueError):
            requested_at = 0.0
    stamp = float(now if now is not None else time.time())
    if requested_at > 0 and (stamp - requested_at) > FOCUS_TTL_SEC:
        return None
    return {"nonce": nonce, "node_ids": ids, "requestedAt": requested_at}
