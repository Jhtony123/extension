"""Fashion Studio linked / copied asset path resolve + materialize helpers."""
from __future__ import annotations

import hashlib
import mimetypes
import shutil
import time
from pathlib import Path
from typing import Any

from extensions.paths import plugin_data_root, plugin_files_dir

PLUGIN_NAME = "fashion_studio"


def previewable_library_path(file_path: str) -> bool:
    """True when the host library preview can open this path."""
    fp = str(file_path or "").replace("\\", "/").strip()
    if not fp:
        return False
    if fp.startswith(("_inbox/", "link/")):
        return True
    path = Path(fp)
    if path.is_absolute() or fp.startswith("\\\\"):
        return True
    return False


def workspace_search_roots() -> list[Path]:
    """Bound session workspaces under data/workspaces/<id>/."""
    try:
        from agent.config.data_root import resolve_data_root

        ws = Path(resolve_data_root()).resolve() / "workspaces"
    except Exception:
        return []
    if not ws.is_dir():
        return []
    try:
        return [p for p in ws.iterdir() if p.is_dir()]
    except OSError:
        return []


def _is_under(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def resolve_workspace_rel_file(rel: str) -> Path | None:
    """Resolve output/files/... or inbox/... against bound workspaces.

    Multiple hits: newest mtime. Rejects ``..`` traversal.
    """
    norm = str(rel or "").replace("\\", "/").lstrip("/")
    if not norm or norm.startswith("..") or "/../" in f"/{norm}/":
        return None
    hits: list[Path] = []
    for root in workspace_search_roots():
        try:
            cand = (root / norm).resolve()
            if cand.is_file() and _is_under(cand, root):
                hits.append(cand)
        except OSError:
            continue
    if not hits:
        return None
    hits.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return hits[0]


def resolve_external_media_path(file_path: str) -> Path | None:
    """Resolve a session/absolute path the agent passed to insert_asset."""
    raw = str(file_path or "").strip()
    if not raw:
        return None
    path = Path(raw)
    try:
        if path.is_file():
            return path.resolve()
    except OSError:
        pass
    if path.is_absolute():
        return None
    norm = raw.replace("\\", "/")
    candidates: list[Path] = []
    try:
        from agent.config.data_root import resolve_data_root

        root = resolve_data_root()
        candidates.append(root / norm)
        if norm.startswith("data/"):
            candidates.append(root / norm[len("data/") :])
    except Exception:
        pass
    candidates.append(Path.cwd() / norm)
    for cand in candidates:
        try:
            if cand.is_file():
                return cand.resolve()
        except OSError:
            continue
    return resolve_workspace_rel_file(norm)


def link_file_path_key(origin_path: str, filename: str) -> str:
    """Stable virtual file_path for linked assets (no bytes under plugin data)."""
    digest = hashlib.sha1(str(origin_path).encode("utf-8", errors="replace")).hexdigest()[:16]
    safe = Path(filename or "media.bin").name.replace("\\", "/").split("/")[-1] or "media.bin"
    return f"link/{digest}_{safe}"


def publish_preview_cache(
    *,
    asset_id: int,
    origin: Path,
    filename: str,
    force_copy: bool = False,
) -> str | None:
    """No-op: originals stay on disk; preview uses ``/library?asset_id=``."""
    _ = asset_id, filename, force_copy
    if origin.is_file():
        return None
    return None


def present_asset_paths(asset: dict[str, Any]) -> dict[str, Any]:
    """Copy for the host agent. ``file_path`` is a file that exists on disk."""
    out = dict(asset)
    resolved = resolve_fs_asset_path(out)
    if resolved is None:
        return out
    readable = str(resolved)
    out["resolved_path"] = readable
    stored = str(out.get("file_path") or "").strip()
    try:
        stored_ok = bool(stored) and Path(stored).expanduser().is_file()
    except OSError:
        stored_ok = False
    if not stored_ok:
        out["file_path"] = readable
    return out


def resolve_fs_asset_path(asset: dict[str, Any]) -> Path | None:
    """Resolve readable local path for an ext_fs_assets row.

    link → origin_path (fallback files/ cache); copy → plugin data relative file_path.
    Returns None when missing / unreachable (does not raise).
    """
    mode = str(asset.get("storage_mode") or "copy").strip().lower()
    if mode == "link":
        origin = str(asset.get("origin_path") or "").strip()
        if origin:
            try:
                path = Path(origin).expanduser()
                if path.is_file():
                    return path.resolve()
            except OSError:
                pass
        # Fallback: Sidecar cache under files/ (hardlink or prior copy)
        file_path = str(asset.get("file_path") or "").strip()
        if file_path.startswith("files/"):
            cand = plugin_files_dir(PLUGIN_NAME) / Path(file_path).name
            try:
                if cand.is_file():
                    return cand.resolve()
            except OSError:
                pass
        return None

    file_path = str(asset.get("file_path") or "").strip()
    if not file_path:
        return None
    if file_path.startswith("link/"):
        origin = str(asset.get("origin_path") or "").strip()
        if origin:
            try:
                p = Path(origin).expanduser()
                if p.is_file():
                    return p.resolve()
            except OSError:
                pass
        return None
    path = Path(file_path)
    try:
        if path.is_file():
            return path.resolve()
    except OSError:
        pass
    root = plugin_data_root(PLUGIN_NAME)
    candidates = [
        root / file_path,
        root / "uploads" / Path(file_path).name,
        plugin_files_dir(PLUGIN_NAME) / Path(file_path).name,
        root / "files" / Path(file_path).name,
    ]
    for cand in candidates:
        try:
            if cand.is_file():
                return cand.resolve()
        except OSError:
            continue
    return None


_ORIGIN_PROBE_TTL_SEC = 60.0
_origin_probe_cache: dict[str, tuple[float, bool]] = {}


def invalidate_origin_probe_cache(origin: str | None = None) -> None:
    """Drop cached ``Path.is_file`` results (tests / origin changed)."""
    if origin is None:
        _origin_probe_cache.clear()
        return
    key = str(origin).strip()
    if key:
        _origin_probe_cache.pop(key, None)


def _origin_is_file(origin: str) -> bool:
    try:
        return Path(origin).expanduser().is_file()
    except OSError:
        return False


def origin_unreachable(asset: dict[str, Any]) -> bool:
    """True when a linked asset's user origin is missing (mapped drive down, deleted).

    Ignores plugin ``files/`` cache — SPEC wants the card to warn even if a
    stale hardlink preview still exists.
    """
    mode = str(asset.get("storage_mode") or "").strip().lower()
    fp = str(asset.get("file_path") or "")
    if mode != "link" and not fp.startswith("link/"):
        return False
    origin = str(asset.get("origin_path") or "").strip()
    if not origin:
        return True
    now = time.monotonic()
    hit = _origin_probe_cache.get(origin)
    if hit is not None and (now - hit[0]) < _ORIGIN_PROBE_TTL_SEC:
        return hit[1]
    missing = not _origin_is_file(origin)
    _origin_probe_cache[origin] = (now, missing)
    if len(_origin_probe_cache) > 4000:
        stale = [
            key
            for key, (ts, _) in _origin_probe_cache.items()
            if now - ts >= _ORIGIN_PROBE_TTL_SEC
        ]
        for key in stale:
            _origin_probe_cache.pop(key, None)
    return missing


def asset_source_missing(asset: dict[str, Any]) -> bool:
    return resolve_fs_asset_path(asset) is None


def thumbs_dir() -> Path:
    """Flat plugin files/ directory (static host forbids nested paths)."""
    d = plugin_files_dir(PLUGIN_NAME)
    d.mkdir(parents=True, exist_ok=True)
    return d


def materialize_linked_asset(asset: dict[str, Any]) -> dict[str, Any]:
    """Keep link storage; preview is ``/library?asset_id=`` (no AppData copy)."""
    mode = str(asset.get("storage_mode") or "copy").strip().lower()
    if mode != "link":
        return {"ok": True, "already_copy": True, "asset_id": int(asset["id"])}

    src = resolve_fs_asset_path(asset)
    if src is None:
        return {"ok": False, "code": "missing_source", "message": "源文件不可用"}
    return {
        "ok": True,
        "asset_id": int(asset["id"]),
        "file_path": str(src),
        "storage_mode": "link",
        "origin_path": str(src),
        "skipped_copy": True,
        "size": src.stat().st_size,
    }


def guess_mime(path: Path, fallback: str | None = None) -> str:
    mime, _ = mimetypes.guess_type(path.name)
    return mime or fallback or "application/octet-stream"


def save_asset_to_path(asset: dict[str, Any], dest: Path) -> dict[str, Any]:
    src = resolve_fs_asset_path(asset)
    if src is None:
        return {"ok": False, "code": "missing_source", "message": "源文件不可用"}
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dest)
    return {"ok": True, "path": str(dest), "cancelled": False}
