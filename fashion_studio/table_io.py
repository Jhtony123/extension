"""xlsx import/export for dataTable (openpyxl)."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from table_ops import records_from_table, table_from_records


def read_xlsx(path: str | Path) -> tuple[list[str], list[list[Any]]]:
    from openpyxl import load_workbook

    wb = load_workbook(filename=str(path), read_only=True, data_only=True)
    try:
        ws = wb.active
        if ws is None:
            raise ValueError("xlsx 没有工作表")
        rows = list(ws.iter_rows(values_only=True))
    finally:
        wb.close()
    if not rows:
        raise ValueError("xlsx 是空的")
    headers = ["" if c is None else str(c).strip() for c in rows[0]]
    body: list[list[Any]] = []
    for line in rows[1:]:
        body.append(["" if c is None else c for c in line])
    if not any(headers):
        raise ValueError("xlsx 第一行需要列名")
    return headers, body


def write_xlsx(path: str | Path, table: dict[str, Any]) -> str:
    from openpyxl import Workbook

    headers, body = records_from_table(table)
    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "表格"
    ws.append(headers)
    for line in body:
        ws.append(line)
    dest = Path(path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    wb.save(dest)
    return str(dest)


def import_table_from_xlsx(path: str | Path, *, existing: dict[str, Any] | None = None) -> dict[str, Any]:
    headers, body = read_xlsx(path)
    return table_from_records(headers, body, existing=existing)
