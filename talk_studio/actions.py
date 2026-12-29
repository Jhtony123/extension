"""talk_studio actions：口播工作台全部业务动作（UI 与 Agent 共用）。

每个 action 返回标准结果协议：{ok, status, summary, data, error}
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import storage as st
import services as sv
import timeline as tl
import illustrate as ill
import local_dh as dh
import happywan as hw
import remotion_edit as remo
import storyboard as sb
import llm_skills as ls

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


def _est_price_per_sec() -> float:
    """按当前视频引擎取预估单价（元/秒）。"""
    settings = st.get_settings()
    engine = str(settings.get("video_engine") or "").strip()
    if engine == "local_comfyui":
        return 0.0
    if engine == "happywan":
        res = str(settings.get("happywan_resolution") or "480p").strip() or "480p"
        return _float(settings.get(f"happywan_price_{res}"), hw.PRICE_PER_SEC.get(res, 0.38))
    return 0.055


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
    price = _est_price_per_sec()
    out["est_cost"] = round(est * price, 2) if est else 0.0
    # v0.23.0 分镜模式字段：gen_settings / script_json 存的是 JSON 字符串，这里解析成对象（空 = {} / None）
    try:
        out["gen_settings"] = json.loads(row.get("gen_settings") or "{}") or {}
    except Exception:  # noqa: BLE001
        out["gen_settings"] = {}
    try:
        out["script"] = json.loads(row["script_json"]) if str(row.get("script_json") or "").strip() else None
    except Exception:  # noqa: BLE001
        out["script"] = None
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
    raw = str(row.get("analysis_json") or "").strip()
    if raw:
        try:
            out["analysis"] = json.loads(raw)
        except Exception:  # noqa: BLE001
            out["analysis"] = None
    else:
        out["analysis"] = None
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


def _shots_for(c: Any, pid: int) -> list[dict[str, Any]]:
    """分镜模式的镜头行（shots 表 → script.shots[] 同构对象，带生成状态）。"""
    rs = st.rows(c, "SELECT * FROM ext_talk_studio_shots WHERE project_id = ? ORDER BY idx, id", (pid,))
    return [sb.shot_from_row(r) for r in rs]


def _project_full(c: Any, row: dict[str, Any]) -> dict[str, Any]:
    """项目 + 素材 + 成片版本（供 get_project / 各 action 返回）。"""
    out = _project_view(row)
    if not row.get("id"):
        out["materials"], out["outputs"], out["final_output"], out["final_url"], out["final_label"] = [], [], None, "", ""
        out["shots"], out["segs"] = [], []
        return out
    out["materials"] = _materials_for(c, int(row["id"]))
    out["outputs"] = _outputs_for(c, int(row["id"]))
    out["shots"] = _shots_for(c, int(row["id"]))
    out["segs"] = _segs_for(c, int(row["id"]))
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


# ------------------------------------------------------------------ 环境检查

def check_env(**_kw: Any) -> dict[str, Any]:
    """环境检查（v0.32.0）：大模型 Key（deepseek）/ RunningHub Key 与余额 / Vision（百炼）Key。不再检查配音模型。"""
    st.ensure_seed()
    acct = sv.rh_account()
    data = {
        "deepseek_key": bool(sv.deepseek_key()),
        "rh_key": bool(sv.rh_key()),
        "rh_ok": bool(acct.get("ok")),
        "rh_balance": acct.get("balance", ""),
        "rh_message": acct.get("message", ""),
        "vision_key": bool(sv.dashscope_key()),
    }
    issues = []
    if not data["deepseek_key"]:
        issues.append("缺少大模型 Key（deepseek）")
    if not data["rh_key"]:
        issues.append("缺少 RunningHub Key")
    if not data["rh_ok"]:
        issues.append("RunningHub 不可用：" + str(data["rh_message"] or "未知"))
    if not data["vision_key"]:
        issues.append("缺少 Vision（百炼）Key")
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


PROJECT_MODES = ("monologue", "storyboard")


def create_project(source_text: Any = "", title: Any = "", materials: Any = None, mode: Any = "", **_kw: Any) -> dict[str, Any]:
    """新建项目。mode: storyboard（实拍分镜，v0.32.0 起默认）| monologue（旧口播项目，仅兼容打开）。"""
    st.ensure_seed()
    text = str(source_text or "").strip()
    md = str(mode or "").strip().lower()
    if md not in PROJECT_MODES:
        md = "storyboard"
    ttl = str(title or "").strip() or (text[:18] if text else ("\u672a\u547d\u540d\u5206\u955c" if md == "storyboard" else "\u672a\u547d\u540d\u53e3\u64ad"))
    with st.conn() as c:
        vrow = st.one(c, "SELECT voice_id FROM ext_talk_studio_voices WHERE is_default = 1 LIMIT 1")
        arow = st.one(c, "SELECT id FROM ext_talk_studio_avatars WHERE is_default = 1 LIMIT 1")
        cur = c.execute(
            "INSERT INTO ext_talk_studio_projects(title, source_text, voice_id, avatar_id, mode) VALUES (?, ?, ?, ?, ?)",
            (ttl, text, (vrow or {}).get("voice_id", ""), (arow or {}).get("id"), md),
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
        return _err("缺少项目 id")
    with st.conn() as c:
        c.execute("DELETE FROM ext_talk_studio_shots WHERE project_id = ?", (pid,))
        c.execute("DELETE FROM ext_talk_studio_materials WHERE project_id = ?", (pid,))
        c.execute("DELETE FROM ext_talk_studio_outputs WHERE project_id = ?", (pid,))
        c.execute("DELETE FROM ext_talk_studio_tasks WHERE project_id = ?", (pid,))
        c.execute("DELETE FROM ext_talk_studio_segs WHERE project_id = ?", (pid,))
        c.execute("DELETE FROM ext_talk_studio_projects WHERE id = ?", (pid,))
    return _ok(f"已删项目 #{pid}（仅清库，不动磁盘文件）", {"id": pid})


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


MATERIAL_CHANNELS = {"scene", "character", "bgm"}


def _norm_channel(channel: Any, kind: str = "") -> str:
    """素材通道归一（v0.29.0）：scene 场景照片 / character 角色图 / bgm BGM 音频。

    "" = 旧素材 / 普通素材：图片按 scene，其它按普通素材（不进任何分镜通道）。
    """
    ch = str(channel or "").strip().lower()
    if ch in ("char", "role", "角色"):
        ch = "character"
    if ch in ("music", "配乐", "背景音乐"):
        ch = "bgm"
    if ch in MATERIAL_CHANNELS:
        return ch
    return "scene" if kind == "image" else ""


def add_material(id: Any = None, file: Any = "", kind: Any = "", name: Any = "", channel: Any = "",
                 voice_id: Any = "", **_kw: Any) -> dict[str, Any]:
    """把一个已上传到 uploads 目录的文件登记为项目素材。

    channel（v0.29.0 分镜通道）：scene = 场景照片（图片默认）/ character = 角色图（四视图·形象照）/ bgm = BGM 音频；
    角色行可用 voice_id 绑定一个参考音频（ext_talk_studio_voices.voice_id，v0.32.0 起只是参考音频样本、不再合成）。
    """
    pid = _int(id)
    if not pid:
        return _err("缺少项目 id")
    fname = Path(str(file or "").strip()).name
    if not fname:
        return _err("缺少 file（uploads 里的文件名）")
    fp = st.uploads_dir() / fname
    if not fp.is_file():
        return _err(f"上传目录里找不到文件：{fname}")
    k = str(kind or "").strip().lower()
    if k not in MATERIAL_KINDS:
        k = _ext_kind(fname)
    ch = _norm_channel(channel, k)
    if ch == "character" and k != "image":
        return _err("角色通道只收图片（四视图 / 形象照）")
    if ch == "bgm" and k != "audio":
        return _err("BGM 通道只收音频文件（mp3 / wav / m4a）")
    vid = str(voice_id or "").strip() if ch == "character" else ""
    ttl = str(name or "").strip() or fname
    with st.conn() as c:
        if not st.one(c, "SELECT id FROM ext_talk_studio_projects WHERE id = ?", (pid,)):
            return _err(f"项目不存在：{pid}", "not_found")
        cur = c.execute(
            "INSERT INTO ext_talk_studio_materials(project_id, kind, name, file_name, size, channel, voice_id, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (pid, k, ttl, fname, fp.stat().st_size, ch, vid, st.now()),
        )
        mid = int(cur.lastrowid)
        c.execute("UPDATE ext_talk_studio_projects SET updated_at = ? WHERE id = ?", (st.now(), pid))
        item = st.one(c, "SELECT * FROM ext_talk_studio_materials WHERE id = ?", (mid,))
    return _ok(f"已添加素材：{ttl}", {"material": _material_view(item or {}), "id": mid})


def update_material(id: Any = None, material_id: Any = None, channel: Any = None, name: Any = None,
                    voice_id: Any = None, **_kw: Any) -> dict[str, Any]:
    """改素材通道 / 名称 / 角色绑定的参考音频（v0.29.0 分镜通道；v0.32.0 起音色＝参考音频样本）。

    - channel：scene 场景照片 / character 角色图 / bgm BGM；传 "" = 按类型回默认（图片→scene，其它→普通素材）。
    - voice_id：仅角色用；传 "" 解绑；必须是「参考音频」通道已经上传的参考音频记录。
    - 把素材移出 scene 通道会清掉它的素材卡（analysis_json / role），角色图不会被当场景参考。
    """
    pid = _int(id)
    mid = _int(material_id)
    if not pid or not mid:
        return _err("缺少 id / material_id")
    st.ensure_seed()
    with st.conn() as c:
        row = st.one(c, "SELECT * FROM ext_talk_studio_materials WHERE id = ? AND project_id = ?", (mid, pid))
        if not row:
            return _err(f"素材不存在：{mid}", "not_found")
        kind = str(row.get("kind") or "")
        sets: dict[str, Any] = {}
        if channel is not None:
            ch = _norm_channel(channel, kind)
            if ch == "character" and kind != "image":
                return _err("角色通道只收图片（四视图 / 形象照）")
            if ch == "bgm" and kind != "audio":
                return _err("BGM 通道只收音频文件（mp3 / wav / m4a）")
            old_ch = str(row.get("channel") or "").strip().lower() or ("scene" if kind == "image" else "")
            sets["channel"] = ch
            if ch != old_ch and ch != "scene":
                sets["analysis_json"] = ""
                sets["role"] = ""
        if voice_id is not None:
            vid = str(voice_id).strip()
            if vid:
                v = st.one(c, "SELECT id FROM ext_talk_studio_voices WHERE voice_id = ? LIMIT 1", (vid,))
                if not v:
                    return _err(f"参考音频不存在：{vid}（先在「参考音频」通道上传参考音频）")
            sets["voice_id"] = vid
        if name is not None:
            nm = re.sub(r"\s+", " ", str(name)).strip()[:80]
            if nm:
                sets["name"] = nm
        if not sets:
            return _err("没有可改的字段（channel / name / voice_id）")
        cols = ", ".join(f"{k} = ?" for k in sets)
        c.execute(f"UPDATE ext_talk_studio_materials SET {cols} WHERE id = ?", (*sets.values(), mid))
        item = st.one(c, "SELECT * FROM ext_talk_studio_materials WHERE id = ?", (mid,))
        c.execute("UPDATE ext_talk_studio_projects SET updated_at = ? WHERE id = ?", (st.now(), pid))
    return _ok("素材已更新", {"material": _material_view(item or {}), "id": mid})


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


def _invalidate_downstream(c: Any, pid: int) -> None:
    """文案变化后清空下游配音/成片字段，避免旧产物继续被当成有效。"""
    c.execute(
        "UPDATE ext_talk_studio_projects SET audio_file = '', audio_duration = 0, video_file = '', "
        "video_status = '', video_task_id = '', video_chunks = '', "
        "subtitle_file = '', subtitle_json = '', edit_file = '', timeline_json = '', updated_at = ? WHERE id = ?",
        (st.now(), pid),
    )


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
                invalidated = True
        args.extend([st.now(), pid])
        c.execute(f"UPDATE ext_talk_studio_projects SET {', '.join(sets)}, updated_at = ? WHERE id = ?", tuple(args))
        if invalidated:
            _invalidate_downstream(c, pid)
        row = st.one(c, "SELECT * FROM ext_talk_studio_projects WHERE id = ?", (pid,))
    return _ok("已保存" + ("（文案已改，配音/成片已清空，需重新生成）" if invalidated else ""), {"project": _project_view(row or {}), "invalidated": invalidated})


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

# 系统提示词已迁到 llm_skills/rewrite/SKILL.md（正文）+ variants/markers_on.md、markers_off.md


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
    old_copy = str(row.get("copy_text") or "").strip()
    if not src:
        return _err("原文案为空，请先粘贴参考文案或提取文案")
    settings = st.get_settings()
    style_key = str(style or settings.get("rewrite_style") or "natural").strip() or "natural"
    style_hint = _REWRITE_STYLES.get(style_key) or _REWRITE_STYLES["natural"]
    use_markers = _markers_enabled(markers if markers is not None else settings.get("rewrite_markers", "1"))
    sk = ls.compose("rewrite", variant=("markers_on" if use_markers else "markers_off"))
    sys_prompt = sk["system"]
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
            temperature=sk["temperature"],
            model=sk["model"] or None,
        )
    except Exception as exc:  # noqa: BLE001
        with st.conn() as c:
            st.add_task(c, project_id=pid, step="rewrite", status="failed", message=str(exc)[:300])
        return _err(f"文案改写失败：{exc}")
    text = text.strip().strip('"').strip("“”")
    if not text:
        return _err("大模型没有返回文案")
    invalidated = False
    with st.conn() as c:
        c.execute(
            "UPDATE ext_talk_studio_projects SET copy_text = ?, status = 'copy', updated_at = ? WHERE id = ?",
            (text, st.now(), pid),
        )
        if text.strip() != old_copy:
            _invalidate_downstream(c, pid)
            invalidated = True
        st.add_task(
            c, project_id=pid, step="rewrite", status="success",
            message=f"改写完成（{len(text)} 字，语气标记 {'开' if use_markers else '关'}，{round(time.time() - t0, 1)}s）",
            result_json=st.dumps({"skill": sk["tag"]}),
        )
        row = st.one(c, "SELECT * FROM ext_talk_studio_projects WHERE id = ?", (pid,))
    summary = f"文案已改写（{len(text)} 字）"
    if invalidated:
        summary += "（文案已改，配音/成片已清空）"
    return _ok(summary, {"project": _project_view(row or {}), "invalidated": invalidated})


# ------------------------------------------------------------------ 去 AI 味（humanizer-zh）

# 系统提示词已迁到 llm_skills/humanize/SKILL.md（humanizer-zh）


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
    old_copy = str(row.get("copy_text") or "").strip()
    if not src:
        return _err("还没有文案，先改写或粘贴文案")
    extra_txt = str(extra or "").strip()[:600]
    t0 = time.time()
    try:
        _sk = ls.compose("humanize")
        text = sv.deepseek_chat(
            [
                {"role": "system", "content": _sk["system"]},
                {"role": "user", "content": "请对下面这段口播文案做去 AI 味润色：\n" + src
                 + ("\n\n用户补充要求（在不违反铁律的前提下尽量满足）：" + extra_txt if extra_txt else "")},
            ],
            temperature=_sk["temperature"],
            model=_sk["model"] or None,
        )
    except Exception as exc:  # noqa: BLE001
        with st.conn() as c:
            st.add_task(c, project_id=pid, step="humanize", status="failed", message=str(exc)[:300])
        return _err(f"去 AI 味失败：{exc}")
    text = text.strip().strip('"').strip("“”")
    if not text:
        return _err("大模型没有返回文案")
    invalidated = False
    with st.conn() as c:
        c.execute(
            "UPDATE ext_talk_studio_projects SET copy_text = ?, status = 'copy', updated_at = ? WHERE id = ?",
            (text, st.now(), pid),
        )
        if text.strip() != old_copy:
            _invalidate_downstream(c, pid)
            invalidated = True
        st.add_task(
            c, project_id=pid, step="humanize", status="success",
            message=f"去 AI 味完成（{len(re.sub(r'\s+', '', strip_markers(text)))} 字，{round(time.time() - t0, 1)}s）",
            result_json=st.dumps({"skill": _sk["tag"]}),
        )
        row = st.one(c, "SELECT * FROM ext_talk_studio_projects WHERE id = ?", (pid,))
    summary = f"去 AI 味完成（{len(re.sub(r'\s+', '', strip_markers(text)))} 字）"
    if invalidated:
        summary += "（文案已改，配音/成片已清空）"
    return _ok(summary, {"project": _project_view(row or {}), "invalidated": invalidated})


# 系统提示词已迁到 llm_skills/titles/SKILL.md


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
        _sk = ls.compose("titles")
        raw = sv.deepseek_chat(
            [
                {"role": "system", "content": _sk["system"]},
                {"role": "user", "content": text[:2000] + ("\n\n用户补充要求（必须遵守）：" + extra_txt if extra_txt else "")},
            ],
            temperature=_sk["temperature"],
            model=_sk["model"] or None,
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
        st.add_task(c, project_id=pid, step="titles", status="success", message=f"生成 {len(titles)} 个标题 / {len(topics)} 个话题", result_json=st.dumps({"skill": _sk["tag"]}))
        row = st.one(c, "SELECT * FROM ext_talk_studio_projects WHERE id = ?", (pid,))
    return _ok(f"已生成 {len(titles)} 个标题、{len(topics)} 个话题", {"project": _project_view(row or {}), "titles": titles, "topics": topics})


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

# 系统提示词已迁到 llm_skills/video_prompt/SKILL.md（_VIDEO_PROMPT_FALLBACK 保留：LLM 失败兜底句）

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
        _sk = ls.compose("video_prompt")
        text = sv.deepseek_chat(
            [
                {"role": "system", "content": _sk["system"]},
                {"role": "user", "content": user_msg},
            ],
            temperature=_sk["temperature"],
            model=_sk["model"] or None,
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

    engine = happywan（默认，RunningHub HappyWan 参考生视频，480p ≈0.38 元/秒，按停顿分 ≤30 秒段）
           | runninghub（付费云应用，约 0.055 元/秒）
           | local_comfyui（本机 ComfyUI MiniMax H3 Tela R2V，0 费用，按停顿分片、每段约 13 分钟串行排队）。
    留空则用设置里的 video_engine（默认 happywan）。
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

    engine = str(engine or "").strip().lower() or str(settings.get("video_engine") or "happywan").strip().lower()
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
    """RunningHub · HappyWan 标准参考生视频（AI 应用 2136051583078191106）：参考图 + 参考音频 + HappyWan 高级公式提示词。

    按停顿把配音切成 ≤ happywan_chunk_sec（默认 30、上限 30）秒的段，每段上传「人物图 + 音频切片」提交一个任务，
    提示词按 douyin-daihuo-video 的 HappyWan 公式写（概要 / 参考素材绑定 / 整体设定 / 声音设定[BGM+环境底音] /
    分镜设计[台词「」+语气<>+音效{}] / 负向提示），全部完成后拼接成片（保留每段自带声轨）。默认 480p（≈0.38 元/秒）。
    """
    if not sv.rh_key():
        return _err("未配置 RunningHub API Key（Desktop 设置 → AIGC 平台 → RunningHub）")
    app_id = str(settings.get("happywan_app_id") or hw.APP_ID).strip() or hw.APP_ID
    resolution = str(settings.get("happywan_resolution") or hw.DEFAULT_RESOLUTION).strip()
    if resolution not in hw.RESOLUTIONS:
        resolution = hw.DEFAULT_RESOLUTION
    chunk_sec = _float(settings.get("happywan_chunk_sec"), float(hw.MAX_SEC)) or float(hw.MAX_SEC)
    chunk_sec = max(4.0, min(chunk_sec, float(hw.MAX_SEC)))   # 单段 ≤30 秒（45s 太慢不用）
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

    if total <= min(chunk_sec, float(hw.MAX_SEC)) + 0.01:
        segments = [(0.0, round(total, 2))]
    else:
        segments = sv.plan_chunks(src_audio, chunk_sec=chunk_sec,
                                  min_dur=max(4.0, round(chunk_sec * 0.5, 1)),
                                  max_dur=min(float(hw.MAX_SEC), chunk_sec + 1.0))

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
                                     subject=subject, title=title, aspect=aspect,
                                     bgm=str(settings.get("happywan_bgm") or ""),
                                     sfx=str(settings.get("happywan_sfx") or ""))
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
        f"已提交 RunningHub · HappyWan 任务（{round(total, 1)} 秒，{len(chunks)} 段，{resolution}，单段 ≤30 秒、时长越长越慢）",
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
    """上传参考音频（HappyWan 音色参考样本，v0.32.0：不再做音色克隆 / 不调百炼 TTS）。

    audio_file = 已上传到插件 uploads（或 downloads）目录的音频文件名；同名视为覆盖更新。
    voice_id 写 ref:<uuid>（仅作记录标识，不用于任何合成）；status=ready。
    """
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
    nice = str(name or "").strip() or path.stem
    voice_id = f"ref:{uuid.uuid4().hex[:12]}"
    with st.conn() as c:
        # 同名参考音频视为「重新创建」→ 覆盖原来那条记录（不再堆出同名重复记录）
        ex = st.one(c, "SELECT * FROM ext_talk_studio_voices WHERE name = ? ORDER BY id LIMIT 1", (nice,))
        if ex:
            vid = int(ex["id"])
            old_vid = str(ex.get("voice_id") or "")
            c.execute(
                "UPDATE ext_talk_studio_voices SET voice_id = ?, model = ?, ref_audio = ?, ref_text = ?, status = 'ready', "
                "created_at = ? WHERE id = ?",
                (voice_id, str(model or ""), fname, str(ref_text or ""), st.now(), vid),
            )
            if old_vid and old_vid != voice_id:
                c.execute("UPDATE ext_talk_studio_projects SET voice_id = ? WHERE voice_id = ?", (voice_id, old_vid))
                c.execute("UPDATE ext_talk_studio_materials SET voice_id = ? WHERE voice_id = ?", (voice_id, old_vid))
            row = st.one(c, "SELECT * FROM ext_talk_studio_voices WHERE id = ?", (vid,))
            return _ok(f"参考音频「{nice}」已覆盖更新", {"voice": row, "voice_id": voice_id, "overwritten": True})
        has_default = st.one(c, "SELECT id FROM ext_talk_studio_voices WHERE is_default = 1 LIMIT 1")
        cur = c.execute(
            "INSERT INTO ext_talk_studio_voices(name, voice_id, model, ref_audio, ref_text, status, is_default) "
            "VALUES (?, ?, ?, ?, ?, 'ready', ?)",
            (nice, voice_id, str(model or ""), fname, str(ref_text or ""), 0 if has_default else 1),
        )
        vid = int(cur.lastrowid)
        row = st.one(c, "SELECT * FROM ext_talk_studio_voices WHERE id = ?", (vid,))
    return _ok(f"参考音频「{nice}」已登记", {"voice": row, "voice_id": voice_id})


def list_voices(**_kw: Any) -> dict[str, Any]:
    st.ensure_seed()
    with st.conn() as c:
        items = st.rows(c, "SELECT * FROM ext_talk_studio_voices ORDER BY is_default DESC, id DESC")
    for it in items:
        ref = (it.get("ref_audio") or "").strip()
        # 本地参考音频还在才给 URL（本地缺失时前端调 voice_preview 会直接报错提示重新上传）
        it["ref_audio_url"] = _media_url("uploads", ref) if (ref and (st.uploads_dir() / ref).is_file()) else ""
    return _ok(f"共 {len(items)} 条参考音频", {"items": items})


def voice_preview(id: Any = None, **_kw: Any) -> dict[str, Any]:
    """参考音频试听（v0.32.0）：只返回本地参考音频的可播放 URL；本地文件缺失直接报错（不再合成试听）。"""
    vid = _int(id)
    if not vid:
        return _err("缺少参考音频 id")
    st.ensure_seed()
    with st.conn() as c:
        vrow = st.one(c, "SELECT * FROM ext_talk_studio_voices WHERE id = ?", (vid,))
    if not vrow:
        return _err(f"参考音频不存在：{vid}", "not_found")
    up = st.uploads_dir()
    ref = (vrow.get("ref_audio") or "").strip()
    if not ref:
        return _err("这条记录没有参考音频文件：请重新上传参考音频")
    if not (up / ref).is_file():
        return _err(f"参考音频文件缺失：uploads/{ref} → 请到「参考音频」页重新上传")
    return _ok("参考音频", {"url": _media_url("uploads", ref), "kind": "ref"})


def set_default_voice(id: Any = None, **_kw: Any) -> dict[str, Any]:
    vid = _int(id)
    if not vid:
        return _err("缺少参考音频 id")
    with st.conn() as c:
        c.execute("UPDATE ext_talk_studio_voices SET is_default = 0")
        c.execute("UPDATE ext_talk_studio_voices SET is_default = 1 WHERE id = ?", (vid,))
    return _ok("已设为默认参考音频", {"id": vid})


def delete_voice(id: Any = None, **_kw: Any) -> dict[str, Any]:
    vid = _int(id)
    if not vid:
        return _err("缺少参考音频 id")
    with st.conn() as c:
        c.execute("DELETE FROM ext_talk_studio_voices WHERE id = ?", (vid,))
        left = st.one(c, "SELECT id FROM ext_talk_studio_voices ORDER BY id DESC LIMIT 1")
        if left:
            c.execute("UPDATE ext_talk_studio_voices SET is_default = 1 WHERE id = ?", (left["id"],))
    return _ok("已删除参考音频", {"id": vid})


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
               "happywan_bgm", "happywan_sfx", "happywan_price_480p", "happywan_price_720p", "happywan_price_1080p",
               "sb_duration", "sb_max_shot_sec", "sb_min_shot_sec",
               "export_dir"}
    patch: dict[str, Any] = {}
    for k, v in _kw.items():
        if k not in allowed or v is None:
            continue
        sv_ = str(v).strip()
        if sv_ == "" and k not in ("scene_file", "happywan_scene", "happywan_bgm", "happywan_sfx"):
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

# 系统提示词已迁到 llm_skills/illustrate/SKILL.md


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
            _sk = ls.compose("illustrate")
            raw = sv.deepseek_chat(
                [{"role": "system", "content": _sk["system"]},
                 {"role": "user", "content": f"请给出 {n} 张配图提示词。\n文案：\n{text}"}],
                temperature=_sk["temperature"],
                model=_sk["model"] or None,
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
                    result_json=st.dumps({"provider": prov, "images": made, "errors": errors, "skill": _sk["tag"]}))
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


# ------------------------------------------------------------------ 分镜模式（v0.23.0）：素材视觉分析 → 素材卡

_MATERIAL_CARD_ROLES = ("first_frame", "ref", "empty_shot", "detail", "proof")
_MATERIAL_QUALITY = ("good", "fair", "poor")
# 模型爱把这些占位词塞进 text_in_image（"看不清"之类）→ 统一当「没有文字」丢掉
_OCR_PLACEHOLDER = re.compile(r"^\[?\s*(?:未看清|看不清|模糊|无|没有|暂无|n/?a|none|null|unknown|-+)\s*\]?$", re.I)


def _json_from_llm(raw: str) -> dict[str, Any]:
    """从 LLM 文本里抠出 JSON 对象（去 ``` 代码块 / 前后废话）。解析不出返回 {}。"""
    s = str(raw or "").strip()
    if s.startswith("```"):
        s = re.sub(r"^```[A-Za-z]*\s*", "", s)
        s = re.sub(r"\s*```\s*$", "", s).strip()
    cands = [s]
    a, b = s.find("{"), s.rfind("}")
    if a >= 0 and b > a:
        cands.append(s[a:b + 1])
    for cand in cands:
        try:
            obj = json.loads(cand)
            if isinstance(obj, dict):
                return obj
        except Exception:  # noqa: BLE001
            continue
    return {}


