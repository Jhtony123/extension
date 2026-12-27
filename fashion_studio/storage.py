"""fashion_studio 本地 SQLite CRUD。

DB 路径：data/extensions/fashion_studio/plugin.db
"""
from __future__ import annotations

import json
import logging
import sqlite3
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Generator, Iterator

from extensions.paths import plugin_db_path

PLUGIN_NAME = "fashion_studio"
SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"
CANVAS_OUTPUTS_GROUP_NAME = "画布产物"
# query_assets clamps LIMIT to 1000; scanners must page past that cap.
ASSET_SCAN_PAGE = 1000

_canvas_classify_backfilled_for: str | None = None
_schema_ready_for: str | None = None
_log = logging.getLogger("fashion_studio")

_ASSET_FIELDS = frozenset(
    {
        "group_id",
        "title",
        "filename",
        "file_path",
        "thumbnail_path",
        "width",
        "height",
        "file_size",
        "mime_type",
        "media_kind",
        "duration_ms",
        "codec",
        "source",
        "ai_metadata",
        "storage_mode",
        "origin_path",
    }
)
GENERATION_TASK_MODULES = (
    "ai_generate",
    "ai_video_generate",
    "ai_tts",
    "runninghub",
    "comfy_generate",
    "custom_generate",
    # legacy rows written before recall feature
    "edit",
    "video",
    "tts",
)

_TASK_FIELDS = frozenset(
    {
        "module",
        "template_id",
        "input_asset_ids",
        "output_asset_ids",
        "prompt_used",
        "params_json",
        "model_name",
        "status",
        "error_message",
        "duration_ms",
        "provider",
        "external_task_id",
        "local_job_id",
        "canvas_id",
        "canvas_node_id",
        "webapp_id",
    }
)
_JSON_ASSET_FIELDS = frozenset({"ai_metadata"})
_JSON_TASK_FIELDS = frozenset({"input_asset_ids", "output_asset_ids", "params_json"})


def db_path(plugin_name: str | None = None) -> Path:
    return plugin_db_path(plugin_name or PLUGIN_NAME)


def _load_schema_sql() -> str:
    if SCHEMA_PATH.is_file():
        return SCHEMA_PATH.read_text(encoding="utf-8")
    return ""


def _serialize_json_field(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    return value


def _maybe_parse_json(value: Any) -> Any:
    if not isinstance(value, str):
        return value
    text = value.strip()
    if not text or text[0] not in "{[":
        return value
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return value


def _as_meta_dict(value: Any) -> dict[str, Any]:
    parsed = _maybe_parse_json(value)
    return dict(parsed) if isinstance(parsed, dict) else {}


def _keyword_match_clause(keyword: str) -> tuple[str, list[Any]]:
    """title / filename / path / ai_metadata text / group name."""
    want = str(keyword or "").strip()
    like = f"%{want}%"
    group_ids = _group_ids_matching_name(want)
    extra = ""
    extra_params: list[Any] = []
    if group_ids:
        extra = f" OR group_id IN ({', '.join('?' for _ in group_ids)})"
        extra_params.extend(group_ids)
    clause = (
        "(COALESCE(title,'') LIKE ? OR filename LIKE ? OR file_path LIKE ? "
        f"OR COALESCE(ai_metadata,'') LIKE ?{extra})"
    )
    return clause, [like, like, like, like, *extra_params]


def _asset_tag_exact_clause() -> str:
    """Exact match ``ai_metadata.tags[]`` (case-insensitive) via JSON1."""
    return (
        "EXISTS ("
        " SELECT 1 FROM json_each("
        "  CASE WHEN json_valid(COALESCE(ai_metadata, ''))"
        "       THEN ai_metadata ELSE '{}' END,"
        "  '$.tags'"
        " ) WHERE lower(trim(value)) = lower(?)"
        ")"
    )


def _row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    data = dict(row)
    for key in (
        "ai_metadata",
        "input_asset_ids",
        "output_asset_ids",
        "params_json",
        "params_schema",
        "tags_json",
        "attachments_json",
    ):
        if key in data:
            data[key] = _maybe_parse_json(data[key])
    return data


# ALTER TABLE 仅允许常量默认值；避免 NOT NULL / CURRENT_TIMESTAMP
_PROMPT_TPL_COLUMNS: dict[str, str] = {
    "builtin_key": "TEXT",
    "kind": "TEXT DEFAULT 'image'",
    "category_id": "TEXT",
    "title_zh": "TEXT DEFAULT ''",
    "title_en": "TEXT DEFAULT ''",
    "description_zh": "TEXT DEFAULT ''",
    "description_en": "TEXT DEFAULT ''",
    "prompt_zh": "TEXT DEFAULT ''",
    "prompt_en": "TEXT DEFAULT ''",
    "negative_zh": "TEXT DEFAULT ''",
    "negative_en": "TEXT DEFAULT ''",
    "tags_json": "TEXT DEFAULT '[]'",
    "attachments_json": "TEXT DEFAULT '[]'",
    "source": "TEXT DEFAULT 'custom'",
    "user_modified": "INTEGER DEFAULT 0",
    "is_hidden": "INTEGER DEFAULT 0",
    "updated_at": "TEXT",
}


_ASSET_COLUMNS: dict[str, str] = {
    "media_kind": "TEXT",
    "duration_ms": "INTEGER",
    "codec": "TEXT",
    "deleted_at": "DATETIME",
    "storage_mode": "TEXT DEFAULT 'copy'",
    "origin_path": "TEXT",
    "title": "TEXT DEFAULT ''",
}

_NULLABLE_ASSET_FIELDS = frozenset({"group_id"})

_TASK_SELECT = (
    "id, module, template_id, input_asset_ids, output_asset_ids, prompt_used, "
    "params_json, model_name, status, error_message, duration_ms, provider, "
    "external_task_id, local_job_id, canvas_id, canvas_node_id, webapp_id, created_at"
)

_ASSET_SELECT = (
    "id, group_id, title, filename, file_path, thumbnail_path, width, height, "
    "file_size, mime_type, media_kind, duration_ms, codec, source, ai_metadata, "
    "storage_mode, origin_path, deleted_at, created_at, updated_at"
)


_RH_APP_COLUMNS: dict[str, str] = {
    "source": "TEXT DEFAULT 'runninghub'",
    "timeout_sec": "INTEGER",
    "node_info_json": "TEXT",
    "workflow_relpath": "TEXT",
    "workflow_file_hash": "TEXT",
    "listed": "INTEGER DEFAULT 1",
}


def migrate_rh_app_schema(conn: sqlite3.Connection) -> None:
    """旧库 ALTER 补 Catalog 列；新库 CREATE IF NOT EXISTS 不会重建表。"""
    cols = {
        str(r[1])
        for r in conn.execute("PRAGMA table_info(ext_fs_rh_apps)").fetchall()
    }
    if not cols:
        return
    for name, decl in _RH_APP_COLUMNS.items():
        if name not in cols:
            conn.execute(f"ALTER TABLE ext_fs_rh_apps ADD COLUMN {name} {decl}")
    conn.execute(
        "UPDATE ext_fs_rh_apps SET source = 'runninghub' "
        "WHERE source IS NULL OR source = ''"
    )
    conn.execute(
        "UPDATE ext_fs_rh_apps SET listed = 1 WHERE listed IS NULL"
    )


def migrate_snapshot_schema(conn: sqlite3.Connection) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS ext_fs_canvas_snapshots ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "canvas_id INTEGER NOT NULL, "
        "version INTEGER, "
        "note TEXT DEFAULT '', "
        "flow_json TEXT NOT NULL, "
        "created_at DATETIME DEFAULT CURRENT_TIMESTAMP)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_fs_canvas_snap_cid "
        "ON ext_fs_canvas_snapshots(canvas_id, id DESC)"
    )


def migrate_task_schema(conn: sqlite3.Connection) -> None:
    """为已有 DB 补齐 ext_fs_tasks 生成召回相关列。

    Delegates to ``extensions.mutate_sql.ensure_ext_fs_task_columns`` so the
    MCP ``ensure_plugin_schema`` path and Python ``storage`` path stay aligned.
    """
    from extensions.mutate_sql import ensure_ext_fs_task_columns

    ensure_ext_fs_task_columns(conn)


def migrate_asset_schema(conn: sqlite3.Connection) -> None:
    """为已有 DB 补齐素材表新列，并去掉过严的 source CHECK。"""
    cols = {
        str(r[1])
        for r in conn.execute("PRAGMA table_info(ext_fs_assets)").fetchall()
    }
    if not cols:
        return
    for name, decl in _ASSET_COLUMNS.items():
        if name not in cols:
            conn.execute(f"ALTER TABLE ext_fs_assets ADD COLUMN {name} {decl}")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_fs_assets_media_kind ON ext_fs_assets(media_kind)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_fs_assets_deleted_at ON ext_fs_assets(deleted_at)"
    )
    live_cols = {
        str(r[1])
        for r in conn.execute("PRAGMA table_info(ext_fs_assets)").fetchall()
    }
    if "title" in live_cols and "filename" in live_cols:
        conn.execute(
            "UPDATE ext_fs_assets SET title = filename "
            "WHERE title IS NULL OR TRIM(title) = ''"
        )
    migrate_asset_source_check(conn)
    # CHECK rebuild used to drop newer columns; re-ALTER after it.
    cols = {
        str(r[1])
        for r in conn.execute("PRAGMA table_info(ext_fs_assets)").fetchall()
    }
    if cols:
        for name, decl in _ASSET_COLUMNS.items():
            if name not in cols:
                conn.execute(f"ALTER TABLE ext_fs_assets ADD COLUMN {name} {decl}")


def migrate_asset_source_check(conn: sqlite3.Connection) -> None:
    """Drop legacy ``source CHECK(upload|ai_generated|import)`` if present.

    Delegates to ``extensions.mutate_sql.relax_legacy_asset_source_check`` so the
    MCP ``ensure_plugin_schema`` path and Python ``storage`` path stay aligned.
    """
    from extensions.mutate_sql import relax_legacy_asset_source_check

    relax_legacy_asset_source_check(conn)


def migrate_prompt_schema(conn: sqlite3.Connection) -> None:
    """为已有 DB 补齐提示词模板新列，并回填旧行。"""
    cols = {
        str(r[1])
        for r in conn.execute("PRAGMA table_info(ext_fs_prompt_templates)").fetchall()
    }
    if not cols:
        return
    for name, decl in _PROMPT_TPL_COLUMNS.items():
        if name not in cols:
            conn.execute(f"ALTER TABLE ext_fs_prompt_templates ADD COLUMN {name} {decl}")
    # 旧行：module/name/prompt_template → 新字段
    rows = conn.execute(
        "SELECT id, module, name, prompt_template, params_schema, builtin_key, "
        "prompt_zh, title_zh, kind, category_id FROM ext_fs_prompt_templates"
    ).fetchall()
    for row in rows:
        rid = int(row["id"])
        prompt = str(row["prompt_template"] or row["prompt_zh"] or "")
        title = str(row["title_zh"] or row["name"] or "")
        builtin_key = row["builtin_key"]
        if not builtin_key:
            schema = _maybe_parse_json(row["params_schema"])
            key = ""
            if isinstance(schema, dict):
                key = str(schema.get("template_key") or "").strip()
            if not key:
                mod = str(row["module"] or "custom")
                name = str(row["name"] or rid)
                key = f"legacy_{mod}_{name}".replace(" ", "_")
            conn.execute(
                "UPDATE ext_fs_prompt_templates SET builtin_key = ? WHERE id = ? AND "
                "(builtin_key IS NULL OR builtin_key = '')",
                (key, rid),
            )
        updates: list[str] = []
        params: list[Any] = []
        if not str(row["prompt_zh"] or "").strip() and prompt:
            updates.append("prompt_zh = ?")
            params.append(prompt)
        if not str(row["title_zh"] or "").strip() and title:
            updates.append("title_zh = ?")
            params.append(title)
        if not str(row["kind"] or "").strip():
            updates.append("kind = ?")
            params.append("image")
        if not str(row["category_id"] or "").strip():
            updates.append("category_id = ?")
            params.append("image-product-commercial")
        if updates:
            params.append(rid)
            conn.execute(
                f"UPDATE ext_fs_prompt_templates SET {', '.join(updates)} WHERE id = ?",
                params,
            )
    # 索引在列补齐后再建（旧库 CREATE TABLE IF NOT EXISTS 不会重建表）
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_fs_prompt_tpl_kind ON ext_fs_prompt_templates(kind)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_fs_prompt_tpl_cat ON ext_fs_prompt_templates(category_id)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_fs_prompt_tpl_builtin ON ext_fs_prompt_templates(is_builtin)"
    )
    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_fs_prompt_tpl_builtin_key "
        "ON ext_fs_prompt_templates(builtin_key) WHERE builtin_key IS NOT NULL"
    )


