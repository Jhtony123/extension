"""User-bound library_root, canvas output folders, inbox, preview allowlist."""
from __future__ import annotations

import json
import os
import re
import unicodedata
from pathlib import Path
from typing import Any

PLUGIN_NAME = "fashion_studio"
SETTING_LIBRARY_ROOT = "library_root"
SETTING_ASSETS_WIPED = "library_assets_wiped"
INBOX_DIR_NAME = "_inbox"
IMPORTS_DIR_NAME = "_imports"
THUMBS_DIR_NAME = "_thumbs"
DELETED_CANVAS_SUFFIX = "_已删除画布"
_WIN_BAD = re.compile(r'[<>:"/\\|?*]+')
_UNTITLED = re.compile(r"^未命名画布")
_WIN_RESERVED = frozenset(
    {
        "con",
        "prn",
        "aux",
        "nul",
        *(f"com{i}" for i in range(1, 10)),
        *(f"lpt{i}" for i in range(1, 10)),
    }
)
_SYSTEM_FOLDERS = frozenset(
    {
        INBOX_DIR_NAME.casefold(),
        IMPORTS_DIR_NAME.casefold(),
        THUMBS_DIR_NAME.casefold(),
        "inbox",
        "imports",
        "thumbs",
    }
)


def sanitize_folder_name(name: str) -> str:
    raw = unicodedata.normalize("NFKC", str(name or "")).strip()
    raw = _WIN_BAD.sub("_", raw).strip(" .")
    raw = re.sub(r"_+", "_", raw)
    return raw[:80] or "canvas"


def is_untitled_canvas_name(name: str) -> bool:
    return bool(_UNTITLED.match(str(name or "").strip()))


def _settings() -> dict[str, str]:
    """Read plugin settings.json without importing the ``providers`` package.

    Preview / thumb paths call this on the HTTP thread. ``from providers.credentials``
    would exec ``providers/__init__.py`` and race Job ``from providers import …``
    (``KeyError: 'providers'``).
    """
    from extensions.paths import plugin_data_root

    path = plugin_data_root(PLUGIN_NAME) / "settings.json"
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(raw, dict):
        return {}
    out: dict[str, str] = {}
    for key, val in raw.items():
        sk = str(key or "").strip()
        sv = str(val or "").strip()
        if sk and sv:
            out[sk] = sv
    return out


def library_root() -> Path | None:
    raw = str(_settings().get(SETTING_LIBRARY_ROOT) or "").strip()
    if not raw:
        return None
    path = Path(raw)
    try:
        resolved = path.resolve()
    except OSError:
        return None
    if not resolved.is_dir():
        return None
    return resolved


def require_library_root() -> Path:
    root = library_root()
    if root is None:
        raise ValueError("请先在设置中绑定素材保存路径")
    return root


def inbox_dir(*, create: bool = True) -> Path:
    dest = require_library_root() / INBOX_DIR_NAME
    if create:
        dest.mkdir(parents=True, exist_ok=True)
    return dest


def imports_dir(*, create: bool = True) -> Path:
    dest = require_library_root() / IMPORTS_DIR_NAME
    if create:
        dest.mkdir(parents=True, exist_ok=True)
    return dest


def indexed_abs_paths() -> set[str]:
    from storage import read_connection

    found: set[str] = set()
    with read_connection() as conn:
        rows = conn.execute(
            "SELECT origin_path, file_path FROM ext_fs_assets"
        ).fetchall()
    for row in rows:
        for raw in (row["origin_path"], row["file_path"]):
            text = str(raw or "").strip()
            if not text:
                continue
            p = Path(text)
            if not p.is_absolute():
                continue
            try:
                found.add(str(p.resolve()))
            except OSError:
                continue
    return found


_USER_ORIGINAL_INGEST_SOURCES = frozenset({"upload", "import", "folder"})


def is_unc_path(path: str | Path) -> bool:
    """True for ``\\\\host\\share\\…`` / ``//host/share/…`` (LAN NAS, Win+R)."""
    text = str(path or "").strip()
    if not text:
        return False
    slashes = text.replace("\\", "/")
    if slashes.startswith("//?/UNC/") or slashes.startswith("//?/unc/"):
        return True
    return slashes.startswith("//") and not slashes.startswith("///")


