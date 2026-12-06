"""视觉素材图鉴 — AI-native 素材库 action 工具。

人与管理页、Agent 会话共用同一执行器（POST /mcp-tools/execute）。
所有返回均为 {ok, summary, data} 形态，经 normalize_action_result 归一。
"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path
from typing import Any

_PLUGIN_DIR = Path(__file__).resolve().parent
if str(_PLUGIN_DIR) not in sys.path:
    sys.path.insert(0, str(_PLUGIN_DIR))

from extensions.paths import plugin_uploads_dir  # noqa: E402
from storage import (  # noqa: E402
    CARDS_TABLE,
    FILES_TABLE,
    MIXES_TABLE,
    db_path,
    upsert_row,
    write_connection,
)

PLUGIN = "visual_library"
CATEGORIES = ["视频类型", "风格", "运镜", "光照", "动效", "转场", "配色", "构图", "字体", "节奏", "其他"]
# 三库（对应原视频方法论）：风格库=图片/AIGC 画风；动效库=HTML 动效；白模库=白模动作骨架
LIBRARIES = ["风格库", "动效库", "白模库"]
LIBRARY_BY_CATEGORY = {
    "视频类型": "风格库",
    "风格": "风格库", "运镜": "风格库", "光照": "风格库", "配色": "风格库",
    "构图": "风格库", "字体": "风格库",
    "动效": "动效库", "转场": "动效库", "节奏": "动效库",
    "其他": "风格库",
}
_CARD_FIELDS = [
    "name", "name_en", "library", "category", "tags", "description",
    "prompt_snippet", "media_path", "preview_html", "source",
]


def _ok(summary: str, data: Any = None) -> dict:
    return {"ok": True, "status": "completed", "summary": summary, "data": data or {}}


def _err(message: str, code: str = "bad_request") -> dict:
    return {"ok": False, "status": "failed", "summary": message,
            "error": {"code": code, "message": message}}


def _rows(sql: str, params: list | None = None) -> list[dict]:
    import sqlite3
    conn = sqlite3.connect(str(db_path()), timeout=10.0)
    conn.row_factory = sqlite3.Row
    try:
        from storage import ensure_schema
        ensure_schema(conn)
        cur = conn.execute(sql, params or [])
        return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()


def _norm_tags(tags: Any) -> str:
    if isinstance(tags, (list, tuple)):
        return ",".join(str(t).strip() for t in tags if str(t).strip())
    return str(tags or "").strip().strip(",")


def _copy_media(src: str) -> str:
    """把本机参考图/视频复制进插件 uploads/，返回同源可预览 URL。"""
    p = Path(str(src)).expanduser()
    if not p.is_file():
        raise FileNotFoundError(f"参考文件不存在: {src}")
    uploads = plugin_uploads_dir(PLUGIN)
    dest = uploads / p.name
    if dest.exists() and dest.stat().st_size != p.stat().st_size:
        dest = uploads / f"{p.stem}_{int(p.stat().st_mtime)}{p.suffix}"
    if not dest.exists():
        shutil.copy2(str(p), str(dest))
    return f"/agent/extensions/{PLUGIN}/files/uploads/{dest.name}"


# ---------- 关联文件（复制入插件，不依赖 PC 原路径） ----------

_MAX_FILE_MB = 200
_MAX_FILES_PER_CALL = 200


def _iter_source_files(raw: Any) -> list[Path]:
    """展开单文件/多文件/文件夹为文件列表（文件夹递归，跳过隐藏项）。"""
    items = raw if isinstance(raw, (list, tuple)) else [raw]
    out: list[Path] = []
    for it in items:
        p = Path(str(it).strip().strip('"')).expanduser()
        if p.is_dir():
            for f in sorted(p.rglob("*")):
                if f.is_file() and not any(part.startswith(".") for part in f.relative_to(p).parts):
                    out.append(f)
        elif p.is_file():
            out.append(p)
        else:
            raise FileNotFoundError(f"路径不存在: {it}")
    return out


def add_files(card_id: int, paths: Any) -> dict:
    """给素材卡关联文件：paths 可为单个路径、路径数组或文件夹（递归）。
    文件一律复制进插件 uploads/，PC 原路径被清理也不影响。"""
    rows = _rows(f"SELECT id, name FROM {CARDS_TABLE} WHERE id = ?", [int(card_id)])
    if not rows:
        return _err(f"素材卡不存在: id={card_id}", "not_found")
    # 已在插件内的同源 URL（管理页上传所得）直接登记，无需再复制
    items = paths if isinstance(paths, (list, tuple)) else [paths]
    url_items = [str(u).strip() for u in items
                 if str(u).strip().startswith(f"/agent/extensions/{PLUGIN}/files/uploads/")]
    local_items = [u for u in items if str(u).strip() not in url_items]
    try:
        files = _iter_source_files(local_items) if local_items else []
    except FileNotFoundError as exc:
        return _err(str(exc), "not_found")
    if not files and not url_items:
        return _err("没有找到可入库的文件（文件夹为空？）")
    if len(files) > _MAX_FILES_PER_CALL:
        return _err(f"单次最多 {_MAX_FILES_PER_CALL} 个文件，本次 {len(files)} 个，请分批")
    uploads = plugin_uploads_dir(PLUGIN)
    added, skipped = [], []
    with write_connection() as conn:
        for url in url_items:
            fname = url.rsplit("/", 1)[-1]
            p = uploads / fname
            if not p.is_file():
                skipped.append({"name": fname, "reason": "插件内文件不存在"})
                continue
            dup = conn.execute(
                f"SELECT id FROM {FILES_TABLE} WHERE card_id = ? AND url = ?",
                [int(card_id), url],
            ).fetchone()
            if dup:
                skipped.append({"name": fname, "reason": "已关联（同文件）"})
                continue
            size = p.stat().st_size
            conn.execute(
                f"INSERT INTO {FILES_TABLE} (card_id, name, url, size, source) VALUES (?, ?, ?, ?, ?)",
                [int(card_id), fname, url, size, "管理页上传"],
            )
            added.append({"name": fname, "url": url, "size": size})
        for f in files:
            size = f.stat().st_size
            if size > _MAX_FILE_MB * 1024 * 1024:
                skipped.append({"name": f.name, "reason": f"超过 {_MAX_FILE_MB}MB"})
                continue
            dest = uploads / f"att_{int(card_id)}_{f.name}"
            if dest.exists() and dest.stat().st_size != size:
                dest = uploads / f"att_{int(card_id)}_{f.stem}_{int(f.stat().st_mtime)}{f.suffix}"
            if not dest.exists():
                shutil.copy2(str(f), str(dest))
            url = f"/agent/extensions/{PLUGIN}/files/uploads/{dest.name}"
            dup = conn.execute(
                f"SELECT id FROM {FILES_TABLE} WHERE card_id = ? AND url = ?",
                [int(card_id), url],
            ).fetchone()
            if dup:
                skipped.append({"name": f.name, "reason": "已关联（同文件）"})
                continue
            conn.execute(
                f"INSERT INTO {FILES_TABLE} (card_id, name, url, size, source) VALUES (?, ?, ?, ?, ?)",
                [int(card_id), f.name, url, size, str(f)],
            )
            added.append({"name": f.name, "url": url, "size": size})
    return _ok(f"已关联 {len(added)} 个文件到「{rows[0]['name']}」"
               + (f"，跳过 {len(skipped)} 个" if skipped else ""),
               {"added": added, "skipped": skipped, "card_id": int(card_id)})


def list_files(card_id: int) -> dict:
    rows = _rows(
        f"SELECT * FROM {FILES_TABLE} WHERE card_id = ? ORDER BY id", [int(card_id)])
    return _ok(f"共 {len(rows)} 个关联文件", {"rows": rows, "row_count": len(rows)})


def delete_file(file_id: int) -> dict:
    """解除关联并删除插件内副本（不影响 PC 原文件）。"""
    rows = _rows(f"SELECT * FROM {FILES_TABLE} WHERE id = ?", [int(file_id)])
    if not rows:
        return _err(f"关联文件不存在: id={file_id}", "not_found")
    row = rows[0]
    with write_connection() as conn:
        conn.execute(f"DELETE FROM {FILES_TABLE} WHERE id = ?", [int(file_id)])
    try:
        fname = row["url"].rsplit("/", 1)[-1]
        p = plugin_uploads_dir(PLUGIN) / fname
        # 仅删除 att_ 前缀的附件副本，且确认没有其他卡引用同一 URL
        if fname.startswith("att_") and p.is_file():
            refs = _rows(f"SELECT id FROM {FILES_TABLE} WHERE url = ?", [row["url"]])
            if not refs:
                p.unlink()
    except OSError:
        pass
    return _ok(f"已移除关联文件「{row['name']}」", {"file_id": int(file_id)})


# ---------- 查询 ----------

def search_cards(query: str = "", category: str = "", library: str = "", limit: int = 50) -> dict:
    """按关键词（中英文均可）、库（风格库/动效库/白模库）与维度分类检索素材卡。"""
    limit = max(1, min(int(limit or 50), 500))
    where, params = [], []
    q = str(query or "").strip()
    if q:
        like = f"%{q}%"
        where.append("(name LIKE ? OR name_en LIKE ? OR tags LIKE ? OR description LIKE ? OR prompt_snippet LIKE ?)")
        params += [like] * 5
    if library:
        where.append("library = ?")
        params.append(str(library).strip())
    if category:
        where.append("category = ?")
        params.append(str(category).strip())
    sql = (f"SELECT *, (SELECT COUNT(*) FROM {FILES_TABLE} f WHERE f.card_id = {CARDS_TABLE}.id) AS file_count "
           f"FROM {CARDS_TABLE}")
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY updated_at DESC LIMIT ?"
    params.append(limit)
    rows = _rows(sql, params)
    return _ok(f"检索到 {len(rows)} 张素材卡" + (f"（关键词：{q}）" if q else ""),
               {"rows": rows, "row_count": len(rows), "categories": CATEGORIES,
                "libraries": LIBRARIES})


def get_card(card_id: int = 0) -> dict:
    if not card_id:
        return _ok("未指定 card_id；请先用 search_cards 查到目标卡的 id", {"card": None})
    rows = _rows(f"SELECT * FROM {CARDS_TABLE} WHERE id = ?", [int(card_id)])
    if not rows:
        return _err(f"素材卡不存在: id={card_id}", "not_found")
    return _ok(f"素材卡「{rows[0]['name']}」", {"card": rows[0]})


def library_stats() -> dict:
    cats = _rows(f"SELECT category, COUNT(*) AS n FROM {CARDS_TABLE} GROUP BY category ORDER BY n DESC")
    libs = _rows(f"SELECT library, COUNT(*) AS n FROM {CARDS_TABLE} GROUP BY library ORDER BY n DESC")
    total = sum(c["n"] for c in cats)
    mixes = _rows(f"SELECT COUNT(*) AS n FROM {MIXES_TABLE}")
    return _ok(f"素材库共 {total} 张卡、{mixes[0]['n']} 个混搭方案",
               {"total_cards": total, "by_category": cats, "by_library": libs,
                "total_mixes": mixes[0]["n"],
                "categories": CATEGORIES, "libraries": LIBRARIES})


# ---------- 增删改 ----------

def add_card(name: str, name_en: str = "", category: str = "风格",
             tags: Any = "", description: str = "", prompt_snippet: str = "",
             media_path: str = "", source: str = "", library: str = "",
             preview_html: str = "") -> dict:
    """新增素材卡。library ∈ 风格库/动效库/白模库（缺省按维度推断）；
    media_path 可为本机图片/视频绝对路径（自动复制入库）或同源 URL；
    preview_html 可为本机 HTML 动效文件绝对路径（自动复制，动效库卡片内嵌播放）。"""
    name = str(name or "").strip()
    if not name:
        return _err("name 不能为空")
    category = str(category or "风格").strip()
    if category not in CATEGORIES:
        category = "其他"
    library = str(library or "").strip()
    if library not in LIBRARIES:
        library = LIBRARY_BY_CATEGORY.get(category, "风格库")
    media_url = str(media_path or "").strip()
    if media_url and not media_url.startswith("/agent/"):
        try:
            media_url = _copy_media(media_url)
        except Exception as exc:
            return _err(f"参考媒体复制失败: {exc}", "media_error")
    preview_url = str(preview_html or "").strip()
    if preview_url and not preview_url.startswith("/agent/"):
        try:
            preview_url = _copy_media(preview_url)
        except Exception as exc:
            return _err(f"HTML 动效预览复制失败: {exc}", "media_error")
    values = {
        "name": name, "name_en": str(name_en or "").strip(), "library": library,
        "category": category,
        "tags": _norm_tags(tags), "description": str(description or "").strip(),
        "prompt_snippet": str(prompt_snippet or "").strip(),
        "media_path": media_url, "preview_html": preview_url,
        "source": str(source or "").strip(),
    }
    upsert_row(CARDS_TABLE, values, unique_keys=["category", "name"])
    rows = _rows(f"SELECT * FROM {CARDS_TABLE} WHERE category = ? AND name = ?", [category, name])
    return _ok(f"已收录素材卡「{name}」（{library}·{category}）", {"card": rows[0] if rows else values})


def batch_add_cards(cards: Any) -> dict:
    """批量收录。cards 为 JSON 数组或数组，元素字段同 add_card。"""
    if isinstance(cards, str):
        try:
            cards = json.loads(cards)
        except json.JSONDecodeError:
            return _err("cards 不是合法 JSON 数组")
    if not isinstance(cards, list) or not cards:
        return _err("cards 需为非空数组")
    added, failed = [], []
    for item in cards[:100]:
        if not isinstance(item, dict):
            failed.append({"item": str(item)[:60], "reason": "非对象"})
            continue
        res = add_card(**{k: item.get(k, "") for k in _CARD_FIELDS if k in item or k == "name"})
        if res.get("ok"):
            added.append(item.get("name", ""))
        else:
            failed.append({"item": item.get("name", ""), "reason": res.get("summary", "")})
    return _ok(f"批量收录完成：成功 {len(added)}，失败 {len(failed)}",
               {"added": added, "failed": failed})


def update_card(card_id: int, **fields: Any) -> dict:
    """按 id 更新素材卡任意字段（name/name_en/category/tags/description/prompt_snippet/media_path/source）。"""
    rows = _rows(f"SELECT * FROM {CARDS_TABLE} WHERE id = ?", [int(card_id)])
    if not rows:
        return _err(f"素材卡不存在: id={card_id}", "not_found")
    card = dict(rows[0])
    changed = []
    for k, v in fields.items():
        if k not in _CARD_FIELDS or v is None:
            continue
        if k == "tags":
            v = _norm_tags(v)
        if k == "category" and str(v).strip() not in CATEGORIES:
            v = "其他"
        if k == "library" and str(v).strip() not in LIBRARIES:
            v = LIBRARY_BY_CATEGORY.get(str(card.get("category", "")), "风格库")
        if k in ("media_path", "preview_html") and str(v).strip() and not str(v).startswith("/agent/"):
            try:
                v = _copy_media(str(v))
            except Exception as exc:
                return _err(f"参考媒体复制失败: {exc}", "media_error")
        card[k] = str(v).strip()
        changed.append(k)
    if not changed:
        return _err("没有可更新的字段")
    with write_connection() as conn:
        sets = ", ".join(f"{k} = ?" for k in changed)
        conn.execute(
            f"UPDATE {CARDS_TABLE} SET {sets}, updated_at = datetime('now','localtime') WHERE id = ?",
            [card[k] for k in changed] + [int(card_id)],
        )
    fresh = _rows(f"SELECT * FROM {CARDS_TABLE} WHERE id = ?", [int(card_id)])
    return _ok(f"已更新「{card['name']}」：{', '.join(changed)}", {"card": fresh[0] if fresh else card})


def delete_card(card_id: int) -> dict:
    rows = _rows(f"SELECT name FROM {CARDS_TABLE} WHERE id = ?", [int(card_id)])
    if not rows:
        return _err(f"素材卡不存在: id={card_id}", "not_found")
    with write_connection() as conn:
        conn.execute(f"DELETE FROM {CARDS_TABLE} WHERE id = ?", [int(card_id)])
    return _ok(f"已删除素材卡「{rows[0]['name']}」", {"deleted_id": int(card_id)})


# ---------- 混搭裂变 ----------

def compose_mix(card_ids: Any, goal: str = "") -> dict:
    """挑选 3-5 张素材卡，组装「混搭裂变」创作上下文（brief）。

    返回的 brief 供 Agent 结合用户创作需求生成新风格方案 / 完整视频提示词。
    """
    if isinstance(card_ids, str):
        try:
            card_ids = json.loads(card_ids)
        except json.JSONDecodeError:
            card_ids = [s.strip() for s in card_ids.split(",") if s.strip()]
    ids = []
    for c in card_ids or []:
        try:
            ids.append(int(c))
        except (TypeError, ValueError):
            rows = _rows(f"SELECT id FROM {CARDS_TABLE} WHERE name = ? OR name_en = ?", [str(c), str(c)])
            ids += [r["id"] for r in rows]
    ids = list(dict.fromkeys(ids))
    if len(ids) < 2:
        return _err("混搭至少需要 2 张素材卡（推荐 3-5 张）")
    cards = []
    for i in ids[:8]:
        rows = _rows(f"SELECT * FROM {CARDS_TABLE} WHERE id = ?", [i])
        cards += rows
    if len(cards) < 2:
        return _err("有效素材卡不足 2 张，请检查 id/名称", "not_found")
    lines = ["# 视觉素材混搭创作上下文", ""]
    if goal:
        lines += [f"创作目标：{goal}", ""]
    lines.append(f"从个人素材图鉴挑选了 {len(cards)} 张参考卡，请融合它们的视觉语言，裂变出新的风格方案：")
    for i, c in enumerate(cards, 1):
        lines.append(f"\n## {i}. {c['name']}" + (f" / {c['name_en']}" if c["name_en"] else "") + f"（{c['category']}）")
        if c["tags"]:
            lines.append(f"标签：{c['tags']}")
        if c["description"]:
            lines.append(f"要点：{c['description']}")
        if c["prompt_snippet"]:
            lines.append(f"可复用提示词片段：{c['prompt_snippet']}")
    lines += ["", "## 要求",
              "1. 两两混搭或整体融合，给出 2-3 个新风格方案（命名 + 视觉描述 + 适用场景）。",
              "2. 每个方案输出一段可直接用于 AI 视频/图像生成的完整提示词（保留各卡提示词片段中的关键技法词）。",
              "3. 说明运镜、光照、动效如何配合；如与创作目标冲突，指出取舍。"]
    brief = "\n".join(lines)
    return _ok(f"已组装 {len(cards)} 张卡的混搭创作上下文",
               {"cards": cards, "brief": brief, "card_ids": [c["id"] for c in cards]})


def save_mix(title: str, card_ids: Any, brief: str = "", result_prompt: str = "") -> dict:
    """把混搭方案（含 AI 生成的最终提示词）存档，沉淀为新素材。"""
    title = str(title or "").strip()
    if not title:
        return _err("title 不能为空")
    if isinstance(card_ids, (list, tuple)):
        card_ids = json.dumps(list(card_ids), ensure_ascii=False)
    upsert_row(MIXES_TABLE, {
        "title": title, "card_ids": str(card_ids or "[]"),
        "brief": str(brief or ""), "result_prompt": str(result_prompt or ""),
    })
    rows = _rows(f"SELECT * FROM {MIXES_TABLE} WHERE title = ? ORDER BY id DESC LIMIT 1", [title])
    return _ok(f"混搭方案「{title}」已存档", {"mix": rows[0] if rows else {}})


def list_mixes(limit: int = 20) -> dict:
    limit = max(1, min(int(limit or 20), 100))
    rows = _rows(f"SELECT * FROM {MIXES_TABLE} ORDER BY id DESC LIMIT ?", [limit])
    return _ok(f"共 {len(rows)} 个混搭方案", {"rows": rows, "row_count": len(rows)})


ACTIONS = {
    "search_cards": search_cards,
    "get_card": get_card,
    "library_stats": library_stats,
    "add_card": add_card,
    "batch_add_cards": batch_add_cards,
    "update_card": update_card,
    "delete_card": delete_card,
    "compose_mix": compose_mix,
    "save_mix": save_mix,
    "list_mixes": list_mixes,
    "add_files": add_files,
    "list_files": list_files,
    "delete_file": delete_file,
}
