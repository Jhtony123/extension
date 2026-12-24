"""talk_studio actions：口播工作台全部业务动作（UI 与 Agent 共用）。

每个 action 返回标准结果协议：{ok, status, summary, data, error}
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
import threading
import time
from pathlib import Path
from typing import Any

import storage as st
import services as sv
import timeline as tl
import illustrate as ill
import local_dh as dh
import happywan as hw
import remotion_edit as remo

PLUGIN = "talk_studio"
AUDIO_EXT = {".wav", ".mp3", ".m4a", ".flac", ".ogg", ".aac"}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}


def _ok(summary: str, data: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"ok": True, "status": "completed", "summary": summary, "data": data or {}, "error": None}


def _err(message: str, code: str = "error") -> dict[str, Any]:
    return {"ok": False, "status": "failed", "summary": message, "data": {}, "error": {"code": code, "message": message}}


def _int(v: Any, default: int = 0) -> int:
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return default


def _float(v: Any, default: float = 0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _media_url(kind: str, name: str) -> str:
    if not name:
        return ""
    return f"/agent/extensions/{PLUGIN}/files/{kind}/{name}"


def strip_markers(text: str) -> str:
    """去掉【笑】【停顿】等语气标记，用于字数统计/标题生成。"""
    return re.sub(r"【[^】]{0,12}】", "", text or "")


def _est_duration(text: str) -> float:
    """按中文口播约 4.2 字/秒估算时长。"""
    n = len(re.sub(r"\s+", "", strip_markers(text)))
    return round(n / 4.2, 1) if n else 0.0


def _project_view(row: dict[str, Any]) -> dict[str, Any]:
    out = dict(row)
    out["audio_url"] = _media_url("downloads", row.get("audio_file") or "")
    out["video_url"] = _media_url("downloads", row.get("video_file") or "")
    out["edit_url"] = _media_url("downloads", row.get("edit_file") or "")
    out["subtitle_url"] = _media_url("downloads", row.get("subtitle_file") or "")
    text = (row.get("copy_text") or "").strip() or (row.get("source_text") or "").strip()
    chars = len(re.sub(r"\s+", "", strip_markers(text)))
    est = _est_duration(text)
    out["copy_chars"] = chars
    out["est_duration"] = est
    # 本机实测 RunningHub 数字人约 0.055 元/秒
    out["est_cost"] = round(est * 0.055, 2) if est else 0.0
    return out


# ------------------------------------------------------------------ 项目素材 / 成片版本

MATERIAL_KINDS = {"image", "video", "audio", "other"}
OUTPUT_KINDS = {"avatar", "edit", "jianying", "upload"}


def _ext_kind(name: str) -> str:
    ext = Path(name).suffix.lower()
    if ext in IMAGE_EXT:
        return "image"
    if ext in {".mp4", ".mov", ".mkv", ".webm", ".flv", ".avi", ".m4v", ".ts"}:
        return "video"
    if ext in AUDIO_EXT:
        return "audio"
    return "other"


def _material_view(row: dict[str, Any]) -> dict[str, Any]:
    out = dict(row)
    out["url"] = _media_url("uploads", row.get("file_name") or "")
    return out


def _output_view(row: dict[str, Any]) -> dict[str, Any]:
    out = dict(row)
    out["url"] = _media_url("downloads", row.get("file_name") or "")
    out["is_final"] = bool(row.get("is_final"))
    return out


def _materials_for(c: Any, pid: int) -> list[dict[str, Any]]:
    rs = st.rows(c, "SELECT * FROM ext_talk_studio_materials WHERE project_id = ? ORDER BY id DESC", (pid,))
    return [_material_view(r) for r in rs]


def _outputs_for(c: Any, pid: int) -> list[dict[str, Any]]:
    rs = st.rows(c, "SELECT * FROM ext_talk_studio_outputs WHERE project_id = ? ORDER BY id DESC", (pid,))
    return [_output_view(r) for r in rs]


def _project_full(c: Any, row: dict[str, Any]) -> dict[str, Any]:
    """项目 + 素材 + 成片版本（供 get_project / 各 action 返回）。"""
    out = _project_view(row)
    if not row.get("id"):
        out["materials"], out["outputs"], out["final_output"], out["final_url"], out["final_label"] = [], [], None, "", ""
        return out
    out["materials"] = _materials_for(c, int(row["id"]))
    out["outputs"] = _outputs_for(c, int(row["id"]))
    fo = next((o for o in out["outputs"] if o.get("is_final")), None) or (out["outputs"][0] if out["outputs"] else None)
    out["final_output"] = fo
    out["final_url"] = fo["url"] if fo else ""
    out["final_label"] = fo["label"] if fo else ""
    return out


def _register_output(
    c: Any,
    pid: int,
    *,
    kind: str = "avatar",
    label: str = "",
    file_name: str = "",
    source: str = "",
    duration: float = 0.0,
    width: int = 0,
    height: int = 0,
    meta: dict[str, Any] | None = None,
    set_final: bool = True,
    overwrite: bool = False,
) -> int:
    """登记一个成片版本；set_final=True 时设为当前最终成品。

    overwrite=True：覆盖式产物（剪辑成片 edit_p{pid}.mp4 / 自动剪辑 auto_p{pid}.mp4）——
    同项目同 kind 同 label 的旧版本记录直接原地更新（文件被覆盖了，不能再留两条指向同一文件），
    不会让「成片版本」列表越堆越多。数字人原片（带时间戳的 video_p…）仍走 insert，保留多版本。
    """
    if set_final:
        c.execute("UPDATE ext_talk_studio_outputs SET is_final = 0 WHERE project_id = ?", (pid,))
    if overwrite:
        ex = st.one(
            c,
            "SELECT id FROM ext_talk_studio_outputs WHERE project_id = ? AND kind = ? AND label = ? ORDER BY id LIMIT 1",
            (pid, kind, label),
        )
        if ex:
            oid = int(ex["id"])
            c.execute(
                "UPDATE ext_talk_studio_outputs SET file_name = ?, source = ?, duration = ?, width = ?, height = ?, "
                "is_final = ?, meta_json = ?, created_at = ? WHERE id = ?",
                (file_name, source, float(duration or 0), int(width or 0), int(height or 0),
                 1 if set_final else 0, st.dumps(meta or {}), st.now(), oid),
            )
            return oid
    cur = c.execute(
        "INSERT INTO ext_talk_studio_outputs(project_id, kind, label, file_name, source, duration, width, height, is_final, meta_json, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (pid, kind, label, file_name, source, float(duration or 0), int(width or 0), int(height or 0),
         1 if set_final else 0, st.dumps(meta or {}), st.now()),
    )
    return int(cur.lastrowid)


def _probe_video(path: Path) -> dict[str, Any]:
    try:
        meta = sv.video_meta(path)
        return {"duration": float(meta.get("duration") or 0), "width": int(meta.get("width") or 0), "height": int(meta.get("height") or 0)}
    except Exception:  # noqa: BLE001
        return {"duration": 0.0, "width": 0, "height": 0}


def _output_brief(o: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": o.get("id"), "kind": o.get("kind"), "label": o.get("label"),
        "is_final": bool(o.get("is_final")), "url": o.get("url"), "duration": o.get("duration"),
    }


# ------------------------------------------------------------------ 环境检查

def check_env(**_kw: Any) -> dict[str, Any]:
    st.ensure_seed()
    settings = st.get_settings()
    acct = sv.rh_account()
    data = {
        "dashscope_key": bool(sv.dashscope_key()),
        "deepseek_key": bool(sv.deepseek_key()),
        "rh_key": bool(sv.rh_key()),
        "rh_ok": bool(acct.get("ok")),
        "rh_balance": acct.get("balance", ""),
        "rh_message": acct.get("message", ""),
        "rh_app_id": str(settings.get("rh_app_id") or sv.DEFAULT_RH_APP_ID),
        "tts_model": settings.get("tts_model", "cosyvoice-v3.5-plus"),
    }
    issues = []
    if not data["dashscope_key"]:
        issues.append("缺少百炼 Key")
    if not data["deepseek_key"]:
        issues.append("缺少大模型 Key")
    if not data["rh_ok"]:
        issues.append("RunningHub 不可用：" + str(data["rh_message"] or "未知"))
    summary = "依赖全部就绪" if not issues else "；".join(issues)
    return _ok(summary, data)

# ------------------------------------------------------------------ 项目 CRUD

def list_projects(limit: Any = 30, **_kw: Any) -> dict[str, Any]:
    st.ensure_seed()
    lim = max(1, min(_int(limit, 30) or 30, 200))
    with st.conn() as c:
        items = st.rows(
            c,
            "SELECT * FROM ext_talk_studio_projects ORDER BY updated_at DESC, id DESC LIMIT ?",
            (lim,),
        )
        mats: dict[int, int] = {}
        outs: dict[int, list[dict[str, Any]]] = {}
        if items:
            for r in st.rows(c, "SELECT project_id, COUNT(*) AS n FROM ext_talk_studio_materials GROUP BY project_id"):
                mats[int(r["project_id"])] = int(r["n"])
            for r in st.rows(
                c,
                "SELECT id, project_id, kind, label, file_name, source, duration, width, height, is_final, created_at "
                "FROM ext_talk_studio_outputs ORDER BY id DESC",
            ):
                outs.setdefault(int(r["project_id"]), []).append(_output_view(r))
    views = []
    for row in items:
        v = _project_view(row)
        pid = int(row["id"])
        ol = outs.get(pid, [])
        fo = next((o for o in ol if o.get("is_final")), None) or (ol[0] if ol else None)
        v["materials_count"] = mats.get(pid, 0)
        v["outputs_count"] = len(ol)
        v["final_output"] = fo
        v["final_url"] = fo["url"] if fo else ""
        v["final_label"] = fo["label"] if fo else ""
        views.append(v)
    return _ok(f"\u5171 {len(items)} \u4e2a\u9879\u76ee", {"items": views})


def get_project(id: Any = None, **_kw: Any) -> dict[str, Any]:
    pid = _int(id)
    if not pid:
        return _ok("\u672a\u6307\u5b9a\u9879\u76ee", {"project": None})
    with st.conn() as c:
        row = st.one(c, "SELECT * FROM ext_talk_studio_projects WHERE id = ?", (pid,))
        if not row:
            return _err(f"\u9879\u76ee\u4e0d\u5b58\u5728\uff1a{pid}", "not_found")
        full = _project_full(c, row)
    return _ok("ok", {"project": full})


def create_project(source_text: Any = "", title: Any = "", materials: Any = None, **_kw: Any) -> dict[str, Any]:
    st.ensure_seed()
    text = str(source_text or "").strip()
    ttl = str(title or "").strip() or (text[:18] if text else "\u672a\u547d\u540d\u53e3\u64ad")
    with st.conn() as c:
        vrow = st.one(c, "SELECT voice_id FROM ext_talk_studio_voices WHERE is_default = 1 LIMIT 1")
        arow = st.one(c, "SELECT id FROM ext_talk_studio_avatars WHERE is_default = 1 LIMIT 1")
        cur = c.execute(
            "INSERT INTO ext_talk_studio_projects(title, source_text, voice_id, avatar_id) VALUES (?, ?, ?, ?)",
            (ttl, text, (vrow or {}).get("voice_id", ""), (arow or {}).get("id")),
        )
        pid = int(cur.lastrowid)
        mat_items: list[tuple[str, str]] = []
        if isinstance(materials, (list, tuple)):
            for x in materials:
                if isinstance(x, dict):
                    fn0 = str(x.get("file") or x.get("file_name") or "").strip()
                    nm0 = str(x.get("name") or "").strip()
                    if fn0:
                        mat_items.append((fn0, nm0))
                elif str(x).strip():
                    mat_items.append((str(x).strip(), ""))
        elif isinstance(materials, str) and materials.strip():
            for x in re.split(r"[\n,;\uff0c\uff1b]+", materials):
                if x.strip():
                    mat_items.append((x.strip(), ""))
        up_dir = st.uploads_dir()
        for fn, nm in mat_items:
            fp = up_dir / Path(fn).name
            if fp.is_file():
                c.execute(
                    "INSERT INTO ext_talk_studio_materials(project_id, kind, name, file_name, size, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                    (pid, _ext_kind(fp.name), nm or fp.name, fp.name, fp.stat().st_size, st.now()),
                )
        row = st.one(c, "SELECT * FROM ext_talk_studio_projects WHERE id = ?", (pid,))
        full = _project_full(c, row or {})
    return _ok(f"\u5df2\u65b0\u5efa\u9879\u76ee #{pid}", {"id": pid, "project": full})


def delete_project(id: Any = None, **_kw: Any) -> dict[str, Any]:
    pid = _int(id)
    if not pid:
        return _err("\u7f3a\u5c11\u9879\u76ee id")
    with st.conn() as c:
        c.execute("DELETE FROM ext_talk_studio_projects WHERE id = ?", (pid,))
        c.execute("DELETE FROM ext_talk_studio_tasks WHERE project_id = ?", (pid,))
        c.execute("DELETE FROM ext_talk_studio_materials WHERE project_id = ?", (pid,))
        c.execute("DELETE FROM ext_talk_studio_outputs WHERE project_id = ?", (pid,))
    return _ok(f"\u5df2\u5220\u9664\u9879\u76ee #{pid}", {"id": pid})


def _get_row(pid: int) -> dict[str, Any] | None:
    with st.conn() as c:
        return st.one(c, "SELECT * FROM ext_talk_studio_projects WHERE id = ?", (pid,))


# ------------------------------------------------------------------ \u9879\u76ee\u7d20\u6750\uff08\u56fe\u7247/\u89c6\u9891/\u97f3\u9891\uff09

def list_materials(id: Any = None, **_kw: Any) -> dict[str, Any]:
    pid = _int(id)
    if not pid:
        return _err("\u7f3a\u5c11\u9879\u76ee id")
    with st.conn() as c:
        items = _materials_for(c, pid)
    return _ok(f"\u5171 {len(items)} \u4e2a\u7d20\u6750", {"items": items})


def add_material(id: Any = None, file: Any = "", kind: Any = "", name: Any = "", **_kw: Any) -> dict[str, Any]:
    """\u628a\u4e00\u4e2a\u5df2\u4e0a\u4f20\u5230 uploads \u76ee\u5f55\u7684\u6587\u4ef6\u767b\u8bb0\u4e3a\u9879\u76ee\u7d20\u6750\u3002"""
    pid = _int(id)
    if not pid:
        return _err("\u7f3a\u5c11\u9879\u76ee id")
    fname = Path(str(file or "").strip()).name
    if not fname:
        return _err("\u7f3a\u5c11 file\uff08uploads \u91cc\u7684\u6587\u4ef6\u540d\uff09")
    fp = st.uploads_dir() / fname
    if not fp.is_file():
        return _err(f"\u4e0a\u4f20\u76ee\u5f55\u91cc\u627e\u4e0d\u5230\u6587\u4ef6\uff1a{fname}")
    k = str(kind or "").strip().lower()
    if k not in MATERIAL_KINDS:
        k = _ext_kind(fname)
    ttl = str(name or "").strip() or fname
    with st.conn() as c:
        if not st.one(c, "SELECT id FROM ext_talk_studio_projects WHERE id = ?", (pid,)):
            return _err(f"\u9879\u76ee\u4e0d\u5b58\u5728\uff1a{pid}", "not_found")
        cur = c.execute(
            "INSERT INTO ext_talk_studio_materials(project_id, kind, name, file_name, size, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (pid, k, ttl, fname, fp.stat().st_size, st.now()),
        )
        mid = int(cur.lastrowid)
        c.execute("UPDATE ext_talk_studio_projects SET updated_at = ? WHERE id = ?", (st.now(), pid))
        item = st.one(c, "SELECT * FROM ext_talk_studio_materials WHERE id = ?", (mid,))
    return _ok(f"\u5df2\u6dfb\u52a0\u7d20\u6750\uff1a{ttl}", {"material": _material_view(item or {}), "id": mid})


def delete_material(id: Any = None, material_id: Any = None, **_kw: Any) -> dict[str, Any]:
    mid = _int(material_id)
    if not mid:
        return _err("\u7f3a\u5c11 material_id")
    with st.conn() as c:
        row = st.one(c, "SELECT * FROM ext_talk_studio_materials WHERE id = ?", (mid,))
        if not row:
            return _err(f"\u7d20\u6750\u4e0d\u5b58\u5728\uff1a{mid}", "not_found")
        if id and _int(id) != int(row["project_id"]):
            return _err("\u7d20\u6750\u4e0d\u5c5e\u4e8e\u8be5\u9879\u76ee")
        c.execute("DELETE FROM ext_talk_studio_materials WHERE id = ?", (mid,))
    return _ok("\u7d20\u6750\u5df2\u5220\u9664", {"id": mid})


# ------------------------------------------------------------------ \u6210\u7247\u7248\u672c\uff08\u591a\u7248\u672c + \u9009\u6700\u7ec8\u6210\u54c1\uff09

def list_outputs(id: Any = None, **_kw: Any) -> dict[str, Any]:
    pid = _int(id)
    if not pid:
        return _err("\u7f3a\u5c11\u9879\u76ee id")
    with st.conn() as c:
        items = _outputs_for(c, pid)
    return _ok(f"\u5171 {len(items)} \u4e2a\u6210\u7247\u7248\u672c", {"items": items})


def set_final_output(id: Any = None, output_id: Any = None, **_kw: Any) -> dict[str, Any]:
    pid = _int(id)
    oid = _int(output_id)
    if not pid or not oid:
        return _err("\u7f3a\u5c11 id / output_id")
    with st.conn() as c:
        row = st.one(c, "SELECT * FROM ext_talk_studio_outputs WHERE id = ? AND project_id = ?", (oid, pid))
        if not row:
            return _err(f"\u6210\u7247\u7248\u672c\u4e0d\u5b58\u5728\uff1a{oid}", "not_found")
        c.execute("UPDATE ext_talk_studio_outputs SET is_final = 0 WHERE project_id = ?", (pid,))
        c.execute("UPDATE ext_talk_studio_outputs SET is_final = 1 WHERE id = ?", (oid,))
        c.execute("UPDATE ext_talk_studio_projects SET updated_at = ? WHERE id = ?", (st.now(), pid))
        prow = st.one(c, "SELECT * FROM ext_talk_studio_projects WHERE id = ?", (pid,))
        full = _project_full(c, prow or {})
    return _ok(f"\u5df2\u8bbe\u4e3a\u6700\u7ec8\u6210\u54c1\uff1a{row.get('label') or row.get('file_name')}", {"project": full, "output_id": oid})


def delete_output(id: Any = None, output_id: Any = None, **_kw: Any) -> dict[str, Any]:
    pid = _int(id)
    oid = _int(output_id)
    if not pid or not oid:
        return _err("\u7f3a\u5c11 id / output_id")
    with st.conn() as c:
        row = st.one(c, "SELECT * FROM ext_talk_studio_outputs WHERE id = ? AND project_id = ?", (oid, pid))
        if not row:
            return _err(f"\u6210\u7247\u7248\u672c\u4e0d\u5b58\u5728\uff1a{oid}", "not_found")
        c.execute("DELETE FROM ext_talk_studio_outputs WHERE id = ?", (oid,))
        # \u5220\u6389\u7684\u82e5\u662f\u6700\u7ec8\u7248\uff0c\u81ea\u52a8\u628a\u6700\u65b0\u4e00\u7248\u8bbe\u4e3a\u6700\u7ec8
        c.execute(
            "UPDATE ext_talk_studio_outputs SET is_final = 1 WHERE id = (SELECT id FROM ext_talk_studio_outputs WHERE project_id = ? ORDER BY id DESC LIMIT 1) "
            "AND NOT EXISTS (SELECT 1 FROM ext_talk_studio_outputs WHERE project_id = ? AND is_final = 1)",
            (pid, pid),
        )
        c.execute("UPDATE ext_talk_studio_projects SET updated_at = ? WHERE id = ?", (st.now(), pid))
        prow = st.one(c, "SELECT * FROM ext_talk_studio_projects WHERE id = ?", (pid,))
        full = _project_full(c, prow or {})
    return _ok("\u6210\u7247\u7248\u672c\u5df2\u5220\u9664", {"project": full, "output_id": oid})


def import_output(id: Any = None, path: Any = "", label: Any = "", kind: Any = "", source: Any = "", set_final: Any = True, **_kw: Any) -> dict[str, Any]:
    """\u628a\u5916\u90e8\u6210\u7247\uff08\u526a\u6620\u5bfc\u51fa\u7684 mp4 \u7b49\uff09\u6536\u8fdb\u9879\u76ee\u7684\u6210\u7247\u7248\u672c\u3002

    path \u53ef\u4ee5\u662f\u4efb\u610f\u672c\u5730\u7edd\u5bf9\u8def\u5f84\uff0c\u4e5f\u53ef\u4ee5\u662f downloads \u91cc\u5df2\u6709\u7684\u6587\u4ef6\u540d\u3002
    """
    pid = _int(id)
    if not pid:
        return _err("\u7f3a\u5c11\u9879\u76ee id")
    raw = str(path or "").strip().strip('"')
    if not raw:
        return _err("\u7f3a\u5c11 path\uff08\u526a\u6620\u5bfc\u51fa\u7684\u89c6\u9891\u672c\u5730\u8def\u5f84\uff09")
    src = Path(raw)
    with st.conn() as c:
        if not st.one(c, "SELECT id FROM ext_talk_studio_projects WHERE id = ?", (pid,)):
            return _err(f"\u9879\u76ee\u4e0d\u5b58\u5728\uff1a{pid}", "not_found")
    dl = st.downloads_dir()
    if not src.is_file():
        alt = dl / Path(raw).name
        if alt.is_file():
            src = alt
        elif (st.uploads_dir() / Path(raw).name).is_file():
            src = st.uploads_dir() / Path(raw).name
        else:
            return _err(f"\u627e\u4e0d\u5230\u89c6\u9891\u6587\u4ef6\uff1a{raw}")
    k = str(kind or "").strip().lower()
    if k not in OUTPUT_KINDS:
        k = "jianying"
    srct = str(source or "").strip() or ("jianying" if k == "jianying" else "import")
    lbl = str(label or "").strip() or ("\u526a\u6620\u6210\u7247" if k == "jianying" else ("\u5916\u90e8\u6210\u7247" if k == "upload" else k))
    try:
        same_dir = src.resolve().parent == dl.resolve()
    except Exception:  # noqa: BLE001
        same_dir = False
    if same_dir:
        fname = src.name
    else:
        safe = re.sub(r"[^\w.\-]+", "_", src.stem)[:24] or "clip"
        fname = f"out_p{pid}_{int(time.time())}_{safe}{src.suffix.lower() or '.mp4'}"
        shutil.copyfile(src, dl / fname)
    meta = _probe_video(dl / fname)
    with st.conn() as c:
        oid = _register_output(
            c, pid, kind=k, label=lbl, file_name=fname, source=srct,
            duration=meta["duration"], width=meta["width"], height=meta["height"],
            meta={"src": str(src)}, set_final=bool(_int(set_final, 1)) if not isinstance(set_final, bool) else set_final,
        )
        prow = st.one(c, "SELECT * FROM ext_talk_studio_projects WHERE id = ?", (pid,))
        full = _project_full(c, prow or {})
        st.add_task(c, project_id=pid, step="import_output", status="success",
                    message=f"{lbl}\uff1a{fname}", result_json=st.dumps({"output_id": oid}))
    return _ok(f"\u5df2\u6536\u8fdb\u6210\u7247\u7248\u672c\u300c{lbl}\u300d", {"output_id": oid, "project": full})


# ------------------------------------------------------------------ 成片另存 / 打开目录

def _default_export_dir() -> Path:
    """默认导出目录：设置 export_dir > 桌面 > 用户主目录。"""
    s = st.get_settings()
    d = str(s.get("export_dir") or "").strip()
    if d:
        return Path(os.path.expandvars(os.path.expanduser(d)))
    for cand in (Path.home() / "Desktop", Path.home() / "OneDrive" / "Desktop", Path.home()):
        if cand.is_dir():
            return cand
    return Path.home()


_PICK_DIR_SCRIPT = r"""
import sys
try:
    import tkinter as tk
    from tkinter import filedialog
