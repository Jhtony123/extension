"""Compile fieldValues into a deep-copied Comfy workflow. No HTTP."""
from __future__ import annotations

import copy
import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from comfy_adapter import CompilerInput
from comfy_gate import validate_mapping_path
from comfy_workflow import (
    is_internal_link,
    is_media_loader_node,
    media_kind_for_input,
    media_loader_kind,
)


class MappingMiss(ValueError):
    error_code = "mapping_miss"

    def __init__(self, message: str) -> None:
        super().__init__(message)


class AssetMissing(ValueError):
    error_code = "asset_missing"

    def __init__(self, message: str) -> None:
        super().__init__(message)


@dataclass
class CompiledGraph:
    workflow: dict[str, Any]
    compiled_graph_hash: str
    workflow_file_hash: str
    diagnostics: list[str] = field(default_factory=list)
    image_binds: list[dict[str, Any]] = field(default_factory=list)
    pruned_node_ids: list[str] = field(default_factory=list)
    expanded_node_ids: list[str] = field(default_factory=list)


def _canonical_hash(obj: object) -> str:
    raw = json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _coerce(kind: str, value: object) -> Any:
    if kind in {"int", "float"}:
        if isinstance(value, bool) or not isinstance(value, (int, float, str)):
            raise TypeError(f"cannot coerce {type(value).__name__} to {kind}")
        text = value.strip() if isinstance(value, str) else value
        return int(text) if kind == "int" else float(text)
    if kind in {"image", "video", "audio"}:
        return str(value or "").strip()
    return value if value is None else str(value)


def _link_src(value: object) -> str | None:
    if not is_internal_link(value) or not isinstance(value, (list, tuple)):
        return None
    return str(value[0])


def _incoming_link_sources(node: dict[str, Any]) -> set[str]:
    inputs = node.get("inputs")
    if not isinstance(inputs, dict):
        return set()
    out: set[str] = set()
    for value in inputs.values():
        src = _link_src(value)
        if src:
            out.add(src)
    return out


def _node_class_type(node: object) -> str:
    if not isinstance(node, dict):
        return ""
    return str(node.get("class_type") or "")


_PASSTHROUGH_HINTS = (
    "image",
    "preview",
    "reroute",
    "vaeencode",
    "crop",
    "inpaint",
    "mask",
    "resize",
    "scale",
)
_SINK_HINTS = (
    "save",
    "sampler",
    "tovideo",
    "createvideo",
    "checkpoint",
    "cliptext",
)


def _is_media_passthrough(class_type: str) -> bool:
    """ImageScale / Preview 等可随未用 Load* 一起裁掉；生成/保存节点留下。"""
    compact = "".join(ch for ch in str(class_type or "").lower() if ch != "_")
    if any(tok in compact for tok in _SINK_HINTS):
        return False
    return any(tok in compact for tok in _PASSTHROUGH_HINTS)


def prune_unused_media_subgraph(
    workflow: dict[str, Any],
    unused_loader_ids: set[str],
) -> tuple[list[str], list[str]]:
    """Drop unused Load* nodes, exclusive passthroughs, and dangling links.

    Mixed consumers (still fed by live nodes) keep the node and lose only the
    unused incoming keys — MiniMax-style optional ref_image_1 / ref_audio_0.
    """
    if not unused_loader_ids:
        return [], []
    to_remove = {str(nid) for nid in unused_loader_ids if str(nid) in workflow}
    changed = True
    while changed:
        changed = False
        for nid, node in workflow.items():
            sid = str(nid)
            if sid in to_remove or not isinstance(node, dict):
                continue
            srcs = _incoming_link_sources(node)
            if srcs and srcs <= to_remove and _is_media_passthrough(_node_class_type(node)):
                to_remove.add(sid)
                changed = True

    pruned = sorted(to_remove, key=lambda x: (len(x), x))
    diagnostics: list[str] = []
    for nid in pruned:
        ct = _node_class_type(workflow.get(nid))
        label = f"{nid} ({ct})" if ct else nid
        diagnostics.append(f"已裁掉未连接参考素材节点 {label}")
        workflow.pop(nid, None)

    for node in workflow.values():
        if not isinstance(node, dict):
            continue
        inputs = node.get("inputs")
        if not isinstance(inputs, dict):
            continue
        drop_keys = [key for key, value in inputs.items() if _link_src(value) in to_remove]
        for key in drop_keys:
            del inputs[key]
    return pruned, diagnostics


