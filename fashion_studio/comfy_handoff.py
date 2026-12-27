"""Derived Handoff envelope — computed per run, never a static template."""
from __future__ import annotations

import hashlib
import json
from typing import Any


def derive_handoff(
    *,
    diagnostics: list[str] | None,
    circuit_state: str,
    endpoint_source: str,
    compiler_ok: bool,
) -> dict[str, Any]:
    notes = [str(x) for x in (diagnostics or []) if str(x).strip()]
    unknowns = ["output_kinds", "comfy_custom_nodes_present", "checkpoints_present"]
    unknowns.extend(notes)
    risk = ["long_timeout", "gpu_contention"]
    source = str(endpoint_source or "default")
    if source == "spec":
        risk.append("spec_overrides_egress")
    state = str(circuit_state or "closed")
    confidence = "static_only"
    if (not compiler_ok) or state != "closed":
        confidence = "unavailable"
    envelope: dict[str, Any] = {
        "assumptions": [
            "api_format_json",
            "local_or_private_http",
            "mapping_static_ok",
            "image_binds_via_comfy_upload",
        ],
        "unknowns": unknowns,
        "risk": risk,
        "confidence": confidence,
        "circuit_state": state,
        "endpoint_source": source,
        "compiler_ok": bool(compiler_ok),
    }
    raw = json.dumps(envelope, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    envelope["hash"] = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    return envelope