except Exception as e:
    sys.stderr.write("tkinter unavailable: %s" % e)
    sys.exit(3)
initial = sys.argv[1] if len(sys.argv) > 1 else ""
title = sys.argv[2] if len(sys.argv) > 2 else "选择文件夹"
try:
    root = tk.Tk()
    root.withdraw()
    try:
        root.attributes("-topmost", True)
    except Exception:
        pass
    path = filedialog.askdirectory(title=title, initialdir=initial or None, mustexist=False)
    root.destroy()
    sys.stdout.write(path or "")
except Exception as e:
    sys.stderr.write(str(e))
    sys.exit(4)
"""


def pick_folder(title: Any = "", initial: Any = "", **_kw: Any) -> dict[str, Any]:
    """弹出本机系统「选择文件夹」对话框，返回选中的绝对路径（取消则 path 为空）。"""
    import subprocess as _sp

    st.ensure_seed()
    init = str(initial or "").strip() or str(_default_export_dir())
    if not Path(init).is_dir():
        init = str(Path.home())
    ttl = str(title or "选择文件夹").strip() or "选择文件夹"
    exe = sys.executable
    kwargs: dict[str, Any] = {}
    if sys.platform.startswith("win"):
        # 不弹黑色控制台；窗口置前
        kwargs["creationflags"] = getattr(_sp, "CREATE_NO_WINDOW", 0)
    try:
        r = _sp.run([exe, "-c", _PICK_DIR_SCRIPT, init, ttl], capture_output=True, text=True,
                    encoding="utf-8", errors="replace", timeout=600, **kwargs)
    except Exception as exc:  # noqa: BLE001
        return _err(f"打开文件夹选择框失败：{exc}")
    if r.returncode != 0:
        msg = (r.stderr or r.stdout or "").strip()[-200:]
        return _err(f"打开文件夹选择框失败：{msg}")
    path = (r.stdout or "").strip()
    if not path:
        return _ok("已取消", {"path": "", "cancelled": True})
    return _ok(f"已选择：{path}", {"path": path, "cancelled": False})


def _safe_filename(name: str) -> str:
    s = re.sub(r'[\\/:*?"<>|\r\n]+', "_", str(name or "")).strip(" .")
    return s[:60] or "成片"


def _resolve_output_path(out_row: dict[str, Any] | None, row: dict[str, Any]) -> Path | None:
    """把成片版本记录（或项目当前成片）解析成本地文件路径。"""
    fname = ""
    if out_row:
        fname = str(out_row.get("file_name") or "").strip()
    if not fname:
        fname = str(row.get("edit_file") or "").strip() or str(row.get("video_file") or "").strip()
    if not fname:
        return None
    p = st.downloads_dir() / fname
    return p if p.is_file() else None


def _pick_output(c: Any, pid: int, output_id: Any) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """取成片版本：优先 output_id；否则最终成品；否则项目当前 edit_file/video_file。"""
    oid = _int(output_id)
    row = st.one(c, "SELECT * FROM ext_talk_studio_projects WHERE id = ?", (pid,))
    if not row:
        return None, None
    if oid:
        orow = st.one(c, "SELECT * FROM ext_talk_studio_outputs WHERE id = ? AND project_id = ?", (oid, pid))
        return row, orow
    orow = st.one(c, "SELECT * FROM ext_talk_studio_outputs WHERE project_id = ? AND is_final = 1 ORDER BY id DESC LIMIT 1", (pid,))
    if not orow:
        orow = st.one(c, "SELECT * FROM ext_talk_studio_outputs WHERE project_id = ? ORDER BY id DESC LIMIT 1", (pid,))
    return row, orow


def export_output(id: Any = None, output_id: Any = "", dest: Any = "", filename: Any = "", **_kw: Any) -> dict[str, Any]:
    """另存成片到指定文件夹/文件路径（默认存到设置 export_dir 或桌面），返回保存后的完整路径。

    dest 可以是文件夹（不存在会自动创建），也可以是完整的 .mp4 路径；留空 = 设置 export_dir / 桌面。
    """
    pid = _int(id)
    if not pid:
        return _err("缺少项目 id")
    st.ensure_seed()
    with st.conn() as c:
        row, orow = _pick_output(c, pid, output_id)
    if not row:
        return _err(f"项目不存在：{pid}", "not_found")
    src = _resolve_output_path(orow, row)
    if not src:
        return _err("还没有成片可另存：先生成数字人视频 / 剪辑成片")
    raw = str(dest or "").strip().strip('"')
    dp = Path(os.path.expandvars(os.path.expanduser(raw))) if raw else _default_export_dir()
    looks_file = dp.suffix.lower() in {".mp4", ".mov", ".mkv", ".webm", ".m4v"} and not dp.is_dir()
    try:
        if looks_file:
            target = dp
            target.parent.mkdir(parents=True, exist_ok=True)
        else:
            dp.mkdir(parents=True, exist_ok=True)
            if str(filename or "").strip():
                base = Path(str(filename).strip()).name
            else:
                ttl = _safe_filename(str(row.get("title") or "").strip() or f"项目{pid}")
                lbl = _safe_filename(str((orow or {}).get("label") or "").strip() or "成片")
                stamp = time.strftime("%Y%m%d_%H%M%S")
                base = f"{ttl}_{lbl}_{stamp}{src.suffix.lower() or '.mp4'}"
            target = dp / base
        if target.resolve() != src.resolve():
            shutil.copyfile(src, target)
        try:
            st.put_settings({"export_dir": str(target.parent)})
        except Exception:  # noqa: BLE001
            pass
    except Exception as exc:  # noqa: BLE001
        return _err(f"另存失败：{exc}")
    size_mb = round(target.stat().st_size / 1048576.0, 2) if target.is_file() else 0
    with st.conn() as c:
        st.add_task(c, project_id=pid, step="export_output", status="success",
                    message=f"另存成片 → {target}"[:300], result_json=st.dumps({"path": str(target)}))
    return _ok(f"已另存到：{target}", {"path": str(target), "dir": str(target.parent), "name": target.name, "size_mb": size_mb})


def open_output_dir(id: Any = None, output_id: Any = "", path: Any = "", **_kw: Any) -> dict[str, Any]:
    """在资源管理器中打开成片所在目录（并选中该文件）。path 可传已另存的路径；不传则打开项目当前成片的下载目录。"""
    import subprocess as _sp

    pid = _int(id)
    raw = str(path or "").strip().strip('"')
    target: Path | None = None
    explicit_dir: Path | None = None
    if raw:
        p = Path(os.path.expandvars(os.path.expanduser(raw)))
        if p.is_file():
            target = p
        elif p.is_dir():
            explicit_dir = p
    if target is None and explicit_dir is None and pid:
        st.ensure_seed()
        with st.conn() as c:
            row, orow = _pick_output(c, pid, output_id)
        if row:
            target = _resolve_output_path(orow, row)
    target_dir = explicit_dir or (target.parent if target is not None else st.downloads_dir())
    try:
        if sys.platform.startswith("win"):
            if target is not None and target.is_file():
                _sp.Popen(["explorer", "/select,", str(target)])
            else:
                os.startfile(str(target_dir))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            _sp.Popen(["open", str(target_dir)])
        else:
            _sp.Popen(["xdg-open", str(target_dir)])
    except Exception as exc:  # noqa: BLE001
        return _err(f"打开目录失败：{exc}")
    return _ok(f"已打开目录：{target_dir}", {"dir": str(target_dir), "path": str(target) if target else ""})


def run_pipeline(id: Any = None, style: Any = "", tone: Any = "", markers: Any = None, speech_rate: Any = "", voice_id: Any = "", steps: Any = "rewrite,humanize,titles,tts", model: Any = "", **_kw: Any) -> dict[str, Any]:
    """\u4e00\u952e\u5230\u914d\u97f3\uff1a\u6309 steps \u4f9d\u6b21\u6267\u884c \u6539\u5199\u2192\u6807\u9898\u8bdd\u9898\u2192\u914d\u97f3\uff08\u4e0d\u4f1a\u63d0\u4ea4\u4ed8\u8d39\u7684\u89c6\u9891\u4efb\u52a1\uff09\u3002"""
    pid = _int(id)
    if not pid:
        return _err("\u7f3a\u5c11\u9879\u76ee id")
    if not _get_row(pid):
        return _err(f"\u9879\u76ee\u4e0d\u5b58\u5728\uff1a{pid}", "not_found")
    if isinstance(steps, (list, tuple)):
        want = [str(s).strip().lower() for s in steps if str(s).strip()]
    else:
        want = [s.strip().lower() for s in re.split(r"[,\s]+", str(steps or "")) if s.strip()]
    if not want:
        want = ["rewrite", "humanize", "titles", "tts"]
    done: list[str] = []
    summary: list[str] = []
    for step in want:
        if step in ("rewrite", "copy"):
            out = rewrite_copy(id=pid, style=style, markers=markers)
        elif step in ("humanize", "deai", "human"):
            out = humanize_copy(id=pid)
        elif step in ("titles", "title"):
            out = gen_titles(id=pid)
        elif step in ("tts", "voice"):
            out = tts(id=pid, voice_id=voice_id, speech_rate=speech_rate, tone=tone, model=model)
        elif step == "subtitle":
            out = gen_subtitle(id=pid)
        else:
            continue
        if not out.get("ok"):
            return _err(f"\u6b65\u9aa4 {step} \u5931\u8d25\uff1a{out.get('summary') or ''}")
        done.append(step)
        summary.append(f"{step}\uff1a{out.get('summary') or 'ok'}")
    row = _get_row(pid)
    with st.conn() as c:
        full = _project_full(c, row or {})
    return _ok("\u5df2\u5b8c\u6210\uff1a" + "\uff1b".join(summary), {"steps": done, "project": full})


def update_project(id: Any = None, **_kw: Any) -> dict[str, Any]:
    pid = _int(id)
    if not pid:
        return _err("缺少项目 id")
    allowed = {
        "title", "source_text", "source_url", "copy_text", "title_text", "topics",
        "status", "voice_id", "avatar_id", "audio_file", "audio_duration",
        "video_file", "video_status", "video_task_id", "cover_file",
        "video_prompt_extra", "bgm_material_id",
    }
    with st.conn() as c:
        cur = st.one(c, "SELECT * FROM ext_talk_studio_projects WHERE id = ?", (pid,))
        if not cur:
            return _err(f"项目不存在：{pid}", "not_found")
        sets, args = [], []
        for k, v in _kw.items():
            if k in allowed and v is not None:
                sets.append(f"{k} = ?")
                args.append(v)
        if not sets:
            return _err("没有可更新的字段")
        # 文案变了：下游的配音/成片不再对应，清空等用户重新生成
        invalidated = False
        if "copy_text" in _kw and _kw.get("copy_text") is not None:
            new_copy = str(_kw.get("copy_text") or "").strip()
            old_copy = str(cur.get("copy_text") or "").strip()
            if new_copy and new_copy != old_copy:
                sets += ["audio_file = ''", "audio_duration = 0", "video_file = ''",
                         "video_status = ''", "video_task_id = ''", "subtitle_file = ''",
                         "subtitle_json = ''", "edit_file = ''"]
                invalidated = True
        args.extend([st.now(), pid])
        c.execute(f"UPDATE ext_talk_studio_projects SET {', '.join(sets)}, updated_at = ? WHERE id = ?", tuple(args))
        row = st.one(c, "SELECT * FROM ext_talk_studio_projects WHERE id = ?", (pid,))
    return _ok("已保存" + ("（文案已改，配音/成片已清空，需重新生成）" if invalidated else ""), {"project": _project_view(row or {}), "invalidated": invalidated})


def delete_project(id: Any = None, **_kw: Any) -> dict[str, Any]:
    pid = _int(id)
    if not pid:
        return _err("缺少项目 id")
    with st.conn() as c:
        c.execute("DELETE FROM ext_talk_studio_projects WHERE id = ?", (pid,))
        c.execute("DELETE FROM ext_talk_studio_tasks WHERE project_id = ?", (pid,))
    return _ok(f"已删除项目 #{pid}", {"id": pid})


# ------------------------------------------------------------------ 参考视频 → 文案提取

VIDEO_EXT = {".mp4", ".mov", ".mkv", ".webm", ".flv", ".avi", ".m4v", ".ts"}


def _extract_dir(pid: int) -> Path:
    d = st.plugin_data_root() / "_runtime" / f"p{pid}"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _save_extracted(pid: int, text: str, *, source_url: str, meta: dict[str, Any], t0: float) -> dict[str, Any]:
    with st.conn() as c:
        cur = st.one(c, "SELECT * FROM ext_talk_studio_projects WHERE id = ?", (pid,))
        title = str((cur or {}).get("title") or "").strip()
        desc = str(meta.get("desc") or "").strip()
        if desc and (not title or title == "未命名口播"):
            title = desc.split()[0][:24]
        c.execute(
            "UPDATE ext_talk_studio_projects SET source_text = ?, source_url = ?, title = ?, status = 'source', "
            "updated_at = ? WHERE id = ?",
            (text, source_url, title, st.now(), pid),
        )
        st.add_task(
            c, project_id=pid, step="extract", status="success",
            message=f"提取文案 {len(text)} 字（{round(time.time() - t0, 1)}s）",
            result_json=st.dumps({**meta, "chars": len(text)}),
        )
        row = st.one(c, "SELECT * FROM ext_talk_studio_projects WHERE id = ?", (pid,))
    return _ok(f"已提取文案（{len(text)} 字）", {"project": _project_view(row or {})})


def extract_copy(id: Any = None, link: Any = "", **_kw: Any) -> dict[str, Any]:
    """粘贴抖音分享链接/分享文案 → 下载视频 → 抽音频 → 语音转写为原文案。"""
    pid = _int(id)
    if not pid:
        return _err("缺少项目 id")
    share_text = str(link or "").strip()
    if not share_text:
        return _err("请先粘贴抖音分享链接或分享文案")
    with st.conn() as c:
        row = st.one(c, "SELECT * FROM ext_talk_studio_projects WHERE id = ?", (pid,))
    if not row:
        return _err(f"项目不存在：{pid}", "not_found")
    t0 = time.time()
    try:
        info = sv.resolve_douyin(share_text)
        rtd = _extract_dir(pid)
        # 固定文件名：重复提取文案直接覆盖
        video_path = rtd / "src.mp4"
        sv.download_video(info["video_url"], video_path)
        audio_path = rtd / "src.mp3"
        sv.ffmpeg_to_audio(video_path, audio_path)
        text = sv.asr_transcribe(audio_path)
    except Exception as exc:  # noqa: BLE001
        with st.conn() as c:
            st.add_task(c, project_id=pid, step="extract", status="failed", message=str(exc)[:300])
        return _err(f"提取文案失败：{exc}")
    meta = {"from": "douyin_link", "aweme_id": info.get("aweme_id", ""), "author": info.get("author", ""),
            "desc": info.get("desc", ""), "tags": info.get("tags", [])}
    return _save_extracted(pid, text, source_url=share_text, meta=meta, t0=t0)


def extract_copy_file(id: Any = None, file: Any = "", **_kw: Any) -> dict[str, Any]:
    """上传的本地视频/音频 → 抽音频 → 语音转写为原文案。"""
    pid = _int(id)
    if not pid:
        return _err("缺少项目 id")
    fname = str(file or "").strip()
    if not fname:
        return _err("请先选择要上传的视频或音频文件")
    path = st.uploads_dir() / fname
    if not path.is_file():
        return _err(f"文件不存在：{fname}")
    suffix = path.suffix.lower()
    if suffix not in VIDEO_EXT and suffix not in AUDIO_EXT:
        return _err("仅支持 mp4/mov/mp3/wav 等视频或音频文件")
    with st.conn() as c:
        row = st.one(c, "SELECT * FROM ext_talk_studio_projects WHERE id = ?", (pid,))
    if not row:
        return _err(f"项目不存在：{pid}", "not_found")
    t0 = time.time()
    try:
        rtd = _extract_dir(pid)
        audio_path = rtd / "src.mp3"
        sv.ffmpeg_to_audio(path, audio_path)
        text = sv.asr_transcribe(audio_path)
    except Exception as exc:  # noqa: BLE001
        with st.conn() as c:
            st.add_task(c, project_id=pid, step="extract", status="failed", message=str(exc)[:300])
        return _err(f"提取文案失败：{exc}")
    meta = {"from": "upload_file", "file": fname}
    return _save_extracted(pid, text, source_url="", meta=meta, t0=t0)


# ------------------------------------------------------------------ 文案改写

_REWRITE_SYSTEM = """你是短视频口播文案改写专家。要求：
1. 只输出改写后的口播文案正文，不要标题、不要序号、不要解释、不要引号。
2. 保留原文的核心观点与信息点，但换一种表达方式与结构，不能照抄原句。
3. 口语化、自然、有代入感，句子短，适合对着镜头念。
4. 字数与原文相当（±15%），不要加 emoji。
5. 段落用换行分隔，每段 1-3 句。
6. 这是给真人念的口播稿：不要出现分镜、镜头、字幕、BGM 等拍摄说明，不要 emoji、不要 markdown 符号。"""

_MARKERS_RULE = """7. 可以在文案里插入「语气标记」，TTS 会照着演出来（只允许用下面这几种，写法必须完全一致，全部用中文全角括号【】）：
   - 【笑】 在这里轻笑一声（全文最多 1～2 次，放在真的好笑或自嘲的句子后）
   - 【叹气】 轻叹一口气（少用，0～1 次）
   - 【停顿】 停一下（也可写【停顿500】，数字是毫秒；用于重点句前后，全文 1～3 次）
   - 【轻声】……【/轻声】 这段压低声音、像说悄悄话
   - 【重音】……【/重音】 这几个字加重语气
   - 【快】……【/快】 / 【慢】……【/慢】 这段加快 / 放慢
   要求：标记要克制、自然，只在真正有情绪起伏的地方用，不要每句都加；不要发明其他标记；不要用别的括号写法（如（笑）、[笑]）；凡是标了【轻声】【重音】【快】【慢】的地方必须有对应的【/xxx】闭合。"""

_MARKERS_OFF_RULE = """7. 不要在文案中使用任何【】标记、括号语气词或表情符号。"""


def _markers_enabled(v: Any) -> bool:
    s = str(v if v is not None else "").strip().lower()
    return s not in ("0", "false", "off", "no")

_REWRITE_STYLES: dict[str, str] = {
    "natural": "口语自然，像跟朋友聊天。",
    "hook": "开头第一句必须是强钩子（反常识、直接点痛点或抛悬念），后面节奏更快，每 2 句推进一个信息点。",
    "concise": "更精简：删掉重复与铺垫，字数比原文少 20% 左右，句子更短更有力。",
    "pro": "更专业沉稳：用词准确、有信服力，像行业老手分享，但不要生硬书面语。",
    "warm": "更亲切温暖：有共情、像过来人分享亲身经历，结尾有自然的互动引导。",
}


def rewrite_copy(id: Any = None, style: Any = "", markers: Any = None, extra: Any = "", **_kw: Any) -> dict[str, Any]:
    pid = _int(id)
    if not pid:
        return _err("缺少项目 id")
    with st.conn() as c:
        row = st.one(c, "SELECT * FROM ext_talk_studio_projects WHERE id = ?", (pid,))
    if not row:
        return _err(f"项目不存在：{pid}", "not_found")
    src = (row.get("source_text") or "").strip()
    if not src:
        return _err("原文案为空，请先粘贴参考文案或提取文案")
    settings = st.get_settings()
    style_key = str(style or settings.get("rewrite_style") or "natural").strip() or "natural"
    style_hint = _REWRITE_STYLES.get(style_key) or _REWRITE_STYLES["natural"]
    use_markers = _markers_enabled(markers if markers is not None else settings.get("rewrite_markers", "1"))
    sys_prompt = _REWRITE_SYSTEM + ("\n" + _MARKERS_RULE if use_markers else "\n" + _MARKERS_OFF_RULE)
    extra_txt = str(extra or "").strip()[:600]
    t0 = time.time()
    try:
        text = sv.deepseek_chat(
            [
                {"role": "system", "content": sys_prompt},
                {
                    "role": "user",
                    "content": (
                        f"改写风格要求：{style_hint}\n"
                        + ("请务必在改写后的文案里自然使用 2～4 个语气标记（例如【停顿】【笑】【轻声】…【/轻声】），但不要为了凑数硬加。\n" if use_markers else "")
                        + ("用户补充要求（必须遵守，但不能违反上面的硬性要求）：" + extra_txt + "\n" if extra_txt else "")
                        + "原文案：\n" + src
                    ),
                },
            ],
            temperature=0.85,
        )
    except Exception as exc:  # noqa: BLE001
        with st.conn() as c:
            st.add_task(c, project_id=pid, step="rewrite", status="failed", message=str(exc)[:300])
        return _err(f"文案改写失败：{exc}")
    text = text.strip().strip('"').strip("“”")
    if not text:
        return _err("大模型没有返回文案")
    with st.conn() as c:
        c.execute(
            "UPDATE ext_talk_studio_projects SET copy_text = ?, status = 'copy', updated_at = ? WHERE id = ?",
            (text, st.now(), pid),
        )
        st.add_task(
            c, project_id=pid, step="rewrite", status="success",
            message=f"改写完成（{len(text)} 字，语气标记 {'开' if use_markers else '关'}，{round(time.time() - t0, 1)}s）",
        )
        row = st.one(c, "SELECT * FROM ext_talk_studio_projects WHERE id = ?", (pid,))
    return _ok(f"文案已改写（{len(text)} 字）", {"project": _project_view(row or {})})


# ------------------------------------------------------------------ 去 AI 味（humanizer-zh）

_HUMANIZE_SYSTEM = """你是中文口播文案的「去 AI 味」润色编辑（依据 humanizer-zh 规则）。

