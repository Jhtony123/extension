"""User-defined canvas node types.

Runtime files live in data/extensions/fashion_studio/custom_node/ so plugin
upgrades (store swap / OTA program tree) do not overwrite them.

The shipped plugin folder custom_node/ only holds schema + README. Any *.json
there (except _*.json) is copied into the data dir once if missing.
"""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from typing import Any

from comfy_policy import clamp_timeout_sec
from extensions.paths import plugin_data_root

PLUGIN_NAME = "fashion_studio"
TYPE_RE = re.compile(r"^[a-z][a-z0-9_]{1,39}$")
FIELD_ID_RE = re.compile(r"^[a-z][a-zA-Z0-9_]{0,31}$")
KINDS = frozenset({"toolbox", "note", "media", "generate"})
FIELD_TYPES = frozenset({"text", "textarea", "select", "image", "int", "float"})
MAX_NODES = 40
MAX_FIELDS = 16

BUILTIN_TYPES = frozenset(
    {
        "mediaInput",
        "mediaOutput",
        "aiGenerate",
        "aiVideoGenerate",
        "aiTts",
        "imageOutput",
        "textNote",
        "imageEdit",
        "runninghub",
        "imageCompare",
        "framePair",
        "videoEdit",
        "resize",
        "combine",
        "gridCrop",
        "gridEditor",
        "cinematic",
        "videoMotion",
        "multiAngleVisual",
        "portraitMaster",
        "poseMaster",
        "textJoin",
        "sceneBrief",
        "batchLook",
        "batchMultiLook",
        "whiteModelMotion",
        "sketchBoard",
        "dataTable",
        "custom",
        "customNode",
        "comfyui",
    }
)

PLUGIN_CUSTOM_DIR = Path(__file__).resolve().parent / "custom_node"


def custom_node_dir() -> Path:
    root = plugin_data_root(PLUGIN_NAME) / "custom_node"
    root.mkdir(parents=True, exist_ok=True)
    return root


def plugin_custom_dir() -> Path:
    return PLUGIN_CUSTOM_DIR


def migrate_shipped_examples() -> None:
    src = plugin_custom_dir()
    dest_root = custom_node_dir()
    if src.is_dir():
        for path in src.glob("*.json"):
            if path.name.startswith("_"):
                continue
            dest = dest_root / path.name
            if dest.exists():
                continue
            try:
                shutil.copy2(path, dest)
            except OSError:
                continue
    _seed_generate_scaffolds(dest_root)


EXAMPLE_SCAFFOLD_TYPES = frozenset(
    {
        "custom_image_generate",
        "custom_video_generate",
        "custom_tts_generate",
    }
)


def _looks_like_example_scaffold(path: Path) -> bool:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    if not isinstance(raw, dict):
        return False
    gen_raw = raw.get("generate")
    gen = gen_raw if isinstance(gen_raw, dict) else {}
    http_raw = gen.get("http")
    http = http_raw if isinstance(http_raw, dict) else {}
    url = str(http.get("url") or "")
    hosts = http.get("allowed_hosts") or []
    if not isinstance(hosts, list):
        hosts = []
    return "api.example.com" in url or any("api.example.com" in str(h) for h in hosts)


def _purge_example_scaffolds(dest_root: Path) -> None:
    for type_id in EXAMPLE_SCAFFOLD_TYPES:
        dest = dest_root / f"{type_id}.json"
        if dest.is_file() and _looks_like_example_scaffold(dest):
            try:
                dest.unlink()
            except OSError:
                continue


def _seed_generate_scaffolds(dest_root: Path) -> None:
    """Keep GENERATE_SCAFFOLDS in schema_doc only; never write example.com types."""
    _purge_example_scaffolds(dest_root)


def preserve_user_custom_nodes() -> None:
    """Copy leftover in-tree overlay / custom_node JSON into data/ without overwriting."""
    try:
        from extensions.preserve_user_data import copy_custom_nodes, merge_overlay_json

        plugin_dir = Path(__file__).resolve().parent
        data_root = plugin_data_root(PLUGIN_NAME)
        merge_overlay_json(plugin_dir, data_root)
        copy_custom_nodes(plugin_dir, data_root)
    except Exception:
        return


