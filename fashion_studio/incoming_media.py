"""Incoming media legend for generate / media-in nodes.

Walk canvas media edges in document order and assign 图N / 视频N / 音频N
(1-based, per kind). Prompt edges are skipped. This is the token contract
主脑 must use in prompts — never image1/video1, never cite-attachment order.
"""
from __future__ import annotations

from typing import Any

MEDIA_WALK_THROUGH = frozenset(
    {"mediaOutput", "imageOutput", "imageEdit", "imageCompare"}
)
BATCH_TYPES = frozenset({"batchLook", "batchMultiLook"})
TOKEN_PREFIX = {"image": "图", "video": "视频", "audio": "音频"}
KINDS = frozenset({"image", "video", "audio"})


def _as_dict(raw: Any) -> dict[str, Any]:
    return dict(raw) if isinstance(raw, dict) else {}


def is_prompt_edge(edge: dict[str, Any]) -> bool:
    data = _as_dict(edge.get("data"))
    if str(data.get("kind") or "") == "prompt":
        return True
    if edge.get("sourceHandle") == "prompt" or edge.get("targetHandle") == "prompt":
        return True
    return False


def format_token(kind: str, index1: int) -> str:
    prefix = TOKEN_PREFIX.get(kind, "图")
    n = max(1, int(index1))
    return f"{prefix}{n}"


def _node_media_url(data: dict[str, Any]) -> str:
    for key in ("mediaUrl", "imageUrl", "resultUrl"):
        val = data.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return ""


def _node_asset_id(data: dict[str, Any]) -> int | None:
    for key in ("assetId", "resultAssetId"):
        raw = data.get(key)
        if raw is None:
            continue
        try:
            num = int(raw)
        except (TypeError, ValueError):
            continue
        if num > 0:
            return num
    return None


def _guess_kind(url: str) -> str:
    lower = url.lower().split("?", 1)[0]
    if any(lower.endswith(ext) for ext in (".mp4", ".webm", ".mov")):
        return "video"
    if any(lower.endswith(ext) for ext in (".mp3", ".wav", ".m4a", ".aac", ".flac")):
        return "audio"
    return "image"


def _resolve_kind(data: dict[str, Any], url: str) -> str:
    kind = str(data.get("mediaKind") or "").strip()
    if kind in KINDS:
        return kind
    return _guess_kind(url)


def _int_ids(raw: Any) -> list[int]:
    if raw is None:
        return []
    if isinstance(raw, str):
        parts = [p.strip() for p in raw.replace(";", ",").split(",")]
    elif isinstance(raw, list):
        parts = []
        for item in raw:
            text = str(item or "").strip()
            if "," in text or ";" in text:
                parts.extend(p.strip() for p in text.replace(";", ",").split(","))
            else:
                parts.append(text)
    else:
        parts = [str(raw).strip()]
    out: list[int] = []
    for part in parts:
        if not part:
            continue
        try:
            num = int(part)
        except ValueError:
            continue
        if num > 0:
            out.append(num)
    return out


def look_index_from_edge(edge: dict[str, Any]) -> int | None:
    data = _as_dict(edge.get("data"))
    raw = data.get("batchLookIndex")
    if raw not in (None, ""):
        try:
            num = int(raw)
        except (TypeError, ValueError):
            num = -1
        if num >= 0:
            return num
    handle = str(edge.get("sourceHandle") or "").strip()
    if handle.startswith("look-"):
        try:
            num = int(handle[5:])
        except ValueError:
            return None
        return num if num >= 0 else None
    return None


def _row_kind_parts(raw: Any, index: int | None) -> list[str]:
    parts: list[str] = []
    if isinstance(raw, list):
        if index is None:
            for item in raw:
                parts.extend(str(item or "").split(","))
        elif 0 <= index < len(raw):
            parts.extend(str(raw[index] or "").split(","))
    elif isinstance(raw, str) and index in (None, 0):
        parts.extend(raw.split(","))
    return [p.strip() for p in parts if p.strip()]


