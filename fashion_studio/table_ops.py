"""dataTable normalize / merge cells / insert-delete rows / Excel records / storyboard extract."""
from __future__ import annotations

import re
from typing import Any

MAX_ROWS = 50
MAX_COLS = 12
COL_TYPES = ("text", "number", "asset[]")

_STORYBOARD_NAMES = {
    "prompt": ("提示词", "prompt"),
    "duration": ("时长秒", "时长", "duration", "dur"),
    "shot": ("镜号", "shot"),
    "camera": ("机位", "camera"),
}

DEFAULT_COLUMNS: tuple[dict[str, str], ...] = (
    {"id": "shot", "name": "镜号", "type": "number"},
    {"id": "dur", "name": "时长秒", "type": "number"},
    {"id": "camera", "name": "机位", "type": "text"},
    {"id": "prompt", "name": "提示词", "type": "text"},
    {"id": "refs", "name": "参考素材", "type": "asset[]"},
)

_ROW_CELL_RE = re.compile(
    r"^rows\[(\d+)\](?:\.cells(?:\.([A-Za-z_][A-Za-z0-9_]*))?)?$"
)
_COL_RE = re.compile(r"^columns\[(\d+)\](?:\.(name|type|id))?$")
_BIND_RE = re.compile(r"^bindings\.([A-Za-z_][A-Za-z0-9_]*)$")


def default_table() -> dict[str, Any]:
    cols = [dict(c) for c in DEFAULT_COLUMNS]
    return {
        "label": "分镜表",
        "columns": cols,
        "rows": [_empty_row(cols, "r1")],
    }


def _empty_row(columns: list[dict[str, Any]], row_id: str) -> dict[str, Any]:
    cells: dict[str, Any] = {}
    for col in columns:
        cid = str(col.get("id") or "")
        ctype = str(col.get("type") or "text")
        if ctype == "number":
            cells[cid] = None
        elif ctype == "asset[]":
            cells[cid] = []
        else:
            cells[cid] = ""
    return {"id": row_id, "cells": cells}


def _slug(name: str, used: set[str]) -> str:
    raw = re.sub(r"[^A-Za-z0-9_]+", "_", str(name or "").strip()) or "col"
    raw = raw[:24]
    if raw[0].isdigit():
        raw = f"c_{raw}"
    base = raw
    n = 2
    while raw in used:
        raw = f"{base}_{n}"
        n += 1
    used.add(raw)
    return raw


def coerce_cell(value: Any, col_type: str) -> Any:
    if col_type == "number":
        if value in (None, ""):
            return None
        try:
            num = float(value)
        except (TypeError, ValueError):
            return None
        return int(num) if num.is_integer() else num
    if col_type == "asset[]":
        if value in (None, ""):
            return []
        if isinstance(value, list):
            parts = [str(x).strip() for x in value]
        else:
            parts = [p.strip() for p in str(value).replace(";", ",").split(",")]
        out: list[str] = []
        for part in parts:
            if not part:
                continue
            try:
                num = int(float(part))
            except (TypeError, ValueError):
                continue
            if num > 0:
                out.append(str(num))
        return out
    return str(value or "").replace("\r", "")


def normalize_columns(raw: Any) -> list[dict[str, Any]]:
    items = raw if isinstance(raw, list) else []
    used: set[str] = set()
    cols: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or item.get("id") or f"列{len(cols) + 1}").strip()
        cid = str(item.get("id") or "").strip() or _slug(name, used)
        if cid in used:
            cid = _slug(cid, used)
        else:
            used.add(cid)
        ctype = str(item.get("type") or "text").strip()
        if ctype not in COL_TYPES:
            ctype = "text"
        cols.append({"id": cid, "name": name or cid, "type": ctype})
        if len(cols) >= MAX_COLS:
            break
    return cols or [dict(c) for c in DEFAULT_COLUMNS]


