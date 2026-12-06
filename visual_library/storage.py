"""visual_library 多表存储辅助（scaffold template=multi_table）。

upsert：提供 unique_keys 时按键 DELETE 再 INSERT（增量覆盖）。
"""
from __future__ import annotations

import re
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from extensions.paths import plugin_db_path

PLUGIN_NAME = "visual_library"
SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"

# 表名白名单（防 SQL 注入）；增表时同步改 schema.sql 与本集合。
ALLOWED_TABLES = frozenset(
    {
        "ext_visual_library_cards",
        "ext_visual_library_mixes",
        "ext_visual_library_files",
    }
)

CARDS_TABLE = "ext_visual_library_cards"
MIXES_TABLE = "ext_visual_library_mixes"
FILES_TABLE = "ext_visual_library_files"


def db_path(plugin_name: str | None = None) -> Path:
    return plugin_db_path(plugin_name or PLUGIN_NAME)


def _load_schema_sql() -> str:
    if SCHEMA_PATH.is_file():
        return SCHEMA_PATH.read_text(encoding="utf-8")
    return ""


def migrate_schema(conn: sqlite3.Connection) -> None:
    """旧库升级：补 library / preview_html 列，并按维度回填三库归属。"""
    cols = {r[1] for r in conn.execute(f"PRAGMA table_info({CARDS_TABLE})")}
    if "library" not in cols:
        conn.execute(
            f"ALTER TABLE {CARDS_TABLE} ADD COLUMN library TEXT NOT NULL DEFAULT '风格库'"
        )
        conn.execute(
            f"UPDATE {CARDS_TABLE} SET library = '动效库' "
            "WHERE category IN ('动效', '转场', '节奏')"
        )
    if "preview_html" not in cols:
        conn.execute(
            f"ALTER TABLE {CARDS_TABLE} ADD COLUMN preview_html TEXT NOT NULL DEFAULT ''"
        )


@contextmanager
def write_connection(
    path: Path | None = None,
    *,
    plugin_name: str | None = None,
) -> Iterator[sqlite3.Connection]:
    target = path or db_path(plugin_name)
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target), timeout=30.0)
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        sql = _load_schema_sql()
        if sql.strip():
            conn.executescript(sql)
        migrate_schema(conn)
        yield conn
        conn.commit()
    finally:
        conn.close()


def ensure_schema(conn: sqlite3.Connection) -> None:
    sql = _load_schema_sql()
    if sql.strip():
        conn.executescript(sql)
    migrate_schema(conn)


_COL_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")


def _assert_table(table: str) -> str:
    name = (table or "").strip()
    if name not in ALLOWED_TABLES:
        raise ValueError(
            f"表名不在白名单: {name!r}；允许: {sorted(ALLOWED_TABLES)}"
        )
    return name


def _assert_cols(cols: list[str]) -> list[str]:
    out: list[str] = []
    for c in cols:
        name = str(c).strip()
        if not _COL_RE.match(name):
            raise ValueError(f"非法列名: {c!r}")
        out.append(name)
    return out


def upsert_row(
    table: str,
    values: dict[str, Any],
    *,
    plugin_name: str | None = None,
    unique_keys: list[str] | None = None,
) -> None:
    """写入一行；unique_keys 有值则按键删后插。"""
    if not values:
        return
    table_name = _assert_table(table)
    normalized: dict[str, Any] = {}
    for raw_k, raw_v in values.items():
        name = str(raw_k).strip()
        if not _COL_RE.match(name):
            raise ValueError(f"非法列名: {raw_k!r}")
        if name in normalized:
            raise ValueError(f"重复列名: {name!r}")
        normalized[name] = raw_v
    cols = list(normalized.keys())
    placeholders = ", ".join("?" for _ in cols)
    col_sql = ", ".join(cols)
    row_vals = [normalized[c] for c in cols]
    ukeys_raw = [str(k).strip() for k in (unique_keys or []) if str(k).strip()]
    if ukeys_raw:
        missing = [k for k in ukeys_raw if k not in normalized]
        if missing:
            raise ValueError(
                f"unique_keys 在 values 中缺失: {missing}；禁止子集 DELETE"
            )
        keys = _assert_cols(ukeys_raw)
    else:
        keys = []

    with write_connection(plugin_name=plugin_name) as conn:
        if keys:
            clauses: list[str] = []
            params: list[Any] = []
            for k in keys:
                v = normalized[k]
                if v is None:
                    clauses.append(f"{k} IS NULL")
                else:
                    clauses.append(f"{k} = ?")
                    params.append(v)
            conn.execute(
                f"DELETE FROM {table_name} WHERE {' AND '.join(clauses)}",
                params,
            )
        conn.execute(
            f"INSERT INTO {table_name} ({col_sql}) VALUES ({placeholders})",
            row_vals,
        )


def upsert_rows(
    table: str,
    rows: list[dict[str, Any]],
    *,
    plugin_name: str | None = None,
    unique_keys: list[str] | None = None,
) -> int:
    n = 0
    for row in rows:
        if isinstance(row, dict) and row:
            upsert_row(
                table,
                row,
                plugin_name=plugin_name,
                unique_keys=unique_keys,
            )
            n += 1
    return n