铁律（优先级从高到低）：
1. 保留信息与确定程度：不新增原文没有的事实、数字、名字、日期、经历、引文、来源；不丢独立信息；保留否定、比较对象、范围、条件、时间、完成状态、归因和限定词（「可能」「据称」「有部认为」「传说」「据说」「未证实」等是事实的一部分，不许删，也不许把可能改成确定）。
2. 只做润色：不改观点、不加评论、不扩写不缩写观点、不做摘要。允许合并重复的同一信息、删掉纯空泛的套话。
3. 原文里已有的【笑】【叹气】【停顿】【轻声】…【/轻声】【重音】【快】【慢】语气标记必须原样保留（包括闭合标签），不新增、不删除、不改写法。
4. 保留原文分段结构（段落数尽量不变）；段落用换行分隔。
5. 只输出润色后的口播文案正文：不要标题、不要序号、不要解释、不要引号、不要 markdown、不要 emoji。

重点检查并修改（只改真有问题的地方，没问题的句子原样保留，不要为改而改）：
- 短句连发（最大 AI 味来源）：连续 5 句以上都是 10 字以内的判断句（「这就是X。」「答案是Y。」） → 把 2～3 个碎片合并成一个有从句、有连接词的自然长句，让句长在 8～35 字之间起伏；每段只保留 1～2 个真正需要重击的短句。
- 设问自答过密：全篇「那到底是谁……？」式设问只留 4～5 处以内，且只放在真正的叙事转折点；模板式连续设问改成陈述。
- 讲述的呼吸感：可以用少量「有意思的是」「问题就出在这里」「经里写得非常具体」这类讲述性过渡，但每段至多一处。
- 删掉：起跑式铺垫（「接下来我们看看」「以下是你需要知道的」）、「不是 X，而是 Y」式假对比（除非两部分都提供信息或纠正真实误解）、与假想敌辩论（「别误会，我不是在…」）、格言式伪深度、句尾拔高（「彰显了…的意义」）、套话收尾（「总而言之」「让我们拭目以待」）、AI 高频空泛词（赋能/至关重要/深入探讨/无缝/闭环）、强凑三段式、句首复读、破折号滥用（保留解释/插入/转折用法）、限定词堆叠（「也许可能」）、客服腔问候、首句复读标题、谈论上一稿。
- 中文表达：层叠的「的」、「进行＋动词」、被字句堆叠、空泛四字词排比、「随着……的发展」式开头 → 改成直接自然的说法；汉语四字节奏本身不是错，只改空泛堆叠。
- 数字与专名保持原样，不要为了顺口删改或改数值；不要自己编造换算。
- 长度控制在原文 ±10% 左右（合并短句或删套话后可能略短），不要为凑字数注水。

改完自检：逐句对照输入，确认没有新增断言、没有把可能写成确定、没有丢失限定和归因、语气标记与原文一致。"""


def humanize_copy(id: Any = None, extra: Any = "", **_kw: Any) -> dict[str, Any]:
    """去 AI 味：把当前文案（copy_text，空则用 source_text）按 humanizer-zh 规则润色成自然人话。"""
    pid = _int(id)
    if not pid:
        return _err("缺少项目 id")
    with st.conn() as c:
        row = st.one(c, "SELECT * FROM ext_talk_studio_projects WHERE id = ?", (pid,))
    if not row:
        return _err(f"项目不存在：{pid}", "not_found")
    src = (row.get("copy_text") or "").strip() or (row.get("source_text") or "").strip()
    if not src:
        return _err("还没有文案，先改写或粘贴文案")
    extra_txt = str(extra or "").strip()[:600]
    t0 = time.time()
    try:
        text = sv.deepseek_chat(
            [
                {"role": "system", "content": _HUMANIZE_SYSTEM},
                {"role": "user", "content": "请对下面这段口播文案做去 AI 味润色：\n" + src
                 + ("\n\n用户补充要求（在不违反铁律的前提下尽量满足）：" + extra_txt if extra_txt else "")},
            ],
            temperature=0.7,
        )
    except Exception as exc:  # noqa: BLE001
        with st.conn() as c:
            st.add_task(c, project_id=pid, step="humanize", status="failed", message=str(exc)[:300])
        return _err(f"去 AI 味失败：{exc}")
    text = text.strip().strip('"').strip("“”")
    if not text:
        return _err("大模型没有返回文案")
    with st.conn() as c:
        c.execute(
            "UPDATE ext_talk_studio_projects SET copy_text = ?, status = 'copy', updated_at = ? WHERE id = ?",
            (text, st.now(), pid),
        )
        st.add_task(
            c, project_id=pid, step="humanize", status="success",
            message=f"去 AI 味完成（{len(re.sub(r'\s+', '', strip_markers(text)))} 字，{round(time.time() - t0, 1)}s）",
        )
        row = st.one(c, "SELECT * FROM ext_talk_studio_projects WHERE id = ?", (pid,))
    return _ok(f"去 AI 味完成（{len(re.sub(r'\s+', '', strip_markers(text)))} 字）", {"project": _project_view(row or {})})


_TITLES_SYSTEM = """你是短视频运营专家。根据口播文案给出发布用的标题与话题。
只输出 JSON，不要任何解释：
{"titles": ["标题1", "标题2", "标题3"], "topics": ["话题1", "话题2", "话题3", "话题4", "话题5"]}
标题 15-24 字、有钩子、不夸张；话题不带 # 号，5-8 个。"""


def gen_titles(id: Any = None, extra: Any = "", **_kw: Any) -> dict[str, Any]:
    pid = _int(id)
    if not pid:
        return _err("缺少项目 id")
    with st.conn() as c:
        row = st.one(c, "SELECT * FROM ext_talk_studio_projects WHERE id = ?", (pid,))
    if not row:
        return _err(f"项目不存在：{pid}", "not_found")
    text = strip_markers((row.get("copy_text") or "").strip() or (row.get("source_text") or "").strip()).strip()
    if not text:
        return _err("还没有文案，先改写或粘贴文案")
    extra_txt = str(extra or "").strip()[:600]
    try:
        raw = sv.deepseek_chat(
            [
                {"role": "system", "content": _TITLES_SYSTEM},
                {"role": "user", "content": text[:2000] + ("\n\n用户补充要求（必须遵守）：" + extra_txt if extra_txt else "")},
            ],
            temperature=0.8,
        )
    except Exception as exc:  # noqa: BLE001
        return _err(f"标题生成失败：{exc}")
    m = re.search(r"\{.*\}", raw, re.S)
    titles: list[str] = []
    topics: list[str] = []
    try:
        obj = json.loads(m.group(0) if m else raw)
        titles = [str(t).strip() for t in (obj.get("titles") or []) if str(t).strip()][:3]
        topics = [str(t).strip().lstrip("#") for t in (obj.get("topics") or []) if str(t).strip()][:8]
    except Exception:  # noqa: BLE001
        titles = [line.strip(" -•1234567890.") for line in raw.splitlines() if line.strip()][:3]
    if not titles:
        return _err("未解析出标题，请重试")
    title_text = "\n".join(titles)
    topics_text = " ".join("#" + t for t in topics)
    with st.conn() as c:
        c.execute(
            "UPDATE ext_talk_studio_projects SET title_text = ?, topics = ?, updated_at = ? WHERE id = ?",
            (title_text, topics_text, st.now(), pid),
        )
        st.add_task(c, project_id=pid, step="titles", status="success", message=f"生成 {len(titles)} 个标题 / {len(topics)} 个话题")
        row = st.one(c, "SELECT * FROM ext_talk_studio_projects WHERE id = ?", (pid,))
    return _ok(f"已生成 {len(titles)} 个标题、{len(topics)} 个话题", {"project": _project_view(row or {}), "titles": titles, "topics": topics})


# ------------------------------------------------------------------ 配音

_TTS_TONES: dict[str, str] = {
    # none = 不加任何语气 instruction，完全按克隆音色自己的口音/音调来读（最贴近参考音频）
    "none": "",
    "natural": "语气自然口语化，语调有起伏，像和观众面对面聊天，重点词稍加重，句间自然停顿，不要播音腔。",
    "lively": "语气热情有活力，节奏明快，重音突出，像短视频博主在分享干货。",
    "calm": "语气沉稳可信，节奏从容，吐字清晰，像行业专家在认真讲解。",
    "warm": "语气亲切温柔，带共情和微笑感，语速稍慢，像过来人分享亲身经历。",
}


def tts(id: Any = None, voice_id: Any = "", speech_rate: Any = None, tone: Any = "", instruction: Any = "", model: Any = "", **_kw: Any) -> dict[str, Any]:
    pid = _int(id)
    if not pid:
        return _err("缺少项目 id")
    st.ensure_seed()
    with st.conn() as c:
        row = st.one(c, "SELECT * FROM ext_talk_studio_projects WHERE id = ?", (pid,))
        if not row:
            return _err(f"项目不存在：{pid}", "not_found")
        text = (row.get("copy_text") or "").strip() or (row.get("source_text") or "").strip()
        if not text:
            return _err("文案为空，无法配音")
        vid = str(voice_id or "").strip() or (row.get("voice_id") or "").strip()
        vrow = None
        if vid:
            vrow = st.one(c, "SELECT * FROM ext_talk_studio_voices WHERE voice_id = ? LIMIT 1", (vid,))
        if not vrow:
            vrow = st.one(c, "SELECT * FROM ext_talk_studio_voices WHERE is_default = 1 LIMIT 1")
        if not vrow:
            vrow = st.one(c, "SELECT * FROM ext_talk_studio_voices ORDER BY id DESC LIMIT 1")
        if not vrow:
            return _err("还没有可用音色：请先到「素材库」上传参考音频创建音色")
    settings = st.get_settings()
    # 显式参数 > 该项目上次配音用的值（tts_rate/tts_tone/tts_model）> 全局设置默认
    rate = _float(speech_rate, _float(row.get("tts_rate"), _float(settings.get("speech_rate"), 1.0))) or 1.0
    voice_id_final = vrow["voice_id"]
    voice_model = str(vrow.get("model") or "").strip() or str(settings.get("tts_model") or "").strip() or "cosyvoice-v3.5-plus"
    # 配音模型：显式 model > 项目上次用的 tts_model > 音色自己的模型（同家族内可换型号，如 qwen 3.1 flash ↔ plus）
    req_model = str(model or "").strip()
    model = req_model or str(row.get("tts_model") or "").strip() or voice_model
    if sv.tts_model_family(model) != sv.tts_model_family(voice_model):
        return _err(
            f"音色「{vrow.get('name') or voice_id_final}」是用 {voice_model} 复刻的，不能换成 {model}；"
            f"换模型家族要重新复刻音色（素材库 → 同一段录音 → 模型选 {model}）"
        )
    # 语气指令：显式 instruction > tone 预设（参数 > 项目 > 全局设置）> 默认 none
    tone_key = str(tone or row.get("tts_tone") or settings.get("tts_tone") or "none").strip() or "none"
    if tone_key == "none":
        instr = str(instruction or "").strip()  # 不加语气指令（显式 instruction 除外）
    else:
        instr = str(instruction or "").strip() or _TTS_TONES.get(tone_key, _TTS_TONES["natural"])
    pause_ms = int(_float(settings.get("tts_pause_ms"), 450))
    pause_ms = max(0, min(pause_ms, 3000))
    # 配音固定文件名：同一项目重复生成直接覆盖（不再每次带时间戳新增一份）
    fname = f"audio_p{pid}.wav"
    downloads = st.downloads_dir()
    out_path = downloads / fname
    tmp_path = downloads / f"audio_p{pid}.tmp.wav"
    old_audio = str(row.get("audio_file") or "").strip()
    t0 = time.time()
    try:
        dur = sv.synth_tts(
            model=model, voice_id=voice_id_final, text=text, out_path=tmp_path,
            speech_rate=rate, instruction=instr, pause_ms=pause_ms,
        )
        os.replace(tmp_path, out_path)  # 合成成功才替换旧配音，失败不破坏上一版
    except Exception as exc:  # noqa: BLE001
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        with st.conn() as c:
            st.add_task(c, project_id=pid, step="tts", status="failed", message=str(exc)[:300])
        return _err(f"配音失败：{exc}")
    _purge_old_audio(downloads, pid, keep=fname, old_name=old_audio)
    with st.conn() as c:
        c.execute(
            "UPDATE ext_talk_studio_projects SET audio_file = ?, audio_duration = ?, voice_id = ?, tts_rate = ?, tts_tone = ?, tts_model = ?, "
            "status = 'audio', video_status = '', video_task_id = '', subtitle_file = '', "
            "subtitle_json = '', edit_file = '', updated_at = ? WHERE id = ?",
            (fname, dur, voice_id_final, f"{rate:g}", tone_key, model, st.now(), pid),
        )
        st.add_task(
            c, project_id=pid, step="tts", status="success",
            message=f"配音完成 {dur}s（{round(time.time() - t0, 1)}s，{model}）",
            result_json=st.dumps({"audio_file": fname, "duration": dur, "voice_id": voice_id_final,
                                  "tone": tone_key, "instruction": instr, "speech_rate": rate, "pause_ms": pause_ms,
                                  "model": model}),
        )
        row = st.one(c, "SELECT * FROM ext_talk_studio_projects WHERE id = ?", (pid,))
    return _ok(f"配音完成（{dur} 秒 · {model}）", {"project": _project_view(row or {}), "duration": dur, "model": model})


def _purge_old_audio(downloads: Path, pid: int, keep: str, old_name: str = "") -> None:
    """配音覆盖后清掉该项目的旧配音文件（上一版 + 旧时间戳命名的遗留）。"""
    names: set[str] = set()
    if old_name and old_name != keep:
        names.add(old_name)
    pat = re.compile(rf"^audio_p{pid}_\d+\.wav$")
    try:
        for f in downloads.glob(f"audio_p{pid}_*.wav"):
            if pat.match(f.name) and f.name != keep:
                names.add(f.name)
    except OSError:
        return
    for n in names:
        try:
            (downloads / n).unlink(missing_ok=True)
        except OSError:
            pass


# ------------------------------------------------------------------ 成片剪辑（字幕 / 标题样式烧制）

DEFAULT_EDIT_STYLE: dict[str, Any] = {
    "font": "Microsoft YaHei",
    "sub_enabled": True,
    "sub_size": 58,
    "sub_color": "#FFFFFF",
    "sub_outline_color": "#000000",
    "sub_outline_w": 3.0,
    "sub_x": 50.0,
    "sub_y": 72.0,
    "title_enabled": True,
    "title_size": 70,
    "title_color": "#FFE14D",
    "title_outline_color": "#000000",
    "title_outline_w": 3.0,
    "title_x": 50.0,
    "title_y": 15.0,
    "max_chars": 14,
}
_BOOL_KEYS = {"sub_enabled", "title_enabled"}
_FLOAT_KEYS = {"sub_outline_w", "sub_x", "sub_y", "title_outline_w", "title_x", "title_y"}
_INT_KEYS = {"sub_size", "title_size", "max_chars"}


def _edit_style(row: dict[str, Any], patch: dict[str, Any] | None = None) -> dict[str, Any]:
    style = dict(DEFAULT_EDIT_STYLE)
    try:
        saved = json.loads(row.get("edit_style") or "{}")
        if isinstance(saved, dict):
            style.update({k: v for k, v in saved.items() if k in DEFAULT_EDIT_STYLE})
    except Exception:  # noqa: BLE001
        pass
    for k, v in (patch or {}).items():
        if k not in DEFAULT_EDIT_STYLE or v is None or (isinstance(v, str) and v.strip() == ""):
            continue
        if k in _BOOL_KEYS:
            style[k] = bool(v) if isinstance(v, bool) else str(v).strip().lower() not in ("0", "false", "off", "no", "")
        elif k in _FLOAT_KEYS:
            style[k] = _float(v, style[k])
        elif k in _INT_KEYS:
            style[k] = _int(v, style[k])
        else:
            style[k] = str(v).strip()
    style["sub_size"] = max(12, min(200, style["sub_size"]))
    style["title_size"] = max(12, min(240, style["title_size"]))
    style["max_chars"] = max(6, min(30, style["max_chars"]))
    return style


def _subtitle_source_text(row: dict[str, Any]) -> str:
    return (row.get("copy_text") or "").strip() or (row.get("source_text") or "").strip()


