"""Job orchestrator for comfy_generate / comfy_cancel / comfy_object_info."""
from __future__ import annotations

import logging
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

from comfy_adapter import adapt
from comfy_catalog import load_catalog_workflow
from comfy_compiler import AssetMissing, MappingMiss, compile_graph
from comfy_handoff import derive_handoff
from comfy_lease import AdmitRejected, admit, release
from comfy_policy import clamp_timeout_sec, egress_allows, resolve_comfy_base_url
from custom_nodes import get_spec
from extensions.paths import plugin_files_dir as _platform_files_dir
from providers.comfyui_client import (
    Circuit,
    ComfyUIClient,
    ComfyUnreachable,
    ComfyUrlForbidden,
)
from providers.credentials import load_plugin_settings
from job_common import _build_asset_generation, apply_look_output_name
from media_types import bytes_for_model_image
from storage import get_asset, get_rh_app, insert_asset, insert_task, update_task

PLUGIN_NAME = "fashion_studio"
_log = logging.getLogger("fashion_studio")
POLL_INTERVAL_SEC = 2.0
QUEUE_UNKNOWN_EXTRA = 2
# Queue already dropped the prompt while /history is still flushing.
HISTORY_FLUSH_RETRIES = 15
_QUEUE_SHARE_LOCK = threading.Lock()
_QUEUE_SHARE: dict[str, tuple[threading.Event, list[tuple[str, Any]]]] = {}
QUEUE_WAIT_MAX_SEC = 86400
CONNECT_FAIL_LIMIT = 3
EMPTY_OUTPUT_RETRIES = 3
VIEW_RETRY = 3
COMFY_TRANSIENT_RETRIES = 2
TRANSIENT_COMFY_CODES = frozenset(
    {
        "comfy_unreachable",
        "comfy_prompt_rejected",
        "comfy_failed",
        "comfy_no_output",
        "comfy_upload_failed",
    }
)
IMAGE_EXTS = frozenset({".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"})
VIDEO_EXTS = frozenset({".mp4", ".webm", ".mov", ".mkv", ".avi", ".m4v"})
AUDIO_EXTS = frozenset({".mp3", ".wav", ".flac", ".ogg", ".m4a", ".aac", ".wma"})
HISTORY_MEDIA_KEYS = (
    "images",
    "gifs",
    "videos",
    "video",
    "audio",
    "audios",
    "animated",
    "files",
)

_INFLIGHT: dict[tuple[str, str], str] = {}
_PROMPT_IDS: dict[tuple[str, str], str] = {}
_CANCEL_EVENTS: dict[tuple[str, str], Any] = {}
_CIRCUIT = Circuit()
_SUBMIT_LOCK = threading.Lock()


class LookSubmitGate:
    """POST /prompt in look-index order even when compile/upload finish out of order.

    ``plan`` records every look row in the batch before those jobs reach
    ``wait_turn``. A later look blocks until each earlier planned row has
    finished its POST, including rows whose job has not registered yet.
    Register when the Sidecar job starts; finish after prompt (or on failure)
    so the next look can post without waiting for collect.
    """

    def __init__(self, unregistered_wait_sec: float = 60.0) -> None:
        self._unregistered_wait_sec = unregistered_wait_sec
        self._cv = threading.Condition()
        self._started: dict[str, set[int]] = {}
        self._done: dict[str, set[int]] = {}
        self._expected: dict[str, set[int]] = {}
        self._wait_since: dict[tuple[str, int], float] = {}

    def plan(self, source: str, indexes: list[int]) -> None:
        """Replace the batch order. Lower planned looks block POST /prompt."""
        parsed: set[int] = set()
        for raw in indexes:
            if isinstance(raw, bool):
                continue
            try:
                index = int(raw)
            except (TypeError, ValueError):
                continue
            if index >= 0:
                parsed.add(index)
        if not parsed:
            return
        with self._cv:
            self._expected[source] = parsed
            self._cv.notify_all()

    def register(self, source: str, index: int) -> None:
        with self._cv:
            self._started.setdefault(source, set()).add(index)
            done = self._done.get(source)
            if done is not None:
                done.discard(index)
            self._cv.notify_all()

    def finish(self, source: str, index: int) -> None:
        with self._cv:
            self._started.setdefault(source, set()).add(index)
            self._done.setdefault(source, set()).add(index)
            started = self._started.get(source) or set()
            done = self._done.get(source) or set()
            expected = self._expected.get(source) or set()
            finished = expected or started
            if finished and finished <= done:
                self._started.pop(source, None)
                self._done.pop(source, None)
                self._expected.pop(source, None)
            self._cv.notify_all()

    def wait_turn(self, source: str, index: int, cancel_event: Any = None) -> None:
        with self._cv:
            self._started.setdefault(source, set()).add(index)
            key = (source, index)
            self._wait_since.setdefault(key, time.monotonic())
            while True:
                if _is_cancelled(cancel_event):
                    self._wait_since.pop(key, None)
                    return
                expected = self._expected.get(source) or set()
                if expected and index in expected:
                    scope = expected
                else:
                    scope = self._started.get(source, set())
                started = self._started.get(source, set())
                done = self._done.get(source, set())
                blocking = {i for i in scope if i < index and i not in done}
                unregistered = {i for i in blocking if i not in started}
                if unregistered:
                    elapsed = time.monotonic() - self._wait_since.get(key, time.monotonic())
                    if elapsed >= self._unregistered_wait_sec:
                        live = self._expected.get(source)
                        if live is not None:
                            live.difference_update(unregistered)
                        self._cv.notify_all()
                        continue
                if not blocking:
                    self._wait_since.pop(key, None)
                    return
                self._cv.wait(timeout=0.2)


_LOOK_SUBMIT_GATE = LookSubmitGate()


def _plan_look_batch(params: dict[str, Any], coord: tuple[str, int] | None) -> None:
    if not coord:
        return
    raw = params.get("batch_look_indexes")
    if not isinstance(raw, list):
        return
    _LOOK_SUBMIT_GATE.plan(coord[0], raw)