def _as_bool(value: Any, default: bool = False) -> bool:
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    text = str(value).strip().lower()
    if text in {"1", "true", "yes", "on"}:
        return True
    if text in {"0", "false", "no", "off"}:
        return False
    return default


def _as_int(value: Any, default: int, lo: int, hi: int) -> int:
    try:
        n = int(value)
    except (TypeError, ValueError):
        n = default
    return max(lo, min(hi, n))


def _parse_fields(raw: Any) -> list[dict[str, Any]]:
    if isinstance(raw, str) and raw.strip():
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError(f"fields JSON 无效: {exc}") from exc
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValueError("fields 必须是数组")
    if len(raw) > MAX_FIELDS:
        raise ValueError(f"fields 最多 {MAX_FIELDS} 项")
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, dict):
            raise ValueError("field 必须是对象")
        fid = str(item.get("id") or "").strip()
        if not FIELD_ID_RE.fullmatch(fid):
            raise ValueError(f"非法 field.id: {fid!r}")
        if fid in seen:
            raise ValueError(f"重复 field.id: {fid}")
        seen.add(fid)
        ftype = str(item.get("type") or "text").strip().lower()
        if ftype not in FIELD_TYPES:
            raise ValueError(f"不支持的 field.type: {ftype}")
        options = item.get("options") or []
        if not isinstance(options, list):
            raise ValueError("field.options 必须是数组")
        clean_opts = [str(x).strip() for x in options if str(x).strip()]
        if ftype == "select" and not clean_opts:
            raise ValueError(f"select 字段 {fid} 需要 options")
        prompt_default = False if ftype == "image" else True
        out.append(
            {
                "id": fid,
                "label": str(item.get("label") or fid).strip() or fid,
                "type": ftype,
                "placeholder": str(item.get("placeholder") or "").strip(),
                "options": clean_opts,
                "prompt": _as_bool(item.get("prompt"), prompt_default),
            }
        )
    return out


def normalize_spec(raw: dict[str, Any]) -> dict[str, Any]:
    type_id = str(raw.get("type") or "").strip()
    if not TYPE_RE.fullmatch(type_id):
        raise ValueError("type 须为小写字母开头的标识，如 brand_look")
    if type_id in BUILTIN_TYPES:
        raise ValueError(f"不能覆盖内置节点类型: {type_id}")
    kind = str(raw.get("kind") or "toolbox").strip().lower()
    if kind not in KINDS:
        raise ValueError("kind 须为 toolbox | note | media | generate")
    if kind == "media":
        media_in = _as_bool(raw.get("media_in"), True)
        media_out = _as_bool(raw.get("media_out"), True)
        prompt_in = _as_bool(raw.get("prompt_in"), False)
        prompt_out = _as_bool(raw.get("prompt_out"), False)
        width, height = 280, 240
    elif kind == "note":
        media_in = _as_bool(raw.get("media_in"), False)
        media_out = _as_bool(raw.get("media_out"), False)
        prompt_in = _as_bool(raw.get("prompt_in"), False)
        prompt_out = _as_bool(raw.get("prompt_out"), True)
        width, height = 260, 180
    elif kind == "generate":
        media_in = _as_bool(raw.get("media_in"), True)
        media_out = _as_bool(raw.get("media_out"), True)
        prompt_in = _as_bool(raw.get("prompt_in"), False)
        prompt_out = _as_bool(raw.get("prompt_out"), False)
        width, height = 300, 340
    else:
        media_in = _as_bool(raw.get("media_in"), False)
        media_out = _as_bool(raw.get("media_out"), False)
        prompt_in = _as_bool(raw.get("prompt_in"), False)
        prompt_out = _as_bool(raw.get("prompt_out"), True)
        width, height = 300, 340
    fields = _parse_fields(raw.get("fields") if raw.get("fields") is not None else raw.get("fields_json"))
    out = {
        "type": type_id,
        "label": str(raw.get("label") or type_id).strip() or type_id,
        "description": str(raw.get("description") or "").strip(),
        "kind": kind,
        "media_in": media_in,
        "media_out": media_out,
        "prompt_in": prompt_in,
        "prompt_out": prompt_out,
        "width": _as_int(raw.get("width"), width, 160, 640),
        "height": _as_int(raw.get("height"), height, 120, 720),
        "fields": fields,
        "prompt_template": str(raw.get("prompt_template") or "").strip(),
    }
    if kind == "generate":
        from comfy_gate import static_gate_generate

        gated = static_gate_generate({**raw, **out})
        out["generate"] = gated["generate"]
        out["revision"] = gated["revision"]
    return out