def _make_subtitles(pid: int, row: dict[str, Any], style: dict[str, Any]) -> tuple[list[dict[str, Any]], str]:
    """计算字幕条并写入 SRT 文件；返回 (subs, srt_filename)。"""
    text = sv.clean_copy_for_tts(_subtitle_source_text(row))
    if not text:
        raise RuntimeError("文案为空，无法生成字幕")
    audio_name = (row.get("audio_file") or "").strip()
    audio_path = st.downloads_dir() / audio_name
    dur = _float(row.get("audio_duration"), 0.0)
    if dur <= 0 or not audio_path.is_file():
        # 没有配音时按时长估算
        dur = _est_duration(text)
        audio_path = None  # type: ignore[assignment]
    if audio_path is not None and audio_path.is_file():
        subs = sv.align_subtitles(text, audio_path, dur, max_chars=int(style["max_chars"]))
    else:
        lines = sv.split_subtitle_lines(text, max_chars=int(style["max_chars"]))
        total = dur or 1.0
        n = max(1, sum(len(re.sub(r"\s+", "", x)) for x in lines))
        acc = 0.0
        subs = []
        for x in lines:
            d = total * len(re.sub(r"\s+", "", x)) / n
            subs.append({"start": round(acc, 2), "end": round(acc + d, 2), "text": x})
            acc += d
    srt = sv.to_srt(subs)
    fname = f"subs_p{pid}.srt"  # 固定文件名：重复生成字幕直接覆盖
    (st.downloads_dir() / fname).write_text(srt, encoding="utf-8")
    return subs, fname


def _drop_old_download(old_name: str, new_name: str) -> None:
    """产物改成固定文件名后，旧文件名（时间戳命名）不再使用 → 删掉，避免两份并存。"""
    old = str(old_name or "").strip()
    if old and old != str(new_name or "").strip():
        try:
            (st.downloads_dir() / old).unlink(missing_ok=True)
        except OSError:
            pass


def gen_subtitle(id: Any = None, max_chars: Any = None, **_kw: Any) -> dict[str, Any]:
    """自动生成字幕：文案分句 + 对齐配音时间，产出 SRT。"""
    pid = _int(id)
    if not pid:
        return _err("缺少项目 id")
    with st.conn() as c:
        row = st.one(c, "SELECT * FROM ext_talk_studio_projects WHERE id = ?", (pid,))
    if not row:
        return _err(f"项目不存在：{pid}", "not_found")
    style = _edit_style(row, {"max_chars": max_chars} if max_chars not in (None, "") else None)
    old_srt = row.get("subtitle_file") or ""
    t0 = time.time()
    try:
        subs, fname = _make_subtitles(pid, row, style)
    except Exception as exc:  # noqa: BLE001
        with st.conn() as c:
            st.add_task(c, project_id=pid, step="subtitle", status="failed", message=str(exc)[:300])
        return _err(f"生成字幕失败：{exc}")
    with st.conn() as c:
        c.execute(
            "UPDATE ext_talk_studio_projects SET subtitle_file = ?, subtitle_json = ?, edit_style = ?, updated_at = ? WHERE id = ?",
            (fname, st.dumps(subs), st.dumps(style), st.now(), pid),
        )
        st.add_task(c, project_id=pid, step="subtitle", status="success",
                    message=f"生成字幕 {len(subs)} 条（{round(time.time() - t0, 1)}s）")
        row = st.one(c, "SELECT * FROM ext_talk_studio_projects WHERE id = ?", (pid,))
    if re.fullmatch(rf"subs_p{pid}_\d+\.srt", str(old_srt or "")):
        _drop_old_download(old_srt, fname)
    return _ok(f"已生成 {len(subs)} 条字幕", {"project": _project_view(row or {}), "subs": subs})


def apply_edit(id: Any = None, **_kw: Any) -> dict[str, Any]:
    """按样式把字幕/标题烧进成片，生成「剪辑成片」。"""
    pid = _int(id)
    if not pid:
        return _err("缺少项目 id")
    with st.conn() as c:
        row = st.one(c, "SELECT * FROM ext_talk_studio_projects WHERE id = ?", (pid,))
    if not row:
        return _err(f"项目不存在：{pid}", "not_found")
    video_name = (row.get("video_file") or "").strip()
    if not video_name:
        return _err("还没有成片：先生成数字人视频")
    video_path = st.downloads_dir() / video_name
    if not video_path.is_file():
        return _err(f"成片文件丢失：{video_name}")
    patch = {k: v for k, v in _kw.items() if k in DEFAULT_EDIT_STYLE}
    style = _edit_style(row, patch)
    t0 = time.time()
    try:
        subs: list[dict[str, Any]] = []
        try:
            subs = list(json.loads(row.get("subtitle_json") or "[]") or [])
        except Exception:  # noqa: BLE001
            subs = []
        if not subs:
            subs, srt_name = _make_subtitles(pid, row, style)
        else:
            srt_name = row.get("subtitle_file") or ""
        # 顶部标题只来自「标题和话题」第一条或显式 title_text；不再回落到项目名（项目名常是人名/备注，会被误烧进画面）
        title_text = str(_kw.get("title_text") or "").strip()
        if not title_text:
            t_line = [x.strip() for x in (row.get("title_text") or "").splitlines() if x.strip()]
            title_text = t_line[0] if t_line else ""
        meta = sv.video_meta(video_path)
        w = meta["width"] or 768
        h = meta["height"] or 1376
        dur = _float(row.get("audio_duration"), 0.0) or meta["duration"] or 1.0
        ass_text = sv.build_ass(
            subs, width=w, height=h, duration=dur, font=style["font"],
            sub_enabled=bool(style["sub_enabled"]), sub_size=int(style["sub_size"]),
            sub_color=style["sub_color"], sub_outline_color=style["sub_outline_color"],
            sub_outline_w=float(style["sub_outline_w"]), sub_x=float(style["sub_x"]), sub_y=float(style["sub_y"]),
            title_enabled=bool(style["title_enabled"]), title_text=title_text,
            title_size=int(style["title_size"]), title_color=style["title_color"],
            title_outline_color=style["title_outline_color"], title_outline_w=float(style["title_outline_w"]),
            title_x=float(style["title_x"]), title_y=float(style["title_y"]),
        )
        rtd = st.plugin_data_root() / "_runtime" / f"p{pid}"
        rtd.mkdir(parents=True, exist_ok=True)
        ass_path = rtd / "edit.ass"
        ass_path.write_text(ass_text, encoding="utf-8")
        # 固定文件名：重复「应用样式」直接覆盖上一版剪辑成片（先写临时文件，成功再替换）
        fname = f"edit_p{pid}.mp4"
        out_path = st.downloads_dir() / fname
        tmp_path = st.downloads_dir() / f"edit_p{pid}.tmp.mp4"
        sv.burn_ass(video_path, ass_path, tmp_path)
        os.replace(tmp_path, out_path)
    except Exception as exc:  # noqa: BLE001
        try:
            (st.downloads_dir() / f"edit_p{pid}.tmp.mp4").unlink(missing_ok=True)
        except OSError:
            pass
        with st.conn() as c:
            st.add_task(c, project_id=pid, step="edit", status="failed", message=str(exc)[:300])
        return _err(f"剪辑成片失败：{exc}")
    old_edit = row.get("edit_file") or ""
    old_srt = row.get("subtitle_file") or ""
    with st.conn() as c:
        c.execute(
            "UPDATE ext_talk_studio_projects SET edit_file = ?, subtitle_file = ?, subtitle_json = ?, edit_style = ?, updated_at = ? WHERE id = ?",
            (fname, srt_name, st.dumps(subs), st.dumps(style), st.now(), pid),
        )
        st.add_task(c, project_id=pid, step="edit", status="success",
                    message=f"剪辑成片完成（{len(subs)} 条字幕，{round(time.time() - t0, 1)}s）", result_json=st.dumps({"edit_file": fname}))
        _register_output(
            c, pid, kind="edit", label="字幕标题版", file_name=fname, source="ffmpeg",
            duration=dur, width=w, height=h,
            meta={"subs": len(subs)}, set_final=True, overwrite=True,
        )
        row = st.one(c, "SELECT * FROM ext_talk_studio_projects WHERE id = ?", (pid,))
        full = _project_full(c, row or {})
    if re.fullmatch(rf"edit_p{pid}_\d+\.mp4", str(old_edit or "")):
        _drop_old_download(old_edit, fname)  # 只清旧版时间戳命名的同族文件（别误删自动剪辑版）
    if re.fullmatch(rf"subs_p{pid}_\d+\.srt", str(old_srt or "")):
        _drop_old_download(old_srt, srt_name)
    return _ok(f"剪辑成片已生成（{len(subs)} 条字幕）", {"project": full, "edit_file": fname, "style": style})


def export_to_jianying(id: Any = None, **_kw: Any) -> dict[str, Any]:
    """导出剪映导入包（成片 + 配音 + SRT + 标题 + 文案）——只交付素材包，由用户自己拖进剪映手动剪辑。

    不生成「剪映指令」，不调用剪映 MCP 让 AI 代剪（实测剪映 AI 剪辑不可用）。
    工作台自己的精剪走 Remotion：remotion_edit。
    """
    pid = _int(id)
    if not pid:
        return _err("缺少项目 id")
    with st.conn() as c:
        row = st.one(c, "SELECT * FROM ext_talk_studio_projects WHERE id = ?", (pid,))
    if not row:
        return _err(f"项目不存在：{pid}", "not_found")
    raw_video = (row.get("video_file") or "").strip()
    edit_video = (row.get("edit_file") or "").strip()
    # 有字幕 SRT 且有原片时，视频轨给原片（字幕由剪映字幕轨来加，避免双字幕）；同时附上已烧录版备用
    if raw_video and (row.get("subtitle_file") or "").strip():
        src_video = raw_video
    else:
        src_video = edit_video or raw_video
    if not src_video:
        return _err("还没有成片：先生成数字人视频（可再点「应用样式」出剪辑成片）")
    downloads = st.downloads_dir()
    video_path = downloads / src_video
    if not video_path.is_file():
        return _err(f"成片文件丢失：{src_video}")
    # 固定目录名：重复导出直接覆盖上一次的导入包
    bundle_name = f"jianying_p{pid}"
    bundle = downloads / bundle_name
    import shutil as _sh

    if bundle.exists():
        _sh.rmtree(bundle, ignore_errors=True)
    bundle.mkdir(parents=True, exist_ok=True)

    _sh.copyfile(video_path, bundle / "01_视频.mp4")
    files = {"video": str(bundle / "01_视频.mp4")}
    if edit_video and edit_video != src_video and (downloads / edit_video).is_file():
        _sh.copyfile(downloads / edit_video, bundle / "01b_视频_已烧录字幕.mp4")
        files["video_burned"] = str(bundle / "01b_视频_已烧录字幕.mp4")
    audio_name = (row.get("audio_file") or "").strip()
    if audio_name and (downloads / audio_name).is_file():
        _sh.copyfile(downloads / audio_name, bundle / "02_配音.wav")
        files["audio"] = str(bundle / "02_配音.wav")
    srt_name = (row.get("subtitle_file") or "").strip()
    if srt_name and (downloads / srt_name).is_file():
        _sh.copyfile(downloads / srt_name, bundle / "03_字幕.srt")
        files["srt"] = str(bundle / "03_字幕.srt")
    titles = [x.strip() for x in (row.get("title_text") or "").splitlines() if x.strip()]
    title_main = titles[0] if titles else (row.get("title") or "")
    (bundle / "04_标题.txt").write_text("\n".join(titles) or title_main, encoding="utf-8")
    subs_text = sv.clean_copy_for_tts(_subtitle_source_text(row))
    (bundle / "05_文案.txt").write_text(subs_text, encoding="utf-8")
    files["title"] = str(bundle / "04_标题.txt")
    files["copy"] = str(bundle / "05_文案.txt")
    files["bundle"] = str(bundle)
    files["guide"] = (
        "手动导入剪映：打开剪映 → 开始创作 → 导入 01_视频.mp4（主轨）"
        + ("；03_字幕.srt 拖进字幕轨" if "srt" in files else "")
        + "；04_标题.txt 是标题文字；02_配音.wav 是配音备份。"
        "剪映导出的成片可在「成片版本」里按路径/选文件同步回本项目。"
    )
    files.pop("prompt", None)  # 旧版遗留：不再给 AI 剪映指令
    with st.conn() as c:
        c.execute("UPDATE ext_talk_studio_projects SET jy_export = ?, updated_at = ? WHERE id = ?",
                  (st.dumps(files), st.now(), pid))
        st.add_task(c, project_id=pid, step="jianying", status="success",
                    message=f"已导出剪映导入包：{bundle_name}（{len(files)-2} 个文件，手动导入）", result_json=st.dumps(files))
        row = st.one(c, "SELECT * FROM ext_talk_studio_projects WHERE id = ?", (pid,))
        full = _project_full(c, row or {})
    return _ok(f"剪映导入包已导出：{bundle_name}（打开文件夹，手动导入剪映剪辑）", {"project": full, **files})


# ------------------------------------------------------------------ 数字人视频

def _subs_estimate(text: str, total: float) -> list[dict[str, Any]]:
    """无字幕时：按句子字数比例把文案铺满整段时长。"""
    sents = dh.split_sentences(text) or ([text] if text else [])
    if not sents:
        return []
    n = sum(len(x) for x in sents) or 1
    acc = 0.0
    out = []
    for x in sents:
        d = total * len(x) / n
        out.append({"start": round(acc, 2), "end": round(acc + d, 2), "text": x})
        acc += d
    return out

_LOCAL_OOM_RETRIES = 2          # 单段显存不足时最多自动降档重试次数
_LOCAL_VRAM_PREFLIGHT = 0.55    # 可用显存低于总显存 55% 时，先请 ComfyUI 卸载模型、清缓存


def _local_submit_chunk(ch: dict[str, Any], url: str) -> str:
    """按 chunk 里存下来的素材/提示词/显存预算组一张 API 图提交给 ComfyUI，返回 prompt_id。"""
    api = dh.build_api(
        image_name=str(ch.get("image") or ""),
        audio_name=str(ch.get("audio") or ""),
        dur=float(ch.get("dur") or 0),
        prompt=str(ch.get("prompt") or ""),
        seed=int(ch.get("seed") or 0),
        prefix=str(ch.get("prefix") or "tsdh"),
        vram_budget=str(ch.get("budget") or "auto"),
    )
    return dh.submit(api, url)


def _local_pct(chunks: list[dict[str, Any]]) -> int:
    done = sum(1 for ch in chunks if ch.get("state") == "done")
    return int(min(95, max(5, done * 100 / max(1, len(chunks)))))


def _gen_video_local(pid: int, row: dict[str, Any], av: dict[str, Any], image_path: Path, audio_path: Path,
                     settings: dict[str, Any], duration: Any = "") -> dict[str, Any]:
    """本地 ComfyUI（MiniMax H3 Tela R2V）数字人：按停顿分片 → 串行提交（一次只排一段）→ video_status 里轮询下载拼接。

    显存策略（对齐「人手动在 ComfyUI 里跑工作流」的做法）：
    - 显存预算默认 auto（Tela 自适应显卡），设置里可指定 24gb / 16gb / 12gb / 8gb；
    - 一次只往队列里排一段：上一段跑完 → /free 卸载模型清显存 → 再排下一段（等价于人工工作流末尾的 PurgeVRAM）；
    - 某段爆显存（OOM）时自动降一档预算重试，最多 2 次；段间还会先看 ComfyUI 队列是否忙、显存是否够。
    """
    url = str(settings.get("comfyui_url") or "").strip()
    alive = dh.comfy_alive(url)
    if not alive.get("ok"):
        return _err("本地 ComfyUI 连不上（%s）：请先启动 ComfyUI（RTX 3090 机器）再生成" % (url or dh.COMFY_URL))
    total = _float(row.get("audio_duration"), 0.0) or _float(sv.video_meta(audio_path).get("duration"), 0.0)
    if total <= 0:
        return _err("配音时长读不到，无法规划分片")
    cap = _float(duration, 0.0) if str(duration if duration is not None else "").strip() != "" else 0.0
    # 工作目录固定文件名：每次重新生成前清掉上一轮的中间产物（切片/裁切图），不再越积越多
    work = st.downloads_dir() / "_dh" / f"p{pid}"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True, exist_ok=True)
    _chunks_dir = st.downloads_dir() / "_chunks" / f"p{pid}"
    shutil.rmtree(_chunks_dir, ignore_errors=True)
    ts = int(time.time())
    src_audio = audio_path
    if cap > 0 and cap < total - 0.05:
        src_audio = dh.cut_audio(audio_path, 0.0, cap, work / "seg_src.wav")
        total = cap

    # 显存预检：ComfyUI 已经被别的任务占着显存时，先请求它卸载模型、清缓存（手跑前先按一次「清理」）
    try:
        vt = float(alive.get("vram_total_gb") or 0)
        vf = float(alive.get("vram_free_gb") or 0)
        if vt > 0 and vf < vt * _LOCAL_VRAM_PREFLIGHT:
            dh.comfy_free(url)
            time.sleep(1.5)
    except Exception:  # noqa: BLE001
        pass

    # 1) 人物照裁 9:16 并上传
    crop_x = _float(settings.get("local_dh_crop_x"), 0.5) or 0.5
    av_dst = work / "avatar_9x16.jpg"
    try:
        dh.crop_avatar(image_path, av_dst, crop_x=crop_x)
    except Exception as exc:  # noqa: BLE001
        return _err(f"人物照裁剪失败：{exc}")
    try:
        img_name = dh.upload_file(av_dst, av_dst.name, url)
    except Exception as exc:  # noqa: BLE001
        return _err(f"上传人物图到 ComfyUI 失败：{exc}")

    # 2) 字幕时间轴（用于生成每段口播文本）
    subs: list[dict[str, Any]] = []
    try:
        subs = list(json.loads(row.get("subtitle_json") or "[]") or [])
    except Exception:  # noqa: BLE001
        subs = []
    text = sv.clean_copy_for_tts(_subtitle_source_text(row))
    if not subs:
        try:
            subs = sv.align_subtitles(text, src_audio, total, max_chars=24) if text else []
        except Exception:  # noqa: BLE001
            subs = _subs_estimate(text, total)

    # 3) 按停顿分片（每段 <= ~11s；H3 一段约 10~15 分钟）
    chunk = max(6.0, min(_float(settings.get("local_dh_chunk_sec"), 10.0) or 10.0, 11.0))
    if total <= chunk + 0.5:
        segments = [(0.0, round(total, 2))]
    else:
        segments = sv.plan_chunks(src_audio, chunk_sec=chunk, min_dur=max(5.0, chunk - 4.0), max_dur=chunk + 1.0)
    seed0 = _int(settings.get("local_dh_seed"), 0)
    vram = str(settings.get("local_dh_vram") or "auto").strip().lower()
    if vram not in ("auto", "6gb", "8gb", "12gb", "16gb", "24gb", "32gb"):
        vram = "auto"

    # 4) 备好每段素材（切 wav / 上传 / 拼六段式提示词）——先不提交，由 video_status 一段一段派发
    chunks: list[dict[str, Any]] = []
    err_msg = ""
    for idx, (off, sdur) in enumerate(segments):
        try:
            wav = dh.cut_audio(src_audio, off, sdur, work / f"seg{idx:02d}.wav")
            wav_name = dh.upload_file(wav, wav.name, url)
            lines = dh.chunk_lines(subs, off, sdur)
            prompt = dh.build_prompt(lines, sdur)
        except Exception as exc:  # noqa: BLE001
            err_msg = str(exc)
            break
        chunks.append({
            "seq": idx, "offset": off, "dur": sdur, "engine": "local", "lines": len(lines),
            "image": img_name, "audio": wav_name, "prompt": prompt,
            "seed": (seed0 + idx) if seed0 > 0 else (ts + idx * 17),
            "prefix": f"tsdh_p{pid}_{idx:02d}",
            "task_id": "", "state": "pending", "attempt": 0, "budget": vram, "error": "",
        })
    if err_msg or not chunks:
        with st.conn() as c:
            st.add_task(c, project_id=pid, step="video", status="failed",
                        message=("准备本地 ComfyUI 数字人分片失败：" + err_msg)[:300])
        return _err("准备本地 ComfyUI 数字人分片失败：" + err_msg)

    # 5) 只提交第 1 段；后面的段等前一段跑完并 /free 释放显存后，由 video_status 依次提交
    try:
        tid = _local_submit_chunk(chunks[0], url)
    except Exception as exc:  # noqa: BLE001
        with st.conn() as c:
            st.add_task(c, project_id=pid, step="video", status="failed",
                        message=("提交本地 ComfyUI 数字人失败：" + str(exc))[:300])
        return _err("提交本地 ComfyUI 数字人任务失败：" + str(exc))
    chunks[0]["task_id"] = tid
    chunks[0]["state"] = "queued"

    meta = {"provider": "local_comfyui", "url": url or dh.COMFY_URL, "task_id": tid,
            "duration": total, "aspect": dh.ASPECT, "avatar_id": av.get("id"),
            "segments": len(chunks), "budget": vram}
    with st.conn() as c:
        c.execute(
            "UPDATE ext_talk_studio_projects SET avatar_id = ?, video_status = 'running', video_task_id = ?, video_chunks = ?, "
            "video_file = '', edit_file = '', updated_at = ? WHERE id = ?",
            (av["id"], tid, st.dumps(chunks), st.now(), pid),
        )
        st.add_task(
            c, project_id=pid, step="video", status="running",
            message=f"已提交本地 ComfyUI 数字人任务（{round(total, 1)} 秒，{len(chunks)} 段串行，第 1 段渲染中，显存预算 {vram}）"[:300],
            external_id=tid, result_json=st.dumps(meta),
        )
        row2 = st.one(c, "SELECT * FROM ext_talk_studio_projects WHERE id = ?", (pid,))
        tasks = st.rows(c, "SELECT * FROM ext_talk_studio_tasks WHERE project_id = ? AND step = 'video' ORDER BY id DESC LIMIT 1", (pid,))
    eta = len(chunks) * 13
    _ensure_local_watchdog(pid)  # 后台接着把第 2..N 段一段段提交，页面关了也不至于卡在「第 1 段跑完就停」
    return _ok(
        f"已提交本地 ComfyUI 数字人任务（{round(total, 1)} 秒，{len(chunks)} 段串行，预计约 {eta} 分钟，0 费用）。"
        f"每段跑完会自动释放显存再提交下一段，爆显存会自动降档重试",
        {"project": _project_view(row2 or {}), "task_id": tid, "chunks": len(chunks),
         "engine": "local_comfyui", "task": tasks[0] if tasks else None},
    )

