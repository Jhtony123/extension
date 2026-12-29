"""泉市财务管理插件 — 作业入口：初始化演示数据（幂等，不覆盖已有修改）。"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Callable

_PLUGIN_DIR = Path(__file__).resolve().parent
if str(_PLUGIN_DIR) not in sys.path:
    sys.path.insert(0, str(_PLUGIN_DIR))

import seed_mock  # noqa: E402
from storage import write_connection  # noqa: E402


def run(
    *,
    progress: Callable[[int, str], None],
    params: dict[str, Any] | None = None,
    ctx: dict[str, Any] | None = None,
    **kwargs: Any,
) -> dict[str, Any]:
    params = params or {}
    progress(10, "检查本地财务库")
    reset = bool(params.get("reset"))
    days = int(params.get("days") or 75)
    with write_connection() as conn:
        progress(40, "写入基线参数与演示数据")
        info = seed_mock.seed_all(conn, reset=reset, days=max(3, min(days, 180)))
    progress(100, "完成")
    if info.get("seeded"):
        msg = f"演示数据已就绪：{info.get('days', 0)} 天日清（资金 {info.get('cash', 0)} 条 / 食材 {info.get('beef', 0)} 条 / 券核销 {info.get('voucher', 0)} 条）"
    else:
        msg = "已存在财务数据，未覆盖（如需重建请传 reset=true）"
    return {"ok": True, "status": "success", "message": msg, "row_count": info.get("cash", 0) + info.get("beef", 0) + info.get("voucher", 0), "tables": ["ext_qsfin_params"]}
