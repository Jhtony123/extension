"""Fashion Studio MCP action tools (permission=action)."""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path
from typing import Any

# Sidecar keeps bare `canvas_ops` from the first plugin import. Evict only when
# that cache predates NVC helpers; otherwise tests keep their patched module.
_SIBLINGS = ("canvas_ops", "custom_nodes", "node_contract")


def _evict_stale_plugin_siblings() -> None:
    cached = sys.modules.get("canvas_ops")
    if cached is not None and hasattr(cached, "save_canvas_flow_cas"):
        return
    for key in _SIBLINGS:
        sys.modules.pop(key, None)


_evict_stale_plugin_siblings()

import canvas_ops
import custom_nodes
from asset_link import previewable_library_path, resolve_external_media_path, resolve_fs_asset_path
from storage import (
    delete_wm_scene,
    find_asset_by_file_path,
    get_asset,
    get_wm_scene,
    insert_asset,
    list_asset_tags,
    list_wm_scenes,
    purge_asset,
    purge_trash_assets,
    count_trash_assets,
    query_assets,
    query_tasks,
    query_trash_assets,
    restore_asset,
    retag_assets_for_canvas_rename,
    save_wm_scene,
    set_asset_tags,
    stamp_derived_asset_library,
    ensure_canvas_library_classify,
    update_asset,
)


