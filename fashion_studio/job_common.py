"""Shared helpers for Fashion Studio Job modules."""
from __future__ import annotations

import base64
import json
import mimetypes
import uuid
from pathlib import Path
from typing import Any

from extensions.paths import plugin_data_root, plugin_files_dir
from providers import ReferenceMedia, VideoMediaItem
from storage import get_asset, insert_asset, stamp_derived_asset_library

_PLUGIN_DIR = Path(__file__).resolve().parent

PLUGIN_NAME = "fashion_studio"

_CANONICAL_GENERATION_MODULES = {
    "edit": "ai_generate",
    "video": "ai_video_generate",
    "tts": "ai_tts",
}


def _provider_block_from_config(raw: dict[str, Any], key: str) -> dict[str, Any]:
    block = raw.get(key)
    if not isinstance(block, dict):
        extras = raw.get("extras") or {}
        block = extras.get(key) if isinstance(extras, dict) else None
    return dict(block) if isinstance(block, dict) else {}


def _with_plugin_default(block: dict[str, Any], media: str) -> dict[str, Any]:
    patched = dict(block) if block else {}
    try:
        from providers.channel_bridge import canvas_default_provider

        name = canvas_default_provider(media)  # type: ignore[arg-type]
        if name:
            patched["default"] = name
    except Exception:  # noqa: BLE001
        pass
    return patched


def _load_provider_block(key: str, media: str) -> dict[str, Any]:
    cfg_path = _PLUGIN_DIR / "config.json"
    raw: dict[str, Any] = {}
    try:
        parsed = json.loads(cfg_path.read_text(encoding="utf-8"))
        if isinstance(parsed, dict):
            raw = parsed
    except (OSError, json.JSONDecodeError):
        raw = {}
    return _with_plugin_default(_provider_block_from_config(raw, key), media)


def _load_image_provider_block() -> dict[str, Any]:
    return _load_provider_block("image_provider", "image")


def _load_video_provider_block() -> dict[str, Any]:
    return _load_provider_block("video_provider", "video")


def _as_dict(value: Any) -> dict[str, Any]:
    """Narrow unknown JSON values to dict for type-checkers."""
    return value if isinstance(value, dict) else {}


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _as_node_info_json(params: dict[str, Any]) -> str | None:
    raw = params.get("node_info_json")
    if raw is None:
        raw = params.get("nodeInfoList")
    if raw is None:
        return None
    if isinstance(raw, str):
        return raw
    if isinstance(raw, list):
        return json.dumps(raw, ensure_ascii=False)
    return str(raw)


def look_order_tag(look_index: int) -> str:
    """1-based tag so AI / library can sort look outputs (look1, look2…)."""
    return f"look{int(look_index) + 1}"


_LOOK_NODE_TYPES = frozenset({"batchLook", "batchMultiLook"})
_DEFAULT_LOOK_LABELS = frozenset(
    {"single-look批量生成", "multi-look批量生成", "批量生图"}
)


def _safe_name_token(text: str, *, limit: int = 24) -> str:
    chars: list[str] = []
    for ch in str(text or "").strip():
        if ch.isalnum() or ch in "-_" or "\u4e00" <= ch <= "\u9fff":
            chars.append(ch)
        elif ch.isspace() and chars and chars[-1] != "_":
            chars.append("_")
    return "".join(chars).strip("_")[:limit].rstrip("_")


def look_node_name_token(nodes: list[Any], source_id: str) -> str:
    """Which Look node: custom title when unique, otherwise Look1 / Look2…"""
    sid = str(source_id or "").strip()
    looks = [
        node
        for node in nodes
        if isinstance(node, dict) and str(node.get("type") or "") in _LOOK_NODE_TYPES
    ]
    if not sid or not looks:
        return ""
    labels: list[str] = []
    for node in looks:
        raw_data = node.get("data")
        data: dict[str, Any] = raw_data if isinstance(raw_data, dict) else {}
        raw = str(data.get("label") or "").strip()
        token = "" if raw in _DEFAULT_LOOK_LABELS else _safe_name_token(raw)
        labels.append(token)
    try:
        ordinal = next(
            i + 1 for i, node in enumerate(looks) if str(node.get("id") or "") == sid
        )
    except StopIteration:
        return ""
    label = labels[ordinal - 1]
    if label and labels.count(label) == 1:
        return label
    if label:
        return f"{label}{ordinal}"
    return f"Look{ordinal}"