# ------------------------------------------------------------------ 镜头提示词（LLM 按项目信息动态生成）

_VIDEO_PROMPT_SYSTEM = """你是数字人口播视频的镜头提示词专家。根据项目信息，写一段用于「图生视频 · 数字人口播」模型的镜头提示词。

硬性要求：
1. 只输出提示词正文：不要标题、不要解释、不要引号、不要 markdown。
2. 中文，90～160 字，写成一段话。
3. 模型输入约定（必须写对）：图片1 = 主角（数字人形象）；有场景图时 图片2 = 背景场景；音频 = 口播配音。
   - 必须点明「主角是图片1的人物」；
   - 有场景图时必须点明「背景保持图片2的场景」，没有场景图时写「背景保持图片1人物自带的环境」。
4. 必含：景别与构图（如近景 / 中景、半身照）、人物朝向（正对镜头）、口型与音频同步、表情与眼神自然、镜头是否固定。
5. 可按口播主题与标题微调语气和表情（干货科普→自然沉稳、生活分享→亲切松弛、带货种草→有感染力、情感故事→温柔克制），补 1 句与主题相称的表情/状态描述；
   但不得编造项目信息里没有的事实（人物身份、服装、具体地点等只能写已经给出的）。
6. 不要写字幕、BGM、转场、镜头切换、台词，也不要写模型参数。
7. 若用户给了「补充要求」（例如想加手势、想要某种情绪、想调背景），在不违反上面硬性要求（图片编号必须写对、不得编造项目里没有的事实）的前提下逐条落实进提示词正文；如果补充要求跟硬性要求冲突，以硬性要求为准。"""

_VIDEO_PROMPT_FALLBACK = (
    "近景人物，半身照。主角是图片1的人物，背景保持图片2的场景。"
    "人物正对镜头自然口播说话，口型与音频同步，表情自然，镜头固定。"
)


def _video_prompt_brief(row: dict[str, Any], av: dict[str, Any], settings: dict[str, Any], scene_file: str = "") -> str:
    """把项目里已有的信息压成给 LLM 的简报（不编造任何不存在的信息）。"""
    copy_text = strip_markers((row.get("copy_text") or "").strip() or (row.get("source_text") or "").strip())
    title_lines = [x.strip() for x in str(row.get("title_text") or "").splitlines() if x.strip()]
    title = title_lines[0] if title_lines else str(row.get("title") or "").strip()
    aspects = {
        "9:16": "9:16 竖屏",
        "16:9": "16:9 横屏",
        "1:1": "1:1 方形",
        "3:4": "3:4 竖版",
        "4:3": "4:3 横版",
    }
    asp_raw = str(settings.get("rh_aspect") or "9:16")
    aspect = next((v for k, v in aspects.items() if asp_raw.startswith(k)), asp_raw)
    parts = [
        f"项目标题：{title or '（未填）'}",
        f"口播文案（前 400 字）：{(copy_text[:400] or '（未填）')}",
        f"数字人形象：{av.get('name') or '（未命名）'}"
        + (f"，形象备注：{av.get('prompt')}" if (av.get("prompt") or "").strip() else ""),
        f"画面比例：{aspect}",
        f"场景图：{'有（图片2 = 上传的场景图）' if scene_file else '无（图片2 用人物图自身背景）'}",
    ]
    return "\n".join(parts)


def _generate_video_prompt(row: dict[str, Any], av: dict[str, Any], settings: dict[str, Any], scene_file: str = "",
                            extra: str = "") -> str:
    """用内置 LLM（DeepSeek）按项目信息生成镜头提示词；extra = 用户补充要求；LLM 不可用/失败时退回兜底句。"""
    extra_txt = str(extra or "").strip()[:600]
    user_msg = "项目信息：\n" + _video_prompt_brief(row, av, settings, scene_file)
    if extra_txt:
        user_msg += "\n\n用户补充要求（必须逐条落实到提示词正文里）：\n" + extra_txt
    try:
        text = sv.deepseek_chat(
            [
                {"role": "system", "content": _VIDEO_PROMPT_SYSTEM},
                {"role": "user", "content": user_msg},
            ],
            temperature=0.6,
            timeout=60,
        )
    except Exception:  # noqa: BLE001
        return _VIDEO_PROMPT_FALLBACK
    text = (text or "").strip().strip('"').strip("“”").replace("\n", " ")
    if len(text) < 12:
        return _VIDEO_PROMPT_FALLBACK
    return text[:600]


def gen_video_prompt(id: Any = None, extra: Any = "", **_kw: Any) -> dict[str, Any]:
    """按项目信息（标题、文案、形象、场景图、画面比例 + 用户补充要求 extra）用 LLM 生成镜头提示词，只返回不提交视频。"""
    pid = _int(id)
    if not pid:
        return _err("缺少项目 id")
    settings = st.get_settings()
    with st.conn() as c:
        row = st.one(c, "SELECT * FROM ext_talk_studio_projects WHERE id = ?", (pid,))
        if not row:
            return _err(f"项目不存在：{pid}", "not_found")
        aid = _int(row.get("avatar_id")) or 0
        av = st.one(c, "SELECT * FROM ext_talk_studio_avatars WHERE id = ?", (aid,)) if aid else None
        if not av:
            av = st.one(c, "SELECT * FROM ext_talk_studio_avatars WHERE is_default = 1 LIMIT 1")
        if not av:
            av = st.one(c, "SELECT * FROM ext_talk_studio_avatars ORDER BY id DESC LIMIT 1") or {}
    scene_file = str(settings.get("scene_file") or "").strip()
    if scene_file and not (st.uploads_dir() / scene_file).is_file():
        scene_file = ""
    # 补充要求：显式 extra > 项目里保存的 video_prompt_extra（用户上次填的要求）
    extra_txt = str(extra or "").strip() or str(row.get("video_prompt_extra") or "").strip()
    prompt = _generate_video_prompt(row, av, settings, scene_file, extra_txt)
    return _ok("镜头提示词已生成", {"prompt": prompt, "project_id": pid, "extra": extra_txt})


def gen_video(id: Any = None, prompt: Any = "", duration: Any = "", aspect: Any = "", megapixels: Any = "",
              engine: Any = "", prompt_extra: Any = "", **_kw: Any) -> dict[str, Any]:
    """提交数字人视频任务（人物图 + 音频 -> 口播视频）。

    engine = runninghub（默认，付费云应用）| local_comfyui（本机 ComfyUI MiniMax H3 Tela R2V，0 费用，
    按停顿分片、每段约 13 分钟串行排队）。留空则用设置里的 video_engine。
    prompt 留空时：先用形象自带的 prompt，否则由 LLM 按项目信息（标题/文案/形象/场景图/画面比例）动态生成。
    """
    pid = _int(id)
    if not pid:
        return _err("缺少项目 id")
    settings = st.get_settings()
    with st.conn() as c:
        row = st.one(c, "SELECT * FROM ext_talk_studio_projects WHERE id = ?", (pid,))
        if not row:
            return _err(f"项目不存在：{pid}", "not_found")
        audio_file = (row.get("audio_file") or "").strip()
        if not audio_file:
            return _err("还没有配音，不能生成视频")
        audio_path = st.downloads_dir() / audio_file
        if not audio_path.is_file():
            return _err(f"配音文件丢失：{audio_file}")
        aid = _int(row.get("avatar_id")) or 0
        av = st.one(c, "SELECT * FROM ext_talk_studio_avatars WHERE id = ?", (aid,)) if aid else None
        if not av:
            av = st.one(c, "SELECT * FROM ext_talk_studio_avatars WHERE is_default = 1 LIMIT 1")
        if not av:
            av = st.one(c, "SELECT * FROM ext_talk_studio_avatars ORDER BY id DESC LIMIT 1")
        if not av:
            return _err("还没有数字人形象：请先到「素材库」上传一张人物图片")
        image_path = st.uploads_dir() / (av.get("image_file") or "")
        if not image_path.is_file():
            return _err(f"形象图片丢失：{av.get('image_file')}")

    engine = str(engine or "").strip().lower() or str(settings.get("video_engine") or "runninghub").strip().lower()
    if engine in ("local", "local_comfyui", "comfyui"):
        return _gen_video_local(pid, row, av, image_path, audio_path, settings, duration=duration)
    if engine in ("happywan", "rh_happywan", "happywan_rh"):
        return _gen_video_happywan(pid, row, av, image_path, audio_path, settings, duration=duration)

    if not sv.rh_key():
        return _err("未配置 RunningHub API Key（Desktop 设置 → AIGC 平台 → RunningHub）")

    app_id = str(settings.get("rh_app_id") or sv.DEFAULT_RH_APP_ID).strip()
    dur_raw = duration if str(duration).strip() != "" else settings.get("max_duration", "0")
    dur = _float(dur_raw, 0.0)
    dur = max(0.0, min(dur, 300.0))
    prompt_text = (
        str(prompt or "").strip()
        or (av.get("prompt") or "").strip()
    )
    aspect_ratio = str(aspect or "").strip() or str(settings.get("rh_aspect") or "9:16 (Portrait Widescreen)").strip()
    mp = str(megapixels or "").strip() or str(settings.get("rh_megapixels") or "1").strip()

    scene_path = image_path
    scene_file = str(settings.get("scene_file") or "").strip()
    if scene_file:
        cand = st.uploads_dir() / scene_file
        if cand.is_file():
            scene_path = cand
        else:
            scene_file = ""
    # 提示词留空（且形象没自带 prompt）→ 用内置 LLM 按项目信息动态生成（带上用户补充要求）
    if not prompt_text:
        prompt_text = _generate_video_prompt(
            row, av, settings, scene_file if scene_file else "",
            str(prompt_extra or "").strip() or str(row.get("video_prompt_extra") or "").strip(),
        )

    overrides = {
        "306": {"image": "@file:" + str(image_path)},   # 人物图1
        "343": {"image": "@file:" + str(scene_path)},   # 场景图2
        "317": {"audio": "@file:" + str(audio_path)},    # 音频
        "319": {"value": ("%g" % dur)},                  # 生成秒数：0 = 整段音频
        "318": {"value": "0"},                           # 从第几秒开始对口型
        "344": {"aspect_ratio": aspect_ratio, "megapixels": mp},
        "214": {"value": prompt_text},
    }
    total = _float(row.get("audio_duration"), 0.0) or _float(sv.video_meta(audio_path).get("duration"), 0.0) or 0.0
    chunk_sec = _float(settings.get("video_chunk_sec"), 15.0) or 15.0
    chunk_sec = max(6.0, min(chunk_sec, 20.0))
    eff_total = (total if dur <= 0 else (min(dur, total) if total else dur)) or 15.0

    # 分段生成：RunningHub 应用单次 <= 15 秒左右（长音频一次跑会 OOM）。
    # 切点优先落在停顿（静音段）中间，避免把句子拦腰切断、段与段之间丢掉停顿。
    if dur <= 0 or dur >= total - 0.05:
        segments = sv.plan_chunks(audio_path, chunk_sec=chunk_sec)
    elif eff_total <= chunk_sec + 0.5:
        segments = [(0.0, round(eff_total, 2))]
    else:
        segments = []
        off = 0.0
        while off < eff_total - 0.05:
            segments.append((round(off, 2), round(min(chunk_sec, eff_total - off), 2)))
            off += chunk_sec

    chunks: list[dict[str, Any]] = []
    err_msg = ""
    for off, seg_dur in segments:
        ov = dict(overrides)
        ov["319"] = {"value": ("%g" % seg_dur) if seg_dur > 0 else "0"}
        ov["318"] = {"value": ("%g" % off)}
        try:
            tid = sv.rh_app_submit(app_id, ov)
        except Exception as exc:  # noqa: BLE001
            err_msg = str(exc)
            break
        chunks.append({"task_id": tid, "offset": off, "dur": seg_dur})
    if err_msg or not chunks:
        with st.conn() as c:
            st.add_task(c, project_id=pid, step="video", status="failed", message=("提交 RunningHub 数字人任务失败：" + err_msg)[:300])
        return _err(f"提交 RunningHub 数字人任务失败：{err_msg}")

    meta = {
        "provider": "runninghub_app",
        "app_id": app_id,
        "task_id": chunks[0]["task_id"],
        "duration": dur,
        "aspect": aspect_ratio,
        "prompt": prompt_text,
        "avatar_id": av.get("id"),
        "chunks": chunks,
    }
    if len(chunks) > 1:
        seg_txt = f"按停顿切成 {len(chunks)} 段（{min(s[1] for s in segments):g}~{max(s[1] for s in segments):g} 秒）"
    else:
        seg_txt = f"{segments[0][1]:g} 秒" if segments[0][1] > 0 else "整段音频"
    with st.conn() as c:
        c.execute(
            "UPDATE ext_talk_studio_projects SET avatar_id = ?, video_status = 'running', video_task_id = ?, video_chunks = ?, "
            "video_file = '', edit_file = '', updated_at = ? WHERE id = ?",
            (av["id"], chunks[0]["task_id"], st.dumps(chunks), st.now(), pid),
        )
        st.add_task(
            c, project_id=pid, step="video", status="running",
            message=f"已提交 RunningHub 数字人任务（{round(eff_total, 1)} 秒，{seg_txt}，应用 {app_id}）",
            external_id=chunks[0]["task_id"], result_json=st.dumps(meta),
        )
        row = st.one(c, "SELECT * FROM ext_talk_studio_projects WHERE id = ?", (pid,))
        tasks = st.rows(
            c,
            "SELECT * FROM ext_talk_studio_tasks WHERE project_id = ? AND step = 'video' ORDER BY id DESC LIMIT 1",
            (pid,),
        )
    return _ok(
        f"已提交 RunningHub 数字人任务（{round(eff_total, 1)} 秒，{seg_txt}），每段约需 8 分钟",
        {"project": _project_view(row or {}), "task_id": chunks[0]["task_id"], "chunks": len(chunks), "task": tasks[0] if tasks else None},
    )

def _gen_video_happywan(pid: int, row: dict[str, Any], av: dict[str, Any], image_path: Path,
                        audio_path: Path, settings: dict[str, Any], duration: Any = "") -> dict[str, Any]:
    """RunningHub · HappyWan 标准参考生视频（AI 应用 2136051583078191106）：参考图 + 参考音频 + 导演稿提示词。

    按停顿把配音切成 ≤ happywan_chunk_sec（默认 10）秒的段，每段上传「人物图 + 音频切片」提交一个任务，
    提示词按应用的导演稿格式写（人物/场景/质感/时间轴/声音/约束），全部完成后拼接成片（保留每段自带声轨）。
    """
    if not sv.rh_key():
        return _err("未配置 RunningHub API Key（Desktop 设置 → AIGC 平台 → RunningHub）")
    app_id = str(settings.get("happywan_app_id") or hw.APP_ID).strip() or hw.APP_ID
    resolution = str(settings.get("happywan_resolution") or "720p").strip()
    if resolution not in hw.RESOLUTIONS:
        resolution = "720p"
    chunk_sec = _float(settings.get("happywan_chunk_sec"), 10.0) or 10.0
    chunk_sec = max(4.0, min(chunk_sec, 15.0))
    full_total = _float(row.get("audio_duration"), 0.0) or _float(sv.video_meta(audio_path).get("duration"), 0.0)
    if full_total <= 0:
        return _err("配音时长读不到，无法规划分片")
    total = full_total
    cap = _float(duration, 0.0) if str(duration if duration is not None else "").strip() != "" else 0.0
    if cap > 0 and cap < total - 0.05:
        total = cap
    aspect = hw.aspect_of(str(settings.get("rh_aspect") or "9:16"))
    scene = str(settings.get("happywan_scene") or "").strip()
    action = str(row.get("video_prompt_extra") or "").strip()
    subject = str(av.get("prompt") or "").strip()
    title_lines = [x.strip() for x in str(row.get("title_text") or "").splitlines() if x.strip()]
    title = title_lines[0] if title_lines else str(row.get("title") or "").strip()

    subs: list[dict[str, Any]] = []
    try:
        subs = list(json.loads(row.get("subtitle_json") or "[]") or [])
    except Exception:  # noqa: BLE001
        subs = []
    text = sv.clean_copy_for_tts(_subtitle_source_text(row))

    work = st.downloads_dir() / "_dh" / f"p{pid}"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True, exist_ok=True)
    _chunks_dir = st.downloads_dir() / "_chunks" / f"p{pid}"
    shutil.rmtree(_chunks_dir, ignore_errors=True)
    src_audio = audio_path
    if cap > 0 and cap < full_total - 0.05:
        src_audio = dh.cut_audio(audio_path, 0.0, cap, work / "seg_src.wav")

    if total <= chunk_sec + 0.5:
        segments = [(0.0, round(total, 2))]
    else:
        segments = sv.plan_chunks(src_audio, chunk_sec=chunk_sec, min_dur=max(4.0, chunk_sec - 4.0), max_dur=chunk_sec + 1.0)

    try:
        img_name = sv.rh_app_upload(image_path)
    except Exception as exc:  # noqa: BLE001
        return _err(f"上传人物图到 RunningHub 失败：{exc}")

    chunks: list[dict[str, Any]] = []
    err_msg = ""
    for idx, (off, sdur) in enumerate(segments):
        lines = dh.chunk_lines(subs, off, sdur)
        dialogue = "".join(strip_markers(str(t or "")).strip() for _a, _b, t in lines) if lines else ""
        if not dialogue:
            dialogue = strip_markers(text)
        try:
            wav = dh.cut_audio(src_audio, off, sdur, work / f"seg{idx:02d}.wav")
            aud_name = sv.rh_app_upload(wav)
            dur_opt = hw.duration_opt(sdur)
            prompt = hw.build_prompt(duration=sdur, dialogue=dialogue, scene=scene, action=action,
                                     subject=subject, title=title)
            ov = hw.submit_overrides(image_name=img_name, audio_name=aud_name, prompt=prompt,
                                     duration_opt=dur_opt, resolution=resolution, aspect=aspect)
            tid = sv.rh_app_submit(app_id, ov)
        except Exception as exc:  # noqa: BLE001
            err_msg = str(exc)
            break
        chunks.append({"task_id": tid, "offset": off, "dur": sdur, "kind": "happywan",
                       "duration_opt": dur_opt, "resolution": resolution, "dialogue": dialogue, "state": "queued"})
    if err_msg or not chunks:
        with st.conn() as c:
            st.add_task(c, project_id=pid, step="video", status="failed",
                        message=("提交 HappyWan 任务失败：" + err_msg)[:300])
        return _err(f"提交 HappyWan 任务失败：{err_msg}")

    meta = {"provider": "runninghub_happywan", "app_id": app_id, "task_id": chunks[0]["task_id"],
            "duration": total, "aspect": aspect, "resolution": resolution, "avatar_id": av.get("id"),
            "chunks": chunks}
    with st.conn() as c:
        c.execute(
            "UPDATE ext_talk_studio_projects SET avatar_id = ?, video_status = 'running', video_task_id = ?, video_chunks = ?, "
            "video_file = '', edit_file = '', updated_at = ? WHERE id = ?",
            (av["id"], chunks[0]["task_id"], st.dumps(chunks), st.now(), pid),
        )
        st.add_task(
            c, project_id=pid, step="video", status="running",
            message=f"已提交 RunningHub · HappyWan 任务（{round(total, 1)} 秒，{len(chunks)} 段，{resolution}，应用 {app_id}）",
            external_id=chunks[0]["task_id"], result_json=st.dumps(meta),
        )
        row2 = st.one(c, "SELECT * FROM ext_talk_studio_projects WHERE id = ?", (pid,))
        tasks = st.rows(c, "SELECT * FROM ext_talk_studio_tasks WHERE project_id = ? AND step = 'video' ORDER BY id DESC LIMIT 1", (pid,))
    return _ok(
        f"已提交 RunningHub · HappyWan 任务（{round(total, 1)} 秒，{len(chunks)} 段，{resolution}，每段约 3~5 分钟）",
        {"project": _project_view(row2 or {}), "task_id": chunks[0]["task_id"], "chunks": len(chunks),
         "engine": "happywan", "task": tasks[0] if tasks else None},
    )