def normalize_ingest_path(raw: str | Path) -> Path:
    """Normalize a user media path without opening SMB junctions.

    ``Path.resolve()`` on UNC can stall on ``\\\\192.168.x.x`` shares. Keep
    the picker path as-is after ``normpath``.
    """
    text = str(raw or "").strip()
    if not text:
        raise ValueError("empty path")
    if is_unc_path(text):
        return Path(os.path.normpath(text))
    path = Path(text).expanduser()
    try:
        return path.resolve()
    except OSError:
        return path


def is_derived_ingest_source(source: str) -> bool:
    """Tool / generate / grid outputs must be owned copies, never outside-root links.

    User-picked originals (``upload`` / ``import`` / ``folder``) stay as projections
    when they sit outside ``library_root``. Everything else — ``media_output``,
    ``grid_compose``, tool node types, ``ai_generated`` — is plugin-produced.
    """
    token = str(source or "").strip().lower()
    if not token:
        return False
    return token not in _USER_ORIGINAL_INGEST_SOURCES


def is_ephemeral_ingest_path(path: Path) -> bool:
    """Session / plugin temp files have no durable user path; copy those.

    User disks outside ``library_root`` stay as ``storage_mode=link`` projections.
    """
    if is_unc_path(path):
        return False
    try:
        resolved = path.expanduser().resolve()
    except OSError:
        return False
    roots: list[Path] = []
    try:
        from agent.config.data_root import resolve_data_root

        roots.append(Path(resolve_data_root()).resolve())
    except Exception:
        pass
    try:
        from extensions.paths import plugin_data_root

        roots.append(plugin_data_root(PLUGIN_NAME).resolve())
    except Exception:
        pass
    for root in roots:
        try:
            resolved.relative_to(root)
            return True
        except ValueError:
            continue
    return False


def index_linked_file(path: Path, *, source: str = "import") -> int | None:
    """Index an outside-root original in place as a projection (no copy)."""
    from asset_link import link_file_path_key
    from media_types import guess_media_kind, is_allowed_media
    from storage import find_asset_by_file_path, insert_asset, restore_asset

    resolved = normalize_ingest_path(path)
    if not resolved.is_file() or not is_allowed_media(resolved.name):
        return None
    key = str(resolved)
    existing = find_asset_by_file_path(key, include_trash=True)
    if existing:
        eid = int(existing["id"])
        if existing.get("deleted_at"):
            restore_asset(eid)
        return eid
    return insert_asset(
        filename=resolved.name,
        file_path=link_file_path_key(key, resolved.name),
        origin_path=key,
        file_size=resolved.stat().st_size,
        media_kind=guess_media_kind(resolved.name),
        mime_type="",
        source=source,
        storage_mode="link",
    )


def index_owned_file(
    path: Path, *, source: str, known: set[str] | None = None
) -> int | None:
    from media_types import guess_media_kind, is_allowed_media
    from storage import find_asset_by_file_path, insert_asset

    resolved = path.expanduser().resolve()
    if not resolved.is_file() or not path_is_allowed(resolved):
        return None
    if not is_allowed_media(resolved.name):
        return None
    key = str(resolved)
    indexed = known if known is not None else indexed_abs_paths()
    if key in indexed:
        return None
    if find_asset_by_file_path(key, include_trash=True):
        if known is not None:
            known.add(key)
        return None
    kind = guess_media_kind(resolved.name)
    aid = insert_asset(
        filename=resolved.name,
        file_path=key,
        origin_path=key,
        file_size=resolved.stat().st_size,
        media_kind=kind,
        mime_type="",
        source=source,
        storage_mode="owned",
    )
    if known is not None:
        known.add(key)
    return aid


def drop_unused_system_dirs(root: Path | None = None) -> None:
    """Remove empty ``_inbox`` / ``_imports`` left by older binds."""
    base = root if root is not None else library_root()
    if base is None:
        return
    for name in (INBOX_DIR_NAME, IMPORTS_DIR_NAME):
        path = base / name
        try:
            if path.is_dir() and not any(path.iterdir()):
                path.rmdir()
        except OSError:
            continue