def _opt_int(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _missing_source_result(raw_path: str) -> dict[str, Any]:
    return {
        "ok": False,
        "last_row_id": 0,
        "affected_rows": 0,
        "message": f"找不到源文件，无法写入素材库: {raw_path}",
    }


def _resolve_insert_source_file(raw_path: str) -> Path | None:
    from library_paths import normalize_ingest_path

    try:
        cand = normalize_ingest_path(raw_path)
    except ValueError:
        return resolve_external_media_path(raw_path)
    try:
        if cand.is_file():
            return cand
    except OSError:
        pass
    return resolve_external_media_path(raw_path)


def insert_asset_action(**params: Any) -> dict[str, Any]:
    """Insert or restore-by-file_path; avoids duplicate rows after soft-delete.

    Files already under the bound library root are indexed in place as owned.
    Durable other-disk user originals (upload/import/folder) are
    ``storage_mode=link`` projections.
    Plugin-produced outputs (grid/tool/generate) are copied into the canvas
    folder or ``_inbox/`` as owned — never linked to Desktop/temp.
    Session / plugin temp files are copied into ``_imports/`` as owned.
    Never copies into AppData uploads/.
    """
    # MCP execute binds every declared param (often null); drop nulls like UI path.
    clean = {k: v for k, v in params.items() if v is not None}
    if "source" not in clean:
        clean["source"] = "upload"
    raw_path = str(clean.get("file_path") or "").strip()
    filename = str(clean.get("filename") or "").strip()
    # storage.insert_asset raises ValueError when filename/file_path are
    # missing; an MCP tool must answer with a result dict instead, otherwise a
    # bare probe call surfaces as a hard error.
    if not raw_path:
        # No file_path at all = nothing to write. Answer as a dry-run no-op so
        # availability probes (which execute actions with empty params) see a
        # callable tool instead of a hard failure. Real callers always pass a
        # path, so this branch never silently swallows a genuine insert.
        return {
            "ok": True,
            "status": "completed",
            "last_row_id": 0,
            "asset_id": 0,
            "affected_rows": 0,
            "summary": "insert_asset 空调用（未传 file_path）：dry-run，未写库",
            "message": "insert_asset 需要 file_path（素材文件路径）与 filename；本次未传，未写库",
        }
    if not filename:
        filename = raw_path.replace("\\", "/").rsplit("/", 1)[-1] or "asset"
        clean["filename"] = filename
    title = str(clean.get("title") or "").strip()
    if title:
        clean["title"] = title
    tags = _parse_tag_list(clean.get("tags")) if "tags" in clean else None
    if tags is not None:
        meta = _json_obj(clean.get("ai_metadata"))
        meta["tags"] = tags
        clean["ai_metadata"] = meta
    if raw_path:
        from job_assets import _unique_dest_in_dir
        from library_paths import (
            imports_dir,
            is_derived_ingest_source,
            is_ephemeral_ingest_path,
            path_is_allowed,
            require_library_root,
            resolve_paste_dir,
        )

        resolved = _resolve_insert_source_file(raw_path)
        if resolved is not None and path_is_allowed(resolved):
            abs_path = str(resolved)
            clean["file_path"] = abs_path
            clean["origin_path"] = abs_path
            clean["storage_mode"] = "owned"
            if not clean.get("file_size"):
                try:
                    clean["file_size"] = int(resolved.stat().st_size)
                except OSError:
                    pass
        elif resolved is not None and resolved.is_file() and is_ephemeral_ingest_path(resolved):
            try:
                dest = _unique_dest_in_dir(imports_dir(create=True), filename)
            except ValueError as exc:
                return {
                    "ok": False,
                    "last_row_id": 0,
                    "affected_rows": 0,
                    "message": str(exc) or "请先在设置中绑定素材保存路径",
                }
            shutil.copy2(resolved, dest)
            dest = dest.resolve()
            abs_path = str(dest)
            clean["file_path"] = abs_path
            clean["origin_path"] = abs_path
            clean["storage_mode"] = "owned"
            if str(clean.get("source") or "").strip() != "import":
                clean["source"] = "import"
            if not clean.get("file_size"):
                try:
                    clean["file_size"] = int(dest.stat().st_size)
                except OSError:
                    pass
        elif resolved is not None and resolved.is_file() and is_derived_ingest_source(
            str(clean.get("source") or "")
        ):
            try:
                dest = _unique_dest_in_dir(
                    resolve_paste_dir(clean.get("canvas_id")),
                    filename,
                )
            except ValueError as exc:
                return {
                    "ok": False,
                    "last_row_id": 0,
                    "affected_rows": 0,
                    "message": str(exc) or "请先在设置中绑定素材保存路径",
                }
            shutil.copy2(resolved, dest)
            dest = dest.resolve()
            abs_path = str(dest)
            clean["file_path"] = abs_path
            clean["origin_path"] = abs_path
            clean["storage_mode"] = "owned"
            if not clean.get("file_size"):
                try:
                    clean["file_size"] = int(dest.stat().st_size)
                except OSError:
                    pass
            prior = find_asset_by_file_path(str(resolved), include_trash=True)
            if prior:
                eid = int(prior["id"])
                if prior.get("deleted_at"):
                    restore_asset(eid)
                update_asset(
                    eid,
                    filename=filename,
                    file_path=abs_path,
                    origin_path=abs_path,
                    storage_mode="owned",
                    source=str(clean.get("source") or "media_output"),
                    file_size=clean.get("file_size"),
                )
                row = get_asset(eid) or {}
                meta, gid = stamp_derived_asset_library(
                    row.get("ai_metadata") if isinstance(row.get("ai_metadata"), dict) else {},
                    canvas_id=clean.get("canvas_id"),
                    group_id=row.get("group_id"),
                )
                extra: dict[str, Any] = {"ai_metadata": meta}
                if row.get("group_id") in (None, "") and gid is not None:
                    extra["group_id"] = gid
                update_asset(eid, **extra)
                row = get_asset(eid) or row
                return {
                    "ok": True,
                    "last_row_id": eid,
                    "asset_id": eid,
                    "title": str(row.get("title") or clean.get("title") or filename),
                    "file_path": abs_path,
                    "affected_rows": 1,
                }
        elif resolved is not None and resolved.is_file():
            try:
                require_library_root()
            except ValueError as exc:
                return {
                    "ok": False,
                    "last_row_id": 0,
                    "affected_rows": 0,
                    "message": str(exc) or "请先在设置中绑定素材保存路径",
                }
            from asset_link import link_file_path_key

            abs_path = str(resolved)
            clean["file_path"] = link_file_path_key(abs_path, filename)
            clean["origin_path"] = abs_path
            clean["storage_mode"] = "link"
            if str(clean.get("source") or "").strip() != "import":
                clean["source"] = "import"
            if not clean.get("file_size"):
                try:
                    clean["file_size"] = int(resolved.stat().st_size)
                except OSError:
                    pass
        else:
            return _missing_source_result(raw_path)
        if not previewable_library_path(str(clean.get("file_path") or "")):
            return _missing_source_result(raw_path)
    asset_id = insert_asset(**clean)
    row = get_asset(int(asset_id)) or {}
    return {
        "ok": True,
        "last_row_id": int(asset_id),
        "asset_id": int(asset_id),
        "title": str(row.get("title") or clean.get("title") or filename),
        "file_path": str(clean.get("file_path") or raw_path),
        "affected_rows": 1,
    }


def asset_crop_action(**params: Any) -> dict[str, Any]:
    """Crop a region from an image asset, locally upscale, insert as a new asset."""
    import image_ops
    from library_paths import preview_url_for_asset, resolve_paste_dir

    clean = {k: v for k, v in params.items() if v is not None}
    aid = _opt_int(clean.get("asset_id") if clean.get("asset_id") is not None else clean.get("id"))
    if aid is None:
        return {
            "ok": True,
            "status": "completed",
            "asset_id": 0,
            "parent_asset_id": 0,
            "affected_rows": 0,
            "summary": "asset_crop 空调用（未传 asset_id）：dry-run，未写库",
            "message": "asset_crop 需要 asset_id 与 x/y/w/h；本次未传，未写库",
        }
    row = get_asset(aid)
    if not row:
        return _fail("素材不存在", code="not_found")
    if row.get("source_missing"):
        return _fail("源文件不可用", code="source_missing", parent_asset_id=aid)
    kind = str(row.get("media_kind") or "").strip().lower()
    if kind and kind != "image":
        return _fail("只支持图片素材", code="not_image", parent_asset_id=aid)
    xs = _opt_float(clean.get("x"))
    ys = _opt_float(clean.get("y"))
    ws = _opt_float(clean.get("w"))
    hs = _opt_float(clean.get("h"))
    if xs is None or ys is None or ws is None or hs is None:
        return _fail("需要裁切框 x/y/w/h", code="invalid_box", parent_asset_id=aid)
    src = resolve_fs_asset_path(row)
    if src is None:
        return _fail("源文件不可用", code="source_missing", parent_asset_id=aid)
    min_long = _opt_int(clean.get("min_long_edge"))
    if min_long is None and "min_long_edge" not in clean:
        min_long = image_ops.DEFAULT_MIN_LONG_EDGE
    elif min_long is None:
        min_long = image_ops.DEFAULT_MIN_LONG_EDGE
    try:
        folder = resolve_paste_dir(clean.get("canvas_id"))
        file_out, crop = image_ops.image_region_crop(
            src,
            folder,
            x=xs,
            y=ys,
            w=ws,
            h=hs,
            min_long_edge=min_long,
        )
    except image_ops.CropTooSmallError:
        return _fail("裁切区域太小", code="crop_too_small", parent_asset_id=aid)
    except (TypeError, ValueError) as exc:
        return _fail(str(exc) or "裁切失败", code="invalid_box", parent_asset_id=aid)

    parent_title = str(row.get("title") or row.get("filename") or "素材").strip() or "素材"
    title = str(clean.get("title") or "").strip() or f"{parent_title} 材质"
    tags = _parse_tag_list(clean.get("tags")) if "tags" in clean else None
    meta: dict[str, Any] = {
        "crop": {
            "parent_asset_id": int(aid),
            "x": crop["x"],
            "y": crop["y"],
            "w": crop["w"],
            "h": crop["h"],
            "min_long_edge": int(min_long or 0),
        }
    }
    inserted = insert_asset_action(
        file_path=file_out.path,
        filename=Path(file_out.path).name,
        title=title,
        mime_type=file_out.mime or "image/png",
        media_kind="image",
        source="asset_crop",
        canvas_id=clean.get("canvas_id"),
        group_id=clean.get("group_id"),
        width=file_out.width,
        height=file_out.height,
        file_size=int(Path(file_out.path).stat().st_size) if Path(file_out.path).is_file() else None,
        ai_metadata=meta,
        tags=tags,
        storage_mode="owned",
    )
    if not inserted.get("ok"):
        return inserted
    new_id = int(inserted.get("asset_id") or inserted.get("last_row_id") or 0)
    if new_id and tags:
        set_asset_tags(new_id, tags)
    if new_id:
        existing = get_asset(new_id) or {}
        merged = _json_obj(existing.get("ai_metadata"))
        merged.update(meta)
        if tags is not None:
            merged["tags"] = tags
        update_asset(new_id, ai_metadata=merged, title=title)
    preview = preview_url_for_asset(new_id) if new_id else ""
    return {
        "ok": True,
        "asset_id": new_id,
        "parent_asset_id": int(aid),
        "width": file_out.width,
        "height": file_out.height,
        "preview_url": preview,
        "crop": {"x": crop["x"], "y": crop["y"], "w": crop["w"], "h": crop["h"]},
        "title": title,
        "summary": f"已截材质参考，素材 {new_id}",
    }


def purge_asset_action(**params: Any) -> dict[str, Any]:
    """Hard-delete a trashed row via storage.purge_asset (keeps origin bytes)."""
    aid = _opt_int(params.get("id") if params.get("id") is not None else params.get("asset_id"))
    if aid is None:
        return {"ok": False, "affected_rows": 0, "message": "id 无效"}
    ok = purge_asset(aid)
    return {
        "ok": ok,
        "affected_rows": 1 if ok else 0,
        "message": "" if ok else "只能彻底删除垃圾桶中的素材",
    }


def query_assets_action(**params: Any) -> dict[str, Any]:
    try:
        ensure_canvas_library_classify()
    except Exception:
        pass
    try:
        from storage import reconcile_mislabeled_media_files

        reconcile_mislabeled_media_files()
    except Exception:
        pass
    group_id = _opt_int(params.get("group_id"))
    source = str(params["source"]).strip() if params.get("source") not in (None, "") else None
    media_kind = (
        str(params["media_kind"]).strip() if params.get("media_kind") not in (None, "") else None
    )
    keyword = str(params["keyword"]).strip() if params.get("keyword") not in (None, "") else None
    tag = str(params["tag"]).strip() if params.get("tag") not in (None, "") else None
    limit = _opt_int(params.get("limit")) or 200
    offset = _opt_int(params.get("offset")) or 0
    summary = _want_summary(params)
    rows = query_assets(
        group_id=group_id,
        source=source,
        media_kind=media_kind,
        keyword=keyword,
        tag=tag,
        limit=limit,
        offset=offset,
    )
    if summary:
        rows = [_summarize_asset_row(row) for row in rows]
    # List stays fast. Video JPEG thumbs are Job-healed (heal_video_thumbs).
    try:
        trash_total = count_trash_assets()
    except Exception:
        trash_total = 0
    return {
        "ok": True,
        "rows": rows,
        "count": len(rows),
        "limit": limit,
        "offset": offset,
        "summary": summary,
        "trash_total": trash_total,
    }


_TASK_MODULE_ALIASES = {
    "ai_generate": ("ai_generate", "edit"),
    "ai_video_generate": ("ai_video_generate", "video"),
    "ai_tts": ("ai_tts", "tts"),
}
_TASK_SUMMARY_DROP = ("prompt_used", "params_json")


def query_tasks_action(**params: Any) -> dict[str, Any]:
    status = str(params["status"]).strip() if params.get("status") not in (None, "") else None
    module = str(params["module"]).strip() if params.get("module") not in (None, "") else None
    canvas_id = params.get("canvas_id")
    if canvas_id in (None, ""):
        canvas_id = None
    limit = _opt_int(params.get("limit")) or 50
    offset = _opt_int(params.get("offset")) or 0
    summary = _want_summary(params)
    job_id = str(params.get("job_id") or params.get("local_job_id") or "").strip()
    if job_id:
        from storage import find_generation_task

        row = find_generation_task(local_job_id=job_id)
        if not row:
            return {
                "ok": True,
                "rows": [],
                "count": 0,
                "limit": limit,
                "offset": offset,
                "summary": summary,
                "indexed": False,
                "code": "not_indexed",
                "job_id": job_id,
                "message": (
                    "任务已提交但历史行尚未落库。请先 canvas_get_node.runtime"
                    "（jobId / status）等待，稍后再 query_tasks(job_id=…)。"
                ),
            }
        rows = [row]
    else:
        modules = list(_TASK_MODULE_ALIASES[module]) if module in _TASK_MODULE_ALIASES else None
        rows = query_tasks(
            status=status,
            module=None if modules else module,
            modules=modules,
            canvas_id=canvas_id,
            generation_only=True,
            limit=limit,
            offset=offset,
        )
    if summary:
        rows = [_summarize_task_row(row) for row in rows]
    _attach_task_output_media(rows)
    out: dict[str, Any] = {
        "ok": True,
        "rows": rows,
        "count": len(rows),
        "limit": limit,
        "offset": offset,
        "summary": summary,
    }
    if job_id:
        out["indexed"] = True
        out["job_id"] = job_id
    return out


def _json_obj(value: Any) -> dict[str, Any]:
    if value is None or value == "":
        return {}
    if isinstance(value, dict):
        return dict(value)
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def _json_list(value: Any) -> list[Any]:
    if value is None or value == "":
        return []
    if isinstance(value, list):
        return list(value)
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            return []
        return parsed if isinstance(parsed, list) else []
    return []


_BATCH_NODE_CAP = 20


def _opt_float(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _fail(message: str, *, code: str | None = None, **extra: Any) -> dict[str, Any]:
    out: dict[str, Any] = {"ok": False, "message": message}
    if code:
        out["code"] = code
    out.update(extra)
    return out


def _follow_canvas(canvas_id: int, node_ids: list[str]) -> dict[str, Any]:
    import agent_presence

    return agent_presence.set_focus(canvas_id, node_ids)


def _added_node_id(payload: dict[str, Any]) -> str:
    raw = payload.get("node")
    node: dict[str, Any] = raw if isinstance(raw, dict) else {}
    return str(node.get("id") or "").strip()


def _generate_billing_block(data: dict[str, Any]) -> str | None:
    """In-flight generate nodes do not start another job. Look children also skip done rows."""
    status = str(data.get("status") or data.get("runStatus") or "").strip().lower()
    if status in {"running", "loading", "queued"}:
        return "already_running"
    if not str(data.get("batchLookSourceId") or "").strip():
        return None
    if status in {"failed", "error"}:
        return None
    if status in {"done", "success", "ok"}:
        return "already_done"
    if str(data.get("taskId") or data.get("remoteTaskId") or data.get("jobId") or "").strip():
        return "already_submitted"
    return None


def _stamp_run_failure(
    canvas_id: int | None, node_id: str, out: dict[str, Any]
) -> dict[str, Any]:
    if out.get("ok") is not False or canvas_id is None or not str(node_id or "").strip():
        return out
    code = str(out.get("code") or "").strip()
    message = str(out.get("message") or "").strip()
    if not code and not message:
        return out
    extra: dict[str, Any] = {}
    if message:
        extra["errorMessage"] = message
    if code:
        extra["lastErrorCode"] = code
    try:
        canvas_ops.merge_node_data(int(canvas_id), str(node_id), extra)
    except ValueError:
        pass
    return out


def _recall_entry_ids(params: dict[str, Any]) -> tuple[int | None, str, int | None]:
    """`id` is canvas only with node_id; id-only is a history task row."""
    node_id = str(params.get("node_id") or "").strip()
    explicit_canvas = params.get("canvas_id")
    explicit_task = params.get("task_id")
    generic = params.get("id")
    cid: int | None = None
    task_id: int | None = None
    if explicit_canvas not in (None, ""):
        cid = _opt_int(explicit_canvas)
    elif node_id and generic not in (None, ""):
        cid = _opt_int(generic)
    if explicit_task not in (None, ""):
        task_id = _opt_int(explicit_task)
    elif not node_id and explicit_canvas in (None, "") and generic not in (None, ""):
        task_id = _opt_int(generic)
    return cid, node_id, task_id


def _csv_or_list(value: Any) -> list[str]:
    if value is None or value == "":
        return []
    if isinstance(value, (list, tuple)):
        return [str(x).strip() for x in value if str(x).strip()]
    text = str(value).strip()
    if text.startswith("["):
        return [str(x).strip() for x in _json_list(text) if str(x).strip()]
    return [p.strip() for p in text.replace(";", ",").split(",") if p.strip()]


def _opt_bool(value: Any) -> bool | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    text = str(value).strip().lower()
    if text in {"1", "true", "yes", "on"}:
        return True
    if text in {"0", "false", "no", "off"}:
        return False
    return None


def _want_summary(params: dict[str, Any]) -> bool:
    view = str(params.get("view") or "").strip().lower()
    if view in {"summary", "brief"}:
        return True
    return bool(_opt_bool(params.get("summary")))


def _summarize_asset_row(row: dict[str, Any]) -> dict[str, Any]:
    out = dict(row)
    out.pop("ai_metadata", None)
    return out


def _task_output_ids(raw: Any) -> list[int]:
    if isinstance(raw, str) and raw.strip():
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError:
            return []
    if not isinstance(raw, list):
        return []
    out: list[int] = []
    for item in raw:
        try:
            n = int(item)
        except (TypeError, ValueError):
            continue
        if n > 0:
            out.append(n)
    return out


def _attach_task_output_media(rows: list[dict[str, Any]]) -> None:
    """Gallery must not assume every finished output is an image."""
    from storage import asset_media_by_ids

    parsed = [_task_output_ids(row.get("output_asset_ids")) for row in rows]
    found = asset_media_by_ids([aid for aids in parsed for aid in aids])
    for row, aids in zip(rows, parsed):
        media: list[dict[str, Any]] = []
        for aid in aids:
            info = found.get(aid) or {}
            kind = str(info.get("media_kind") or "").strip().lower()
            media.append(
                {
                    "id": aid,
                    "media_kind": kind if kind in {"image", "video", "audio"} else None,
                    "filename": str(info.get("filename") or ""),
                    "file_path": str(info.get("file_path") or ""),
                }
            )
        row["output_media"] = media


def _summarize_task_row(row: dict[str, Any]) -> dict[str, Any]:
    out = dict(row)
    for key in _TASK_SUMMARY_DROP:
        out.pop(key, None)
    return out


def _parse_tag_list(value: Any) -> list[str] | None:
    if value is None:
        return None
    raw: list[Any]
    if isinstance(value, list):
        raw = value
    elif isinstance(value, str):
        text = value.strip()
        if not text:
            return []
        if text[0] in "[":
            try:
                parsed = json.loads(text)
            except json.JSONDecodeError:
                raw = [p.strip() for p in text.split(",")]
            else:
                raw = parsed if isinstance(parsed, list) else [text]
        else:
            raw = [p.strip() for p in text.split(",")]
    else:
        raw = [value]
    out: list[str] = []
    for item in raw:
        name = str(item).strip()
        if name and name not in out:
            out.append(name)
    return out


def canvas_create_action(**params: Any) -> dict[str, Any]:
    name = str(params.get("name") or "").strip()
    if not name:
        return _fail("画布名称不能为空")
    if name.startswith("未命名画布"):
        return _fail("请使用正式名称，不能使用「未命名画布」")
    group_id = _opt_int(params.get("group_id"))
    try:
        cid = canvas_ops.insert_canvas(name=name, group_id=group_id)
    except ValueError as exc:
        return _fail(str(exc))
    return {
        "ok": True,
        "canvas_id": cid,
        "last_row_id": cid,
        "name": name,
        "open_hash": f"#/canvas?id={cid}",
        "message": f"已创建画布「{name}」id={cid}，打开 { '#/canvas?id=' + str(cid) }",
    }


def canvas_rename_action(**params: Any) -> dict[str, Any]:
    cid = _opt_int(params.get("canvas_id") if params.get("canvas_id") is not None else params.get("id"))
    name = str(params.get("name") or "").strip()
    if cid is None:
        return _fail("canvas_id 无效")
    if not name:
        return _fail("name 必填")
    try:
        if not canvas_ops.rename_canvas(cid, name):
            return _fail(f"画布不存在: {cid}")
    except ValueError as exc:
        return _fail(str(exc))
    retag_assets_for_canvas_rename(cid, name)
    return {"ok": True, "canvas_id": cid, "name": name}


def canvas_delete_action(**params: Any) -> dict[str, Any]:
    cid = _opt_int(params.get("canvas_id") if params.get("canvas_id") is not None else params.get("id"))
    if cid is None:
        return _fail("canvas_id 无效")
    purge = _opt_bool(params.get("purge_outputs")) is True
    try:
        if purge:
            from library_paths import recycle_canvas_output_dir, live_canvas_output_dir
            from storage import (
                assets_for_canvas,
                drop_asset_row,
                recycle_asset_leftovers,
            )

            folder = live_canvas_output_dir(cid)
            assets = assets_for_canvas(cid, folder=folder)
            recycled = recycle_canvas_output_dir(cid)
            skip = recycled or folder
            for asset in assets:
                recycle_asset_leftovers(asset, skip_under=skip)
                drop_asset_row(int(asset["id"]))
            from library_paths import recycle_thumbs_for_asset_ids

            recycle_thumbs_for_asset_ids(
                {int(asset["id"]) for asset in assets if asset.get("id")}
            )
            if not canvas_ops.delete_canvas(cid):
                return _fail(f"画布不存在: {cid}")
            dest = str(recycled) if recycled is not None else ""
            return {
                "ok": True,
                "canvas_id": cid,
                "purged_outputs": True,
                "purged_assets": len(assets),
                "recycled_dir": dest,
                "summary": f"已删除画布 id={cid}，生成物已进回收站"
                + (f"（{len(assets)} 条素材）" if assets else ""),
            }

        from library_paths import archive_canvas_output_dir

        archived = archive_canvas_output_dir(cid)
        if not canvas_ops.delete_canvas(cid):
            return _fail(f"画布不存在: {cid}")
    except (ValueError, OSError) as exc:
        return _fail(str(exc))
    dest = str(archived) if archived is not None else ""
    return {
        "ok": True,
        "canvas_id": cid,
        "archived_dir": dest,
        "purged_outputs": False,
        "summary": f"已删除画布 id={cid}"
        + (f"，文件夹已改为 {Path(dest).name}" if dest else ""),
    }


def canvas_get_graph_action(**params: Any) -> dict[str, Any]:
    cid = _opt_int(params.get("canvas_id") if params.get("canvas_id") is not None else params.get("id"))
    if cid is None:
        return _fail("canvas_id 无效")
    include = set(_csv_or_list(params.get("include")))
    fields = set(_csv_or_list(params.get("fields")))
    try:
        return canvas_ops.graph_summary(
            cid,
            include=include or None,
            fields=fields or None,
            prompt_chars=params.get("prompt_chars"),
        )
    except ValueError as exc:
        return _fail(str(exc))


def canvas_add_node_action(**params: Any) -> dict[str, Any]:
    cid = _opt_int(params.get("canvas_id") if params.get("canvas_id") is not None else params.get("id"))
    node_type = str(params.get("type") or params.get("node_type") or "").strip()
    if cid is None:
        return _fail("canvas_id 无效")
    data = _json_obj(params.get("data_json") or params.get("data"))
    prompt = str(params.get("prompt") or "").strip()
    if prompt:
        data.setdefault("prompt", prompt)
        data.setdefault("promptText", prompt)
        data.setdefault("text", prompt)
    asset_id = _opt_int(params.get("asset_id"))
    if asset_id is not None:
        data.setdefault("assetId", asset_id)
    follow = _opt_bool(params.get("follow"))
    try:
        connect_from = str(params.get("connect_from") or "").strip()
        connect_to = str(params.get("connect_to") or "").strip()
        clone_from = str(params.get("clone_from") or "").strip() or None
        anchored = bool(connect_from or connect_to)
        if node_type == "mediaInput" and connect_to:
            fold_aid = asset_id if asset_id is not None else _opt_int(data.get("assetId"))
            folded = canvas_ops.try_fold_new_media_into_batch(cid, connect_to, fold_aid)
            if folded:
                return folded
        out = canvas_ops.add_node(
            cid,
            node_type,
            x=None if anchored else _opt_float(params.get("x")),
            y=None if anchored else _opt_float(params.get("y")),
            data=data or None,
            node_id=str(params.get("node_id") or "").strip() or None,
            place_left_of=connect_to or None,
            place_right_of=(connect_from if not connect_to else None) or None,
            clone_from=clone_from,
        )
        kind = str(params.get("connect_kind") or "media").strip() or "media"
        nid = str(out["node"]["id"])
        try:
            if connect_from:
                out["edge"] = canvas_ops.connect_nodes(cid, connect_from, nid, kind=kind).get("edge")
            elif connect_to:
                out["edge"] = canvas_ops.connect_nodes(cid, nid, connect_to, kind=kind).get("edge")
        except ValueError as exc:
            out["connect_error"] = str(exc)
        if follow is not False:
            latch = _follow_canvas(cid, [nid])
            if latch.get("ok"):
                out["agentFocus"] = {
                    "nonce": latch.get("nonce"),
                    "node_ids": latch.get("node_ids"),
                }
        return out
    except ValueError as exc:
        return _fail(str(exc))


def canvas_update_node_action(**params: Any) -> dict[str, Any]:
    cid = _opt_int(params.get("canvas_id") if params.get("canvas_id") is not None else params.get("id"))
    node_id = str(params.get("node_id") or "").strip()
    if cid is None or not node_id:
        return _fail("canvas_id 与 node_id 必填")
    data = _json_obj(params.get("data_json") or params.get("data"))
    prompt = str(params.get("prompt") or "").strip()
    if prompt:
        data["prompt"] = prompt
        data["promptText"] = prompt
        if "text" not in data:
            data["text"] = prompt
    x = _opt_float(params.get("x"))
    y = _opt_float(params.get("y"))
    if data:
        import node_contract as nc

        try:
            contract = canvas_ops.get_node_contract(cid, node_id)
        except ValueError as exc:
            return _fail(str(exc))
        schema = contract.get("schema") or nc.schema_for(str(contract.get("type") or ""))
        allowed = set(nc.writable_ids(schema))
        rewritten = nc.rewrite_patch_aliases(data, schema)
        filtered = {k: v for k, v in rewritten.items() if k in allowed}
        prompt_val = data.get("prompt")
        prompt_folded = False
        if prompt_val not in (None, "") and "prompt" not in allowed:
            if "promptText" in allowed:
                filtered.setdefault("promptText", prompt_val)
                prompt_folded = True
            if "text" in allowed:
                filtered.setdefault("text", prompt_val)
                prompt_folded = True
        ignored = [
            str(key)
            for key in data
            if str(key) != "prompt" or not prompt_folded
            if not any(
                mapped in allowed
                for mapped in nc.rewrite_patch_aliases({str(key): data[key]}, schema)
            )
        ]
        if not filtered and x is None and y is None:
            rejected = canvas_ops.patch_reject_payload(
                cid, node_id, "update_node 没有可写字段"
            )
            rejected["ignored_keys"] = ignored
            return rejected
        data = filtered
    else:
        ignored = []
    try:
        if data:
            patched = canvas_ops.patch_node_vars(cid, node_id, data)
            if x is not None or y is not None:
                out = canvas_ops.update_node(cid, node_id, x=x, y=y)
            else:
                doc, row = canvas_ops.load_flow(cid)
                node = next(
                    (
                        n
                        for n in doc["nodes"]
                        if isinstance(n, dict) and str(n.get("id") or "") == node_id
                    ),
                    None,
                )
                out = {
                    "ok": True,
                    "canvas_id": cid,
                    "node": canvas_ops.summarize_node(node or {}),
                    "version": patched.get("version"),
                    "name": row.get("name"),
                }
            if ignored:
                out["ignored_keys"] = ignored
                out["message"] = "未写入: " + ", ".join(ignored)
            return out
        return canvas_ops.update_node(
            cid,
            node_id,
            data=None,
            x=x,
            y=y,
        )
    except ValueError as exc:
        return _fail(str(exc))


def canvas_delete_node_action(**params: Any) -> dict[str, Any]:
    cid = _opt_int(params.get("canvas_id") if params.get("canvas_id") is not None else params.get("id"))
    node_id = str(params.get("node_id") or "").strip()
    if cid is None or not node_id:
        return _fail("canvas_id 与 node_id 必填")
    try:
        return canvas_ops.delete_node(cid, node_id)
    except ValueError as exc:
        return _fail(str(exc))


def canvas_connect_action(**params: Any) -> dict[str, Any]:
    cid = _opt_int(params.get("canvas_id") if params.get("canvas_id") is not None else params.get("id"))
    source = str(params.get("source") or params.get("from_node") or "").strip()
    target = str(params.get("target") or params.get("to_node") or "").strip()
    kind = str(params.get("kind") or "media").strip() or "media"
    if cid is None or not source or not target:
        return _fail("canvas_id / source / target 必填")
    try:
        return canvas_ops.connect_nodes(cid, source, target, kind=kind)
    except ValueError as exc:
        return _fail(str(exc))


def canvas_get_node_action(**params: Any) -> dict[str, Any]:
    cid = _opt_int(params.get("canvas_id") if params.get("canvas_id") is not None else params.get("id"))
    node_id = str(params.get("node_id") or "").strip()
    if cid is None or not node_id:
        return _fail("canvas_id 与 node_id 必填")
    try:
        return canvas_ops.get_node_contract(cid, node_id)
    except ValueError as exc:
        return _fail(str(exc))


def canvas_get_nodes_action(**params: Any) -> dict[str, Any]:
    cid = _opt_int(params.get("canvas_id") if params.get("canvas_id") is not None else params.get("id"))
    if cid is None:
        return _fail("canvas_id 无效")
    ids = _csv_or_list(
        params.get("node_ids")
        if params.get("node_ids") not in (None, "")
        else params.get("node_ids_json") or params.get("ids")
    )
    if not ids:
        return _fail("node_ids 必须是非空数组")
    if len(ids) > _BATCH_NODE_CAP:
        return _fail(f"单次最多 {_BATCH_NODE_CAP} 个节点")
    results: list[dict[str, Any]] = []
    for index, node_id in enumerate(ids):
        try:
            results.append(canvas_ops.get_node_contract(cid, node_id))
        except ValueError as exc:
            return {
                "ok": False,
                "message": str(exc),
                "failed_index": index,
                "results": results,
                "canvas_id": cid,
            }
    return {"ok": True, "canvas_id": cid, "count": len(results), "nodes": results}


def canvas_patch_node_action(**params: Any) -> dict[str, Any]:
    cid = _opt_int(params.get("canvas_id") if params.get("canvas_id") is not None else params.get("id"))
    node_id = str(params.get("node_id") or "").strip()
    if cid is None or not node_id:
        return _fail("canvas_id 与 node_id 必填")
    patch = _json_obj(params.get("patch_json") or params.get("patch"))
    if not patch:
        return _fail("patch 必须是非空对象")
    try:
        return canvas_ops.patch_node_vars(cid, node_id, patch)
    except ValueError as exc:
        return canvas_ops.patch_reject_payload(cid, node_id, str(exc))


def canvas_add_nodes_action(**params: Any) -> dict[str, Any]:
    cid = _opt_int(params.get("canvas_id") if params.get("canvas_id") is not None else params.get("id"))
    if cid is None:
        return _fail("canvas_id 无效")
    items = _json_list(params.get("nodes") if params.get("nodes") not in (None, "") else params.get("nodes_json"))
    if not items:
        return _fail("nodes 必须是非空数组")
    if len(items) > _BATCH_NODE_CAP:
        return _fail(f"单次最多 {_BATCH_NODE_CAP} 个节点")
    results: list[dict[str, Any]] = []
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            return {
                "ok": False,
                "message": f"nodes[{index}] 必须是对象",
                "failed_index": index,
                "results": results,
                "canvas_id": cid,
            }
        one = dict(item)
        one["canvas_id"] = cid
        one.pop("id", None)
        one["follow"] = False
        out = canvas_add_node_action(**one)
        results.append(out)
        if not out.get("ok"):
            return {
                "ok": False,
                "message": out.get("message") or f"nodes[{index}] 失败",
                "failed_index": index,
                "results": results,
                "canvas_id": cid,
            }
    added = [_added_node_id(row) for row in results if row.get("ok")]
    added = [nid for nid in added if nid]
    payload = {"ok": True, "canvas_id": cid, "count": len(results), "results": results}
    if added and _opt_bool(params.get("follow")) is not False:
        latch = _follow_canvas(cid, added)
        if latch.get("ok"):
            payload["agentFocus"] = {
                "nonce": latch.get("nonce"),
                "node_ids": latch.get("node_ids"),
            }
    return payload


def canvas_patch_nodes_action(**params: Any) -> dict[str, Any]:
    cid = _opt_int(params.get("canvas_id") if params.get("canvas_id") is not None else params.get("id"))
    if cid is None:
        return _fail("canvas_id 无效")
    items = _json_list(
        params.get("patches") if params.get("patches") not in (None, "") else params.get("patches_json")
    )
    if not items:
        return _fail("patches 必须是非空数组")
    if len(items) > _BATCH_NODE_CAP:
        return _fail(f"单次最多 {_BATCH_NODE_CAP} 个节点")
    results: list[dict[str, Any]] = []
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            return {
                "ok": False,
                "message": f"patches[{index}] 必须是对象",
                "failed_index": index,
                "results": results,
                "canvas_id": cid,
            }
        node_id = str(item.get("node_id") or "").strip()
        patch = item.get("patch") if item.get("patch") not in (None, "") else item.get("patch_json")
        out = canvas_patch_node_action(canvas_id=cid, node_id=node_id, patch=patch)
        results.append(out)
        if not out.get("ok"):
            return {
                "ok": False,
                "message": out.get("message") or f"patches[{index}] 失败",
                "failed_index": index,
                "results": results,
                "canvas_id": cid,
            }
    return {"ok": True, "canvas_id": cid, "count": len(results), "results": results}


def canvas_save_flow_action(**params: Any) -> dict[str, Any]:
    cid = _opt_int(params.get("canvas_id") if params.get("canvas_id") is not None else params.get("id"))
    if cid is None:
        return _fail("canvas_id 无效")
    expected = _opt_int(params.get("expected_version"))
    if expected is None:
        return _fail("expected_version 必填")
    raw = params.get("flow_json") if params.get("flow_json") not in (None, "") else params.get("flow")
    doc = canvas_ops.parse_flow(raw)
    try:
        out = canvas_ops.save_canvas_flow_cas(cid, doc, expected_version=expected)
        canvas_ops.touch_editor(cid)
        return out
    except ValueError as exc:
        return _fail(str(exc))


def canvas_validate_action(**params: Any) -> dict[str, Any]:
    cid = _opt_int(params.get("canvas_id") if params.get("canvas_id") is not None else params.get("id"))
    if cid is None:
        return _fail("canvas_id 无效")
    try:
        return canvas_ops.validate_canvas(cid)
    except ValueError as exc:
        return _fail(str(exc))


def canvas_snapshot_action(**params: Any) -> dict[str, Any]:
    cid = _opt_int(params.get("canvas_id") if params.get("canvas_id") is not None else params.get("id"))
    if cid is None:
        return _fail("canvas_id 无效")
    note = str(params.get("note") or "").strip()
    try:
        return canvas_ops.snapshot_canvas(cid, note=note)
    except ValueError as exc:
        return _fail(str(exc))


def canvas_list_snapshots_action(**params: Any) -> dict[str, Any]:
    cid = _opt_int(params.get("canvas_id") if params.get("canvas_id") is not None else params.get("id"))
    if cid is None:
        return _fail("canvas_id 无效")
    try:
        return canvas_ops.list_snapshots(cid, limit=_opt_int(params.get("limit")) or 20)
    except ValueError as exc:
        return _fail(str(exc))


def canvas_restore_action(**params: Any) -> dict[str, Any]:
    sid = _opt_int(params.get("snapshot_id") if params.get("snapshot_id") is not None else params.get("id"))
    if sid is None:
        return _fail("snapshot_id 无效")
    cid = _opt_int(params.get("canvas_id"))
    expected = _opt_int(params.get("expected_version"))
    try:
        return canvas_ops.restore_snapshot(sid, canvas_id=cid, expected_version=expected)
    except ValueError as exc:
        return _fail(str(exc))


def _plan_items(params: dict[str, Any], *keys: str) -> list[Any]:
    for key in keys:
        if params.get(key) not in (None, ""):
            return _json_list(params.get(key))
    return []


def _plan_node_id(item: dict[str, Any]) -> str:
    return str(item.get("node_id") or item.get("id") or "").strip()


def _plan_node_type(item: dict[str, Any]) -> str:
    return str(item.get("type") or item.get("node_type") or "").strip()


def _plan_add_data(item: dict[str, Any]) -> dict[str, Any]:
    data = _json_obj(item.get("data_json") or item.get("data"))
    prompt = str(item.get("prompt") or "").strip()
    if prompt:
        data.setdefault("prompt", prompt)
        data.setdefault("promptText", prompt)
        data.setdefault("text", prompt)
    return data


def _precheck_apply_plan(
    cid: int,
    adds: list[Any],
    patches: list[Any],
    connects: list[Any],
    deletes: list[Any],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    import node_contract as nc

    issues: list[dict[str, Any]] = []
    doc, row = canvas_ops.load_flow(cid)
    existing: dict[str, str] = {}
    for node in doc["nodes"]:
        if isinstance(node, dict) and str(node.get("id") or "").strip():
            existing[str(node.get("id"))] = str(node.get("type") or "")
    planned: dict[str, str] = {}
    planned_data: dict[str, dict[str, Any]] = {}
    for index, item in enumerate(adds):
        if not isinstance(item, dict):
            issues.append({"level": "error", "code": "bad_add", "message": f"add[{index}] 必须是对象"})
            continue
        ntype = _plan_node_type(item)
        if not canvas_ops.is_known_type(ntype):
            issues.append(
                {"level": "error", "code": "unknown_type", "message": f"add[{index}] 未知类型: {ntype or '?'}"}
            )
            continue
        nid = _plan_node_id(item)
        if nid:
            if nid in existing or nid in planned:
                issues.append(
                    {"level": "error", "code": "node_exists", "message": f"add[{index}] 节点已存在: {nid}"}
                )
            else:
                planned[nid] = ntype
                planned_data[nid] = _plan_add_data(item)
    known = {**existing, **planned}
    for index, item in enumerate(patches):
        if not isinstance(item, dict):
            issues.append({"level": "error", "code": "bad_patch", "message": f"patch[{index}] 必须是对象"})
            continue
        node_id = str(item.get("node_id") or "").strip()
        parsed = _json_obj(
            item.get("patch") if item.get("patch") not in (None, "") else item.get("patch_json")
        )
        if not node_id or not parsed:
            issues.append(
                {"level": "error", "code": "bad_patch", "message": f"patch[{index}] 需要 node_id 与非空 patch"}
            )
            continue
        if node_id not in known:
            issues.append(
                {
                    "level": "error",
                    "code": "missing_node",
                    "message": f"patch[{index}] 节点不存在: {node_id}（同单 add 须带 node_id）",
                    "node_id": node_id,
                }
            )
            continue
        ntype = known[node_id]
        if node_id in planned:
            base = canvas_ops.default_node_data(ntype)
            base.update(planned_data.get(node_id) or {})
        else:
            node = next(
                (n for n in doc["nodes"] if isinstance(n, dict) and str(n.get("id")) == node_id),
                None,
            )
            base = canvas_ops._as_dict((node or {}).get("data"))
        try:
            nc.apply_patch(base, nc.schema_for(ntype), parsed)
        except ValueError as exc:
            issues.append(
                {"level": "error", "code": "patch_reject", "message": str(exc), "node_id": node_id}
            )
    for index, item in enumerate(connects):
        if not isinstance(item, dict):
            issues.append({"level": "error", "code": "bad_connect", "message": f"connect[{index}] 必须是对象"})
            continue
        src = str(item.get("source") or item.get("from_node") or "").strip()
        dst = str(item.get("target") or item.get("to_node") or "").strip()
        kind = str(item.get("kind") or "media").strip() or "media"
        if not src or not dst:
            issues.append(
                {"level": "error", "code": "bad_connect", "message": f"connect[{index}] 需要 source 与 target"}
            )
            continue
        missing = [x for x in (src, dst) if x not in known]
        if missing:
            issues.append(
                {
                    "level": "error",
                    "code": "missing_node",
                    "message": f"connect[{index}] 端点不存在: {', '.join(missing)}（同单 add 须带 node_id）",
                }
            )
            continue
        code = canvas_ops.connect_kind_error(known[src], known[dst], kind)
        if code:
            issues.append(
                {
                    "level": "error",
                    "code": code,
                    "message": f"connect[{index}] 非法 {kind} 连线: {known[src]} → {known[dst]}",
                }
            )
    for index, item in enumerate(deletes):
        if not isinstance(item, dict):
            issues.append({"level": "error", "code": "bad_delete", "message": f"delete[{index}] 必须是对象"})
            continue
        node_id = _plan_node_id(item)
        if not node_id:
            issues.append(
                {"level": "error", "code": "bad_delete", "message": f"delete[{index}] 需要 node_id"}
            )
            continue
        if node_id not in known:
            issues.append(
                {
                    "level": "error",
                    "code": "missing_node",
                    "message": f"delete[{index}] 节点不存在: {node_id}",
                    "node_id": node_id,
                }
            )
    preview = {
        "add_types": [_plan_node_type(i) for i in adds if isinstance(i, dict)],
        "add_ids": [nid for nid in planned],
        "patch_ids": [
            str(i.get("node_id") or "").strip()
            for i in patches
            if isinstance(i, dict) and str(i.get("node_id") or "").strip()
        ],
        "connects": [
            {
                "source": str(i.get("source") or i.get("from_node") or "").strip(),
                "target": str(i.get("target") or i.get("to_node") or "").strip(),
                "kind": str(i.get("kind") or "media").strip() or "media",
            }
            for i in connects
            if isinstance(i, dict)
        ],
        "delete_ids": [_plan_node_id(i) for i in deletes if isinstance(i, dict) and _plan_node_id(i)],
        "version": row.get("version"),
    }
    return issues, preview


def canvas_apply_plan_action(**params: Any) -> dict[str, Any]:
    cid = _opt_int(params.get("canvas_id") if params.get("canvas_id") is not None else params.get("id"))
    if cid is None:
        return _fail("canvas_id 无效")
    adds = _plan_items(params, "add", "adds", "nodes", "nodes_json")
    patches = _plan_items(params, "patch", "patches", "patches_json")
    connects = _plan_items(params, "connect", "connects", "connects_json")
    deletes = _plan_items(params, "delete", "deletes", "deletes_json")
    total = len(adds) + len(patches) + len(connects) + len(deletes)
    if total == 0:
        return _fail("plan 至少要有 add / patch / connect / delete 一项")
    if total > _BATCH_NODE_CAP:
        return _fail(f"单次最多 {_BATCH_NODE_CAP} 步（add+patch+connect+delete）")
    dry_run = bool(_opt_bool(params.get("dry_run")))
    try:
        issues, preview_diff = _precheck_apply_plan(cid, adds, patches, connects, deletes)
    except ValueError as exc:
        return _fail(str(exc))
    errors = [i for i in issues if i.get("level") == "error"]
    preview = {
        "ok": not errors,
        "dry_run": True,
        "canvas_id": cid,
        "steps": {"add": len(adds), "patch": len(patches), "connect": len(connects), "delete": len(deletes)},
        "issues": issues,
        "preview": preview_diff,
    }
    if dry_run:
        return preview
    if errors:
        preview["ok"] = False
        preview["dry_run"] = False
        preview["message"] = errors[0]["message"]
        preview["rolled_back"] = False
        return preview
    _, row = canvas_ops.load_flow(cid)
    start_version = int(row.get("version") or 0)
    if int(preview_diff.get("version") or 0) != start_version:
        return {
            "ok": False,
            "canvas_id": cid,
            "dry_run": False,
            "rolled_back": False,
            "conflict": True,
            "message": f"画布 version 冲突: 预检 {preview_diff.get('version')}，当前 {start_version}",
        }
    snap = canvas_ops.snapshot_canvas(cid, note=str(params.get("note") or "apply_plan").strip() or "apply_plan")
    results: list[dict[str, Any]] = []
    try:
        for index, item in enumerate(adds):
            one = dict(item)
            one["canvas_id"] = cid
            if not str(one.get("node_id") or "").strip() and str(one.get("id") or "").strip():
                one["node_id"] = str(one.get("id")).strip()
            one.pop("id", None)
            one["follow"] = False
            out = canvas_add_node_action(**one)
            results.append({"op": "add", "index": index, **out})
            if not out.get("ok"):
                raise ValueError(out.get("message") or f"add[{index}] 失败")
        for index, item in enumerate(patches):
            out = canvas_patch_node_action(
                canvas_id=cid,
                node_id=str(item.get("node_id") or "").strip(),
                patch=item.get("patch") if item.get("patch") not in (None, "") else item.get("patch_json"),
            )
            results.append({"op": "patch", "index": index, **out})
            if not out.get("ok"):
                raise ValueError(out.get("message") or f"patch[{index}] 失败")
        for index, item in enumerate(connects):
            out = canvas_connect_action(
                canvas_id=cid,
                source=item.get("source") or item.get("from_node"),
                target=item.get("target") or item.get("to_node"),
                kind=item.get("kind") or "media",
            )
            results.append({"op": "connect", "index": index, **out})
            if not out.get("ok"):
                raise ValueError(out.get("message") or f"connect[{index}] 失败")
        for index, item in enumerate(deletes):
            out = canvas_delete_node_action(
                canvas_id=cid,
                node_id=_plan_node_id(item),
            )
            results.append({"op": "delete", "index": index, **out})
            if not out.get("ok"):
                raise ValueError(out.get("message") or f"delete[{index}] 失败")
    except ValueError as exc:
        rolled_back = False
        restore_error = ""
        try:
            canvas_ops.restore_snapshot(int(snap["snapshot_id"]), canvas_id=cid)
            rolled_back = True
        except ValueError as restore_exc:
            restore_error = str(restore_exc)
        out_fail: dict[str, Any] = {
            "ok": False,
            "canvas_id": cid,
            "rolled_back": rolled_back,
            "snapshot_id": snap.get("snapshot_id"),
            "message": str(exc),
            "results": results,
        }
        if restore_error:
            out_fail["restore_error"] = restore_error
        return out_fail
    lint = canvas_ops.validate_canvas(cid)
    added = [
        _added_node_id(row)
        for row in results
        if row.get("op") == "add" and row.get("ok")
    ]
    added = [nid for nid in added if nid]
    payload = {
        "ok": True,
        "canvas_id": cid,
        "snapshot_id": snap.get("snapshot_id"),
        "count": len(results),
        "results": results,
        "validate": {"error_count": lint.get("error_count"), "warning_count": lint.get("warning_count")},
    }
    if added and _opt_bool(params.get("follow")) is not False:
        latch = _follow_canvas(cid, added)
        if latch.get("ok"):
            payload["agentFocus"] = {
                "nonce": latch.get("nonce"),
                "node_ids": latch.get("node_ids"),
            }
    return payload


def _table_file_path(raw: Any) -> str:
    from pathlib import Path

    from extensions.paths import plugin_data_root

    text = str(raw or "").strip()
    if not text:
        return ""
    path = Path(text)
    if path.is_absolute():
        return str(path)
    return str(plugin_data_root("fashion_studio") / text)


def _table_ids(params: dict[str, Any]) -> tuple[int | None, str]:
    cid = _opt_int(params.get("canvas_id") if params.get("canvas_id") is not None else params.get("id"))
    node_id = str(params.get("node_id") or "").strip()
    return cid, node_id


def _load_data_table(cid: int, node_id: str) -> dict[str, Any]:
    import table_ops

    contract = canvas_ops.get_node_contract(cid, node_id)
    if contract.get("type") != "dataTable":
        raise ValueError("只能用于 dataTable")
    data = canvas_ops._as_dict(
        next(
            (
                n.get("data")
                for n in canvas_ops.load_flow(cid)[0]["nodes"]
                if isinstance(n, dict) and str(n.get("id")) == node_id
            ),
            {},
        )
    )
    return table_ops.normalize_table(data)


def _write_data_table(cid: int, node_id: str, table: dict[str, Any], extra: dict[str, Any] | None = None) -> dict[str, Any]:
    import table_ops

    out = canvas_ops.patch_node_vars(
        cid,
        node_id,
        {"label": table.get("label") or "分镜表", "columns": table["columns"], "rows": table["rows"]},
        allow_table_replace=True,
    )
    out["table"] = table_ops.public_table(table)
    if extra:
        out.update(extra)
    return out


def _assert_asset_ids(ids: list[Any]) -> None:
    missing: list[str] = []
    for raw in ids:
        token = str(raw).strip()
        if not token.isdigit() or get_asset(int(token)) is None:
            missing.append(token)
    if missing:
        raise ValueError(f"素材不存在: {', '.join(missing)}")


def _collect_asset_ids_from_cells(table: dict[str, Any], cells: list[dict[str, Any]]) -> list[str]:
    import table_ops

    ids: list[str] = []
    for item in cells:
        if not isinstance(item, dict):
            continue
        mode = str(item.get("mode") or "set")
        if mode not in {"set", "append"}:
            continue
        try:
            col = table_ops.resolve_col(table["columns"], item.get("col") or item.get("column"))
        except ValueError:
            continue
        if str(col.get("type")) != "asset[]":
            continue
        ids.extend(str(x) for x in table_ops.coerce_cell(item.get("value"), "asset[]"))
    return ids


def _collect_asset_ids_from_records(table: dict[str, Any], records: list[Any]) -> list[str]:
    import table_ops

    ids: list[str] = []
    for raw in records:
        if not isinstance(raw, dict):
            continue
        payload = raw.get("cells")
        src = payload if isinstance(payload, dict) else raw
        if not isinstance(src, dict):
            continue
        for key, value in src.items():
            if str(key) in {"id", "cells"}:
                continue
            try:
                col = table_ops.resolve_col(table["columns"], key)
            except ValueError:
                continue
            if str(col.get("type")) != "asset[]":
                continue
            ids.extend(str(x) for x in table_ops.coerce_cell(value, "asset[]"))
    return ids


def table_get_action(**params: Any) -> dict[str, Any]:
    import table_ops

    cid, node_id = _table_ids(params)
    if cid is None or not node_id:
        return _fail("canvas_id 与 node_id 必填")
    try:
        table = _load_data_table(cid, node_id)
        columns = _json_list(
            params.get("columns") if params.get("columns") not in (None, "") else params.get("columns_json")
        )
        offset = _opt_int(params.get("offset")) or 0
        limit = _opt_int(params.get("limit")) or table_ops.MAX_ROWS
        view = table_ops.public_table(
            table,
            offset=offset,
            limit=limit,
            column_keys=[str(x) for x in columns] or None,
        )
        return {"ok": True, "canvas_id": cid, "node_id": node_id, "type": "dataTable", **view}
    except ValueError as exc:
        return _fail(str(exc))


def table_set_cells_action(**params: Any) -> dict[str, Any]:
    import table_ops

    cid, node_id = _table_ids(params)
    if cid is None or not node_id:
        return _fail("canvas_id 与 node_id 必填")
    cells = _json_list(params.get("cells") if params.get("cells") not in (None, "") else params.get("cells_json"))
    try:
        table = _load_data_table(cid, node_id)
        _assert_asset_ids(_collect_asset_ids_from_cells(table, [c for c in cells if isinstance(c, dict)]))
        nxt, changed = table_ops.set_cells(table, cells)
        return _write_data_table(cid, node_id, nxt, {"changed": changed, "changed_count": len(changed)})
    except ValueError as exc:
        return _fail(str(exc))


def table_insert_rows_action(**params: Any) -> dict[str, Any]:
    import table_ops

    cid, node_id = _table_ids(params)
    if cid is None or not node_id:
        return _fail("canvas_id 与 node_id 必填")
    records = _json_list(params.get("rows") if params.get("rows") not in (None, "") else params.get("rows_json"))
    try:
        table = _load_data_table(cid, node_id)
        _assert_asset_ids(_collect_asset_ids_from_records(table, records))
        nxt, inserted = table_ops.insert_rows(table, records, at=params.get("at") or "append")
        return _write_data_table(cid, node_id, nxt, {"inserted": inserted, "inserted_count": len(inserted)})
    except ValueError as exc:
        return _fail(str(exc))


def table_delete_rows_action(**params: Any) -> dict[str, Any]:
    import table_ops

    cid, node_id = _table_ids(params)
    if cid is None or not node_id:
        return _fail("canvas_id 与 node_id 必填")
    keys = _json_list(params.get("rows") if params.get("rows") not in (None, "") else params.get("rows_json"))
    if not keys:
        raw = params.get("row")
        if raw not in (None, ""):
            keys = [raw]
    try:
        table = _load_data_table(cid, node_id)
        nxt, deleted = table_ops.delete_rows(table, keys)
        return _write_data_table(cid, node_id, nxt, {"deleted": deleted, "deleted_count": len(deleted)})
    except ValueError as exc:
        return _fail(str(exc))


def table_edit_columns_action(**params: Any) -> dict[str, Any]:
    import table_ops

    cid, node_id = _table_ids(params)
    if cid is None or not node_id:
        return _fail("canvas_id 与 node_id 必填")
    try:
        table = _load_data_table(cid, node_id)
        nxt = table_ops.edit_columns(
            table,
            op=str(params.get("op") or ""),
            name=str(params.get("name") or ""),
            col_type=str(params.get("type") or params.get("col_type") or ""),
            col=str(params.get("col") or params.get("column") or ""),
            at=params.get("at"),
        )
        return _write_data_table(cid, node_id, nxt)
    except ValueError as exc:
        return _fail(str(exc))


def table_import_action(**params: Any) -> dict[str, Any]:
    import table_io
    import table_ops

    cid = _opt_int(params.get("canvas_id") if params.get("canvas_id") is not None else params.get("id"))
    node_id = str(params.get("node_id") or "").strip()
    path = _table_file_path(params.get("file_path") or params.get("path"))
    if cid is None or not node_id:
        return _fail("canvas_id 与 node_id 必填")
    if not path:
        return _fail("file_path 必填")
    try:
        contract = canvas_ops.get_node_contract(cid, node_id)
        if contract.get("type") != "dataTable":
            return _fail("table_import 只能用于 dataTable")
        current = canvas_ops._as_dict(
            next(
                (
                    n.get("data")
                    for n in canvas_ops.load_flow(cid)[0]["nodes"]
                    if isinstance(n, dict) and str(n.get("id")) == node_id
                ),
                {},
            )
        )
        headers, body = table_io.read_xlsx(path)
        nxt = table_ops.table_from_records(headers, body, existing=current)
        patched = canvas_ops.patch_node_vars(
            cid,
            node_id,
            {"columns": nxt["columns"], "rows": nxt["rows"], "label": nxt.get("label") or "分镜表"},
            allow_table_replace=True,
        )
        warns = table_ops.cap_warnings(len(headers), len(body))
        if warns:
            patched["warnings"] = warns
        return patched
    except ValueError as exc:
        return _fail(str(exc))
    except OSError as exc:
        return _fail(f"读不到表格文件: {exc}")


def table_export_action(**params: Any) -> dict[str, Any]:
    import table_io
    import table_ops

    cid = _opt_int(params.get("canvas_id") if params.get("canvas_id") is not None else params.get("id"))
    node_id = str(params.get("node_id") or "").strip()
    if cid is None or not node_id:
        return _fail("canvas_id 与 node_id 必填")
    try:
        contract = canvas_ops.get_node_contract(cid, node_id)
        if contract.get("type") != "dataTable":
            return _fail("table_export 只能用于 dataTable")
        data = canvas_ops._as_dict(
            next(
                (
                    n.get("data")
                    for n in canvas_ops.load_flow(cid)[0]["nodes"]
                    if isinstance(n, dict) and str(n.get("id")) == node_id
                ),
                {},
            )
        )
        table = table_ops.normalize_table(data)
        dest = _table_file_path(params.get("file_path") or params.get("path"))
        if not dest:
            from extensions.paths import plugin_data_root

            dest = str(plugin_data_root("fashion_studio") / "files" / f"table-{cid}-{node_id}.xlsx")
        written = table_io.write_xlsx(dest, table)
        return {"ok": True, "file_path": written, "canvas_id": cid, "node_id": node_id}
    except ValueError as exc:
        return _fail(str(exc))
    except OSError as exc:
        return _fail(f"写表格失败: {exc}")


def custom_node_validate_action(**params: Any) -> dict[str, Any]:
    try:
        spec = custom_nodes.normalize_spec(_spec_from_params(params))
    except ValueError as exc:
        return {"ok": False, "valid": False, "message": str(exc)}
    return {"ok": True, "valid": True, "node": spec, "message": f"规格可用，type={spec['type']}"}


def canvas_disconnect_action(**params: Any) -> dict[str, Any]:
    cid = _opt_int(params.get("canvas_id") if params.get("canvas_id") is not None else params.get("id"))
    if cid is None:
        return _fail("canvas_id 无效")
    try:
        return canvas_ops.disconnect_nodes(
            cid,
            edge_id=str(params.get("edge_id") or "").strip() or None,
            source=str(params.get("source") or "").strip() or None,
            target=str(params.get("target") or "").strip() or None,
        )
    except ValueError as exc:
        return _fail(str(exc))


def _spec_from_params(params: dict[str, Any]) -> dict[str, Any]:
    raw = params.get("spec") if params.get("spec") not in (None, "") else None
    if raw is None:
        raw = params.get("spec_json")
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError(f"spec_json 无效: {exc}") from exc
        if not isinstance(parsed, dict):
            raise ValueError("spec_json 必须是对象")
        return parsed
    if isinstance(raw, dict):
        return raw
    return {k: v for k, v in params.items() if v is not None and k not in {"spec", "spec_json"}}


def custom_node_schema_action(**params: Any) -> dict[str, Any]:
    return {
        "ok": True,
        "schema": custom_nodes.schema_doc(),
        "dir": str(custom_nodes.custom_node_dir()),
    }


def custom_node_list_action(**params: Any) -> dict[str, Any]:
    nodes = custom_nodes.list_specs()
    return {
        "ok": True,
        "nodes": nodes,
        "rows": nodes,
        "dir": str(custom_nodes.custom_node_dir()),
    }


def custom_node_get_action(**params: Any) -> dict[str, Any]:
    type_id = str(params.get("type") or params.get("node_type") or "").strip()
    spec = custom_nodes.get_spec(type_id)
    if spec is None:
        return _fail(f"自定义节点不存在: {type_id or '?'}")
    return {"ok": True, "node": spec}


def custom_node_upsert_action(**params: Any) -> dict[str, Any]:
    try:
        spec = custom_nodes.upsert_spec(_spec_from_params(params))
    except ValueError as exc:
        return _fail(str(exc))
    return {
        "ok": True,
        "node": spec,
        "dir": str(custom_nodes.custom_node_dir()),
        "message": f"已保存自定义节点 {spec['type']}，可用 canvas_add_node type={spec['type']}",
    }


def custom_node_delete_action(**params: Any) -> dict[str, Any]:
    type_id = str(params.get("type") or params.get("node_type") or "").strip()
    if not custom_nodes.delete_spec(type_id):
        return _fail(f"自定义节点不存在: {type_id or '?'}")
    return {"ok": True, "deleted": type_id}


def query_trash_assets_action(**params: Any) -> dict[str, Any]:
    media_kind = (
        str(params["media_kind"]).strip() if params.get("media_kind") not in (None, "") else None
    )
    keyword = str(params["keyword"]).strip() if params.get("keyword") not in (None, "") else None
    limit = _opt_int(params.get("limit")) or 200
    rows = query_trash_assets(media_kind=media_kind, keyword=keyword, limit=limit)
    try:
        trash_total = count_trash_assets()
    except Exception:
        trash_total = len(rows)
    return {"ok": True, "rows": rows, "count": len(rows), "trash_total": trash_total}


def get_asset_action(**params: Any) -> dict[str, Any]:
    aid = _opt_int(params.get("id") if params.get("id") is not None else params.get("asset_id"))
    if aid is None:
        return {"ok": False, "message": "id 无效"}
    row = get_asset(aid)
    if not row:
        return {"ok": False, "message": "素材不存在"}
    from asset_link import present_asset_paths

    shown = present_asset_paths(row)
    return {"ok": True, "asset": shown, "rows": [shown]}


def update_asset_action(**params: Any) -> dict[str, Any]:
    """Rename / regroup / retag without touching the on-disk file."""
    clean = {k: v for k, v in params.items() if v is not None}
    aid = _opt_int(clean.get("id") if clean.get("id") is not None else clean.get("asset_id"))
    if aid is None:
        return {"ok": False, "affected_rows": 0, "message": "id 无效"}
    current = get_asset(aid)
    if not current:
        return {"ok": False, "affected_rows": 0, "message": "素材不存在"}
    patch: dict[str, Any] = {}
    if "title" in clean:
        title = str(clean.get("title") or "").strip()
        if not title:
            return {"ok": False, "affected_rows": 0, "message": "title 不能为空"}
        patch["title"] = title
    if "group_id" in clean:
        gid = _opt_int(clean.get("group_id"))
        patch["group_id"] = gid if gid is not None and gid > 0 else None
    for key in (
        "thumbnail_path",
        "width",
        "height",
        "source",
        "ai_metadata",
        "media_kind",
        "duration_ms",
        "codec",
        "file_size",
        "mime_type",
    ):
        if key in clean:
            patch[key] = clean[key]
    tags = _parse_tag_list(clean.get("tags")) if "tags" in clean else None
    if patch:
        update_asset(aid, **patch)
    if tags is not None:
        set_asset_tags(aid, tags)
    if not patch and tags is None:
        return {"ok": True, "affected_rows": 0, "asset": current, "rows": [current]}
    row = get_asset(aid) or current
    return {"ok": True, "affected_rows": 1, "asset": row, "rows": [row]}


def list_asset_tags_action(**params: Any) -> dict[str, Any]:
    limit = _opt_int(params.get("limit")) or 1000
    rows = list_asset_tags(limit=limit)
    return {"ok": True, "tags": rows, "rows": rows}


def purge_trash_assets_action(**params: Any) -> dict[str, Any]:
    """Hard-delete every trashed asset; does not touch the active library."""
    deleted = purge_trash_assets()
    return {
        "ok": True,
        "deleted": deleted,
        "affected_rows": deleted,
        "message": f"已清空 {deleted} 个" if deleted else "垃圾桶已是空的",
    }


def wm_scene_list_action(**params: Any) -> dict[str, Any]:
    kind = (
        str(params["kind"]).strip() if params.get("kind") not in (None, "") else None
    )
    limit = _opt_int(params.get("limit")) or 200
    rows = list_wm_scenes(kind=kind, limit=limit)
    return {"ok": True, "rows": rows, "count": len(rows)}


def wm_scene_get_action(**params: Any) -> dict[str, Any]:
    sid = _opt_int(params.get("id") or params.get("scene_id"))
    if not sid:
        return _fail("缺少场景 id")
    row = get_wm_scene(sid)
    if not row:
        return _fail(f"场景存档不存在: {sid}")
    return {"ok": True, "row": row, "scene": row.get("scene") or {}}


def wm_scene_save_action(**params: Any) -> dict[str, Any]:
    name = str(params.get("name") or "").strip()
    if not name:
        return _fail("场景名称不能为空")
    scene = params.get("scene")
    if isinstance(scene, str):
        try:
            scene = json.loads(scene)
        except (TypeError, ValueError):
            return _fail("scene 不是合法 JSON")
    if not isinstance(scene, dict):
        return _fail("scene 必须是对象（WmScene）")
    try:
        out = save_wm_scene(
            name,
            scene,
            kind=str(params.get("kind") or "custom"),
            note=(str(params["note"]).strip() if params.get("note") else None),
            scene_id=_opt_int(params.get("id") or params.get("scene_id")),
        )
    except ValueError as exc:
        return _fail(str(exc))
    return {
        "ok": True,
        **out,
        "message": f"已保存场景「{out['name']}」（{out['box_count']} 件）",
    }


def wm_scene_delete_action(**params: Any) -> dict[str, Any]:
    sid = _opt_int(params.get("id") or params.get("scene_id"))
    if not sid:
        return _fail("缺少场景 id")
    if not delete_wm_scene(sid):
        return _fail(f"场景存档不存在: {sid}")
    return {"ok": True, "deleted": sid}


def _model_payload(**params: Any) -> dict[str, Any]:
    raw = params.get("spec_json") or params.get("spec") or params.get("row")
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError(f"spec_json 不是合法 JSON: {exc}") from exc
        if isinstance(parsed, dict):
            return parsed
        raise ValueError("spec_json 必须是对象")
    if isinstance(raw, dict):
        return dict(raw)
    extras = _json_obj(params.get("extras_json") or params.get("extras"))
    return {
        "id": params.get("id") or params.get("model_id"),
        "media": params.get("media"),
        "adapter": params.get("adapter"),
        "model": params.get("model"),
        "endpoint": params.get("endpoint"),
        "enabled": params.get("enabled"),
        "secret_slot": params.get("secret_slot"),
        "extras": extras,
    }


def list_models_action(**params: Any) -> dict[str, Any]:
    from providers import model_bus

    out = model_bus.list_public_models()
    return {
        "ok": True,
        **out,
        "summary": (
            f"{out['row_count']} 条模型；默认图像 {out['default']} / 视频 {out['default_video']}"
            f" / TTS {out.get('default_tts')} / ASR {out.get('default_asr')}"
        ),
    }


def get_model_schema_action(**params: Any) -> dict[str, Any]:
    from providers import model_bus

    schema = model_bus.model_schema()
    return {"ok": True, "schema": schema, "summary": "模型配置 schema（主脑可写 Key）"}


def upsert_model_action(**params: Any) -> dict[str, Any]:
    from providers import model_bus

    try:
        row = model_bus.upsert_model(_model_payload(**params))
    except ValueError as exc:
        return _fail(str(exc))
    return {
        "ok": True,
        "model": row,
        "summary": f"已保存模型 {row['id']}（{row['adapter']}/{row['media']}，{row['runtime']}）",
    }


def remove_model_action(**params: Any) -> dict[str, Any]:
    from providers import model_bus

    mid = str(params.get("id") or params.get("model_id") or "").strip()
    try:
        ok = model_bus.remove_model(mid)
    except ValueError as exc:
        return _fail(str(exc))
    if not ok:
        return _fail(f"找不到用户模型: {mid or '?'}")
    return {
        "ok": True,
        "deleted": mid,
        "summary": f"已下线用户模型 {mid}。若没有其它模型共用它的密钥槽，设置中的 API Key 已一并移除",
    }


def set_default_model_action(**params: Any) -> dict[str, Any]:
    from providers import model_bus

    try:
        out = model_bus.set_default_model(
            str(params.get("media") or ""),
            str(params.get("id") or params.get("model_id") or ""),
        )
    except ValueError as exc:
        return _fail(str(exc))
    return {
        "ok": True,
        **out,
        "summary": f"默认 {out['media']} 已设为 {out['id']}",
    }


def set_model_secret_action(**params: Any) -> dict[str, Any]:
    from providers import model_bus

    slot = str(params.get("secret_slot") or params.get("key") or "").strip()
    value = params.get("value")
    try:
        out = model_bus.set_model_secret(slot, None if value is None else str(value))
    except ValueError as exc:
        return _fail(str(exc))
    return {
        "ok": True,
        **out,
        "summary": (
            f"已清除 {out['secret_slot']}"
            if out.get("cleared")
            else f"已保存 {out['secret_slot']}（{out.get('key_hint') or '已配置'}）"
        ),
    }


def _annotate_redraw_prompt(dsl: dict[str, Any], extra: str = "") -> str:
    import annotate_dsl

    parts = [annotate_dsl.ANNOTATE_REF_PROMPT]
    note = str(dsl.get("note") or "").strip()
    if note:
        parts.append(note)
    extra_s = str(extra or "").strip()
    if extra_s and extra_s not in note:
        parts.append(extra_s)
    return "\n".join(parts)


def _start_extension_job(job_params: dict[str, Any], canvas_id: int, node_id: str) -> dict[str, Any]:
    try:
        from extensions.jobs import get_extension_job_manager
    except ImportError:
        return _fail("无法提交生成任务（宿主 Job 管理器不可用）")
    import job_common

    stamped = dict(job_params)
    extra = job_common.look_fields_from_canvas_node(
        {"canvas_id": canvas_id, "canvas_node_id": node_id}
    )
    for key, value in extra.items():
        if stamped.get(key) in (None, ""):
            stamped[key] = value
    job_params = stamped
    try:
        mgr = get_extension_job_manager()
        job = mgr.start_job("fashion_studio", params=job_params)
    except Exception as exc:  # noqa: BLE001
        return _fail(str(exc) or "提交生成任务失败")
    job_id = ""
    if isinstance(job, dict):
        job_id = str(job.get("job_id") or job.get("id") or "").strip()
    else:
        job_id = str(getattr(job, "job_id", "") or "").strip()
    if not job_id:
        return _fail("提交生成任务未返回 job_id")
    stamped = canvas_ops.stamp_job_on_node(int(canvas_id), str(node_id), job_id)
    stamped["job_id"] = job_id
    stamped["summary"] = f"已提交生成任务 {job_id[:8]}"
    return stamped


def _start_ai_generate_job(
    canvas_id: int,
    node_id: str,
    *,
    prompt: str,
    data: dict[str, Any],
    asset_ids: list[int],
) -> dict[str, Any]:
    import job_envelope

    params = job_envelope.build_ai_generate_job_params(
        canvas_id, node_id, prompt=prompt, data=data, asset_ids=asset_ids
    )
    return _start_extension_job(params, canvas_id, node_id)


def _custom_generate_spec(node_type: str) -> dict[str, Any] | None:
    spec = custom_nodes.get_spec(str(node_type or "").strip())
    if not isinstance(spec, dict):
        return None
    if str(spec.get("kind") or "") != "generate":
        return None
    return spec


def _start_custom_generate_job(
    canvas_id: int,
    node_id: str,
    *,
    spec: dict[str, Any],
    vars_: dict[str, Any],
    data: dict[str, Any],
    prompt: str,
) -> dict[str, Any]:
    backend = str((spec.get("generate") or {}).get("backend") or "").strip().lower()
    if backend == "comfyui":
        return _fail(
            "自定义 Comfy 种类请选用已有超市行后走 comfyui 提交",
            code="market_not_selected",
        )
    if backend not in {"http_json", "model_bus"}:
        return _fail(f"不支持的 generate.backend: {backend or '?'}", code="unsupported_type")
    if not prompt:
        return _fail("生成节点提示词为空", code="empty_prompt")
    import job_envelope

    job_params = job_envelope.build_custom_generate_job_params(
        canvas_id,
        node_id,
        spec=spec,
        vars_=vars_,
        data=data,
        prompt=prompt,
    )
    return _start_extension_job(job_params, canvas_id, node_id)


def _slot_asset_ids(slots: list[Any]) -> list[int]:
    asset_ids: list[int] = []
    for slot in slots:
        if not isinstance(slot, dict):
            continue
        raw = slot.get("assetId") if "assetId" in slot else slot.get("asset_id")
        try:
            aid = int(raw) if raw not in (None, "") else 0
        except (TypeError, ValueError):
            aid = 0
        if aid > 0 and aid not in asset_ids:
            asset_ids.append(aid)
    return asset_ids


def _slot_url(slot: dict[str, Any]) -> str:
    for key in ("url", "mediaUrl", "resultUrl"):
        val = slot.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    aid = slot.get("assetId") if "assetId" in slot else slot.get("asset_id")
    try:
        num = int(aid) if aid not in (None, "") else 0
    except (TypeError, ValueError):
        num = 0
    if num > 0:
        return f"/agent/extensions/fashion_studio/library?asset_id={num}"
    return ""


def _video_media_items(mode: str, slots: list[Any]) -> list[dict[str, Any]]:
    images = [s for s in slots if isinstance(s, dict) and str(s.get("kind") or "image") == "image"]
    videos = [s for s in slots if isinstance(s, dict) and str(s.get("kind") or "") == "video"]
    audios = [s for s in slots if isinstance(s, dict) and str(s.get("kind") or "") == "audio"]

    def pack(typ: str, slot: dict[str, Any]) -> dict[str, Any]:
        raw = slot.get("assetId") if "assetId" in slot else slot.get("asset_id")
        try:
            aid = int(raw) if raw not in (None, "") else 0
        except (TypeError, ValueError):
            aid = 0
        item: dict[str, Any] = {"type": typ, "url": _slot_url(slot) or "asset"}
        if aid > 0:
            item["asset_id"] = aid
        return item

    if mode == "t2v":
        return []
    if mode == "first_frame":
        if len(images) != 1:
            raise ValueError("首帧模式需要恰好 1 张参考图")
        return [pack("first_frame", images[0])]
    if mode == "first_last_frame":
        if len(images) < 2:
            raise ValueError("首尾帧模式需要 2 张参考图")
        return [pack("first_frame", images[0]), pack("last_frame", images[1])]
    items = [pack("reference_image", s) for s in images]
    items.extend(pack("reference_video", s) for s in videos)
    items.extend(pack("reference_audio", s) for s in audios)
    if not items:
        raise ValueError("全能参考模式需要至少 1 个参考素材")
    return items


def _node_data(canvas_id: int, node_id: str) -> dict[str, Any]:
    doc, _row = canvas_ops.load_flow(int(canvas_id))
    nodes = [n for n in doc["nodes"] if isinstance(n, dict)]
    node = next((n for n in nodes if str(n.get("id") or "") == str(node_id)), None)
    if node is None:
        raise ValueError(f"节点不存在: {node_id}")
    return _as_dict_node(node.get("data"))


def _as_dict_node(raw: Any) -> dict[str, Any]:
    return dict(raw) if isinstance(raw, dict) else {}


def _rh_upload_asset_id(asset_id: int) -> str:
    import job_rh

    return job_rh.upload_asset_by_id(int(asset_id))


def canvas_apply_annotate_action(**params: Any) -> dict[str, Any]:
    cid = _opt_int(params.get("canvas_id") if params.get("canvas_id") is not None else params.get("id"))
    node_id = str(params.get("node_id") or "").strip()
    if cid is None or not node_id:
        return _fail("canvas_id 与 node_id 必填")
    dsl = _json_obj(params.get("annotate_dsl") or params.get("annotateDsl"))
    try:
        if isinstance(dsl, dict) and dsl:
            # apply/redraw/run inside the JSON are intent flags for patch_node,
            # which burns immediately. This tool burns once below; leaving them
            # in would clear marks and then fail with「没有可应用的标注」.
            patch_dsl = dict(dsl)
            patch_dsl.pop("apply", None)
            patch_dsl.pop("redraw", None)
            patch_dsl.pop("run", None)
            if patch_dsl:
                canvas_ops.patch_node_vars(cid, node_id, {"annotateDsl": patch_dsl})
        return canvas_ops.apply_node_annotate(cid, node_id, require_marks=True)
    except ValueError as exc:
        return _fail(str(exc))


def _prepare_market_node(
    canvas_id: int,
    node_id: str,
    ntype: str,
    data: dict[str, Any],
    prompt: str,
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Bind a listed RH/Comfy row, then write the node prompt into its workflow field."""
    catalog_id = str(data.get("marketAppId") or "").strip()
    if not catalog_id or ntype not in {"runninghub", "comfyui"}:
        return data, None
    payload = dict(data)
    payload["marketAppId"] = catalog_id
    try:
        hydrated = canvas_ops.apply_listed_catalog(ntype, payload)
    except ValueError as exc:
        return data, _fail(str(exc))
    import node_contract

    text = str(prompt or "").strip()
    key_fn = (
        node_contract.rh_primary_prompt_field_key
        if ntype == "runninghub"
        else node_contract.comfy_primary_prompt_field_key
    )
    if text:
        node_contract.lock_workflow_prompt(hydrated, text)
        hydrated["prompt"] = text
        hydrated["promptText"] = text
    else:
        key = key_fn(hydrated)
        values = hydrated.get("fieldValues")
        if key and isinstance(values, dict):
            cleared = dict(values)
            cleared[key] = ""
            hydrated["fieldValues"] = cleared
    stored: dict[str, Any] = {}
    for key in (
        "marketAppId",
        "webappId",
        "appName",
        "prompt",
        "promptText",
        "rhApiKind",
        "apiEndpoint",
    ):
        if hydrated.get(key) not in (None, ""):
            stored[key] = hydrated.get(key)
    info = hydrated.get("nodeInfoList")
    if isinstance(info, list) and info:
        stored["nodeInfoList"] = info
    if isinstance(hydrated.get("fieldValues"), dict):
        stored["fieldValues"] = hydrated.get("fieldValues")
    if stored:
        canvas_ops.update_node(canvas_id, node_id, data=stored)
    return hydrated, None


def canvas_run_generate_action(**params: Any) -> dict[str, Any]:
    """Submit a generate-class node job after human authorization (MCP, not page click)."""
    import look_ops
    import run_node

    cid = _opt_int(params.get("canvas_id") if params.get("canvas_id") is not None else params.get("id"))
    node_id = str(params.get("node_id") or "").strip()
    if cid is None or not node_id:
        return _fail("canvas_id 与 node_id 必填")

    def done(out: dict[str, Any]) -> dict[str, Any]:
        return _stamp_run_failure(cid, node_id, out)

    want_up = _opt_bool(params.get("ensure_upstream"))
    if want_up is not False:
        prepared = run_node.run_upstream(cid, node_id)
        if not prepared.get("ok"):
            return done(prepared)
    try:
        contract = canvas_ops.get_node_contract(cid, node_id)
    except ValueError as exc:
        return done(_fail(str(exc)))
    ntype = str(contract.get("type") or "")
    if ntype in look_ops.BATCH_TYPES:
        return canvas_look_run_action(
            canvas_id=cid,
            node_id=node_id,
            looks=params.get("looks") or params.get("look_indexes"),
        )
    custom_spec = _custom_generate_spec(ntype)
    if ntype not in look_ops.ENGINE_TYPES and custom_spec is None:
        return done(
            _fail(
                "canvas_run_generate 只用于 aiGenerate / aiVideoGenerate / aiTts / runninghub / comfyui / Look / 自定义 generate",
                code="unsupported_type",
            )
        )
    raw_vars = contract.get("vars")
    vars_: dict[str, Any] = raw_vars if isinstance(raw_vars, dict) else {}
    raw_slots = contract.get("incomingMedia")
    slots: list[Any] = raw_slots if isinstance(raw_slots, list) else []
    prompt = str(params.get("prompt") or vars_.get("prompt") or vars_.get("promptText") or "").strip()
    try:
        data = _node_data(cid, node_id)
    except ValueError as exc:
        return done(_fail(str(exc)))
    if _opt_bool(params.get("force")) is not True:
        block = _generate_billing_block(data)
        if block:
            return {
                "ok": True,
                "skipped": True,
                "code": block,
                "canvas_id": cid,
                "node_id": node_id,
                "summary": "该 look 已有任务，未重复提交",
                "message": "该 look 已有任务，未重复提交",
            }
    if ntype == "aiGenerate":
        if not prompt:
            return done(_fail("生图节点提示词为空", code="empty_prompt"))
        return done(
            _start_ai_generate_job(
                cid, node_id, prompt=prompt, data=vars_, asset_ids=_slot_asset_ids(slots)
            )
        )
    if ntype == "aiVideoGenerate":
        mode = str(vars_.get("mode") or data.get("mode") or "t2v").strip() or "t2v"
        if mode == "t2v" and not prompt:
            return done(_fail("文生视频需要提示词", code="empty_prompt"))
        try:
            media = _video_media_items(mode, slots)
        except ValueError as exc:
            return done(_fail(str(exc), code="missing_reference"))
        import job_envelope

        job_params = job_envelope.build_video_generate_job_params(
            cid,
            node_id,
            prompt=prompt,
            mode=mode,
            media=media,
            data=data,
            vars_=vars_,
        )
        return done(_start_extension_job(job_params, cid, node_id))
    if ntype == "aiTts":
        if not prompt:
            return done(_fail("语音合成需要文本", code="empty_prompt"))
        clone_ids = _slot_asset_ids(slots)
        import job_envelope

        job_params = job_envelope.build_tts_generate_job_params(
            cid,
            node_id,
            prompt=prompt,
            data=data,
            vars_=vars_,
            clone_ids=clone_ids,
        )
        return done(_start_extension_job(job_params, cid, node_id))
    if ntype == "runninghub":
        catalog_id = str(vars_.get("marketAppId") or data.get("marketAppId") or "").strip()
        if catalog_id:
            data["marketAppId"] = catalog_id
        data, bind_err = _prepare_market_node(cid, node_id, ntype, data, prompt)
        if bind_err:
            return done(bind_err)
        webapp = str(data.get("webappId") or data.get("webapp_id") or "").strip()
        api_kind = str(data.get("rhApiKind") or "").strip().lower()
        api_endpoint = str(data.get("apiEndpoint") or "").strip()
        standard = api_kind == "standard" and bool(api_endpoint)
        if not webapp and not standard:
            return done(
                _fail(
                    "RunningHub 未选择应用。先 canvas_list_workflows(kind=runninghub) 与人类确认，再 patch marketAppId",
                    code="market_not_selected",
                )
            )
        node_info = data.get("nodeInfoList")
        if not isinstance(node_info, list) or not node_info:
            return done(
                _fail(
                    "RunningHub 工作流字段为空。请先确认应用并完成对照后再提交",
                    code="market_not_selected",
                )
            )
        try:
            import rh_submit_plan

            def _upload_for_run(asset_id: int) -> str:
                import job_rh

                return job_rh.upload_asset_by_id(int(asset_id), standard=standard)

            bound_info = rh_submit_plan.apply_rh_submit_plan(
                [x for x in node_info if isinstance(x, dict)],
                _as_dict_node(data.get("fieldValues")),
                slots,
                upload_asset=_upload_for_run,
                reuse_remote=standard,
            )
        except ValueError as exc:
            return done(_fail(str(exc)))
        except Exception as exc:  # noqa: BLE001
            return done(_fail(str(exc) or "RunningHub 参考图上传失败"))
        import job_envelope

        job_params = job_envelope.build_rh_submit_job_params(
            cid,
            node_id,
            webapp_id=webapp,
            node_info_list=bound_info,
            instance_type=str(data.get("instanceType") or "").strip() or None,
            observe=True,
            prompt=prompt,
        )
        if standard:
            job_params["apiKind"] = "standard"
            job_params["apiEndpoint"] = api_endpoint
        return done(_start_extension_job(job_params, cid, node_id))
    if custom_spec is not None:
        backend = str((custom_spec.get("generate") or {}).get("backend") or "").strip().lower()
        if backend != "comfyui":
            return done(
                _start_custom_generate_job(
                    cid,
                    node_id,
                    spec=custom_spec,
                    vars_=vars_,
                    data=data,
                    prompt=prompt,
                )
            )
    catalog = str(vars_.get("marketAppId") or data.get("marketAppId") or "").strip()
    if not catalog:
        return done(
            _fail(
                "Comfy 未选用超市行。先 canvas_list_workflows(kind=comfyui) 与人类确认后再 patch marketAppId",
                code="market_not_selected",
            )
        )
    data["marketAppId"] = catalog
    data, bind_err = _prepare_market_node(cid, node_id, "comfyui", data, prompt)
    if bind_err:
        return done(bind_err)
    import node_contract

    prompt_key = node_contract.comfy_primary_prompt_field_key(data)
    raw_fields = data.get("fieldValues")
    field_values: dict[str, Any] = raw_fields if isinstance(raw_fields, dict) else {}
    if prompt_key and not str(field_values.get(prompt_key) or "").strip():
        return done(
            _fail(
                "Comfy 提示词为空。先把文案写入节点 prompt 后再提交",
                code="empty_prompt",
            )
        )
    import job_envelope

    node_info = data.get("nodeInfoList")
    job_params = job_envelope.build_comfy_generate_job_params(
        cid,
        node_id,
        catalog_id=catalog,
        field_values=field_values,
        node_info_list=node_info if isinstance(node_info, list) else None,
    )
    return done(_start_extension_job(job_params, cid, node_id))


def canvas_cancel_action(**params: Any) -> dict[str, Any]:
    import job_lifecycle

    cid = _opt_int(params.get("canvas_id") if params.get("canvas_id") is not None else params.get("id"))
    node_id = str(params.get("node_id") or "").strip()
    if cid is None or not node_id:
        return _fail("canvas_id 与 node_id 必填")
    return job_lifecycle.cancel_node(cid, node_id)


def canvas_recall_action(**params: Any) -> dict[str, Any]:
    import job_lifecycle

    cid, node_id, task_id = _recall_entry_ids(params)
    job_id = str(params.get("job_id") or params.get("local_job_id") or "").strip()
    if cid is None and task_id is None:
        return _fail("canvas_id+node_id 或 task_id 必填")
    if cid is not None and not node_id and task_id is None:
        return _fail("node_id 或 task_id 必填")
    return job_lifecycle.recall_node(
        canvas_id=cid,
        node_id=node_id,
        task_id=task_id,
        job_id=job_id,
        start_job=_start_extension_job,
    )


def canvas_current_action(**params: Any) -> dict[str, Any]:
    import job_lifecycle

    return job_lifecycle.current_canvas()


def canvas_focus_action(**params: Any) -> dict[str, Any]:
    import agent_presence

    cid = _opt_int(params.get("canvas_id") if params.get("canvas_id") is not None else params.get("id"))
    ids = _csv_or_list(
        params.get("node_ids")
        if params.get("node_ids") not in (None, "")
        else params.get("node_id")
    )
    if cid is None:
        return _fail("canvas_id 无效")
    if not ids:
        return _fail("node_ids 必填", code="missing_node")
    try:
        doc, _row = canvas_ops.load_flow(cid)
    except ValueError as exc:
        return _fail(str(exc))
    known = {
        str(node.get("id"))
        for node in doc.get("nodes") or []
        if isinstance(node, dict) and str(node.get("id") or "").strip()
    }
    missing = [nid for nid in ids if nid not in known]
    if missing:
        return _fail(f"节点不存在: {missing[0]}", code="missing_node", missing=missing)
    return agent_presence.set_focus(cid, ids)


def canvas_apply_recipe_action(**params: Any) -> dict[str, Any]:
    import recipe_ops

    recipe_id = str(params.get("recipe_id") or params.get("recipe") or "").strip()
    if recipe_id in {"", "list"}:
        return {"ok": True, "recipes": recipe_ops.catalog()}
    cid = _opt_int(params.get("canvas_id") if params.get("canvas_id") is not None else params.get("id"))
    if cid is None:
        return _fail("canvas_id 无效")
    compiled = recipe_ops.compile_recipe(
        recipe_id,
        prompt=str(params.get("prompt") or ""),
        asset_ids=params.get("asset_ids")
        if params.get("asset_ids") not in (None, "")
        else params.get("asset_id"),
        looks=params.get("looks") if params.get("looks") not in (None, "") else params.get("looks_json"),
        engine=str(params.get("engine") or params.get("engine_type") or ""),
    )
    if not compiled.get("ok"):
        return _fail(
            str(compiled.get("message") or "未知 recipe"),
            code=str(compiled.get("code") or "unknown_recipe"),
        )
    plan = canvas_apply_plan_action(
        canvas_id=cid,
        add=compiled.get("add") or [],
        connect=compiled.get("connect") or [],
        dry_run=params.get("dry_run"),
        follow=params.get("follow"),
        note=f"recipe:{compiled.get('recipe_id')}",
    )
    plan["recipe_id"] = compiled.get("recipe_id")
    plan["nodes"] = compiled.get("nodes") or {}
    return plan


def canvas_result_action(**params: Any) -> dict[str, Any]:
    import result_ops

    cid = _opt_int(params.get("canvas_id") if params.get("canvas_id") is not None else params.get("id"))
    node_id = str(params.get("node_id") or "").strip()
    if cid is None or not node_id:
        return _fail("canvas_id 与 node_id 必填")
    try:
        return result_ops.inspect_node(cid, node_id)
    except ValueError as exc:
        return _fail(str(exc))


def canvas_look_prepare_action(**params: Any) -> dict[str, Any]:
    import look_ops

    cid = _opt_int(params.get("canvas_id") if params.get("canvas_id") is not None else params.get("id"))
    node_id = str(params.get("node_id") or "").strip()
    if cid is None or not node_id:
        return _fail("canvas_id 与 node_id 必填")
    kind, only = look_ops.classify_look_request(params.get("looks") or params.get("look_indexes"))
    if kind in {"some", "all"}:
        look_ops.write_look_scope(cid, node_id, kind, only)
    try:
        return look_ops.prepare_look(cid, node_id, only_indexes=only)
    except ValueError as exc:
        return _fail(str(exc))


def _look_child_force(canvas_id: int, node_id: str, raw: Any) -> bool:
    """force=1 resubmits a finished look. A running child is never forced."""
    if _opt_bool(raw) is not True:
        return False
    try:
        data = _node_data(canvas_id, node_id)
    except ValueError:
        return False
    status = str(data.get("status") or data.get("runStatus") or "").strip().lower()
    return status not in {"running", "loading", "queued"}


def canvas_look_run_action(**params: Any) -> dict[str, Any]:
    import look_ops

    cid = _opt_int(params.get("canvas_id") if params.get("canvas_id") is not None else params.get("id"))
    node_id = str(params.get("node_id") or "").strip()
    if cid is None or not node_id:
        return _fail("canvas_id 与 node_id 必填")
    kind, only = look_ops.classify_look_request(params.get("looks") or params.get("look_indexes"))
    if kind in {"some", "all"}:
        look_ops.write_look_scope(cid, node_id, kind, only)
    else:
        try:
            doc, _row = canvas_ops.load_flow(cid)
        except ValueError as exc:
            return _fail(str(exc))
        batch = next(
            (
                n
                for n in doc.get("nodes") or []
                if isinstance(n, dict) and str(n.get("id") or "") == node_id
            ),
            None,
        )
        raw_data = batch.get("data") if isinstance(batch, dict) else None
        data = raw_data if isinstance(raw_data, dict) else {}
        only = look_ops.pick_run_indexes(data, len(look_ops.look_rows(data)))
    try:
        prepared = look_ops.prepare_look(cid, node_id, only_indexes=only)
    except ValueError as exc:
        return _stamp_run_failure(cid, node_id, _fail(str(exc)))
    results: list[dict[str, Any]] = []
    for item in prepared.get("targets") or []:
        if not isinstance(item, dict):
            continue
        child_id = str(item.get("node_id") or "").strip()
        if not child_id:
            continue
        one = canvas_run_generate_action(
            canvas_id=cid,
            node_id=child_id,
            prompt=str(item.get("prompt") or ""),
            force=_look_child_force(cid, child_id, params.get("force")),
        )
        results.append({"node_id": child_id, "index": item.get("index"), **one})
    skipped = sum(1 for row in results if row.get("skipped"))
    failed = sum(1 for row in results if not row.get("ok"))
    submitted = len(results) - failed - skipped
    ok = failed == 0 and bool(results)
    look_labels: list[str] = []
    for row in results:
        index = row.get("index")
        if isinstance(index, int):
            look_labels.append(f"look {index + 1}")
    labels = "、".join(look_labels)
    summary = f"已提交 {submitted} 条 look 生成"
    if labels:
        summary += f"（{labels}）"
    if skipped:
        summary += f"，{skipped} 条已有任务未重复提交"
    if failed:
        summary += f"，{failed} 条失败"
    out: dict[str, Any] = {
        "ok": ok,
        "canvas_id": cid,
        "node_id": node_id,
        "engine_id": prepared.get("engine_id"),
        "engine_type": prepared.get("engine_type"),
        "count": len(results),
        "submitted": submitted,
        "skipped": skipped,
        "failed": failed,
        "results": results,
        "prepared": prepared,
        "summary": summary,
    }
    if not ok:
        first = next((row for row in results if not row.get("ok")), None)
        out["message"] = (
            (first or {}).get("message") or f"{failed} 条 look 提交失败"
        )
    return out


def canvas_run_node_action(**params: Any) -> dict[str, Any]:
    import run_node

    cid = _opt_int(params.get("canvas_id") if params.get("canvas_id") is not None else params.get("id"))
    node_id = str(params.get("node_id") or "").strip()
    if cid is None or not node_id:
        return _fail("canvas_id 与 node_id 必填")
    want_up = _opt_bool(params.get("ensure_upstream"))
    spawn = str(params.get("spawn_output") or params.get("spawn") or "auto").strip().lower() or "auto"
    if spawn not in {"auto", "never", "always"}:
        return _fail("spawn_output 须为 auto / never / always")
    return _stamp_run_failure(
        cid,
        node_id,
        run_node.run_local_node(
            cid,
            node_id,
            ensure_upstream=want_up is not False,
            spawn=spawn,
            generate_runner=lambda **kw: canvas_run_generate_action(**kw),
        ),
    )


def canvas_presence_action(**params: Any) -> dict[str, Any]:
    import agent_presence

    cid = _opt_int(params.get("canvas_id") if params.get("canvas_id") is not None else params.get("id"))
    if cid is None:
        return _fail("canvas_id 无效")
    mounted = _opt_bool(params.get("mounted"))
    if mounted is False:
        return canvas_ops.clear_editor(cid)
    consumed = str(params.get("consumed_nonce") or params.get("consumedNonce") or "").strip()
    if consumed:
        agent_presence.consume_focus(cid, consumed)
    out = canvas_ops.touch_editor(cid)
    focus = agent_presence.peek_focus(cid)
    if focus:
        out["agentFocus"] = focus
    return out


def canvas_import_rh_api_action(**params: Any) -> dict[str, Any]:
    cid = _opt_int(params.get("canvas_id") if params.get("canvas_id") is not None else params.get("id"))
    node_id = str(params.get("node_id") or "").strip()
    if cid is None or not node_id:
        return _fail("canvas_id 与 node_id 必填")
    try:
        import rh_api_import

        return rh_api_import.import_rh_api_to_node(
            canvas_id=cid,
            node_id=node_id,
            endpoint_url=str(params.get("endpoint_url") or params.get("endpointUrl") or ""),
            title=str(params.get("title") or ""),
            node_info_list=_json_list(
                params.get("node_info_list")
                if params.get("node_info_list") not in (None, "")
                else params.get("nodeInfoList")
            ),
            description=str(params.get("description") or ""),
        )
    except ValueError as exc:
        return _fail(str(exc))


def canvas_list_workflows_action(**params: Any) -> dict[str, Any]:
    kind = str(params.get("kind") or params.get("source") or "all").strip().lower() or "all"
    keyword = str(params.get("keyword") or params.get("q") or "").strip() or None
    try:
        from storage import list_rh_apps
    except ImportError:
        return _fail("无法读取工作流目录")
    source = None if kind in {"", "all"} else kind
    if source not in {None, "runninghub", "comfyui"}:
        return _fail("kind 须为 runninghub / comfyui / all")
    rows = list_rh_apps(q=keyword, source=source, listed_only=True)
    items: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        items.append(
            {
                "id": row.get("id"),
                "title": row.get("title") or row.get("name") or "",
                "source": row.get("source") or "runninghub",
                "webapp_id": row.get("webapp_id") or row.get("webappId") or "",
                "market_app_id": row.get("id"),
            }
        )
    return {
        "ok": True,
        "kind": kind,
        "count": len(items),
        "workflows": items,
        "summary": (
            f"已保存工作流 {len(items)} 条。"
            "用户已点名或标题唯一匹配则直接 patch marketAppId；"
            "不要再问、不要代导入、不要发明 id。"
        ),
    }


def canvas_annotate_redraw_action(**params: Any) -> dict[str, Any]:
    """Default autonomous annotate pipeline: burn → add aiGenerate → connect → run."""
    import annotate_dsl

    cid = _opt_int(params.get("canvas_id") if params.get("canvas_id") is not None else params.get("id"))
    node_id = str(params.get("node_id") or "").strip()
    if cid is None or not node_id:
        return _fail("canvas_id 与 node_id 必填")
    dsl = _json_obj(params.get("annotate_dsl") or params.get("annotateDsl"))
    extra_prompt = str(params.get("prompt") or "").strip()
    flags_src = dict(dsl)
    for key in ("apply", "redraw", "run"):
        if params.get(key) not in (None, ""):
            flags_src[key] = params.get(key)
    apply, redraw, run = annotate_dsl.intent_flags(
        flags_src, apply_default=True, redraw_default=True, run_default=True
    )
    out: dict[str, Any] = {
        "ok": True,
        "canvas_id": cid,
        "node_id": node_id,
        "applied": False,
        "redraw": False,
        "ran": False,
    }
    try:
        if dsl:
            patch_dsl = dict(dsl)
            patch_dsl.pop("apply", None)
            patch_dsl.pop("redraw", None)
            patch_dsl.pop("run", None)
            patched = canvas_ops.patch_node_vars(cid, node_id, {"annotateDsl": patch_dsl})
            out["version"] = patched.get("version")
            if not extra_prompt:
                extra_prompt = str((patch_dsl.get("note") or "")).strip()
        if apply:
            burned = canvas_ops.apply_node_annotate(cid, node_id, require_marks=bool(dsl.get("marks")))
            out["applied"] = True
            out["asset_id"] = burned.get("asset_id")
            out["version"] = burned.get("version")
            out["annotateDsl"] = burned.get("annotateDsl")
        if not redraw:
            out["summary"] = "已写入标注" + ("并烧进像素" if apply else "（仅预览）")
            return out
        src = canvas_ops.get_node_contract(cid, node_id)
        raw_src_vars = src.get("vars")
        src_vars: dict[str, Any] = raw_src_vars if isinstance(raw_src_vars, dict) else {}
        raw_note = out.get("annotateDsl")
        note_dsl = raw_note if isinstance(raw_note, dict) else src_vars.get("annotateDsl")
        if not isinstance(note_dsl, dict):
            note_dsl = dsl or {}
        prompt = _annotate_redraw_prompt(note_dsl, extra_prompt)
        gen_data: dict[str, Any] = {"prompt": prompt, "promptText": prompt}
        size = str(src_vars.get("size") or "").strip()
        if size:
            gen_data["size"] = size
        aspect = str(src_vars.get("aspect") or "").strip()
        if aspect:
            gen_data["aspect"] = aspect
        added = canvas_ops.add_node(
            cid,
            "aiGenerate",
            data=gen_data,
            place_right_of=node_id,
        )
        gen_id = str(added["node"]["id"])
        edge = canvas_ops.connect_nodes(cid, node_id, gen_id, kind="media").get("edge")
        out["redraw"] = True
        out["generate_node_id"] = gen_id
        out["edge"] = edge
        out["prompt"] = prompt
        out["version"] = added.get("version")
        if not run:
            out["summary"] = f"已烧图并新建生图节点 {gen_id}（未提交，因 run=false 或人类禁止）"
            return out
        started = canvas_run_generate_action(canvas_id=cid, node_id=gen_id, prompt=prompt)
        if not started.get("ok"):
            out["ok"] = False
            out["message"] = started.get("message") or "提交生成失败"
            out["generate_node_id"] = gen_id
            return out
        out["ran"] = True
        out["job_id"] = started.get("job_id")
        out["version"] = started.get("version")
        out["summary"] = f"已标注烧图、新建生图节点并提交任务 {str(started.get('job_id') or '')[:8]}"
        return out
    except ValueError as exc:
        return _fail(str(exc))


ACTIONS = {
    "insert_asset": insert_asset_action,
    "asset_crop": asset_crop_action,
    "purge_asset": purge_asset_action,
    "purge_trash_assets": purge_trash_assets_action,
    "query_assets": query_assets_action,
    "query_tasks": query_tasks_action,
    "query_trash_assets": query_trash_assets_action,
    "get_asset": get_asset_action,
    "update_asset": update_asset_action,
    "list_asset_tags": list_asset_tags_action,
    "canvas_create": canvas_create_action,
    "canvas_rename": canvas_rename_action,
    "canvas_delete": canvas_delete_action,
    "canvas_get_graph": canvas_get_graph_action,
    "canvas_get_nodes": canvas_get_nodes_action,
    "canvas_validate": canvas_validate_action,
    "canvas_snapshot": canvas_snapshot_action,
    "canvas_list_snapshots": canvas_list_snapshots_action,
    "canvas_restore": canvas_restore_action,
    "canvas_apply_plan": canvas_apply_plan_action,
    "canvas_add_node": canvas_add_node_action,
    "canvas_add_nodes": canvas_add_nodes_action,
    "canvas_update_node": canvas_update_node_action,
    "canvas_get_node": canvas_get_node_action,
    "canvas_patch_node": canvas_patch_node_action,
    "canvas_patch_nodes": canvas_patch_nodes_action,
    "canvas_apply_annotate": canvas_apply_annotate_action,
    "canvas_annotate_redraw": canvas_annotate_redraw_action,
    "canvas_run_generate": canvas_run_generate_action,
    "canvas_look_prepare": canvas_look_prepare_action,
    "canvas_look_run": canvas_look_run_action,
    "canvas_cancel": canvas_cancel_action,
    "canvas_recall": canvas_recall_action,
    "canvas_current": canvas_current_action,
    "canvas_focus": canvas_focus_action,
    "canvas_apply_recipe": canvas_apply_recipe_action,
    "canvas_result": canvas_result_action,
    "canvas_run_node": canvas_run_node_action,
    "canvas_presence": canvas_presence_action,
    "canvas_import_rh_api": canvas_import_rh_api_action,
    "canvas_list_workflows": canvas_list_workflows_action,
    "canvas_save_flow": canvas_save_flow_action,
    "canvas_delete_node": canvas_delete_node_action,
    "canvas_connect": canvas_connect_action,
    "canvas_disconnect": canvas_disconnect_action,
    "custom_node_schema": custom_node_schema_action,
    "custom_node_validate": custom_node_validate_action,
    "table_import": table_import_action,
    "table_export": table_export_action,
    "table_get": table_get_action,
    "table_set_cells": table_set_cells_action,
    "table_insert_rows": table_insert_rows_action,
    "table_delete_rows": table_delete_rows_action,
    "table_edit_columns": table_edit_columns_action,
    "custom_node_list": custom_node_list_action,
    "custom_node_get": custom_node_get_action,
    "custom_node_upsert": custom_node_upsert_action,
    "custom_node_delete": custom_node_delete_action,
    "wm_scene_list": wm_scene_list_action,
    "wm_scene_get": wm_scene_get_action,
    "wm_scene_save": wm_scene_save_action,
    "wm_scene_delete": wm_scene_delete_action,
    "list_models": list_models_action,
    "get_model_schema": get_model_schema_action,
    "upsert_model": upsert_model_action,
    "remove_model": remove_model_action,
    "set_default_model": set_default_model_action,
    "set_model_secret": set_model_secret_action,
}
