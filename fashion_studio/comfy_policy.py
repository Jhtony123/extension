"""ComfyUI Egress / Budget policy helpers (deterministic PEP, no HTTP)."""
from __future__ import annotations

import ipaddress
from urllib.parse import urlparse

DEFAULT_COMFY_BASE = "http://127.0.0.1:8188"
DEFAULT_TIMEOUT_SEC = 1200
MAX_TIMEOUT_SEC = 2400


def clamp_timeout_sec(raw: object) -> int:
    if raw is None or raw == "":
        return DEFAULT_TIMEOUT_SEC
    if isinstance(raw, bool) or not isinstance(raw, (int, float, str)):
        return DEFAULT_TIMEOUT_SEC
    try:
        n = int(raw.strip()) if isinstance(raw, str) else int(raw)
    except (TypeError, ValueError):
        return DEFAULT_TIMEOUT_SEC
    if n <= 0:
        return DEFAULT_TIMEOUT_SEC
    return min(n, MAX_TIMEOUT_SEC)


def resolve_comfy_base_url(
    *,
    spec_base: str,
    settings_base: str,
    default: str = DEFAULT_COMFY_BASE,
) -> tuple[str, str]:
    spec = str(spec_base or "").strip()
    if spec:
        return spec, "spec"
    settings = str(settings_base or "").strip()
    if settings:
        return settings, "settings"
    return default, "default"


def _host_allowed(host: str) -> bool:
    name = (host or "").strip().lower()
    if name in {"localhost", "127.0.0.1", "::1"}:
        return True
    if name.startswith("[") and name.endswith("]"):
        name = name[1:-1]
    try:
        ip = ipaddress.ip_address(name)
    except ValueError:
        return False
    if ip.is_loopback:
        return True
    if ip.version == 4:
        return bool(ip.is_private)
    # IPv6: ULA fc00::/7, link-local fe80::/10, loopback already handled
    return bool(ip.is_private or ip.is_link_local)


def egress_allows(url: str) -> bool:
    text = str(url or "").strip()
    if not text:
        return False
    parsed = urlparse(text)
    if parsed.scheme not in {"http", "https"}:
        return False
    host = parsed.hostname
    if not host:
        return False
    return _host_allowed(host)