def _batch_slots(
    ntype: str,
    data: dict[str, Any],
    look_index: int | None = None,
) -> list[dict[str, Any]]:
    if ntype == "batchLook":
        ids = _int_ids(data.get("refAssetIds"))
        kind_parts = _row_kind_parts(data.get("refKinds"), None)
    else:
        if look_index is None:
            return []
        rows = data.get("lookRefAssetIds")
        if not isinstance(rows, list) or look_index >= len(rows):
            return []
        ids = _int_ids(rows[look_index])
        kind_parts = _row_kind_parts(data.get("lookRefKinds"), look_index)
    slots: list[dict[str, Any]] = []
    for i, asset_id in enumerate(ids):
        kind = "image"
        if i < len(kind_parts):
            cand = str(kind_parts[i]).strip()
            if cand in KINDS:
                kind = cand
        slots.append({"assetId": asset_id, "kind": kind})
    return slots


def look_ref_slots(
    ntype: str,
    data: dict[str, Any],
    look_index: int | None = None,
) -> list[dict[str, Any]]:
    return _batch_slots(ntype, data, look_index)


def list_incoming_media(
    nodes: list[Any],
    edges: list[Any],
    node_id: str,
    *,
    walked: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Return [{token, kind, sourceId, assetId}] in media-edge order."""
    nid = str(node_id or "")
    if not nid:
        return []
    seen_ids = walked if walked is not None else set()
    if nid in seen_ids:
        return []
    seen_ids.add(nid)

    node_list = [n for n in nodes if isinstance(n, dict)]
    edge_list = [e for e in edges if isinstance(e, dict)]
    by_id = {str(n.get("id") or ""): n for n in node_list}

    out: list[dict[str, Any]] = []
    counts = {"image": 0, "video": 0, "audio": 0}
    seen_keys: set[str] = set()

    def _push(*, kind: str, source_id: str, asset_id: int | None) -> None:
        key = f"a:{asset_id}" if asset_id else f"s:{source_id}"
        if key in seen_keys:
            return
        seen_keys.add(key)
        counts[kind] = counts.get(kind, 0) + 1
        item: dict[str, Any] = {
            "token": format_token(kind, counts[kind]),
            "kind": kind,
            "sourceId": source_id,
        }
        if asset_id is not None:
            item["assetId"] = asset_id
        out.append(item)

    for edge in edge_list:
        if str(edge.get("target") or "") != nid:
            continue
        if is_prompt_edge(edge):
            continue
        src = by_id.get(str(edge.get("source") or ""))
        if src is None:
            continue
        src_id = str(src.get("id") or "")
        src_type = str(src.get("type") or "")
        data = _as_dict(src.get("data"))

        if src_type in BATCH_TYPES:
            for slot in _batch_slots(src_type, data, look_index_from_edge(edge)):
                _push(
                    kind=str(slot["kind"]),
                    source_id=src_id,
                    asset_id=int(slot["assetId"]),
                )
            continue

        url = _node_media_url(data)
        asset_id = _node_asset_id(data)
        if not url and asset_id is None:
            if src_type in MEDIA_WALK_THROUGH:
                for inner in list_incoming_media(
                    node_list, edge_list, src_id, walked=seen_ids
                ):
                    _push(
                        kind=str(inner.get("kind") or "image"),
                        source_id=str(inner.get("sourceId") or src_id),
                        asset_id=(
                            int(inner["assetId"])
                            if isinstance(inner.get("assetId"), int)
                            else None
                        ),
                    )
            continue
        _push(kind=_resolve_kind(data, url), source_id=src_id, asset_id=asset_id)
    return out


def hydrate_incoming_vars(vars_out: dict[str, Any], slots: list[dict[str, Any]]) -> dict[str, Any]:
    out = dict(vars_out)
    out["incomingMedia"] = slots
    if "mediaSlotLabels" in out:
        out["mediaSlotLabels"] = [str(s.get("token") or "") for s in slots]
    if "mediaSlotKinds" in out:
        out["mediaSlotKinds"] = [str(s.get("kind") or "image") for s in slots]
    return out