def _look_submit_coord(params: dict[str, Any]) -> tuple[str, int] | None:
    source = str(params.get("batch_look_source_id") or "").strip()
    if not source:
        return None
    raw = params.get("batch_look_index")
    try:
        index = int(raw)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    if index < 0:
        return None
    return source, index


def apply_comfy_result(
    store_canvas_id: object,
    job_canvas_id: object,
    *,
    files: list[Any] | None = None,
    **patch: Any,
) -> dict[str, Any]:
    """C9: skip preview/files when the current store is not the Job canvas."""
    if str(store_canvas_id or "").strip() != str(job_canvas_id or "").strip():
        return {}
    out: dict[str, Any] = dict(patch)
    if files is not None:
        out["files"] = files
    return out


def plugin_files_dir(*_a: Any, **_k: Any) -> Path:
    return _platform_files_dir(PLUGIN_NAME)


def _sleep(seconds: float) -> None:
    time.sleep(seconds)


def _monotonic() -> float:
    return time.monotonic()


def _make_client(base_url: str, **kwargs: Any) -> ComfyUIClient:
    return ComfyUIClient(base_url, **kwargs)


def should_retry_comfy_error(error_code: str | None) -> bool:
    return str(error_code or "") in TRANSIENT_COMFY_CODES


def _fail(error_code: str, journal: dict[str, Any], *, message: str = "") -> dict[str, Any]:
    journal["error_code"] = error_code
    return {
        "ok": False,
        "error_code": error_code,
        "files": [],
        "journal": journal,
        "message": message or error_code,
        "last_job_id_written": False,
    }


def _is_cancelled(cancel_event: Any) -> bool:
    if cancel_event is None:
        return False
    is_set = getattr(cancel_event, "is_set", None)
    return bool(is_set()) if callable(is_set) else False


def _as_dict(raw: object) -> dict[str, Any]:
    return raw if isinstance(raw, dict) else {}


def _field_values_from_params(params: dict[str, Any]) -> dict[str, Any]:
    raw = params.get("field_values")
    if not isinstance(raw, dict):
        raw = params.get("fieldValues")
    return raw if isinstance(raw, dict) else {}


