"""Compiler Input Adapter: Registry / Catalog / Draft → one triple.

Orchestrator must call this; do not `get_spec` by `type==comfyui`.
`source=runninghub` bookmarks never enter this adapter.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Literal

from comfy_gate import validate_mapping_path
from comfy_policy import clamp_timeout_sec
from comfy_workflow import _media_control

SourceKind = Literal["registry", "catalog", "draft"]


@dataclass(frozen=True)
class CompilerInput:
    workflow: dict[str, Any]
    mappings: list[dict[str, str]]
    revision: str
    timeout_sec: int
    source: SourceKind


def _mappings_from_generate(gen: dict[str, Any]) -> list[dict[str, str]]:
    raw = gen.get("mappings") or []
    if not isinstance(raw, list):
        raise ValueError("generate.mappings 必须是数组")
    out: list[dict[str, str]] = []
    for item in raw:
        if not isinstance(item, dict):
            raise ValueError("mapping 必须是对象")
        path = str(item.get("path") or "").strip()
        validate_mapping_path(path)
        out.append(
            {
                "field": str(item.get("field") or "").strip(),
                "path": path,
                "kind": str(item.get("kind") or "text").strip().lower() or "text",
            }
        )
    return out


def _mappings_from_node_info(raw_json: object) -> list[dict[str, str]]:
    if isinstance(raw_json, str) and raw_json.strip():
        try:
            parsed = json.loads(raw_json)
        except json.JSONDecodeError as exc:
            raise ValueError(f"node_info_json 无效: {exc}") from exc
    else:
        parsed = raw_json
    if parsed in (None, ""):
        return []
    if not isinstance(parsed, list):
        raise ValueError("node_info_json 必须是数组")
    out: list[dict[str, str]] = []
    for item in parsed:
        if not isinstance(item, dict):
            continue
        if item.get("editable") is False:
            continue
        node_id = str(item.get("nodeId") or "").strip()
        field_name = str(item.get("fieldName") or "").strip()
        if not node_id or not field_name:
            continue
        field = str(item.get("field") or "").strip() or f"{node_id}:{field_name}"
        path = f"{node_id}.inputs.{field_name}"
        validate_mapping_path(path)
        ftype = str(item.get("fieldType") or item.get("kind") or "text").strip().lower()
        if ftype not in {"text", "textarea", "int", "float", "image", "video", "audio", "select"}:
            ftype = "text"
        if ftype in {"text", "textarea", "select"}:
            desc = str(item.get("description") or "")
            class_type = desc.split(".", 1)[0] if desc else ""
            inferred = _media_control(field_name, class_type)
            if inferred:
                ftype = inferred
        kind = "text" if ftype in {"text", "textarea", "select"} else ftype
        out.append({"field": field, "path": path, "kind": kind})
    return out


def _adapt_registry(spec: dict[str, Any]) -> CompilerInput:
    gen = spec.get("generate")
    if not isinstance(gen, dict):
        raise ValueError("registry spec 缺少 generate")
    workflow = gen.get("workflow")
    if not isinstance(workflow, dict) or not workflow:
        raise ValueError("registry spec workflow 为空")
    revision = str(spec.get("revision") or gen.get("revision") or "").strip()
    if not revision:
        raise ValueError("registry spec 缺少 revision")
    return CompilerInput(
        workflow=workflow,
        mappings=_mappings_from_generate(gen),
        revision=revision,
        timeout_sec=clamp_timeout_sec(gen.get("timeout_sec")),
        source="registry",
    )


def _adapt_catalog(
    row: dict[str, Any],
    workflow: dict[str, Any] | None,
    *,
    extra_mappings_source: object = None,
) -> CompilerInput:
    source = str(row.get("source") or "").strip().lower()
    if source == "runninghub":
        raise ValueError("source=runninghub 书签不进入 Compiler Adapter")
    if source and source != "comfyui":
        raise ValueError(f"不支持的 Catalog source: {source}")
    if not isinstance(workflow, dict) or not workflow:
        raise ValueError("Catalog workflow 为空")
    listed = row.get("listed")
    kind: SourceKind = "draft" if listed in (0, False, "0") else "catalog"
    mappings = _mappings_from_generate({"mappings": row.get("mappings")}) if row.get("mappings") else _mappings_from_node_info(row.get("node_info_json"))

    # 前端 submitComfyLookJob 会把 nodeInfoList 传入 params；
    # 用它补充 Catalog 行可能缺少的 mappings（如 prompt / image 字段）。
    if extra_mappings_source is not None:
        extra = _mappings_from_node_info(extra_mappings_source)
        existing_fields = {m["field"] for m in mappings}
        for m in extra:
            if m["field"] not in existing_fields:
                mappings.append(m)

    revision = str(row.get("workflow_file_hash") or row.get("revision") or "").strip()
    if not revision:
        raise ValueError("Catalog 行缺少 workflow_file_hash")
    return CompilerInput(
        workflow=workflow,
        mappings=mappings,
        revision=revision,
        timeout_sec=clamp_timeout_sec(row.get("timeout_sec")),
        source=kind,
    )


def adapt(
    *,
    registry_spec: dict[str, Any] | None = None,
    catalog_row: dict[str, Any] | None = None,
    catalog_workflow: dict[str, Any] | None = None,
    extra_mappings_source: object = None,
) -> CompilerInput:
    has_reg = registry_spec is not None
    has_cat = catalog_row is not None
    if has_reg == has_cat:
        raise ValueError("adapt 必须且只能提供 Registry 或 Catalog 一路")
    if registry_spec is not None:
        return _adapt_registry(registry_spec)
    assert catalog_row is not None
    return _adapt_catalog(catalog_row, catalog_workflow, extra_mappings_source=extra_mappings_source)