_INDEXED_INPUT = re.compile(r"^(?P<head>.*?)(?P<num>\d+)$")
_OVERFLOW_CAP = 8


def _loader_widget_key(node: dict[str, Any], kind: str) -> str:
    inputs = node.get("inputs")
    preferred = {"image": "image", "video": "video", "audio": "audio"}.get(kind, kind)
    if isinstance(inputs, dict):
        if preferred in inputs:
            return preferred
        for key, value in inputs.items():
            if is_internal_link(value):
                continue
            if media_kind_for_input(str(key), _node_class_type(node)) == kind:
                return str(key)
    return preferred


def _next_node_id(workflow: dict[str, Any]) -> str:
    nums = [int(key) for key in workflow if str(key).isdigit()]
    return str((max(nums) + 1) if nums else 1000)


def _next_indexed_ref_key(inputs: dict[str, Any], kind: str, class_type: str) -> str | None:
    best_head = ""
    best_num = -1
    for key in inputs:
        if media_kind_for_input(str(key), class_type) != kind:
            continue
        match = _INDEXED_INPUT.match(str(key))
        if not match:
            continue
        num = int(match.group("num"))
        if num >= best_num:
            best_num = num
            best_head = match.group("head")
    if best_num < 0 or not best_head:
        return None
    return f"{best_head}{best_num + 1}"


def _bind_loader_asset(
    node: dict[str, Any],
    node_id: str,
    widget_key: str,
    field_id: str,
    asset_id: str,
    resolve_asset: Callable[[str], Path] | None,
    image_binds: list[dict[str, Any]],
) -> None:
    inputs = node.get("inputs")
    if not isinstance(inputs, dict):
        node["inputs"] = {widget_key: asset_id}
        inputs = node["inputs"]
    if resolve_asset is not None:
        dest = resolve_asset(asset_id)
        if dest is None or not Path(dest).is_file():
            raise AssetMissing(f"asset_missing: {asset_id}")
        image_binds.append(
            {
                "field": field_id,
                "path": f"{node_id}.inputs.{widget_key}",
                "asset_id": asset_id,
                "local_path": str(dest),
            }
        )
    inputs[widget_key] = asset_id


def expand_overflow_media(
    workflow: dict[str, Any],
    unused_loaders: set[str],
    overflow_media: list[dict[str, str]],
    *,
    resolve_asset: Callable[[str], Path] | None,
    image_binds: list[dict[str, Any]],
) -> tuple[list[str], list[str]]:
    """Fill unused same-kind Load* first; then clone + numbered ref_* slots."""
    if not overflow_media:
        return [], []
    expanded: list[str] = []
    diagnostics: list[str] = []
    taken = 0
    for item in overflow_media:
        if taken >= _OVERFLOW_CAP:
            diagnostics.append("多余参考素材超过扩展上限，已忽略其余")
            break
        kind = str(item.get("kind") or "").strip().lower()
        asset_id = str(item.get("asset_id") or "").strip()
        if kind not in {"image", "video", "audio"} or not asset_id:
            continue
        reused = ""
        for nid in sorted(unused_loaders, key=lambda x: (len(x), x)):
            node = workflow.get(nid)
            if not isinstance(node, dict):
                continue
            if media_loader_kind(_node_class_type(node)) != kind:
                continue
            _bind_loader_asset(
                node,
                nid,
                _loader_widget_key(node, kind),
                f"overflow:{kind}:{asset_id}",
                asset_id,
                resolve_asset,
                image_binds,
            )
            unused_loaders.discard(nid)
            reused = nid
            break
        if reused:
            expanded.append(reused)
            diagnostics.append(f"多余{kind}复用未连接参考节点 {reused}")
            taken += 1
            continue

        template_id = ""
        template: dict[str, Any] | None = None
        for nid, node in workflow.items():
            if str(nid) in unused_loaders or not isinstance(node, dict):
                continue
            if media_loader_kind(_node_class_type(node)) == kind:
                template_id = str(nid)
                template = node
                break
        if template is None:
            diagnostics.append(f"多余{kind}无法扩展：工作流没有同类 Load 节点可复制")
            continue

        wired = False
        new_id = _next_node_id(workflow)
        clone = copy.deepcopy(template)
        _bind_loader_asset(
            clone,
            new_id,
            _loader_widget_key(clone, kind),
            f"overflow:{kind}:{asset_id}",
            asset_id,
            resolve_asset,
            image_binds,
        )
        for node in workflow.values():
            if not isinstance(node, dict):
                continue
            inputs = node.get("inputs")
            if not isinstance(inputs, dict):
                continue
            uses_template = any(_link_src(value) == template_id for value in inputs.values())
            if not uses_template:
                continue
            next_key = _next_indexed_ref_key(inputs, kind, _node_class_type(node))
            if not next_key:
                continue
            inputs[next_key] = [new_id, 0]
            wired = True
        if not wired:
            diagnostics.append(f"多余{kind}无法扩展：下游没有编号参考槽（如 ref_image_0）")
            continue
        workflow[new_id] = clone
        expanded.append(new_id)
        diagnostics.append(f"已扩展多余{kind}为节点 {new_id}")
        taken += 1
    return expanded, diagnostics