_GENERATOR_BY_TYPE = {
    "comfyui": "ComfyUI",
    "aiGenerate": "图片",
    "aiVideoGenerate": "视频",
    "aiTts": "语音",
    "runninghub": "RunningHub",
    "imageEdit": "图片编辑",
}


def generator_name_token(node_type: str, label: str = "") -> str:
    """Engine name in look filenames: the node's own title, else its type."""
    token = _safe_name_token(label)
    if token:
        return token
    key = str(node_type or "").strip()
    if not key:
        return ""
    mapped = _GENERATOR_BY_TYPE.get(key)
    if mapped:
        return mapped
    return _safe_name_token(key)


def look_asset_title(
    filename: str,
    look_index: int | None,
    node_token: str = "",
    generator: str = "",
) -> str | None:
    """Display name: Look node, generator, look row, then the file stem."""
    if look_index is None or look_index < 0:
        return None
    stem = Path(str(filename or "")).stem or Path(str(filename or "")).name
    if not stem:
        return None
    bits = [
        bit
        for bit in (
            _safe_name_token(node_token),
            _safe_name_token(generator),
            look_order_tag(look_index),
        )
        if bit
    ]
    if not bits:
        return stem
    prefix = "_".join(bits)
    low = stem.lower()
    head = prefix.lower()
    if low == head or low.startswith(f"{head}_"):
        return stem
    return f"{prefix}_{stem}"


def look_disk_filename(
    filename: str,
    look_index: int | None,
    node_token: str = "",
    generator: str = "",
) -> str | None:
    """On-disk name: ``{Look节点}_{生成器}_{lookN}_{原名}{后缀}``."""
    titled = look_asset_title(filename, look_index, node_token, generator)
    if not titled:
        return None
    safe = _safe_name_token(titled, limit=80) or titled
    suffix = Path(str(filename or "")).suffix
    if not suffix or len(suffix) > 8 or any(ch in suffix for ch in '<>:"/\\|?*'):
        return safe
    if safe.lower().endswith(suffix.lower()):
        return safe
    return f"{safe}{suffix}"


def apply_look_output_name(
    path: Path,
    filename: str,
    ai_metadata: object,
) -> tuple[Path, str, str | None]:
    """Rename a look output in place. Returns path, filename, and display title."""
    idx, token, generator = _look_title_parts(ai_metadata)
    title = look_asset_title(filename, idx, token, generator)
    new_name = look_disk_filename(filename, idx, token, generator)
    current = path if path.is_file() else Path(filename)
    leaf = Path(str(filename or "")).name or current.name
    if not new_name or not current.is_file() or current.name == new_name:
        return current, new_name or leaf, title
    dest = current.with_name(new_name)
    if dest.exists():
        stem = Path(new_name).stem
        suffix = Path(new_name).suffix
        n = 2
        while dest.exists() and n < 100:
            dest = current.with_name(f"{stem}_{n}{suffix}")
            n += 1
        title = dest.stem
    try:
        current.rename(dest)
    except OSError:
        return current, leaf, title
    return dest, dest.name, title or dest.stem


def _look_title_parts(raw: object) -> tuple[int | None, str, str]:
    meta = raw
    if isinstance(meta, str):
        try:
            meta = json.loads(meta)
        except (TypeError, ValueError, json.JSONDecodeError):
            return None, "", ""
    if not isinstance(meta, dict):
        return None, "", ""
    gen = meta.get("generation")
    if not isinstance(gen, dict):
        return None, "", ""
    idx = _parse_look_index(gen.get("lookIndex"))
    source = str(gen.get("batchLookSourceId") or "").strip()
    raw_canvas = gen.get("canvasId")
    if isinstance(raw_canvas, bool) or not isinstance(raw_canvas, (int, float, str)):
        canvas_id = 0
    else:
        try:
            canvas_id = int(raw_canvas)
        except (TypeError, ValueError):
            canvas_id = 0
    token = ""
    if source and canvas_id > 0:
        token = _look_node_token_from_canvas(canvas_id, source)
    node_type = str(gen.get("nodeType") or "").strip()
    label = str(gen.get("nodeLabel") or "").strip()
    node_id = str(gen.get("nodeId") or "").strip()
    if not label and canvas_id > 0 and node_id:
        label = _node_label_from_canvas(canvas_id, node_id)
    return idx, token, generator_name_token(node_type, label)