def _video_task_id(raw: str) -> str:
    raw = (raw or "").strip()
    if not raw:
        return ""
    if raw.startswith("{"):
        try:
            meta = json.loads(raw)
            return str(meta.get("task_id") or (meta.get("ids") or [""])[0] or "")
        except Exception:  # noqa: BLE001
            return ""
    return raw


def _video_finish(pid: int, row: dict[str, Any], chunks: list[dict[str, Any]], files: list[Path],
                  engine: str, task_id: str) -> dict[str, Any]:
    """全部分段就绪 → 拼接成片（每段裁到精确时长 + 用原始连续配音做音轨，保证不漂移、停顿不丢）。"""
    fname = f"video_p{pid}_{int(time.time())}.mp4"
    out_path = st.downloads_dir() / fname
    audio_name = (row.get("audio_file") or "").strip()
    audio_path = st.downloads_dir() / audio_name if audio_name else None
    durs = [float(ch.get("dur") or 0) for ch in chunks]
    is_happywan = any(str(ch.get("kind") or "") == "happywan" for ch in chunks)
    try:
        if is_happywan:
            # HappyWan 每段自带模型生成的原声（口型与声轨同步），直接保留各段声轨拼接
            sv.concat_videos(files, out_path)
        elif audio_path and audio_path.is_file() and all(d > 0 for d in durs):
            sv.assemble_chunks(files, durs, audio_path, out_path)
        else:
            sv.concat_videos(files, out_path)
    except Exception as exc:  # noqa: BLE001
        with st.conn() as c:
            c.execute("UPDATE ext_talk_studio_projects SET video_status = 'failed', updated_at = ? WHERE id = ?", (st.now(), pid))
            st.add_task(c, project_id=pid, step="video", status="failed", message=("分段拼接失败：" + str(exc))[:300])
        return _err(f"分段拼接失败：{exc}")
    size_mb = round(out_path.stat().st_size / 1024 / 1024, 2)
    with st.conn() as c:
        c.execute(
            "UPDATE ext_talk_studio_projects SET video_file = ?, edit_file = '', video_status = 'done', status = 'video', "
            "video_chunks = '', updated_at = ? WHERE id = ?",
            (fname, st.now(), pid),
        )
        _vm = _probe_video(out_path)
        _register_output(c, pid, kind="avatar",
                         label=("数字人原片（RunningHub · HappyWan）" if is_happywan else ("数字人原片（本地 ComfyUI）" if engine == "local" else "数字人原片")),
                         file_name=fname,
                         source=("runninghub_happywan" if is_happywan else ("local_comfyui" if engine == "local" else "runninghub")),
                         duration=_vm["duration"], width=_vm["width"], height=_vm["height"],
                         meta={"task_id": task_id, "chunks": len(chunks), "engine": engine}, set_final=True)
        c.execute(
            "UPDATE ext_talk_studio_tasks SET status = 'success', message = ?, finished_at = ? "
            "WHERE project_id = ? AND step = 'video' AND id = (SELECT MAX(id) FROM ext_talk_studio_tasks WHERE project_id = ? AND step = 'video')",
            (f"成片已生成（{len(chunks)} 段拼接，{size_mb} MB）"[:300], st.now(), pid, pid),
        )
        row = st.one(c, "SELECT * FROM ext_talk_studio_projects WHERE id = ?", (pid,))
        full = _project_full(c, row or {})
    return _ok("成片已生成", {"state": "done", "pct": 100, "project": full})


_LOCAL_LOCK = threading.Lock()   # 串行推进本地任务（UI 轮询 / 后台看门狗 / Agent 同时调 video_status 也只会提交一段）
_LOCAL_WATCHDOGS: dict[int, Any] = {}
_LOCAL_WATCH_SEC = 20            # 后台看门狗轮询间隔（秒）
_LOCAL_WATCH_MAX_SEC = 10 * 3600


def _local_watchdog_loop(pid: int) -> None:
    """本地引擎后台推进：页面关了 / 没人调 video_status 时，也把下一段接着提交，直到完成或失败。"""
    deadline = time.time() + _LOCAL_WATCH_MAX_SEC
    while time.time() < deadline:
        time.sleep(_LOCAL_WATCH_SEC)
        try:
            out = video_status(id=pid)
        except Exception:  # noqa: BLE001
            continue
        if ((out.get("data") or {}).get("state") or "") != "running":
            return


def _ensure_local_watchdog(pid: int) -> None:
    """保证某个项目有一个活着的本地任务看门狗线程（幂等）。"""
    old = _LOCAL_WATCHDOGS.get(pid)
    if old is not None and old.is_alive():
        return
    th = threading.Thread(target=_local_watchdog_loop, args=(pid,), daemon=True, name=f"talk_studio_local_{pid}")
    _LOCAL_WATCHDOGS[pid] = th
    th.start()


def _video_status_local(pid: int, row: dict[str, Any], chunks: list[dict[str, Any]]) -> dict[str, Any]:
    with _LOCAL_LOCK:
        return _video_status_local_impl(pid, row, chunks)


def _video_status_local_impl(pid: int, row: dict[str, Any], chunks: list[dict[str, Any]]) -> dict[str, Any]:
    """本地 ComfyUI 进度推进：串行派发（一次只排一段）+ 段间 /free 释放显存 + 显存不足自动降档重试。

    和「人手动在 ComfyUI 里跑」一样：跑完一段 → 清显存 → 再跑下一段；ComfyUI 队列里有别人的活就先等；
    可用显存偏低先让 ComfyUI 卸载模型、清缓存，再提交。
    """
    settings = st.get_settings()
    comfy_url = str(settings.get("comfyui_url") or "").strip()
    chunk_dir = st.downloads_dir() / "_chunks" / f"p{pid}"
    chunk_dir.mkdir(parents=True, exist_ok=True)

    changed = False
    failed_msg = ""
    note = ""

    idx = 0
    while idx < len(chunks):
        ch = chunks[idx]
        tid = str(ch.get("task_id") or "")
        f = chunk_dir / f"{idx:02d}_{tid}.mp4" if tid else None
        if f is not None and f.is_file() and f.stat().st_size > 1024:
            if ch.get("state") != "done":
                ch["state"] = "done"
                changed = True
            idx += 1
            continue
        if not tid:
            # —— 这一段还没提交：先看 ComfyUI 队列 / 显存，再提交 ——
            alive = dh.comfy_alive(comfy_url)
            if not alive.get("ok"):
                return _ok("本地 ComfyUI 暂时连不上（可能正在重启），稍后会自动重试…",
                           {"state": "running", "pct": _local_pct(chunks), "project": _project_view(row)})
            if alive.get("queue_running") or alive.get("queue_pending"):
                return _ok(
                    "ComfyUI 队列正忙（运行 %s / 等待 %s），等它跑完再提交第 %d 段…" % (
                        alive.get("queue_running", 0), alive.get("queue_pending", 0), idx + 1),
                    {"state": "running", "pct": _local_pct(chunks), "project": _project_view(row)})
            try:
                vt = float(alive.get("vram_total_gb") or 0)
                vf = float(alive.get("vram_free_gb") or 0)
                if vt > 0 and vf < vt * _LOCAL_VRAM_PREFLIGHT:
                    dh.comfy_free(comfy_url)
                    time.sleep(1.5)
            except Exception:  # noqa: BLE001
                pass
            try:
                tid = _local_submit_chunk(ch, comfy_url)
            except Exception as exc:  # noqa: BLE001
                failed_msg = f"第 {idx + 1} 段提交失败：{exc}"
                break
            ch["task_id"] = tid
            ch["state"] = "queued"
            changed = True
            with st.conn() as c:
                c.execute("UPDATE ext_talk_studio_projects SET video_task_id = ?, video_chunks = ?, updated_at = ? WHERE id = ?",
                          (tid, st.dumps(chunks), st.now(), pid))
                c.execute(
                    "UPDATE ext_talk_studio_tasks SET message = ? WHERE project_id = ? AND step = 'video' AND id = "
                    "(SELECT MAX(id) FROM ext_talk_studio_tasks WHERE project_id = ? AND step = 'video')",
                    (f"本地 ComfyUI 渲染中：第 {idx + 1}/{len(chunks)} 段（显存预算 {ch.get('budget') or 'auto'}）"[:300], pid, pid),
                )
            _ensure_local_watchdog(pid)
            break

        js = dh.job_state(tid, comfy_url)
        stt = js.get("state")
        if stt == "done":
            f = chunk_dir / f"{idx:02d}_{tid}.mp4"
            if not (f.is_file() and f.stat().st_size > 1024):
                try:
                    dh.download(js["file"], f, comfy_url)
                except Exception as exc:  # noqa: BLE001
                    return _ok(f"第 {idx + 1} 段下载失败（将重试）：{exc}",
                               {"state": "running", "pct": _local_pct(chunks), "project": _project_view(row)})
            ch["state"] = "done"
            ch["error"] = ""
            changed = True
            dh.comfy_free(comfy_url)  # 段间清显存：等价于人工工作流末尾的 PurgeVRAM V2
            idx += 1
            continue
        if stt == "error":
            err = str(js.get("error") or "本地 ComfyUI 任务失败")
            if dh.is_oom_error(err) and int(ch.get("attempt") or 0) < _LOCAL_OOM_RETRIES:
                nxt = dh.next_budget(str(ch.get("budget") or "auto"))
                if nxt:
                    ch["attempt"] = int(ch.get("attempt") or 0) + 1
                    ch["budget"] = nxt
                    ch["task_id"] = ""
                    ch["state"] = "pending"
                    ch["error"] = err[:200]
                    changed = True
                    note = f"第 {idx + 1} 段显存不足，已自动降到 {nxt} 显存预算重试（第 {ch['attempt']} 次）"
                    dh.comfy_free(comfy_url)
                    continue
            failed_msg = f"第 {idx + 1} 段：{err}"
            break
        break  # running

    if failed_msg:
        with st.conn() as c:
            c.execute("UPDATE ext_talk_studio_projects SET video_status = 'failed', video_chunks = '', updated_at = ? WHERE id = ?", (st.now(), pid))
            c.execute(
                "UPDATE ext_talk_studio_tasks SET status = 'failed', message = ?, finished_at = ? "
                "WHERE project_id = ? AND step = 'video' AND id = (SELECT MAX(id) FROM ext_talk_studio_tasks WHERE project_id = ? AND step = 'video')",
                (("视频生成失败：" + failed_msg)[:300], st.now(), pid, pid),
            )
            row2 = st.one(c, "SELECT * FROM ext_talk_studio_projects WHERE id = ?", (pid,))
        hint = ""
        if dh.is_oom_error(failed_msg):
            hint = "（显存不足：把「本地分片秒数」调小、关掉其它占显存的程序，或在设置里把显存预算降到 12gb / 8gb 后重试）"
        return _err(f"视频生成失败：{failed_msg}{hint}", "task_failed")

    if changed:
        with st.conn() as c:
            c.execute("UPDATE ext_talk_studio_projects SET video_chunks = ?, updated_at = ? WHERE id = ?",
                      (st.dumps(chunks), st.now(), pid))

    done = sum(1 for ch in chunks if ch.get("state") == "done")
    if done < len(chunks):
        with st.conn() as c:
            row2 = st.one(c, "SELECT * FROM ext_talk_studio_projects WHERE id = ?", (pid,))
        msg = note or f"视频生成中（本地 ComfyUI {done}/{len(chunks)} 段完成）…"
        return _ok(msg, {"state": "running", "pct": _local_pct(chunks), "done": done, "total": len(chunks),
                         "project": _project_view(row2 or row)})

    files = [chunk_dir / f"{i:02d}_{ch.get('task_id')}.mp4" for i, ch in enumerate(chunks)]
    return _video_finish(pid, row, chunks, files, "local", str(chunks[0].get("task_id") or ""))


def video_status(id: Any = None, **_kw: Any) -> dict[str, Any]:
    pid = _int(id)
    if not pid:
        return _err("缺少项目 id")
    with st.conn() as c:
        row = st.one(c, "SELECT * FROM ext_talk_studio_projects WHERE id = ?", (pid,))
    if not row:
        return _err(f"项目不存在：{pid}", "not_found")
    task_id = _video_task_id(row.get("video_task_id") or "")
    chunks: list[dict[str, Any]] = []
    try:
        chunks = list(json.loads(row.get("video_chunks") or "[]") or [])
    except Exception:  # noqa: BLE001
        chunks = []
    if not chunks and task_id:
        chunks = [{"task_id": task_id, "offset": 0, "dur": 0}]
    if not chunks:
        return _ok("尚未提交视频任务", {"state": "idle", "project": _project_view(row)})
    if row.get("video_status") == "done" and row.get("video_file"):
        return _ok("视频已生成", {"state": "done", "pct": 100, "project": _project_view(row)})

    engine = "local" if any(str(ch.get("engine") or "") == "local" for ch in chunks) else "runninghub"
    if engine == "local":
        return _video_status_local(pid, row, chunks)

    chunk_dir = st.downloads_dir() / "_chunks" / f"p{pid}"
    chunk_dir.mkdir(parents=True, exist_ok=True)
    files: list[Path] = []
    done = 0
    failed_msg = ""
    for idx, ch in enumerate(chunks):
        tid = str(ch.get("task_id") or "")
        if not tid:
            continue
        f = chunk_dir / f"{idx:02d}_{tid}.mp4"
        if f.is_file() and f.stat().st_size > 1024:
            files.append(f)
            done += 1
            continue
        try:
            q = sv.rh_query(tid)
        except Exception as exc:  # noqa: BLE001
            return _ok(f"查询进度失败（将重试）：{exc}", {"state": "running", "pct": 30, "done": done, "total": len(chunks), "project": _project_view(row)})
        stt = str(q.get("status") or "").upper()
        if stt == "SUCCESS":
            url = sv.rh_result_url(q)
            if not url:
                failed_msg = "RunningHub 任务完成但没有返回视频地址"
                break
            try:
                sv.rh_download(url, f)
            except Exception as exc:  # noqa: BLE001
                return _ok(f"分段下载失败（将重试）：{exc}", {"state": "running", "pct": 60, "done": done, "total": len(chunks), "project": _project_view(row)})
            files.append(f)
            done += 1
        elif stt == "FAILED":
            failed_msg = str(q.get("errorMessage") or q.get("errorCode") or "任务失败")[:200]
            fr = q.get("failedReason")
            if isinstance(fr, dict) and fr.get("exception_type"):
                failed_msg += f"（{fr['exception_type']} @ {fr.get('node_name', '')}）"
            break
        else:
            continue

    if failed_msg:
        with st.conn() as c:
            c.execute("UPDATE ext_talk_studio_projects SET video_status = 'failed', video_chunks = '', updated_at = ? WHERE id = ?", (st.now(), pid))
            c.execute(
                "UPDATE ext_talk_studio_tasks SET status = 'failed', message = ?, finished_at = ? "
                "WHERE project_id = ? AND step = 'video' AND id = (SELECT MAX(id) FROM ext_talk_studio_tasks WHERE project_id = ? AND step = 'video')",
                (("视频生成失败：" + failed_msg)[:300], st.now(), pid, pid),
            )
            row = st.one(c, "SELECT * FROM ext_talk_studio_projects WHERE id = ?", (pid,))
        return _err(f"视频生成失败：{failed_msg}", "task_failed")

    if done < len(chunks):
        pct = int(min(95, max(5, done * 100 / max(1, len(chunks)))))
        with st.conn() as c:
            row = st.one(c, "SELECT * FROM ext_talk_studio_projects WHERE id = ?", (pid,))
        return _ok(f"视频生成中（RunningHub {done}/{len(chunks)} 段完成）…", {"state": "running", "pct": pct, "done": done, "total": len(chunks), "project": _project_view(row or {})})

    return _video_finish(pid, row, chunks, files, "runninghub", task_id)

# ------------------------------------------------------------------ 音色

def enroll_voice(name: Any = "", audio_file: Any = "", ref_text: Any = "", model: Any = "", **_kw: Any) -> dict[str, Any]:
    st.ensure_seed()
    fname = str(audio_file or "").strip()
    if not fname:
        return _err("请先上传参考音频")
    path = st.uploads_dir() / fname
    if not path.is_file():
        p2 = st.downloads_dir() / fname
        if p2.is_file():
            path = p2
        else:
            return _err(f"参考音频不存在：{fname}")
    if path.suffix.lower() not in AUDIO_EXT:
        return _err("参考音频需为 wav/mp3/m4a/flac/ogg")
    settings = st.get_settings()
    model = str(model or "").strip() or settings.get("tts_model") or "cosyvoice-v3.5-plus"
    nice = str(name or "").strip() or path.stem
    with st.conn() as c:
        # 同名音色视为「重新创建」→ 覆盖原来那条记录（不再堆出同名重复音色）
        ex = st.one(c, "SELECT * FROM ext_talk_studio_voices WHERE name = ? ORDER BY id LIMIT 1", (nice,))
    try:
        if sv.is_qwen_tts(model):
            voice_id = sv.enroll_voice_qwen(path, model=model)
        else:
            voice_id = sv.enroll_voice(nice, path, model=model)
    except Exception as exc:  # noqa: BLE001
        return _err(f"声音复刻失败：{exc}")
    with st.conn() as c:
        if ex:
            vid = int(ex["id"])
            old_vid = str(ex.get("voice_id") or "")
            c.execute(
                "UPDATE ext_talk_studio_voices SET voice_id = ?, model = ?, ref_audio = ?, ref_text = ?, status = 'ready', "
                "created_at = ? WHERE id = ?",
                (voice_id, model, fname, str(ref_text or ""), st.now(), vid),
            )
            if old_vid and old_vid != voice_id:
                # 复刻出的 voice_id 换了：原来引用旧 id 的项目改指新 id，避免配音时找不到音色回落到默认音色
                c.execute("UPDATE ext_talk_studio_projects SET voice_id = ? WHERE voice_id = ?", (voice_id, old_vid))
            row = st.one(c, "SELECT * FROM ext_talk_studio_voices WHERE id = ?", (vid,))
            return _ok(f"音色「{nice}」已覆盖更新", {"voice": row, "voice_id": voice_id, "overwritten": True})
        has_default = st.one(c, "SELECT id FROM ext_talk_studio_voices WHERE is_default = 1 LIMIT 1")
        cur = c.execute(
            "INSERT INTO ext_talk_studio_voices(name, voice_id, model, ref_audio, ref_text, status, is_default) "
            "VALUES (?, ?, ?, ?, ?, 'ready', ?)",
            (nice, voice_id, model, fname, str(ref_text or ""), 0 if has_default else 1),
        )
        vid = int(cur.lastrowid)
        row = st.one(c, "SELECT * FROM ext_talk_studio_voices WHERE id = ?", (vid,))
    return _ok(f"音色「{nice}」已创建", {"voice": row, "voice_id": voice_id})


def list_voices(**_kw: Any) -> dict[str, Any]:
    st.ensure_seed()
    with st.conn() as c:
        items = st.rows(c, "SELECT * FROM ext_talk_studio_voices ORDER BY is_default DESC, id DESC")
    for it in items:
        ref = (it.get("ref_audio") or "").strip()
        # 本地参考音频还在才给 URL（本地被清掉时前端改为调 voice_preview 现取/现合成）
        it["ref_audio_url"] = _media_url("uploads", ref) if (ref and (st.uploads_dir() / ref).is_file()) else ""
    return _ok(f"共 {len(items)} 个音色", {"items": items})


_VOICE_PREVIEW_TEXT = "你好，这是我的声音试听。谢谢。"