def compile_graph(
    inp: CompilerInput,
    field_values: dict[str, Any] | None,
    *,
    resolve_asset: Callable[[str], Path] | None = None,
    overflow_media: list[dict[str, str]] | None = None,
) -> CompiledGraph:
    values = field_values or {}
    workflow = copy.deepcopy(inp.workflow)
    diagnostics: list[str] = []
    image_binds: list[dict[str, Any]] = []
    unused_loaders: set[str] = set()
    for mapping in inp.mappings:
        path = mapping["path"]
        node_id, key = validate_mapping_path(path)
        node = workflow.get(node_id)
        if not isinstance(node, dict):
            raise MappingMiss(f"mapping_miss: 节点不存在 {node_id}")
        inputs = node.get("inputs")
        if not isinstance(inputs, dict) or key not in inputs:
            raise MappingMiss(f"mapping_miss: 输入键不存在 {path}")
        field_id = mapping["field"]
        kind = mapping.get("kind") or "text"
        if kind in {"image", "video", "audio"}:
            # 画布没连上的槽位不能回落到 JSON 预设文件名，否则宿主机 Comfy 会去读不存在的文件。
            raw_val = values[field_id] if field_id in values else ""
        else:
            raw_val = values.get(field_id, inputs.get(key))
        try:
            coerced = _coerce(kind, raw_val)
        except (TypeError, ValueError) as exc:
            raise MappingMiss(f"mapping_miss: 无法将 {field_id} 转为 {kind}") from exc
        if kind in {"image", "video", "audio"}:
            asset_id = str(coerced or "").strip()
            if asset_id and resolve_asset is not None:
                dest = resolve_asset(asset_id)
                if dest is None or not Path(dest).is_file():
                    raise AssetMissing(f"asset_missing: {asset_id}")
                image_binds.append(
                    {"field": field_id, "path": path, "asset_id": asset_id, "local_path": str(dest)}
                )
                inputs[key] = coerced
            elif asset_id:
                inputs[key] = coerced
            elif is_media_loader_node(_node_class_type(node)):
                unused_loaders.add(node_id)
            else:
                diagnostics.append(f"{kind} 字段 {field_id} 为空，跳过改写")
        else:
            inputs[key] = coerced
    expanded_ids, expand_notes = expand_overflow_media(
        workflow,
        unused_loaders,
        overflow_media or [],
        resolve_asset=resolve_asset,
        image_binds=image_binds,
    )
    diagnostics.extend(expand_notes)
    pruned_ids, prune_notes = prune_unused_media_subgraph(workflow, unused_loaders)
    diagnostics.extend(prune_notes)
    return CompiledGraph(
        workflow=workflow,
        compiled_graph_hash=_canonical_hash(workflow),
        workflow_file_hash=inp.revision,
        diagnostics=diagnostics,
        image_binds=image_binds,
        pruned_node_ids=pruned_ids,
        expanded_node_ids=expanded_ids,
    )