def _apply_schema(conn: sqlite3.Connection) -> None:
    sql = _load_schema_sql()
    if sql.strip():
        try:
            conn.executescript(sql)
        except sqlite3.OperationalError:
            # Legacy DBs: schema.sql may reference columns added only via migrate.
            _log.warning(
                "schema.sql executescript failed; continuing migrate",
                exc_info=True,
            )
    migrate_prompt_schema(conn)
    migrate_asset_schema(conn)
    migrate_task_schema(conn)
    migrate_rh_app_schema(conn)
    migrate_snapshot_schema(conn)


def ensure_schema(
    path: Path | None = None,
    *,
    plugin_name: str | None = None,
) -> None:
    """Create/migrate tables. Job boot always reapplies so Python migrate_* upgrades land."""
    target = path or db_path(plugin_name)
    with write_connection(path=target, plugin_name=plugin_name, force_schema=True):
        pass


@contextmanager
def write_connection(
    path: Path | None = None,
    *,
    plugin_name: str | None = None,
    force_schema: bool = False,
) -> Generator[sqlite3.Connection]:
    global _schema_ready_for
    target = path or db_path(plugin_name)
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target), timeout=30.0)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        if force_schema or _schema_ready_for != str(target):
            _apply_schema(conn)
            _schema_ready_for = str(target)
        yield conn
        conn.commit()
    finally:
        conn.close()


@contextmanager
def read_connection(
    path: Path | None = None,
    *,
    plugin_name: str | None = None,
) -> Generator[sqlite3.Connection]:
    target = path or db_path(plugin_name)
    target.parent.mkdir(parents=True, exist_ok=True)
    if _schema_ready_for != str(target):
        with write_connection(path=target, plugin_name=plugin_name):
            pass
    conn = sqlite3.connect(str(target), timeout=30.0)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA foreign_keys=ON")
        yield conn
    finally:
        conn.close()


def _require_lastrowid(cur: sqlite3.Cursor) -> int:
    rid = cur.lastrowid
    if rid is None:
        raise RuntimeError("insert did not produce lastrowid")
    return int(rid)


def create_group(
    name: str,
    parent_id: int | None = None,
    sort_order: int = 0,
) -> int:
    with write_connection() as conn:
        cur = conn.execute(
            "INSERT INTO ext_fs_groups (name, parent_id, sort_order) VALUES (?, ?, ?)",
            (name, parent_id, sort_order),
        )
        return _require_lastrowid(cur)


def list_groups() -> list[dict]:
    with read_connection() as conn:
        rows = conn.execute(
            "SELECT id, name, parent_id, sort_order, created_at "
            "FROM ext_fs_groups ORDER BY sort_order ASC, id ASC"
        ).fetchall()
        return [_row_to_dict(r) for r in rows]


def _norm_asset_path(path: str) -> str:
    return str(path or "").replace("\\", "/").lstrip("/")


def find_asset_by_file_path(
    file_path: str,
    *,
    include_trash: bool = True,
) -> dict | None:
    """Exact / basename match under uploads|files|link；亦匹配 origin_path。"""
    want = _norm_asset_path(file_path)
    want_abs = str(file_path or "").replace("\\", "/").strip()
    if not want and not want_abs:
        return None
    base = want.rsplit("/", 1)[-1] if want else ""
    with read_connection() as conn:
        rows = conn.execute(
            f"SELECT {_ASSET_SELECT} FROM ext_fs_assets ORDER BY id DESC"
        ).fetchall()
    for row in rows:
        item = _row_to_dict(row)
        if not include_trash and item.get("deleted_at"):
            continue
        fp = _norm_asset_path(str(item.get("file_path") or ""))
        if want and fp == want:
            return item
        if base and fp in (f"uploads/{base}", f"files/{base}", f"link/{base}"):
            return item
        origin = str(item.get("origin_path") or "").replace("\\", "/").strip()
        if want_abs and origin and origin.lower() == want_abs.lower():
            return item
    return None


def insert_asset(**fields: Any) -> int:
    data = {k: v for k, v in fields.items() if k in _ASSET_FIELDS}
    if "filename" not in data or "file_path" not in data:
        raise ValueError("insert_asset 需要 filename 与 file_path")
    if "storage_mode" not in data:
        data["storage_mode"] = "owned"
    incoming_title = str(data.get("title") or "").strip()
    if incoming_title:
        data["title"] = incoming_title
    else:
        data["title"] = str(data.get("filename") or "").strip()
    canvas_id = fields.get("canvas_id")
    # 同路径（含垃圾桶）复用行，避免软删后再入库产生重复 file_path
    existing = find_asset_by_file_path(str(data["file_path"]), include_trash=True)
    if existing is None and data.get("origin_path"):
        existing = find_asset_by_file_path(str(data["origin_path"]), include_trash=True)
    if existing:
        eid = int(existing["id"])
        if existing.get("deleted_at"):
            restore_asset(eid)
        # Refresh link metadata when re-ingesting same origin
        patch = {
            k: data[k]
            for k in (
                "filename",
                "file_path",
                "thumbnail_path",
                "mime_type",
                "media_kind",
                "file_size",
                "storage_mode",
                "origin_path",
                "source",
            )
            if k in data
        }
        if incoming_title:
            patch["title"] = incoming_title
        merged = _as_meta_dict(existing.get("ai_metadata"))
        if "ai_metadata" in data:
            merged.update(_as_meta_dict(data.get("ai_metadata")))
        source = str(data.get("source") or existing.get("source") or "")
        if _is_derived_asset_source(source):
            merged, gid = stamp_derived_asset_library(
                merged,
                canvas_id=canvas_id,
                group_id=existing.get("group_id")
                if existing.get("group_id") not in (None, "")
                else data.get("group_id"),
            )
            patch["ai_metadata"] = merged
            if existing.get("group_id") in (None, "") and gid is not None:
                patch["group_id"] = gid
        elif "ai_metadata" in data:
            patch["ai_metadata"] = merged
        if patch:
            update_asset(eid, **patch)
        return eid
    data = _apply_derived_library_stamp(data, canvas_id=canvas_id)
    for key in _JSON_ASSET_FIELDS:
        if key in data:
            data[key] = _serialize_json_field(data[key])
    cols = list(data.keys())
    placeholders = ", ".join("?" for _ in cols)
    col_sql = ", ".join(cols)
    with write_connection() as conn:
        cur = conn.execute(
            f"INSERT INTO ext_fs_assets ({col_sql}) VALUES ({placeholders})",
            [data[c] for c in cols],
        )
        return _require_lastrowid(cur)


def update_asset(asset_id: int, **fields: Any) -> bool:
    # 过滤掉 None 值，避免将未修改的字段覆盖为 NULL。
    # group_id 允许显式 NULL（未分组）。
    data = {
        k: v
        for k, v in fields.items()
        if k in _ASSET_FIELDS and (v is not None or k in _NULLABLE_ASSET_FIELDS)
    }
    if not data:
        return False
    for key in _JSON_ASSET_FIELDS:
        if key in data:
            data[key] = _serialize_json_field(data[key])
    sets = ", ".join(f"{k} = ?" for k in data)
    values = list(data.values()) + [asset_id]
    with write_connection() as conn:
        cur = conn.execute(
            f"UPDATE ext_fs_assets SET {sets}, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            values,
        )
        return cur.rowcount > 0


def delete_asset(asset_id: int) -> bool:
    """软删除：移入垃圾桶（设置 deleted_at）。"""
    with write_connection() as conn:
        cur = conn.execute(
            "UPDATE ext_fs_assets SET deleted_at = CURRENT_TIMESTAMP, "
            "updated_at = CURRENT_TIMESTAMP "
            "WHERE id = ? AND deleted_at IS NULL",
            (asset_id,),
        )
        return cur.rowcount > 0


def restore_asset(asset_id: int) -> bool:
    """从垃圾桶恢复。"""
    with write_connection() as conn:
        cur = conn.execute(
            "UPDATE ext_fs_assets SET deleted_at = NULL, "
            "updated_at = CURRENT_TIMESTAMP "
            "WHERE id = ? AND deleted_at IS NOT NULL",
            (asset_id,),
        )
        return cur.rowcount > 0


def _recycle_owned_file(path: Path) -> None:
    from agent.permissions.recycle_bin import send_to_recycle_bin

    send_to_recycle_bin(path)


def purge_asset(asset_id: int) -> bool:
    """彻底删除垃圾桶中的素材（硬删 DB 行）。

    Never deletes ``origin_path`` bytes for linked assets.
    Allowlisted owned files under the library bind root go to the OS recycle bin.
    Removes plugin-local copy / linkcache / thumb under plugin data only.
    """
    asset = get_asset(asset_id)
    if not asset or not asset.get("deleted_at"):
        return False
    mode = str(asset.get("storage_mode") or "copy").strip().lower()
    try:
        from extensions.paths import plugin_data_root

        root = plugin_data_root(PLUGIN_NAME).resolve()

        def _unlink_under_plugin(rel_or_abs: str) -> None:
            raw = str(rel_or_abs or "").strip()
            if not raw:
                return
            p = Path(raw)
            if not p.is_absolute():
                p = plugin_data_root(PLUGIN_NAME) / raw
            try:
                resolved = p.resolve()
                resolved.relative_to(root)
                # Never follow into origin outside plugin
                if mode == "link":
                    origin = str(asset.get("origin_path") or "").strip()
                    if origin:
                        try:
                            if resolved == Path(origin).expanduser().resolve():
                                return
                        except OSError:
                            pass
                resolved.unlink(missing_ok=True)
            except (ValueError, OSError):
                pass

        fp = str(asset.get("file_path") or "")
        if fp.startswith(("files/", "uploads/")):
            _unlink_under_plugin(fp)
        thumb = str(asset.get("thumbnail_path") or "").strip()
        if thumb:
            _unlink_under_plugin(thumb)
    except Exception:
        pass

    if mode != "link":
        from library_paths import path_is_allowed

        raw_path = str(asset.get("origin_path") or "").strip()
        if not raw_path:
            fp_abs = str(asset.get("file_path") or "").strip()
            if fp_abs and Path(fp_abs).is_absolute():
                raw_path = fp_abs
        if raw_path:
            try:
                owned = Path(raw_path).expanduser().resolve()
            except OSError:
                owned = None
            if owned is not None and owned.is_file() and path_is_allowed(owned):
                try:
                    _recycle_owned_file(owned)
                except OSError:
                    return False

    thumb = str(asset.get("thumbnail_path") or "").strip()
    if thumb:
        from library_paths import library_thumb_file, path_is_allowed, prune_empty_thumbs_dir, recycle_library_item

        dest = library_thumb_file(thumb)
        if dest is not None and path_is_allowed(dest):
            parent = dest.parent
            try:
                recycle_library_item(dest)
            except OSError:
                pass
            else:
                prune_empty_thumbs_dir(parent)

    from library_paths import recycle_thumbs_for_asset_ids

    recycle_thumbs_for_asset_ids({int(asset_id)})

    with write_connection() as conn:
        cur = conn.execute(
            "DELETE FROM ext_fs_assets WHERE id = ? AND deleted_at IS NOT NULL",
            (asset_id,),
        )
        return cur.rowcount > 0


