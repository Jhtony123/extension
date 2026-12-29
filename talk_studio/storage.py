"""talk_studio 存储辅助：SQLite（data/extensions/talk_studio/plugin.db）。"""
from __future__ import annotations

import json
import re
import shutil
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator

from extensions.paths import plugin_data_root as _plugin_data_root, plugin_db_path, plugin_uploads_dir

PLUGIN_NAME = "talk_studio"

_SCHEMA_PATH = Path(__file__).with_name("schema.sql")
SCHEMA = _SCHEMA_PATH.read_text(encoding="utf-8")

DEFAULT_SETTINGS = {
    "rh_app_id": "2132020791385616385",
    "rh_aspect": "9:16 (Portrait Widescreen)",
    "rh_megapixels": "1",
    "scene_file": "",
    "tts_model": "cosyvoice-v3.5-plus",
    # 不再预置默认镜头提示词：生成视频时由 LLM 按项目信息动态生成
    "video_prompt": "",
    "max_duration": "0",
    "video_chunk_sec": "15",
    # 数字人视频引擎默认 happywan（2026-12-27 用户定策）：happywan（RunningHub HappyWan 参考生视频，480p ≈0.38 元/秒）
    # 其它：runninghub（付费云 Minimax 数字人，约 0.055 元/秒）/ local_comfyui（本机 ComfyUI MiniMax H3 R2V，0 费用）
    "video_engine": "happywan",
    "comfyui_url": "http://127.0.0.1:8188",
    "local_dh_chunk_sec": "10",
    "local_dh_crop_x": "0.5",
    # Tela 显存预算：auto = 跟手动跑工作流一样让 Tela 自适应显卡；也可指定 24gb / 16gb / 12gb / 8gb / 6gb
    "local_dh_vram": "auto",
    "local_dh_seed": "0",
    # RunningHub · HappyWan 标准参考生视频（AI 应用 2136051583078191106）：默认 480p（≈0.38 元/秒；720p ≈0.75 元/秒）
    # 单段时长上限 30 秒（官方支持 45s 但实测太慢 → 不用；见 douyin-daihuo-video/references/happywan-standard.md）
    "happywan_app_id": "2136051583078191106",
    "happywan_resolution": "480p",
    "happywan_chunk_sec": "30",
    "happywan_scene": "",
    # HappyWan 提示词【声音设定】：BGM 主题描述（留空=内置默认轻快器乐垫底；none/off/0/无=不要配乐）
    # 与 环境底音 / 音效描述（留空=默认环境底噪）。写法见 douyin-daihuo-video/references/happywan-bgm-sound.md
    "happywan_bgm": "",
    "happywan_sfx": "",
    # HappyWan 实测单价（元/秒）：480p ≈0.38（2s=0.76 元）｜720p 0.75（8s=6 元）｜1080p 未实测，按 720p×2 估
    "happywan_price_480p": "0.38",
    "happywan_price_720p": "0.75",
    "happywan_price_1080p": "1.5",
    "speech_rate": "1.0",
    "rewrite_style": "natural",
    "tts_tone": "none",
    "tts_pause_ms": "450",
    "rewrite_markers": "1",
    # 配图生成（可选）：none / comfyui / runninghub
    "illustrate_provider": "none",
    "illustrate_count": "0",
    "rh_t2i_app_id": "",
    "rh_t2i_prompt_node": "214",
    # 自动剪辑时间轴（本地 ffmpeg）
    "auto_edit_fps": "30",
    "auto_edit_crf": "20",
    "auto_edit_fade": "0.4",
    "auto_edit_tighten": "1",
    "auto_edit_pause_target": "0.32",
    "auto_edit_bgm_mode": "none",
    "auto_edit_bgm_vol": "0.12",
    # 成片另存目录（留空 = 桌面）
    "export_dir": "",
    # 素材视觉分析（v0.23.0 分镜模式）：百炼多模态模型 + 送模型前图片最长边（px）
    "vision_model": "qwen3-vl-plus",
    "material_analysis_max_side": "1024",
    # 分镜脚本（v0.24.0）：默认目标时长 / 单镜时长上限（HappyWan 参考生视频单镜 ≤10 秒）/ 下限
    "sb_duration": "15",
    "sb_max_shot_sec": "10",
    "sb_min_shot_sec": "1.5",
    # 分镜拆段生成任务（v0.30.0；v0.30.6 默认只在超过单段时长上限时拆段）：一段 = 1~N 个连续镜头（≤30 秒）→ 一次 HappyWan 任务
    # max_shots=0 不限镜头数；group_by_scene=0 不按场景切 —— ≤30 秒 = 1 段（有限素材不跨段重复用）
    "sb_seg_max_sec": "30",
    "sb_seg_max_shots": "0",
    "sb_seg_group_by_scene": "0",
}