def _norm_material_card(obj: dict[str, Any]) -> dict[str, Any]:
    """把 LLM 返回的 material_card 规整成固定字段 + 合法枚举（不让脏值进 DB）。"""
    def _s(v: Any, n: int) -> str:
        return re.sub(r"\s+", " ", str(v or "")).strip()[:n]

    def _lst(v: Any, n: int, each: int) -> list[str]:
        if isinstance(v, str):
            v = [x for x in re.split(r"[,，;；\n]+", v) if x.strip()]
        if not isinstance(v, (list, tuple)):
            return []
        out: list[str] = []
        for x in v:
            s = _s(x, each)
            if s and s not in out:
                out.append(s)
        return out[:n]

    usable = [u for u in _lst(obj.get("usable_as"), 5, 20) if u in _MATERIAL_CARD_ROLES]
    role = _s(obj.get("suggested_role"), 20)
    if role not in _MATERIAL_CARD_ROLES:
        role = usable[0] if usable else ""
    if role and role not in usable:
        usable.insert(0, role)
    quality = _s(obj.get("quality"), 10).lower()
    if quality not in _MATERIAL_QUALITY:
        quality = "fair"
    return {
        "caption": _s(obj.get("caption"), 40),
        "description": _s(obj.get("description"), 200),
        "subjects": _lst(obj.get("subjects"), 4, 24),
        "scene": _s(obj.get("scene"), 30),
        "light": _s(obj.get("light"), 30),
        "text_in_image": [x for x in _lst(obj.get("text_in_image"), 8, 40) if not _OCR_PLACEHOLDER.match(x)],
        "usable_as": usable,
        "suggested_role": role,
        "quality": quality,
    }


def _material_id_list(raw: Any) -> list[int]:
    """[1,2] / "1,2" / "m:3 m:4" / 3 → 去重后的 int 列表。"""
    if raw is None or raw == "":
        return []
    items: list[Any] = list(raw) if isinstance(raw, (list, tuple)) else re.split(r"[,，;；\s]+", str(raw))
    out: list[int] = []
    for x in items:
        s = str(x).strip()
        if s.startswith("m:"):
            s = s[2:]
        n = _int(s, 0)
        if n and n not in out:
            out.append(n)
    return out


def analyze_materials(id: Any = None, material_ids: Any = None, force: Any = 0, **_kw: Any) -> dict[str, Any]:
    """分镜模式第 1 步：对项目图片素材逐张做视觉分析（百炼 qwen3-vl-plus → material_card），写回 materials.analysis_json。

    - material_ids 留空 = 项目里全部图片素材；给了就只分析这几张（m:3 / 3 / "3,4" 均可）。
    - 已有 analysis_json 的默认跳过（缓存）；force=1 重新分析。
    - 并发 3 路；每张约 4~10 秒。
    """
    pid = _int(id)
    if not pid:
        return _err("缺少项目 id")
    st.ensure_seed()
    settings = st.get_settings()
    with st.conn() as c:
        prow = st.one(c, "SELECT * FROM ext_talk_studio_projects WHERE id = ?", (pid,))
        if not prow:
            return _err(f"项目不存在：{pid}", "not_found")
        mats = st.rows(c, "SELECT * FROM ext_talk_studio_materials WHERE project_id = ? ORDER BY id", (pid,))
    want = set(_material_id_list(material_ids))
    imgs = [m for m in mats if str(m.get("kind") or "") == "image" and _sb_channel(m) == "scene"]
    if want:
        imgs = [m for m in imgs if int(m["id"]) in want]
    if not imgs:
        return _err("项目里没有场景照片：先在「① 导入素材」上传场景照片（add_material channel=scene）")

    sk = ls.compose("material_analyst")
    model = str(settings.get("vision_model") or "").strip() or sk["model"] or sv.VISION_MODEL
    max_side = _int(settings.get("material_analysis_max_side"), 1024) or 1024
    up = st.uploads_dir()
    title = str(prow.get("title") or "").strip()

    todo: list[dict[str, Any]] = []
    cached: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    for m in imgs:
        fp = up / str(m.get("file_name") or "")
        if not fp.is_file():
            errors.append({"material_id": m["id"], "file_name": m.get("file_name"), "error": "uploads 里找不到文件"})
            continue
        if str(m.get("analysis_json") or "").strip() and not _bool_on(force, False):
            cached.append(m)
            continue
        todo.append(m)

    def _one(m: dict[str, Any]) -> dict[str, Any]:
        fp = up / str(m.get("file_name") or "")
        utxt = (f"请分析这张素材图。项目：{title or '（未命名）'}；文件名：{m.get('file_name') or ''}。"
                "只输出 material_card JSON。")
        try:
            raw = sv.vision_chat(fp, sk["system"], utxt, model=model,
                                 temperature=float(sk["temperature"]), max_side=max_side)
            card = _norm_material_card(_json_from_llm(raw))
            if not card["caption"] and not card["description"]:
                raise RuntimeError("模型没有返回可解析的素材卡 JSON")
            return {"material_id": int(m["id"]), "card": card}
        except Exception as exc:  # noqa: BLE001
            return {"material_id": int(m["id"]), "error": str(exc)[:200]}

    t0 = time.time()
    results: list[dict[str, Any]] = []
    if todo:
        with ThreadPoolExecutor(max_workers=min(3, len(todo))) as ex:
            results = list(ex.map(_one, todo))

    done: list[dict[str, Any]] = []
    now = st.now()
    by_id = {int(m["id"]): m for m in imgs}
    with st.conn() as c:
        for r in results:
            mid = r["material_id"]
            m = by_id.get(mid) or {}
            if r.get("error"):
                errors.append({"material_id": mid, "file_name": m.get("file_name"), "error": r["error"]})
                continue
            card = dict(r["card"])
            card["skill"] = sk["tag"]
            card["model"] = model
            card["analyzed_at"] = now
            w, h = sv.image_size(up / str(m.get("file_name") or ""))
            role = str(m.get("role") or "").strip() or str(card.get("suggested_role") or "")
            c.execute(
                "UPDATE ext_talk_studio_materials SET analysis_json = ?, role = ?, width = ?, height = ? WHERE id = ?",
                (st.dumps(card), role, w, h, mid),
            )
            done.append({"material_id": mid, "file_name": m.get("file_name"), "name": m.get("name"),
                         "role": role, "width": w, "height": h, "analysis": card})

    n_ok, n_cache, n_err = len(done), len(cached), len(errors)
    with st.conn() as c:
        st.add_task(
            c, project_id=pid, step="analyze",
            status=("success" if (n_ok or n_cache) else "failed"),
            message=(f"素材分析：新分析 {n_ok} 张，缓存 {n_cache} 张，失败 {n_err} 张（{model}，{round(time.time() - t0, 1)}s）")[:300],
            result_json=st.dumps({"skill": sk["tag"], "model": model, "analyzed": n_ok, "cached": n_cache, "failed": n_err}),
        )

    cards: list[dict[str, Any]] = list(done)
    for m in cached:
        try:
            an = json.loads(str(m.get("analysis_json") or "{}"))
        except Exception:  # noqa: BLE001
            an = {}
        cards.append({"material_id": int(m["id"]), "file_name": m.get("file_name"), "name": m.get("name"),
                      "role": str(m.get("role") or ""), "width": int(m.get("width") or 0),
                      "height": int(m.get("height") or 0), "analysis": an, "cached": True})
    cards.sort(key=lambda x: int(x.get("material_id") or 0))

    summary = f"素材分析完成：新分析 {n_ok} 张，缓存 {n_cache} 张，失败 {n_err} 张"
    if not n_ok and not n_cache:
        summary = "素材分析失败：" + ("；".join(str(e.get("error") or "") for e in errors[:2]) or "未知错误")
        return _err(summary[:300])
    return _ok(summary, {"project_id": pid, "analyzed": n_ok, "cached": n_cache, "failed": n_err,
                         "cards": cards, "errors": errors, "model": model, "skill": sk["tag"]})