def purge_trash_assets() -> int:
    """Hard-delete every trashed asset. Active library rows are untouched."""
    with read_connection() as conn:
        rows = conn.execute(
            "SELECT id FROM ext_fs_assets WHERE deleted_at IS NOT NULL ORDER BY id"
        ).fetchall()
    deleted = 0
    for row in rows:
        if purge_asset(int(row["id"])):
            deleted += 1
    return deleted


def _with_source_missing(row: dict[str, Any] | None) -> dict[str, Any] | None:
    if row is None:
        return None
    from asset_link import origin_unreachable

    out = dict(row)
    out["source_missing"] = bool(origin_unreachable(out))
    return out


def query_assets(
    *,
    group_id: int | None = None,
    source: str | None = None,
    keyword: str | None = None,
    media_kind: str | None = None,
    tag: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[dict]:
    clauses: list[str] = ["deleted_at IS NULL"]
    params: list[Any] = []
    if group_id is not None:
        clauses.append("group_id = ?")
        params.append(group_id)
    if source:
        clauses.append("source = ?")
        params.append(source)
    if media_kind:
        clauses.append("media_kind = ?")
        params.append(media_kind)
    want = str(keyword or "").strip()
    tag_want = str(tag or "").strip()
    if tag_want:
        clauses.append(_asset_tag_exact_clause())
        params.append(tag_want)
    if want:
        clause, extra_params = _keyword_match_clause(want)
        clauses.append(clause)
        params.extend(extra_params)
    where = f"WHERE {' AND '.join(clauses)}"
    params.extend([max(1, min(int(limit), 1000)), max(0, int(offset))])
    sql = (
        f"SELECT {_ASSET_SELECT} "
        f"FROM ext_fs_assets {where} ORDER BY id DESC LIMIT ? OFFSET ?"
    )
    with read_connection() as conn:
        rows = conn.execute(sql, params).fetchall()
        items = [_with_source_missing(_row_to_dict(r)) or {} for r in rows]
    enriched = enrich_asset_rows(items)
    if tag_want:
        lowered = tag_want.lower()
        enriched = [
            row
            for row in enriched
            if any(str(t).strip().lower() == lowered for t in row.get("tags") or [])
        ]
    return enriched


def iter_library_assets(*, page_size: int | None = None) -> Iterator[dict]:
    """Yield every live library row, paging past query_assets' 1000 cap."""
    size = int(page_size) if page_size is not None else int(ASSET_SCAN_PAGE)
    size = max(1, min(size, 1000))
    offset = 0
    while True:
        batch = query_assets(limit=size, offset=offset)
        if not batch:
            break
        yield from batch
        if len(batch) < size:
            break
        offset += len(batch)


def count_trash_assets() -> int:
    """Cheap trash badge: no origin probes, no row hydrate."""
    with read_connection() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS n FROM ext_fs_assets WHERE deleted_at IS NOT NULL"
        ).fetchone()
    return int(row["n"] if row else 0)