def _overflow_media_from_params(params: dict[str, Any]) -> list[dict[str, str]]:
    raw = params.get("overflow_media")
    if not isinstance(raw, list):
        raw = params.get("overflowMedia")
    if not isinstance(raw, list):
        return []
    out: list[dict[str, str]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        kind = str(item.get("kind") or "").strip().lower()
        asset_id = str(item.get("asset_id") or item.get("assetId") or "").strip()
        if kind in {"image", "video", "audio"} and asset_id:
            out.append({"kind": kind, "asset_id": asset_id})
    return out


def _run_timeout_sec(params: dict[str, Any], adapter_timeout: int) -> int:
    raw = params.get("timeout_sec")
    if raw not in (None, "") and not isinstance(raw, bool):
        try:
            n = int(str(raw).strip()) if isinstance(raw, str) else int(raw)
        except (TypeError, ValueError):
            n = 0
        if n > 0:
            return clamp_timeout_sec(n)
    return clamp_timeout_sec(adapter_timeout)


def _upload_filename(bind: dict[str, Any], local: str, job_token: str) -> str:
    orig = Path(local).name
    asset_id = str(bind.get("asset_id") or "").strip()
    prefix = asset_id or str(job_token or "").strip()[:12]
    if not prefix:
        prefix = uuid.uuid4().hex[:8]
    return f"{prefix}_{orig}"


def _media_kind(filename: str) -> str | None:
    ext = Path(filename).suffix.lower()
    if ext in VIDEO_EXTS:
        return "video"
    if ext in AUDIO_EXTS:
        return "audio"
    if ext in IMAGE_EXTS:
        return "image"
    return None


def _mime_for(filename: str, kind: str) -> str:
    ext = Path(filename).suffix.lower()
    return {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
        ".gif": "image/gif",
        ".bmp": "image/bmp",
        ".mp4": "video/mp4",
        ".webm": "video/webm",
        ".mov": "video/quicktime",
        ".mkv": "video/x-matroska",
        ".mp3": "audio/mpeg",
        ".wav": "audio/wav",
        ".flac": "audio/flac",
        ".ogg": "audio/ogg",
        ".m4a": "audio/mp4",
        ".aac": "audio/aac",
        ".wma": "audio/x-ms-wma",
    }.get(
        ext,
        "video/mp4" if kind == "video" else "audio/mpeg" if kind == "audio" else "image/png",
    )


def _is_complete(data: bytes, kind: str) -> bool:
    if not data or len(data) < 8:
        return False
    if kind == "image":
        return (
            data[:8] == b"\x89PNG\r\n\x1a\n"
            or data[:2] == b"\xff\xd8"
            or data[:4] == b"RIFF"
            or data[:6] in {b"GIF87a", b"GIF89a"}
            or data[:2] == b"BM"
        )
    if kind == "video":
        return b"ftyp" in data[:32] or data[:4] == b"\x1aE\xdf\xa3"
    if kind == "audio":
        return (
            len(data) > 32
            or data[:3] == b"ID3"
            or data[:4] == b"fLaC"
            or data[:4] == b"OggS"
            or data[:4] == b"RIFF"
        )
    return len(data) > 32


def _history_entry(hist: object, prompt_id: str) -> dict[str, Any] | None:
    if not isinstance(hist, dict):
        return None
    entry = hist.get(prompt_id)
    if isinstance(entry, dict):
        return entry
    # Some Comfy builds return the entry body unwrapped from /history/{id}.
    if "outputs" in hist or "status" in hist:
        return hist
    return None


def _output_filename(item: object) -> str:
    if isinstance(item, str):
        return item.strip()
    if isinstance(item, dict):
        return str(
            item.get("filename") or item.get("name") or item.get("file") or ""
        ).strip()
    return ""


def _history_media_groups(node_out: dict[str, Any]) -> list[dict[str, Any]]:
    groups = [node_out]
    ui = node_out.get("ui")
    if isinstance(ui, dict):
        groups.append(ui)
    return groups


def _history_outputs(hist: object, prompt_id: str) -> list[dict[str, str]]:
    entry = _history_entry(hist, prompt_id)
    if entry is None:
        return []
    outputs = entry.get("outputs")
    if not isinstance(outputs, dict):
        return []
    found: list[dict[str, str]] = []
    seen: set[tuple[str, str, str]] = set()
    for node_out in outputs.values():
        if not isinstance(node_out, dict):
            continue
        for group in _history_media_groups(node_out):
            for key in HISTORY_MEDIA_KEYS:
                items = group.get(key)
                if not isinstance(items, list):
                    continue
                for item in items:
                    name = _output_filename(item)
                    if not name:
                        continue
                    kind = _media_kind(name)
                    if kind is None and key in {"audio", "audios"}:
                        kind = "audio"
                    if kind is None and key in {"videos", "video", "gifs", "animated"}:
                        kind = "video"
                    if kind is None:
                        continue
                    meta = item if isinstance(item, dict) else {}
                    row = {
                        "filename": name,
                        "subfolder": str(meta.get("subfolder") or ""),
                        "folder_type": str(meta.get("type") or "output"),
                        "media_kind": kind,
                    }
                    ident = (row["filename"], row["subfolder"], row["folder_type"])
                    if ident in seen:
                        continue
                    seen.add(ident)
                    found.append(row)
    return found


def _status_success_text(text: str) -> bool:
    return text.strip().lower() in {"success", "complete", "completed", "ok"}


def _history_messages_succeeded(status: dict[str, Any]) -> bool:
    messages = status.get("messages")
    if not isinstance(messages, list):
        return False
    for msg in messages:
        kind = ""
        if isinstance(msg, (list, tuple)) and msg:
            kind = str(msg[0] or "")
        elif isinstance(msg, dict):
            kind = str(msg.get("type") or msg.get("0") or "")
        if kind.lower() == "execution_success":
            return True
    return False


def _history_completed(entry: dict[str, Any] | None) -> bool:
    if not isinstance(entry, dict):
        return False
    status = entry.get("status")
    if isinstance(status, str):
        return _status_success_text(status)
    if not isinstance(status, dict):
        return False
    if status.get("completed") is True:
        return True
    text = str(status.get("status_str") or status.get("status") or "")
    if _status_success_text(text):
        return True
    return _history_messages_succeeded(status)


def _ready_to_collect(
    entry: dict[str, Any] | None,
    prompt_id: str,
    client: ComfyUIClient,
) -> bool:
    """Collect only after the graph is done — not on the first SaveImage flash.

    Official Comfy sets ``status.completed``. Some builds omit it and only
    leave outputs after the prompt drops out of /queue.
    """
    if _history_completed(entry):
        return True
    return _read_queue_state(client, prompt_id) == "absent"


def _history_failed(hist: object, prompt_id: str) -> bool:
    entry = _history_entry(hist, prompt_id)
    if entry is None:
        return False
    status = entry.get("status")
    if isinstance(status, str):
        text = status.strip().lower()
        return "error" in text or text == "failed"
    if not isinstance(status, dict):
        return False
    text = str(status.get("status_str") or status.get("status") or "").lower()
    if "error" in text or text == "failed":
        return True
    return bool(status.get("exception") or entry.get("exception"))


def _items_have_prompt(items: object, prompt_id: str) -> bool:
    if not isinstance(items, list):
        return False
    for item in items:
        if isinstance(item, (list, tuple)) and len(item) > 1 and str(item[1]) == prompt_id:
            return True
        if isinstance(item, dict) and str(item.get("prompt_id") or "") == prompt_id:
            return True
        if str(item) == prompt_id:
            return True
    return False


def _should_arm_exec_clock(qstate: str, *, has_outputs: bool = False) -> bool:
    """Exec clock starts when Comfy is running this prompt or already emitting outputs.

    A history shell while still pending must not start the budget — that re-bills
    queue wait as execution and hits /interrupt at 20 minutes.
    """
    return qstate == "running" or has_outputs


def _prompt_queue_state(payload: object, prompt_id: str) -> str:
    if not isinstance(payload, dict):
        return "unknown"
    running = payload.get("queue_running") or payload.get("Running") or []
    pending = payload.get("queue_pending") or payload.get("Pending") or []
    if _items_have_prompt(running, prompt_id):
        return "running"
    if _items_have_prompt(pending, prompt_id):
        return "pending"
    return "absent"


def _queue_share_key(client: ComfyUIClient) -> str:
    return str(getattr(client, "base_url", "") or id(client))


def _shared_queue_payload(client: ComfyUIClient) -> tuple[str, Any]:
    """One /queue fetch for all look pollers that hit at the same moment.

    Comfy's /queue dumps every pending workflow. 11 jobs each calling it
    every 2s is a host+Comfy CPU spike. Coalesce overlapping reads only;
    the next poll after the in-flight fetch finishes still goes to Comfy.
    """
    key = _queue_share_key(client)
    with _QUEUE_SHARE_LOCK:
        slot = _QUEUE_SHARE.get(key)
        if slot is None:
            ev = threading.Event()
            box: list[tuple[str, Any]] = []
            _QUEUE_SHARE[key] = (ev, box)
            owner = True
        else:
            ev, box = slot
            owner = False
    if owner:
        try:
            payload = client.queue()
            box.append(("ok", payload))
        except ComfyUnreachable:
            box.append(("connect_fail", None))
        except Exception:
            box.append(("unknown", None))
        finally:
            with _QUEUE_SHARE_LOCK:
                _QUEUE_SHARE.pop(key, None)
            ev.set()
    else:
        ev.wait(timeout=60)
    if not box:
        return ("unknown", None)
    return box[0]


def _read_queue_state(client: ComfyUIClient, prompt_id: str) -> str:
    kind, payload = _shared_queue_payload(client)
    if kind != "ok":
        return kind
    return _prompt_queue_state(payload, prompt_id)


def _remote_stop(
    client: ComfyUIClient,
    prompt_id: str,
    journal: dict[str, Any],
    *,
    error_code: str,
) -> dict[str, Any]:
    journal["cancel_interrupt_attempted"] = False
    journal["cancel_interrupt_ok"] = False
    journal["queue_delete_attempted"] = False
    # Budget / observe timeout = stop waiting. Killing the Comfy prompt here
    # aborts a 20min+ MiniMax look that is still in queue or mid-sampler.
    if error_code != "cancelled":
        journal["comfy_left_running"] = True
        return _fail(error_code, journal)
    try:
        payload = client.queue()
    except Exception:
        journal["queue_lookup_failed"] = True
        return _fail(error_code, journal)
    state = _prompt_queue_state(payload, prompt_id)
    if state == "pending":
        journal["queue_delete_attempted"] = True
        try:
            client.queue_delete(prompt_id)
        except Exception:
            pass
    elif state == "running":
        journal["cancel_interrupt_attempted"] = True
        try:
            client.interrupt(prompt_id)
            journal["cancel_interrupt_ok"] = True
        except Exception:
            journal["cancel_interrupt_ok"] = False
    return _fail(error_code, journal)


def _resolve_asset(asset_id: str) -> Path:
    from asset_link import resolve_fs_asset_path

    text = str(asset_id or "").strip()
    if not text:
        raise AssetMissing("asset_missing: empty")
    try:
        aid = int(text)
    except ValueError as exc:
        raise AssetMissing(f"asset_missing: {text}") from exc
    row = get_asset(aid)
    if row is None:
        raise AssetMissing(f"asset_missing: {text}")
    dest = resolve_fs_asset_path(row)
    if dest is None or not dest.is_file():
        raise AssetMissing(f"asset_missing: {text}")
    return dest


def _registry_spec_base(spec: dict[str, Any]) -> str:
    gen = spec.get("generate")
    if not isinstance(gen, dict):
        return ""
    return str(gen.get("base_url") or "").strip()


def _adapt_input(params: dict[str, Any]) -> tuple[Any, str, str]:
    """Return (CompilerInput, spec_base_url, node_type). Never get_spec('comfyui')."""
    type_id = str(params.get("type") or "").strip()
    market = str(params.get("market_app_id") or params.get("marketAppId") or "").strip()
    draft = str(params.get("draft_id") or params.get("draftId") or "").strip()
    catalog_id = market or draft
    if type_id == "comfyui" or catalog_id:
        if not catalog_id:
            raise ValueError("comfyui 缺少 Catalog 指针")
        row = get_rh_app(catalog_id)
        if row is None:
            raise ValueError("Catalog 行不存在")
        rel = str(row.get("workflow_relpath") or "").strip()
        workflow = load_catalog_workflow(rel)
        extra_mappings_source = params.get("nodeInfoList")
        return adapt(catalog_row=row, catalog_workflow=workflow, extra_mappings_source=extra_mappings_source), "", type_id or "comfyui"
    if not type_id:
        raise ValueError("缺少 type 或 market_app_id")
    spec = get_spec(type_id)
    if spec is None:
        raise ValueError(f"找不到 spec: {type_id}")
    return adapt(registry_spec=spec), _registry_spec_base(spec), type_id


def _wait_and_collect(
    client: ComfyUIClient,
    prompt_id: str,
    journal: dict[str, Any],
    *,
    timeout_sec: int,
    started: float,
    cancel_event: Any,
    progress: Callable[[int, str], None],
) -> dict[str, Any]:
    unknown_streak = 0
    connect_fails = 0
    empty_output_streak = 0
    view_miss = 0
    exec_started: float | None = None
    last_progress: tuple[int, str] | None = None

    def _emit_progress(pct: int, msg: str) -> None:
        nonlocal last_progress
        tick = (int(pct), str(msg))
        if last_progress == tick:
            return
        last_progress = tick
        progress(pct, msg)

    while True:
        now = _monotonic()
        if exec_started is None and now - started >= float(QUEUE_WAIT_MAX_SEC):
            journal["queue_wait_sec"] = now - started
            return _fail("timeout", journal)
        if exec_started is not None and now >= exec_started + float(timeout_sec):
            # MiniMax looks routinely exceed the 1200s node budget. Keep
            # polling; never /interrupt just because the Sidecar clock ran out.
            journal["exec_over_budget"] = True
        if _is_cancelled(cancel_event):
            return _remote_stop(client, prompt_id, journal, error_code="cancelled")
        try:
            if exec_started is None:
                _emit_progress(35, "排队")
            else:
                elapsed = now - exec_started
                _emit_progress(
                    min(90, 40 + int(elapsed / max(timeout_sec, 1) * 50)),
                    "生成中",
                )
        except Exception as exc:
            if type(exc).__name__ == "ExtensionJobCancelled" or _is_cancelled(cancel_event):
                return _remote_stop(client, prompt_id, journal, error_code="cancelled")
            raise
        try:
            hist = client.history(prompt_id)
        except ComfyUnreachable:
            connect_fails += 1
            _CIRCUIT.record_job_unreachable()
            if connect_fails >= CONNECT_FAIL_LIMIT:
                journal["poll_failures"] = connect_fails
                return _fail("comfy_unreachable", journal)
            _sleep(POLL_INTERVAL_SEC)
            continue
        connect_fails = 0
        journal["last_comfy_ok_at"] = _monotonic()
        if _history_failed(hist, prompt_id):
            return _fail("comfy_failed", journal)
        outputs = _history_outputs(hist, prompt_id)
        entry = _history_entry(hist, prompt_id)
        if outputs:
            # Partial history (early SaveImage / Preview) is not done — /free or
            # interrupt here would kill the still-running tail of the graph.
            if not _ready_to_collect(entry, prompt_id, client):
                unknown_streak = 0
                empty_output_streak = 0
                _sleep(POLL_INTERVAL_SEC)
                continue
            collected = _collect(client, outputs, journal)
            if collected.get("ok"):
                return collected
            view_miss += 1
            journal["view_miss_polls"] = view_miss
            if view_miss > VIEW_RETRY and _history_completed(entry):
                return collected
            _sleep(POLL_INTERVAL_SEC)
            continue
        qstate = _read_queue_state(client, prompt_id)
        if exec_started is None and _should_arm_exec_clock(
            qstate, has_outputs=bool(outputs)
        ):
            exec_started = now
            journal["exec_started_at"] = exec_started
            journal["queue_wait_sec"] = exec_started - started
        if qstate == "connect_fail":
            connect_fails += 1
            _CIRCUIT.record_job_unreachable()
            if connect_fails >= CONNECT_FAIL_LIMIT:
                journal["poll_failures"] = connect_fails
                return _fail("comfy_unreachable", journal)
            _sleep(POLL_INTERVAL_SEC)
            continue
        if qstate in {"pending", "running"}:
            unknown_streak = 0
            empty_output_streak = 0
            _emit_progress(35, "排队" if qstate == "pending" else "生成中")
            _sleep(POLL_INTERVAL_SEC)
            continue
        if qstate == "unknown":
            unknown_streak += 1
            journal["history_lost_confirm_polls"] = unknown_streak
            if unknown_streak > QUEUE_UNKNOWN_EXTRA:
                return _fail("comfy_history_lost", journal)
            _sleep(POLL_INTERVAL_SEC)
            continue
        # Queue already gone: history may still be flushing (MiniMax / video).
        empty_output_streak += 1
        journal["empty_output_polls"] = empty_output_streak
        journal["history_lost_confirm_polls"] = empty_output_streak
        flush_limit = (
            EMPTY_OUTPUT_RETRIES if entry is not None else HISTORY_FLUSH_RETRIES
        )
        if empty_output_streak > flush_limit:
            return _fail(
                "comfy_no_output" if entry is not None else "comfy_history_lost",
                journal,
            )
        _sleep(POLL_INTERVAL_SEC)
        continue


def _collect(
    client: ComfyUIClient,
    outputs: list[dict[str, str]],
    journal: dict[str, Any],
) -> dict[str, Any]:
    from library_paths import resolve_generate_dir

    files_root = resolve_generate_dir(journal.get("canvas_id"))
    files_root.mkdir(parents=True, exist_ok=True)
    stored: list[dict[str, Any]] = []
    kinds: list[str] = []
    for item in outputs[:32]:
        name = item["filename"]
        kind = item["media_kind"]
        raw = b""
        for attempt in range(VIEW_RETRY):
            try:
                raw = client.view(
                    name,
                    folder_type=item.get("folder_type") or "output",
                    subfolder=item.get("subfolder") or "",
                )
            except Exception:
                raw = b""
            if _is_complete(raw, kind):
                break
            if attempt + 1 < VIEW_RETRY:
                _sleep(0.35)
        if not _is_complete(raw, kind):
            continue
        dest_name = f"comfy_{uuid.uuid4().hex[:10]}_{Path(name).name}"
        dest = files_root / dest_name
        dest.write_bytes(raw)
        stored.append(
            {
                "filename": dest_name,
                "source_name": Path(name).name,
                "abs_path": dest,
                "rel": str(dest),
                "media_kind": kind,
                "size": dest.stat().st_size,
            }
        )
        if kind not in kinds:
            kinds.append(kind)
    journal["discovered_kinds"] = kinds
    if not stored:
        return _fail("comfy_no_output", journal)
    return {"ok": True, "stored": stored, "journal": journal}


def _persist(
    stored: list[dict[str, Any]],
    params: dict[str, Any],
    journal: dict[str, Any],
    *,
    node_type: str,
    prompt_id: str,
    field_values: dict[str, Any],
) -> list[dict[str, Any]]:
    files: list[dict[str, Any]] = []
    prompt_text = str(field_values.get("prompt") or "")
    job_id = str(params.get("job_id") or journal.get("job_id") or "")
    out_ids: list[int] = []
    for item in stored:
        kind = str(item["media_kind"])
        meta = _build_asset_generation(
            params,
            node_type=node_type,
            prompt=prompt_text,
            params_snap={
                "provider": "comfyui",
                "prompt_id": prompt_id,
                "job_id": job_id,
                "spec_revision": journal.get("spec_revision") or journal.get("workflow_file_hash"),
            },
            tags=["ai_generated", kind, "comfyui"],
            media_kind=kind,
        )
        gen = meta.get("generation")
        if isinstance(gen, dict):
            gen["backend"] = "comfyui"
        dest_path = Path(item.get("abs_path") or item.get("rel") or item["filename"])
        source_name = str(item.get("source_name") or item.get("filename") or dest_path.name)
        dest_path, dest_name, title = apply_look_output_name(dest_path, source_name, meta)
        try:
            dest_abs = str(dest_path.resolve())
        except OSError:
            dest_abs = str(dest_path)
        mime = _mime_for(dest_name, kind)
        aid = insert_asset(
            filename=dest_name,
            file_path=dest_abs,
            origin_path=dest_abs,
            storage_mode="owned",
            media_kind=kind,
            source="ai_generated",
            mime_type=mime,
            file_size=dest_path.stat().st_size if dest_path.is_file() else item.get("size"),
            title=title or "",
            ai_metadata=meta,
        )
        out_ids.append(aid)
        files.append(
            {
                "asset_id": aid,
                "media_kind": kind,
                "path": dest_abs,
                "file_path": dest_abs,
                "mime": mime,
            }
        )
    history_id = journal.get("history_task_id") or params.get("history_task_id")
    try:
        hid = int(history_id) if history_id not in (None, "") else None
    except (TypeError, ValueError):
        hid = None
    fields = {
        "module": "comfy_generate",
        "status": "done",
        "provider": "comfyui",
        "external_task_id": prompt_id,
        "local_job_id": job_id,
        "canvas_id": str(params.get("canvas_id") or ""),
        "canvas_node_id": str(params.get("canvas_node_id") or ""),
        "output_asset_ids": out_ids,
        "prompt_used": prompt_text,
        "params_json": {
            "type": node_type,
            "field_values": field_values,
            "compiled_graph_hash": journal.get("compiled_graph_hash"),
        },
    }
    if hid is not None:
        update_task(hid, **fields)
    else:
        insert_task(**fields)
    patched, patch_err = _write_generation_result_to_canvas(params, files)
    journal["canvas_patched"] = patched
    if patch_err:
        journal["canvas_patch_error"] = patch_err
    return files


def _write_generation_result_to_canvas(
    params: dict[str, Any],
    files: list[dict[str, Any]],
) -> tuple[bool, str]:
    """Same write as recall: stamp resultUrl onto the originating generate node."""
    if not files:
        return False, ""
    first = files[0]
    cid = params.get("canvas_id")
    nid = str(params.get("canvas_node_id") or "").strip()
    url = str(first.get("path") or first.get("file_path") or "").strip()
    if cid in (None, "") or not nid or not url:
        return False, ""
    aid = first.get("asset_id")
    try:
        asset_id = int(aid) if aid is not None else None
    except (TypeError, ValueError):
        asset_id = None
    try:
        from canvas_ops import apply_generation_result_to_node

        apply_generation_result_to_node(
            cid,
            nid,
            result_url=url,
            result_media_kind=str(first.get("media_kind") or "") or None,
            result_asset_id=asset_id,
        )
        return True, ""
    except Exception as exc:
        err = f"{type(exc).__name__}: {exc}"
        _log.exception("comfy canvas writeback failed canvas_id=%s node=%s", cid, nid)
        return False, err


def recall_comfy_by_prompt_id(
    prompt_id: str,
    params: dict[str, Any],
    progress: Callable[[int, str], None],
) -> dict[str, Any]:
    """Re-collect ComfyUI history by prompt_id after a local sync miss."""
    pid = str(prompt_id or "").strip()
    if not pid:
        return {"ok": False, "status": "failed", "message": "prompt_id 必填"}
    journal: dict[str, Any] = {
        "trigger": "recall",
        "run_phase": "recall",
        "prompt_id": pid,
        "canvas_id": str(params.get("canvas_id") or ""),
        "canvas_node_id": str(params.get("canvas_node_id") or ""),
    }
    settings = load_plugin_settings()
    settings_base = str(params.get("comfy_base_url") or settings.get("comfy_base_url") or "")
    spec_base = ""
    type_id = str(params.get("type") or params.get("node_type") or "").strip()
    if type_id and type_id != "comfyui":
        spec = get_spec(type_id)
        if spec:
            spec_base = _registry_spec_base(spec)
    base_url, _src = resolve_comfy_base_url(spec_base=spec_base, settings_base=settings_base)
    if not egress_allows(base_url):
        return {"ok": False, "status": "failed", "message": "ComfyUI 地址不允许", "journal": journal}
    try:
        client = _make_client(base_url)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "status": "failed", "message": str(exc), "journal": journal}

    progress(30, "查询 ComfyUI 历史…")
    try:
        hist = client.history(pid)
    except ComfyUnreachable as exc:
        return {"ok": False, "status": "failed", "message": str(exc), "journal": journal}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "status": "failed", "message": str(exc), "journal": journal}

    if _history_failed(hist, pid):
        return {"ok": False, "status": "failed", "message": "ComfyUI 任务失败", "journal": journal}

    outputs = _history_outputs(hist, pid)
    entry = _history_entry(hist, pid)
    if not outputs and entry is None:
        qstate = _read_queue_state(client, pid)
        if qstate in {"pending", "running"}:
            progress(100, "仍在执行")
            return {
                "ok": True,
                "status": "running",
                "message": "远端仍在执行，请稍后召回",
                "journal": journal,
            }
        return {"ok": False, "status": "failed", "message": "ComfyUI 历史中无此任务", "journal": journal}

    progress(60, "下载 ComfyUI 结果…")
    collected = _collect(client, outputs, journal)
    if not collected.get("ok"):
        return {
            "ok": False,
            "status": "failed",
            "message": collected.get("message") or collected.get("error_code") or "无输出",
            "journal": journal,
        }
    field_values = _field_values_from_params(params)
    node_type = str(params.get("node_type") or params.get("type") or "comfyui")
    files = _persist(
        collected["stored"],
        params,
        journal,
        node_type=node_type,
        prompt_id=pid,
        field_values=field_values,
    )
    first = files[0] if files else {}
    progress(100, "完成")
    return {
        "ok": True,
        "status": "success",
        "output_asset_ids": [f.get("asset_id") for f in files if f.get("asset_id")],
        "result_url": first.get("path") or first.get("file_path"),
        "result_media_kind": first.get("media_kind"),
        "files": files,
        "journal": journal,
        "message": "done",
    }