# ------------------------------------------------------------------ 分镜模式（v0.24.0）：分镜脚本（素材卡 → 逐镜脚本）

_SB_ASPECTS = {"9:16": "9:16 竖屏", "16:9": "16:9 横屏", "1:1": "1:1 方形", "3:4": "3:4 竖版", "4:3": "4:3 横版"}


def _sb_aspect(settings: dict[str, Any]) -> str:
    raw = str(settings.get("rh_aspect") or "9:16").strip()
    for k in _SB_ASPECTS:
        if raw.startswith(k):
            return k
    return "9:16"


def _sb_limits(settings: dict[str, Any]) -> tuple[float, float]:
    """单镜时长上下限（秒）：默认 1.5 ~ 10（HappyWan 参考生视频单镜 ≤10 秒）。"""
    max_shot = max(2.0, min(15.0, _float(settings.get("sb_max_shot_sec"), 10.0) or 10.0))
    min_shot = max(0.5, min(5.0, _float(settings.get("sb_min_shot_sec"), 1.5) or 1.5))
    if min_shot >= max_shot - 0.5:
        min_shot = max(1.0, max_shot - 1.0)
    return round(min_shot, 1), round(max_shot, 1)


def _sb_channel(m: dict[str, Any]) -> str:
    """素材通道（v0.29.0）：scene 场景照片 / character 角色图 / bgm BGM；'' 旧数据：图片按 scene，其它按 ''。"""
    ch = str(m.get("channel") or "").strip().lower()
    if ch:
        return ch
    return "scene" if str(m.get("kind") or "") == "image" else ""