def _look_node_token_from_canvas(canvas_id: int, source_id: str) -> str:
    try:
        from canvas_ops import get_canvas_row, parse_flow

        row = get_canvas_row(int(canvas_id))
        if not row:
            return ""
        doc = parse_flow(row.get("flow_json"))
        nodes = doc.get("nodes") if isinstance(doc, dict) else None
        if not isinstance(nodes, list):
            return ""
        return look_node_name_token(nodes, source_id)
    except Exception:
        return ""


def _node_label_from_canvas(canvas_id: int, node_id: str) -> str:
    try:
        from canvas_ops import get_canvas_row, parse_flow

        row = get_canvas_row(int(canvas_id))
        if not row:
            return ""
        doc = parse_flow(row.get("flow_json"))
        nodes = doc.get("nodes") if isinstance(doc, dict) else None
        if not isinstance(nodes, list):
            return ""
        node = next(
            (
                item
                for item in nodes
                if isinstance(item, dict) and str(item.get("id") or "") == str(node_id)
            ),
            None,
        )
        if not isinstance(node, dict):
            return ""
        raw_data = node.get("data")
        data = raw_data if isinstance(raw_data, dict) else {}
        return str(data.get("label") or "").strip()
    except Exception:
        return ""


def _parse_look_index(raw: object) -> int | None:
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        return raw if raw >= 0 else None
    text = str(raw).strip()
    if not text:
        return None
    try:
        n = int(text)
    except (TypeError, ValueError):
        return None
    return n if n >= 0 else None


def look_fields_from_canvas_node(params: dict[str, Any]) -> dict[str, Any]:
    """Read batchLookIndex from the live canvas node when recall params omit it."""
    if _parse_look_index(
        params.get("batch_look_index")
        if params.get("batch_look_index") is not None
        else params.get("batchLookIndex")
    ) is not None:
        return {}
    cid = params.get("canvas_id")
    nid = str(params.get("canvas_node_id") or params.get("node_id") or "").strip()
    if cid in (None, "") or not nid:
        return {}
    try:
        canvas_id = int(cid)
    except (TypeError, ValueError):
        return {}
    try:
        from canvas_ops import get_canvas_row, parse_flow

        row = get_canvas_row(canvas_id)
        if not row:
            return {}
        doc = parse_flow(row.get("flow_json"))
        nodes = doc.get("nodes") if isinstance(doc, dict) else None
        if not isinstance(nodes, list):
            return {}
        node = next(
            (
                item
                for item in nodes
                if isinstance(item, dict) and str(item.get("id") or "") == nid
            ),
            None,
        )
        if not node:
            return {}
        raw_data = node.get("data")
        data = raw_data if isinstance(raw_data, dict) else {}
        out: dict[str, Any] = {}
        idx = _parse_look_index(data.get("batchLookIndex"))
        if idx is not None:
            out["batch_look_index"] = idx
        src = str(data.get("batchLookSourceId") or "").strip()
        if src:
            out["batch_look_source_id"] = src
        return out
    except Exception:
        return {}


def _with_look_tag(tags: list[str] | None, look_index: int | None) -> list[str]:
    out = [str(t).strip() for t in (tags or []) if str(t).strip()]
    if look_index is None or look_index < 0:
        return out
    token = look_order_tag(look_index)
    if token not in out:
        out.append(token)
    return out