def normalize_rows(raw: Any, columns: list[dict[str, Any]]) -> list[dict[str, Any]]:
    items = raw if isinstance(raw, list) else []
    rows: list[dict[str, Any]] = []
    used: set[str] = set()
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            continue
        rid = str(item.get("id") or f"r{index + 1}").strip() or f"r{index + 1}"
        if rid in used:
            rid = f"{rid}_{index + 1}"
        used.add(rid)
        raw_cells = item.get("cells")
        cells_in = raw_cells if isinstance(raw_cells, dict) else item
        cells: dict[str, Any] = {}
        for col in columns:
            cid = str(col["id"])
            cells[cid] = coerce_cell(cells_in.get(cid), str(col["type"]))
        rows.append({"id": rid, "cells": cells})
        if len(rows) >= MAX_ROWS:
            break
    return rows or [_empty_row(columns, "r1")]


def normalize_bindings(raw: Any, columns: list[dict[str, Any]]) -> dict[str, str]:
    if not isinstance(raw, dict):
        return {}
    ids = {str(c["id"]) for c in columns}
    out: dict[str, str] = {}
    for key, val in raw.items():
        field = str(key or "").strip()
        col = str(val or "").strip()
        if field and col in ids:
            out[field] = col
    return out


def normalize_table(data: dict[str, Any] | None) -> dict[str, Any]:
    src = dict(data or {})
    columns = normalize_columns(src.get("columns"))
    rows = normalize_rows(src.get("rows"), columns)
    out = dict(src)
    out["label"] = str(src.get("label") or "分镜表")
    out["columns"] = columns
    out["rows"] = rows
    # Keep generate-era leftovers if an old canvas still has them; do not invent.
    if "bindings" in src:
        out["bindings"] = normalize_bindings(src.get("bindings"), columns)
    else:
        out.pop("bindings", None)
    if "rowStatus" in src:
        raw_status = src.get("rowStatus")
        status = raw_status if isinstance(raw_status, dict) else {}
        out["rowStatus"] = {str(k): str(v) for k, v in status.items()}
    if "selectedRowIds" in src:
        raw_selected = src.get("selectedRowIds")
        selected = raw_selected if isinstance(raw_selected, list) else []
        out["selectedRowIds"] = [str(x) for x in selected if str(x).strip()]
    if "runLimit" in src:
        out["runLimit"] = str(src.get("runLimit") or "all")
    return out


def find_col(columns: list[dict[str, Any]], names: tuple[str, ...] | list[str]) -> dict[str, Any] | None:
    name_set = {str(n) for n in names}
    for col in columns:
        if not isinstance(col, dict):
            continue
        if str(col.get("name") or "") in name_set or str(col.get("id") or "") in name_set:
            return col
    return None


def nonempty_rows(table: dict[str, Any]) -> list[dict[str, Any]]:
    columns = table.get("columns") or []
    rows = []
    for row in table.get("rows") or []:
        cells = row.get("cells") if isinstance(row, dict) else {}
        if not isinstance(cells, dict):
            continue
        if any(_cell_filled(cells.get(str(c["id"])), str(c.get("type"))) for c in columns):
            rows.append(row)
    return rows


def _cell_filled(value: Any, col_type: str) -> bool:
    if col_type == "asset[]":
        return bool(value)
    if col_type == "number":
        return value not in (None, "")
    return bool(str(value or "").strip())


def row_asset_ids(row: dict[str, Any], columns: list[dict[str, Any]]) -> list[int]:
    raw_cells = row.get("cells")
    cells = raw_cells if isinstance(raw_cells, dict) else {}
    ids: list[int] = []
    for col in columns:
        if str(col.get("type")) != "asset[]":
            continue
        for raw in coerce_cell(cells.get(str(col["id"])), "asset[]"):
            ids.append(int(raw))
    return ids


def storyboard_of_row(row: dict[str, Any], columns: list[dict[str, Any]]) -> dict[str, Any]:
    """Name-based extract of one storyboard row. No generate bindings."""
    raw_cells = row.get("cells")
    cells = raw_cells if isinstance(raw_cells, dict) else {}
    prompt_col = find_col(columns, _STORYBOARD_NAMES["prompt"])
    dur_col = find_col(columns, _STORYBOARD_NAMES["duration"])
    shot_col = find_col(columns, _STORYBOARD_NAMES["shot"])
    camera_col = find_col(columns, _STORYBOARD_NAMES["camera"])
    prompt = str(cells.get(str(prompt_col["id"])) or "") if prompt_col else ""
    duration = cells.get(str(dur_col["id"])) if dur_col else None
    shot = cells.get(str(shot_col["id"])) if shot_col else None
    camera = str(cells.get(str(camera_col["id"])) or "") if camera_col else ""
    return {
        "row_id": str(row.get("id") or ""),
        "prompt": prompt,
        "duration": duration,
        "shot": shot,
        "camera": camera,
        "refAssetIds": [str(x) for x in row_asset_ids(row, columns)],
    }


