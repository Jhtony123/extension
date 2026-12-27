"""Inspect a canvas node for the visual / heal loop."""
from __future__ import annotations

from typing import Any

HEAL_CODES = frozenset(
    {
        "empty_prompt",
        "missing_reference",
        "market_not_selected",
        "upstream_blocked",
        "latch_timeout",
        "source_missing",
        "spec_invalid",
        "comfy_no_output",
    }
)


def _as_dict(raw: Any) -> dict[str, Any]:
    return dict(raw) if isinstance(raw, dict) else {}


def _as_str(raw: Any) -> str:
    return str(raw or "").strip()


def _hint_from_message(message: str) -> str | None:
    text = message.lower()
    if "提示词为空" in message or "empty_prompt" in text:
        return "empty_prompt"
    if "参考" in message or "reference" in text:
        return "missing_reference"
    if "market" in text or "工作流" in message:
        return "market_not_selected"
    return None


def _collect_hints(
    *,
    status: str,
    code: str,
    message: str,
    has_result: bool,
    child_running: bool,
    child_failed: bool,
) -> list[str]:
    hints: list[str] = []
    if status in {"running", "loading"} or child_running:
        hints.append("wait")
    if code in HEAL_CODES:
        hints.append(code)
    derived = _hint_from_message(message)
    if derived and derived not in hints:
        hints.append(derived)
    if status == "failed" or child_failed:
        if not any(h in HEAL_CODES or h == "inspect_failed" for h in hints):
            hints.append("inspect_failed")
    if status in {"done", "ok"} and not has_result and not child_running:
        hints.append("recall_or_rerun")
    return hints


def inspect_node(canvas_id: int, node_id: str) -> dict[str, Any]:
    import canvas_ops
    import look_ops
    from library_paths import preview_url_for_asset
    from storage import get_asset

    contract = canvas_ops.get_node_contract(canvas_id, node_id)
    doc, _row = canvas_ops.load_flow(canvas_id)
    nodes = [n for n in doc["nodes"] if isinstance(n, dict)]
    node = next((n for n in nodes if str(n.get("id") or "") == node_id), None)
    data = _as_dict(node.get("data") if node else None)
    runtime = _as_dict(contract.get("runtime"))
    status = _as_str(runtime.get("status") or data.get("status") or data.get("runStatus")) or "idle"
    code = _as_str(data.get("lastErrorCode") or runtime.get("lastErrorCode"))
    message = _as_str(runtime.get("errorMessage") or data.get("errorMessage"))
    aid_raw = (
        runtime.get("resultAssetId")
        or data.get("resultAssetId")
        or data.get("assetId")
    )
    try:
        aid = int(aid_raw) if aid_raw not in (None, "") else None
    except (TypeError, ValueError):
        aid = None
    if aid is not None and aid <= 0:
        aid = None
    result_url = _as_str(runtime.get("resultUrl") or data.get("resultUrl") or data.get("mediaUrl"))
    preview_url = ""
    file_path = ""
    if aid is not None:
        preview_url = preview_url_for_asset(aid)
        row = get_asset(aid)
        if isinstance(row, dict):
            from asset_link import present_asset_paths

            shown = present_asset_paths(row)
            file_path = _as_str(shown.get("resolved_path") or shown.get("file_path"))
            if not result_url:
                result_url = preview_url
    vars_ = _as_dict(contract.get("vars"))
    prompt = _as_str(
        vars_.get("prompt")
        or vars_.get("promptText")
        or vars_.get("text")
        or data.get("prompt")
        or data.get("promptText")
    )
    children: list[dict[str, Any]] = []
    ntype = _as_str(contract.get("type"))
    if ntype in look_ops.BATCH_TYPES:
        for child in nodes:
            cdata = _as_dict(child.get("data"))
            if not look_ops.is_look_child(cdata, node_id):
                continue
            children.append(
                {
                    "node_id": child.get("id"),
                    "type": child.get("type"),
                    "status": _as_str(cdata.get("status") or cdata.get("runStatus")) or "idle",
                    "last_error_code": _as_str(cdata.get("lastErrorCode")),
                    "result_asset_id": cdata.get("resultAssetId"),
                }
            )
    child_running = any(c.get("status") in {"running", "loading"} for c in children)
    child_failed = any(c.get("status") == "failed" for c in children)
    if child_running and status in {"", "idle"}:
        status = "running"
    has_result = bool(aid or result_url) or any(c.get("result_asset_id") for c in children)
    if file_path:
        from pathlib import Path

        try:
            resolved = Path(file_path)
            if resolved.is_file():
                file_path = str(resolved.resolve())
        except OSError:
            pass
    out: dict[str, Any] = {
        "ok": True,
        "canvas_id": int(canvas_id),
        "node_id": node_id,
        "type": ntype,
        "status": status,
        "runtime": runtime,
        "incomingMedia": contract.get("incomingMedia") or [],
        "prompt": prompt,
        "result_asset_id": aid,
        "result_url": result_url or None,
        "preview_url": preview_url or None,
        "file_path": file_path or None,
        "last_error_code": code or None,
        "last_error_message": message or None,
        "heal_hints": _collect_hints(
            status=status,
            code=code,
            message=message,
            has_result=has_result,
            child_running=child_running,
            child_failed=child_failed,
        ),
    }
    if children:
        out["children"] = children
    return out