def _build_asset_generation(
    params: dict[str, Any],
    *,
    node_type: str | None = None,
    prompt: str | None = None,
    params_snap: dict[str, Any] | None = None,
    source_asset_ids: list[int] | None = None,
    tags: list[str] | None = None,
    remote_url: str | None = None,
    remote_task_id: str | None = None,
    media_kind: str | None = None,
    **legacy: Any,
) -> dict[str, Any]:
    """Build ai_metadata with nested ``generation`` snapshot (+ legacy flat keys)."""
    filled = dict(params)
    for key, value in look_fields_from_canvas_node(params).items():
        if filled.get(key) in (None, ""):
            filled[key] = value
    params = filled
    gen: dict[str, Any] = {}
    nt = str(
        node_type
        or params.get("node_type")
        or params.get("canvas_node_type")
        or ""
    ).strip()
    if nt:
        gen["nodeType"] = nt
    nid = str(params.get("canvas_node_id") or params.get("node_id") or "").strip()
    if nid:
        gen["nodeId"] = nid
    label = str(params.get("node_label") or "").strip()
    if label:
        gen["nodeLabel"] = label
    cid = params.get("canvas_id")
    try:
        if cid is not None and str(cid).strip() != "":
            gen["canvasId"] = int(cid)
    except (TypeError, ValueError):
        pass
    ptxt = prompt if prompt is not None else params.get("prompt")
    if ptxt is not None and str(ptxt).strip():
        gen["prompt"] = str(ptxt)
    sys_p = params.get("system_prompt")
    if sys_p is None:
        sys_p = params.get("systemPrompt")
    if sys_p is not None and str(sys_p).strip():
        gen["systemPrompt"] = str(sys_p)
    look_idx = params.get("batch_look_index")
    if look_idx is None:
        look_idx = params.get("batchLookIndex")
    try:
        if look_idx is not None and str(look_idx).strip() != "":
            li = int(look_idx)
            if li >= 0:
                gen["lookIndex"] = li
    except (TypeError, ValueError):
        pass
    src = str(
        params.get("batch_look_source_id") or params.get("batchLookSourceId") or ""
    ).strip()
    if src:
        gen["batchLookSourceId"] = src
    bt = str(
        params.get("batch_look_type") or params.get("batchLookType") or ""
    ).strip()
    if bt:
        gen["batchLookType"] = bt

    snap: dict[str, Any] = dict(params_snap or {})
    extra = params.get("extra_params")
    if isinstance(extra, dict):
        for key, val in extra.items():
            if val is None or key in snap:
                continue
            snap[str(key)] = val
    for key, dest in (
        ("provider", "provider"),
        ("model", "model"),
        ("size", "size"),
        ("resolution", "resolution"),
        ("aspect", "aspect"),
        ("quality", "quality"),
        ("seed", "seed"),
        ("mode", "mode"),
        ("duration", "duration"),
        ("ratio", "ratio"),
        ("voice", "voice"),
        ("webapp_id", "webappId"),
        ("webappId", "webappId"),
    ):
        if dest in snap:
            continue
        val = params.get(key)
        if val is None or str(val).strip() == "":
            continue
        snap[dest] = val
    if snap:
        gen["params"] = snap

    ids = source_asset_ids
    if ids is None:
        try:
            ids = _parse_asset_ids(params.get("asset_ids") or params.get("source_asset_ids"))
        except Exception:
            ids = None
    if ids:
        gen["sourceAssetIds"] = [int(x) for x in ids if int(x) > 0]

    meta: dict[str, Any] = {k: v for k, v in legacy.items() if v is not None}
    if remote_url:
        meta["remote_url"] = remote_url
    if remote_task_id:
        meta["remote_task_id"] = remote_task_id
    if media_kind:
        meta["media_kind"] = media_kind
    if gen:
        meta["generation"] = gen
        if "prompt" in gen:
            meta.setdefault("prompt", gen["prompt"])
        if "nodeType" in gen:
            meta.setdefault("module", gen["nodeType"])
        pparams = gen.get("params")
        if isinstance(pparams, dict):
            if pparams.get("provider"):
                meta.setdefault("provider", pparams["provider"])
            if pparams.get("model"):
                meta.setdefault("model", pparams["model"])
        if gen.get("sourceAssetIds"):
            meta.setdefault("source_asset_ids", gen["sourceAssetIds"])
    look_i = gen.get("lookIndex") if isinstance(gen.get("lookIndex"), int) else None
    stamped = _with_look_tag(tags, look_i if isinstance(look_i, int) else None)
    if stamped:
        meta["tags"] = stamped
    cid = gen.get("canvasId")
    if cid is not None:
        meta, _ = stamp_derived_asset_library(
            meta,
            canvas_id=cid,
            assign_group=False,
        )
    return meta