# 已在百炼账户中创建的克隆音色（首次建库时写入，可在素材库删改）
SEED_VOICE = {
    "name": "我的音色（录音 12-18）",
    "voice_id": "cosyvoice-v3.5-plus-tstudio-5a1af75a47d445c2a9335ceffaad32d7",
    "model": "cosyvoice-v3.5-plus",
    "ref_audio": "音色.mp3",
}


def db_path() -> Path:
    return plugin_db_path(PLUGIN_NAME)


def downloads_dir(sub: str = "") -> Path:
    path = _plugin_data_root(PLUGIN_NAME) / "downloads"
    if sub:
        path = path / sub
    path.mkdir(parents=True, exist_ok=True)
    return path


def uploads_dir() -> Path:
    return plugin_uploads_dir(PLUGIN_NAME)


def plugin_data_root() -> Path:  # noqa: F811 — 无参封装，供 actions 取运行时目录
    return _plugin_data_root(PLUGIN_NAME)


@contextmanager
def conn() -> Iterator[sqlite3.Connection]:
    target = db_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(str(target), timeout=30.0)
    c.row_factory = sqlite3.Row
    try:
        c.executescript(SCHEMA)
        _migrate(c)   # 旧库补列（CREATE TABLE IF NOT EXISTS 不会给已有表加列）
        yield c
        c.commit()
    finally:
        c.close()


def _migrate(c: sqlite3.Connection) -> None:
    cols = [r[1] for r in c.execute("PRAGMA table_info(ext_talk_studio_projects)").fetchall()]
    for col in ("source_url", "subtitle_file", "subtitle_json", "edit_file", "edit_style", "jy_export", "video_chunks",
                "timeline_json", "qa_json", "bgm_material_id", "tts_rate", "tts_tone", "tts_model", "video_prompt_extra",
                "script_json", "gen_settings"):
        if col not in cols:
            c.execute(f"ALTER TABLE ext_talk_studio_projects ADD COLUMN {col} TEXT NOT NULL DEFAULT ''")
    if "mode" not in cols:
        c.execute("ALTER TABLE ext_talk_studio_projects ADD COLUMN mode TEXT NOT NULL DEFAULT 'monologue'")
    mcols = [r[1] for r in c.execute("PRAGMA table_info(ext_talk_studio_materials)").fetchall()]
    for col in ("role", "analysis_json"):
        if col not in mcols:
            c.execute(f"ALTER TABLE ext_talk_studio_materials ADD COLUMN {col} TEXT NOT NULL DEFAULT ''")
    for col in ("width", "height"):
        if col not in mcols:
            c.execute(f"ALTER TABLE ext_talk_studio_materials ADD COLUMN {col} INTEGER NOT NULL DEFAULT 0")
    if "duration" not in mcols:
        c.execute("ALTER TABLE ext_talk_studio_materials ADD COLUMN duration REAL NOT NULL DEFAULT 0")
    if "channel" not in mcols:
        # v0.29.0 素材通道：scene 场景照片 / character 角色图 / bgm BGM 音频（'' = 旧素材）
        c.execute("ALTER TABLE ext_talk_studio_materials ADD COLUMN channel TEXT NOT NULL DEFAULT ''")
        c.execute("UPDATE ext_talk_studio_materials SET channel = 'scene' WHERE kind = 'image'")
    if "voice_id" not in mcols:
        # v0.29.0 角色 → 音色绑定（ext_talk_studio_voices.voice_id）
        c.execute("ALTER TABLE ext_talk_studio_materials ADD COLUMN voice_id TEXT NOT NULL DEFAULT ''")
    scols = [r[1] for r in c.execute("PRAGMA table_info(ext_talk_studio_shots)").fetchall()]
    if scols:
        for col in ("audio_file",):
            if col not in scols:
                c.execute(f"ALTER TABLE ext_talk_studio_shots ADD COLUMN {col} TEXT NOT NULL DEFAULT ''")
        if "audio_dur" not in scols:
            c.execute("ALTER TABLE ext_talk_studio_shots ADD COLUMN audio_dur REAL NOT NULL DEFAULT 0")