def scan_library_root() -> dict[str, Any]:
    root = require_library_root()
    drop_unused_system_dirs(root)
    known = indexed_abs_paths()
    created = 0
    skipped = 0
    for item in root.rglob("*"):
        if not item.is_file():
            continue
        if THUMBS_DIR_NAME in item.parts:
            continue
        aid = index_owned_file(item, source="folder", known=known)
        if aid is None:
            skipped += 1
        else:
            created += 1
    recycle_orphan_thumbs(root)
    return {"ok": True, "created": created, "skipped": skipped}


def canvas_folder_name(name: str, canvas_id: int | None = None) -> str:
    """Folder name equals the sanitized canvas name (canvas_id kept for callers)."""
    del canvas_id
    return sanitize_folder_name(name)


def assert_canvas_name_available(
    name: str, *, exclude_id: int | None = None
) -> str:
    """Raise if the display name or its folder would collide. Returns folder name."""
    label = str(name or "").strip()
    if not label:
        raise ValueError("画布名称不能为空")
    if is_untitled_canvas_name(label):
        raise ValueError("请使用正式名称，不能使用「未命名画布」")
    folder = canvas_folder_name(label)
    key = folder.casefold()
    if key in _SYSTEM_FOLDERS or key in _WIN_RESERVED:
        raise ValueError(f"不能使用系统保留名称「{folder}」")
    if key.endswith(DELETED_CANVAS_SUFFIX.casefold()):
        raise ValueError("不能使用已删除画布的归档名称")
    from storage import read_connection

    with read_connection() as conn:
        rows = conn.execute("SELECT id, name FROM ext_fs_canvases").fetchall()
    for row in rows:
        rid = int(row["id"] if hasattr(row, "keys") else row[0])
        if exclude_id is not None and rid == int(exclude_id):
            continue
        other = str(row["name"] if hasattr(row, "keys") else row[1] or "").strip()
        if canvas_folder_name(other).casefold() == key:
            raise ValueError(f"已有同名画布「{other}」")
    return folder