def _extract_actual_prompt(raw: dict[str, Any], fallback: str) -> str:
    """从 API raw_response 尽力提取增强后的 prompt。"""
    if not isinstance(raw, dict):
        return fallback
    output = _as_dict(raw.get("output"))
    for key in ("actual_prompt", "orig_prompt", "prompt"):
        val = output.get(key)
        if isinstance(val, str) and val.strip():
            # actual_prompt 优先
            if key == "actual_prompt":
                return val.strip()
    # 嵌套 usage / results
    for key in ("actual_prompt", "prompt_extended", "extended_prompt"):
        val = raw.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    # choices message text
    try:
        content = output["choices"][0]["message"]["content"]
        if isinstance(content, list):
            for part in content:
                if isinstance(part, dict) and isinstance(part.get("text"), str):
                    text = part["text"].strip()
                    if text and text != fallback:
                        return text
    except (KeyError, IndexError, TypeError):
        pass
    return fallback


def _fashion_prompt_extend(prompt: str) -> str:
    """当 API 未回传 actual_prompt 时的电商域扩展（仍会在出图时启用 prompt_extend）。"""
    base = (prompt or "").strip()
    if not base:
        return base
    suffix = (
        " 专业电商女装摄影成片，真实面料纹理与缝线细节清晰，柔和均匀棚光或自然侧光，"
        "色彩准确无偏色，构图干净突出服装主体，高清锐利，无水印无文字无畸变肢体。"
    )
    if "电商" in base and len(base) >= 80:
        return base
    return f"{base.rstrip('。.')}。{suffix.strip()}"


def _canonical_generation_module(module: str) -> str:
    m = str(module or "").strip()
    return _CANONICAL_GENERATION_MODULES.get(m, m)


def _parse_task_row_id(params: dict[str, Any], *keys: str) -> int | None:
    for key in keys:
        raw = params.get(key)
        if raw is None or str(raw).strip() == "":
            continue
        try:
            return int(raw)
        except (TypeError, ValueError):
            return None
    return None


def _insert_probed_asset(
    *,
    local_path: str | Path,
    filename: str,
    file_path: str,
    mime_type: str | None = None,
    width: int | None = None,
    height: int | None = None,
    **fields: Any,
) -> int:
    """已知本地文件时探测元数据并入库。"""
    from media_probe import probe_media_file

    path = Path(local_path)
    try:
        resolved = path.expanduser().resolve()
    except OSError:
        resolved = path
    extra = dict(fields)
    if "ai_metadata" not in extra and extra.get("generation") is not None:
        extra["ai_metadata"] = extra.pop("generation")
    else:
        extra.pop("generation", None)
    if "storage_mode" not in extra:
        extra["storage_mode"] = "owned"
    if "source" not in extra:
        extra["source"] = "ai_generated"
    if not str(extra.get("title") or "").strip():
        idx, node_token, generator = _look_title_parts(extra.get("ai_metadata"))
        titled = look_asset_title(filename, idx, node_token, generator)
        if titled:
            extra["title"] = titled
    renamed, filename, auto_title = apply_look_output_name(
        resolved if resolved.is_file() else path,
        filename,
        extra.get("ai_metadata"),
    )
    if renamed.is_file():
        resolved = renamed
        path = renamed
        new_abs = str(renamed.resolve())
        old_abs = ""
        try:
            if str(file_path or "").strip():
                old_abs = str(Path(file_path).expanduser().resolve())
        except OSError:
            old_abs = ""
        if old_abs != new_abs:
            file_path = new_abs
            extra["origin_path"] = new_abs
    if auto_title and not str(extra.get("title") or "").strip():
        extra["title"] = auto_title
    if not str(extra.get("origin_path") or "").strip() and resolved.is_file():
        extra["origin_path"] = str(resolved)
    stored_fp = str(file_path or "")
    if (not stored_fp or not Path(stored_fp).is_absolute()) and resolved.is_file():
        stored_fp = str(resolved)
    mime = mime_type or mimetypes.guess_type(filename or path.name)[0]
    probe = probe_media_file(path)
    aid = insert_asset(
        filename=filename,
        file_path=stored_fp,
        mime_type=probe.mime_type or mime,
        media_kind=probe.media_kind,
        width=probe.width if probe.width is not None else width,
        height=probe.height if probe.height is not None else height,
        duration_ms=probe.duration_ms,
        codec=probe.codec,
        **extra,
    )
    if probe.media_kind == "video":
        try:
            from job_assets import enrich_asset_probe
            enrich_asset_probe(int(aid))
        except Exception:
            pass
    return aid