def query_trash_assets(
    *,
    keyword: str | None = None,
    media_kind: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[dict]:
    clauses: list[str] = ["deleted_at IS NOT NULL"]
    params: list[Any] = []
    if media_kind:
        clauses.append("media_kind = ?")
        params.append(media_kind)
    want = str(keyword or "").strip()
    if want:
        clause, extra_params = _keyword_match_clause(want)
        clauses.append(clause)
        params.extend(extra_params)
    where = f"WHERE {' AND '.join(clauses)}"
    params.extend([max(1, min(int(limit), 1000)), max(0, int(offset))])
    sql = (
        f"SELECT {_ASSET_SELECT} "
        f"FROM ext_fs_assets {where} ORDER BY deleted_at DESC, id DESC "
        "LIMIT ? OFFSET ?"
    )
    with read_connection() as conn:
        rows = conn.execute(sql, params).fetchall()
        items = [_with_source_missing(_row_to_dict(r)) or {} for r in rows]
    return enrich_asset_rows(items)


def asset_media_by_ids(ids: list[int]) -> dict[int, dict[str, Any]]:
    """id → filename / file_path / mime / media_kind for live (non-trash) assets."""
    clean: list[int] = []
    seen: set[int] = set()
    for raw in ids:
        try:
            n = int(raw)
        except (TypeError, ValueError):
            continue
        if n <= 0 or n in seen:
            continue
        seen.add(n)
        clean.append(n)
    out: dict[int, dict[str, Any]] = {}
    if not clean:
        return out
    with read_connection() as conn:
        for start in range(0, len(clean), 400):
            chunk = clean[start : start + 400]
            marks = ", ".join("?" for _ in chunk)
            rows = conn.execute(
                "SELECT id, filename, file_path, mime_type, media_kind "
                f"FROM ext_fs_assets WHERE deleted_at IS NULL AND id IN ({marks})",
                chunk,
            ).fetchall()
            for row in rows:
                item = dict(row)
                out[int(item["id"])] = item
    return out


def get_asset(asset_id: int) -> dict | None:
    with read_connection() as conn:
        row = conn.execute(
            f"SELECT {_ASSET_SELECT} FROM ext_fs_assets WHERE id = ?",
            (asset_id,),
        ).fetchone()
        raw = _with_source_missing(_row_to_dict(row)) if row else None
    if not raw:
        return None
    enriched = enrich_asset_rows([raw])
    return enriched[0] if enriched else raw


def insert_task(**fields: Any) -> int:
    data = {k: v for k, v in fields.items() if k in _TASK_FIELDS}
    if "module" not in data:
        raise ValueError("insert_task 需要 module")
    data.setdefault("status", "pending")
    for key in _JSON_TASK_FIELDS:
        if key in data:
            data[key] = _serialize_json_field(data[key])
    cols = list(data.keys())
    placeholders = ", ".join("?" for _ in cols)
    col_sql = ", ".join(cols)
    with write_connection() as conn:
        cur = conn.execute(
            f"INSERT INTO ext_fs_tasks ({col_sql}) VALUES ({placeholders})",
            [data[c] for c in cols],
        )
        return _require_lastrowid(cur)


def get_task(task_id: int) -> dict | None:
    with read_connection() as conn:
        row = conn.execute(
            f"SELECT {_TASK_SELECT} FROM ext_fs_tasks WHERE id = ?",
            (task_id,),
        ).fetchone()
        return _row_to_dict(row) if row else None


def find_generation_task(
    *,
    task_id: int | None = None,
    external_task_id: str | None = None,
    local_job_id: str | None = None,
    canvas_node_id: str | None = None,
) -> dict | None:
    """Lookup a generation row. Prefer explicit id, then remote/local ids, then node."""
    if task_id is not None:
        return get_task(int(task_id))

    def _one(clause: str, value: str) -> dict | None:
        with read_connection() as conn:
            row = conn.execute(
                f"SELECT {_TASK_SELECT} FROM ext_fs_tasks "
                f"WHERE {clause} ORDER BY id DESC LIMIT 1",
                (value,),
            ).fetchone()
        return _row_to_dict(row) if row else None

    ext = str(external_task_id or "").strip()
    if ext:
        found = _one("external_task_id = ?", ext)
        if found:
            return found
    local = str(local_job_id or "").strip()
    if local:
        found = _one("local_job_id = ?", local)
        if found:
            return found
    node = str(canvas_node_id or "").strip()
    if node:
        return _one("canvas_node_id = ?", node)
    return None


def update_task(task_id: int, **fields: Any) -> bool:
    data = {k: v for k, v in fields.items() if k in _TASK_FIELDS and v is not None}
    if not data:
        return False
    for key in _JSON_TASK_FIELDS:
        if key in data:
            data[key] = _serialize_json_field(data[key])
    sets = ", ".join(f"{k} = ?" for k in data)
    values = list(data.values()) + [task_id]
    with write_connection() as conn:
        cur = conn.execute(
            f"UPDATE ext_fs_tasks SET {sets} WHERE id = ?",
            values,
        )
        return cur.rowcount > 0


def query_tasks(
    *,
    status: str | None = None,
    module: str | None = None,
    modules: list[str] | None = None,
    canvas_id: int | str | None = None,
    generation_only: bool = True,
    limit: int = 50,
    offset: int = 0,
) -> list[dict]:
    """查询 ext_fs_tasks。

    显式 ``module`` / ``modules`` 时忽略 ``generation_only``；同时传入时优先 ``modules``。
    """
    clauses: list[str] = []
    params: list[Any] = []
    if status:
        clauses.append("status = ?")
        params.append(status)
    canvas_key = str(canvas_id).strip() if canvas_id not in (None, "") else ""
    if canvas_key:
        clauses.append("CAST(canvas_id AS TEXT) = ?")
        params.append(canvas_key)
    if modules:
        placeholders = ", ".join("?" for _ in modules)
        clauses.append(f"module IN ({placeholders})")
        params.extend(modules)
    elif module:
        clauses.append("module = ?")
        params.append(module)
    elif generation_only:
        placeholders = ", ".join("?" for _ in GENERATION_TASK_MODULES)
        clauses.append(f"module IN ({placeholders})")
        params.extend(GENERATION_TASK_MODULES)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    params.extend([max(1, min(int(limit), 1000)), max(0, int(offset))])
    sql = (
        f"SELECT {_TASK_SELECT} "
        f"FROM ext_fs_tasks {where} ORDER BY id DESC LIMIT ? OFFSET ?"
    )
    with read_connection() as conn:
        rows = conn.execute(sql, params).fetchall()
        return [_row_to_dict(r) for r in rows]


_SNAPSHOT_KEEP = 20
_SNAPSHOT_LIST_SELECT = "id, canvas_id, version, note, created_at"


def insert_canvas_snapshot(
    canvas_id: int,
    flow_json: str,
    *,
    version: int | None = None,
    note: str = "",
) -> int:
    cid = int(canvas_id)
    payload = str(flow_json or "").strip() or "{}"
    with write_connection() as conn:
        cur = conn.execute(
            "INSERT INTO ext_fs_canvas_snapshots (canvas_id, version, note, flow_json) "
            "VALUES (?, ?, ?, ?)",
            (cid, version, str(note or "").strip(), payload),
        )
        snap_id = _require_lastrowid(cur)
        extras = conn.execute(
            "SELECT id FROM ext_fs_canvas_snapshots WHERE canvas_id = ? "
            "ORDER BY id DESC LIMIT -1 OFFSET ?",
            (cid, _SNAPSHOT_KEEP),
        ).fetchall()
        if extras:
            conn.execute(
                f"DELETE FROM ext_fs_canvas_snapshots WHERE id IN "
                f"({', '.join('?' for _ in extras)})",
                [int(r["id"]) for r in extras],
            )
        return snap_id


def list_canvas_snapshots(canvas_id: int, *, limit: int = 20) -> list[dict]:
    cap = max(1, min(int(limit), 100))
    with read_connection() as conn:
        rows = conn.execute(
            f"SELECT {_SNAPSHOT_LIST_SELECT} FROM ext_fs_canvas_snapshots "
            "WHERE canvas_id = ? ORDER BY id DESC LIMIT ?",
            (int(canvas_id), cap),
        ).fetchall()
        return [_row_to_dict(r) for r in rows]


def get_canvas_snapshot(snapshot_id: int) -> dict | None:
    with read_connection() as conn:
        row = conn.execute(
            f"SELECT {_SNAPSHOT_LIST_SELECT}, flow_json FROM ext_fs_canvas_snapshots "
            "WHERE id = ?",
            (int(snapshot_id),),
        ).fetchone()
        return _row_to_dict(row) if row else None


def clear_generation_tasks() -> int:
    """删除全部生成类历史行（白名单 module）；不碰素材。返回删除条数。"""
    placeholders = ", ".join("?" for _ in GENERATION_TASK_MODULES)
    with write_connection() as conn:
        cur = conn.execute(
            f"DELETE FROM ext_fs_tasks WHERE module IN ({placeholders})",
            list(GENERATION_TASK_MODULES),
        )
        return int(cur.rowcount or 0)


_PROMPT_SELECT = (
    "id, builtin_key, kind, category_id, module, name, title_zh, title_en, "
    "description_zh, description_en, prompt_zh, prompt_en, negative_zh, negative_en, "
    "prompt_template, tags_json, attachments_json, params_schema, source, "
    "is_builtin, user_modified, is_hidden, created_at, updated_at"
)


def list_templates(
    *,
    module: str | None = None,
    kind: str | None = None,
    category_id: str | None = None,
    include_hidden: bool = False,
    source: str | None = None,
) -> list[dict]:
    clauses: list[str] = []
    params: list[Any] = []
    if module:
        clauses.append("module = ?")
        params.append(module)
    if kind:
        clauses.append("kind = ?")
        params.append(kind)
    if category_id:
        clauses.append("category_id = ?")
        params.append(category_id)
    if source == "custom":
        clauses.append("is_builtin = 0")
    elif source == "builtin":
        clauses.append("is_builtin = 1")
    if not include_hidden:
        clauses.append("COALESCE(is_hidden, 0) = 0")
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    sql = (
        f"SELECT {_PROMPT_SELECT} FROM ext_fs_prompt_templates {where} "
        "ORDER BY is_builtin DESC, id ASC"
    )
    with read_connection() as conn:
        rows = conn.execute(sql, params).fetchall()
        return [_normalize_template_row(_row_to_dict(r)) for r in rows]


def get_template(template_id: int) -> dict | None:
    with read_connection() as conn:
        row = conn.execute(
            f"SELECT {_PROMPT_SELECT} FROM ext_fs_prompt_templates WHERE id = ?",
            (template_id,),
        ).fetchone()
        return _normalize_template_row(_row_to_dict(row)) if row else None


def get_template_by_key(builtin_key: str) -> dict | None:
    with read_connection() as conn:
        row = conn.execute(
            f"SELECT {_PROMPT_SELECT} FROM ext_fs_prompt_templates WHERE builtin_key = ?",
            (builtin_key,),
        ).fetchone()
        return _normalize_template_row(_row_to_dict(row)) if row else None


def _normalize_template_row(data: dict[str, Any]) -> dict[str, Any]:
    prompt_zh = str(data.get("prompt_zh") or data.get("prompt_template") or "")
    data["prompt_zh"] = prompt_zh
    if not data.get("prompt_template"):
        data["prompt_template"] = prompt_zh
    if not data.get("title_zh"):
        data["title_zh"] = str(data.get("name") or "")
    if not data.get("name"):
        data["name"] = str(data.get("title_zh") or "")
    tags = data.get("tags_json")
    data["tags"] = tags if isinstance(tags, list) else []
    atts = data.get("attachments_json")
    data["attachments"] = atts if isinstance(atts, list) else []
    return data


def list_prompt_categories(*, kind: str | None = None) -> list[dict]:
    clauses: list[str] = []
    params: list[Any] = []
    if kind:
        clauses.append("kind = ?")
        params.append(kind)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with read_connection() as conn:
        rows = conn.execute(
            "SELECT id, kind, label_zh, label_en, description_zh, description_en, "
            f"sort_order, is_builtin, created_at, updated_at FROM ext_fs_prompt_categories "
            f"{where} ORDER BY sort_order ASC, id ASC",
            params,
        ).fetchall()
        return [_row_to_dict(r) for r in rows]


def upsert_prompt_category(
    *,
    category_id: str,
    kind: str,
    label_zh: str,
    label_en: str = "",
    description_zh: str = "",
    description_en: str = "",
    sort_order: int = 0,
    is_builtin: int = 0,
) -> str:
    category_id = str(category_id or "").strip()
    if not category_id:
        raise ValueError("category_id 必填")
    kind = "video" if kind == "video" else "image"
    with write_connection() as conn:
        conn.execute(
            "INSERT INTO ext_fs_prompt_categories "
            "(id, kind, label_zh, label_en, description_zh, description_en, sort_order, is_builtin, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP) "
            "ON CONFLICT(id) DO UPDATE SET "
            "kind=excluded.kind, label_zh=excluded.label_zh, label_en=excluded.label_en, "
            "description_zh=excluded.description_zh, description_en=excluded.description_en, "
            "sort_order=excluded.sort_order, updated_at=CURRENT_TIMESTAMP",
            (
                category_id,
                kind,
                label_zh,
                label_en,
                description_zh,
                description_en,
                int(sort_order),
                int(is_builtin),
            ),
        )
    return category_id


def delete_prompt_category(category_id: str) -> bool:
    with write_connection() as conn:
        row = conn.execute(
            "SELECT is_builtin FROM ext_fs_prompt_categories WHERE id = ?",
            (category_id,),
        ).fetchone()
        if not row:
            return False
        if int(row["is_builtin"] or 0) == 1:
            raise ValueError("内置分类不可删除")
        conn.execute(
            "UPDATE ext_fs_prompt_templates SET category_id = NULL WHERE category_id = ?",
            (category_id,),
        )
        cur = conn.execute(
            "DELETE FROM ext_fs_prompt_categories WHERE id = ? AND is_builtin = 0",
            (category_id,),
        )
        return cur.rowcount > 0


# ---------- RunningHub 超市（T8 t8-rh-tools 对齐）----------

_RH_CAT_SELECT = "id, name, sort_order, created_at"
_RH_APP_SELECT = (
    "id, webapp_id, title, description, cover_url, category_id, rh_site, "
    "sort_order, created_at, updated_at, "
    "COALESCE(source, 'runninghub') AS source, timeout_sec, node_info_json, "
    "workflow_relpath, workflow_file_hash, COALESCE(listed, 1) AS listed"
)


def _new_rh_id() -> str:
    return str(uuid.uuid4())


def list_rh_categories() -> list[dict]:
    with read_connection() as conn:
        rows = conn.execute(
            f"SELECT {_RH_CAT_SELECT} FROM ext_fs_rh_categories "
            "ORDER BY sort_order ASC, created_at ASC, id ASC"
        ).fetchall()
        return [_row_to_dict(r) for r in rows]


def upsert_rh_category(
    *,
    category_id: str | None = None,
    name: str,
    sort_order: int | None = None,
) -> dict:
    name = str(name or "").strip()
    if not name:
        raise ValueError("分类名称必填")
    cid = str(category_id or "").strip() or _new_rh_id()
    with write_connection() as conn:
        if sort_order is None:
            row = conn.execute(
                "SELECT COALESCE(MAX(sort_order), -1) AS m FROM ext_fs_rh_categories"
            ).fetchone()
            sort_order = int(row["m"] if row else -1) + 1
        conn.execute(
            "INSERT INTO ext_fs_rh_categories (id, name, sort_order) VALUES (?, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET name=excluded.name, sort_order=excluded.sort_order",
            (cid, name, int(sort_order)),
        )
        out = conn.execute(
            f"SELECT {_RH_CAT_SELECT} FROM ext_fs_rh_categories WHERE id = ?",
            (cid,),
        ).fetchone()
        return _row_to_dict(out) if out else {"id": cid, "name": name, "sort_order": sort_order}


def delete_rh_category(category_id: str) -> bool:
    cid = str(category_id or "").strip()
    if not cid:
        return False
    with write_connection() as conn:
        conn.execute(
            "UPDATE ext_fs_rh_apps SET category_id = NULL, updated_at = CURRENT_TIMESTAMP "
            "WHERE category_id = ?",
            (cid,),
        )
        cur = conn.execute("DELETE FROM ext_fs_rh_categories WHERE id = ?", (cid,))
        return cur.rowcount > 0


def reorder_rh_categories(ids: list[str]) -> list[dict]:
    ordered = [str(i).strip() for i in ids if str(i).strip()]
    with write_connection() as conn:
        for idx, cid in enumerate(ordered):
            conn.execute(
                "UPDATE ext_fs_rh_categories SET sort_order = ? WHERE id = ?",
                (idx, cid),
            )
    return list_rh_categories()


def list_rh_apps(
    *,
    category_id: str | None = None,
    q: str | None = None,
    source: str | None = None,
    listed_only: bool = False,
) -> list[dict]:
    clauses: list[str] = []
    params: list[Any] = []
    if category_id is not None:
        cat = str(category_id).strip()
        if cat == "" or cat == "__uncategorized__":
            clauses.append("(category_id IS NULL OR category_id = '')")
        else:
            clauses.append("category_id = ?")
            params.append(cat)
    if source is not None:
        src = str(source).strip().lower()
        if src in {"runninghub", "comfyui"}:
            clauses.append("COALESCE(source, 'runninghub') = ?")
            params.append(src)
    if listed_only:
        clauses.append("COALESCE(listed, 1) != 0")
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with read_connection() as conn:
        rows = conn.execute(
            f"SELECT {_RH_APP_SELECT} FROM ext_fs_rh_apps {where} "
            "ORDER BY sort_order ASC, created_at DESC, id ASC",
            params,
        ).fetchall()
        out = [_row_to_dict(r) for r in rows]
    needle = str(q or "").strip().lower()
    if needle:
        out = [
            r
            for r in out
            if needle in str(r.get("title") or "").lower()
            or needle in str(r.get("webapp_id") or "").lower()
            or needle in str(r.get("description") or "").lower()
        ]
    return out


def get_rh_app(app_id: str) -> dict | None:
    aid = str(app_id or "").strip()
    if not aid:
        return None
    with read_connection() as conn:
        row = conn.execute(
            f"SELECT {_RH_APP_SELECT} FROM ext_fs_rh_apps WHERE id = ?",
            (aid,),
        ).fetchone()
        return _row_to_dict(row) if row else None


def _existing_rh_app_id_for_webapp(
    conn: sqlite3.Connection,
    webapp_id: str,
    source: str,
) -> str | None:
    row = conn.execute(
        "SELECT id FROM ext_fs_rh_apps "
        "WHERE webapp_id = ? AND COALESCE(source, 'runninghub') = ? "
        "ORDER BY datetime(COALESCE(updated_at, created_at)) DESC, id ASC "
        "LIMIT 1",
        (webapp_id, source),
    ).fetchone()
    if not row:
        return None
    aid = str(row["id"] or "").strip()
    return aid or None


def upsert_rh_app(
    *,
    app_id: str | None = None,
    webapp_id: str,
    title: str,
    description: str = "",
    cover_url: str = "",
    category_id: str | None = None,
    rh_site: str = "cn",
    sort_order: int | None = None,
    source: str = "runninghub",
    timeout_sec: int | None = None,
    node_info_json: str | None = None,
    workflow_relpath: str | None = None,
    workflow_file_hash: str | None = None,
    listed: int | bool = 1,
) -> dict:
    webapp_id = str(webapp_id or "").strip()
    title = str(title or "").strip()
    if not webapp_id:
        raise ValueError("webappId 必填")
    if not title:
        raise ValueError("应用标题必填")
    site = str(rh_site or "cn").strip().lower()
    if site not in ("cn", "intl"):
        site = "cn"
    src = str(source or "runninghub").strip().lower() or "runninghub"
    if src not in {"runninghub", "comfyui"}:
        raise ValueError("source 须为 runninghub | comfyui")
    rel = str(workflow_relpath or "").strip()
    wf_hash = str(workflow_file_hash or "").strip()
    if src == "comfyui" and (not rel or not wf_hash):
        raise ValueError("source=comfyui 必须有 workflow 指针与 hash")
    cat = str(category_id or "").strip() or None
    aid = str(app_id or "").strip()
    listed_i = 1 if listed in (True, 1, "1") else 0
    timeout_i: int | None
    if timeout_sec in (None, ""):
        timeout_i = None
    else:
        timeout_i = int(timeout_sec)
        if timeout_i <= 0:
            timeout_i = None
        elif timeout_i > 2400:
            timeout_i = 2400
    with write_connection() as conn:
        if not aid:
            aid = _existing_rh_app_id_for_webapp(conn, webapp_id, src) or _new_rh_id()
        if sort_order is None:
            existing = conn.execute(
                "SELECT sort_order, node_info_json FROM ext_fs_rh_apps WHERE id = ?",
                (aid,),
            ).fetchone()
            if existing:
                sort_order = int(existing["sort_order"] or 0)
            else:
                row = conn.execute(
                    "SELECT COALESCE(MAX(sort_order), -1) AS m FROM ext_fs_rh_apps"
                ).fetchone()
                sort_order = int(row["m"] if row else -1) + 1
        elif node_info_json is None:
            existing = conn.execute(
                "SELECT node_info_json FROM ext_fs_rh_apps WHERE id = ?",
                (aid,),
            ).fetchone()
        else:
            existing = None
        if node_info_json is None and existing is not None:
            prev_info = existing["node_info_json"] if "node_info_json" in existing.keys() else None
            if prev_info not in (None, ""):
                node_info_json = str(prev_info)
        conn.execute(
            "INSERT INTO ext_fs_rh_apps "
            "(id, webapp_id, title, description, cover_url, category_id, rh_site, sort_order, "
            "source, timeout_sec, node_info_json, workflow_relpath, workflow_file_hash, listed, "
            "updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP) "
            "ON CONFLICT(id) DO UPDATE SET "
            "webapp_id=excluded.webapp_id, title=excluded.title, description=excluded.description, "
            "cover_url=excluded.cover_url, category_id=excluded.category_id, "
            "rh_site=excluded.rh_site, sort_order=excluded.sort_order, "
            "source=excluded.source, timeout_sec=excluded.timeout_sec, "
            "node_info_json=excluded.node_info_json, "
            "workflow_relpath=excluded.workflow_relpath, "
            "workflow_file_hash=excluded.workflow_file_hash, listed=excluded.listed, "
            "updated_at=CURRENT_TIMESTAMP",
            (
                aid,
                webapp_id,
                title,
                str(description or ""),
                str(cover_url or ""),
                cat,
                site,
                int(sort_order),
                src,
                timeout_i,
                None if node_info_json is None else str(node_info_json),
                rel or None,
                wf_hash or None,
                listed_i,
            ),
        )
        out = conn.execute(
            f"SELECT {_RH_APP_SELECT} FROM ext_fs_rh_apps WHERE id = ?",
            (aid,),
        ).fetchone()
        return _row_to_dict(out) if out else {"id": aid, "webapp_id": webapp_id, "title": title}


def delete_rh_app(app_id: str) -> bool:
    aid = str(app_id or "").strip()
    if not aid:
        return False
    with write_connection() as conn:
        cur = conn.execute("DELETE FROM ext_fs_rh_apps WHERE id = ?", (aid,))
        return cur.rowcount > 0


def reorder_rh_apps(ids: list[str]) -> list[dict]:
    ordered = [str(i).strip() for i in ids if str(i).strip()]
    with write_connection() as conn:
        for idx, aid in enumerate(ordered):
            conn.execute(
                "UPDATE ext_fs_rh_apps SET sort_order = ?, updated_at = CURRENT_TIMESTAMP "
                "WHERE id = ?",
                (idx, aid),
            )
    return list_rh_apps()


def _cat_to_t8(row: dict) -> dict:
    created = row.get("created_at")
    try:
        # SQLite CURRENT_TIMESTAMP → approximate epoch ms if parse fails use 0
        from datetime import datetime

        if isinstance(created, (int, float)):
            added = int(created)
        else:
            s = str(created or "").replace("Z", "")
            dt = datetime.fromisoformat(s) if s else None
            added = int(dt.timestamp() * 1000) if dt else 0
    except Exception:
        added = 0
    return {
        "id": str(row.get("id") or ""),
        "name": str(row.get("name") or ""),
        "order": int(row.get("sort_order") or 0),
        "createdAt": added,
    }


def _app_to_t8(row: dict) -> dict:
    created = row.get("created_at")
    try:
        from datetime import datetime

        if isinstance(created, (int, float)):
            added = int(created)
        else:
            s = str(created or "").replace("Z", "")
            dt = datetime.fromisoformat(s) if s else None
            added = int(dt.timestamp() * 1000) if dt else 0
    except Exception:
        added = 0
    site = str(row.get("rh_site") or "cn").strip().lower()
    if site not in ("cn", "intl"):
        site = "cn"
    return {
        "id": str(row.get("id") or ""),
        "webappId": str(row.get("webapp_id") or ""),
        "rhSite": site,
        "title": str(row.get("title") or ""),
        "description": str(row.get("description") or ""),
        "categoryId": str(row.get("category_id") or ""),
        "coverUrl": str(row.get("cover_url") or ""),
        "order": int(row.get("sort_order") or 0),
        "addedAt": added,
    }


def export_rh_market() -> dict:
    from datetime import datetime, timezone

    cats = list_rh_categories()
    apps = list_rh_apps()
    return {
        "schema": "t8-rh-tools",
        "version": 1,
        "exportedAt": datetime.now(timezone.utc).isoformat(),
        "categories": [_cat_to_t8(c) for c in cats],
        "tools": [_app_to_t8(a) for a in apps],
    }


def _parse_t8_category(raw: Any) -> dict | None:
    if not isinstance(raw, dict):
        return None
    cid = str(raw.get("id") or "").strip()
    name = str(raw.get("name") or "").strip()
    if not cid or not name:
        return None
    order = raw.get("order")
    try:
        sort_order = int(order) if order is not None else 0
    except (TypeError, ValueError):
        sort_order = 0
    return {"id": cid, "name": name, "sort_order": sort_order}


def _parse_t8_tool(raw: Any) -> dict | None:
    if not isinstance(raw, dict):
        return None
    aid = str(raw.get("id") or "").strip()
    webapp_id = str(raw.get("webappId") or raw.get("webapp_id") or "").strip()
    title = str(raw.get("title") or "").strip()
    if not aid or not webapp_id or not title:
        return None
    site = str(raw.get("rhSite") or raw.get("rh_site") or "cn").strip().lower()
    if site not in ("cn", "intl"):
        site = "cn"
    order = raw.get("order")
    try:
        sort_order = int(order) if order is not None else 0
    except (TypeError, ValueError):
        sort_order = 0
    return {
        "id": aid,
        "webapp_id": webapp_id,
        "title": title,
        "description": str(raw.get("description") or ""),
        "cover_url": str(raw.get("coverUrl") or raw.get("cover_url") or ""),
        "category_id": str(raw.get("categoryId") or raw.get("category_id") or "") or None,
        "rh_site": site,
        "sort_order": sort_order,
    }


def import_rh_market(payload: dict, *, mode: str = "replace") -> dict:
    if not isinstance(payload, dict):
        raise ValueError("导入数据无效")
    schema = str(payload.get("schema") or "").strip()
    if schema and schema != "t8-rh-tools":
        raise ValueError(f"不支持的 schema: {schema}（需要 t8-rh-tools）")
    if "categories" not in payload or "tools" not in payload:
        raise ValueError("导入文件缺少 categories / tools")
    cats_raw = payload.get("categories")
    tools_raw = payload.get("tools")
    if not isinstance(cats_raw, list) or not isinstance(tools_raw, list):
        raise ValueError("categories / tools 必须为数组")
    cats = [c for c in (_parse_t8_category(x) for x in cats_raw) if c]
    tools = [t for t in (_parse_t8_tool(x) for x in tools_raw) if t]
    mode_s = str(mode or "replace").strip().lower()
    if mode_s not in ("replace", "merge"):
        raise ValueError("mode 须为 replace 或 merge")

    with write_connection() as conn:
        if mode_s == "replace":
            conn.execute("DELETE FROM ext_fs_rh_apps")
            conn.execute("DELETE FROM ext_fs_rh_categories")
        for c in cats:
            conn.execute(
                "INSERT INTO ext_fs_rh_categories (id, name, sort_order) VALUES (?, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET name=excluded.name, sort_order=excluded.sort_order",
                (c["id"], c["name"], int(c["sort_order"])),
            )
        for t in tools:
            conn.execute(
                "INSERT INTO ext_fs_rh_apps "
                "(id, webapp_id, title, description, cover_url, category_id, rh_site, sort_order, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP) "
                "ON CONFLICT(id) DO UPDATE SET "
                "webapp_id=excluded.webapp_id, title=excluded.title, description=excluded.description, "
                "cover_url=excluded.cover_url, category_id=excluded.category_id, "
                "rh_site=excluded.rh_site, sort_order=excluded.sort_order, "
                "updated_at=CURRENT_TIMESTAMP",
                (
                    t["id"],
                    t["webapp_id"],
                    t["title"],
                    t["description"],
                    t["cover_url"],
                    t["category_id"],
                    t["rh_site"],
                    int(t["sort_order"]),
                ),
            )

    return {
        "categories": list_rh_categories(),
        "tools": list_rh_apps(),
        "categoryCount": len(cats),
        "toolCount": len(tools),
        "mode": mode_s,
    }


DEFAULT_GROUPS = ("原始素材", "AI 生成", "收藏")


def ensure_default_groups() -> list[dict]:
    """确保默认分组存在，返回当前全部分组。"""
    existing = list_groups()
    names = {str(g.get("name") or "") for g in existing}
    for i, name in enumerate(DEFAULT_GROUPS):
        if name not in names:
            create_group(name, parent_id=None, sort_order=i)
    return list_groups()


def parse_asset_tags(asset: dict[str, Any] | None) -> list[str]:
    """从 ai_metadata.tags 读取标签列表。"""
    if not asset:
        return []
    meta = asset.get("ai_metadata")
    if isinstance(meta, str):
        meta = _maybe_parse_json(meta)
    if not isinstance(meta, dict):
        return []
    tags = meta.get("tags") or []
    if not isinstance(tags, list):
        return []
    out: list[str] = []
    for t in tags:
        name = str(t).strip()
        if name and name not in out:
            out.append(name)
    return out


def merge_asset_tags(asset: dict[str, Any], tags: list[str]) -> dict[str, Any]:
    """合并标签到 ai_metadata，返回可写入的 metadata dict。"""
    meta = asset.get("ai_metadata")
    if isinstance(meta, str):
        meta = _maybe_parse_json(meta)
    if not isinstance(meta, dict):
        meta = {}
    else:
        meta = dict(meta)
    cleaned: list[str] = []
    for t in tags:
        name = str(t).strip()
        if name and name not in cleaned:
            cleaned.append(name)
    meta["tags"] = cleaned
    return meta


def set_asset_tags(asset_id: int, tags: list[str]) -> bool:
    asset = get_asset(asset_id)
    if not asset:
        return False
    meta = merge_asset_tags(asset, tags)
    return update_asset(asset_id, ai_metadata=meta)


def _parse_positive_id(raw: Any) -> int | None:
    if raw is None or isinstance(raw, bool):
        return None
    try:
        n = int(raw)
    except (TypeError, ValueError):
        text = str(raw or "").strip()
        if not text:
            return None
        try:
            n = int(text)
        except (TypeError, ValueError):
            return None
    return n if n > 0 else None


def _is_derived_asset_source(source: str) -> bool:
    from library_paths import is_derived_ingest_source

    return is_derived_ingest_source(source)


def _generation_dict(meta: dict[str, Any]) -> dict[str, Any]:
    gen = meta.get("generation")
    return dict(gen) if isinstance(gen, dict) else {}


def _canvas_name_by_id(canvas_id: int) -> str:
    with read_connection() as conn:
        row = conn.execute(
            "SELECT name FROM ext_fs_canvases WHERE id = ?",
            (int(canvas_id),),
        ).fetchone()
    if not row:
        return ""
    return str(row["name"] or "").strip()


def ensure_canvas_outputs_group() -> int:
    hits = [
        g
        for g in list_groups()
        if str(g.get("name") or "").strip() == CANVAS_OUTPUTS_GROUP_NAME
        and g.get("id") is not None
    ]
    if hits:
        hits.sort(key=lambda g: int(g["id"]))
        return int(hits[0]["id"])
    return create_group(CANVAS_OUTPUTS_GROUP_NAME, sort_order=0)


def stamp_derived_asset_library(
    meta: dict[str, Any] | None,
    *,
    canvas_id: Any = None,
    group_id: Any = None,
    assign_group: bool = True,
) -> tuple[dict[str, Any], int | None]:
    """Stamp canvasId / canvasTag / tags; optionally assign「画布产物」."""
    from library_paths import is_untitled_canvas_name

    out = dict(meta) if isinstance(meta, dict) else {}
    gen = _generation_dict(out)
    cid = _parse_positive_id(canvas_id)
    if cid is None:
        cid = _parse_positive_id(gen.get("canvasId"))
    tags = parse_asset_tags({"ai_metadata": out})
    if cid is not None:
        gen["canvasId"] = cid
        name = _canvas_name_by_id(cid)
        managed = str(gen.get("canvasTag") or "").strip()
        if name and not is_untitled_canvas_name(name):
            if managed and managed != name:
                tags = [t for t in tags if t != managed]
            if name not in tags:
                tags.append(name)
            gen["canvasTag"] = name
        out["generation"] = gen
        out["tags"] = tags
    elif gen:
        out["generation"] = gen
        if tags:
            out["tags"] = tags

    assigned: int | None = None
    existing_gid = _parse_positive_id(group_id)
    if existing_gid is not None:
        assigned = existing_gid
    elif assign_group and cid is not None:
        assigned = ensure_canvas_outputs_group()
    return out, assigned


def _apply_derived_library_stamp(
    data: dict[str, Any],
    *,
    canvas_id: Any = None,
) -> dict[str, Any]:
    if not _is_derived_asset_source(str(data.get("source") or "")):
        return data
    meta, gid = stamp_derived_asset_library(
        _as_meta_dict(data.get("ai_metadata")),
        canvas_id=canvas_id,
        group_id=data.get("group_id"),
    )
    out = dict(data)
    out["ai_metadata"] = meta
    if gid is not None and out.get("group_id") in (None, ""):
        out["group_id"] = gid
    return out


def retag_assets_for_canvas_rename(canvas_id: int, new_name: str) -> int:
    """Replace the managed canvas tag on assets stamped with this canvasId."""
    from library_paths import is_untitled_canvas_name

    cid = _parse_positive_id(canvas_id)
    label = str(new_name or "").strip()
    if cid is None or not label or is_untitled_canvas_name(label):
        return 0
    changed = 0
    for row in iter_library_assets():
        meta = _as_meta_dict(row.get("ai_metadata"))
        gen = _generation_dict(meta)
        if _parse_positive_id(gen.get("canvasId")) != cid:
            continue
        tags = parse_asset_tags(row)
        managed = str(gen.get("canvasTag") or "").strip()
        if managed:
            tags = [t for t in tags if t != managed]
        if label not in tags:
            tags.append(label)
        gen["canvasId"] = cid
        gen["canvasTag"] = label
        meta["generation"] = gen
        meta["tags"] = tags
        update_asset(int(row["id"]), ai_metadata=meta)
        changed += 1
    return changed


def _iter_library_and_trash_assets() -> Iterator[dict]:
    yield from iter_library_assets()
    offset = 0
    while True:
        batch = query_trash_assets(limit=1000, offset=offset)
        if not batch:
            break
        yield from batch
        if len(batch) < 1000:
            break
        offset += len(batch)


def _asset_local_paths(asset: dict[str, Any]) -> list[Path]:
    found: list[Path] = []
    seen: set[str] = set()
    for key in ("origin_path", "file_path"):
        raw = str(asset.get(key) or "").strip()
        if not raw:
            continue
        path = Path(raw)
        try:
            if not path.is_absolute():
                continue
            resolved = path.expanduser().resolve()
        except OSError:
            continue
        if not resolved.exists():
            continue
        key_s = str(resolved)
        if key_s in seen:
            continue
        seen.add(key_s)
        found.append(resolved)
    return found


def assets_for_canvas(
    canvas_id: int, *, folder: Path | None = None
) -> list[dict[str, Any]]:
    """Derived outputs stamped with this canvas, plus files sitting in its folder."""
    from library_paths import is_derived_ingest_source

    cid = int(canvas_id)
    folder_res: Path | None = None
    if folder is not None:
        try:
            folder_res = folder.resolve()
        except OSError:
            folder_res = None
    found: dict[int, dict[str, Any]] = {}
    for row in _iter_library_and_trash_assets():
        try:
            aid = int(row.get("id") or 0)
        except (TypeError, ValueError):
            continue
        if aid <= 0:
            continue
        meta = _as_meta_dict(row.get("ai_metadata"))
        gen = _generation_dict(meta)
        stamped = _parse_positive_id(gen.get("canvasId")) == cid
        under = False
        if folder_res is not None:
            for path in _asset_local_paths(row):
                try:
                    path.relative_to(folder_res)
                    under = True
                    break
                except ValueError:
                    continue
        if under:
            found[aid] = row
            continue
        if not stamped:
            continue
        source = str(row.get("source") or "")
        if not is_derived_ingest_source(source):
            continue
        found[aid] = row
    return list(found.values())


def drop_asset_row(asset_id: int) -> bool:
    """Delete the library row regardless of trash state (files handled by caller)."""
    with write_connection() as conn:
        cur = conn.execute(
            "DELETE FROM ext_fs_assets WHERE id = ?",
            (int(asset_id),),
        )
        return cur.rowcount > 0


def recycle_asset_leftovers(
    asset: dict[str, Any], *, skip_under: Path | None = None
) -> None:
    """Recycle owned files / thumbs still on disk and not inside skip_under."""
    from library_paths import library_root, path_is_allowed, recycle_library_item, prune_empty_thumbs_dir

    skip: Path | None = None
    if skip_under is not None:
        try:
            skip = skip_under.resolve()
        except OSError:
            skip = None

    def _inside_skip(path: Path) -> bool:
        if skip is None:
            return False
        try:
            path.resolve().relative_to(skip)
            return True
        except (OSError, ValueError):
            return False

    mode = str(asset.get("storage_mode") or "copy").strip().lower()
    if mode != "link":
        for path in _asset_local_paths(asset):
            if _inside_skip(path):
                continue
            if path_is_allowed(path):
                try:
                    recycle_library_item(path)
                except OSError:
                    pass
    thumb = str(asset.get("thumbnail_path") or "").strip()
    root = library_root()
    if not thumb:
        return
    dest = Path(thumb)
    if not dest.is_absolute() and root is not None:
        dest = root / thumb
    try:
        dest = dest.resolve()
    except OSError:
        return
    if dest.is_file() and not _inside_skip(dest) and path_is_allowed(dest):
        parent = dest.parent
        try:
            recycle_library_item(dest)
        except OSError:
            pass
        else:
            prune_empty_thumbs_dir(parent)


def backfill_canvas_library_classify() -> int:
    """Stamp ungrouped derived assets that already have generation.canvasId."""
    n = 0
    for row in iter_library_assets():
        meta = _as_meta_dict(row.get("ai_metadata"))
        gen = _generation_dict(meta)
        cid = _parse_positive_id(gen.get("canvasId"))
        if cid is None:
            continue
        need_group = row.get("group_id") in (None, "")
        need_tag = not str(gen.get("canvasTag") or "").strip()
        if not need_group and not need_tag:
            continue
        meta, gid = stamp_derived_asset_library(
            meta,
            canvas_id=cid,
            group_id=row.get("group_id"),
        )
        patch: dict[str, Any] = {"ai_metadata": meta}
        if need_group and gid is not None:
            patch["group_id"] = gid
        update_asset(int(row["id"]), **patch)
        n += 1
    return n


def ensure_canvas_library_classify() -> int:
    """Backfill old rows with generation.canvasId once per database."""
    global _canvas_classify_backfilled_for
    key = str(db_path())
    if _canvas_classify_backfilled_for == key:
        return 0
    n = backfill_canvas_library_classify()
    _canvas_classify_backfilled_for = key
    return n


_header_kind_backfilled_for: str | None = None


def reconcile_mislabeled_media_files() -> int:
    """Rename library files whose bytes disagree with the stored image kind.

    RunningHub audio (FLAC) was saved as ``gen_*.png`` and indexed as an image.
    """
    global _header_kind_backfilled_for
    key = str(db_path())
    if _header_kind_backfilled_for == key:
        return 0
    _header_kind_backfilled_for = key
    from asset_link import resolve_fs_asset_path
    from media_types import sniff_media_header

    n = 0
    for row in iter_library_assets():
        path = resolve_fs_asset_path(row)
        if path is None or not path.is_file():
            continue
        try:
            raw = path.read_bytes()[:64]
        except OSError:
            continue
        sniffed = sniff_media_header(raw)
        if not sniffed:
            continue
        kind, suffix, mime = sniffed
        stored = str(row.get("media_kind") or "").strip().lower()
        if stored == kind and path.suffix.lower() == suffix:
            continue
        dest = path
        if path.suffix.lower() != suffix:
            dest = path.with_suffix(suffix)
            if dest.exists():
                continue
            try:
                path.replace(dest)
            except OSError:
                continue
        old_s = str(path.resolve())
        new_s = str(dest.resolve())
        raw_id = row.get("id")
        if isinstance(raw_id, bool) or not isinstance(raw_id, (int, str)):
            continue
        try:
            asset_id = int(raw_id)
        except ValueError:
            continue
        update_asset(
            asset_id,
            filename=dest.name,
            file_path=new_s,
            origin_path=new_s,
            mime_type=mime,
            media_kind=kind,
        )
        if old_s != new_s:
            _replace_flow_text(old_s, new_s)
            forward_old = old_s.replace("\\", "/")
            forward_new = new_s.replace("\\", "/")
            if forward_old != old_s:
                _replace_flow_text(forward_old, forward_new)
            _replace_flow_text(path.name, dest.name)
        n += 1
    return n


def _replace_flow_text(old: str, new: str) -> None:
    if not old or old == new:
        return
    with write_connection() as conn:
        conn.execute(
            "UPDATE ext_fs_canvases SET flow_json = REPLACE(flow_json, ?, ?) "
            "WHERE instr(flow_json, ?) > 0",
            (old, new, old),
        )


def asset_display_title(row: dict[str, Any] | None) -> str:
    """Human-facing name: custom title, else filename."""
    if not row:
        return ""
    title = str(row.get("title") or "").strip()
    if title:
        return title
    return str(row.get("filename") or "").strip()


def _group_ids_matching_name(keyword: str) -> list[int]:
    want = str(keyword or "").strip().lower()
    if not want:
        return []
    out: list[int] = []
    for group in list_groups():
        name = str(group.get("name") or "").lower()
        if want in name:
            try:
                out.append(int(group["id"]))
            except (TypeError, ValueError, KeyError):
                continue
    return out


def enrich_asset_row(
    row: dict[str, Any],
    groups_by_id: dict[int, str] | None = None,
) -> dict[str, Any]:
    """Attach title fallback, tags[], and group_name for UI / MCP."""
    out = dict(row)
    out["title"] = asset_display_title(out)
    out["tags"] = parse_asset_tags(out)
    gid = out.get("group_id")
    name = None
    if gid not in (None, ""):
        try:
            key = int(gid)
        except (TypeError, ValueError):
            key = None
        if key is not None:
            mapping = groups_by_id
            if mapping is None:
                mapping = {
                    int(g["id"]): str(g.get("name") or "")
                    for g in list_groups()
                    if g.get("id") is not None
                }
            name = mapping.get(key) or None
    out["group_name"] = name
    return out


def enrich_asset_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not rows:
        return []
    mapping = {
        int(g["id"]): str(g.get("name") or "")
        for g in list_groups()
        if g.get("id") is not None
    }
    return [enrich_asset_row(row, mapping) for row in rows]


def list_asset_tags(*, limit: int = 1000) -> list[dict[str, Any]]:
    """Unique tags on active library assets, with counts."""
    counts: dict[str, int] = {}
    for row in query_assets(limit=max(1, min(int(limit), 1000))):
        for tag in row.get("tags") or parse_asset_tags(row):
            name = str(tag).strip()
            if not name:
                continue
            counts[name] = counts.get(name, 0) + 1
    return [
        {"name": name, "count": counts[name]}
        for name in sorted(counts.keys(), key=lambda s: s.lower())
    ]


def rename_group(group_id: int, name: str) -> bool:
    name = (name or "").strip()
    if not name:
        return False
    with write_connection() as conn:
        cur = conn.execute(
            "UPDATE ext_fs_groups SET name = ? WHERE id = ?",
            (name, group_id),
        )
        return cur.rowcount > 0


def delete_group(group_id: int, *, move_to: int | None = None) -> bool:
    """删除分组；素材迁移到 move_to（或置空）。"""
    with write_connection() as conn:
        conn.execute(
            "UPDATE ext_fs_assets SET group_id = ?, updated_at = CURRENT_TIMESTAMP "
            "WHERE group_id = ?",
            (move_to, group_id),
        )
        cur = conn.execute("DELETE FROM ext_fs_groups WHERE id = ?", (group_id,))
        return cur.rowcount > 0


# 历史女装电商模块预设（试衣/换背景/虚拟模特/平铺/修复/放大）已下架，不再播种。
RETIRED_FASHION_BUILTIN_KEYS: tuple[str, ...] = (
    "ecomm_tryon_01",
    "ecomm_bg_studio_01",
    "ecomm_bg_scene_01",
    "ecomm_model_gen_01",
    "ecomm_flatlay_01",
    "ecomm_detail_fix_01",
    "ecomm_upscale_01",
)
_RETIRED_FASHION_CATEGORY_ID = "image-fashion-ecommerce"
_FASHION_RETIRE_META_KEY = "fashion_builtin_retired_v1"


def _retire_fashion_builtin_templates(conn: sqlite3.Connection) -> int:
    """隐藏已下架的 ecomm_* 内置模板；若「女装电商」分类下无可见模板则删除该分类。"""
    if not RETIRED_FASHION_BUILTIN_KEYS:
        return 0
    placeholders = ",".join("?" * len(RETIRED_FASHION_BUILTIN_KEYS))
    cur = conn.execute(
        f"UPDATE ext_fs_prompt_templates SET is_hidden = 1, updated_at = CURRENT_TIMESTAMP "
        f"WHERE builtin_key IN ({placeholders}) AND COALESCE(is_hidden, 0) = 0",
        RETIRED_FASHION_BUILTIN_KEYS,
    )
    changed = int(cur.rowcount or 0)
    visible = conn.execute(
        "SELECT COUNT(*) AS n FROM ext_fs_prompt_templates "
        "WHERE category_id = ? AND COALESCE(is_hidden, 0) = 0",
        (_RETIRED_FASHION_CATEGORY_ID,),
    ).fetchone()
    if visible is not None and int(visible["n"] or 0) == 0:
        conn.execute(
            "DELETE FROM ext_fs_prompt_categories WHERE id = ?",
            (_RETIRED_FASHION_CATEGORY_ID,),
        )
    _set_meta(conn, _FASHION_RETIRE_META_KEY, "1")
    return changed


SEEDS_PATH = Path(__file__).resolve().parent / "prompt_seeds.json"


def _load_seed_payload() -> dict[str, Any]:
    if not SEEDS_PATH.is_file():
        return {"categories": [], "templates": []}
    try:
        return json.loads(SEEDS_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"categories": [], "templates": []}


_SEED_META_KEY = "prompt_seed_version"


def _get_meta(conn: sqlite3.Connection, key: str) -> str | None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS ext_fs_meta ("
        "key TEXT PRIMARY KEY, value TEXT, updated_at TEXT)"
    )
    row = conn.execute(
        "SELECT value FROM ext_fs_meta WHERE key = ?", (key,)
    ).fetchone()
    return str(row["value"]) if row else None


def _set_meta(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS ext_fs_meta ("
        "key TEXT PRIMARY KEY, value TEXT, updated_at TEXT)"
    )
    conn.execute(
        "INSERT INTO ext_fs_meta (key, value, updated_at) VALUES (?, ?, CURRENT_TIMESTAMP) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=CURRENT_TIMESTAMP",
        (key, value),
    )


def ensure_builtin_templates() -> int:
    """幂等播种分类 + T8 内置；并退役历史女装电商模板。"""
    payload = _load_seed_payload()
    version = str(payload.get("version") or "t8-prompt-seeds")
    added = 0
    with write_connection() as conn:
        if _get_meta(conn, _SEED_META_KEY) == version:
            return _retire_fashion_builtin_templates(conn)
        for cat in payload.get("categories") or []:
            if not isinstance(cat, dict):
                continue
            cid = str(cat.get("id") or "").strip()
            if not cid:
                continue
            conn.execute(
                "INSERT INTO ext_fs_prompt_categories "
                "(id, kind, label_zh, label_en, description_zh, description_en, sort_order, is_builtin, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, 1, CURRENT_TIMESTAMP) "
                "ON CONFLICT(id) DO UPDATE SET "
                "kind=excluded.kind, label_zh=excluded.label_zh, label_en=excluded.label_en, "
                "description_zh=excluded.description_zh, description_en=excluded.description_en, "
                "sort_order=excluded.sort_order, is_builtin=1, updated_at=CURRENT_TIMESTAMP",
                (
                    cid,
                    "video" if cat.get("kind") == "video" else "image",
                    str(cat.get("labelZh") or cat.get("label_zh") or cid),
                    str(cat.get("labelEn") or cat.get("label_en") or ""),
                    str(cat.get("descriptionZh") or cat.get("description_zh") or ""),
                    str(cat.get("descriptionEn") or cat.get("description_en") or ""),
                    int(cat.get("order") or cat.get("sort_order") or 0),
                ),
            )

        seed_items: list[dict[str, Any]] = []
        for item in payload.get("templates") or []:
            if isinstance(item, dict):
                seed_items.append(item)

        for item in seed_items:
            key = str(item.get("id") or item.get("builtin_key") or "").strip()
            if not key:
                continue
            existing = conn.execute(
                "SELECT id, user_modified FROM ext_fs_prompt_templates WHERE builtin_key = ?",
                (key,),
            ).fetchone()
            prompt_zh = str(item.get("promptZh") or item.get("prompt_zh") or item.get("prompt_template") or "")
            title_zh = str(item.get("titleZh") or item.get("title_zh") or item.get("name") or key)
            title_en = str(item.get("titleEn") or item.get("title_en") or title_zh)
            kind = "video" if item.get("kind") == "video" else "image"
            category_id = str(item.get("categoryId") or item.get("category_id") or "image-product-commercial")
            module = str(item.get("module") or ("video" if kind == "video" else "edit"))
            tags = item.get("tags") if isinstance(item.get("tags"), list) else []
            params_schema = json.dumps({"template_key": key}, ensure_ascii=False)
            if existing is None:
                conn.execute(
                    "INSERT INTO ext_fs_prompt_templates ("
                    "builtin_key, kind, category_id, module, name, title_zh, title_en, "
                    "description_zh, description_en, prompt_zh, prompt_en, negative_zh, negative_en, "
                    "prompt_template, tags_json, attachments_json, params_schema, source, "
                    "is_builtin, user_modified, is_hidden, updated_at"
                    ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '[]', ?, ?, 1, 0, 0, CURRENT_TIMESTAMP)",
                    (
                        key,
                        kind,
                        category_id,
                        module,
                        title_zh,
                        title_zh,
                        title_en,
                        str(item.get("descriptionZh") or item.get("description_zh") or ""),
                        str(item.get("descriptionEn") or item.get("description_en") or ""),
                        prompt_zh,
                        str(item.get("promptEn") or item.get("prompt_en") or prompt_zh),
                        str(item.get("negativeZh") or item.get("negative_zh") or ""),
                        str(item.get("negativeEn") or item.get("negative_en") or ""),
                        prompt_zh,
                        json.dumps(tags, ensure_ascii=False),
                        params_schema,
                        str(item.get("source") or "curated"),
                    ),
                )
                added += 1
            elif int(existing["user_modified"] or 0) == 0:
                conn.execute(
                    "UPDATE ext_fs_prompt_templates SET "
                    "kind=?, category_id=?, module=?, name=?, title_zh=?, title_en=?, "
                    "description_zh=?, description_en=?, prompt_zh=?, prompt_en=?, "
                    "negative_zh=?, negative_en=?, prompt_template=?, tags_json=?, "
                    "params_schema=?, source=?, is_builtin=1, updated_at=CURRENT_TIMESTAMP "
                    "WHERE id=?",
                    (
                        kind,
                        category_id,
                        module,
                        title_zh,
                        title_zh,
                        title_en,
                        str(item.get("descriptionZh") or item.get("description_zh") or ""),
                        str(item.get("descriptionEn") or item.get("description_en") or ""),
                        prompt_zh,
                        str(item.get("promptEn") or item.get("prompt_en") or prompt_zh),
                        str(item.get("negativeZh") or item.get("negative_zh") or ""),
                        str(item.get("negativeEn") or item.get("negative_en") or ""),
                        prompt_zh,
                        json.dumps(tags, ensure_ascii=False),
                        params_schema,
                        str(item.get("source") or "curated"),
                        int(existing["id"]),
                    ),
                )
        _set_meta(conn, _SEED_META_KEY, version)
        added += _retire_fashion_builtin_templates(conn)
    return added


def insert_template(
    *,
    module: str = "edit",
    name: str,
    prompt_template: str,
    params_schema: Any = None,
    is_builtin: int = 0,
    kind: str = "image",
    category_id: str | None = None,
    title_zh: str | None = None,
    title_en: str = "",
    description_zh: str = "",
    description_en: str = "",
    prompt_en: str = "",
    negative_zh: str = "",
    negative_en: str = "",
    tags: list[str] | None = None,
    attachments: list[dict] | None = None,
    source: str = "custom",
    builtin_key: str | None = None,
) -> int:
    title = (title_zh or name or "").strip()
    prompt_zh = (prompt_template or "").strip()
    kind = "video" if kind == "video" else "image"
    cat = category_id or (
        "video-cinematic-shot" if kind == "video" else "image-product-commercial"
    )
    with write_connection() as conn:
        cur = conn.execute(
            "INSERT INTO ext_fs_prompt_templates ("
            "builtin_key, kind, category_id, module, name, title_zh, title_en, "
            "description_zh, description_en, prompt_zh, prompt_en, negative_zh, negative_en, "
            "prompt_template, tags_json, attachments_json, params_schema, source, "
            "is_builtin, user_modified, is_hidden, updated_at"
            ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0, CURRENT_TIMESTAMP)",
            (
                builtin_key,
                kind,
                cat,
                module,
                title,
                title,
                title_en or title,
                description_zh,
                description_en,
                prompt_zh,
                prompt_en or prompt_zh,
                negative_zh,
                negative_en,
                prompt_zh,
                json.dumps(tags or [], ensure_ascii=False),
                json.dumps(attachments or [], ensure_ascii=False),
                _serialize_json_field(params_schema),
                source if is_builtin else "custom",
                int(is_builtin),
            ),
        )
        return _require_lastrowid(cur)


