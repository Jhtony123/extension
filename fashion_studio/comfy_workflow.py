"""Parse ComfyUI API-format workflow JSON into editable input candidates.

UI-format graphs (nodes/links arrays) are rejected — only Save (API Format).
Internal links ``[nodeId, slot]`` are not editable candidates.
"""
from __future__ import annotations

import re
from typing import Any

_SELECT_KEYS = frozenset(
    {
        "ckpt_name",
        "lora_name",
        "unet_name",
        "vae_name",
        "control_net_name",
    }
)


def is_internal_link(value: object) -> bool:
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        return False
    node_id, slot = value[0], value[1]
    if not isinstance(node_id, (str, int)):
        return False
    return isinstance(slot, int) and not isinstance(slot, bool)


def is_comfy_api_workflow(raw: object) -> bool:
    if not isinstance(raw, dict) or not raw:
        return False
    if "nodes" in raw and isinstance(raw.get("nodes"), list):
        return False
    for node_id, node in raw.items():
        if str(node_id).startswith("_"):
            continue
        if not isinstance(node, dict):
            return False
        if "class_type" not in node:
            return False
        inputs = node.get("inputs")
        if inputs is not None and not isinstance(inputs, dict):
            return False
    return True


def reject_ui_format_reason(raw: object) -> str | None:
    if is_comfy_api_workflow(raw):
        return None
    if isinstance(raw, dict) and isinstance(raw.get("nodes"), list):
        return "请另存为 Comfy API 格式（Save (API Format)），不能只用 UI 格式 JSON。"
    return "不是合法的 Comfy API 格式 workflow（顶层须为 nodeId → {class_type, inputs}）。"


_FILE_WIDGET = re.compile(r"^(file|path|filename|src|url)$")


def _compact_class(class_type: str) -> str:
    return re.sub(r"_", "", str(class_type or "").lower())


def _is_load_video_node(class_type: str) -> bool:
    compact = _compact_class(class_type)
    return "loadvideo" in compact and "videocombine" not in compact


def _is_load_audio_node(class_type: str) -> bool:
    return "loadaudio" in _compact_class(class_type)


def is_media_loader_node(class_type: str) -> bool:
    """LoadImage / LoadAudio / VHS_LoadVideo 等参考素材入口节点。"""
    return media_loader_kind(class_type) is not None


def media_loader_kind(class_type: str) -> str | None:
    compact = _compact_class(class_type)
    if "loadimage" in compact:
        return "image"
    if "loadaudio" in compact:
        return "audio"
    if "loadvideo" in compact and "videocombine" not in compact:
        return "video"
    return None


def media_kind_for_input(field_name: str, class_type: str = "") -> str | None:
    """Widget / consumer 输入键的参考素材种类（含 MiniMax ref_images.ref_image_N）。"""
    name = str(field_name or "").lower()
    tail = name.rsplit(".", 1)[-1]
    if tail.startswith("ref_image") or name.startswith("ref_images"):
        return "image"
    if tail.startswith("ref_video") or name.startswith("ref_videos"):
        return "video"
    if tail.startswith("ref_audio") or name.startswith("ref_audios"):
        return "audio"
    return _media_control(field_name, class_type)


def _media_control(field_name: str, class_type: str) -> str | None:
    name = str(field_name or "").lower()
    ct = str(class_type or "").lower()
    base = re.sub(r"_\d+$", "", name)
    if base in {"image", "img"}:
        return "image"
    if any(x in ct for x in ("videocombine", "createvideo", "savevideo")):
        pass
    elif name.startswith("ref_video") or re.match(
        r"^(video|movie|animation)(_path|_file)?(_\d+)?$", name
    ):
        return "video"
    elif _is_load_video_node(ct) and (
        _FILE_WIDGET.match(name) or re.search(r"video|movie|animation", name)
    ):
        return "video"
    if name.startswith("ref_audio") or re.match(
        r"^(audio|sound|wav|music)(_path|_file)?(_\d+)?$", name
    ):
        return "audio"
    if _is_load_audio_node(ct) and (
        _FILE_WIDGET.match(name) or re.search(r"audio|sound|wav|music", name)
    ):
        return "audio"
    return None


def _suggested_control(field_name: str, value: object, class_type: str) -> str:
    name = str(field_name or "")
    media = _media_control(name, class_type)
    if media:
        return media
    if name in _SELECT_KEYS or name.startswith("clip_name"):
        return "select"
    if isinstance(value, bool):
        return "select"
    if isinstance(value, int) and not isinstance(value, bool):
        return "int"
    if isinstance(value, float):
        return "float"
    text = str(value) if value is not None else ""
    if "CLIPText" in str(class_type or "") or len(text) > 80:
        return "textarea"
    return "text"


def parse_editable_candidates(workflow: dict) -> list[dict[str, Any]]:
    if not is_comfy_api_workflow(workflow):
        return []
    out: list[dict[str, Any]] = []
    for node_id, node in workflow.items():
        if str(node_id).startswith("_") or not isinstance(node, dict):
            continue
        class_type = str(node.get("class_type") or "")
        meta = node.get("_meta")
        title = ""
        if isinstance(meta, dict):
            title = str(meta.get("title") or "").strip()
        inputs = node.get("inputs")
        if not isinstance(inputs, dict):
            continue
        for key, value in inputs.items():
            if is_internal_link(value):
                continue
            row = {
                "nodeId": str(node_id),
                "fieldName": str(key),
                "classType": class_type,
                "value": value,
                "suggestedControl": _suggested_control(str(key), value, class_type),
            }
            if title:
                row["title"] = title
            out.append(row)
    return out