def _resolve_asset_local_path(asset: dict[str, Any]) -> Path | None:
    """Resolve asset to an existing local file (link origin or plugin copy)."""
    from asset_link import resolve_fs_asset_path

    return resolve_fs_asset_path(asset)


def _ref_from_asset(asset: dict[str, Any]) -> str:
    """将本地素材转为 Provider 可用的参考 URL。

    仅图片读入 data URL。视频/音频返回 ``file://`` 路径占位，避免在
    provider.validate 拒绝前把大文件整段 base64 进内存。
    """
    from asset_link import resolve_fs_asset_path
    from media_types import guess_media_kind

    file_path = str(asset.get("file_path") or "").strip()
    if not file_path:
        return ""
    if file_path.startswith(("http://", "https://", "data:", "file:")):
        return file_path
    path = resolve_fs_asset_path(asset)
    if path is None:
        path = Path(file_path)
    if not path.is_file():
        root = plugin_data_root(PLUGIN_NAME)
        candidates = [
            root / file_path,
            root / "uploads" / Path(file_path).name,
            plugin_files_dir(PLUGIN_NAME) / Path(file_path).name,
            root / "files" / Path(file_path).name,
        ]
        hit = next((p for p in candidates if p.is_file()), None)
        if hit is None:
            return file_path
        path = hit
    mime = asset.get("mime_type") or mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    mime_s = str(mime).split(";")[0].strip().lower()
    kind = str(asset.get("media_kind") or "").strip().lower()
    if kind not in ("image", "video", "audio"):
        kind = guess_media_kind(str(asset.get("filename") or path.name), mime_s) or ""
    # Only images are materialised for I2I providers; A/V stay lightweight.
    if kind in ("video", "audio") or (
        kind != "image" and not mime_s.startswith("image/")
    ):
        return path.resolve().as_uri()
    from media_types import bytes_for_model_image

    raw, _fname, out_mime = bytes_for_model_image(
        path,
        filename=str(asset.get("filename") or path.name),
        mime=mime_s or str(mime),
    )
    b64 = base64.b64encode(raw).decode("ascii")
    return f"data:{out_mime};base64,{b64}"


def _generate_dest_dir(canvas_id: Any = None) -> Path:
    from library_paths import resolve_generate_dir

    return resolve_generate_dir(canvas_id)


def _save_generated_image(image_url: str, *, canvas_id: Any = None) -> tuple[str, str]:
    """保存生成图到画布文件夹或 _inbox。"""
    files_root = _generate_dest_dir(canvas_id)
    files_root.mkdir(parents=True, exist_ok=True)
    filename = f"gen_{uuid.uuid4().hex}.png"
    dest = files_root / filename

    if image_url.startswith("data:"):
        try:
            header, b64 = image_url.split(",", 1)
            raw = base64.b64decode(b64)
            if "jpeg" in header or "jpg" in header:
                filename = filename.replace(".png", ".jpg")
                dest = files_root / filename
            dest.write_bytes(raw)
        except Exception:
            dest.write_text(image_url, encoding="utf-8")
    elif image_url.startswith(("http://", "https://")):
        try:
            import httpx

            resp = httpx.get(image_url, timeout=120)
            resp.raise_for_status()
            ctype = resp.headers.get("content-type", "")
            if "jpeg" in ctype or "jpg" in ctype:
                filename = filename.replace(".png", ".jpg")
                dest = files_root / filename
            elif "webp" in ctype:
                filename = filename.replace(".png", ".webp")
                dest = files_root / filename
            dest.write_bytes(resp.content)
        except Exception:
            dest.write_text(image_url, encoding="utf-8")
    else:
        src = Path(image_url)
        if src.is_file():
            dest.write_bytes(src.read_bytes())
            filename = src.name
            dest = files_root / filename
        else:
            dest.write_text(image_url, encoding="utf-8")

    return dest.name, str(dest)