def default_node_data(spec: dict[str, Any]) -> dict[str, Any]:
    values = {str(f["id"]): "" for f in spec.get("fields") or [] if isinstance(f, dict)}
    data: dict[str, Any] = {
        "handleLayout": "lr",
        "tags": [],
        "custom": True,
        "label": spec.get("label") or spec.get("type"),
        "kind": spec.get("kind") or "toolbox",
        "prompt": "",
        "promptText": "",
        "text": "",
        "fieldValues": values,
        "mediaKind": "image" if spec.get("media_in") or spec.get("media_out") else None,
    }
    if str(spec.get("kind") or "") == "generate":
        gen_raw = spec.get("generate")
        gen: dict[str, Any] = gen_raw if isinstance(gen_raw, dict) else {}
        raw = gen.get("timeout_sec")
        data["timeout_sec"] = clamp_timeout_sec(raw)
        data["status"] = "idle"
        data["provider"] = ""
        data["generateBackend"] = str(gen.get("backend") or "")
        data["acceptsPrompt"] = True
        data["contractVersion"] = 1
        data["promptLocked"] = False
        media = str(gen.get("media") or "").strip().lower()
        if media == "tts":
            data["mediaKind"] = "audio"
        elif media in {"image", "video"}:
            data["mediaKind"] = media
    return data


def _spec_path(type_id: str) -> Path:
    if not TYPE_RE.fullmatch(type_id):
        raise ValueError("非法 type")
    return custom_node_dir() / f"{type_id}.json"


def _read_spec_file(path: Path) -> dict[str, Any] | None:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(raw, dict):
        return None
    try:
        return normalize_spec(raw)
    except ValueError:
        return None


def list_specs() -> list[dict[str, Any]]:
    preserve_user_custom_nodes()
    migrate_shipped_examples()
    rows: list[dict[str, Any]] = []
    for path in sorted(custom_node_dir().glob("*.json")):
        if path.name.startswith("_"):
            continue
        spec = _read_spec_file(path)
        if spec:
            rows.append(spec)
    return rows


def list_type_ids() -> tuple[str, ...]:
    return tuple(s["type"] for s in list_specs())


def get_spec(type_id: str) -> dict[str, Any] | None:
    migrate_shipped_examples()
    tid = str(type_id or "").strip()
    if not TYPE_RE.fullmatch(tid):
        return None
    return _read_spec_file(_spec_path(tid))


def upsert_spec(raw: dict[str, Any]) -> dict[str, Any]:
    spec = normalize_spec(raw)
    existing = list_specs()
    if spec["type"] not in {s["type"] for s in existing} and len(existing) >= MAX_NODES:
        raise ValueError(f"自定义节点最多 {MAX_NODES} 个")
    path = _spec_path(spec["type"])
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(spec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)
    return spec


def delete_spec(type_id: str) -> bool:
    tid = str(type_id or "").strip()
    if not TYPE_RE.fullmatch(tid):
        return False
    path = _spec_path(tid)
    if not path.is_file():
        return False
    path.unlink()
    return True