def _discard_prompt(client: ComfyUIClient, prompt_id: str) -> None:
    """Drop a failed attempt only. Do not /free — that races the next look."""
    try:
        if prompt_id:
            client.interrupt(prompt_id)
    except Exception:
        pass
    try:
        if prompt_id:
            client.queue_delete(prompt_id)
    except Exception:
        pass


def _submit_and_wait(
    client: ComfyUIClient,
    workflow: dict[str, Any],
    journal: dict[str, Any],
    *,
    canvas_id: str,
    canvas_node_id: str,
    params: dict[str, Any],
    field_values: dict[str, Any],
    budget_sec: int,
    cancel_event: Any,
    progress: Callable[[int, str], None],
) -> dict[str, Any]:
    last: dict[str, Any] | None = None
    prompt_id = ""
    started = _monotonic()
    coord = _look_submit_coord(params)
    if coord:
        _LOOK_SUBMIT_GATE.wait_turn(coord[0], coord[1], cancel_event)
        journal["look_submit_index"] = coord[1]
    for attempt in range(1 + COMFY_TRANSIENT_RETRIES):
        journal["comfy_attempt"] = attempt + 1
        if attempt:
            journal["comfy_retries"] = attempt
            progress(18, f"ComfyUI 失败，自动重试 {attempt}/{COMFY_TRANSIENT_RETRIES}")
            _discard_prompt(client, prompt_id)
            _sleep(POLL_INTERVAL_SEC)
        if not _CIRCUIT.allow_submit():
            return _fail("comfy_unreachable", journal)
        try:
            progress(
                20,
                "已提交" if attempt == 0 else f"已重试提交 {attempt}/{COMFY_TRANSIENT_RETRIES}",
            )
            with _SUBMIT_LOCK:
                # Do not POST /free here. Comfy treats free_memory as
                # unload_all_models() + execution cache reset, so a sequential
                # MiniMax look would reload ~45GB and re-init for ~4 minutes.
                posted = client.prompt(workflow)
        except ComfyUnreachable as exc:
            _CIRCUIT.record_job_unreachable()
            last = _fail("comfy_unreachable", journal, message=str(exc))
            if attempt >= COMFY_TRANSIENT_RETRIES:
                return last
            continue
        except Exception as exc:
            last = _fail("comfy_prompt_rejected", journal, message=str(exc))
            if attempt >= COMFY_TRANSIENT_RETRIES:
                return last
            continue
        prompt_id = ""
        if isinstance(posted, dict):
            prompt_id = str(posted.get("prompt_id") or posted.get("promptId") or "")
        if not prompt_id:
            last = _fail("comfy_prompt_rejected", journal, message="缺少 prompt_id")
            if attempt >= COMFY_TRANSIENT_RETRIES:
                return last
            continue
        journal["prompt_id"] = prompt_id
        journal["authoring_http"] = False
        _PROMPT_IDS[(canvas_id, canvas_node_id)] = prompt_id
        if coord:
            _LOOK_SUBMIT_GATE.finish(coord[0], coord[1])
            coord = None
        try:
            hid_raw = params.get("history_task_id")
            hid = int(hid_raw) if hid_raw not in (None, "") else None
        except (TypeError, ValueError):
            hid = None
        running_fields = {
            "status": "running",
            "provider": "comfyui",
            "external_task_id": prompt_id,
            "canvas_id": canvas_id,
            "canvas_node_id": canvas_node_id,
            "prompt_used": str(field_values.get("prompt") or ""),
        }
        if hid is not None:
            update_task(hid, module="comfy_generate", **running_fields)
            journal["history_task_id"] = hid
        else:
            existing = journal.get("history_task_id")
            if existing not in (None, ""):
                try:
                    update_task(int(existing), module="comfy_generate", **running_fields)
                    journal["history_task_id"] = int(existing)
                except (TypeError, ValueError):
                    journal["history_task_id"] = insert_task(
                        module="comfy_generate",
                        **running_fields,
                    )
            else:
                journal["history_task_id"] = insert_task(
                    module="comfy_generate",
                    **running_fields,
                )
        if cancel_event is not None:
            _CANCEL_EVENTS[(canvas_id, canvas_node_id)] = cancel_event

        journal["run_phase"] = "queued"
        waited = _wait_and_collect(
            client,
            prompt_id,
            journal,
            timeout_sec=budget_sec,
            started=started,
            cancel_event=cancel_event,
            progress=progress,
        )
        if waited.get("ok"):
            waited["prompt_id"] = prompt_id
            waited["started"] = started
            return waited
        last = waited
        code = str(waited.get("error_code") or "")
        if (
            code in {"cancelled", "timeout"}
            or not should_retry_comfy_error(code)
            or attempt >= COMFY_TRANSIENT_RETRIES
        ):
            return waited
    return last or _fail("comfy_failed", journal)