# 旧版「每次重新生成都带时间戳另存一份」的产物命名（0.15.0 起改为固定名覆盖）
_LEGACY_FILE_RE = re.compile(r"^(?:audio|subs|edit|auto|qa)_p\d+_\d+\.(?:wav|srt|mp4|jpg)$")
_LEGACY_DIR_RE = re.compile(r"^(?:video_p\d+_\d+_asm|jianying_p\d+_\d+)$")


def _sweep_legacy_files(c: sqlite3.Connection) -> None:
    """0.15.0 一次性清理：删掉旧版遗留的「没被任何项目/成片版本引用」的时间戳重复文件。

    只认插件自己生成过的命名模式（audio/subs/edit/auto/qa + _asm / jianying 目录），
    被 projects 或 outputs 引用的文件一律保留。
    """
    root = _plugin_data_root(PLUGIN_NAME) / "downloads"
    if not root.is_dir():
        return
    keep: set[str] = set()
    for r in c.execute("SELECT audio_file, subtitle_file, edit_file, video_file FROM ext_talk_studio_projects").fetchall():
        for k in r:
            if k:
                keep.add(str(k))
    for r in c.execute("SELECT file_name FROM ext_talk_studio_outputs").fetchall():
        if r["file_name"]:
            keep.add(str(r["file_name"]))
    for r in c.execute("SELECT jy_export FROM ext_talk_studio_projects").fetchall():
        raw = r["jy_export"]
        if raw:
            try:
                b = str(json.loads(raw).get("bundle") or "").strip()
                if b:
                    keep.add(Path(b).name)
            except Exception:  # noqa: BLE001
                pass
    try:
        entries = list(root.iterdir())
    except OSError:
        return
    for p in entries:
        try:
            if p.is_dir():
                if _LEGACY_DIR_RE.match(p.name) and p.name not in keep:
                    shutil.rmtree(p, ignore_errors=True)
            elif p.is_file() and _LEGACY_FILE_RE.match(p.name) and p.name not in keep:
                p.unlink(missing_ok=True)
        except OSError:
            continue


