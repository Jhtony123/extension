"""Load Fashion Studio pipeline policy profiles from pipeline_policy.json.

Messages stay in the planners. This module only exposes type-set buckets.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

POLICY_PATH = Path(__file__).with_name("pipeline_policy.json")
PROFILE_NAMES = frozenset({"dock", "mcp"})
BUCKETS = ("runnable", "passthrough", "latch", "manual")


def _as_type_set(raw: Any, *, label: str) -> frozenset[str]:
    if not isinstance(raw, list):
        raise ValueError(f"{label} must be a list of node types")
    out: set[str] = set()
    for item in raw:
        name = str(item or "").strip()
        if not name:
            raise ValueError(f"{label} contains an empty type")
        out.add(name)
    return frozenset(out)


def load_pipeline_profile(name: str) -> dict[str, frozenset[str]]:
    profile = str(name or "").strip()
    if profile not in PROFILE_NAMES:
        raise ValueError(f"unknown pipeline policy profile: {name!r}")
    doc = json.loads(POLICY_PATH.read_text(encoding="utf-8"))
    raw_profiles = doc.get("profiles")
    if not isinstance(raw_profiles, dict):
        raise ValueError("pipeline_policy.json missing profiles object")
    raw = raw_profiles.get(profile)
    if not isinstance(raw, dict):
        raise ValueError(f"pipeline_policy.json missing profile {profile!r}")
    loaded = {bucket: _as_type_set(raw.get(bucket), label=f"{profile}.{bucket}") for bucket in BUCKETS}
    overlap = loaded["runnable"] & loaded["manual"]
    if overlap:
        raise ValueError(f"{profile} runnable∩manual={sorted(overlap)}")
    return loaded