def upsert_prompt_template(
    *,
    template_id: int | None = None,
    kind: str = "image",
    category_id: str | None = None,
    title_zh: str,
    title_en: str = "",
    description_zh: str = "",
    description_en: str = "",
    prompt_zh: str,
    prompt_en: str = "",
    negative_zh: str = "",
    negative_en: str = "",
    tags: list[str] | None = None,
    attachments: list[dict] | None = None,
    module: str = "edit",
) -> dict[str, Any]:
    title_zh = (title_zh or "").strip()
    prompt_zh = (prompt_zh or "").strip()
    if not title_zh or not prompt_zh:
        raise ValueError("标题与提示词不能为空")
    kind = "video" if kind == "video" else "image"
    cat = category_id or (
        "video-cinematic-shot" if kind == "video" else "image-product-commercial"
    )
    tags_json = json.dumps(tags or [], ensure_ascii=False)
    att_json = json.dumps(attachments or [], ensure_ascii=False)
    with write_connection() as conn:
        if template_id is None:
            cur = conn.execute(
                "INSERT INTO ext_fs_prompt_templates ("
                "kind, category_id, module, name, title_zh, title_en, description_zh, description_en, "
                "prompt_zh, prompt_en, negative_zh, negative_en, prompt_template, tags_json, "
                "attachments_json, source, is_builtin, user_modified, is_hidden, updated_at"
                ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'custom', 0, 0, 0, CURRENT_TIMESTAMP)",
                (
                    kind,
                    cat,
                    module,
                    title_zh,
                    title_zh,
                    title_en or title_zh,
                    description_zh,
                    description_en,
                    prompt_zh,
                    prompt_en or prompt_zh,
                    negative_zh,
                    negative_en,
                    prompt_zh,
                    tags_json,
                    att_json,
                ),
            )
            tid = _require_lastrowid(cur)
        else:
            row = conn.execute(
                "SELECT is_builtin FROM ext_fs_prompt_templates WHERE id = ?",
                (template_id,),
            ).fetchone()
            if not row:
                raise ValueError("模板不存在")
            user_modified = 1 if int(row["is_builtin"] or 0) == 1 else 0
            conn.execute(
                "UPDATE ext_fs_prompt_templates SET "
                "kind=?, category_id=?, module=?, name=?, title_zh=?, title_en=?, "
                "description_zh=?, description_en=?, prompt_zh=?, prompt_en=?, "
                "negative_zh=?, negative_en=?, prompt_template=?, tags_json=?, "
                "attachments_json=?, user_modified=CASE WHEN is_builtin=1 THEN 1 ELSE user_modified END, "
                "updated_at=CURRENT_TIMESTAMP WHERE id=?",
                (
                    kind,
                    cat,
                    module,
                    title_zh,
                    title_zh,
                    title_en or title_zh,
                    description_zh,
                    description_en,
                    prompt_zh,
                    prompt_en or prompt_zh,
                    negative_zh,
                    negative_en,
                    prompt_zh,
                    tags_json,
                    att_json,
                    int(template_id),
                ),
            )
            _ = user_modified
            tid = int(template_id)
    out = get_template(tid)
    if not out:
        raise RuntimeError("保存失败")
    return out


