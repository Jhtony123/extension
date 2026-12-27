"""Fashion Studio Job 入口 — 经 ProviderRegistry 调用 ImageProvider。"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Callable

_PLUGIN_DIR = Path(__file__).resolve().parent
if str(_PLUGIN_DIR) not in sys.path:
    sys.path.insert(0, str(_PLUGIN_DIR))

from extensions.paths import plugin_data_root, plugin_files_dir  # noqa: E402
from storage import (  # noqa: E402
    ensure_builtin_templates,
    ensure_canvas_library_classify,
    ensure_schema,
)
from phase4_jobs import PHASE4_OPS, dispatch_phase4_op  # noqa: E402

from job_assets import (  # noqa: E402
    _handle_save_asset_as,
    _handle_save_assets_to_dir,
    dispatch_asset_ops,
    enrich_asset_probe,
)
from job_catalog import dispatch_catalog_ops  # noqa: E402
from job_common import (  # noqa: E402
    PLUGIN_NAME,
    _build_asset_generation,
    _guess_rh_output_kind,
    _parse_reference_media,
    _ref_from_asset,
)
from job_generate import (  # noqa: E402
    _dispatch_video_ops,
    _handle_image_generate,
    _handle_tts_generate,
)
from job_history import dispatch_history_ops  # noqa: E402
from job_providers import dispatch_settings_ops  # noqa: E402
from job_rh import dispatch_rh_ops  # noqa: E402
from custom_generate import dispatch_custom_generate  # noqa: E402

# RunningHub jobs must not load 百炼 Wan. A failed
# ``from providers.bailian_wan_video import …`` used to surface as
# ``KeyError: 'providers.bailian_wan_video'`` on every rh_* click.
_RH_OPS = frozenset(
    {
        "rh_status",
        "rh_app_info",
        "rh_upload_asset",
        "rh_submit",
        "rh_generate",
        "rh_query",
        "rh_cancel",
    }
)


def job_needs_provider_registry(op: str) -> bool:
    """Image / video / TTS / custom generate — not RH, assets, or Comfy."""
    name = str(op or "").strip()
    if not name:
        return True
    if name in _RH_OPS or name.startswith("rh_"):
        return False
    if name in PHASE4_OPS:
        return False
    if name in {
        "comfy_generate",
        "comfy_cancel",
        "comfy_object_info",
        "record_generation_task",
        "clear_generation_tasks",
        "bind_library_root",
        "get_library_root",
        "scan_library_root",
        "reveal_library_path",
        "get_plugin_settings",
        "set_plugin_setting",
    }:
        return False
    return True


# Re-exports for unit tests that import symbols from ``run``.
__all__ = [
    "PLUGIN_NAME",
    "_build_asset_generation",
    "_dispatch_comfy_ops",
    "_guess_rh_output_kind",
    "_handle_save_asset_as",
    "_handle_save_assets_to_dir",
    "_parse_reference_media",
    "_ref_from_asset",
    "enrich_asset_probe",
    "job_needs_provider_registry",
    "run",
]


def _dispatch_comfy_ops(
    op: str,
    params: dict[str, Any],
    progress: Callable[[int, str], None],
    ctx: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    if op not in {"comfy_generate", "comfy_cancel", "comfy_object_info"}:
        return None
    from comfy_generate import run_comfy_cancel, run_comfy_generate, run_comfy_object_info

    ev = None
    if isinstance(ctx, dict):
        ev = ctx.get("cancel_event")
    if op == "comfy_generate":
        return run_comfy_generate(params, progress, ev)
    if op == "comfy_cancel":
        return run_comfy_cancel(params, progress, ev)
    return run_comfy_object_info(params, progress)


def run(
    *,
    progress: Callable[[int, str], None],
    params: dict[str, Any] | None = None,
    ctx: dict[str, Any] | None = None,
    **kwargs: Any,
) -> dict[str, Any]:
    _ = kwargs
    params = params or {}
    ctx = ctx or {}

    op = str(params.get("op") or "").strip()
    ensure_schema()
    try:
        ensure_canvas_library_classify()
    except Exception:
        pass
    try:
        from upgrade_preserve import preserve_on_boot

        preserve_on_boot(
            plugin_dir=_PLUGIN_DIR,
            data_root=plugin_data_root(PLUGIN_NAME),
        )
    except Exception:
        pass
    if op in {
        "list_prompt_library",
        "list_prompt_templates",
        "list_prompt_categories",
        "seed_templates",
        "ensure_builtin",
    }:
        ensure_builtin_templates()

    if op in PHASE4_OPS:
        return dispatch_phase4_op(op, params, progress=progress)

    for dispatch in (
        dispatch_history_ops,
        dispatch_asset_ops,
        dispatch_catalog_ops,
        dispatch_rh_ops,
        dispatch_settings_ops,
        lambda o, p, pr: _dispatch_comfy_ops(o, p, pr, ctx),
        lambda o, p, pr: dispatch_custom_generate(o, p, pr, ctx),
    ):
        handled = dispatch(op, params, progress)
        if handled is not None:
            return handled

    video = _dispatch_video_ops(op, params, progress, ctx)
    if video is not None:
        return video
    if op == "tts_generate":
        return _handle_tts_generate(params, progress, ctx)
    return _handle_image_generate(params, progress, ctx)