def run_comfy_generate(
    params: dict[str, Any],
    progress: Callable[[int, str], None],
    cancel_event: Any,
) -> dict[str, Any]:
    journal: dict[str, Any] = {
        "trigger": "ui",
        "run_phase": "validating",
        "last_job_id_written": False,
    }
    canvas_id = str(params.get("canvas_id") or "").strip()
    canvas_node_id = str(params.get("canvas_node_id") or "").strip()
    field_values = _field_values_from_params(params)
    journal["canvas_id"] = canvas_id
    journal["canvas_node_id"] = canvas_node_id
    if not canvas_id or not canvas_node_id:
        return _fail("spec_invalid", journal, message="缺少 canvas_id / canvas_node_id")
    if params.get("workflow") not in (None, "", {}):
        return _fail("spec_invalid", journal, message="payload 禁止携带 workflow")

    decision = admit(_INFLIGHT, canvas_id, canvas_node_id)
    if isinstance(decision, AdmitRejected):
        journal["admission"] = "single_flight"
        return _fail("single_flight", journal)
    token = decision.job_token
    journal["admission"] = "accepted"
    journal["job_token"] = token
    coord = _look_submit_coord(params)
    if coord:
        _plan_look_batch(params, coord)
        _LOOK_SUBMIT_GATE.register(coord[0], coord[1])
        journal["look_submit_index"] = coord[1]
    try:
        progress(5, "校验")
        try:
            inp, spec_base, node_type = _adapt_input(params)
        except (ValueError, OSError) as exc:
            return _fail("spec_invalid", journal, message=str(exc))
        journal["node_type"] = node_type
        budget_sec = _run_timeout_sec(params, inp.timeout_sec)
        journal["timeout_sec"] = budget_sec
        journal["spec_revision"] = inp.revision
        if inp.source in {"catalog", "draft"}:
            journal["market_app_id"] = str(
                params.get("market_app_id") or params.get("draft_id") or ""
            )

        settings = load_plugin_settings()
        settings_base = str(
            params.get("comfy_base_url") or settings.get("comfy_base_url") or ""
        )
        base_url, endpoint_source = resolve_comfy_base_url(
            spec_base=spec_base, settings_base=settings_base
        )
        journal["endpoint_source"] = endpoint_source
        journal["base_origin"] = urlparse(base_url).netloc
        if not egress_allows(base_url):
            return _fail("comfy_url_forbidden", journal)

        if not _CIRCUIT.allow_submit():
            journal["admission"] = "circuit_open"
            return _fail("comfy_unreachable", journal)

        journal["run_phase"] = "compile"
        try:
            compiled = compile_graph(
                inp,
                field_values,
                resolve_asset=_resolve_asset,
                overflow_media=_overflow_media_from_params(params),
            )
        except MappingMiss as exc:
            return _fail("mapping_miss", journal, message=str(exc))
        except AssetMissing as exc:
            return _fail("asset_missing", journal, message=str(exc))

        journal["compiled_graph_hash"] = compiled.compiled_graph_hash
        journal["workflow_file_hash"] = compiled.workflow_file_hash
        if compiled.pruned_node_ids:
            journal["pruned_media_nodes"] = list(compiled.pruned_node_ids)
        if compiled.expanded_node_ids:
            journal["expanded_media_nodes"] = list(compiled.expanded_node_ids)
        if compiled.diagnostics:
            journal["compile_diagnostics"] = list(compiled.diagnostics)
        journal["handoff"] = derive_handoff(
            diagnostics=compiled.diagnostics,
            circuit_state=_CIRCUIT.state,
            endpoint_source=endpoint_source,
            compiler_ok=True,
        )

        journal["run_phase"] = "bind"
        try:
            client = _make_client(base_url)
        except ComfyUrlForbidden:
            return _fail("comfy_url_forbidden", journal)
        except ComfyUnreachable as exc:
            _CIRCUIT.record_job_unreachable()
            return _fail("comfy_unreachable", journal, message=str(exc))

        journal["run_phase"] = "uploading"
        workflow = compiled.workflow
        for bind in compiled.image_binds:
            local = str(bind.get("local_path") or "")
            if not local:
                continue
            try:
                upload_name = _upload_filename(bind, local, token)
                raw, upload_name, _mime = bytes_for_model_image(
                    Path(local),
                    filename=upload_name,
                    mime="image/png",
                )
                uploaded = client.upload_image(
                    local, filename=upload_name, payload=raw
                )
            except ComfyUnreachable as exc:
                _CIRCUIT.record_job_unreachable()
                return _fail("comfy_unreachable", journal, message=str(exc))
            except Exception as exc:
                return _fail("comfy_upload_failed", journal, message=str(exc))
            up_name = upload_name
            if isinstance(uploaded, dict):
                echoed = str(uploaded.get("name") or uploaded.get("filename") or "").strip()
                if echoed:
                    up_name = echoed
            if up_name:
                path = str(bind.get("path") or "")
                parts = path.split(".inputs.")
                if len(parts) == 2:
                    node = workflow.get(parts[0])
                    if isinstance(node, dict):
                        inputs = node.get("inputs")
                        if isinstance(inputs, dict):
                            inputs[parts[1]] = up_name

        journal["run_phase"] = "prompt_submitted"
        waited = _submit_and_wait(
            client,
            workflow if isinstance(workflow, dict) else {},
            journal,
            canvas_id=canvas_id,
            canvas_node_id=canvas_node_id,
            params=params,
            field_values=field_values,
            budget_sec=budget_sec,
            cancel_event=cancel_event,
            progress=progress,
        )
        if not waited.get("ok"):
            return waited
        prompt_id = str(waited.get("prompt_id") or journal.get("prompt_id") or "")
        started = float(waited.get("started") or _monotonic())

        journal["run_phase"] = "inserting"
        files = _persist(
            waited["stored"],
            params,
            journal,
            node_type=node_type,
            prompt_id=prompt_id,
            field_values=field_values,
        )
        journal["elapsed_sec"] = _monotonic() - started
        _CIRCUIT.record_job_success()
        journal["circuit_state"] = _CIRCUIT.state
        journal["run_phase"] = "completed"
        progress(100, "完成")
        first = files[0] if files else {}
        return {
            "ok": True,
            "files": files,
            "journal": journal,
            "error_code": None,
            "output_asset_ids": [f.get("asset_id") for f in files if f.get("asset_id")],
            "result_url": first.get("path") or first.get("file_path"),
            "result_media_kind": first.get("media_kind"),
        }
    finally:
        if coord:
            _LOOK_SUBMIT_GATE.finish(coord[0], coord[1])
        _PROMPT_IDS.pop((canvas_id, canvas_node_id), None)
        _CANCEL_EVENTS.pop((canvas_id, canvas_node_id), None)
        release(_INFLIGHT, canvas_id, canvas_node_id, token)