def delete_prompt_template(template_id: int) -> dict[str, Any]:
    with write_connection() as conn:
        row = conn.execute(
            "SELECT id, is_builtin, is_hidden FROM ext_fs_prompt_templates WHERE id = ?",
            (template_id,),
        ).fetchone()
        if not row:
            return {"ok": False, "reason": "not_found"}
        if int(row["is_builtin"] or 0) == 1:
            conn.execute(
                "UPDATE ext_fs_prompt_templates SET is_hidden = 1, updated_at = CURRENT_TIMESTAMP "
                "WHERE id = ?",
                (template_id,),
            )
            return {"ok": True, "action": "hidden"}
        conn.execute("DELETE FROM ext_fs_prompt_templates WHERE id = ?", (template_id,))
        return {"ok": True, "action": "deleted"}


def restore_prompt_template(template_id: int) -> dict[str, Any]:
    """还原内置模板到系统种子默认，并取消隐藏。"""
    row = get_template(template_id)
    if not row:
        raise ValueError("模板不存在")
    if int(row.get("is_builtin") or 0) != 1:
        raise ValueError("仅内置模板可还原系统默认")
    key = str(row.get("builtin_key") or "").strip()
    if not key:
        raise ValueError("缺少 builtin_key")
    if key in RETIRED_FASHION_BUILTIN_KEYS:
        raise ValueError("该模板已下架，无法还原")
    # 强制按种子重写：临时清 user_modified 后 ensure
    with write_connection() as conn:
        conn.execute(
            "UPDATE ext_fs_prompt_templates SET user_modified = 0, is_hidden = 0 "
            "WHERE id = ?",
            (template_id,),
        )
    ensure_builtin_templates()
    with write_connection() as conn:
        conn.execute(
            "UPDATE ext_fs_prompt_templates SET user_modified = 0, is_hidden = 0, "
            "updated_at = CURRENT_TIMESTAMP WHERE builtin_key = ?",
            (key,),
        )
    out = get_template_by_key(key)
    if not out:
        raise RuntimeError("还原失败")
    return out