def _save_generated_video(video_url: str, *, canvas_id: Any = None) -> tuple[str, str]:
    """下载远程视频到画布文件夹或 _inbox。"""
    files_root = _generate_dest_dir(canvas_id)
    files_root.mkdir(parents=True, exist_ok=True)
    filename = f"vgen_{uuid.uuid4().hex}.mp4"
    dest = files_root / filename

    if video_url.startswith(("http://", "https://")):
        import httpx

        resp = httpx.get(video_url, timeout=300, follow_redirects=True)
        resp.raise_for_status()
        ctype = resp.headers.get("content-type", "")
        if "webm" in ctype:
            filename = filename.replace(".mp4", ".webm")
            dest = files_root / filename
        dest.write_bytes(resp.content)
        return dest.name, str(dest)

    src = Path(video_url)
    if src.is_file():
        dest.write_bytes(src.read_bytes())
        return dest.name, str(dest)
    raise ValueError("结果链接失效或下载失败，请重试")


def _guess_rh_output_kind(url: str, content_type: str = "") -> str | None:
    """Classify RH output URL as image|video|audio, or None for sidecar files."""
    from providers.runninghub_client import classify_rh_output

    return classify_rh_output(url, content_type=content_type)


def _rh_saved_file_is_usable(path: str | Path) -> bool:
    """Reject JSON/HTML/URL-text leftovers that were saved with a media extension."""
    dest = Path(path)
    try:
        if not dest.is_file() or dest.stat().st_size < 8:
            return False
        raw = dest.read_bytes()[:96]
    except OSError:
        return False
    head = raw.lstrip()
    if head.startswith((b"{", b"[", b"<", b"http://", b"https://", b"data:")):
        return False
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return True
    stripped = text.lstrip()
    return not stripped.startswith(("http://", "https://", "data:"))


def _save_rh_output(remote_url: str, *, canvas_id: Any = None) -> tuple[str, str, str] | None:
    """Save RH remote output; returns (filename, abs_path, media_kind) or None."""
    kind = _guess_rh_output_kind(remote_url)
    if kind is None:
        return None
    if kind != "video" and str(remote_url).startswith(("http://", "https://")):
        try:
            import httpx

            head = httpx.head(str(remote_url), timeout=30, follow_redirects=True)
            kind = _guess_rh_output_kind(
                remote_url, head.headers.get("content-type", "")
            )
        except Exception:  # noqa: BLE001
            pass
        if kind is None:
            return None
    if kind == "video":
        fname, fpath = _save_generated_video(remote_url, canvas_id=canvas_id)
    else:
        fname, fpath = _save_generated_image(remote_url, canvas_id=canvas_id)
        kind = kind or "image"
    if not _rh_saved_file_is_usable(fpath):
        try:
            Path(fpath).unlink(missing_ok=True)
        except OSError:
            pass
        return None
    fname, fpath, kind = _align_saved_media(Path(fpath), kind)
    return fname, fpath, kind


def _align_saved_media(path: Path, kind: str) -> tuple[str, str, str]:
    """Rename a download whose bytes are not the extension we guessed."""
    from media_types import sniff_media_header

    try:
        raw = path.read_bytes()[:64]
    except OSError:
        return path.name, str(path), kind
    sniffed = sniff_media_header(raw)
    if not sniffed:
        return path.name, str(path), kind
    sniff_kind, suffix, _mime = sniffed
    dest = path
    if path.suffix.lower() != suffix:
        dest = path.with_suffix(suffix)
        if dest.exists() and dest.resolve() != path.resolve():
            dest = path.with_name(f"{path.stem}_{suffix[1:]}{suffix}")
        path.replace(dest)
    return dest.name, str(dest), sniff_kind