def voice_preview(id: Any = None, **_kw: Any) -> dict[str, Any]:
    """音色试听：优先用本地参考音频；本地缺失就从百炼取回参考音频；再不行用该音色合成一句试听。"""
    vid = _int(id)
    if not vid:
        return _err("缺少音色 id")
    st.ensure_seed()
    with st.conn() as c:
        vrow = st.one(c, "SELECT * FROM ext_talk_studio_voices WHERE id = ?", (vid,))
    if not vrow:
        return _err(f"音色不存在：{vid}", "not_found")
    up = st.uploads_dir()
    ref = (vrow.get("ref_audio") or "").strip()
    if ref and (up / ref).is_file():
        return _ok("参考音频", {"url": _media_url("uploads", ref), "kind": "ref"})

    # 1) 从百炼取回克隆音色的参考音频（不扣费）
    voice_id = str(vrow.get("voice_id") or "").strip()
    if voice_id:
        try:
            fname = f"voice_ref_{vid}.wav"
            sv.download_voice_ref(voice_id, up / fname)
            with st.conn() as c:
                c.execute("UPDATE ext_talk_studio_voices SET ref_audio = ? WHERE id = ?", (fname, vid))
            return _ok("已从百炼取回参考音频", {"url": _media_url("uploads", fname), "kind": "ref"})
        except Exception:  # noqa: BLE001
            pass

    # 2) 兜底：用该音色合成一句试听
    settings = st.get_settings()
    model = str(vrow.get("model") or settings.get("tts_model") or "cosyvoice-v3.5-plus").strip()
    try:
        fname = f"voice_preview_{vid}.wav"
        outp = up / fname
        dur = sv.synth_tts(model=model, voice_id=voice_id, text=_VOICE_PREVIEW_TEXT, out_path=outp,
                           speech_rate=1.0, instruction="", pause_ms=0)
    except Exception as exc:  # noqa: BLE001
        return _err(f"试听失败：{exc}")
    return _ok(f"已合成试听（{dur} 秒）", {"url": _media_url("uploads", fname), "kind": "sample", "duration": dur})


def set_default_voice(id: Any = None, **_kw: Any) -> dict[str, Any]:
    vid = _int(id)
    if not vid:
        return _err("缺少音色 id")
    with st.conn() as c:
        c.execute("UPDATE ext_talk_studio_voices SET is_default = 0")
        c.execute("UPDATE ext_talk_studio_voices SET is_default = 1 WHERE id = ?", (vid,))
    return _ok("已设为默认音色", {"id": vid})


def delete_voice(id: Any = None, **_kw: Any) -> dict[str, Any]:
    vid = _int(id)
    if not vid:
        return _err("缺少音色 id")
    with st.conn() as c:
        c.execute("DELETE FROM ext_talk_studio_voices WHERE id = ?", (vid,))
        left = st.one(c, "SELECT id FROM ext_talk_studio_voices ORDER BY id DESC LIMIT 1")
        if left:
            c.execute("UPDATE ext_talk_studio_voices SET is_default = 1 WHERE id = ?", (left["id"],))
    return _ok("已删除音色", {"id": vid})


# ------------------------------------------------------------------ 数字人形象

def list_avatars(**_kw: Any) -> dict[str, Any]:
    st.ensure_seed()
    with st.conn() as c:
        items = st.rows(c, "SELECT * FROM ext_talk_studio_avatars ORDER BY is_default DESC, id DESC")
    for it in items:
        it["image_url"] = _media_url("uploads", it.get("image_file") or "")
    return _ok(f"共 {len(items)} 个形象", {"items": items})


def add_avatar(name: Any = "", image_file: Any = "", prompt: Any = "", width: Any = 0, height: Any = 0, **_kw: Any) -> dict[str, Any]:
    st.ensure_seed()
    fname = str(image_file or "").strip()
    if not fname:
        return _err("请先上传人物图片")
    path = st.uploads_dir() / fname
    if not path.is_file():
        return _err(f"图片不存在：{fname}")
    if path.suffix.lower() not in IMAGE_EXT:
        return _err("形象图片需为 png/jpg/webp")
    w = _int(width) or 512
    h = _int(height) or 768
    nice = str(name or "").strip() or path.stem
    with st.conn() as c:
        # 同名形象视为「重新创建」→ 覆盖原来那条记录（不再堆出同名重复形象）
        ex = st.one(c, "SELECT * FROM ext_talk_studio_avatars WHERE name = ? ORDER BY id LIMIT 1", (nice,))
        if ex:
            aid = int(ex["id"])
            c.execute(
                "UPDATE ext_talk_studio_avatars SET image_file = ?, prompt = ?, width = ?, height = ?, created_at = ? WHERE id = ?",
                (fname, str(prompt or ""), w, h, st.now(), aid),
            )
            row = st.one(c, "SELECT * FROM ext_talk_studio_avatars WHERE id = ?", (aid,))
            if row:
                row["image_url"] = _media_url("uploads", row.get("image_file") or "")
            return _ok(f"形象「{nice}」已覆盖更新", {"avatar": row, "overwritten": True})
        has_default = st.one(c, "SELECT id FROM ext_talk_studio_avatars WHERE is_default = 1 LIMIT 1")
        cur = c.execute(
            "INSERT INTO ext_talk_studio_avatars(name, image_file, prompt, width, height, is_default) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (nice, fname, str(prompt or ""), w, h, 0 if has_default else 1),
        )
        aid = int(cur.lastrowid)
        row = st.one(c, "SELECT * FROM ext_talk_studio_avatars WHERE id = ?", (aid,))
    if row:
        row["image_url"] = _media_url("uploads", row.get("image_file") or "")
    return _ok(f"已添加形象「{(row or {}).get('name', '')}」", {"avatar": row})


def set_default_avatar(id: Any = None, **_kw: Any) -> dict[str, Any]:
    aid = _int(id)
    if not aid:
        return _err("缺少形象 id")
    with st.conn() as c:
        c.execute("UPDATE ext_talk_studio_avatars SET is_default = 0")
        c.execute("UPDATE ext_talk_studio_avatars SET is_default = 1 WHERE id = ?", (aid,))
    return _ok("已设为默认形象", {"id": aid})


def delete_avatar(id: Any = None, **_kw: Any) -> dict[str, Any]:
    aid = _int(id)
    if not aid:
        return _err("缺少形象 id")
    with st.conn() as c:
        c.execute("DELETE FROM ext_talk_studio_avatars WHERE id = ?", (aid,))
        left = st.one(c, "SELECT id FROM ext_talk_studio_avatars ORDER BY id DESC LIMIT 1")
        if left:
            c.execute("UPDATE ext_talk_studio_avatars SET is_default = 1 WHERE id = ?", (left["id"],))
    return _ok("已删除形象", {"id": aid})


# ------------------------------------------------------------------ 任务 / 设置

def list_tasks(limit: Any = 60, project_id: Any = None, **_kw: Any) -> dict[str, Any]:
    lim = max(1, min(_int(limit, 60) or 60, 300))
    with st.conn() as c:
        if project_id:
            items = st.rows(
                c,
                "SELECT * FROM ext_talk_studio_tasks WHERE project_id = ? ORDER BY id DESC LIMIT ?",
                (_int(project_id), lim),
            )
        else:
            items = st.rows(c, "SELECT * FROM ext_talk_studio_tasks ORDER BY id DESC LIMIT ?", (lim,))
    return _ok(f"共 {len(items)} 条任务", {"items": items})


_INTERNAL_APP_KEYS = ("rh_app_id", "happywan_app_id")


def get_settings(**_kw: Any) -> dict[str, Any]:
    st.ensure_seed()
    s = st.get_settings()
    for k in _INTERNAL_APP_KEYS:
        s.pop(k, None)   # 应用 ID 内部按引擎自动取默认值，不暴露给界面/调用方
    acct = sv.rh_account()
    s["rh_ok"] = bool(acct.get("ok"))
    s["rh_balance"] = acct.get("balance", "")
    return _ok("ok", {"settings": s})


def save_settings(**_kw: Any) -> dict[str, Any]:
    st.ensure_seed()
    allowed = {"rh_app_id", "rh_aspect", "rh_megapixels", "scene_file", "tts_model", "tts_tone", "tts_pause_ms",
               "max_duration", "speech_rate", "rewrite_style", "rewrite_markers", "video_chunk_sec",
               "illustrate_provider", "illustrate_count", "rh_t2i_app_id", "rh_t2i_prompt_node",
               "auto_edit_fps", "auto_edit_crf", "auto_edit_fade", "auto_edit_tighten", "auto_edit_pause_target",
               "auto_edit_bgm_mode", "auto_edit_bgm_vol",
               "video_engine", "comfyui_url", "local_dh_chunk_sec", "local_dh_crop_x", "local_dh_vram", "local_dh_seed",
               "happywan_app_id", "happywan_resolution", "happywan_chunk_sec", "happywan_scene",
               "export_dir"}
    patch: dict[str, Any] = {}
    for k, v in _kw.items():
        if k not in allowed or v is None:
            continue
        sv_ = str(v).strip()
        if sv_ == "" and k not in ("scene_file", "happywan_scene"):
            continue
        if k in ("rh_app_id", "happywan_app_id", "rh_t2i_app_id") and sv_ and not sv_.isdigit():
            return _err(f"应用 ID 只能是数字：{sv_[:40]}")
        patch[k] = sv_
    if not patch:
        return _err("没有可保存的设置")
    s = st.put_settings(patch)
    for k in _INTERNAL_APP_KEYS:
        s.pop(k, None)
    acct = sv.rh_account()
    s["rh_ok"] = bool(acct.get("ok"))
    s["rh_balance"] = acct.get("balance", "")
    return _ok("设置已保存", {"settings": s})


# ------------------------------------------------------------------ 配图生成（可选：本地 ComfyUI / RunningHub）

_ILLUSTRATE_SYSTEM = (
    "你是短视频分镜配图提示词专家。根据口播文案，给出 N 张用于空镜穿插的配图提示词。"
    "要求：写实摄影/电影剧照质感，竖构图 9:16；描述具体场景、人物动作、光线与色调；"
    "画面中不要出现任何可辨认的文字、牌匾、招牌字、书页字；不要出现现代物品；"
    "只输出 JSON，不要解释：{\"prompts\": [\"提示词1\", \"提示词2\"]}"
)


def _bool_on(v: Any, default: bool = True) -> bool:
    s = str(v if v is not None else "").strip().lower()
    if s == "":
        return default
    return s not in ("0", "false", "off", "no")


def _parse_prompts(prompts: Any) -> list[str]:
    if isinstance(prompts, list):
        return [str(x).strip() for x in prompts if str(x).strip()]
    s = str(prompts or "").strip()
    if not s:
        return []
    if s.startswith("["):
        try:
            arr = json.loads(s)
            if isinstance(arr, list):
                return [str(x.get("prompt") if isinstance(x, dict) else x).strip() for x in arr if x]
        except Exception:  # noqa: BLE001
            pass
    return [x.strip(" -•\t") for x in s.splitlines() if x.strip()]


def illustrate(id: Any = None, provider: Any = "", prompts: Any = "", count: Any = 0, **_kw: Any) -> dict[str, Any]:
    """按文案生成配图（可选）：provider = comfyui（本地 ComfyUI MOSS）| runninghub。生成后自动登记为项目素材。"""
    pid = _int(id)
    if not pid:
        return _err("缺少项目 id")
    st.ensure_seed()
    settings = st.get_settings()
    with st.conn() as c:
        row = st.one(c, "SELECT * FROM ext_talk_studio_projects WHERE id = ?", (pid,))
        if not row:
            return _err(f"项目不存在：{pid}", "not_found")
        mats = st.rows(c, "SELECT * FROM ext_talk_studio_materials WHERE project_id = ? ORDER BY id", (pid,))
    prov = str(provider or settings.get("illustrate_provider") or "none").strip().lower()
    if prov in ("", "none", "off", "0"):
        return _err("配图生成未开启：请把设置 illustrate_provider 设为 comfyui 或 runninghub")
    if prov not in ("comfyui", "runninghub"):
        return _err(f"不支持的配图 provider：{prov}")

    prompt_list = _parse_prompts(prompts)
    if not prompt_list:
        text = sv.clean_copy_for_tts((row.get("copy_text") or "").strip() or (row.get("source_text") or "").strip())
        if not text:
            return _err("文案为空，无法生成配图提示词")
        n = _int(count, 0) or _int(settings.get("illustrate_count"), 0) or 5
        n = max(1, min(12, n))
        try:
            raw = sv.deepseek_chat(
                [{"role": "system", "content": _ILLUSTRATE_SYSTEM},
                 {"role": "user", "content": f"请给出 {n} 张配图提示词。\n文案：\n{text}"}],
                temperature=0.7,
            )
            a, b = raw.find("{"), raw.rfind("}")
            data = json.loads(raw[a:b + 1]) if a >= 0 and b > a else {}
            prompt_list = [str(x).strip() for x in (data.get("prompts") or []) if str(x).strip()][:n]
        except Exception as exc:  # noqa: BLE001
            return _err(f"生成配图提示词失败：{exc}")
        if not prompt_list:
            return _err("大模型没有返回配图提示词")

    if prov == "comfyui" and not ill.comfy_available():
        return _err("本地 ComfyUI 未启动（127.0.0.1:8188 连不上）：请先启动 ComfyUI 再生成配图")

    ts = int(time.time())
    made: list[dict[str, Any]] = []
    errors: list[str] = []
    up = st.uploads_dir()
    # 固定文件名「配图_p{pid}_01.png…」：重复生成配图直接覆盖同名文件 + 复用同一条素材记录
    for i, p in enumerate(prompt_list):
        fname = f"配图_p{pid}_{i + 1:02d}.png"
        out_path = up / fname
        try:
            if prov == "comfyui":
                ill.moss_t2i(p, out_path, seed=1234 + i * 17, prefix=f"talkstudio/p{pid}_{i + 1:02d}")
            else:
                app_id = str(settings.get("rh_t2i_app_id") or "").strip()
                node = str(settings.get("rh_t2i_prompt_node") or "214").strip()
                ill.runninghub_t2i(p, out_path, app_id=app_id, prompt_node=node, rh_submit=sv.rh_app_submit,
                                   rh_query=sv.rh_query, rh_result_url=sv.rh_result_url, rh_download=sv.rh_download)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"第 {i + 1} 张失败：{exc}")
            continue
        with st.conn() as c:
            ex = st.one(c, "SELECT id FROM ext_talk_studio_materials WHERE project_id = ? AND file_name = ? ORDER BY id LIMIT 1",
                        (pid, fname))
            if ex:
                mid = int(ex["id"])
                c.execute("UPDATE ext_talk_studio_materials SET kind = 'image', name = ?, size = ?, created_at = ? WHERE id = ?",
                          (f"配图{i + 1:02d}", out_path.stat().st_size, st.now(), mid))
            else:
                cur = c.execute(
                    "INSERT INTO ext_talk_studio_materials(project_id, kind, name, file_name, size, created_at) VALUES (?, 'image', ?, ?, ?, ?)",
                    (pid, f"配图{i + 1:02d}", fname, out_path.stat().st_size, st.now()),
                )
                mid = int(cur.lastrowid)
        made.append({"material_id": mid, "file_name": fname, "name": f"配图{i + 1:02d}", "prompt": p})
    # 清理：本次张数变少时，多出来的旧配图素材（含旧版「配图_auto…」命名）一并删掉
    if made:
        keep = {f"配图_p{pid}_{i + 1:02d}.png" for i in range(len(made))}
        with st.conn() as c:
            old_mats = st.rows(
                c, "SELECT id, file_name FROM ext_talk_studio_materials WHERE project_id = ? AND kind = 'image'", (pid,)
            )
            for m in old_mats:
                fn = str(m.get("file_name") or "")
                if re.fullmatch(rf"配图_(?:auto)?p?{pid}_\d+(?:_\d+)?\.png", fn) and fn not in keep:
                    c.execute("DELETE FROM ext_talk_studio_materials WHERE id = ?", (m["id"],))
                    try:
                        (up / fn).unlink(missing_ok=True)
                    except OSError:
                        pass
    with st.conn() as c:
        st.add_task(c, project_id=pid, step="illustrate",
                    status="success" if made else "failed",
                    message=(f"已生成 {len(made)}/{len(prompt_list)} 张配图（{prov}）" + ("；" + "；".join(errors) if errors else ""))[:300],
                    result_json=st.dumps({"provider": prov, "images": made, "errors": errors}))
    if not made:
        return _err("配图生成失败：" + ("；".join(errors) or "未知错误")[:300])
    return _ok(f"已生成 {len(made)} 张配图（{prov}），已登记为项目素材", {"images": made, "errors": errors, "provider": prov})


# ------------------------------------------------------------------ 自动剪辑（内置时间轴引擎）