def unhide_prompt_template(template_id: int) -> bool:
    with write_connection() as conn:
        cur = conn.execute(
            "UPDATE ext_fs_prompt_templates SET is_hidden = 0, updated_at = CURRENT_TIMESTAMP "
            "WHERE id = ? AND is_builtin = 1",
            (template_id,),
        )
        return cur.rowcount > 0


# ------------------------------------------------------- white-model scenes
# Custom scene archive: a named snapshot of a WmScene (primitives + groups)
# saved from the full-screen editor and re-applied to any 白模运镜 node.

_WM_SCENE_KINDS = ("custom", "figure", "builtin")


def list_wm_scenes(kind: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
    sql = (
        "SELECT id, name, kind, box_count, note, created_at, updated_at "
        "FROM ext_fs_wm_scenes"
    )
    args: list[Any] = []
    if kind:
        sql += " WHERE kind = ?"
        args.append(str(kind))
    sql += " ORDER BY updated_at DESC, id DESC LIMIT ?"
    args.append(max(1, min(int(limit or 200), 500)))
    with read_connection() as conn:
        return [dict(r) for r in conn.execute(sql, args).fetchall()]


def get_wm_scene(scene_id: int) -> dict[str, Any] | None:
    with read_connection() as conn:
        row = conn.execute(
            "SELECT id, name, kind, scene_json, box_count, note, created_at, updated_at "
            "FROM ext_fs_wm_scenes WHERE id = ?",
            (int(scene_id),),
        ).fetchone()
    if not row:
        return None
    out = dict(row)
    raw = out.get("scene_json") or "{}"
    try:
        out["scene"] = json.loads(raw) if isinstance(raw, str) else raw
    except (TypeError, ValueError):
        out["scene"] = {}
    return out


def save_wm_scene(
    name: str,
    scene: Any,
    *,
    kind: str = "custom",
    note: str | None = None,
    scene_id: int | None = None,
) -> dict[str, Any]:
    """Insert (or overwrite when scene_id given) a scene archive row."""
    clean_name = str(name or "").strip()
    if not clean_name:
        raise ValueError("场景名称不能为空")
    clean_kind = str(kind or "custom").strip()
    if clean_kind not in _WM_SCENE_KINDS:
        clean_kind = "custom"
    payload = json.dumps(scene if isinstance(scene, (dict, list)) else {}, ensure_ascii=False)
    boxes = []
    if isinstance(scene, dict):
        raw_boxes = scene.get("boxes")
        if isinstance(raw_boxes, list):
            boxes = raw_boxes
    with write_connection() as conn:
        if scene_id:
            cur = conn.execute(
                "UPDATE ext_fs_wm_scenes SET name = ?, kind = ?, scene_json = ?, "
                "box_count = ?, note = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (clean_name, clean_kind, payload, len(boxes), note, int(scene_id)),
            )
            if cur.rowcount <= 0:
                raise ValueError(f"场景存档不存在: {scene_id}")
            out_id = int(scene_id)
        else:
            cur = conn.execute(
                "INSERT INTO ext_fs_wm_scenes (name, kind, scene_json, box_count, note) "
                "VALUES (?, ?, ?, ?, ?)",
                (clean_name, clean_kind, payload, len(boxes), note),
            )
            out_id = _require_lastrowid(cur)
    return {"id": out_id, "name": clean_name, "kind": clean_kind, "box_count": len(boxes)}


def delete_wm_scene(scene_id: int) -> bool:
    with write_connection() as conn:
        cur = conn.execute(
            "DELETE FROM ext_fs_wm_scenes WHERE id = ?", (int(scene_id),)
        )
        return cur.rowcount > 0
