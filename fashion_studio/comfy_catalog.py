"""Capability Catalog file store for source=comfyui workflows.

Files live under plugin data ``comfy_workflows/{id}.json``.
Not a second Registry engine.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from comfy_workflow import is_comfy_api_workflow
from extensions.paths import plugin_data_root as _plugin_data_root

PLUGIN_NAME = "fashion_studio"


def plugin_data_root(plugin_name: str | None = None) -> Path:
    return _plugin_data_root(plugin_name or PLUGIN_NAME)


def save_catalog_workflow(app_id: str, workflow: dict[str, Any]) -> tuple[str, str]:
    aid = str(app_id or "").strip()
    if not aid:
        raise ValueError("app_id 必填")
    if not isinstance(workflow, dict) or not workflow:
        raise ValueError("workflow 必须是非空对象")
    if not is_comfy_api_workflow(workflow):
        raise ValueError("workflow 不是合法 Comfy API 格式")
    relpath = f"comfy_workflows/{aid}.json"
    dest = plugin_data_root() / relpath
    dest.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(workflow, ensure_ascii=False, separators=(",", ":"))
    dest.write_text(raw, encoding="utf-8")
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    return relpath, digest


def load_catalog_workflow(relpath: str) -> dict[str, Any]:
    rel = str(relpath or "").strip().replace("\\", "/")
    if not rel or ".." in rel.split("/"):
        raise ValueError("非法 workflow_relpath")
    path = plugin_data_root() / rel
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or not raw:
        raise ValueError("workflow 文件为空")
    return raw