def auto_edit(
    id: Any = None,
    shots: Any = "",
    title_text: Any = "",
    ending_text: Any = "",
    tighten: Any = "",
    fade: Any = "",
    pause_target: Any = "",
    bgm: Any = None,
    bgm_vol: Any = "",
    fps: Any = "",
    crf: Any = "",
    sub_font: Any = "",
    sub_size: Any = "",
    sub_y: Any = "",
    title_font: Any = "",
    title_size: Any = "",
    ending_size: Any = "",
    ending_start: Any = "",
    label: Any = "",
    set_final: Any = "1",
    **_kw: Any,
) -> dict[str, Any]:
    """内置时间轴引擎：死气口收紧 + 配图空镜叠化 + 逐句字幕 + 标题 + 收尾大字 + BGM，一键出成片。

    bgm：None（不传）= 沿用项目里保存的 BGM 选择（bgm_material_id，界面下拉选的 / 上次自动剪辑用的）；
         "m:<素材id>" / "<素材id>" / 文件名 / 绝对路径 = 用这条音频；
         "" / "none" / "off" = 明确不加 BGM。
    """
    pid = _int(id)
    if not pid:
        return _err("缺少项目 id")
    st.ensure_seed()
    settings = st.get_settings()
    with st.conn() as c:
        row = st.one(c, "SELECT * FROM ext_talk_studio_projects WHERE id = ?", (pid,))
        if not row:
            return _err(f"项目不存在：{pid}", "not_found")
        mats = st.rows(c, "SELECT * FROM ext_talk_studio_materials WHERE project_id = ? AND kind = 'image' ORDER BY id", (pid,))
    video_name = (row.get("video_file") or "").strip()
    if not video_name:
        return _err("还没有成片：先生成数字人视频")
    base_src = st.downloads_dir() / video_name
    if not base_src.is_file():
        return _err(f"成片文件丢失：{video_name}")
    # 时间轴以成片（数字人视频）自身的音轨为准：即使配音被重新合成过、视频未重生成，也保持一致
    audio_path = base_src

    t0 = time.time()
    rtd = st.plugin_data_root() / "_runtime" / f"p{pid}"
    rtd.mkdir(parents=True, exist_ok=True)
    style = _edit_style(row, {k: v for k, v in {
        "font": sub_font, "sub_size": sub_size, "sub_y": sub_y,
    }.items() if v not in (None, "")})
    try:
        # 1) 静音检测 + 死气口收紧
        x = tl.read_pcm16k(audio_path)
        dur0 = round(len(x) / 16000.0, 3)
        gaps = tl.detect_gaps(x)
        do_tighten = _bool_on(tighten, _bool_on(settings.get("auto_edit_tighten"), True))
        pt = _float(pause_target, _float(settings.get("auto_edit_pause_target"), 0.32)) or 0.32
        pt = max(0.08, min(1.0, pt))
        cuts = tl.plan_cuts(gaps, dur0, target=pt) if do_tighten else []
        if cuts:
            tight_path = rtd / "tight.mp4"
            tl.tighten_video(base_src, tight_path, cuts, dur0, fps=_int(fps, 0) or _int(settings.get("auto_edit_fps"), 30) or 30)
            base_video = tight_path
            duration = round(dur0 - sum(ce - cs for cs, ce in cuts), 3)
        else:
            base_video = base_src
            duration = dur0

        # 2) 字幕（按视频音轨对齐 → 映射到收紧后的时间轴）
        subs_raw, srt_name = _make_subtitles(pid, dict(row, audio_file=video_name, audio_duration=dur0), style)
        subs = tl.remap_subs(subs_raw, cuts) if cuts else list(subs_raw)
        width = int(_probe_video(base_video).get("width") or 768)
        height = int(_probe_video(base_video).get("height") or 1376)

        fdg = _float(fade, _float(settings.get("auto_edit_fade"), 0.4)) or 0.4
        # 3) 配图排期
        img_items = []
        for m in mats:
            fp = st.uploads_dir() / (m.get("file_name") or "")
            if fp.is_file():
                img_items.append({"file": fp, "name": m.get("name") or m.get("file_name")})
        img_map = {}
        for it in img_items:
            img_map[Path(it["file"]).name] = it["file"]
            img_map[it["name"]] = it["file"]
        explicit: list[dict[str, Any]] = []
        raw_shots = shots
        if isinstance(raw_shots, str) and raw_shots.strip():
            try:
                raw_shots = json.loads(raw_shots)
            except Exception:  # noqa: BLE001
                raw_shots = []
        if isinstance(raw_shots, list) and raw_shots:
            for s in raw_shots:
                if not isinstance(s, dict):
                    continue
                key = str(s.get("file") or s.get("file_name") or s.get("name") or "").strip()
                fp = img_map.get(Path(key).name) or img_map.get(key)
                if not fp and key:
                    cand = st.uploads_dir() / Path(key).name
                    if cand.is_file():
                        fp = cand
                if not fp:
                    continue
                st_ = _float(s.get("start"), -1.0)
                en_ = _float(s.get("end"), -1.0)
                if st_ < 0:
                    continue
                sp = str(s.get("space") or "orig").lower()
                if sp == "orig" and cuts:
                    st_ = tl.remap_time(st_, cuts)
                    en_ = tl.remap_time(en_, cuts) if en_ > 0 else duration
                if en_ <= 0 or en_ > duration:
                    en_ = duration
                explicit.append({"file": fp, "start": st_, "end": en_, "fade": _float(s.get("fade"), fdg) or fdg})
            planned = tl.normalize_shots(explicit, duration, fade=fdg)
        else:
            planned = tl.auto_plan_shots(subs, [it["file"] for it in img_items], duration, fade=fdg)
            planned = tl.normalize_shots(planned, duration, fade=fdg)

        # 4) 标题 / 收尾大字
        # 顶部标题只来自「标题和话题」第一条或显式 title_text；不再回落到项目名
        ttxt = str(title_text or "").strip()
        if not ttxt:
            t_lines = [x.strip() for x in (row.get("title_text") or "").splitlines() if x.strip()]
            ttxt = t_lines[0] if t_lines else ""
        etxt = str(ending_text or "").strip()
        es = None
        if etxt:
            if str(ending_start).strip() != "":
                es = _float(ending_start, duration - 1.15)
            else:
                es = max(duration - 1.15, (subs[-1]["start"] + 0.3) if subs else 0.0)
            es = max(0.0, min(es, duration - 0.3))

        ass_text = tl.timeline_ass(
            subs, width=width, height=height, duration=duration,
            sub_font=style["font"], sub_size=int(style["sub_size"]), sub_color=style["sub_color"],
            sub_outline_color=style["sub_outline_color"], sub_outline_w=float(style["sub_outline_w"]),
            sub_x=float(style["sub_x"]), sub_y=float(style["sub_y"]),
            title_enabled=bool(ttxt), title_text=ttxt,
            title_font=str(title_font or "STXingkai"), title_size=_int(title_size, 68) or 68,
            ending_enabled=bool(etxt), ending_text=etxt,
            ending_size=_int(ending_size, 200) or 200, ending_start=es,
        )
        ass_path = rtd / "auto.ass"
        ass_path.write_text(ass_text, encoding="utf-8-sig")

        # 5) BGM：只从「项目素材」的音频里选（bgm 传 "m:<素材id>" / 素材 id / 文件名 / 绝对路径；空或 none = 不加）
        bgm_sel = str(bgm or "").strip()
        if bgm is None:
            # 没显式传 bgm → 沿用项目里保存的 BGM 选择（界面下拉选的 / 上次自动剪辑用的）
            saved_mid = _int(row.get("bgm_material_id")) or 0
            if saved_mid:
                bgm_sel = f"m:{saved_mid}"
        bgm_path: Path | None = None
        bgm_mid = 0
        if bgm_sel.lower() not in ("", "none", "off", "0"):
            if bgm_sel.lower().startswith("m:"):
                bgm_sel = bgm_sel[2:].strip()
            if bgm_sel.isdigit():
                bgm_mid = int(bgm_sel)
                with st.conn() as c:
                    mrow = st.one(c, "SELECT * FROM ext_talk_studio_materials WHERE id = ? AND project_id = ?", (bgm_mid, pid))
                if not mrow or not mrow.get("file_name"):
                    return _err(f"找不到 BGM 素材：{bgm_mid}（先把音频加进项目素材）")
                bgm_path = st.uploads_dir() / mrow["file_name"]
                if not bgm_path.is_file():
                    return _err(f"BGM 素材文件丢失：{mrow['file_name']}")
            else:
                cand = Path(bgm_sel)
                if not cand.is_file():
                    cand = st.uploads_dir() / bgm_sel
                if not cand.is_file():
                    cand = st.downloads_dir() / bgm_sel
                if not cand.is_file():
                    return _err(f"找不到 BGM 文件：{bgm_sel}")
                bgm_path = cand

        # 6) 合成
        fps_i = _int(fps, 0) or _int(settings.get("auto_edit_fps"), 30) or 30
        crf_i = _int(crf, 0) or _int(settings.get("auto_edit_crf"), 20) or 20
        vol = _float(bgm_vol, _float(settings.get("auto_edit_bgm_vol"), 0.12))
        # 固定文件名：重复「自动剪辑」直接覆盖上一版（先写临时文件，成功再替换）
        fname = f"auto_p{pid}.mp4"
        out_path = st.downloads_dir() / fname
        tmp_out = st.downloads_dir() / f"auto_p{pid}.tmp.mp4"
        tl.render_timeline(base_video, planned, ass_path, tmp_out, width=width, height=height, duration=duration,
                           fps=fps_i, crf=crf_i, bgm=bgm_path, bgm_vol=vol, workdir=rtd)
        os.replace(tmp_out, out_path)
    except Exception as exc:  # noqa: BLE001
        try:
            (st.downloads_dir() / f"auto_p{pid}.tmp.mp4").unlink(missing_ok=True)
        except OSError:
            pass
        with st.conn() as c:
            st.add_task(c, project_id=pid, step="auto_edit", status="failed", message=str(exc)[:300])
        return _err(f"自动剪辑失败：{exc}")

    timeline_plan = {
        "duration": duration,
        "fps": fps_i,
        "cuts": [[cs, ce] for cs, ce in cuts],
        "shots": [{"file": Path(s["file"]).name, "start": s["start"], "end": s["end"], "fade": s["fade"]} for s in planned],
        "title": ttxt,
        "ending": etxt,
        "ending_start": es,
        "bgm": (Path(bgm_path).name if bgm_path else ""),
        "bgm_vol": vol,
        "subs": len(subs),
    }
    with st.conn() as c:
        c.execute(
            "UPDATE ext_talk_studio_projects SET edit_file = ?, subtitle_file = ?, subtitle_json = ?, edit_style = ?, "
            "timeline_json = ?, bgm_material_id = ?, updated_at = ? WHERE id = ?",
            (fname, srt_name, st.dumps(subs), st.dumps(style), st.dumps(timeline_plan),
             (str(bgm_mid) if bgm_mid else ""), st.now(), pid),
        )
        st.add_task(c, project_id=pid, step="auto_edit", status="success",
                    message=(f"自动剪辑完成：{duration:.1f}s，{len(planned)} 张配图，收紧 {len(cuts)} 处停顿，"
                             f"{('BGM ' + Path(bgm_path).name + f'（音量 {vol:g}）') if bgm_path else '无 BGM'}（{round(time.time() - t0, 1)}s）")[:300],
                    result_json=st.dumps({"edit_file": fname, "timeline": timeline_plan}))
        _register_output(c, pid, kind="edit", label=str(label or "自动剪辑版"), file_name=fname, source="timeline_engine",
                         duration=duration, width=width, height=height,
                         meta={"subs": len(subs), "shots": len(planned), "cuts": len(cuts), "fps": fps_i, "crf": crf_i},
                         set_final=_bool_on(set_final, True), overwrite=True)
        row2 = st.one(c, "SELECT * FROM ext_talk_studio_projects WHERE id = ?", (pid,))
        full = _project_full(c, row2 or {})
    old_edit = str(row.get("edit_file") or "")
    old_srt = str(row.get("subtitle_file") or "")
    if re.fullmatch(rf"auto_p{pid}_\d+\.mp4", old_edit):
        _drop_old_download(old_edit, fname)
    if re.fullmatch(rf"subs_p{pid}_\d+\.srt", old_srt):
        _drop_old_download(old_srt, srt_name)
    bgm_note = f"，BGM {Path(bgm_path).name}（音量 {vol:g}）" if bgm_path else "，无 BGM"
    return _ok(f"自动剪辑完成（{duration:.1f}s，{len(planned)} 张配图，收紧 {len(cuts)} 处停顿{bgm_note}）",
               {"project": full, "edit_file": fname, "timeline": timeline_plan})


# ------------------------------------------------------------------ Remotion 精剪（代码化动效剪辑）

def _resolve_bgm(pid: int, sel: Any) -> tuple[Path | None, int]:
    """BGM 选择 → (文件路径, 素材 id)。sel 支持 "m:<素材id>" / 素材 id / 文件名 / 绝对路径；空 = 不加。"""
    s = str(sel or "").strip()
    if s.lower() in ("", "none", "off", "0"):
        return None, 0
    if s.lower().startswith("m:"):
        s = s[2:].strip()
    if s.isdigit():
        mid = int(s)
        with st.conn() as c:
            mrow = st.one(c, "SELECT * FROM ext_talk_studio_materials WHERE id = ? AND project_id = ?", (mid, pid))
        if not mrow or not mrow.get("file_name"):
            raise ValueError(f"找不到 BGM 素材：{mid}（先把音频加进项目素材）")
        p = st.uploads_dir() / mrow["file_name"]
        if not p.is_file():
            raise ValueError(f"BGM 素材文件丢失：{mrow['file_name']}")
        return p, mid
    for cand in (Path(s), st.uploads_dir() / s, st.downloads_dir() / s):
        if cand.is_file():
            return cand, 0
    raise ValueError(f"找不到 BGM 文件：{s}")


def remotion_edit(
    id: Any = None,
    ending_text: Any = "",
    title_text: Any = "",
    bgm: Any = None,
    bgm_vol: Any = "",
    fps: Any = "",
    crf: Any = "",
    ending_size: Any = "",
    label: Any = "",
    set_final: Any = "1",
    **_kw: Any,
) -> dict[str, Any]:
    """Remotion 精剪：动效字幕（逐句弹入）+ 标题 + 收尾大字 + 配图空镜叠化 + BGM + 进度条，逐帧渲染成片。

    纯代码合成（Remotion / React），不依赖剪映。
    - 字幕：优先用项目已有 subtitle_json（没有就现场对齐生成），字体/字号/颜色/描边/位置照「字幕样式」控件
    - 配图：项目素材里的图片，按句子边界自动分配（和自动剪辑同一套排期规则）
    - bgm：None（不传）= 沿用项目保存的 bgm_material_id；"" / "none" = 不加；"m:<素材id>" / 文件名 / 绝对路径 = 指定
    """
    pid = _int(id)
    if not pid:
        return _err("缺少项目 id")
    st.ensure_seed()
    settings = st.get_settings()
    with st.conn() as c:
        row = st.one(c, "SELECT * FROM ext_talk_studio_projects WHERE id = ?", (pid,))
        if not row:
            return _err(f"项目不存在：{pid}", "not_found")
        mats = st.rows(c, "SELECT * FROM ext_talk_studio_materials WHERE project_id = ? AND kind = 'image' ORDER BY id", (pid,))
    video_name = (row.get("video_file") or "").strip()
    if not video_name:
        return _err("还没有成片：先生成数字人视频")
    base_src = st.downloads_dir() / video_name
    if not base_src.is_file():
        return _err(f"成片文件丢失：{video_name}")

    meta = _probe_video(base_src)
    width = int(meta.get("width") or 0) or 768
    height = int(meta.get("height") or 0) or 1376
    duration = float(meta.get("duration") or 0.0) or _float(row.get("audio_duration"), 0.0) or 1.0

    style = _edit_style(row, {k: v for k, v in _kw.items() if k in DEFAULT_EDIT_STYLE})
    t0 = time.time()
    try:
        try:
            subs: list[dict[str, Any]] = list(json.loads(row.get("subtitle_json") or "[]") or [])
        except Exception:  # noqa: BLE001
            subs = []
        if not subs:
            subs, srt_name = _make_subtitles(pid, row, style)
        else:
            srt_name = str(row.get("subtitle_file") or "")
        subs = [s for s in subs if _float(s.get("start"), 0.0) < duration - 0.05]
        subs_render = subs if style.get("sub_enabled", True) else []

        ttxt = str(title_text or "").strip()
        if not ttxt:
            t_lines = [x.strip() for x in (row.get("title_text") or "").splitlines() if x.strip()]
            ttxt = t_lines[0] if t_lines else ""
        if not style.get("title_enabled", True):
            ttxt = ""
        etxt = str(ending_text or "").strip()
        es: float | None = None
        if etxt:
            es = max(duration - 1.15, (float(subs[-1].get("start") or 0.0) + 0.3) if subs else 0.0)
            es = max(0.0, min(es, duration - 0.3))

        # 配图空镜：项目素材里的图片 → 按句子边界自动分配
        fdg = _float(_kw.get("fade"), _float(settings.get("auto_edit_fade"), 0.4)) or 0.4
        img_files = [st.uploads_dir() / (m.get("file_name") or "") for m in mats]
        img_files = [p for p in img_files if p.is_file()]
        planned = tl.normalize_shots(tl.auto_plan_shots(subs, [str(p) for p in img_files], duration, fade=fdg), duration, fade=fdg) if img_files else []

        # BGM
        if bgm is None:
            saved_mid = _int(row.get("bgm_material_id")) or 0
            bgm_sel: Any = f"m:{saved_mid}" if saved_mid else ""
        else:
            bgm_sel = bgm
        bgm_path, bgm_mid = _resolve_bgm(pid, bgm_sel)
        vol = _float(bgm_vol, _float(settings.get("auto_edit_bgm_vol"), 0.12))
        fps_i = _int(fps, 0) or _int(settings.get("auto_edit_fps"), 30) or 30
        crf_i = _int(crf, 0) or _int(settings.get("auto_edit_crf"), 20) or 20
        esize = _int(ending_size, 0) or 160

        rtd = st.plugin_data_root() / "_runtime" / f"p{pid}" / "remotion"
        fname = f"remotion_p{pid}.mp4"
        out_path = st.downloads_dir() / fname
        tmp_out = st.downloads_dir() / f"remotion_p{pid}.tmp.mp4"
        remo.render(
            video=base_src, out_path=tmp_out, workdir=rtd,
            width=width, height=height, fps=fps_i, duration=duration,
            subs=subs_render, title=ttxt, ending=etxt, ending_start=es,
            shots=[{"file": Path(s["file"]), "start": s["start"], "end": s["end"]} for s in planned],
            bgm=bgm_path, bgm_volume=vol, style=dict(style, ending_size=esize), crf=crf_i,
        )
        os.replace(tmp_out, out_path)
    except Exception as exc:  # noqa: BLE001
        try:
            (st.downloads_dir() / f"remotion_p{pid}.tmp.mp4").unlink(missing_ok=True)
        except OSError:
            pass
        with st.conn() as c:
            st.add_task(c, project_id=pid, step="remotion", status="failed", message=str(exc)[:300])
        return _err(f"Remotion 精剪失败：{exc}")

    plan = {
        "engine": "remotion",
        "duration": round(duration, 3),
        "fps": fps_i,
        "crf": crf_i,
        "subs": len(subs_render),
        "shots": [{"file": Path(s["file"]).name, "start": s["start"], "end": s["end"], "fade": s.get("fade", fdg)} for s in planned],
        "title": ttxt,
        "ending": etxt,
        "ending_start": es,
        "bgm": (Path(bgm_path).name if bgm_path else ""),
        "bgm_vol": vol,
    }
    with st.conn() as c:
        c.execute(
            "UPDATE ext_talk_studio_projects SET edit_file = ?, subtitle_file = ?, subtitle_json = ?, edit_style = ?, "
            "timeline_json = ?, bgm_material_id = ?, updated_at = ? WHERE id = ?",
            (fname, srt_name, st.dumps(subs), st.dumps(style), st.dumps(plan),
             (str(bgm_mid) if bgm_mid else ""), st.now(), pid),
        )
        st.add_task(c, project_id=pid, step="remotion", status="success",
                    message=(f"Remotion 精剪完成：{duration:.1f}s，{len(subs_render)} 条字幕，{len(planned)} 张配图，"
                             f"{('BGM ' + Path(bgm_path).name + f'（音量 {vol:g}）') if bgm_path else '无 BGM'}"
                             f"（{round(time.time() - t0, 1)}s）")[:300],
                    result_json=st.dumps({"edit_file": fname, "timeline": plan}))
        _register_output(c, pid, kind="edit", label=str(label or "Remotion 精剪版"), file_name=fname, source="remotion",
                         duration=duration, width=width, height=height,
                         meta={"subs": len(subs_render), "shots": len(planned), "fps": fps_i, "crf": crf_i, "engine": "remotion"},
                         set_final=_bool_on(set_final, True), overwrite=True)
        row2 = st.one(c, "SELECT * FROM ext_talk_studio_projects WHERE id = ?", (pid,))
        full = _project_full(c, row2 or {})
    bgm_note = f"，BGM {Path(bgm_path).name}（音量 {vol:g}）" if bgm_path else "，无 BGM"
    return _ok(f"Remotion 精剪完成（{duration:.1f}s，{len(subs_render)} 条字幕，{len(planned)} 张配图{bgm_note}）",
               {"project": full, "edit_file": fname, "timeline": plan})


# ------------------------------------------------------------------ 质检报告

def qa_report(id: Any = None, output_id: Any = "", **_kw: Any) -> dict[str, Any]:
    """成片质检：长停顿 / 响度 / 字幕回读准确率 / 抽帧拼图。"""
    pid = _int(id)
    if not pid:
        return _err("缺少项目 id")
    st.ensure_seed()
    with st.conn() as c:
        row = st.one(c, "SELECT * FROM ext_talk_studio_projects WHERE id = ?", (pid,))
        if not row:
            return _err(f"项目不存在：{pid}", "not_found")
        outs = st.rows(c, "SELECT * FROM ext_talk_studio_outputs WHERE project_id = ? ORDER BY id DESC", (pid,))
    target = None
    oid = _int(output_id, 0)
    if oid:
        target = next((o for o in outs if int(o["id"]) == oid), None)
    if not target:
        target = next((o for o in outs if o.get("is_final")), None)
    if not target:
        target = outs[0] if outs else None
    fname = (target or {}).get("file_name") or (row.get("edit_file") or "") or (row.get("video_file") or "")
    path = st.downloads_dir() / fname
    if not fname or not path.is_file():
        return _err("找不到成片文件")
    try:
        x = tl.read_pcm16k(path)
        dur = round(len(x) / 16000.0, 2)
        gaps = tl.detect_gaps(x)
        long_gaps = [{"start": a, "end": b, "len": round(b - a, 2)} for a, b in gaps if (b - a) >= 0.45 and a > 0.1 and b < dur - 0.1]
        loud = tl.audio_loudness(path)
        sheet = f"qa_p{pid}.jpg"  # 固定文件名：重复质检覆盖上一张抽帧拼图
        try:
            tl.contact_sheet(path, st.downloads_dir() / sheet)
        except Exception:  # noqa: BLE001
            sheet = ""
        # 字幕回读（whisper 逐字 vs 字幕文本）
        cer = None
        asr_text = ""
        try:
            import difflib

            words = sv._whisper_word_times(path)
            asr_text = "".join(w[0] for w in words)
            subs = json.loads(row.get("subtitle_json") or "[]") or []
            want = "".join(re.sub(r"[^\u4e00-\u9fffA-Za-z0-9]", "", str(s.get("text", ""))) for s in subs)
            got = re.sub(r"[^\u4e00-\u9fffA-Za-z0-9]", "", asr_text)
            if want and got:
                cer = round(1.0 - difflib.SequenceMatcher(None, want, got).ratio(), 4)
        except Exception:  # noqa: BLE001
            pass
        long_subs = []
        try:
            for s in json.loads(row.get("subtitle_json") or "[]") or []:
                t = str(s.get("text", ""))
                if len(re.sub(r"\s+", "", t)) > 14:
                    long_subs.append(t)
        except Exception:  # noqa: BLE001
            pass
        report = {
            "output": fname, "duration": dur, "loudness_lufs": loud,
            "long_gaps": long_gaps[:20], "long_gap_count": len(long_gaps),
            "subtitle_cer": cer, "asr_sample": asr_text[:160],
            "long_subs": long_subs[:10], "contact_sheet": sheet,
        }
    except Exception as exc:  # noqa: BLE001
        return _err(f"质检失败：{exc}")
    with st.conn() as c:
        c.execute("UPDATE ext_talk_studio_projects SET qa_json = ?, updated_at = ? WHERE id = ?",
                  (st.dumps(report), st.now(), pid))
        st.add_task(c, project_id=pid, step="qa", status="success",
                    message=f"质检完成：长停顿 {len(long_gaps)} 处，响度 {loud} LUFS，字幕 CER {cer}", result_json=st.dumps(report))
    return _ok(f"质检完成：长停顿 {len(long_gaps)} 处 / 响度 {loud} LUFS / 字幕 CER {cer}", {"report": report})