GENERATE_SCAFFOLDS: list[dict[str, Any]] = [
    {
        "id": "custom_image_generate",
        "label": "自定义生图",
        "aligns_to": "aiGenerate",
        "kind": "generate",
        "media_in": True,
        "media_out": True,
        "prompt_in": True,
        "prompt_out": False,
        "fields": [{"id": "size", "label": "尺寸", "type": "text", "placeholder": "1024*1024", "prompt": False}],
        "generate": {
            "backend": "http_json",
            "media": "image",
            "timeout_sec": 600,
            "allow_model_ids": [],
            "http": {
                "method": "POST",
                "url": "https://api.example.com/v1/images",
                "headers": {"Authorization": "Bearer {{secret}}"},
                "body": {"model": "{{model}}", "prompt": "{{prompt}}", "size": "{{field.size}}"},
                "allowed_hosts": ["api.example.com"],
                "response": {"kind": "url", "json_path": "data.0.url"},
                "poll": None,
            },
        },
    },
    {
        "id": "custom_video_generate",
        "label": "自定义生视频",
        "aligns_to": "aiVideoGenerate",
        "kind": "generate",
        "media_in": True,
        "media_out": True,
        "prompt_in": True,
        "prompt_out": False,
        "fields": [{"id": "duration", "label": "时长秒", "type": "text", "placeholder": "5", "prompt": False}],
        "generate": {
            "backend": "http_json",
            "media": "video",
            "timeout_sec": 1200,
            "allow_model_ids": [],
            "http": {
                "method": "POST",
                "url": "https://api.example.com/v1/videos",
                "headers": {"Authorization": "Bearer {{secret}}"},
                "body": {"model": "{{model}}", "prompt": "{{prompt}}", "duration": "{{field.duration}}"},
                "allowed_hosts": ["api.example.com"],
                "response": {"kind": "url", "json_path": "data.0.url"},
                "poll": {
                    "task_id_path": "data.task_id",
                    "url": "https://api.example.com/v1/videos/{{task_id}}",
                    "status_path": "data.status",
                    "done_values": ["succeeded", "success"],
                    "fail_values": ["failed", "error"],
                    "result_path": "data.url",
                },
            },
        },
    },
    {
        "id": "custom_tts_generate",
        "label": "自定义语音合成",
        "aligns_to": "aiTts",
        "kind": "generate",
        "media_in": True,
        "media_out": True,
        "prompt_in": True,
        "prompt_out": False,
        "fields": [{"id": "voice", "label": "音色", "type": "text", "placeholder": "默认音色", "prompt": False}],
        "generate": {
            "backend": "http_json",
            "media": "tts",
            "timeout_sec": 300,
            "allow_model_ids": [],
            "http": {
                "method": "POST",
                "url": "https://api.example.com/v1/audio/speech",
                "headers": {"Authorization": "Bearer {{secret}}"},
                "body": {"model": "{{model}}", "input": "{{prompt}}", "voice": "{{field.voice}}"},
                "allowed_hosts": ["api.example.com"],
                "response": {"kind": "url", "json_path": "data.url"},
                "poll": None,
            },
        },
    },
]


def schema_doc() -> dict[str, Any]:
    path = PLUGIN_CUSTOM_DIR / "_schema.json"
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("custom_node/_schema.json 必须是对象")
    raw_notes = raw.get("notes")
    notes: dict[str, Any] = dict(raw_notes) if isinstance(raw_notes, dict) else {}
    raw["notes"] = {
        "type": "小写字母开头 [a-z0-9_]，不可与内置节点重名",
        "kind": "toolbox=提示词工具箱; note=文本备注; media=素材占位; generate=生成（comfyui=本机 Comfy；model_bus=已绑定模型；http_json=自定义 HTTP）",
        "generate": "backend=comfyui|model_bus|http_json；media=image|video|tts；节点外观按 media 对齐预置生图/生视频/TTS，不是 Comfy 导入壳",
        "http_json": "仅 https；host ∈ allowed_hosts ∪ 插件 allowed_domains；密钥走模型 secret_slot；变量 {{prompt}} {{model}} {{secret}} {{endpoint}} {{field.id}}",
        "storage": "data/extensions/fashion_studio/custom_node/{type}.json",
        "run_authority": "user_only 只约束 Run（禁止 start_job / 点生成），不约束 Author upsert",
        **notes,
    }
    raw["scaffolds"] = GENERATE_SCAFFOLDS
    return raw
