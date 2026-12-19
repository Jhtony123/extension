"""口播工作台 — 脚手架生成的插件入口。

约定：必须导出 run(*, progress, params=None, ctx=None) -> dict

ctx（由作业侧注入）常见字段：
- auth_mode / cdp_endpoint / login_url / plugin_name

auth.mode=cdp_reuse 时：作业前已 ensure_debug_chrome；此处用
playwright.chromium.connect_over_cdp(ctx["cdp_endpoint"]) 复用已登录页。
禁止 attach 日常 Chrome User Data；见 sop-auth-login.md。
"""
from __future__ import annotations

from typing import Any, Callable


def run(
    *,
    progress: Callable[[int, str], None],
    params: dict[str, Any] | None = None,
    ctx: dict[str, Any] | None = None,
    **kwargs: Any,
) -> dict[str, Any]:
    params = params or {}
    ctx = ctx or {}
    _ = kwargs
    auth_mode = str(ctx.get("auth_mode") or "").strip()
    cdp_endpoint = str(ctx.get("cdp_endpoint") or "").strip()

    progress(10, "脚手架空跑：初始化")
    if auth_mode == "cdp_reuse":
        progress(20, "脚手架空跑：已收到取数浏览器地址（请实现 connect_over_cdp）")
        # 实现示例（交付时取消注释并补业务选择器）：
        # from playwright.sync_api import sync_playwright
        # with sync_playwright() as p:
        #     browser = p.chromium.connect_over_cdp(cdp_endpoint)
        #     page = browser.contexts[0].pages[0] if browser.contexts else browser.new_page()
        #     ...
        _ = cdp_endpoint
    else:
        progress(20, "脚手架空跑：无 CDP 会话要求")

    progress(50, "脚手架空跑：无外部抓取（请按 SOP 实现）")
    progress(100, "完成（占位）")
    return {
        "ok": True,
        "status": "success",
        "message": "scaffold placeholder run ok",
        "row_count": 0,
        "auth_mode": auth_mode,
    }