def _parse_video_media(raw: Any) -> list[VideoMediaItem]:
    if not raw:
        return []
    if not isinstance(raw, list):
        raw = [raw]
    out: list[VideoMediaItem] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        typ = str(item.get("type") or "").strip()
        url = str(item.get("url") or "").strip()
        aid_raw = item.get("asset_id")
        aid: int | None = None
        try:
            if aid_raw is not None and str(aid_raw).strip() != "":
                aid = int(aid_raw)
        except (TypeError, ValueError):
            aid = None
        # Prefer local file from asset library for DashScope upload / data URI.
        if aid is not None and aid > 0:
            asset = get_asset(aid)
            if asset:
                local = _resolve_asset_local_path(asset)
                if local and local.is_file():
                    url = str(local)
        if not typ or not url:
            continue
        out.append(VideoMediaItem(type=typ, url=url, asset_id=aid))
    return out


def _is_cancelled(ctx: dict[str, Any] | None) -> bool:
    if not ctx:
        return False
    if ctx.get("cancelled") or ctx.get("cancel"):
        return True
    ev = ctx.get("cancel_event")
    if ev is not None and hasattr(ev, "is_set"):
        return bool(ev.is_set())
    return False


def _parse_asset_ids(raw: Any) -> list[int]:
    if not raw:
        return []
    if not isinstance(raw, list):
        raw = [raw]
    out: list[int] = []
    for x in raw:
        try:
            out.append(int(x))
        except (TypeError, ValueError):
            continue
    return out


def _parse_reference_media(raw: Any) -> list[ReferenceMedia]:
    """解析前端/调用方传入的 reference_media 列表。

    形状: [{url, media_kind, mime?, asset_id?}]（也接受 camelCase）。
    有 asset_id 时优先用本地素材解析为 Provider 可用 URL（data URL）。
    """
    if not raw:
        return []
    if not isinstance(raw, list):
        return []
    out: list[ReferenceMedia] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        url = str(item.get("url") or "").strip()
        kind = str(
            item.get("media_kind") or item.get("mediaKind") or "image"
        ).strip().lower() or "image"
        mime_raw = item.get("mime") or item.get("mime_type") or item.get("mimeType")
        mime = str(mime_raw).strip() if mime_raw else None
        aid_raw = item.get("asset_id") if "asset_id" in item else item.get("assetId")
        asset_id: int | None = None
        if aid_raw is not None and str(aid_raw).strip() != "":
            try:
                asset_id = int(aid_raw)
            except (TypeError, ValueError):
                asset_id = None
        if asset_id is not None and asset_id > 0:
            asset = get_asset(asset_id)
            if asset:
                resolved = _ref_from_asset(asset)
                if resolved:
                    url = resolved
                kind = str(asset.get("media_kind") or kind).lower() or kind
                mime = (
                    str(asset.get("mime_type") or "").strip()
                    or mime
                    or None
                )
        if not url:
            continue
        out.append(
            ReferenceMedia(
                url=url,
                media_kind=kind,
                mime=mime or None,
                asset_id=asset_id,
            )
        )
        if len(out) >= 3:
            break
    return out


def _collect_refs(asset_ids: list[int]) -> tuple[list[ReferenceMedia], list[str]]:
    """返回 (refs, errors)。"""
    refs: list[ReferenceMedia] = []
    errors: list[str] = []
    for asset_id in asset_ids[:3]:
        asset = get_asset(asset_id)
        if not asset:
            errors.append(f"素材不存在: {asset_id}")
            continue
        ref = _ref_from_asset(asset)
        if ref:
            kind = str(asset.get("media_kind") or "image").lower() or "image"
            mime = str(asset.get("mime_type") or "").strip() or None
            refs.append(
                ReferenceMedia(
                    url=ref,
                    media_kind=kind,
                    mime=mime,
                    asset_id=asset_id,
                )
            )
    return refs, errors