def _sb_character(mats: list[dict[str, Any]], gs: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """项目的角色素材（channel=character）→ 参考图 dict（给 build_shot_prompt 当右格）；没有返回 None。"""
    chars = [m for m in mats if str(m.get("kind") or "") == "image" and _sb_channel(m) == "character"]
    if not chars:
        return None
    cid = int(_float((gs or {}).get("character_id"), 0.0) or 0.0)
    pick = next((m for m in chars if int(m["id"]) == cid), None) or chars[0]
    nm = str(pick.get("name") or "角色").strip()
    return {"id": int(pick["id"]), "name": nm, "file_name": str(pick.get("file_name") or ""),
            "caption": f"角色设定图「{nm}」", "role": "character",
            "desc": "同一人物的角色参考图（四视图：正面上半身近景 → 正面全身 → 侧面全身 → 背面全身）",
            "voice_id": str(pick.get("voice_id") or "")}


def _sb_gen_opts(row: dict[str, Any]) -> dict[str, Any]:
    """分镜生成开关（projects.gen_settings）：use_ref_voice / gen_bgm / gen_sfx 默认全开；character_id 0=自动。"""
    try:
        gs = json.loads(str(row.get("gen_settings") or "{}") or "{}")
    except Exception:  # noqa: BLE001
        gs = {}
    if not isinstance(gs, dict):
        gs = {}
    out = dict(gs)
    for k in ("use_ref_voice", "gen_bgm", "gen_sfx"):
        v = gs.get(k)
        out[k] = True if v in (None, "") else _bool_on(v, True)
    out["character_id"] = int(_float(gs.get("character_id"), 0.0) or 0.0)
    # v0.32.0：TTS 已移除 —— 音频1 只有「音色参考」一种来源（绑定音色的参考音频样本）
    out["voice_ref_src"] = "sample"
    return out


def _sb_char_voice(c: Any, row: dict[str, Any]) -> str:
    """角色的绑定音色（v0.29.0）：gen_settings.character_id 指定 / 第一个绑了音色的角色素材。"""
    try:
        gs = json.loads(str(row.get("gen_settings") or "{}") or "{}")
    except Exception:  # noqa: BLE001
        gs = {}
    cid = int(_float((gs or {}).get("character_id"), 0.0) or 0.0)
    pid = int(row.get("id") or 0)
    if not pid:
        return ""
    rs = st.rows(c, "SELECT id, voice_id FROM ext_talk_studio_materials WHERE project_id = ? AND channel = 'character' ORDER BY id", (pid,))
    rs = [r for r in rs if str(r.get("voice_id") or "").strip()]
    if not rs:
        return ""
    pick = next((r for r in rs if int(r["id"]) == cid), None) or rs[0]
    return str(pick.get("voice_id") or "").strip()


def set_storyboard_options(id: Any = None, use_ref_voice: Any = None, gen_bgm: Any = None, gen_sfx: Any = None,
                           character_id: Any = None, bgm_material_id: Any = None, voice_ref_src: Any = None,
                           **_kw: Any) -> dict[str, Any]:
    """分镜生成选项（项目级，写 projects.gen_settings）：视频是否用参考音色 / 生成 BGM / 生成音效。

    - use_ref_voice：1 = 用参考音色（音频1 ≠ 静音、有台词）；0 = 音频1 静音、本镜无台词
    - voice_ref_src（兼容保留，v0.32.0）：只接受 sample = 音频1＝绑定音色的参考音频样本（HappyWan 官方「音色参考」，模型按提示词「」念台词）；
      传 tts 直接报错（TTS/按镜配音已移除）
    - gen_bgm：1 = 提示词让 HappyWan 生成 BGM；0 = 本段不要配乐
    - gen_sfx：1 = 生成音效 / 环境底音；0 = 不要音效、不要环境底音
    - character_id：用哪个角色素材（channel=character）当人物参考，0 = 自动取第一个角色
    - bgm_material_id：拼接成片时混入的 BGM 素材（channel=bgm），0 = 不加
    只传要改的字段；不传的保持原值（缺省 = 三个开关全开、character 自动）。
    """
    pid = _int(id)
    if not pid:
        return _err("缺少项目 id")
    st.ensure_seed()
    with st.conn() as c:
        row = st.one(c, "SELECT * FROM ext_talk_studio_projects WHERE id = ?", (pid,))
        if not row:
            return _err(f"项目不存在：{pid}", "not_found")
        opts = _sb_gen_opts(row)
        prev_key = (1 if opts["use_ref_voice"] else 0, 1 if opts["gen_bgm"] else 0, 1 if opts["gen_sfx"] else 0,
                    int(opts.get("character_id") or 0), str(opts.get("voice_ref_src") or "sample"))
        for key, val in (("use_ref_voice", use_ref_voice), ("gen_bgm", gen_bgm), ("gen_sfx", gen_sfx)):
            if val is not None and str(val).strip() != "":
                opts[key] = _bool_on(val, True)
        if voice_ref_src is not None and str(voice_ref_src).strip() != "":
            vs = str(voice_ref_src).strip().lower()
            if vs != "sample":
                return _err(f"voice_ref_src 只接受 sample（绑定音色的参考音频样本·音色参考）：{voice_ref_src}（v0.32.0 已移除 TTS/按镜配音）")
            opts["voice_ref_src"] = "sample"
        if character_id is not None and str(character_id).strip() != "":
            cid = _int(character_id)
            if cid:
                cm = st.one(c, "SELECT id, channel FROM ext_talk_studio_materials WHERE id = ? AND project_id = ?", (cid, pid))
                if not cm or str(cm.get("channel") or "") != "character":
                    return _err(f"素材 {cid} 不是该项目的角色（channel=character）")
            opts["character_id"] = cid
        gs = {"use_ref_voice": 1 if opts["use_ref_voice"] else 0,
              "gen_bgm": 1 if opts["gen_bgm"] else 0,
              "gen_sfx": 1 if opts["gen_sfx"] else 0,
              "character_id": int(opts.get("character_id") or 0),
              "voice_ref_src": str(opts.get("voice_ref_src") or "sample")}
        sets = ["gen_settings = ?"]
        args: list[Any] = [st.dumps(gs)]
        if bgm_material_id is not None and str(bgm_material_id).strip() != "":
            bm = _int(bgm_material_id)
            if bm:
                mm = st.one(c, "SELECT id, kind FROM ext_talk_studio_materials WHERE id = ? AND project_id = ?", (bm, pid))
                if not mm or str(mm.get("kind") or "") != "audio":
                    return _err(f"素材 {bm} 不是音频素材，不能当 BGM")
            sets.append("bgm_material_id = ?")
            args.append(str(bm) if bm else "")
        args.extend([st.now(), pid])
        c.execute(f"UPDATE ext_talk_studio_projects SET {', '.join(sets)}, updated_at = ? WHERE id = ?", tuple(args))
        cleared = 0
        if (gs["use_ref_voice"], gs["gen_bgm"], gs["gen_sfx"], gs["character_id"], gs["voice_ref_src"]) != prev_key:
            # v0.30.1：生成开关变了 → 各段已存提示词作废（声音设定 / 参考音色写法跟着变；展开时重建模板稿）
            cur = c.execute("UPDATE ext_talk_studio_segs SET prompt = '', prompt_source = '', updated_at = ? "
                            "WHERE project_id = ? AND (prompt != '' OR prompt_source != '')", (st.now(), pid))
            cleared = int(cur.rowcount or 0)
        row2 = st.one(c, "SELECT * FROM ext_talk_studio_projects WHERE id = ?", (pid,))
    msg = "分镜生成选项已保存"
    if cleared:
        msg += f"（生成开关变了：{cleared} 段已存提示词已清空，展开会重建模板稿）"
    return _ok(msg, {"project_id": pid, "options": gs, "bgm_material_id": str((row2 or {}).get("bgm_material_id") or ""),
                     "cleared_prompts": cleared})


def _sb_sets(mats: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """项目素材 → (场景素材卡图片, 音频素材)。

    v0.29.0：只收 channel=scene 的图（角色图 character / BGM 音频 bgm 不进场景池）；
    没做过视觉分析的图片不进分镜素材池。channel=bgm 的音频不进 ref_voice 候选。
    """
    images: list[dict[str, Any]] = []
    for m in mats:
        if str(m.get("kind") or "") != "image" or _sb_channel(m) != "scene":
            continue
        try:
            card = json.loads(str(m.get("analysis_json") or "{}") or "{}")
        except Exception:  # noqa: BLE001
            card = {}
        if isinstance(card, dict) and (card.get("caption") or card.get("description")):
            images.append(m)
    audios = [m for m in mats if str(m.get("kind") or "") == "audio" and _sb_channel(m) != "bgm"]
    return images, audios


def _sb_card_line(m: dict[str, Any]) -> str:
    try:
        c = json.loads(str(m.get("analysis_json") or "{}") or "{}")
    except Exception:  # noqa: BLE001
        c = {}
    txt = c.get("text_in_image") or []
    txt_s = " / ".join(str(x) for x in txt[:4]) if isinstance(txt, list) and txt else "无"
    usable = c.get("usable_as") or []
    usable_s = ", ".join(str(x) for x in usable) if isinstance(usable, list) and usable else "（未标）"
    return (f"- m:{int(m['id'])} ｜ 看点（画面描述，不得当卖点照抄进台词）：{c.get('caption') or '—'} ｜ 画面：{c.get('description') or '—'} ｜ "
            f"场景：{c.get('scene') or '—'} ｜ 光线：{c.get('light') or '—'} ｜ 画面文字：{txt_s} ｜ "
            f"可用作：{usable_s} ｜ 质量：{c.get('quality') or '—'}")


def _sb_material_texts(images: list[dict[str, Any]], extra: str = "", audience: str = "", persona: str = "",
                       selling_point: str = "") -> list[str]:
    """素材卡能核验的事实文本（normalize_script 的 claim/number 来源校验用）：素材卡各字段 + 用户补充。"""
    out: list[str] = []
    for m in images:
        try:
            c = json.loads(str(m.get("analysis_json") or "{}") or "{}")
        except Exception:  # noqa: BLE001
            c = {}
        if not isinstance(c, dict):
            c = {}
        bits = [str(c.get("caption") or ""), str(c.get("description") or ""), str(c.get("scene") or ""),
                str(c.get("light") or ""), str(m.get("name") or "")]
        for k in ("subjects", "text_in_image", "usable_as"):
            v = c.get(k) or []
            if isinstance(v, list):
                bits.extend(str(x) for x in v)
        out.append(" ".join(x for x in bits if x))
    for x in (extra, audience, persona, selling_point):
        if str(x or "").strip():
            out.append(str(x).strip())
    return out


def _sb_user_msg(title: str, target: float, aspect: str, min_shot: float, max_shot: float,
                 images: list[dict[str, Any]], audios: list[dict[str, Any]], extra: str,
                 character: dict[str, Any] | None = None, voice_note: str = "",
                 audience: str = "", persona: str = "", selling_point: str = "") -> str:
    n_min = max(1, int(target / max_shot + 0.9999))
    n_max = max(n_min, int(target / min_shot + 1e-6))
    rec = max(n_min, min(n_max, int(round(target / 3.2))))     # v0.30.0：镜头数≈台词句数（30s → ~9 镜）
    rec_lo, rec_hi = max(n_min, rec - 1), min(n_max, rec + 1)
    lines = [
        f"项目标题：{title or '（未命名）'}",
        f"目标时长：{target:g} 秒 —— total_sec 必须 = {target:g}，所有镜头时长之和必须 = {target:g}",
        f"画面比例：{_SB_ASPECTS.get(aspect, aspect)}",
        f"单镜时长：{min_shot:g} ~ {max_shot:g} 秒（建议 2~4 秒）",
        f"镜头数：{n_min} ~ {n_max} 个（须满足 n×{max_shot:g} ≥ {target:g} ≥ n×{min_shot:g}）；建议 {rec_lo}~{rec_hi} 个",
        "可用图片素材卡（ref_materials 只能用这些 id）：",
    ]
    for m in images:
        lines.append(_sb_card_line(m))
    lines.append("素材卡之外一律没有：价格 / 店名 / 外带与堂食 / 现磨现烤 / 评价 / 销量 / 座位数——不许写。")
    lines.append("餐饮常识：门头→吧台点单→取餐→落座；咖啡机、磨豆机、蛋糕柜是标配不算卖点；白瓷杯堂食、纸杯外带是两种出品；"
                 "营业时间、窗边有座是常识；豆子产地/烘焙度/出杯速度才算卖点。")
    if audios:
        ids = "、".join(f"m:{int(a['id'])}（{a.get('name') or a.get('file_name') or ''}）" for a in audios)
        lines.append(f"可用音频素材（ref_voice 只能填其中之一，所有镜头同一个）：{ids}")
    else:
        lines.append('可用音频素材：无（所有镜头 ref_voice 填 ""）')
    if character:
        lines.append(
            f"出镜角色：{character['name']}（角色设定四视图 m:{character['id']}，已绑定音色：{voice_note or '未绑定'}）——"
            "「博主出镜口播」的镜头就是该角色出镜；角色图不进 ref_materials（参考图只填场景素材 id）。")
    else:
        lines.append("出镜角色：未上传角色图（人物以旁白或场景中的人物为主；ref_materials 只填场景素材 id）")
    if str(audience or "").strip():
        lines.append("目标人群：" + str(audience).strip())
    if str(persona or "").strip():
        lines.append("账号人设：" + str(persona).strip())
    if str(selling_point or "").strip():
        lines.append("主推点：" + str(selling_point).strip())
    if extra:
        lines.append("用户补充要求（在不违反硬规则的前提下尽量满足）：" + extra)
    else:
        lines.append("用户没给主题：自选素材卡里最强的 1 个事实做钩子，并在 title 里点明说给谁听。")
    lines.append("台词像对朋友说话：短句错落、不押韵不对仗、不写画面词；允许生活流承接句（来吧/太满足了/再来一个），不要句句金句；至少 1 处「你们…？」互动提问；产品/品牌首次出现不早于全片 20%，以自用/顺手/自带身份引入；体验句要具体到口感。")
    lines.append("请输出 script JSON。")
    return "\n".join(lines)


def _sb_critic_msg(constr: str, errors: list[dict[str, Any]], obj: dict[str, Any]) -> str:
    lines = ["【原始约束】", constr, "", "【错误列表】"]
    for i, e in enumerate(errors[:12], 1):
        si = int(e.get("shot_idx") or 0)
        lines.append(f"{i}. " + (f"shot_idx={si} " if si else "") + f"{e.get('code')}: {e.get('message')}")
    lines += ["", "【当前 script JSON】", st.dumps(obj), "", "请输出修正后的完整 script JSON。"]
    return "\n".join(lines)


_SB_MUST_FIX_CODES = ("lifeflow_overuse", "experience_missing", "interaction_missing", "ref_role_mismatch",
                      "first_frame_reused_last", "dialogue_repeat_in_shot")


def _sb_must_fix(warnings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """v0.32.0：必须改的 warning —— 即使没有 error 也要送 critic 修（最多 1 轮）。"""
    return [w for w in (warnings or []) if str(w.get("code") or "") in _SB_MUST_FIX_CODES]


def _sb_material_roles(images: list[dict[str, Any]]) -> dict[int, list[str]]:
    """素材 id → 素材卡 usable_as（ref_role_mismatch 校验用）。"""
    out: dict[int, list[str]] = {}
    for m in images or []:
        try:
            card = json.loads(str(m.get("analysis_json") or "{}") or "{}")
        except Exception:  # noqa: BLE001
            card = {}
        ua = card.get("usable_as") if isinstance(card, dict) else None
        out[int(m["id"])] = [str(x) for x in (ua if isinstance(ua, list) else []) if str(x).strip()]
    return out


def gen_script(id: Any = None, duration: Any = 0, extra: Any = "", audience: Any = "", persona: Any = "",
               selling_point: Any = "", **_kw: Any) -> dict[str, Any]:
    """分镜模式第 2 步：素材卡 + 目标时长 → 分镜脚本（script_json + shots 行）。

    走 llm_skills/script_director 生成 → storyboard.normalize_script 程序校验 → 不过则 script_critic 修（最多 2 次）。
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
        mats = st.rows(c, "SELECT * FROM ext_talk_studio_materials WHERE project_id = ? ORDER BY id", (pid,))
    images, audios = _sb_sets(mats)
    if not images:
        return _err("还没有素材卡：先调 talk_studio__analyze_materials(id=…) 对图片素材做视觉分析（或先 add_material 把照片加进项目）")
    _gs = _sb_gen_opts(row)
    character = _sb_character(mats, _gs)
    voice_note = ""
    if character and character.get("voice_id"):
        with st.conn() as c:
            _vr = st.one(c, "SELECT name FROM ext_talk_studio_voices WHERE voice_id = ? LIMIT 1", (character["voice_id"],))
        voice_note = str((_vr or {}).get("name") or "")
    target = _float(duration, 0.0) or _float(settings.get("sb_duration"), 15.0) or 15.0
    target = max(3.0, min(120.0, target))
    min_shot, max_shot = _sb_limits(settings)
    aspect = _sb_aspect(settings)
    image_ids = {int(m["id"]) for m in images}
    audio_ids = {int(m["id"]) for m in audios}
    default_voice = min(audio_ids) if audio_ids else 0
    extra_txt = str(extra or "").strip()[:600]
    aud_txt = str(audience or "").strip()[:120]
    per_txt = str(persona or "").strip()[:120]
    sell_txt = str(selling_point or "").strip()[:200]
    material_texts = _sb_material_texts(images, extra_txt, aud_txt, per_txt, sell_txt)
    title = str(row.get("title") or "").strip()

    sk = ls.compose("script_director")
    crit = ls.compose("script_critic")
    constr = (f"目标时长：{target:g} 秒；单镜时长：{min_shot:g}~{max_shot:g} 秒；"
              f"可用图片素材 id：{', '.join('m:%d' % x for x in sorted(image_ids))}；"
              f"可用音频素材 id：{', '.join('m:%d' % x for x in sorted(audio_ids)) or '无'}；"
              f"镜头数须满足 n×{max_shot:g} ≥ {target:g} ≥ n×{min_shot:g}")
    umsg = _sb_user_msg(title, target, aspect, min_shot, max_shot, images, audios, extra_txt,
                        character=character, voice_note=voice_note,
                        audience=aud_txt, persona=per_txt, selling_point=sell_txt)
    t0 = time.time()
    attempts = 0
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    script: dict[str, Any] | None = None
    cur_obj: dict[str, Any] = {}
    material_roles = _sb_material_roles(images)
    critic_must_rounds = 0      # v0.32.0：warning 类「必须改」最多再加送 2 轮 critic（避免死循环）

    def _norm(obj: Any) -> tuple[dict[str, Any] | None, list[dict[str, Any]], list[dict[str, Any]]]:
        return sb.normalize_script(
            obj, target_sec=target, max_shot_sec=max_shot, min_shot_sec=min_shot,
            image_ids=image_ids, audio_ids=audio_ids, default_voice_id=default_voice,
            aspect=aspect, title_hint=title or "分镜脚本",
            material_texts=material_texts, extra_text=extra_txt, selling_point=sell_txt,
            material_roles=material_roles,
        )

    try:
        raw = sv.deepseek_chat(
            [{"role": "system", "content": sk["system"]}, {"role": "user", "content": umsg}],
            temperature=float(sk["temperature"]), model=sk["model"] or None, timeout=240,
        )
        attempts = 1
        cur_obj = _json_from_llm(raw)
        script, errors, warnings = _norm(cur_obj)
        while attempts < 3:
            must = [] if errors else _sb_must_fix(warnings)
            if not errors and (not must or critic_must_rounds >= 2):
                break
            if not isinstance(cur_obj, dict) or not cur_obj:
                break
            raw2 = sv.deepseek_chat(
                [{"role": "system", "content": crit["system"]},
                 {"role": "user", "content": _sb_critic_msg(constr, errors or must, cur_obj)}],
                temperature=float(crit["temperature"]), model=crit["model"] or None, timeout=240,
            )
            attempts += 1
            if not errors:
                critic_must_rounds += 1
            obj2 = _json_from_llm(raw2)
            if not obj2:
                continue
            s2, e2, w2 = _norm(obj2)
            if s2 is None or (errors and e2 and len(e2) > len(errors)):
                warnings = warnings + w2      # 这版不可用 / 错误更多 → 保留旧稿重试
                continue
            script, errors, warnings, cur_obj = s2, e2, w2, obj2
    except Exception as exc:  # noqa: BLE001
        with st.conn() as c:
            st.add_task(c, project_id=pid, step="script", status="failed", message=("分镜脚本生成失败：" + str(exc))[:300])
        return _err(f"分镜脚本生成失败：{exc}")

    if errors or not script:
        msg = "；".join(str(e.get("message") or "") for e in errors[:3]) or "模型没有返回可解析的分镜脚本"
        with st.conn() as c:
            st.add_task(c, project_id=pid, step="script", status="failed",
                        message=("分镜脚本校验未通过：" + msg)[:300],
                        result_json=st.dumps({"skill": sk["tag"], "attempts": attempts, "errors": errors[:8]}))
        return _err("分镜脚本校验未通过：" + msg, "script_invalid")

    now = st.now()
    script["skill"] = sk["tag"]
    script["model"] = sk["model"]
    script["generated_at"] = now
    with st.conn() as c:
        c.execute("UPDATE ext_talk_studio_projects SET mode = 'storyboard', script_json = ?, status = 'script', "
                  "updated_at = ? WHERE id = ?", (st.dumps(script), now, pid))
        n = sb.sync_shots(c, pid, script, now)
        c.execute("DELETE FROM ext_talk_studio_segs WHERE project_id = ?", (pid,))   # v0.30.0：新脚本 → 段重新规划
        st.add_task(
            c, project_id=pid, step="script", status="success",
            message=(f"分镜脚本已生成：{n} 镜 / {script['total_sec']:g} 秒（{attempts} 次模型调用，"
                     f"{round(time.time() - t0, 1)}s）")[:300],
            result_json=st.dumps({"skill": sk["tag"], "model": sk["model"], "shots": n,
                                  "total_sec": script["total_sec"], "attempts": attempts, "warnings": len(warnings)}),
        )
        rows2 = st.rows(c, "SELECT * FROM ext_talk_studio_shots WHERE project_id = ? ORDER BY idx", (pid,))
    _sb_purge_audio(pid, set())   # 新脚本的镜头都还没配音 → 旧按镜 wav 全部作废
    return _ok(f"分镜脚本已生成：{n} 镜 / {script['total_sec']:g} 秒", {
        "project_id": pid, "script": script, "shots": [sb.shot_from_row(r) for r in rows2],
        "warnings": warnings, "attempts": attempts,
    })


def _sb_clean(v: Any, n: int = 300) -> str:
    return re.sub(r"\s+", " ", str(v if v is not None else "")).strip()[:n]


def update_script(id: Any = None, shot_idx: Any = None, patch: Any = None, script_json: Any = None, **_kw: Any) -> dict[str, Any]:
    """改分镜脚本：① 传 script_json 整份替换（重新规范化 + 校验）；② 传 shot_idx + patch 只改这一个镜头。

    patch 可改：dialogue / speaker / ref_materials / ref_voice / dur / shot_size / camera / action / evidence /
    light / performance / sfx / scene_name。
    改动后该镜头的视频状态会被清空（state=pending，旧成片失效）；改台词还会清掉该镜的配音（audio_file）。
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
        mats = st.rows(c, "SELECT * FROM ext_talk_studio_materials WHERE project_id = ? ORDER BY id", (pid,))
        rows_ = st.rows(c, "SELECT * FROM ext_talk_studio_shots WHERE project_id = ? ORDER BY idx", (pid,))
    images, audios = _sb_sets(mats)
    image_ids = {int(m["id"]) for m in images}
    audio_ids = {int(m["id"]) for m in audios}
    default_voice = min(audio_ids) if audio_ids else 0
    min_shot, max_shot = _sb_limits(settings)
    aspect = _sb_aspect(settings)
    try:
        base = json.loads(str(row.get("script_json") or "{}") or "{}")
    except Exception:  # noqa: BLE001
        base = {}

    # ---------- A. 整份替换
    if script_json is not None and str(script_json).strip():
        if isinstance(script_json, str):
            try:
                obj = json.loads(script_json)
            except Exception as exc:  # noqa: BLE001
                return _err(f"script_json 不是合法 JSON：{exc}")
        else:
            obj = script_json
        target = _float(obj.get("total_sec") if isinstance(obj, dict) else 0, 0) \
            or _float(base.get("total_sec"), 0) or _float(settings.get("sb_duration"), 15.0)
        target = max(3.0, min(120.0, target))
        script, errors, warnings = sb.normalize_script(
            obj, target_sec=target, max_shot_sec=max_shot, min_shot_sec=min_shot,
            image_ids=image_ids, audio_ids=audio_ids, default_voice_id=default_voice,
            aspect=aspect, title_hint=str(base.get("title") or row.get("title") or "分镜脚本"),
            material_texts=_sb_material_texts(images, str(base.get("extra") or "")),
            material_roles=_sb_material_roles(images),
        )
        if errors or not script:
            return _err("script_json 校验未通过：" + "；".join(str(e.get("message")) for e in errors[:3]), "script_invalid")
        now = st.now()
        script["updated_at"] = now
        with st.conn() as c:
            c.execute("UPDATE ext_talk_studio_projects SET script_json = ?, mode = 'storyboard', updated_at = ? WHERE id = ?",
                      (st.dumps(script), now, pid))
            n = sb.sync_shots(c, pid, script, now)
            c.execute("DELETE FROM ext_talk_studio_segs WHERE project_id = ?", (pid,))
            st.add_task(c, project_id=pid, step="script", status="success",
                        message=f"分镜脚本已整份替换并重新校验：{n} 镜 / {script['total_sec']:g} 秒")
            r2 = st.rows(c, "SELECT * FROM ext_talk_studio_shots WHERE project_id = ? ORDER BY idx", (pid,))
        _sb_purge_audio(pid, set())
        return _ok(f"分镜脚本已更新：{n} 镜 / {script['total_sec']:g} 秒", {
            "project_id": pid, "script": script, "shots": [sb.shot_from_row(r) for r in r2], "warnings": warnings})

    # ---------- B. 单镜 patch
    if patch is None or str(shot_idx if shot_idx is not None else "").strip() == "":
        return _err("要改单镜请传 shot_idx + patch（JSON 对象）；整份替换请传 script_json")
    if isinstance(patch, str):
        try:
            patch = json.loads(patch)
        except Exception as exc:  # noqa: BLE001
            return _err(f"patch 不是合法 JSON：{exc}")
    if not isinstance(patch, dict):
        return _err("patch 必须是对象，如 {\"dialogue\": \"…\"}")
    idx = _int(shot_idx)
    tgt = next((r for r in rows_ if int(r["idx"]) == idx), None)
    if not tgt:
        return _err(f"没有 shot_idx={idx} 的镜头（现有 1~{len(rows_)}）", "not_found")

    dur0 = round(float(tgt["t1"]) - float(tgt["t0"]), 2)
    new_dur = dur0
    sets: dict[str, Any] = {}
    changes: list[str] = []
    if "dur" in patch or "duration" in patch:
        v = _float(patch.get("dur", patch.get("duration")), 0.0)
        if v <= 0:
            return _err("dur 必须是正数（秒）")
        if v < min_shot - 0.01 or v > max_shot + 0.01:
            return _err(f"时长 {v:g}s 超出范围 [{min_shot:g}, {max_shot:g}] 秒")
        new_dur = round(v, 1)
        changes.append(f"dur={new_dur:g}")

    if "dialogue" in patch:
        sets["dialogue"] = _sb_clean(patch.get("dialogue"), 300)
        changes.append("dialogue")
    if "speaker" in patch:
        spk = _sb_clean(patch.get("speaker"), 20)
        if spk not in sb.SPEAKERS:
            return _err("speaker 只能是：" + " / ".join(sb.SPEAKERS))
        sets["speaker"] = spk
        changes.append("speaker")
    # 台词/说话人一致性
    dlg = sets.get("dialogue", str(tgt.get("dialogue") or ""))
    spk = sets.get("speaker", str(tgt.get("speaker") or ""))
    if dlg and spk == "无人声":
        sets["speaker"] = "画外音旁白"
        changes.append("speaker")
    elif not dlg and spk and spk != "无人声":
        sets["speaker"] = "无人声"
        changes.append("speaker")
    if dlg:
        n_chars = sb.dialogue_chars(dlg)
        lim = sb.dialogue_limit(new_dur)
        if n_chars > lim:
            return _err(f"台词 {n_chars} 字 > 该镜时长 {new_dur:g}s 允许的 {lim} 字（每秒最多 {sb.CHARS_PER_SEC:g} 字）：删字或先加 dur")

    if "ref_materials" in patch:
        ids = sb.parse_ref_ids(patch.get("ref_materials"))
        bad = [x for x in ids if x not in image_ids]
        if bad:
            return _err(f"ref_materials 里有不存在的素材 id：{['m:' + str(x) for x in bad]}（可用：{', '.join('m:%d' % x for x in sorted(image_ids))}）")
        if not ids:
            return _err("ref_materials 不能为空：每镜至少 1 张参考图")
        if len(ids) > 2:
            return _err("ref_materials 最多 2 张参考图")
        sets["ref_material_ids"] = st.dumps([sb.ref_label(x) for x in ids])
        changes.append("ref_materials")
    if "ref_voice" in patch:
        ids = sb.parse_ref_ids(patch.get("ref_voice"))
        if ids and ids[0] not in audio_ids:
            return _err(f"ref_voice 不是项目里的音频素材：m:{ids[0]}（可用：{', '.join('m:%d' % x for x in sorted(audio_ids)) or '无'}）")
        sets["ref_voice_material_id"] = str(ids[0]) if ids else ""
        changes.append("ref_voice")

    for k in ("shot_size", "camera", "action", "evidence", "light", "performance", "sfx", "scene_name"):
        if k in patch:
            v = _sb_clean(patch.get(k), 240 if k == "action" else 120)
            if k in ("shot_size", "camera", "action", "evidence") and not v:
                return _err(f"{k} 不能为空")
            sets[k] = v
            changes.append(k)

    if not changes:
        return _err("patch 里没有可改的字段（可改：dialogue / speaker / ref_materials / ref_voice / dur / shot_size / camera / action / evidence / light / performance / sfx / scene_name）")

    # 任何改动都让该镜的视频失效；台词/说话人/音色改动还要清掉该镜配音
    sets["state"] = "pending"
    sets["task_id"] = ""
    sets["file_name"] = ""
    sets["duration"] = 0
    sets["prompt"] = ""
    sets["error"] = ""
    audio_dirty = any(k in changes for k in ("dialogue", "speaker", "ref_voice"))
    if audio_dirty:
        sets["audio_file"] = ""
        sets["audio_dur"] = 0

    now = st.now()
    with st.conn() as c:
        cols = ", ".join(f"{k} = ?" for k in sets)
        c.execute(f"UPDATE ext_talk_studio_shots SET {cols}, updated_at = ? WHERE id = ?",
                  (*sets.values(), now, int(tgt["id"])))
        if abs(new_dur - dur0) > 0.001:
            delta = round(new_dur - dur0, 2)
            c.execute("UPDATE ext_talk_studio_shots SET t1 = ?, updated_at = ? WHERE id = ?",
                      (round(float(tgt["t0"]) + new_dur, 2), now, int(tgt["id"])))
            for r in rows_:
                if int(r["idx"]) > idx:
                    c.execute("UPDATE ext_talk_studio_shots SET t0 = ROUND(t0 + ?, 2), t1 = ROUND(t1 + ?, 2), updated_at = ? WHERE id = ?",
                              (delta, delta, now, int(r["id"])))
        r2 = st.rows(c, "SELECT * FROM ext_talk_studio_shots WHERE project_id = ? ORDER BY idx", (pid,))
        shots_now = [sb.shot_from_row(r) for r in r2]
        script = sb.script_from_base(base, shots_now)
        script["updated_at"] = now
        c.execute("UPDATE ext_talk_studio_projects SET script_json = ?, updated_at = ? WHERE id = ?",
                  (st.dumps(script), now, pid))
        st.add_task(c, project_id=pid, step="script", status="success",
                    message=f"分镜脚本已改：镜头 {idx}（{', '.join(changes)}）")
        _sb_clear_seg_prompt(c, pid, idx)
    shot_view = next((s for s in shots_now if s["idx"] == idx), None)
    return _ok(f"镜头 {idx} 已更新（{', '.join(changes)}）" + ("；该镜配音需重做" if audio_dirty else "") + "；该镜视频需重生成", {
        "project_id": pid, "shot": shot_view, "script": script, "audio_dirty": audio_dirty, "changes": changes})


def list_shots(id: Any = None, **_kw: Any) -> dict[str, Any]:
    """列出项目的全部镜头（分镜模式）。"""
    pid = _int(id)
    if not pid:
        return _err("缺少项目 id")
    with st.conn() as c:
        items = _shots_for(c, pid)
    return _ok(f"共 {len(items)} 个镜头", {"items": items, "project_id": pid})


def _sb_purge_audio(pid: int, keep: set[str] | None = None) -> list[str]:
    """删掉该项目按镜配音产生的、不再被引用的 wav（sb_p{pid}_s*.wav）。返回被删文件名。"""
    keep = keep or set()
    removed: list[str] = []
    try:
        files = list(st.downloads_dir().glob(f"sb_p{pid}_s*.wav"))
    except OSError:
        return removed
    for f in files:
        if f.name in keep:
            continue
        try:
            f.unlink(missing_ok=True)
            removed.append(f.name)
        except OSError:
            pass
    return removed


def _sb_clear_seg_prompt(c: Any, pid: int, shot_idx: int) -> None:
    """改了某一镜 → 包含它的生成任务（段）的提示词作废（v0.30.0）。"""
    rows = st.rows(c, "SELECT id, shot_idxs FROM ext_talk_studio_segs WHERE project_id = ?", (pid,))
    now = st.now()
    for r in rows:
        try:
            idxs = [int(x) for x in json.loads(r.get("shot_idxs") or "[]")]
        except Exception:  # noqa: BLE001
            idxs = []
        if int(shot_idx) in idxs:
            c.execute("UPDATE ext_talk_studio_segs SET prompt = '', prompt_source = '', updated_at = ? WHERE id = ?",
                      (now, int(r["id"])))


# ------------------------------------------------------------------ 分镜模式（v0.26.0）：逐镜 HappyWan 生成（estimate_cost / gen_shot_video / shot_status）

_SB_PROMPT_HEADERS = ("【概要】", "【参考素材绑定】", "【整体设定】", "【声音设定】", "【分镜设计】", "【负向提示】")


def _sb_price(settings: dict[str, Any], resolution: str) -> float:
    """HappyWan 每秒单价（元）；按设置 happywan_price_<res>，缺省用 happywan.PRICE_PER_SEC。"""
    res = resolution if resolution in hw.RESOLUTIONS else hw.DEFAULT_RESOLUTION
    d = _float(settings.get(f"happywan_price_{res}"), 0.0)
    return d if d > 0 else float(hw.PRICE_PER_SEC.get(res, 0.38))


def _sb_cards_map(mats: list[dict[str, Any]]) -> dict[int, dict[str, Any]]:
    """material_id → 素材卡摘要（只收已做视觉分析的图片）。"""
    out: dict[int, dict[str, Any]] = {}
    for m in mats:
        if str(m.get("kind") or "") != "image" or _sb_channel(m) != "scene":
            continue
        try:
            c = json.loads(str(m.get("analysis_json") or "{}") or "{}")
        except Exception:  # noqa: BLE001
            c = {}
        if not isinstance(c, dict):
            c = {}
        out[int(m["id"])] = {
            "id": int(m["id"]),
            "caption": str(c.get("caption") or m.get("name") or "").strip(),
            "desc": str(c.get("description") or "").strip(),
            "role": str(m.get("role") or c.get("suggested_role") or "").strip(),
            "file_name": str(m.get("file_name") or ""),
        }
    return out


def _sb_refs_for_shot(shot: dict[str, Any], cards: dict[int, dict[str, Any]]) -> list[dict[str, Any]]:
    ids = sb.parse_ref_ids(shot.get("ref_material_ids") or "[]")
    return [cards[i] for i in ids if i in cards]


def _sb_shot_refs(shot: dict[str, Any], cards: dict[int, dict[str, Any]],
                  character: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """该镜 HappyWan 参考图：有角色 → 场景图第 1 张 + 角色四视图（右格）；没角色 → 场景图 1~2 张。"""
    refs = _sb_refs_for_shot(shot, cards)
    if character:
        return refs[:1] + [character]
    return refs[:2]


_SB_REF_MARK_RE = re.compile(r"[（(]\s*参考\s*(?:m:|img:|图\s*)?\d+\s*[）)]")


def _sb_strip_ref_marks(text: Any) -> str:
    """去掉分镜脚本动作里给内部分镜看的「（参考 m:29）」记号（参考图绑定由【参考素材绑定】统一写）。"""
    return _SB_REF_MARK_RE.sub("", str(text or "")).strip()


def _sb_prompt_ok(text: str, shots: list[dict[str, Any]], *, use_ref_voice: bool = True, bgm_on: bool = True,
                  voice_ref: bool = False, ref_tags: list[str] | None = None) -> bool:
    """LLM 润色稿的合规校验（六段齐全 / 每句台词逐字 / 官方 @图N @音频1 引用都在 / BGM 行 / 长度 ≤6000）。

    voice_ref＝音色参考模式还要写到「音色」；ref_tags＝本段参考图的 @图N 列表（每个都必须还在稿里）。
    """
    t = str(text or "").strip()
    if not t or len(t) > 6000:
        return False
    if any(h not in t for h in _SB_PROMPT_HEADERS):
        return False
    if "音频1" not in t:
        return False
    if use_ref_voice and "@音频1" not in t:
        return False
    for tag in (ref_tags or []):
        if str(tag) not in t:
            return False
    if use_ref_voice:
        for s in shots:
            dlg = str(s.get("dialogue") or "").strip()
            if dlg and ("「" + dlg + "」") not in t:
                return False
        if any(str(s.get("speaker") or "").strip() == "画外音旁白" and str(s.get("dialogue") or "").strip() for s in shots) \
                and "不要旁白解说" in t:
            return False
        if voice_ref and "音色" not in t:
            return False
    if bgm_on and "从本段第 1 秒持续到最后一秒" not in t:
        return False
    return True


def _sb_voice_ref_on(opts: dict[str, Any] | None) -> bool:
    """v0.32.0：音频1 一律用「音色参考」（绑定音色的参考音频样本，模型按台词念）—— 仅当 use_ref_voice 开。"""
    o = opts or {}
    return bool(o.get("use_ref_voice", True))


def _sb_voice_sample(c: Any, row: dict[str, Any]) -> dict[str, Any] | None:
    """v0.30.3：项目「绑定音色」的参考音频样本（HappyWan 音色参考用）。

    优先级：角色绑定音色 > 项目音色 > 默认音色 > 最新的音色。
    返回 {voice_id, voice_name, file_name}；file_name = voices.ref_audio（uploads 里的文件名）。
    """
    vid = (_sb_char_voice(c, row) or str(row.get("voice_id") or "").strip())
    vrow = None
    if vid:
        vrow = st.one(c, "SELECT * FROM ext_talk_studio_voices WHERE voice_id = ? LIMIT 1", (vid,))
    if not vrow:
        vrow = st.one(c, "SELECT * FROM ext_talk_studio_voices WHERE is_default = 1 LIMIT 1")
    if not vrow:
        vrow = st.one(c, "SELECT * FROM ext_talk_studio_voices ORDER BY id DESC LIMIT 1")
    if not vrow:
        return None
    return {"voice_id": str(vrow.get("voice_id") or ""), "voice_name": str(vrow.get("name") or ""),
            "file_name": str(vrow.get("ref_audio") or "").strip()}


def _sb_seg_refs(seg: dict[str, Any], cards: dict[int, dict[str, Any]],
                 character: dict[str, Any] | None) -> list[dict[str, Any]]:
    """段的参考图（按上传顺序 = 提示词里的 @图1..@图N）：段内镜头引用的场景图（去重，全部保留）→ 角色设定图。"""
    seen: list[int] = []
    for s in seg.get("shots") or []:
        for i in sb.parse_ref_ids(s.get("ref_materials") or []):
            if i in cards and i not in seen:
                seen.append(i)
    room = max(1, hw.MAX_IMAGES - (1 if character else 0))
    refs = [cards[i] for i in seen[:room]]
    if character:
        refs.append(character)
    return refs


def _sb_seg_ref_tags(seg: dict[str, Any], cards: dict[int, dict[str, Any]],
                     character: dict[str, Any] | None) -> list[str]:
    """段内全部参考图的 @图N 标签（按上传顺序，= _sb_seg_refs 的顺序）。"""
    return [f"@图{i + 1}" for i in range(len(_sb_seg_refs(seg, cards, character)))]


def _sb_seg_shot_payload(seg: dict[str, Any], cards: dict[int, dict[str, Any]] | None = None,
                         character: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """段内镜头 → shot_prompt_writer 用的字段（t0/t1 换成段内相对秒；去掉「（参考 m:x）」记号；带本镜 @图N 引用 ref_tags）。"""
    t0 = float(seg.get("t0") or 0.0)
    tag_by_id: dict[int, str] = {}
    if cards is not None:
        for i, r in enumerate(_sb_seg_refs(seg, cards, character)):
            if r.get("id"):
                tag_by_id[int(r["id"])] = f"@图{i + 1}"
    char_id = int((character or {}).get("id") or 0) if character else 0
    char_tag = tag_by_id.get(char_id) if char_id else None
    out: list[dict[str, Any]] = []
    for s in seg.get("shots") or []:
        tags = [tag_by_id[i] for i in sb.parse_ref_ids(s.get("ref_materials") or []) if i in tag_by_id]
        if char_tag and str(s.get("speaker") or "").strip() == "博主出镜口播" and char_tag not in tags:
            tags.append(char_tag)             # 出镜口播镜：本镜同时参考角色设定图 @图N
        out.append({
            "idx": int(s["idx"]), "t0": round(max(0.0, float(s["t0"]) - t0), 2), "t1": round(max(0.0, float(s["t1"]) - t0), 2),
            "shot_size": str(s.get("shot_size") or ""), "camera": str(s.get("camera") or ""),
            "action": _sb_strip_ref_marks(s.get("action")), "light": str(s.get("light") or ""),
            "dialogue": str(s.get("dialogue") or ""), "speaker": str(s.get("speaker") or ""),
            "performance": str(s.get("performance") or ""), "sfx": hw._sfx_clean(s.get("sfx")),
            "ref_tags": tags,
        })
    return out


def _sb_llm_polish(seg: dict[str, Any], draft: str, *, seg_total: int, use_ref: bool, gen_sfx: bool,
                   instruction: str = "", voice_ref: bool = False, voice_name: str = "",
                   cards: dict[int, dict[str, Any]] | None = None,
                   character: dict[str, Any] | None = None) -> str:
    """shot_prompt_writer 段提示词润色（v0.30.1）：draft（模板稿 / 用户手改稿）→ LLM 润色稿（不校验，调用方校验）。

    instruction = 用户「优化要求」（可空），写进 user 消息；硬规则（台词逐字 / 声音设定逐字 / 参考绑定 @图N 不改名）仍由 SKILL 约束。
    """
    shot_payload = _sb_seg_shot_payload(seg, cards, character)
    sk = ls.compose("shot_prompt_writer")
    fields = {"seg_no": int(seg["seg_no"]), "seg_total": int(seg_total), "seg_dur": round(float(seg["dur"]), 2),
              "total_shots": len(shot_payload), "shots": shot_payload}
    note = ""
    if not use_ref:
        note += "【本段开关】不用参考音色：音频1＝静音、整段无台词——不要写台词「」，不要写「口型与 @音频1 严格同步」。\n"
    elif voice_ref:
        note += ("【本段开关】参考音色＝音色参考模式：@音频1 是绑定音色「" + (voice_name or "绑定音色") + "」的声音样本，不是录好的台词——"
                 "台词照初稿「」逐字念出，句式写「…（@音频1 音色）说：「…」」，不要写成「口播配音 / @音频1 的台词 / 口型与 @音频1 严格同步」。\n")
    if not gen_sfx:
        note += "【本段开关】不生成音效 / 环境底音：不要写 {} 音效，环境底音行照初稿写「本段不要任何音效、不要环境底音」。\n"
    ins = str(instruction or "").strip()[:300]
    ins_line = ("【用户优化要求（在不违反硬规则的前提下尽量满足）】" + ins + "\n") if ins else ""
    umsg = (
        "【本段镜头字段】\n" + st.dumps(fields) + "\n\n" + note +
        "【初稿（按硬规则润色）】\n" + str(draft or "").strip() + "\n" + ins_line +
        f"请输出润色后的完整提示词（六段齐全；【分镜设计】保留全部 {len(shot_payload)} 行镜头、每镜的「（参考 @图N）」、"
        "台词「」逐字、声音设定各行逐字、参考绑定 @图N / @音频1 不改名；不要解释）。"
    )
    text = sv.deepseek_chat(
        [{"role": "system", "content": sk["system"]}, {"role": "user", "content": umsg}],
        temperature=float(sk["temperature"]), model=sk["model"] or None, timeout=150,
    ).strip()
    return text


def _sb_seg_prompt(seg: dict[str, Any], cards: dict[int, dict[str, Any]], settings: dict[str, Any], *,
                   seg_total: int, title: str, aspect: str, character: dict[str, Any] | None = None,
                   opts: dict[str, Any] | None = None, use_llm: bool = True) -> tuple[str, str]:
    """段（生成任务）HappyWan 提示词 v0.30.6：模板初稿（hw.build_segment_prompt 多镜 + 官方 @图N / @音频1）→ LLM 润色 → 校验不过回模板。

    返回 (prompt, source)；source = "llm" | "template"。
    """
    opts = opts or {}
    use_ref = bool(opts.get("use_ref_voice", True))
    gen_bgm = bool(opts.get("gen_bgm", True))
    gen_sfx = bool(opts.get("gen_sfx", True))
    vref = _sb_voice_ref_on(opts)
    vname = str(opts.get("voice_ref_name") or "")
    shot_payload = _sb_seg_shot_payload(seg, cards, character)
    refs = _sb_seg_refs(seg, cards, character)
    ref_tags = [f"@图{i + 1}" for i in range(len(refs))]
    bgm = str(settings.get("happywan_bgm") or "") if gen_bgm else "none"
    amp = str(settings.get("happywan_sfx") or "") if gen_sfx else ""
    tmpl = hw.build_segment_prompt(
        seg_no=int(seg["seg_no"]), seg_total=int(seg_total), duration=float(seg["dur"]), aspect=aspect, title=title,
        shots=shot_payload, refs=refs, bgm=bgm, ambient=amp,
        use_ref_voice=use_ref, gen_sfx=gen_sfx, voice_ref=vref, voice_name=vname,
    )
    if not use_llm:
        return tmpl, "template"
    try:
        text = _sb_llm_polish(seg, tmpl, seg_total=seg_total, use_ref=use_ref, gen_sfx=gen_sfx,
                              voice_ref=vref, voice_name=vname, cards=cards, character=character)
        if _sb_prompt_ok(text, shot_payload, use_ref_voice=use_ref, bgm_on=hw.bgm_enabled(bgm), voice_ref=vref,
                         ref_tags=ref_tags):
            return text, "llm"
    except Exception:  # noqa: BLE001
        pass
    return tmpl, "template"


# ------------------------------------------------------------------ v0.30.0 拆段：智能分组 / 对账 / 段视图 / 段音频

def _sb_seg_cfg(settings: dict[str, Any]) -> tuple[float, int, bool]:
    """拆段配置：(单段最长秒数 ≤30, 单段最多镜头数（0=不限）, 是否按场景边界分段)。

    v0.30.6：默认「只在超过单段时长上限（≤30 秒）时才拆段」——镜头数不限、不按场景切；
    30 秒内一次 HappyWan 任务生成整段（避免有限素材被拆到多段里反复用 → 大量重复镜头）。
    """
    sec = _float(settings.get("sb_seg_max_sec"), 30.0) or 30.0
    sec = max(2.0, min(float(hw.MAX_SEC), sec))
    ms = _int(settings.get("sb_seg_max_shots"), 0)
    ms = max(0, min(hw.MAX_IMAGES, ms))
    by_scene = _bool_on(settings.get("sb_seg_group_by_scene", "0"), False)
    return sec, ms, by_scene


def _sb_seg_plan(shots: list[dict[str, Any]], *, max_sec: float = 30.0, max_shots: int = 0,
                 by_scene: bool = False) -> list[dict[str, Any]]:
    """v0.30.6 智能拆段：连续镜头 → 生成任务；**只在超过单段时长上限时才拆**（默认 ≤30 秒 = 1 段）。

    - 每段 `int(段时长 + 0.999) ≤ int(max_sec)`（HappyWan 单次生成 ≤30 秒，与 duration_opt 向上取整一致）
    - max_shots>0 才限制单段镜头数；by_scene=True 才按场景边界切（默认都关：不再把 30 秒切碎）
    - 必须拆多段（>max_sec）时：在所有「段数最少」的切法里，选**相邻段共用参考素材最少**的切法
      （素材池去重约束：同一张图少跨段复用 → 少生成重复镜头）
    """
    import functools

    n = len(shots)
    if n == 0:
        return []
    durs = [round(float(s["t1"]) - float(s["t0"]), 2) for s in shots]
    refs_of = [frozenset(sb.parse_ref_ids(s.get("ref_materials") or s.get("ref_material_ids") or [])) for s in shots]

    @functools.lru_cache(maxsize=None)
    def _seg_refs(i: int, j: int) -> frozenset[int]:
        return frozenset().union(*refs_of[i:j + 1])

    @functools.lru_cache(maxsize=None)
    def _valid(i: int, j: int) -> bool:
        if max_shots and (j - i + 1) > max_shots:
            return False
        if by_scene:
            for k in range(i + 1, j + 1):
                a, b = shots[k - 1], shots[k]
                if (int(a.get("scene_no") or 0) != int(b.get("scene_no") or 0)
                        and str(a.get("scene_name") or "") != str(b.get("scene_name") or "")):
                    return False
        return int(round(sum(durs[i:j + 1]), 2) + 0.999) <= int(max_sec)

    @functools.lru_cache(maxsize=None)
    def _best(prev_i: int, i: int) -> tuple[int, int, int] | None:
        """上一段 = shots[prev_i..i-1]；从 i 往后覆盖的最优 (段数, 相邻段共用素材数, 本段结束下标)。"""
        best_key: tuple[int, int, int] | None = None
        best_j = -1
        for j in range(n - 1, i - 1, -1):
            if not _valid(i, j):
                continue
            ov = len(_seg_refs(prev_i, i - 1) & _seg_refs(i, j))
            if j == n - 1:
                key = (1, ov, -j)
            else:
                sub = _best(i, j + 1)
                if sub is None:
                    continue
                key = (1 + sub[0], ov + sub[1], -j)
            if best_key is None or key < best_key:
                best_key, best_j = key, j
        if best_key is None:
            return None
        return best_key[0], best_key[1], best_j

    ends: list[int] = []
    i = 0
    prev_i: int | None = None
    while i < n:
        if prev_i is None:
            first: tuple[int, int, int] | None = None
            best_j = -1
            for j in range(n - 1, -1, -1):
                if not _valid(0, j):
                    continue
                if j == n - 1:
                    key = (1, 0, -j)
                else:
                    sub = _best(0, j + 1)
                    if sub is None:
                        continue
                    key = (1 + sub[0], sub[1], -j)
                if first is None or key < first:
                    first, best_j = key, j
            if first is None:                      # 兜底：单镜超过上限 → 一镜一段
                ends = list(range(n))
                break
            j = best_j
        else:
            got = _best(prev_i, i)
            j = got[2] if got else i
        ends.append(j)
        prev_i, i = i, j + 1

    groups: list[list[dict[str, Any]]] = []
    s0 = 0
    for j in ends:
        groups.append(list(shots[s0:j + 1]))
        s0 = j + 1
    out: list[dict[str, Any]] = []
    for k, g in enumerate(groups):
        out.append({"seg_no": k + 1, "idxs": [int(x["idx"]) for x in g],
                    "t0": round(float(g[0]["t0"]), 2), "t1": round(float(g[-1]["t1"]), 2),
                    "dur": round(sum(round(float(x["t1"]) - float(x["t0"]), 2) for x in g), 2)})
    return out


def _seg_state(shots: list[dict[str, Any]]) -> str:
    """段状态（由段内镜头派生，不落库）：全 done → done；有 failed → failed；有 running/queued → running/queued；否则 pending。"""
    states = [str(s.get("state") or "pending") for s in shots]
    if states and all(x == "done" for x in states):
        return "done"
    if any(x == "failed" for x in states):
        return "failed"
    if any(x == "running" for x in states):
        return "running"
    if any(x == "queued" for x in states):
        return "queued"
    return "pending"


def _sb_reconcile_segs(c: Any, pid: int, shots: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """按当前镜头重新规划分段并对账（shot 列表相同的段保留 prompt）；返回 segs 行。"""
    if shots is None:
        shots = st.rows(c, "SELECT * FROM ext_talk_studio_shots WHERE project_id = ? ORDER BY idx, id", (pid,))
    settings = st.get_settings()
    max_sec, max_shots, by_scene = _sb_seg_cfg(settings)
    plan = _sb_seg_plan(shots, max_sec=max_sec, max_shots=max_shots, by_scene=by_scene)
    rows = st.rows(c, "SELECT * FROM ext_talk_studio_segs WHERE project_id = ? ORDER BY seg_no, id", (pid,))
    by_key: dict[tuple[int, ...], dict[str, Any]] = {}
    for r in rows:
        try:
            key = tuple(int(x) for x in json.loads(r.get("shot_idxs") or "[]"))
        except Exception:  # noqa: BLE001
            key = ()
        by_key.setdefault(key, r)
    keep: set[int] = set()
    now = st.now()
    for g in plan:
        key = tuple(g["idxs"])
        r = by_key.get(key)
        if r:
            keep.add(int(r["id"]))
            if int(r["seg_no"]) != g["seg_no"]:
                c.execute("UPDATE ext_talk_studio_segs SET seg_no = ? WHERE id = ?", (g["seg_no"], int(r["id"])))
        else:
            cur = c.execute(
                "INSERT INTO ext_talk_studio_segs(project_id, seg_no, shot_idxs, prompt, prompt_source, created_at, updated_at) "
                "VALUES (?, ?, ?, '', '', ?, ?)", (pid, g["seg_no"], st.dumps(g["idxs"]), now, now))
            keep.add(int(cur.lastrowid))
    for r in rows:
        if int(r["id"]) not in keep:
            c.execute("DELETE FROM ext_talk_studio_segs WHERE id = ?", (int(r["id"]),))
    return st.rows(c, "SELECT * FROM ext_talk_studio_segs WHERE project_id = ? ORDER BY seg_no, id", (pid,))


def _segs_for(c: Any, pid: int) -> list[dict[str, Any]]:
    """项目的生成任务（段）视图：段号 / 镜头 / 时长 / 派生状态 / 提示词 / 引用素材 / 段内镜头。"""
    shots = st.rows(c, "SELECT * FROM ext_talk_studio_shots WHERE project_id = ? ORDER BY idx, id", (pid,))
    if not shots:
        return []
    rows = _sb_reconcile_segs(c, pid, shots)
    mats = st.rows(c, "SELECT * FROM ext_talk_studio_materials WHERE project_id = ? ORDER BY id", (pid,))
    by_idx = {int(s["idx"]): sb.shot_from_row(s) for s in shots}
    by_id = {int(m["id"]): m for m in mats}
    chars = [m for m in mats if str(m.get("kind") or "") == "image" and _sb_channel(m) == "character"]
    out: list[dict[str, Any]] = []
    for r in rows:
        try:
            idxs = [int(x) for x in json.loads(r.get("shot_idxs") or "[]")]
        except Exception:  # noqa: BLE001
            idxs = []
        sl = [by_idx[i] for i in idxs if i in by_idx]
        if not sl:
            continue
        ref_ids: list[int] = []
        for s in sl:
            for i in sb.parse_ref_ids(s.get("ref_materials") or []):
                if i in by_id and i not in ref_ids:
                    ref_ids.append(i)
        ref_ids = ref_ids[: max(1, hw.MAX_IMAGES - 1)]   # 与 _sb_seg_refs 一致：场景图去重全部保留（给角色留 1 个槽）
        refs: list[dict[str, Any]] = []
        for mid in ref_ids:
            m = by_id[mid]
            refs.append({"id": mid, "kind": "scene", "name": str(m.get("name") or m.get("file_name") or ""),
                         "file_name": str(m.get("file_name") or ""), "url": _media_url("uploads", str(m.get("file_name") or ""))})
        for m in chars[:1]:
            refs.append({"id": int(m["id"]), "kind": "character", "name": str(m.get("name") or m.get("file_name") or ""),
                         "file_name": str(m.get("file_name") or ""), "url": _media_url("uploads", str(m.get("file_name") or ""))})
        out.append({
            "seg_no": int(r["seg_no"]), "shot_idxs": idxs,
            "t0": round(float(sl[0]["t0"]), 2), "t1": round(float(sl[-1]["t1"]), 2),
            "dur": round(sum(round(float(s["t1"]) - float(s["t0"]), 2) for s in sl), 2),
            "duration_opt": int(hw.duration_opt(sum(round(float(s["t1"]) - float(s["t0"]), 2) for s in sl))),
            "state": _seg_state(sl),
            "task_id": next((str(s.get("task_id") or "") for s in sl if str(s.get("task_id") or "")), ""),
            "prompt": str(r.get("prompt") or ""), "prompt_source": str(r.get("prompt_source") or ""),
            "error": next((str(s.get("error") or "") for s in sl if str(s.get("error") or "")), ""),
            "file_name": next((str(s.get("file_name") or "") for s in sl if str(s.get("file_name") or "")), ""),
            "refs": refs, "shots": sl,
        })
    return out


def _segs_for_conn(pid: int) -> list[dict[str, Any]]:
    with st.conn() as c:
        return _segs_for(c, pid)


def _sb_cut_clip(src: Path, offset: float, dur: float, dest: Path) -> Path:
    """从段视频里按偏移切出一镜：ffmpeg -ss offset -t dur 重编码（单镜文件给 assemble_storyboard 用）。"""
    dest.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
           "-ss", f"{max(0.0, float(offset)):.3f}", "-i", str(src), "-t", f"{max(0.2, float(dur)):.3f}",
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "16", "-c:a", "aac", "-b:a", "128k",
           "-movflags", "+faststart", str(dest)]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
    if r.returncode != 0 or not dest.is_file() or dest.stat().st_size < 1024:
        raise RuntimeError("段视频切片失败：" + (r.stderr or "")[-200:])
    return dest


def seg_prompt(id: Any = None, seg_no: Any = None, mode: Any = "build", prompt: Any = "", instruction: Any = "",
               **_kw: Any) -> dict[str, Any]:
    """分镜段提示词（v0.30.1）：查看 / 编辑 / LLM 优化**某一段**（生成任务）的 HappyWan 提示词。

    - mode=build：按段内镜头字段重建模板稿（不调 LLM）→ segs.prompt（prompt_source=template）
    - mode=save：保存手改稿（prompt = 编辑后的全文）→ prompt_source=manual
    - mode=optimize：把当前稿（传了 prompt 用它，否则用已保存的；都没有先建模板稿）交 shot_prompt_writer LLM 优化
      （instruction = 优化要求，可空）→ 校验不过报错、不改库；通过 → prompt_source=llm
    段内各镜 shots.prompt 同步写入；gen_shot_video 提交时优先用已保存的 segs.prompt。
    """
    pid = _int(id)
    if not pid:
        return _err("缺少项目 id")
    if str(seg_no if seg_no is not None else "").strip() == "":
        return _err("缺少段号 seg_no")
    segno = _int(seg_no)
    if not segno:
        return _err(f"段号不对：{seg_no}")
    mode = str(mode or "build").strip().lower()
    if mode not in ("build", "save", "optimize"):
        return _err(f"不支持的 mode：{mode}（build / save / optimize）")
    st.ensure_seed()
    settings = st.get_settings()
    with st.conn() as c:
        row = st.one(c, "SELECT * FROM ext_talk_studio_projects WHERE id = ?", (pid,))
        if not row:
            return _err(f"项目不存在：{pid}", "not_found")
        mats = st.rows(c, "SELECT * FROM ext_talk_studio_materials WHERE project_id = ? ORDER BY id", (pid,))
        segs = _segs_for(c, pid)
    seg = next((sg for sg in segs if int(sg["seg_no"]) == segno), None)
    if not seg:
        return _err(f"没有第 {segno} 段（现有 1~{len(segs)} 段）", "not_found")
    cards = _sb_cards_map(mats)
    opts = _sb_gen_opts(row)
    character = _sb_character(mats, opts)
    use_ref = bool(opts.get("use_ref_voice", True))
    gen_bgm = bool(opts.get("gen_bgm", True))
    gen_sfx = bool(opts.get("gen_sfx", True))
    vref = _sb_voice_ref_on(opts)
    if vref:
        with st.conn() as c:
            _smp = _sb_voice_sample(c, row)
        if _smp:
            opts["voice_ref_name"] = _smp["voice_name"]
    aspect = hw.aspect_of(str(settings.get("rh_aspect") or "9:16"))
    title = str(row.get("title") or "").strip()
    seg_total = len(segs)
    payload = _sb_seg_shot_payload(seg, cards, character)
    ref_tags = _sb_seg_ref_tags(seg, cards, character)
    bgm = str(settings.get("happywan_bgm") or "") if gen_bgm else "none"
    bgm_on = hw.bgm_enabled(bgm)
    text = str(prompt or "").strip()
    note, src = "", ""

    if mode == "build":
        text, src = _sb_seg_prompt(seg, cards, settings, seg_total=seg_total, title=title, aspect=aspect,
                                   character=character, opts=opts, use_llm=False)
        note = "已生成模板提示词"
    elif mode == "save":
        if not text:
            return _err("提示词为空，没保存：要重建模板稿请点「重建模板稿」")
        src = "manual"
        note = "提示词修改已保存"
        if not _sb_prompt_ok(text, payload, use_ref_voice=use_ref, bgm_on=bgm_on, voice_ref=vref, ref_tags=ref_tags):
            note += "（提醒：没通过合规校验——六段齐全 / 台词「」逐字 / @图N @音频1 引用 / BGM 行，可以再改改）"
    else:  # optimize
        base = text or str(seg.get("prompt") or "").strip()
        if not base:
            base, _ = _sb_seg_prompt(seg, cards, settings, seg_total=seg_total, title=title, aspect=aspect,
                                     character=character, opts=opts, use_llm=False)
        if not sv.deepseek_key():
            return _err("未配置 DEEPSEEK_API_KEY（Desktop 设置 → 模型与 API Key），没法做 LLM 优化")
        try:
            out = _sb_llm_polish(seg, base, seg_total=seg_total, use_ref=use_ref, gen_sfx=gen_sfx,
                                 instruction=str(instruction or ""), voice_ref=vref,
                                 voice_name=str(opts.get("voice_ref_name") or ""),
                                 cards=cards, character=character)
        except Exception as exc:  # noqa: BLE001
            return _err("LLM 优化失败：" + str(exc)[:200])
        if not _sb_prompt_ok(out, payload, use_ref_voice=use_ref, bgm_on=bgm_on, voice_ref=vref, ref_tags=ref_tags):
            return _err("LLM 优化稿没通过合规校验（六段齐全 / 台词「」逐字 / 声音设定），已保留原稿；可以再点一次「LLM 优化」或手工调整")
        text, src = out, "llm"
        note = "LLM 已优化提示词"

    now = st.now()
    with st.conn() as c:
        c.execute("UPDATE ext_talk_studio_segs SET prompt = ?, prompt_source = ?, updated_at = ? WHERE project_id = ? AND seg_no = ?",
                  (text, src, now, pid, segno))
        for i in seg["shot_idxs"]:
            c.execute("UPDATE ext_talk_studio_shots SET prompt = ?, updated_at = ? WHERE project_id = ? AND idx = ?",
                      (text, now, pid, int(i)))
    return _ok(f"{note}：段 {segno}（{len(text)} 字）", {"project_id": pid, "seg_no": segno, "prompt": text,
                                                       "prompt_source": src, "segs": _segs_for_conn(pid)})


def estimate_cost(id: Any = None, engine: Any = "", resolution: Any = "", **_kw: Any) -> dict[str, Any]:
    """分镜模式费用预估（v0.30.0：按生成任务（段）算 —— 每段 duration_opt(段总时长) × 单价）。"""
    pid = _int(id)
    if not pid:
        return _err("缺少项目 id")
    st.ensure_seed()
    settings = st.get_settings()
    with st.conn() as c:
        row = st.one(c, "SELECT * FROM ext_talk_studio_projects WHERE id = ?", (pid,))
        if not row:
            return _err(f"项目不存在：{pid}", "not_found")
        segs = _segs_for(c, pid)
    if not segs:
        return _err("还没有分镜脚本：先调 talk_studio__gen_script")
    res = str(resolution or "").strip() or str(settings.get("happywan_resolution") or hw.DEFAULT_RESOLUTION).strip()
    if res not in hw.RESOLUTIONS:
        res = hw.DEFAULT_RESOLUTION
    price = _sb_price(settings, res)
    rows_: list[dict[str, Any]] = []
    total_all = 0.0
    total_pending = 0.0
    for sg in segs:
        dopt = int(hw.duration_opt(sg["dur"]))
        cost = round(dopt * price, 2)
        total_all += cost
        if sg["state"] != "done":
            total_pending += cost
        rows_.append({"seg_no": sg["seg_no"], "shot_idxs": sg["shot_idxs"], "dur": sg["dur"], "duration_opt": dopt,
                      "cost": cost, "state": sg["state"]})
    n_pending = sum(1 for x in rows_ if x["state"] != "done")
    total_opt = sum(x["duration_opt"] for x in rows_)
    return _ok(
        f"分镜 {len(rows_)} 段（每段 ≤{int(hw.MAX_SEC)} 秒）：全部 ≈ {round(total_all, 2)} 元，未生成（{n_pending} 段）≈ {round(total_pending, 2)} 元"
        f"（HappyWan {res}，{price:g} 元/秒，合计 {total_opt} 秒）",
        {"project_id": pid, "engine": "happywan", "resolution": res, "price_per_sec": price,
         "segs": rows_, "n_segs": len(rows_), "total_sec": total_opt,
         "total_cost": round(total_all, 2), "pending_cost": round(total_pending, 2)},
    )


def gen_shot_video(id: Any = None, seg_no: Any = None, shot_idx: Any = None, resolution: Any = "", force: Any = 0,
                   confirm: Any = 0, dry_run: Any = 0, prompt_extra: Any = "",
                   **_kw: Any) -> dict[str, Any]:
    """分镜模式「逐镜生成」（v0.30.0 拆段版）：按**生成任务（段）**提交 HappyWan —— 一段 = 1~N 个连续镜头，≤30 秒。

    - seg_no 留空 = 全部未完成的段；也可传 "1,3"；shot_idx 仍可用（选包含这些镜头的段）。
    - force=1 已完成/生成中的也重做；dry_run=1 只出每段提示词（写回 segs.prompt + 段内各镜 shots.prompt）；confirm 不是 1 只返回 need_confirm + 报价。
    - 每段：参考图（段内镜头引用的场景图去重全部保留 + 角色设定图）按上传顺序直传 LoadImage 图01..图N，提示词按官方指南写 @图1..@图N；音频1＝**绑定音色的参考音频样本**（voices.ref_audio）——HappyWan 官方「音色参考」：只参考说话音色，台词按提示词「」念出。
    - v0.32.0：TTS / 按镜配音已移除 —— 音频1 只有「音色参考」一种来源；use_ref_voice=0（不要参考音色）直接报错「分镜模式必须有参考音频」；不再自动补配音、没有 auto_tts 参数。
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
        mats = st.rows(c, "SELECT * FROM ext_talk_studio_materials WHERE project_id = ? ORDER BY id", (pid,))
        segs = _segs_for(c, pid)
    opts = _sb_gen_opts(row)
    use_ref = bool(opts.get("use_ref_voice", True))
    # v0.32.0：音频1 只有「音色参考」一种模式（绑定音色的参考音频样本，模型按提示词「」念台词）
    if not use_ref:
        return _err("分镜模式必须有参考音频：请先 set_storyboard_options(id=…, use_ref_voice=1)（音频1＝绑定音色的参考音频样本，HappyWan 音色参考）；不再支持静音/无参考音频")
    if not segs:
        return _err("还没有分镜脚本：先调 talk_studio__gen_script")
    cards = _sb_cards_map(mats)
    character = _sb_character(mats, opts)
    audio_mode = "voice_ref"
    with st.conn() as c:
        voice_sample = _sb_voice_sample(c, row)
    if voice_sample:
        opts["voice_ref_name"] = voice_sample["voice_name"]

    want_seg: set[int] = set()
    if str(seg_no if seg_no is not None else "").strip():
        want_seg = {int(x) for x in re.split(r"[,，\s]+", str(seg_no).strip()) if x.isdigit()}
    want_shot = set(sb.parse_ref_ids(shot_idx)) if str(shot_idx if shot_idx is not None else "").strip() else set()
    if want_seg:
        picked = [sg for sg in segs if int(sg["seg_no"]) in want_seg]
    elif want_shot:
        picked = [sg for sg in segs if set(sg["shot_idxs"]) & want_shot]
    else:
        picked = list(segs)
    if not picked:
        return _err(f"没有匹配的生成任务：seg_no={seg_no}（现有 1~{len(segs)} 段）", "not_found")
    if not _bool_on(force, False):
        targets = [sg for sg in picked if sg["state"] not in ("queued", "running", "done")]
    else:
        targets = picked

    res = str(resolution or "").strip() or str(settings.get("happywan_resolution") or hw.DEFAULT_RESOLUTION).strip()
    if res not in hw.RESOLUTIONS:
        res = hw.DEFAULT_RESOLUTION
    aspect = hw.aspect_of(str(settings.get("rh_aspect") or "9:16"))
    title = str(row.get("title") or "").strip()
    seg_total = len(segs)
    extra_txt = str(prompt_extra or "").strip()[:300]

    if _bool_on(dry_run, False):
        out = []
        now_ = st.now()
        for sg in targets:
            cur, cur_src = str(sg.get("prompt") or "").strip(), str(sg.get("prompt_source") or "")
            if cur and cur_src in ("manual", "llm") and not _bool_on(force, False):
                pr, src = cur, cur_src            # v0.30.1：不覆盖用户手改 / LLM 优化过的稿
            else:
                pr, src = _sb_seg_prompt(sg, cards, settings, seg_total=seg_total, title=title, aspect=aspect,
                                         character=character, opts=opts)
            out.append({"seg_no": sg["seg_no"], "shot_idxs": sg["shot_idxs"], "dur": sg["dur"],
                        "duration_opt": sg["duration_opt"], "prompt_source": src, "prompt": pr})
            with st.conn() as c:
                c.execute("UPDATE ext_talk_studio_segs SET prompt = ?, prompt_source = ?, updated_at = ? WHERE project_id = ? AND seg_no = ?",
                          (pr, src, now_, pid, int(sg["seg_no"])))
                for i in sg["shot_idxs"]:
                    c.execute("UPDATE ext_talk_studio_shots SET prompt = ?, updated_at = ? WHERE project_id = ? AND idx = ?",
                              (pr, now_, pid, int(i)))
        return _ok(f"已生成 {len(out)} 段提示词（dry_run，未提交；已存到各生成任务）",
                   {"project_id": pid, "prompts": out, "resolution": res, "segs": _segs_for_conn(pid)})

    price = _sb_price(settings, res)
    cost = round(sum(int(hw.duration_opt(sg["dur"])) * price for sg in targets), 2)
    secs = sum(int(hw.duration_opt(sg["dur"])) for sg in targets)

    if not _bool_on(confirm, False):
        if not targets:
            return _ok("没有待生成的段（都已生成/生成中）；要重做传 force=1", {"project_id": pid, "submitted": [], "segs": segs})
        tts_tip = (f"；音频1＝绑定音色「{(voice_sample or {}).get('voice_name') or '绑定音色'}」的参考音频（HappyWan 音色参考："
                   "模型按提示词台词念）" if voice_sample
                   else "；注意：项目还没有可用的参考音频（提交时会报错）")
        return _err(
            f"还没确认：本次 {len(targets)} 段（合计 {secs} 秒）≈ {cost:g} 元（HappyWan {res}，{price:g} 元/秒）{tts_tip}；"
            f"确认后加 confirm=1 再调（可先 dry_run=1 看提示词）",
            "need_confirm",
        )

    if not sv.rh_key():
        return _err("未配置 RunningHub API Key（Desktop 设置 → AIGC 平台 → RunningHub）")
    if not targets:
        return _ok("没有待生成的段（都已生成/生成中）；要重做传 force=1", {"project_id": pid, "submitted": [], "segs": segs})

    # ---- 音频1（v0.32.0）：绑定音色的参考音频样本 → 官方「音色参考」（只参考音色，台词由模型按提示词「」念出）
    dl = st.downloads_dir()
    up = st.uploads_dir()
    if not voice_sample or not str(voice_sample.get("file_name") or "").strip():
        return _err("分镜模式必须有参考音频：还没有可用的参考音频（角色没绑定、项目也没设默认）→ 先到 ③「角色 · 参考音频 · BGM」上传参考音频并绑定")
    if not (up / voice_sample["file_name"]).is_file():
        return _err(f"参考音频「{voice_sample.get('voice_name') or ''}」的文件缺失：uploads/{voice_sample['file_name']} → 到 ③ 重新上传参考音频")
    auto_tts_info = (f"；音频1＝音色参考「{voice_sample.get('voice_name') or '绑定音色'}」的参考音频"
                     "（HappyWan 音色参考：模型按提示词台词念）")
    # ---- 参考图检查
    for sg in targets:
        refs = _sb_seg_refs(sg, cards, character)
        if not refs:
            return _err(f"第 {sg['seg_no']} 段没有可用参考图（段内镜头 ref_materials 的素材没做视觉分析或已删除）：先 analyze_materials 或 update_script 换参考图")
        for r in refs:
            if not (up / r["file_name"]).is_file():
                return _err(f"第 {sg['seg_no']} 段参考图文件丢失：{r['file_name']}")

    app_id = str(settings.get("happywan_app_id") or hw.APP_ID).strip() or hw.APP_ID
    seg_dir = dl / "_shots" / f"p{pid}"
    seg_dir.mkdir(parents=True, exist_ok=True)
    submitted: list[dict[str, Any]] = []
    failed: list[dict[str, Any]] = []
    for sg in targets:
        segno = int(sg["seg_no"])
        prompt, src = "", ""
        try:
            refs = _sb_seg_refs(sg, cards, character)
            paths = [up / r["file_name"] for r in refs][:hw.MAX_IMAGES]   # v0.30.6：多参考图按 @图1..@图N 顺序直传（不拼参考板）
            audio_path = up / str(voice_sample["file_name"])      # 音色参考：绑定音色的参考音频样本
            if str(sg.get("prompt") or "").strip():
                prompt, src = str(sg["prompt"]).strip(), (str(sg.get("prompt_source") or "") or "saved")
            else:
                prompt, src = _sb_seg_prompt(sg, cards, settings, seg_total=seg_total, title=title, aspect=aspect,
                                             character=character, opts=opts)
            if extra_txt:
                prompt = prompt.rstrip() + "\n【补充要求】" + extra_txt + "\n"
            img_names = [sv.rh_app_upload(p) for p in paths]
            aud_name = sv.rh_app_upload(audio_path)
            dopt = hw.duration_opt(sg["dur"])
            ov = hw.submit_overrides(image_names=img_names, audio_name=aud_name, prompt=prompt, duration_opt=dopt,
                                     resolution=res, aspect=aspect)
            tid = sv.rh_app_submit(app_id, ov)
        except Exception as exc:  # noqa: BLE001
            msg = str(exc)[:200]
            failed.append({"seg_no": segno, "error": msg})
            now_ = st.now()
            with st.conn() as c:
                if prompt:
                    c.execute("UPDATE ext_talk_studio_segs SET prompt = ?, prompt_source = ?, updated_at = ? WHERE project_id = ? AND seg_no = ?",
                              (prompt, src, now_, pid, segno))
                for s in sg["shots"]:
                    c.execute("UPDATE ext_talk_studio_shots SET state = 'failed', error = ?, updated_at = ? WHERE id = ?",
                              (msg, now_, int(s["id"])))
            continue
        now_ = st.now()
        with st.conn() as c:
            c.execute("UPDATE ext_talk_studio_segs SET prompt = ?, prompt_source = ?, updated_at = ? WHERE project_id = ? AND seg_no = ?",
                      (prompt, src, now_, pid, segno))
            for s in sg["shots"]:
                c.execute("UPDATE ext_talk_studio_shots SET state = 'queued', task_id = ?, engine = 'happywan', prompt = ?, "
                          "error = '', file_name = '', duration = 0, updated_at = ? WHERE id = ?",
                          (tid, prompt, now_, int(s["id"])))
        submitted.append({"seg_no": segno, "task_id": tid, "dur": sg["dur"], "duration_opt": dopt,
                          "shot_idxs": sg["shot_idxs"], "prompt_source": src, "audio_mode": audio_mode})

    with st.conn() as c:
        st.add_task(
            c, project_id=pid, step="shot",
            status=("failed" if failed and not submitted else "running"),
            message=(f"分镜拆段生成：已提交 {len(submitted)}/{len(targets)} 段（共 {sum(len(x['shot_idxs']) for x in submitted)} 镜），"
                     f"失败 {len(failed)}（HappyWan {res}，约 {cost:g} 元）")[:300],
            result_json=st.dumps({"engine": "happywan", "resolution": res, "submitted": len(submitted),
                                  "failed": len(failed), "cost_est": cost}),
        )

    if failed and not submitted:
        return _err("提交 HappyWan 分镜任务失败：" + failed[0]["error"])
    msg = f"已提交 {len(submitted)} 段 HappyWan 任务（{secs} 秒，约 {cost:g} 元）{auto_tts_info}；用 talk_studio__shot_status(id={pid}) 查进度"
    if failed:
        msg += f"；{len(failed)} 段提交失败：" + failed[0]["error"][:80]
    return _ok(msg, {"project_id": pid, "submitted": submitted, "failed": failed, "resolution": res,
                     "cost_est": cost, "audio_mode": audio_mode,
                     "voice_ref": voice_sample or {},
                     "segs": _segs_for_conn(pid)})


def _shots_for_conn(pid: int) -> list[dict[str, Any]]:
    with st.conn() as c:
        return _shots_for(c, pid)


def shot_status(id: Any = None, shot_idx: Any = None, **_kw: Any) -> dict[str, Any]:
    """查生成任务（段）进度：段 SUCCESS → 下载 segs_p{id}_g{NN}.mp4 → 按段内偏移切出 shot_p{id}_s{NN}.mp4（镜头 done）。

    shot_idx 留空 = 全部段；已 done 的段跳过。全部镜头 done 时返回 all_done=true。
    """
    pid = _int(id)
    if not pid:
        return _err("缺少项目 id")
    with st.conn() as c:
        row = st.one(c, "SELECT * FROM ext_talk_studio_projects WHERE id = ?", (pid,))
        if not row:
            return _err(f"项目不存在：{pid}", "not_found")
        segs = _segs_for(c, pid)
    if not segs:
        return _err("还没有分镜脚本")
    want = set(sb.parse_ref_ids(shot_idx)) if str(shot_idx if shot_idx is not None else "").strip() else set()
    sel = [sg for sg in segs if (not want or (set(sg["shot_idxs"]) & want))]
    dl = st.downloads_dir()
    for sg in sel:
        state = sg["state"]
        tid = str(sg.get("task_id") or "").strip()
        if state == "done" or not tid:
            continue
        try:
            q = sv.rh_query(tid)
        except Exception:  # noqa: BLE001
            continue
        stt = str(q.get("status") or "").upper()
        segno = int(sg["seg_no"])
        if stt == "SUCCESS":
            url = sv.rh_result_url(q)
            if not url:
                with st.conn() as c:
                    for s in sg["shots"]:
                        c.execute("UPDATE ext_talk_studio_shots SET state = 'failed', error = ?, updated_at = ? WHERE id = ?",
                                  ("RunningHub 任务完成但没有返回视频地址", st.now(), int(s["id"])))
                continue
            dest = dl / f"segs_p{pid}_g{segno:02d}.mp4"
            tmp = dl / f"segs_p{pid}_g{segno:02d}.tmp.mp4"
            try:
                sv.rh_download(url, tmp)
                os.replace(tmp, dest)
            except Exception as exc:  # noqa: BLE001
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass
                with st.conn() as c:
                    for s in sg["shots"]:
                        c.execute("UPDATE ext_talk_studio_shots SET state = 'running', error = ?, updated_at = ? WHERE id = ?",
                                  (("下载失败（下次重试）：" + str(exc))[:200], st.now(), int(s["id"])))
                continue
            seg_t0 = float(sg["t0"])
            for s in sg["shots"]:
                idx = int(s["idx"])
                off = max(0.0, float(s["t0"]) - seg_t0)
                sdur = round(float(s["t1"]) - float(s["t0"]), 2)
                shot_path = dl / f"shot_p{pid}_s{idx:02d}.mp4"
                try:
                    _sb_cut_clip(dest, off, sdur, shot_path)
                    meta = _probe_video(shot_path)
                except Exception as exc:  # noqa: BLE001
                    with st.conn() as c:
                        c.execute("UPDATE ext_talk_studio_shots SET state = 'failed', error = ?, updated_at = ? WHERE id = ?",
                                  (("段视频切片失败：" + str(exc))[:200], st.now(), int(s["id"])))
                    continue
                with st.conn() as c:
                    c.execute(
                        "UPDATE ext_talk_studio_shots SET state = 'done', file_name = ?, duration = ?, error = '', updated_at = ? WHERE id = ?",
                        (shot_path.name, float(meta.get("duration") or sdur), st.now(), int(s["id"])),
                    )
        elif stt in ("FAILED", "CANCEL", "CANCELED", "ERROR"):
            em = str(q.get("errorMessage") or q.get("errorCode") or "任务失败")[:200]
            with st.conn() as c:
                for s in sg["shots"]:
                    c.execute("UPDATE ext_talk_studio_shots SET state = 'failed', error = ?, updated_at = ? WHERE id = ?",
                              (em, st.now(), int(s["id"])))
        else:
            if state in ("queued", "pending"):
                with st.conn() as c:
                    for s in sg["shots"]:
                        c.execute("UPDATE ext_talk_studio_shots SET state = 'running', updated_at = ? WHERE id = ?",
                                  (st.now(), int(s["id"])))

    with st.conn() as c:
        views = _shots_for(c, pid)
        segs2 = _segs_for(c, pid)
        counts: dict[str, int] = {}
        for v in views:
            counts[v["state"]] = counts.get(v["state"], 0) + 1
        all_done = bool(views) and all(v["state"] == "done" for v in views)
        if all_done and counts.get("done"):
            last = st.one(c, "SELECT * FROM ext_talk_studio_tasks WHERE project_id = ? AND step = 'shot' ORDER BY id DESC LIMIT 1", (pid,))
            if last and last.get("status") != "success":
                c.execute("UPDATE ext_talk_studio_tasks SET status = 'success', message = ?, finished_at = ? WHERE id = ?",
                          (f"分镜拆段生成全部完成：{len(segs2)} 段 / {len(views)} 镜（HappyWan）", st.now(), int(last["id"])))

    seg_counts: dict[str, int] = {}
    for sg in segs2:
        seg_counts[sg["state"]] = seg_counts.get(sg["state"], 0) + 1
    state_txt = "，".join(f"{k} {v}" for k, v in sorted(counts.items()))
    seg_txt = "，".join(f"{k} {v}" for k, v in sorted(seg_counts.items()))
    if all_done:
        msg = f"全部 {len(views)} 镜已生成（{state_txt}；{len(segs2)} 段 {seg_txt}）；下一步 talk_studio__assemble_storyboard(id={pid})：按镜拼接 + 逐镜字幕 + BGM"
    else:
        msg = f"分镜进度：{state_txt}（共 {len(views)} 镜）｜生成任务 {len(segs2)} 段：{seg_txt}"
    return _ok(msg, {"project_id": pid, "shots": views, "segs": segs2, "counts": counts, "seg_counts": seg_counts,
                     "all_done": all_done, "done": counts.get("done", 0), "total": len(views)})


# ------------------------------------------------------------------ 分镜模式（v0.27.0）：分镜成片拼接（assemble_storyboard）

def _sb_story_subs(shots: list[dict[str, Any]], style: dict[str, Any], max_chars: int = 0) -> list[dict[str, Any]]:
    """逐镜字幕：每镜台词 → 1~N 条（按 max_chars 切），时间落在本镜 [t0, t1]，有 audio_dur 就压实到配音时长。"""
    max_chars = int(max_chars or style.get("max_chars") or 14)
    subs: list[dict[str, Any]] = []
    for s in shots:
        dlg = strip_markers(str(s.get("dialogue") or "")).strip()
        if not dlg or str(s.get("speaker") or "").strip() == "无人声":
            continue
        t0, t1 = float(s.get("t0") or 0.0), float(s.get("t1") or 0.0)
        if t1 - t0 < 0.25:
            continue
        ad = float(s.get("audio_dur") or 0.0)
        st_ = t0 + 0.06
        en_ = (st_ + ad + 0.12) if ad > 0 else (t1 - 0.08)
        en_ = max(min(t1, st_ + 0.3), min(en_, t1 - 0.04))
        try:
            lines = sv.split_subtitle_lines(dlg, max_chars=max_chars) or [dlg]
        except Exception:  # noqa: BLE001
            lines = [dlg]
        if len(lines) == 1:
            subs.append({"start": round(st_, 2), "end": round(en_, 2), "text": lines[0], "shot_idx": int(s["idx"])})
            continue
        w = [max(1, len(re.sub(r"\s+", "", x))) for x in lines]
        tot = float(sum(w))
        cur = st_
        for i, (ln, wi) in enumerate(zip(lines, w)):
            nxt = en_ if i == len(lines) - 1 else cur + (en_ - st_) * wi / tot
            subs.append({"start": round(cur, 2), "end": round(max(cur + 0.25, nxt), 2), "text": ln,
                         "shot_idx": int(s["idx"])})
            cur = nxt
    return subs


def assemble_storyboard(
    id: Any = None,
    label: Any = "",
    bgm: Any = None,
    bgm_vol: Any = "",
    set_final: Any = "1",
    title_text: Any = "",
    ending_text: Any = "",
    crf: Any = "",
    fps: Any = "",
    **_kw: Any,
) -> dict[str, Any]:
    """分镜模式第 5 步：按镜头顺序拼接（裁到脚本时长）+ 逐镜字幕 + 可选 BGM → storyboard_p{id}.mp4。

    - 每镜必须 state=done 且文件在（否则 shots_not_ready，列出缺哪几镜）
    - 每镜裁到 t1−t0；视频短了 → 冻最后一帧补齐；没音轨 → 垫静音
    - 字幕：每镜 dialogue（去【】语气标记）按 max_chars 切条，时间落在 [t0, t1]，有 audio_dur 就压实到配音时长
    - bgm：None（不传）= 沿用项目 bgm_material_id（没设就不加）；"" / "none" = 不加；
           "m:<素材id>" / 文件名 / 绝对路径 = 额外叠一条配乐（分镜每镜 HappyWan 音频自带 BGM/环境声，通常不用再叠）
    - 产物登记成片版本（kind=edit，label 默认「分镜成片」，overwrite 原地覆盖）；subtitle_json / subtitle_file 同步写入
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
        shots = st.rows(c, "SELECT * FROM ext_talk_studio_shots WHERE project_id = ? ORDER BY idx", (pid,))
    if not shots:
        return _err("还没有分镜脚本：先调 talk_studio__gen_script")
    views = [sb.shot_from_row(r) for r in shots]

    dl = st.downloads_dir()
    missing: list[str] = []
    for v in views:
        fn = str(v.get("file_name") or "")
        if str(v.get("state") or "") != "done" or not fn or not (dl / fn).is_file():
            missing.append(f"第 {v['idx']} 镜（{v.get('state') or 'pending'}）")
    if missing:
        return _err("还有镜头没生成好：" + "、".join(missing[:10])
                    + "；先 talk_studio__shot_status 查进度，缺的用 talk_studio__gen_shot_video(shot_idx=…, confirm=1) 补",
                    "shots_not_ready")

    clips: list[dict[str, Any]] = []
    for v in views:
        d = round(float(v["t1"]) - float(v["t0"]), 3)
        if d <= 0.1:
            return _err(f"第 {v['idx']} 镜时长异常：{d}s")
        clips.append({"file": dl / str(v["file_name"]), "dur": d})

    m0 = _probe_video(clips[0]["file"])
    width = int(m0.get("width") or 0) or 768
    height = int(m0.get("height") or 0) or 1376
    fps_i = _int(fps, 0) or _int(settings.get("auto_edit_fps"), 30) or 30
    crf_i = _int(crf, 0) or _int(settings.get("auto_edit_crf"), 20) or 20
    total = round(sum(c["dur"] for c in clips), 3)
    style = _edit_style(row, {})
    # 字号按画幅宽度等比缩放（字幕样式默认值是按 1080 宽调的；480p 竖屏直接 58 号会左右出画）
    sub_size = max(18, min(140, int(round(float(style["sub_size"]) * width / 1080.0))))
    sub_outline_w = max(1.0, round(float(style["sub_outline_w"]) * width / 1080.0, 1))
    max_chars = max(6, min(int(style["max_chars"]), int(width * 0.92 / max(1, sub_size))))
    subs = _sb_story_subs(views, style, max_chars=max_chars)

    ttxt = str(title_text or "").strip()
    etxt = str(ending_text or "").strip()
    es: float | None = None
    if etxt:
        es = max(0.0, min(max(total - 1.15, (float(subs[-1]["start"]) + 0.3) if subs else 0.0), total - 0.3))

    try:
        if bgm is None:
            saved_mid = _int(row.get("bgm_material_id")) or 0
            bgm_sel: Any = f"m:{saved_mid}" if saved_mid else ""
        else:
            bgm_sel = bgm
        bgm_path, _bgm_mid = _resolve_bgm(pid, bgm_sel)
    except ValueError as exc:
        return _err(str(exc))
    vol = _float(bgm_vol, _float(settings.get("auto_edit_bgm_vol"), 0.12))

    t0 = time.time()
    rtd = st.plugin_data_root() / "_runtime" / f"p{pid}"
    rtd.mkdir(parents=True, exist_ok=True)
    fname = f"storyboard_p{pid}.mp4"
    out_path = dl / fname
    tmp_out = dl / f"storyboard_p{pid}.tmp.mp4"
    try:
        concat_path = rtd / "sb_concat.mp4"
        tl.concat_clips(clips, concat_path, width=width, height=height, fps=fps_i, crf=16)
        ass_text = tl.timeline_ass(
            subs, width=width, height=height, duration=total,
            sub_font=style["font"], sub_size=sub_size, sub_color=style["sub_color"],
            sub_outline_color=style["sub_outline_color"], sub_outline_w=sub_outline_w,
            sub_x=float(style["sub_x"]), sub_y=float(style["sub_y"]),
            title_enabled=bool(ttxt), title_text=ttxt,
            ending_enabled=bool(etxt), ending_text=etxt, ending_start=es,
        )
        ass_path = rtd / "sb.ass"
        ass_path.write_text(ass_text, encoding="utf-8-sig")
        tl.render_timeline(concat_path, [], ass_path, tmp_out, width=width, height=height, duration=total,
                           fps=fps_i, crf=crf_i, bgm=bgm_path, bgm_vol=vol, workdir=rtd)
        os.replace(tmp_out, out_path)
    except Exception as exc:  # noqa: BLE001
        try:
            tmp_out.unlink(missing_ok=True)
        except OSError:
            pass
        with st.conn() as c:
            st.add_task(c, project_id=pid, step="assemble", status="failed", message=str(exc)[:300])
        return _err(f"分镜拼接失败：{exc}")

    srt_name = f"storyboard_p{pid}.srt"
    try:
        (dl / srt_name).write_text(sv.to_srt(subs), encoding="utf-8")
    except Exception:  # noqa: BLE001
        srt_name = ""
    meta = _probe_video(out_path)
    dur_final = float(meta.get("duration") or total)
    plan = {
        "engine": "storyboard",
        "duration": round(dur_final, 3),
        "fps": fps_i,
        "crf": crf_i,
        "shots": [{"idx": v["idx"], "file": v["file_name"], "dur": round(float(v["t1"]) - float(v["t0"]), 2)} for v in views],
        "subs": len(subs),
        "sub_size": sub_size,
        "max_chars": max_chars,
        "bgm": (bgm_path.name if bgm_path else ""),
        "bgm_vol": vol,
        "title": ttxt,
        "ending": etxt,
    }
    with st.conn() as c:
        _cur_st = str((st.one(c, "SELECT status FROM ext_talk_studio_projects WHERE id = ?", (pid,)) or {}).get("status") or "")
        _new_st = "video" if _cur_st != "video" else _cur_st
        c.execute(
            "UPDATE ext_talk_studio_projects SET edit_file = ?, subtitle_file = ?, subtitle_json = ?, edit_style = ?, status = ?, updated_at = ? WHERE id = ?",
            (fname, srt_name, st.dumps(subs), st.dumps(style), _new_st, st.now(), pid),
        )
        st.add_task(c, project_id=pid, step="assemble", status="success",
                    message=(f"分镜拼接完成：{len(views)} 镜 {dur_final:.1f}s，字幕 {len(subs)} 条，"
                             f"{('BGM ' + bgm_path.name) if bgm_path else '无额外 BGM'}（{round(time.time() - t0, 1)}s）")[:300],
                    result_json=st.dumps(plan))
        _register_output(c, pid, kind="edit", label=str(label or "分镜成片"), file_name=fname, source="storyboard_engine",
                         duration=dur_final, width=int(meta.get("width") or width), height=int(meta.get("height") or height),
                         meta=plan, set_final=_bool_on(set_final, True), overwrite=True)
        row2 = st.one(c, "SELECT * FROM ext_talk_studio_projects WHERE id = ?", (pid,))
        full = _project_full(c, row2 or {})
    bgm_note = f"，BGM {bgm_path.name}（音量 {vol:g}）" if bgm_path else "，无额外 BGM"
    return _ok(f"分镜成片已合成：{len(views)} 镜 {dur_final:.1f}s，字幕 {len(subs)} 条{bgm_note}",
               {"project": full, "file_name": fname, "plan": plan})
