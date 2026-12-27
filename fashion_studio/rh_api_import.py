"""Parse RunningHub call-api URLs and bind a supermarket row to a node."""
from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import urlparse

_RH_HOST_SUFFIX = "runninghub.cn"
_ENDPOINT_ID_RE = re.compile(
    r"(?:/call-api)?/api-detail/(\d{15,22})|/run/ai-app/(\d{15,22})",
    re.IGNORECASE,
)
_AI_APP_HINT_RE = re.compile(r"api-detail|/run/ai-app", re.IGNORECASE)
_STD_SEGMENT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,80}$")
STD_CATALOG_PREFIX = "std:"
STANDARD_NODE_ID = "v2"
_UNRECOGNIZED = (
    "接口地址无法识别：AI 应用用 api-detail/{id} 或 /run/ai-app/{id}；"
    "标准模型用 openapi/v2 路径（如 rhart-video/minimax-h3-rh-enhanced/ref2va）"
)
_OPTIONAL_KEYS = (
    ("fieldType", "fieldType"),
    ("field_type", "fieldType"),
    ("description", "description"),
    ("fieldValue", "fieldValue"),
    ("field_value", "fieldValue"),
    ("defaultValue", "defaultValue"),
    ("fieldDataType", "fieldDataType"),
    ("nodeTitle", "nodeTitle"),
    ("fieldLabel", "fieldLabel"),
    ("fieldData", "fieldData"),
    ("options", "options"),
    ("enum", "enum"),
    ("choices", "choices"),
)


def split_catalog_webapp(webapp_id: str) -> tuple[str, str]:
    """Return (ai_app|standard, numeric id or endpoint path)."""
    raw = str(webapp_id or "").strip()
    if raw.startswith(STD_CATALOG_PREFIX):
        return "standard", raw[len(STD_CATALOG_PREFIX) :].strip().strip("/")
    return "ai_app", raw


def _standard_endpoint(path: str) -> str:
    text = str(path or "").strip().strip("/")
    lowered = text.lower()
    if lowered.startswith("openapi/v2/"):
        text = text[len("openapi/v2/") :].strip().strip("/")
    if not text or "\\" in text:
        return ""
    parts = [part for part in text.split("/") if part]
    if len(parts) < 2 or len(parts) > 6:
        return ""
    if any(part in {".", ".."} or not _STD_SEGMENT_RE.match(part) for part in parts):
        return ""
    if "." in parts[0]:
        return ""
    return "/".join(parts)


def parse_rh_api_endpoint(url: str) -> str:
    raw = str(url or "").strip().strip("`\"'")
    raw = re.sub(r"^(GET|POST|PUT|PATCH)\s+", "", raw, flags=re.IGNORECASE).strip()
    if not raw:
        raise ValueError("接口地址必填")

    host = ""
    path = raw
    lowered = raw.lower()
    if "://" in raw or raw.startswith("//"):
        parsed = urlparse(raw if "://" in raw else "https:" + raw)
        host = (parsed.hostname or "").lower()
        path = parsed.path or ""
    elif lowered.startswith("www.runninghub.") or lowered.startswith("runninghub."):
        parsed = urlparse("https://" + raw)
        host = (parsed.hostname or "").lower()
        path = parsed.path or ""

    if host and host != _RH_HOST_SUFFIX and not host.endswith("." + _RH_HOST_SUFFIX):
        raise ValueError("接口地址必须是 runninghub.cn")

    match = _ENDPOINT_ID_RE.search(path) or _ENDPOINT_ID_RE.search(raw)
    if match:
        webapp_id = next((g for g in match.groups() if g), "")
        if webapp_id:
            return webapp_id
    if _AI_APP_HINT_RE.search(path) or _AI_APP_HINT_RE.search(raw):
        raise ValueError("接口地址无法识别 api-detail/{id} 或 /run/ai-app/{id}")

    endpoint = _standard_endpoint(path if host or path.startswith("/") else raw.split("?", 1)[0])
    if not endpoint and not host:
        endpoint = _standard_endpoint(raw.split("?", 1)[0])
    if endpoint:
        return STD_CATALOG_PREFIX + endpoint
    raise ValueError(_UNRECOGNIZED)


def normalize_node_info_list(raw: Any, *, flat: bool = False) -> list[dict[str, Any]]:
    if not isinstance(raw, list) or not raw:
        raise ValueError("node_info_list 不能为空")
    out: list[dict[str, Any]] = []
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            raise ValueError(f"node_info_list[{index}] 必须是对象")
        node_id = item.get("nodeId") if "nodeId" in item else item.get("node_id")
        field_name = item.get("fieldName") if "fieldName" in item else item.get("field_name")
        if not str(field_name or "").strip():
            raise ValueError(f"node_info_list[{index}] 必须有 fieldName")
        if node_id in (None, ""):
            if not flat:
                raise ValueError(f"node_info_list[{index}] 必须有 nodeId 与 fieldName")
            node_id = STANDARD_NODE_ID
        rec: dict[str, Any] = {
            "nodeId": str(node_id).strip(),
            "fieldName": str(field_name).strip(),
        }
        seen_dest: set[str] = set()
        for src, dest in _OPTIONAL_KEYS:
            if dest in seen_dest:
                continue
            if src not in item:
                continue
            value = item[src]
            if value in (None, ""):
                continue
            rec[dest] = value
            seen_dest.add(dest)
        out.append(rec)
    return out


def import_rh_api_to_node(
    *,
    canvas_id: int,
    node_id: str,
    endpoint_url: str,
    title: str,
    node_info_list: Any,
    description: str = "",
) -> dict[str, Any]:
    import canvas_ops
    from storage import upsert_rh_app

    webapp_id = parse_rh_api_endpoint(endpoint_url)
    kind, endpoint = split_catalog_webapp(webapp_id)
    if kind == "standard" and not endpoint:
        raise ValueError("标准模型接口路径为空")
    items = normalize_node_info_list(node_info_list, flat=kind == "standard")
    label = str(title or "").strip() or endpoint or webapp_id

    doc, _row = canvas_ops.load_flow(int(canvas_id))
    nodes = [n for n in doc["nodes"] if isinstance(n, dict)]
    node = next((n for n in nodes if str(n.get("id") or "") == str(node_id)), None)
    if node is None:
        raise ValueError(f"节点不存在: {node_id}")
    ntype = str(node.get("type") or "")
    if ntype != "runninghub":
        raise ValueError("请对 RunningHub 节点做 API 对接")

    row = upsert_rh_app(
        webapp_id=webapp_id,
        title=label,
        description=str(description or ""),
        source="runninghub",
        listed=1,
        node_info_json=json.dumps(items, ensure_ascii=False),
    )
    app_id = str((row or {}).get("id") or "").strip()
    if not app_id:
        raise ValueError("超市写入失败")
    return canvas_ops.patch_node_vars(int(canvas_id), str(node_id), {"marketAppId": app_id})
