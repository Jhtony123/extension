"""Plan RunningHub nodeInfoList submit: upload real refs, never send demo hashes.

Mirrors ui-src/src/lib/rhSubmitPlan.ts so MCP fire matches the page button.
"""
from __future__ import annotations

import re
from typing import Any, Callable

import node_contract

_DRIVE_PATH = re.compile(r"^[a-zA-Z]:[\\/]")


def looks_like_local_fs_path(value: str) -> bool:
    raw = str(value or "").strip()
    if not raw:
        return False
    if _DRIVE_PATH.match(raw):
        return True
    if raw.startswith("\\\\") or "\\" in raw:
        return True
    if raw.lower().startswith("file:"):
        return True
    return False


def _extract_default(item: dict[str, Any]) -> str:
    raw = item.get("fieldValue")
    if raw is None:
        raw = item.get("defaultValue")
    if isinstance(raw, list) and raw:
        raw = raw[0]
    if raw is None or isinstance(raw, dict):
        return ""
    return str(raw)


def _field_key(item: dict[str, Any]) -> str:
    return f"{item.get('nodeId')}:{item.get('fieldName')}"


def _is_reusable_remote_media_value(value: str) -> bool:
    """http(s) or an OpenAPI v2 upload path. Demo filenames are not reusable."""
    raw = str(value or "").strip()
    if not raw or looks_like_local_fs_path(raw):
        return False
    return raw.lower().startswith(("http://", "https://")) or raw.lower().startswith("openapi/")


def seed_rh_field_values(node_info: list[Any]) -> dict[str, str]:
    values: dict[str, str] = {}
    for item in node_info:
        if not isinstance(item, dict) or not item.get("fieldName"):
            continue
        key = _field_key(item)
        if node_contract._is_rh_media_item(item):
            current = _extract_default(item)
            values[key] = current if _is_reusable_remote_media_value(current) else ""
            continue
        values[key] = _extract_default(item)
    return values


def rh_field_expected_kinds(item: dict[str, Any]) -> list[str] | None:
    t = str(item.get("fieldType") or item.get("fieldDataType") or "").lower()
    n = str(item.get("fieldName") or "").lower()
    blob = f"{t} {n}"
    kinds: list[str] = []
    if "video" in blob:
        kinds.append("video")
    if "audio" in blob:
        kinds.append("audio")
    if "image" in blob or "img" in blob:
        kinds.append("image")
    return kinds or None


def is_sticky_uploaded_media_name(
    stored: str,
    demo: str,
    *,
    reuse_remote: bool = False,
) -> bool:
    raw = str(stored or "").strip()
    if not raw:
        return False
    if looks_like_local_fs_path(raw):
        return False
    remote = raw.lower().startswith(("http://", "https://")) or "/" in raw
    if remote:
        return bool(reuse_remote)
    if raw == str(demo or "").strip():
        return False
    return True


# Standard models (happywan reference-to-video …) take ARRAYS: imageUrls ≤50,
# videoUrls ≤10, audioUrls ≤10. One field ⇢ many upstream media slots.
ARRAY_MEDIA_FIELD_KINDS = {
    "imageurls": "image",
    "videourls": "video",
    "audiourls": "audio",
}


def array_media_field_kind(item: dict[str, Any]) -> str:
    """kind for a multi-asset standard field (imageUrls…), '' for one-asset fields."""
    if not isinstance(item, dict) or not node_contract._is_rh_media_item(item):
        return ""
    name = str(item.get("fieldName") or "").strip().lower()
    return ARRAY_MEDIA_FIELD_KINDS.get(name, "")


