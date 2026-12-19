"""talk_studio 存储辅助：SQLite（data/extensions/talk_studio/plugin.db）。"""
from __future__ import annotations

import json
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
    "video_prompt": (
        "近景人物，半身照。主角是图片1的人物，背景保持图片2的场景。"
        "人物正对镜头自然口播说话，口型与音频同步，表情自然，镜头固定。"
    ),
    "max_duration": "0",
    "video_chunk_sec": "15",
    # 数字人视频引擎：runninghub（付费云）/ local_comfyui（本机 ComfyUI MiniMax H3 R2V，0 费用）
    "video_engine": "runninghub",
    "comfyui_url": "http://127.0.0.1:8188",
    "local_dh_chunk_sec": "10",
    "local_dh_crop_x": "0.5",
    "local_dh_vram": "16gb",
    "local_dh_seed": "0",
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
}

# 已在百炼账户中创建的克隆音色（首次建库时写入，可在素材库删改）
SEED_VOICE = None  # 首次安装不预置个人音色，请在「素材库」自行克隆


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
        yield c
        c.commit()
    finally:
        c.close()


def _migrate(c: sqlite3.Connection) -> None:
    cols = [r[1] for r in c.execute("PRAGMA table_info(ext_talk_studio_projects)").fetchall()]
    for col in ("source_url", "subtitle_file", "subtitle_json", "edit_file", "edit_style", "jy_export", "video_chunks",
                "timeline_json", "qa_json", "bgm_material_id"):
        if col not in cols:
            c.execute(f"ALTER TABLE ext_talk_studio_projects ADD COLUMN {col} TEXT NOT NULL DEFAULT ''")


def ensure_seed() -> None:
    with conn() as c:
        _migrate(c)
        for k, v in DEFAULT_SETTINGS.items():
            c.execute(
                "INSERT OR IGNORE INTO ext_talk_studio_settings(key, value) VALUES (?, ?)",
                (k, v),
            )
        n = c.execute("SELECT COUNT(*) AS n FROM ext_talk_studio_voices").fetchone()["n"]
        if n == 0 and SEED_VOICE:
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