def _parse_meta(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return dict(raw)
    text = str(raw or "").strip()
    if not text:
        return {}
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return {}
    return dict(parsed) if isinstance(parsed, dict) else {}


def canvas_output_dir_from_row(row: dict[str, Any] | None) -> Path | None:
    if not row:
        return None
    meta = _parse_meta(row.get("metadata"))
    raw = str(meta.get("output_dir") or "").strip()
    if not raw:
        return None
    path = Path(raw)
    try:
        resolved = path.resolve()
    except OSError:
        return None
    return resolved if resolved.is_dir() else None


def allowlist_roots() -> list[Path]:
    roots: list[Path] = []
    root = library_root()
    if root is not None:
        roots.append(root)
        inbox = root / INBOX_DIR_NAME
        if inbox.is_dir():
            roots.append(inbox.resolve())
    try:
        from storage import read_connection

        with read_connection() as conn:
            rows = conn.execute(
                "SELECT metadata FROM ext_fs_canvases"
            ).fetchall()
        for row in rows:
            dest = canvas_output_dir_from_row({"metadata": row["metadata"]})
            if dest is not None:
                roots.append(dest)
    except Exception:
        pass
    uniq: list[Path] = []
    seen: set[str] = set()
    for item in roots:
        key = str(item)
        if key in seen:
            continue
        seen.add(key)
        uniq.append(item)
    return uniq


def path_is_allowed(path: Path, roots: list[Path] | None = None) -> bool:
    try:
        resolved = path.resolve()
    except OSError:
        return False
    if not resolved.exists():
        return False
    check = roots if roots is not None else allowlist_roots()
    for root in check:
        try:
            resolved.relative_to(root.resolve())
            return True
        except ValueError:
            continue
    return False


def resolve_linked_preview_rel(rel: str) -> Path | None:
    """Serve ``link/{digest}_{name}`` by looking up the registered origin."""
    text = str(rel or "").replace("\\", "/").strip()
    if not text.startswith("link/"):
        return None
    from storage import find_asset_by_file_path

    row = find_asset_by_file_path(text, include_trash=True)
    if not row:
        return None
    origin = str(row.get("origin_path") or "").strip()
    if not origin:
        return None
    try:
        path = Path(origin).expanduser()
        if path.is_file():
            return path.resolve()
    except OSError:
        return None
    return None


def resolve_rel_under_roots(rel: str, roots: list[Path] | None = None) -> Path | None:
    text = str(rel or "").replace("\\", "/").strip()
    if not text or ".." in Path(text).parts:
        return None
    linked = resolve_linked_preview_rel(text)
    if linked is not None:
        return linked
    abs_cand = Path(text)
    if abs_cand.is_absolute() and abs_cand.is_file() and path_is_allowed(abs_cand, roots):
        return abs_cand.resolve()
    text = text.lstrip("/")
    check = roots if roots is not None else allowlist_roots()
    for root in check:
        candidate = (root / text).resolve()
        if path_is_allowed(candidate, [root]):
            if candidate.is_file():
                return candidate
    root = library_root()
    if root is not None:
        candidate = (root / text).resolve()
        if path_is_allowed(candidate, check):
            if candidate.is_file():
                return candidate
    return resolve_legacy_files_rel(text)


def plugin_files_root() -> Path:
    from extensions.paths import plugin_files_dir

    return plugin_files_dir(PLUGIN_NAME)


def resolve_legacy_files_rel(rel: str) -> Path | None:
    """Serve leftover plugin ``files/thumb_*.jpg`` posters after library_root."""
    text = str(rel or "").replace("\\", "/").strip()
    if not text.startswith("files/"):
        return None
    parts = Path(text).parts
    if ".." in parts or len(parts) != 2:
        return None
    name = parts[1]
    if not name:
        return None
    try:
        files_root = plugin_files_root().resolve()
        candidate = (files_root / name).resolve()
        candidate.relative_to(files_root)
        return candidate if candidate.is_file() else None
    except (OSError, ValueError):
        return None


def canvas_folder_for_media(path: Path | str | None) -> Path | None:
    """Top-level user/canvas folder under library_root for this file, else None.

    ``_inbox`` / ``_imports`` / ``_thumbs`` are system folders, not canvas dirs.
    """
    if path is None or str(path).strip() == "":
        return None
    root = library_root()
    if root is None:
        return None
    try:
        rel = Path(path).expanduser().resolve().relative_to(root.resolve())
    except (OSError, ValueError):
        return None
    if not rel.parts:
        return None
    top = rel.parts[0]
    if top.casefold() in _SYSTEM_FOLDERS:
        return None
    folder = (root / top).resolve()
    if not folder.is_dir():
        return None
    return folder


def prune_empty_thumbs_dir(path: Path) -> None:
    """Remove a plugin ``_thumbs`` folder once it has no files left."""
    try:
        target = path.expanduser().resolve()
    except OSError:
        return
    if target.name.casefold() != THUMBS_DIR_NAME.casefold() or not target.is_dir():
        return
    root = library_root()
    if root is None or not _path_under_root(target, root):
        return
    try:
        if any(target.iterdir()):
            return
    except OSError:
        return
    try:
        target.rmdir()
    except OSError:
        pass


def recycle_thumbs_dir(path: Path) -> bool:
    """Send a canvas or library ``_thumbs`` folder to the recycle bin."""
    try:
        target = path.expanduser().resolve()
    except OSError:
        return False
    if target.name.casefold() != THUMBS_DIR_NAME.casefold() or not target.is_dir():
        return False
    root = library_root()
    if root is None or not _path_under_root(target, root):
        return False
    return recycle_library_item(target)


def library_thumb_file(thumbnail_path: str) -> Path | None:
    raw = str(thumbnail_path or "").strip()
    if not raw:
        return None
    dest = Path(raw)
    root = library_root()
    if not dest.is_absolute() and root is not None:
        dest = root / raw
    try:
        dest = dest.resolve()
    except OSError:
        return None
    return dest if dest.is_file() else None


def _thumbs_dirs(root: Path) -> list[Path]:
    found = [root / THUMBS_DIR_NAME]
    try:
        children = list(root.iterdir())
    except OSError:
        return found
    for child in children:
        if not child.is_dir() or child.name.casefold() in _SYSTEM_FOLDERS:
            continue
        nested = child / THUMBS_DIR_NAME
        if nested.is_dir():
            found.append(nested)
    return found


def recycle_thumbs_for_asset_ids(asset_ids: set[int] | list[int]) -> None:
    """Drop ``thumb_{id}_*`` stills under the library root and each canvas folder."""
    ids = {int(item) for item in asset_ids if int(item) > 0}
    root = library_root()
    if root is None or not ids:
        return
    needles = tuple(f"thumb_{aid}_" for aid in ids)
    for folder in _thumbs_dirs(root):
        if not folder.is_dir():
            continue
        try:
            files = list(folder.iterdir())
        except OSError:
            continue
        for item in files:
            if not item.is_file():
                continue
            if any(item.name.startswith(prefix) for prefix in needles):
                recycle_library_item(item)
        prune_empty_thumbs_dir(folder)


def recycle_orphan_thumbs(root: Path | None = None) -> None:
    """Remove ``thumb_{id}_*`` files whose asset row is already gone."""
    base = root if root is not None else library_root()
    if base is None:
        return
    from storage import read_connection

    live: set[int] = set()
    with read_connection() as conn:
        rows = conn.execute("SELECT id FROM ext_fs_assets").fetchall()
    for row in rows:
        try:
            live.add(int(row["id"] if hasattr(row, "keys") else row[0]))
        except (TypeError, ValueError, KeyError, IndexError):
            continue
    for folder in _thumbs_dirs(base):
        if not folder.is_dir():
            continue
        try:
            files = list(folder.iterdir())
        except OSError:
            continue
        for item in files:
            if not item.is_file() or not item.name.startswith("thumb_"):
                continue
            aid_text = item.name[len("thumb_") :].split("_", 1)[0]
            try:
                aid = int(aid_text)
            except ValueError:
                continue
            if aid not in live:
                try:
                    recycle_library_item(item)
                except OSError:
                    continue
        prune_empty_thumbs_dir(folder)


def recycle_library_item(path: Path) -> bool:
    """Move a library file or folder to the OS recycle bin. Missing → False."""
    try:
        target = path.expanduser().resolve()
    except OSError:
        return False
    if not target.exists():
        return False
    from agent.permissions.recycle_bin import send_to_recycle_bin

    send_to_recycle_bin(target)
    return True


def video_thumb_dest(
    *,
    asset_id: int,
    stem: str,
    existing: str = "",
    source_path: Path | str | None = None,
) -> tuple[str, Path]:
    """Poster JPEG. Canvas media → ``{canvas}/_thumbs/``; else library ``_thumbs/``."""
    safe = "".join(
        c if c.isalnum() or c in "-_" else "_" for c in str(stem or "")
    )[:48] or f"asset_{int(asset_id)}"
    rel_existing = str(existing or "").strip().replace("\\", "/")
    if rel_existing.endswith("_p.jpg"):
        name = f"thumb_{int(asset_id)}_{safe}_r.jpg"
    elif rel_existing:
        name = f"thumb_{int(asset_id)}_{safe}_p.jpg"
    else:
        name = f"thumb_{int(asset_id)}_{safe}.jpg"
    root = library_root()
    canvas_dir = canvas_folder_for_media(source_path)
    if root is not None and canvas_dir is not None:
        dest_dir = canvas_dir / THUMBS_DIR_NAME
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = dest_dir / name
        if dest.is_file() and not rel_existing:
            name = f"thumb_{int(asset_id)}_{safe}_p.jpg"
            dest = dest_dir / name
        rel = dest.resolve().relative_to(root.resolve()).as_posix()
        return rel, dest
    if root is not None:
        dest_dir = root / THUMBS_DIR_NAME
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = dest_dir / name
        if dest.is_file() and not rel_existing:
            name = f"thumb_{int(asset_id)}_{safe}_p.jpg"
            dest = dest_dir / name
        return f"{THUMBS_DIR_NAME}/{name}", dest
    dest_dir = plugin_files_root()
    dest_dir.mkdir(parents=True, exist_ok=True)
    return f"files/{name}", dest_dir / name


def library_rel_url(path: Path) -> str:
    """Relative path from library_root when possible."""
    root = library_root()
    resolved = path.resolve()
    if root is not None:
        try:
            rel = resolved.relative_to(root).as_posix()
            return rel
        except ValueError:
            pass
    return resolved.name


def preview_url_for_path(path: Path) -> str:
    rel = library_rel_url(path)
    from urllib.parse import quote

    return f"/agent/extensions/fashion_studio/library?rel={quote(rel)}"


def preview_url_for_asset(asset_id: int) -> str:
    return f"/agent/extensions/fashion_studio/library?asset_id={int(asset_id)}"


def wipe_all_assets() -> int:
    from storage import write_connection

    with write_connection() as conn:
        conn.execute("PRAGMA foreign_keys = OFF")
        # Fresh DBs may still have asset_tags FK pointing at a migrate leftover
        # ``ext_fs_assets__old``; DROP avoids that dangling parent.
        conn.execute("DROP TABLE IF EXISTS ext_fs_asset_tags")
        cur = conn.execute("DELETE FROM ext_fs_assets")
        conn.execute(
            "CREATE TABLE IF NOT EXISTS ext_fs_asset_tags ("
            "  asset_id INTEGER REFERENCES ext_fs_assets(id) ON DELETE CASCADE,"
            "  tag_id INTEGER REFERENCES ext_fs_tags(id) ON DELETE CASCADE,"
            "  PRIMARY KEY (asset_id, tag_id)"
            ")"
        )
        conn.execute("PRAGMA foreign_keys = ON")
        return int(cur.rowcount or 0)


def bind_library_root(path: str, *, wipe_if_first: bool = True) -> dict[str, Any]:
    from providers.credentials import load_plugin_settings, save_plugin_setting

    dest = Path(str(path or "").strip())
    if not dest.is_dir():
        raise ValueError("保存路径不存在或不是文件夹")
    resolved = dest.resolve()
    save_plugin_setting(SETTING_LIBRARY_ROOT, str(resolved), plugin_name=PLUGIN_NAME)
    wiped = 0
    settings = load_plugin_settings(plugin_name=PLUGIN_NAME)
    already = str(settings.get(SETTING_ASSETS_WIPED) or "").strip() == "1"
    if wipe_if_first and not already:
        wiped = wipe_all_assets()
        save_plugin_setting(SETTING_ASSETS_WIPED, "1", plugin_name=PLUGIN_NAME)
    scanned = scan_library_root()
    return {
        "ok": True,
        "library_root": str(resolved),
        "wiped": wiped,
        "scanned": scanned,
    }


def create_canvas_output_dir(canvas_id: int, name: str) -> Path:
    root = require_library_root()
    folder = canvas_folder_name(name, canvas_id)
    dest = (root / folder).resolve()
    dest.relative_to(root)
    dest.mkdir(parents=True, exist_ok=True)
    return dest


def _path_under_root(child: Path, root: Path) -> bool:
    try:
        child.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        c = str(child.resolve()).replace("\\", "/").casefold()
        p = str(root.resolve()).replace("\\", "/").casefold().rstrip("/")
        return c == p or c.startswith(p + "/")


def _rename_canvas_dir(src: Path, dest: Path) -> None:
    if src.resolve() == dest.resolve():
        if src.name != dest.name:
            tmp = src.with_name(src.name + ".__fs_rename__")
            src.rename(tmp)
            tmp.rename(dest)
        return
    if dest.exists():
        raise ValueError(f"目标文件夹已存在: {dest.name}")
    src.rename(dest)


def archived_canvas_folder_name(name: str, n: int = 0) -> str:
    """`{safeName}_已删除画布` or `_2` when that folder already exists."""
    suffix = DELETED_CANVAS_SUFFIX if n <= 0 else f"{DELETED_CANVAS_SUFFIX}_{n}"
    room = max(8, 80 - len(suffix))
    base = sanitize_folder_name(name)[:room].rstrip(" ._") or "canvas"
    return sanitize_folder_name(f"{base}{suffix}")


def live_canvas_output_dir(canvas_id: int) -> Path | None:
    from canvas_ops import get_canvas_row

    row = get_canvas_row(int(canvas_id))
    if not row:
        raise ValueError(f"画布不存在: {canvas_id}")
    root = library_root()
    existing = canvas_output_dir_from_row(row)
    if existing is None:
        label = str(row.get("name") or "").strip()
        if root is not None and label:
            candidate = (root / canvas_folder_name(label)).resolve()
            existing = candidate if candidate.is_dir() else None
    if existing is None or not existing.exists():
        return None
    return existing


def archive_canvas_output_dir(canvas_id: int) -> Path | None:
    """Rename the canvas folder so a later same-name canvas does not reuse it."""
    existing = live_canvas_output_dir(int(canvas_id))
    if existing is None:
        return None
    thumbs = existing / THUMBS_DIR_NAME
    if thumbs.is_dir():
        recycle_thumbs_dir(thumbs)
    root = library_root()
    if root is None or not _path_under_root(existing, root):
        return existing
    from canvas_ops import get_canvas_row

    row = get_canvas_row(int(canvas_id))
    label = str((row or {}).get("name") or existing.name).strip() or existing.name
    n = 0
    dest = (root / archived_canvas_folder_name(label, n)).resolve()
    while dest.exists():
        n += 1
        if n > 99:
            raise ValueError("无法归档已删除画布文件夹")
        dest = (root / archived_canvas_folder_name(label, n)).resolve()
    dest.relative_to(root)
    _rename_canvas_dir(existing, dest)
    return dest


def recycle_canvas_output_dir(canvas_id: int) -> Path | None:
    """Send the live canvas folder to the OS recycle bin. None if already gone."""
    existing = live_canvas_output_dir(int(canvas_id))
    if existing is None:
        return None
    root = library_root()
    if root is None or not _path_under_root(existing, root):
        return None
    recycle_library_item(existing)
    return existing


def persist_canvas_output_dir(canvas_id: int, dest: Path) -> None:
    from storage import write_connection

    with write_connection() as conn:
        row = conn.execute(
            "SELECT metadata FROM ext_fs_canvases WHERE id = ?",
            (int(canvas_id),),
        ).fetchone()
        if row is None:
            raise ValueError(f"画布不存在: {canvas_id}")
        meta = _parse_meta(row["metadata"] if hasattr(row, "keys") else row[0])
        meta["output_dir"] = str(dest.resolve())
        conn.execute(
            "UPDATE ext_fs_canvases SET metadata = ? WHERE id = ?",
            (json.dumps(meta, ensure_ascii=False), int(canvas_id)),
        )


def sync_canvas_output_dir(canvas_id: int, name: str) -> Path:
    """Create or rename the on-disk folder so it matches the canvas name."""
    root = require_library_root()
    dest = (root / canvas_folder_name(name, canvas_id)).resolve()
    dest.relative_to(root)
    from canvas_ops import get_canvas_row

    row = get_canvas_row(int(canvas_id))
    if not row:
        raise ValueError(f"画布不存在: {canvas_id}")
    existing = canvas_output_dir_from_row(row)
    if existing is not None and existing.exists():
        same_parent = existing.parent.resolve() == dest.parent.resolve()
        if not same_parent and not _path_under_root(existing, root):
            persist_canvas_output_dir(int(canvas_id), existing)
            return existing
        _rename_canvas_dir(existing, dest)
        persist_canvas_output_dir(int(canvas_id), dest)
        return dest
    dest.mkdir(parents=True, exist_ok=True)
    persist_canvas_output_dir(int(canvas_id), dest)
    return dest


def ensure_canvas_output_dir(canvas_id: int) -> Path:
    from canvas_ops import get_canvas_row

    row = get_canvas_row(int(canvas_id))
    if not row:
        raise ValueError(f"画布不存在: {canvas_id}")
    name = str(row.get("name") or "").strip()
    if not name or is_untitled_canvas_name(name):
        raise ValueError("请先为画布命名后再生成")
    return sync_canvas_output_dir(int(canvas_id), name)


def resolve_generate_dir(canvas_id: int | str | None) -> Path:
    if canvas_id is None or str(canvas_id).strip() == "":
        return inbox_dir(create=True)
    try:
        cid = int(canvas_id)
    except (TypeError, ValueError):
        return inbox_dir(create=True)
    return ensure_canvas_output_dir(cid)


def resolve_paste_dir(canvas_id: int | str | None) -> Path:
    """Spec 2.3: named canvas folder if it can be resolved; otherwise _inbox/."""
    if canvas_id is None or str(canvas_id).strip() == "":
        return inbox_dir(create=True)
    try:
        cid = int(canvas_id)
    except (TypeError, ValueError):
        return inbox_dir(create=True)
    try:
        return ensure_canvas_output_dir(cid)
    except ValueError:
        return inbox_dir(create=True)


def _asset_duration_ms(asset: dict) -> int | None:
    raw = asset.get("duration_ms")
    if isinstance(raw, bool) or not isinstance(raw, (int, float, str)):
        return None
    try:
        ms = int(raw)
    except (TypeError, ValueError):
        return None
    return ms if ms > 0 else None


def _usable_video_thumb(asset: dict) -> Path | None:
    if str(asset.get("media_kind") or "").strip().lower() != "video":
        return None
    from media_thumb import thumb_file_usable

    existing = str(asset.get("thumbnail_path") or "").strip()
    if not thumb_file_usable(existing):
        return None
    return resolve_rel_under_roots(existing)


def poster_response_cache(asset_id: int | None, served: Path | None = None) -> str:
    """Long-cache a duration-keyed still. Thumb fallbacks must revalidate."""
    if asset_id is None:
        return "private, no-cache"
    from storage import get_asset

    asset = get_asset(int(asset_id))
    if not asset or not _asset_duration_ms(asset):
        return "private, no-cache"
    if served is not None:
        thumb = _usable_video_thumb(asset)
        if thumb is not None:
            try:
                if served.resolve() == thumb.resolve():
                    return "private, no-cache"
            except OSError:
                return "private, no-cache"
    return "private, max-age=86400"


def _apply_shared_preview(
    path: Path,
    *,
    view: bool,
    poster: bool,
    proxy: bool = False,
    duration_ms: int | None = None,
) -> Path:
    """Desktop media outlet. Card thumbs stay on the plugin 512 JPEG path."""
    if poster:
        from agent.media.view_preview import resolve_video_poster

        hit = resolve_video_poster(path, duration_ms=duration_ms)
        if hit is None:
            raise FileNotFoundError("视频海报不可用")
        return hit
    if proxy:
        from agent.media.view_preview import resolve_video_proxy

        return resolve_video_proxy(path)
    if view:
        from agent.media.view_preview import resolve_view_image

        return resolve_view_image(path)
    return path


def resolve_preview_file(
    *,
    rel: str = "",
    asset_id: int | None = None,
    thumb: bool = False,
    view: bool = False,
    poster: bool = False,
    proxy: bool = False,
) -> Path:
    if asset_id is not None:
        from storage import get_asset

        asset = get_asset(int(asset_id))
        if not asset:
            raise FileNotFoundError("素材不存在")
        thumb_hit: Path | None = None
        if poster:
            kind = str(asset.get("media_kind") or "").strip().lower()
            thumb_hit = _usable_video_thumb(asset) if kind == "video" else None
            # A thumb grabbed before duration was known only sampled the opener.
            # Once duration exists, poster=1 uses the duration-keyed still.
            if kind == "video" and _asset_duration_ms(asset) is None and thumb_hit is not None:
                return thumb_hit

        def finish_preview(path: Path) -> Path:
            try:
                return _apply_shared_preview(
                    path,
                    view=view and not thumb,
                    poster=poster,
                    proxy=proxy and not thumb,
                    duration_ms=_asset_duration_ms(asset) if poster else None,
                )
            except FileNotFoundError:
                if poster and thumb_hit is not None:
                    return thumb_hit
                raise

        if thumb:
            kind = str(asset.get("media_kind") or "").strip().lower()
            if kind == "video":
                from media_thumb import thumb_file_usable

                existing = str(asset.get("thumbnail_path") or "").strip()
                if thumb_file_usable(existing):
                    hit = resolve_rel_under_roots(existing)
                    if hit is not None:
                        return hit
            elif kind != "audio":
                from media_thumb import ensure_image_thumb

                rel_thumb = ensure_image_thumb(asset)
                if rel_thumb:
                    hit = resolve_rel_under_roots(rel_thumb)
                    if hit is not None:
                        return hit
        mode = str(asset.get("storage_mode") or "").strip().lower()
        origin = str(asset.get("origin_path") or "").strip()
        file_path = str(asset.get("file_path") or "").strip()
        if mode == "link" and origin:
            path = Path(origin)
            if path.is_file():
                return finish_preview(path.resolve())
        if file_path:
            path = Path(file_path)
            if path.is_file() and path_is_allowed(path):
                return finish_preview(path.resolve())
            hit = resolve_rel_under_roots(file_path)
            if hit is not None:
                return finish_preview(hit)
        raise FileNotFoundError("素材文件不可用")
    hit = resolve_rel_under_roots(rel)
    if hit is None:
        raise FileNotFoundError("文件不在已绑定目录内")
    return _apply_shared_preview(hit, view=view, poster=poster, proxy=proxy)
