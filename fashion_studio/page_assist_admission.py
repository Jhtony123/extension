"""page_assist 可点清单过滤（G-A11 Run + G-A13 Author UI，正交）。

纯函数：UI 与契约测试共用。不点生成/停止，也不代点首次导入向导。
`comfyui` 节点的生成/停止复用 `fs-gen-run` / `fs-gen-stop`，不另开第二条 Run 禁区。
"""
from __future__ import annotations

PICKABLE_FORBIDDEN_IDS: frozenset[str] = frozenset(
    {
        "fs-gen-run",
        "fs-gen-stop",
        "fs-comfy-import",
        "fs-comfy-mapping",
        "fs-comfy-market-save",
        "fs-comfy-remap",
        "fs-look-prepare",
        "fs-sketch-export",
        "fs-wm-record",
    }
)


def is_pickable(element_id: str) -> bool:
    key = str(element_id or "").strip()
    if not key:
        return False
    return key not in PICKABLE_FORBIDDEN_IDS
