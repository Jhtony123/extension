"""Asset link / probe / save Job ops for Fashion Studio."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from storage import get_asset, insert_asset, query_assets, update_asset

from job_common import (
    PLUGIN_NAME,
    _parse_task_row_id,
    _resolve_asset_local_path,
)


def _handle_link_from_grant(params: dict[str, Any]) -> dict[str, Any]:
    """Index in-root files in place; project other-disk originals; copy ephemeral temps."""
    import shutil

    from agent.desktop.path_grants import validate_grant
    from asset_link import guess_mime
    from library_paths import (
        imports_dir,
        index_linked_file,
        index_owned_file,
        is_ephemeral_ingest_path,
        is_unc_path,
        normalize_ingest_path,
        path_is_allowed,
        require_library_root,
    )
    from media_types import guess_media_kind, is_allowed_media
    from storage import find_asset_by_file_path, restore_asset

    raw_path = str(params.get("path") or "").strip()
    grant = str(params.get("grant_token") or "").strip()
    if not raw_path or not grant:
        return {"ok": False, "status": "failed", "message": "path 与 grant_token 必填"}

    try:
        source = normalize_ingest_path(raw_path)
    except ValueError:
        return {"ok": False, "status": "failed", "message": "path 无效"}
    try:
        validate_grant(grant, plugin=PLUGIN_NAME, target=source)
    except PermissionError as exc:
        return {"ok": False, "status": "failed", "code": "permission_denied", "message": str(exc)}
    if not source.is_file():
        return {"ok": False, "status": "failed", "message": "file not found"}

    filename = source.name
    mime = guess_mime(source)
    if not is_allowed_media(filename, mime):
        return {"ok": False, "status": "failed", "message": "不支持的素材类型"}
    kind = guess_media_kind(filename, mime)
    group_id = params.get("group_id")
    try:
        gid = int(group_id) if group_id is not None and group_id != "" else None
    except (TypeError, ValueError):
        gid = None

    def _resolve_asset_id(path: Path, *, ingest_source: str) -> int | None:
        aid = index_owned_file(path, source=ingest_source)
        if aid is not None:
            return aid
        row = find_asset_by_file_path(str(normalize_ingest_path(path)), include_trash=True)
        if not row:
            return None
        eid = int(row["id"])
        if row.get("deleted_at"):
            restore_asset(eid)
        return eid

    if path_is_allowed(source):
        asset_id = _resolve_asset_id(source, ingest_source="folder")
        canonical = source
    elif is_ephemeral_ingest_path(source):
        dest = _unique_dest_in_dir(imports_dir(create=True), filename)
        shutil.copy2(source, dest)
        asset_id = _resolve_asset_id(dest, ingest_source="import")
        canonical = dest
    else:
        try:
            require_library_root()
        except ValueError as exc:
            return {
                "ok": False,
                "status": "failed",
                "message": str(exc) or "请先在设置中绑定素材保存路径",
            }
        asset_id = index_linked_file(source, source="import")
        canonical = source

    if asset_id is None:
        return {"ok": False, "status": "failed", "message": "无法索引素材"}

    if gid is not None:
        update_asset(int(asset_id), group_id=gid)

    size = canonical.stat().st_size
    key = str(normalize_ingest_path(canonical))
    asset = get_asset(int(asset_id)) or {}
    lightweight = is_unc_path(canonical) or str(asset.get("storage_mode") or "") == "link"
    probe = enrich_asset_probe(int(asset_id), lightweight=lightweight)
    asset = get_asset(int(asset_id)) or {}
    return {
        "ok": True,
        "status": "success",
        "asset_id": int(asset_id),
        "filename": filename,
        "file_path": str(asset.get("file_path") or key),
        "storage_mode": str(asset.get("storage_mode") or "owned"),
        "origin_path": str(asset.get("origin_path") or key),
        "size": size,
        "mime_type": asset.get("mime_type") or mime,
        "media_kind": asset.get("media_kind") or kind,
        "width": asset.get("width"),
        "height": asset.get("height"),
        "duration_ms": asset.get("duration_ms"),
        "codec": asset.get("codec"),
        "thumbnail_path": asset.get("thumbnail_path"),
        "title": str(asset.get("title") or filename),
        "probe": probe,
    }


def _handle_ensure_asset_cache(params: dict[str, Any]) -> dict[str, Any]:
    """Preview uses host /library?asset_id= — do not copy originals into AppData."""
    from asset_link import resolve_fs_asset_path

    aid = _parse_task_row_id(params, "asset_id", "id")
    if aid is None:
        return {"ok": False, "status": "failed", "message": "asset_id 无效"}
    asset = get_asset(aid)
    if not asset:
        return {"ok": False, "status": "failed", "message": "素材不存在"}
    origin = resolve_fs_asset_path(asset)
    if origin is None:
        return {
            "ok": False,
            "status": "failed",
            "code": "missing_source",
            "message": "源文件不可用",
            "origin_path": asset.get("origin_path"),
        }
    return {
        "ok": True,
        "status": "success",
        "asset_id": aid,
        "file_path": str(origin),
        "storage_mode": str(asset.get("storage_mode") or "link"),
        "origin_path": str(origin),
    }


def _unique_dest_in_dir(dest_dir: Path, filename: str) -> Path:
    leaf = Path(filename).name.replace("\\", "/").split("/")[-1] or "asset.bin"
    dest = dest_dir / leaf
    if not dest.exists():
        return dest
    stem, suffix = dest.stem, dest.suffix
    n = 2
    while True:
        cand = dest_dir / f"{stem} ({n}){suffix}"
        if not cand.exists():
            return cand
        n += 1


def _handle_save_asset_as(params: dict[str, Any]) -> dict[str, Any]:
    """Copy asset to a user-chosen dest. Dialog must NOT run on the job thread.

    Tk on ``ext-job`` workers hangs behind Tauri. Host picks dest_path / dest_dir.
    """
    from asset_link import resolve_fs_asset_path, save_asset_to_path

    aid = _parse_task_row_id(params, "asset_id", "id")
    if aid is None:
        return {"ok": False, "status": "failed", "message": "asset_id 无效"}
    asset = get_asset(aid)
    if not asset:
        return {"ok": False, "status": "failed", "message": "素材不存在"}
    src = resolve_fs_asset_path(asset)
    if src is None:
        return {
            "ok": False,
            "status": "failed",
            "code": "missing_source",
            "message": "源文件不可用",
        }

    dest_dir_raw = str(params.get("dest_dir") or "").strip()
    dest_raw = str(params.get("dest_path") or params.get("path") or "").strip()
    dest: Path | None = None
    if dest_dir_raw:
        dest_dir = Path(dest_dir_raw).expanduser()
        if not dest_dir.is_absolute():
            return {"ok": False, "status": "failed", "message": "dest_dir 必须是绝对路径"}
        dest_dir.mkdir(parents=True, exist_ok=True)
        leaf = str(params.get("filename") or asset.get("filename") or src.name)
        dest = _unique_dest_in_dir(dest_dir, leaf)
    elif dest_raw:
        dest = Path(dest_raw).expanduser()
        if not dest.is_absolute():
            return {"ok": False, "status": "failed", "message": "dest_path 必须是绝对路径"}
    if dest is None:
        return {
            "ok": False,
            "status": "failed",
            "message": "缺少 dest_path 或 dest_dir（另存对话框须由宿主打开）",
        }
    out = save_asset_to_path(asset, dest)
    out["status"] = "success" if out.get("ok") else "failed"
    return out


def _handle_save_assets_to_dir(
    params: dict[str, Any],
    progress: Callable[[int, str], None] | None = None,
) -> dict[str, Any]:
    """Copy many assets into dest_dir in one job (batch library export)."""
    dest_dir_raw = str(params.get("dest_dir") or "").strip()
    if not dest_dir_raw:
        return {"ok": False, "status": "failed", "message": "dest_dir 必填"}
    dest_dir = Path(dest_dir_raw).expanduser()
    if not dest_dir.is_absolute():
        return {"ok": False, "status": "failed", "message": "dest_dir 必须是绝对路径"}
    items = params.get("items")
    if not isinstance(items, list) or not items:
        ids = params.get("asset_ids") or params.get("ids") or []
        if isinstance(ids, str):
            ids = [p.strip() for p in ids.split(",") if p.strip()]
        items = [{"asset_id": aid} for aid in ids]
    if not items:
        return {"ok": False, "status": "failed", "message": "没有要导出的素材"}
    dest_dir.mkdir(parents=True, exist_ok=True)
    copied = 0
    failed = 0
    results: list[dict[str, Any]] = []
    total = len(items)
    for i, raw in enumerate(items):
        item = raw if isinstance(raw, dict) else {"asset_id": raw}
        aid = item.get("asset_id", item.get("id"))
        if progress:
            progress(
                int(((i) / max(total, 1)) * 100),
                f"导出 {i + 1}/{total}",
            )
        one = _handle_save_asset_as(
            {
                "asset_id": aid,
                "dest_dir": str(dest_dir),
                "filename": item.get("filename") or "",
            }
        )
        ok = bool(one.get("ok"))
        if ok:
            copied += 1
        else:
            failed += 1
        results.append(
            {
                "asset_id": aid,
                "ok": ok,
                "path": one.get("path") or "",
                "message": one.get("message") or "",
            }
        )
    if progress:
        progress(100, f"完成 {copied}/{total}")
    return {
        "ok": failed == 0,
        "status": "success" if failed == 0 else "failed",
        "copied": copied,
        "failed": failed,
        "total": total,
        "dest_dir": str(dest_dir),
        "results": results,
        "message": (
            f"已导出 {copied} 个"
            + (f"，失败 {failed} 个" if failed else "")
        ),
    }


def _handle_materialize_asset(params: dict[str, Any]) -> dict[str, Any]:
    from asset_link import materialize_linked_asset

    aid = _parse_task_row_id(params, "asset_id", "id")
    if aid is None:
        return {"ok": False, "status": "failed", "message": "asset_id 无效"}
    asset = get_asset(aid)
    if not asset:
        return {"ok": False, "status": "failed", "message": "素材不存在"}
    out = materialize_linked_asset(asset)
    if out.get("ok"):
        out["status"] = "success"
    else:
        out["status"] = "failed"
    return out


def enrich_asset_probe(asset_id: int, *, lightweight: bool = False) -> dict[str, Any]:
    """Load asset → probe local file → update metadata. Pure helper for Job op / tests.

    ``lightweight`` (link / UNC ingest): header dims only, no 4–8K decode or thumb.
    """
    from media_probe import probe_media_file
    from media_thumb import extract_video_first_frame, thumb_file_usable
    from media_types import is_allowed_media

    try:
        aid = int(asset_id)
    except (TypeError, ValueError):
        return {"ok": False, "status": "failed", "message": "asset_id 无效"}

    asset = get_asset(aid)
    if not asset:
        return {"ok": False, "status": "failed", "message": f"素材不存在: {aid}"}

    filename = str(asset.get("filename") or "").strip()
    mime_hint = asset.get("mime_type")
    mime_s = str(mime_hint).strip() if mime_hint else None
    local = _resolve_asset_local_path(asset)
    check_name = filename or (local.name if local else Path(str(asset.get("file_path") or "")).name)
    if not is_allowed_media(check_name, mime_s):
        return {
            "ok": False,
            "status": "failed",
            "message": "不支持的素材类型，仅支持图片、视频或音频文件",
        }

    probe_path = local or Path(str(asset.get("file_path") or check_name))
    mode = str(asset.get("storage_mode") or "").strip().lower()
    skip_heavy = lightweight or mode == "link"
    probe = probe_media_file(probe_path, lightweight=skip_heavy)
    if probe.media_kind is None and not is_allowed_media(check_name, probe.mime_type or mime_s):
        return {
            "ok": False,
            "status": "failed",
            "message": "不支持的素材类型，仅支持图片、视频或音频文件",
        }

    mime_out = probe.mime_type or mime_s
    kind_out = probe.media_kind
    thumb_rel: str | None = None
    existing_thumb = str(asset.get("thumbnail_path") or "").strip()
    if (
        not skip_heavy
        and kind_out == "video"
        and local
        and local.is_file()
        and not thumb_file_usable(existing_thumb)
    ):
        from library_paths import video_thumb_dest

        stem = Path(filename or local.stem).stem or f"asset_{aid}"
        rel, dest = video_thumb_dest(
            asset_id=aid, stem=stem, existing=existing_thumb, source_path=local
        )
        if extract_video_first_frame(local, dest, duration_ms=probe.duration_ms):
            thumb_rel = rel
    elif (
        not skip_heavy
        and kind_out == "image"
        and local
        and local.is_file()
    ):
        from media_thumb import ensure_image_thumb

        thumb_rel = ensure_image_thumb({**asset, "media_kind": "image", "id": aid})

    update_fields: dict[str, Any] = {
        "width": probe.width,
        "height": probe.height,
        "duration_ms": probe.duration_ms,
        "codec": probe.codec,
        "media_kind": kind_out,
        "mime_type": mime_out,
    }
    if thumb_rel:
        update_fields["thumbnail_path"] = thumb_rel
    update_asset(aid, **update_fields)
    return {
        "ok": True,
        "status": "success",
        "asset_id": aid,
        "width": probe.width,
        "height": probe.height,
        "duration_ms": probe.duration_ms,
        "codec": probe.codec,
        "media_kind": kind_out,
        "mime_type": mime_out,
        "thumbnail_path": thumb_rel or existing_thumb or None,
        "message": "probe ok",
    }


def dispatch_asset_ops(
    op: str,
    params: dict[str, Any],
    progress: Callable[[int, str], None],
) -> dict[str, Any] | None:
    # 入库后补齐媒体元数据（width/height/duration/codec/kind/mime）
    if op in ("probe_asset", "enrich_asset"):
        raw_id = params.get("asset_id") if params.get("asset_id") is not None else params.get("id")
        if raw_id in (None, ""):
            progress(100, "失败")
            return {"ok": False, "status": "failed", "message": "asset_id 必填"}
        try:
            aid = int(raw_id)
        except (TypeError, ValueError):
            progress(100, "失败")
            return {"ok": False, "status": "failed", "message": "asset_id 无效"}
        progress(40, "探测媒体元数据…")
        out = enrich_asset_probe(aid)
        progress(100, "完成" if out.get("ok") else "失败")
        return out

    if op == "heal_video_thumbs":
        from media_thumb import heal_missing_video_thumbs

        progress(20, "补抽视频预览…")
        rows = query_assets(media_kind="video", limit=200)
        healed = heal_missing_video_thumbs(rows, limit=24)
        progress(100, f"已补 {healed} 条" if healed else "完成")
        return {
            "ok": True,
            "status": "success",
            "healed": healed,
            "rows": [
                {"id": r.get("id"), "thumbnail_path": r.get("thumbnail_path")}
                for r in rows
                if r.get("thumbnail_path")
            ],
        }

    # ---- 素材引用（link）/ 另存 / 复制入库：全部插件内 Job，不改宿主 router ----
    if op == "link_from_grant":
        progress(10, "校验授权…")
        out = _handle_link_from_grant(params)
        progress(100, "完成" if out.get("ok") else "失败")
        return out

    if op == "ensure_asset_cache":
        progress(20, "准备预览缓存…")
        out = _handle_ensure_asset_cache(params)
        progress(100, "完成" if out.get("ok") else "失败")
        return out

    if op == "save_asset_as":
        progress(20, "另存为…")
        out = _handle_save_asset_as(params)
        progress(100, "完成" if out.get("ok") else ("已取消" if out.get("cancelled") else "失败"))
        return out

    if op == "save_assets_to_dir":
        return _handle_save_assets_to_dir(params, progress)

    if op == "materialize_asset":
        progress(20, "复制入库…")
        out = _handle_materialize_asset(params)
        progress(100, "完成" if out.get("ok") else "失败")
        return out

    return None
