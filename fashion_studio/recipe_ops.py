"""Compile named canvas recipes into apply_plan payloads."""
from __future__ import annotations

import uuid
from typing import Any

RECIPE_IDS = ("qwen_still", "ref_swap", "look_batch")
_LOOK_ENGINES = frozenset(
    {"aiGenerate", "aiVideoGenerate", "aiTts", "runninghub", "comfyui"}
)


def catalog() -> list[dict[str, str]]:
    return [
        {"id": "qwen_still", "title": "便签 + 内置静帧（少用，不要当默认）", "fires": "no"},
        {"id": "ref_swap", "title": "参考图换装（最多 3 张）", "fires": "no"},
        {"id": "look_batch", "title": "共用参考 Look + 一台引擎", "fires": "no"},
    ]


def _fresh(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


def _int_ids(raw: Any) -> list[int]:
    if raw is None or raw == "":
        return []
    values = raw if isinstance(raw, (list, tuple)) else [raw]
    out: list[int] = []
    for item in values:
        try:
            num = int(item)
        except (TypeError, ValueError):
            continue
        if num > 0:
            out.append(num)
    return out


def _looks(raw: Any) -> list[str]:
    if raw is None or raw == "":
        return ["look 1"]
    if isinstance(raw, str):
        text = raw.replace("\r", "").strip()
        if text.startswith("["):
            import json

            try:
                parsed = json.loads(text)
            except json.JSONDecodeError:
                parsed = None
            if isinstance(parsed, list):
                rows = [str(x or "").replace("\r", "") for x in parsed]
                return rows or ["look 1"]
        parts = [p.strip() for p in text.split("\n") if p.strip()]
        return parts or ["look 1"]
    if isinstance(raw, (list, tuple)):
        rows = [str(x or "").replace("\r", "") for x in raw]
        return rows or ["look 1"]
    return ["look 1"]


def compile_recipe(
    recipe_id: str,
    *,
    prompt: str = "",
    asset_ids: Any = None,
    looks: Any = None,
    engine: str = "",
) -> dict[str, Any]:
    rid = str(recipe_id or "").strip()
    if rid not in RECIPE_IDS:
        return {
            "ok": False,
            "code": "unknown_recipe",
            "message": f"未知 recipe: {rid or '?'}",
        }
    text = str(prompt or "").strip()
    aids = _int_ids(asset_ids)[:3]
    if rid == "qwen_still":
        note_id = _fresh("note")
        gen_id = _fresh("gen")
        return {
            "ok": True,
            "recipe_id": rid,
            "nodes": {"note": note_id, "generate": gen_id},
            "add": [
                {"type": "textNote", "node_id": note_id, "prompt": text},
                {"type": "aiGenerate", "node_id": gen_id, "prompt": text},
            ],
            "connect": [{"source": note_id, "target": gen_id, "kind": "prompt"}],
        }
    if rid == "ref_swap":
        gen_id = _fresh("gen")
        ref_ids: list[str] = []
        adds: list[dict[str, Any]] = []
        count = len(aids) if aids else 2
        for index in range(count):
            nid = _fresh(f"ref{index + 1}")
            ref_ids.append(nid)
            item: dict[str, Any] = {"type": "mediaInput", "node_id": nid}
            if index < len(aids):
                item["asset_id"] = aids[index]
            adds.append(item)
        adds.append({"type": "aiGenerate", "node_id": gen_id, "prompt": text})
        connects = [{"source": rid_, "target": gen_id, "kind": "media"} for rid_ in ref_ids]
        return {
            "ok": True,
            "recipe_id": rid,
            "nodes": {"refs": ref_ids, "generate": gen_id},
            "add": adds,
            "connect": connects,
        }
    engine_type = str(engine or "aiGenerate").strip() or "aiGenerate"
    if engine_type not in _LOOK_ENGINES:
        return {
            "ok": False,
            "code": "unknown_recipe",
            "message": f"Look 引擎须为 {_LOOK_ENGINES} 之一",
        }
    look_id = _fresh("look")
    engine_id = _fresh("engine")
    look_data: dict[str, Any] = {"looks": _looks(looks)}
    if aids:
        look_data["refAssetIds"] = aids
    return {
        "ok": True,
        "recipe_id": rid,
        "nodes": {"look": look_id, "engine": engine_id},
        "add": [
            {"type": "batchLook", "node_id": look_id, "data": look_data},
            {"type": engine_type, "node_id": engine_id},
        ],
        "connect": [{"source": look_id, "target": engine_id, "kind": "media"}],
    }