def compile_row(
    row: dict[str, Any],
    columns: list[dict[str, Any]],
    bindings: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Storyboard extract. `bindings` is ignored (generate-era leftover)."""
    _ = bindings
    shot = storyboard_of_row(row, columns)
    return {
        "row_id": shot["row_id"],
        "prompt": shot["prompt"],
        "fields": {
            "prompt": shot["prompt"],
            "promptText": shot["prompt"],
            "duration": shot["duration"],
            "shot": shot["shot"],
            "camera": shot["camera"],
        },
        "refAssetIds": shot["refAssetIds"],
    }


_REPLACE_HINT = (
    "禁止整表重写 rows/columns。继续编辑用 table_set_cells / table_insert_rows；"
    "整表替换用 table_import。"
)


def apply_table_patch(
    data: dict[str, Any],
    patch: dict[str, Any],
    *,
    allow_replace: bool = False,
) -> dict[str, Any]:
    table = normalize_table(data)
    leftover: dict[str, Any] = {}
    for key, raw in patch.items():
        key_s = str(key)
        if key_s == "columns":
            if not allow_replace:
                raise ValueError(_REPLACE_HINT)
            table["columns"] = normalize_columns(raw)
            table["rows"] = normalize_rows(table.get("rows"), table["columns"])
            if "bindings" in table:
                table["bindings"] = normalize_bindings(table.get("bindings"), table["columns"])
            continue
        if key_s == "rows":
            if not allow_replace:
                raise ValueError(_REPLACE_HINT)
            table["rows"] = normalize_rows(raw, table["columns"])
            continue
        if key_s == "bindings":
            table["bindings"] = normalize_bindings(raw, table["columns"])
            continue
        if key_s in {"label", "runLimit", "selectedRowIds"}:
            leftover[key_s] = raw
            continue
        m_row = _ROW_CELL_RE.match(key_s)
        if m_row:
            idx = int(m_row.group(1))
            rows = list(table["rows"])
            while len(rows) <= idx and len(rows) < MAX_ROWS:
                rows.append(_empty_row(table["columns"], f"r{len(rows) + 1}"))
            if idx >= MAX_ROWS:
                raise ValueError(f"行下标超出 {MAX_ROWS}")
            col_id = m_row.group(2)
            current = dict(rows[idx])
            cells = dict(current.get("cells") or {})
            if col_id:
                col = next((c for c in table["columns"] if c["id"] == col_id), None)
                if col is None:
                    raise ValueError(f"未知列: {col_id}")
                cells[col_id] = coerce_cell(raw, str(col["type"]))
                current["cells"] = cells
            elif isinstance(raw, dict):
                merged = dict(cells)
                raw_src = raw.get("cells")
                src = raw_src if isinstance(raw_src, dict) else raw
                for col in table["columns"]:
                    if col["id"] in src:
                        merged[col["id"]] = coerce_cell(src[col["id"]], str(col["type"]))
                current["cells"] = merged
                if raw.get("id"):
                    current["id"] = str(raw.get("id"))
            else:
                raise ValueError(f"{key_s} 需要对象")
            rows[idx] = current
            table["rows"] = rows
            continue
        m_col = _COL_RE.match(key_s)
        if m_col:
            idx = int(m_col.group(1))
            cols = list(table["columns"])
            field = m_col.group(2)
            if field is None:
                if not isinstance(raw, dict):
                    raise ValueError(f"{key_s} 需要对象")
                while len(cols) <= idx and len(cols) < MAX_COLS:
                    cols.append({"id": f"c{len(cols) + 1}", "name": f"列{len(cols) + 1}", "type": "text"})
                if idx >= MAX_COLS:
                    raise ValueError(f"列下标超出 {MAX_COLS}")
                cols[idx] = {
                    "id": str(raw.get("id") or cols[idx]["id"]),
                    "name": str(raw.get("name") or cols[idx]["name"]),
                    "type": str(raw.get("type") or cols[idx]["type"]),
                }
            else:
                if idx >= len(cols):
                    raise ValueError(f"列不存在: {idx}")
                cols[idx] = dict(cols[idx])
                cols[idx][field] = raw
            table["columns"] = normalize_columns(cols)
            table["rows"] = normalize_rows(table["rows"], table["columns"])
            continue
        m_bind = _BIND_RE.match(key_s)
        if m_bind:
            binds = dict(table["bindings"])
            binds[m_bind.group(1)] = str(raw or "")
            table["bindings"] = normalize_bindings(binds, table["columns"])
            continue
        leftover[key_s] = raw
    table = normalize_table(table)
    for key_s, raw in leftover.items():
        if key_s == "label":
            table["label"] = str(raw or "分镜表")
        elif key_s == "runLimit":
            table["runLimit"] = str(raw or "all")
        elif key_s == "selectedRowIds":
            table["selectedRowIds"] = [str(x) for x in raw] if isinstance(raw, list) else []
        else:
            raise ValueError(f"不可写或未知字段: {key_s}")
    return table


def records_from_table(table: dict[str, Any]) -> tuple[list[str], list[list[Any]]]:
    columns = table.get("columns") or []
    headers = [str(c.get("name") or c.get("id")) for c in columns]
    body: list[list[Any]] = []
    for row in table.get("rows") or []:
        cells = row.get("cells") if isinstance(row, dict) else {}
        line: list[Any] = []
        for col in columns:
            val = (cells or {}).get(str(col["id"]))
            if str(col.get("type")) == "asset[]":
                line.append(",".join(coerce_cell(val, "asset[]")))
            else:
                line.append("" if val is None else val)
        body.append(line)
    return headers, body


def table_from_records(headers: list[str], body: list[list[Any]], *, existing: dict[str, Any] | None = None) -> dict[str, Any]:
    prev = normalize_table(existing) if existing else default_table()
    prev_by_name = {str(c.get("name")): c for c in prev["columns"]}
    columns: list[dict[str, Any]] = []
    used: set[str] = set()
    for name in headers:
        title = str(name or "").strip() or f"列{len(columns) + 1}"
        old = prev_by_name.get(title)
        if old:
            columns.append(dict(old))
            used.add(str(old["id"]))
        else:
            columns.append({"id": _slug(title, used), "name": title, "type": "text"})
        if len(columns) >= MAX_COLS:
            break
    columns = normalize_columns(columns)
    rows_raw: list[dict[str, Any]] = []
    for index, line in enumerate(body):
        cells: dict[str, Any] = {}
        for i, col in enumerate(columns):
            cells[str(col["id"])] = line[i] if i < len(line) else ""
        rows_raw.append({"id": f"r{index + 1}", "cells": cells})
    return normalize_table(
        {
            "label": prev.get("label") or "分镜表",
            "columns": columns,
            "rows": rows_raw,
        }
    )


def cap_warnings(n_cols: int, n_rows: int) -> list[str]:
    out: list[str] = []
    if n_cols > MAX_COLS:
        out.append(f"超过 {MAX_COLS} 列，已截断")
    if n_rows > MAX_ROWS:
        out.append(f"超过 {MAX_ROWS} 行，已截断")
    return out


def tokens_for_kinds(kinds: list[str]) -> set[str]:
    counts = {"image": 0, "video": 0, "audio": 0}
    have: set[str] = set()
    prefix = {"image": "图", "video": "视频", "audio": "音频"}
    for raw in kinds:
        kind = raw if raw in prefix else "image"
        counts[kind] += 1
        have.add(f"{prefix[kind]}{counts[kind]}")
    return have


def _split_delimited_line(line: str, delim: str) -> list[str]:
    if delim == "\t":
        return line.split("\t")
    out: list[str] = []
    cur = ""
    in_q = False
    i = 0
    while i < len(line):
        ch = line[i]
        if ch == '"':
            if in_q and i + 1 < len(line) and line[i + 1] == '"':
                cur += '"'
                i += 1
            else:
                in_q = not in_q
        elif ch == delim and not in_q:
            out.append(cur)
            cur = ""
        else:
            cur += ch
        i += 1
    out.append(cur)
    return out


def parse_delimited(text: str) -> tuple[list[str], list[list[Any]]]:
    lines = [ln for ln in str(text or "").replace("\r\n", "\n").split("\n") if ln != ""]
    if not lines:
        raise ValueError("粘贴内容为空")
    delim = "\t" if "\t" in lines[0] else ","
    rows = [_split_delimited_line(ln, delim) for ln in lines]
    return [str(h).strip() for h in rows[0]], rows[1:]


CELL_MODES = ("set", "append", "remove", "clear")
COLUMN_OPS = ("add", "remove", "update")
MAX_CELL_OPS = 200


def resolve_col(columns: list[dict[str, Any]], key: Any) -> dict[str, Any]:
    token = str(key or "").strip()
    if not token:
        raise ValueError("列不能为空")
    for col in columns:
        if str(col.get("id") or "") == token:
            return col
    for col in columns:
        if str(col.get("name") or "") == token:
            return col
    known = "、".join(f"{c.get('name')}({c.get('id')})" for c in columns)
    raise ValueError(f"未知列: {token}。可用：{known}")


def resolve_row_index(table: dict[str, Any], key: Any) -> int:
    rows = table.get("rows") or []
    if isinstance(key, bool):
        raise ValueError("行不能是布尔值")
    if isinstance(key, int) or (isinstance(key, float) and key == int(key)):
        idx = int(key)
        if idx < 0 or idx >= len(rows):
            raise ValueError(f"行下标 {idx} 超出 0..{max(0, len(rows) - 1)}")
        return idx
    token = str(key or "").strip()
    if token.isdigit() or (token.startswith("-") and token[1:].isdigit()):
        idx = int(token)
        if idx < 0 or idx >= len(rows):
            raise ValueError(f"行下标 {idx} 超出 0..{max(0, len(rows) - 1)}")
        return idx
    for i, row in enumerate(rows):
        if str(row.get("id") or "") == token:
            return i
    raise ValueError(f"未知行: {token}")


def row_is_filled(row: dict[str, Any], columns: list[dict[str, Any]]) -> bool:
    cells = row.get("cells") if isinstance(row, dict) else {}
    if not isinstance(cells, dict):
        return False
    return any(_cell_filled(cells.get(str(c["id"])), str(c.get("type"))) for c in columns)


def _next_row_id(rows: list[dict[str, Any]]) -> str:
    used = {str(r.get("id") or "") for r in rows}
    n = len(rows) + 1
    while f"r{n}" in used:
        n += 1
    return f"r{n}"


def cells_by_name(row: dict[str, Any], columns: list[dict[str, Any]]) -> dict[str, Any]:
    raw = row.get("cells") if isinstance(row, dict) else {}
    cells = raw if isinstance(raw, dict) else {}
    out: dict[str, Any] = {}
    for col in columns:
        cid = str(col["id"])
        name = str(col.get("name") or cid)
        val = cells.get(cid)
        if str(col.get("type")) == "asset[]":
            out[name] = list(val or [])
        else:
            out[name] = val
    return out


def public_rows(
    table: dict[str, Any],
    *,
    offset: int = 0,
    limit: int = MAX_ROWS,
    column_keys: list[str] | None = None,
) -> list[dict[str, Any]]:
    columns = list(table.get("columns") or [])
    if column_keys:
        columns = [resolve_col(table["columns"], key) for key in column_keys]
    start = max(0, int(offset))
    end = min(len(table.get("rows") or []), start + max(1, int(limit)))
    out: list[dict[str, Any]] = []
    for index, row in enumerate((table.get("rows") or [])[start:end], start=start):
        out.append(
            {
                "index": index,
                "id": str(row.get("id") or ""),
                "cells": cells_by_name(row, columns),
            }
        )
    return out


def public_table(
    table: dict[str, Any],
    *,
    offset: int = 0,
    limit: int = MAX_ROWS,
    column_keys: list[str] | None = None,
) -> dict[str, Any]:
    src = normalize_table(table)
    return {
        "label": src.get("label") or "分镜表",
        "columns": [
            {"id": c["id"], "name": c["name"], "type": c["type"]} for c in src["columns"]
        ],
        "rowCount": len(src["rows"]),
        "nonempty": len(nonempty_rows(src)),
        "offset": max(0, int(offset)),
        "rows": public_rows(src, offset=offset, limit=limit, column_keys=column_keys),
    }


def _apply_cell_mode(current: Any, raw: Any, col: dict[str, Any], mode: str) -> Any:
    ctype = str(col.get("type") or "text")
    if mode == "clear":
        return coerce_cell([] if ctype == "asset[]" else "", ctype)
    if mode == "append":
        if ctype == "asset[]":
            have = [str(x) for x in coerce_cell(current, "asset[]")]
            extra = [str(x) for x in coerce_cell(raw, "asset[]")]
            for item in extra:
                if item not in have:
                    have.append(item)
            return have
        left = "" if current in (None, "") else str(current)
        right = "" if raw in (None, "") else str(raw)
        if not left:
            return coerce_cell(right, ctype)
        if not right:
            return coerce_cell(left, ctype)
        sep = "" if left.endswith(("\n", " ", "，", ",")) or right.startswith(("\n", " ", "，", ",")) else "\n"
        return coerce_cell(f"{left}{sep}{right}", ctype)
    if mode == "remove":
        if ctype != "asset[]":
            raise ValueError("mode=remove 只能用于素材列")
        have = [str(x) for x in coerce_cell(current, "asset[]")]
        drop = set(str(x) for x in coerce_cell(raw, "asset[]"))
        return [item for item in have if item not in drop]
    return coerce_cell(raw, ctype)


def set_cells(table: dict[str, Any], cells: list[Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    nxt = normalize_table(table)
    if not cells:
        raise ValueError("cells 必须是非空数组")
    if len(cells) > MAX_CELL_OPS:
        raise ValueError(f"单次最多 {MAX_CELL_OPS} 个单元格")
    changed: list[dict[str, Any]] = []
    for index, item in enumerate(cells):
        if not isinstance(item, dict):
            raise ValueError(f"cells[{index}] 必须是对象 {{row,col,value,mode?}}")
        mode = str(item.get("mode") or "set").strip() or "set"
        if mode not in CELL_MODES:
            raise ValueError(f"cells[{index}].mode 必须是 {'/'.join(CELL_MODES)}")
        row_i = resolve_row_index(nxt, item.get("row") if item.get("row") is not None else item.get("index"))
        col = resolve_col(nxt["columns"], item.get("col") if item.get("col") not in (None, "") else item.get("column"))
        cid = str(col["id"])
        rows = list(nxt["rows"])
        row = dict(rows[row_i])
        cell_map = dict(row.get("cells") or {})
        before = cell_map.get(cid)
        after = _apply_cell_mode(before, item.get("value"), col, mode)
        cell_map[cid] = after
        row["cells"] = cell_map
        rows[row_i] = row
        nxt["rows"] = rows
        changed.append(
            {
                "row": row_i,
                "row_id": str(row.get("id") or ""),
                "col": cid,
                "col_name": str(col.get("name") or cid),
                "before": before,
                "after": after,
                "mode": mode,
            }
        )
    return normalize_table(nxt), changed


def insert_rows(
    table: dict[str, Any],
    records: list[Any],
    at: Any = "append",
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    nxt = normalize_table(table)
    if not records:
        raise ValueError("rows 必须是非空数组")
    if len(nxt["rows"]) + len(records) > MAX_ROWS + 8:
        # trailing empties may be reused; hard-check after fill
        pass
    columns = nxt["columns"]
    rows = list(nxt["rows"])
    if str(at or "append").strip() in {"append", "end", ""}:
        start = len(rows)
        while start > 0 and not row_is_filled(rows[start - 1], columns):
            start -= 1
    else:
        try:
            start = int(at)
        except (TypeError, ValueError) as exc:
            raise ValueError("at 必须是 append 或行下标") from exc
        if start < 0 or start > len(rows):
            raise ValueError(f"插入下标 {start} 超出 0..{len(rows)}")
    inserted: list[dict[str, Any]] = []
    for offset, raw in enumerate(records):
        if not isinstance(raw, dict):
            raise ValueError(f"rows[{offset}] 必须是对象，键为列名或列 id")
        idx = start + offset
        if idx < len(rows) and str(at or "append").strip() in {"append", "end", ""} and not row_is_filled(
            rows[idx], columns
        ):
            current = dict(rows[idx])
            cells = dict(current.get("cells") or {})
        else:
            if len(rows) >= MAX_ROWS:
                raise ValueError(f"超过 {MAX_ROWS} 行")
            current = _empty_row(columns, _next_row_id(rows))
            cells = dict(current["cells"])
            rows.insert(idx, current)
        payload = raw.get("cells")
        src = payload if isinstance(payload, dict) else raw
        if not isinstance(src, dict):
            raise ValueError(f"rows[{offset}] 必须是对象，键为列名或列 id")
        for key, value in src.items():
            if str(key) in {"id", "cells"}:
                continue
            col = resolve_col(columns, key)
            cells[str(col["id"])] = coerce_cell(value, str(col.get("type")))
        current["cells"] = cells
        rows[idx] = current
        inserted.append({"index": idx, "id": str(current.get("id") or ""), "cells": cells_by_name(current, columns)})
    nxt["rows"] = rows
    nxt = normalize_table(nxt)
    if len(nxt["rows"]) > MAX_ROWS:
        raise ValueError(f"超过 {MAX_ROWS} 行")
    return nxt, inserted


def delete_rows(table: dict[str, Any], keys: list[Any]) -> tuple[dict[str, Any], list[int]]:
    nxt = normalize_table(table)
    if not keys:
        raise ValueError("rows 必须是非空数组（行下标或行 id）")
    indexes = sorted({resolve_row_index(nxt, key) for key in keys}, reverse=True)
    for idx in indexes:
        nxt["rows"].pop(idx)
    nxt = normalize_table(nxt)
    return nxt, sorted(indexes)


def edit_columns(
    table: dict[str, Any],
    *,
    op: str,
    name: str = "",
    col_type: str = "",
    col: str = "",
    at: Any = None,
) -> dict[str, Any]:
    nxt = normalize_table(table)
    action = str(op or "").strip()
    if action not in COLUMN_OPS:
        raise ValueError(f"op 必须是 {'/'.join(COLUMN_OPS)}")
    cols = list(nxt["columns"])
    if action == "add":
        title = str(name or "").strip() or f"列{len(cols) + 1}"
        ctype = str(col_type or "text").strip() or "text"
        if ctype not in COL_TYPES:
            raise ValueError(f"type 必须是 {'/'.join(COL_TYPES)}")
        if len(cols) >= MAX_COLS:
            raise ValueError(f"超过 {MAX_COLS} 列")
        used = {str(c["id"]) for c in cols}
        new_col = {"id": _slug(title, used), "name": title, "type": ctype}
        if at in (None, "", "end", "append"):
            cols.append(new_col)
        else:
            idx = int(at)
            if idx < 0 or idx > len(cols):
                raise ValueError(f"列插入下标 {idx} 超出")
            cols.insert(idx, new_col)
        nxt["columns"] = cols
        for row in nxt["rows"]:
            cells = dict(row.get("cells") or {})
            cells[new_col["id"]] = [] if ctype == "asset[]" else ""
            row["cells"] = cells
        return normalize_table(nxt)
    target = resolve_col(cols, col or name)
    if action == "remove":
        if len(cols) <= 1:
            raise ValueError("至少保留一列")
        nxt["columns"] = [c for c in cols if c["id"] != target["id"]]
        return normalize_table(nxt)
    updated = dict(target)
    if name:
        updated["name"] = str(name).strip()
    if col_type:
        if col_type not in COL_TYPES:
            raise ValueError(f"type 必须是 {'/'.join(COL_TYPES)}")
        updated["type"] = col_type
    nxt["columns"] = [updated if c["id"] == target["id"] else c for c in cols]
    return normalize_table(nxt)