def ensure_seed() -> None:
    with conn() as c:
        _migrate(c)
        for k, v in DEFAULT_SETTINGS.items():
            c.execute(
                "INSERT OR IGNORE INTO ext_talk_studio_settings(key, value) VALUES (?, ?)",
                (k, v),
            )
        # 0.14.0 一次性迁移：旧版界面没有显存预算开关，local_dh_vram 一定是默认写进去的 16gb → 统一改回 auto
        # （16gb 是固定上限，容易和 ComfyUI 已占用的显存叠加导致爆显存；auto 与手动跑工作流一致）
        done = c.execute("SELECT value FROM ext_talk_studio_settings WHERE key = 'local_dh_vram_migrated'").fetchone()
        if not done:
            cur = c.execute("SELECT value FROM ext_talk_studio_settings WHERE key = 'local_dh_vram'").fetchone()
            if cur and str(cur["value"]).strip().lower() == "16gb":
                c.execute("UPDATE ext_talk_studio_settings SET value = 'auto' WHERE key = 'local_dh_vram'")
            c.execute("INSERT OR REPLACE INTO ext_talk_studio_settings(key, value) VALUES ('local_dh_vram_migrated', '1')")
        # 0.24.1 一次性迁移：HappyWan 成为默认引擎（480p / 单段 30s）；旧默认值（旧库 seed 写入）一并改到新默认
        done_defaults = c.execute("SELECT value FROM ext_talk_studio_settings WHERE key = 'happywan_defaults_0241'").fetchone()
        if not done_defaults:
            for _k, _old, _new in (("video_engine", "runninghub", "happywan"),
                                   ("happywan_resolution", "720p", "480p"),
                                   ("happywan_chunk_sec", "10", "30")):
                _cur = c.execute("SELECT value FROM ext_talk_studio_settings WHERE key = ?", (_k,)).fetchone()
                if _cur is not None and str(_cur["value"]).strip() == _old:
                    c.execute("UPDATE ext_talk_studio_settings SET value = ? WHERE key = ?", (_new, _k))
            c.execute("INSERT OR REPLACE INTO ext_talk_studio_settings(key, value) VALUES ('happywan_defaults_0241', '1')")
        # 0.30.6 一次性迁移：拆段默认改为「≤30 秒只做 1 段」（不再按 ≤5 镜 / 场景边界切碎）——旧默认值改回 0
        seg_defaults = c.execute("SELECT value FROM ext_talk_studio_settings WHERE key = 'sb_seg_defaults_0306'").fetchone()
        if not seg_defaults:
            for _k, _old, _new in (("sb_seg_max_shots", "5", "0"), ("sb_seg_group_by_scene", "1", "0")):
                _cur = c.execute("SELECT value FROM ext_talk_studio_settings WHERE key = ?", (_k,)).fetchone()
                if _cur is not None and str(_cur["value"]).strip() == _old:
                    c.execute("UPDATE ext_talk_studio_settings SET value = ? WHERE key = ?", (_new, _k))
            c.execute("INSERT OR REPLACE INTO ext_talk_studio_settings(key, value) VALUES ('sb_seg_defaults_0306', '1')")
        # 0.15.0 一次性清理：重新生成的产物改为固定文件名覆盖，把旧版遗留的时间戳重复文件清掉
        swept = c.execute("SELECT value FROM ext_talk_studio_settings WHERE key = 'legacy_files_swept'").fetchone()
        if not swept:
            _sweep_legacy_files(c)
            c.execute("INSERT OR REPLACE INTO ext_talk_studio_settings(key, value) VALUES ('legacy_files_swept', '1')")
        n = c.execute("SELECT COUNT(*) AS n FROM ext_talk_studio_voices").fetchone()["n"]
        if n == 0:
            c.execute(
                "INSERT INTO ext_talk_studio_voices(name, voice_id, model, ref_audio, status, is_default) "
                "VALUES (?, ?, ?, ?, 'ready', 1)",
                (SEED_VOICE["name"], SEED_VOICE["voice_id"], SEED_VOICE["model"], SEED_VOICE["ref_audio"]),
            )


def now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def rows(c: sqlite3.Connection, sql: str, args: tuple = ()) -> list[dict[str, Any]]:
    return [dict(r) for r in c.execute(sql, args).fetchall()]


def one(c: sqlite3.Connection, sql: str, args: tuple = ()) -> dict[str, Any] | None:
    r = c.execute(sql, args).fetchone()
    return dict(r) if r else None


def get_settings() -> dict[str, str]:
    out = dict(DEFAULT_SETTINGS)
    with conn() as c:
        for r in c.execute("SELECT key, value FROM ext_talk_studio_settings").fetchall():
            out[r["key"]] = r["value"]
    return out


def put_settings(values: dict[str, Any]) -> dict[str, str]:
    with conn() as c:
        for k, v in values.items():
            if v is None:
                continue
            c.execute(
                "INSERT INTO ext_talk_studio_settings(key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (str(k), str(v)),
            )
    return get_settings()


def add_task(
    c: sqlite3.Connection,
    *,
    project_id: int | None,
    step: str,
    status: str = "running",
    message: str = "",
    external_id: str = "",
    result_json: str = "",
) -> int:
    cur = c.execute(
        "INSERT INTO ext_talk_studio_tasks(project_id, step, status, message, external_id, result_json, started_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (project_id, step, status, message, external_id, result_json, now()),
    )
    return int(cur.lastrowid)


def dumps(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False)