def run_comfy_cancel(
    params: dict[str, Any],
    progress: Callable[[int, str], None] | None = None,
    cancel_event: Any = None,
) -> dict[str, Any]:
    journal: dict[str, Any] = {"run_phase": "cancel"}
    prompt_id = str(params.get("prompt_id") or "").strip()
    cid = str(params.get("canvas_id") or "").strip()
    nid = str(params.get("canvas_node_id") or "").strip()
    if not prompt_id and cid and nid:
        prompt_id = str(_PROMPT_IDS.get((cid, nid)) or "").strip()
    # Signal the in-flight comfy_generate Job's cancel_event so its
    # _wait_and_collect polling loop exits immediately — not just the
    # HTTP /interrupt that may take seconds to reach ComfyUI.
    gen_ev = _CANCEL_EVENTS.get((cid, nid)) if cid and nid else None
    if gen_ev is not None:
        try:
            gen_ev.set()
            journal["generate_cancel_event_set"] = True
        except Exception:
            journal["generate_cancel_event_set"] = False
    if progress:
        progress(40, "取消")
    if not prompt_id:
        if progress:
            progress(100, "已取消")
        return {"ok": True, "error_code": "cancelled", "journal": journal}
    settings = load_plugin_settings()
    settings_base = str(params.get("comfy_base_url") or settings.get("comfy_base_url") or "")
    base_url, _src = resolve_comfy_base_url(spec_base="", settings_base=settings_base)
    try:
        client = _make_client(base_url)
    except (ComfyUrlForbidden, ComfyUnreachable):
        journal["queue_lookup_failed"] = True
        return _fail("cancelled", journal)
    out = _remote_stop(client, prompt_id, journal, error_code="cancelled")
    if progress:
        progress(100, "已取消")
    return out


def run_comfy_object_info(
    params: dict[str, Any],
    progress: Callable[[int, str], None] | None = None,
) -> dict[str, Any]:
    raw_opts = params.get("fallback_options") or params.get("options") or []
    fallback = [str(x) for x in raw_opts] if isinstance(raw_opts, list) else []
    if progress:
        progress(10, "object_info")
    settings = load_plugin_settings()
    spec_base = str(params.get("base_url") or "")
    settings_base = str(params.get("comfy_base_url") or settings.get("comfy_base_url") or "")
    base_url, _src = resolve_comfy_base_url(spec_base=spec_base, settings_base=settings_base)
    try:
        client = _make_client(base_url)
        info = client.object_info()
    except Exception:
        if progress:
            progress(100, "回退")
        return {"ok": False, "object_info": None, "options": fallback}
    if progress:
        progress(100, "完成")
    return {"ok": True, "object_info": info, "options": fallback}
