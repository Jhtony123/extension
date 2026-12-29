"""泉市财务管理插件 — 本地 SQLite 存储辅助。"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from extensions.paths import plugin_db_path

PLUGIN_NAME = "quanshi_finance"
SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"

ALLOWED_TABLES = frozenset(
    {
        "ext_qsfin_meta",
        "ext_qsfin_params",
        "ext_qsfin_cuts",
        "ext_qsfin_bom",
        "ext_qsfin_recipe",
        "ext_qsfin_offcuts",
        "ext_qsfin_channels",
        "ext_qsfin_cash_daily",
        "ext_qsfin_beef_daily",
        "ext_qsfin_vouchers",
        "ext_qsfin_dd",
        "ext_qsfin_sources",
        "ext_qsfin_import_log",
    }
)


def db_path(plugin_name: str | None = None) -> Path:
    return plugin_db_path(plugin_name or PLUGIN_NAME)


@contextmanager
def write_connection(path: Path | None = None) -> Iterator[sqlite3.Connection]:
    target = path or db_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target), timeout=30.0)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        sql = SCHEMA_PATH.read_text(encoding="utf-8") if SCHEMA_PATH.is_file() else ""
        if sql.strip():
            conn.executescript(sql)
        yield conn
        conn.commit()
    finally:
        conn.close()


@contextmanager
def read_connection(path: Path | None = None) -> Iterator[sqlite3.Connection]:
    target = path or db_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target), timeout=30.0)
    conn.row_factory = sqlite3.Row
    try:
        sql = SCHEMA_PATH.read_text(encoding="utf-8") if SCHEMA_PATH.is_file() else ""
        if sql.strip():
            conn.executescript(sql)
        yield conn
    finally:
        conn.close()


def rows(conn: sqlite3.Connection, sql: str, args: tuple | list = ()) -> list[dict]:
    cur = conn.execute(sql, args)
    return [dict(r) for r in cur.fetchall()]


def one(conn: sqlite3.Connection, sql: str, args: tuple | list = ()) -> dict | None:
    cur = conn.execute(sql, args)
    r = cur.fetchone()
    return dict(r) if r else None