def plan_rh_submit_fields(
    *,
    node_info_list: list[Any],
    field_values: dict[str, Any] | None,
    upstream_kinds: list[str] | None = None,
    local_asset_ids: list[int] | None = None,
    reuse_remote: bool = False,
) -> dict[str, Any]:
    fields: list[dict[str, Any]] = []
    values = field_values if isinstance(field_values, dict) else {}
    kinds = [str(k or "image") for k in (upstream_kinds or [])]
    local_ids = [int(x) if x else 0 for x in (local_asset_ids or [])]
    media_idx = 0
    media_slot = 0
    prompt_error: str | None = None

    for item in node_info_list:
        if not isinstance(item, dict):
            continue
        node_id = str(item.get("nodeId") or "")
        field_name = str(item.get("fieldName") or "")
        key = f"{node_id}:{field_name}"

        if node_contract._is_rh_media_item(item):
            array_kind = array_media_field_kind(item)
            if array_kind:
                picked = [
                    i for i in range(media_idx, len(kinds)) if kinds[i] == array_kind
                ]
                if picked:
                    media_idx = picked[-1] + 1
                    media_slot += 1
                    fields.append(
                        {
                            "action": "upload_many",
                            "nodeId": node_id,
                            "fieldName": field_name,
                            "upstream_indexes": picked,
                        }
                    )
                    continue
            slot = media_slot
            media_slot += 1
            local_id = local_ids[slot] if slot < len(local_ids) else 0
            if local_id > 0:
                fields.append(
                    {
                        "action": "upload",
                        "nodeId": node_id,
                        "fieldName": field_name,
                        "asset_id": local_id,
                    }
                )
                continue
            expected = rh_field_expected_kinds(item)
            pick = -1
            for i in range(media_idx, len(kinds)):
                if not expected or kinds[i] in expected:
                    pick = i
                    break
            if pick >= 0:
                media_idx = pick + 1
                fields.append(
                    {
                        "action": "upload",
                        "nodeId": node_id,
                        "fieldName": field_name,
                        "upstream_index": pick,
                    }
                )
                continue
            stored = str(values.get(key) or "")
            demo = _extract_default(item)
            if is_sticky_uploaded_media_name(stored, demo, reuse_remote=reuse_remote):
                fields.append(
                    {
                        "action": "submit",
                        "nodeId": node_id,
                        "fieldName": field_name,
                        "fieldValue": stored.strip(),
                    }
                )
            else:
                fields.append(
                    {"action": "omit", "nodeId": node_id, "fieldName": field_name}
                )
            continue

        stored_raw = values.get(key)
        is_prompt = node_contract._is_rh_prompt_item(
            item
        ) and not node_contract._is_rh_negative_prompt(item)
        explicit_blank = key in values and not str(values.get(key) or "").strip()
        if is_prompt and explicit_blank:
            value = ""
            prompt_error = (
                "RunningHub 提示词为空。先把局部编辑文案写入节点 prompt 后再提交"
            )
        else:
            value = (
                str(stored_raw)
                if stored_raw not in (None, "")
                else _extract_default(item)
            )
            if is_prompt and looks_like_local_fs_path(value):
                prompt_error = "提示词不能是本地文件路径，请填写文案后再运行"
            elif is_prompt and not str(value or "").strip():
                prompt_error = (
                    "RunningHub 提示词为空。先把局部编辑文案写入节点 prompt 后再提交"
                )
        fields.append(
            {
                "action": "submit",
                "nodeId": node_id,
                "fieldName": field_name,
                "fieldValue": value,
            }
        )

    out: dict[str, Any] = {"fields": fields}
    if prompt_error:
        out["prompt_error"] = prompt_error
    return out


def apply_rh_submit_plan(
    node_info: list[Any],
    field_values: dict[str, Any],
    slots: list[Any],
    *,
    upload_asset: Callable[[int], str],
    reuse_remote: bool = False,
) -> list[dict[str, Any]]:
    kinds: list[str] = []
    ids: list[int] = []
    for slot in slots:
        if not isinstance(slot, dict):
            continue
        kind = str(slot.get("kind") or "image")
        if kind not in {"image", "video", "audio"}:
            kind = "image"
        kinds.append(kind)
        raw = slot.get("assetId") if "assetId" in slot else slot.get("asset_id")
        try:
            aid = int(raw) if raw not in (None, "") else 0
        except (TypeError, ValueError):
            aid = 0
        ids.append(aid)
    plan = plan_rh_submit_fields(
        node_info_list=node_info,
        field_values=field_values,
        upstream_kinds=kinds,
        reuse_remote=reuse_remote,
    )
    err = str(plan.get("prompt_error") or "").strip()
    if err:
        raise ValueError(err)
    type_by_key: dict[str, str] = {}
    for item in node_info:
        if not isinstance(item, dict):
            continue
        key = f"{item.get('nodeId')}:{item.get('fieldName')}"
        field_type = str(item.get("fieldType") or item.get("fieldDataType") or "").strip()
        if field_type:
            type_by_key[key] = field_type

    def _with_type(rec: dict[str, Any]) -> dict[str, Any]:
        field_type = type_by_key.get(f"{rec.get('nodeId')}:{rec.get('fieldName')}")
        if field_type:
            rec["fieldType"] = field_type
        return rec

    resolved: list[dict[str, Any]] = []
    for field in plan.get("fields") or []:
        if not isinstance(field, dict):
            continue
        action = str(field.get("action") or "")
        if action == "omit":
            continue
        if action == "submit":
            resolved.append(
                _with_type(
                    {
                        "nodeId": field.get("nodeId"),
                        "fieldName": field.get("fieldName"),
                        "fieldValue": field.get("fieldValue"),
                    }
                )
            )
            continue
        if action == "upload_many":
            # One array field (imageUrls…) ⇢ every picked upstream slot, in order.
            names: list[str] = []
            for idx in field.get("upstream_indexes") or []:
                try:
                    i = int(idx)
                except (TypeError, ValueError):
                    continue
                if not (0 <= i < len(ids)) or ids[i] <= 0:
                    continue
                nm = str(upload_asset(ids[i]) or "").strip()
                if not nm:
                    raise ValueError("RunningHub 参考图上传失败")
                names.append(nm)
            if names:
                resolved.append(
                    _with_type(
                        {
                            "nodeId": field.get("nodeId"),
                            "fieldName": field.get("fieldName"),
                            "fieldValue": names,
                        }
                    )
                )
            continue
        aid = int(field.get("asset_id") or 0)
        if aid <= 0:
            idx = field.get("upstream_index")
            if isinstance(idx, int) and 0 <= idx < len(ids):
                aid = ids[idx]
        if aid <= 0:
            continue
        name = str(upload_asset(aid) or "").strip()
        if not name:
            raise ValueError("RunningHub 参考图上传失败")
        resolved.append(
            _with_type(
                {
                    "nodeId": field.get("nodeId"),
                    "fieldName": field.get("fieldName"),
                    "fieldValue": name,
                }
            )
        )
    return resolved
