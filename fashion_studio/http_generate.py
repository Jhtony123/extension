"""HTTP JSON generate engine for custom_node backend=http_json."""
from __future__ import annotations

import base64
import ipaddress
import json
import re
import time
import uuid
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

import httpx

TOKEN_RE = re.compile(r"\{\{\s*([a-zA-Z0-9_.]+)\s*\}\}")


class RemoteTaskError(ValueError):
    """Poll failed after the remote task id was known."""

    def __init__(self, message: str, task_id: str = "") -> None:
        super().__init__(message)
        self.task_id = str(task_id or "")


def _publish_task_id(
    poll: dict[str, Any],
    on_task_id: Callable[[str], None] | None,
) -> None:
    task_id = str(poll.get("task_id") or "").strip()
    if task_id and on_task_id is not None:
        on_task_id(task_id)


def _poll_or_raise(
    *args: Any,
    poll: dict[str, Any],
    on_task_id: Callable[[str], None] | None,
) -> tuple[str, str]:
    _publish_task_id(poll, on_task_id)
    try:
        return _poll_saved(*args)
    except RemoteTaskError:
        raise
    except ValueError as exc:
        task_id = str(poll.get("task_id") or "")
        if task_id:
            raise RemoteTaskError(str(exc), task_id) from exc
        raise
_TASK_ID_PATHS = (
    "data.task_id",
    "data.task_info.task_id",
    "task_id",
    "data.id",
)
_FAIL_MESSAGE_PATHS = (
    "data.0.task_status_msg",
    "data.0.message",
    "data.task_status_msg",
    "message",
)
_RESULT_PATHS = (
    "data.0.outputs.0.url",
    "data.outputs.0.url",
    "data.0.task_result.images.0.url",
    "data.task_result.images.0.url",
    "data.0.works.0.url",
    "data.works.0.url",
    "data.0.result.url",
    "data.result.url",
)
_RESULT_CONTAINER_KEYS = ("outputs", "output", "task_result", "works", "result")
_URL_KEYS = ("url", "image_url", "download_url", "resource_url", "file_url")
BLOCKED_HOSTS = frozenset(
    {
        "localhost",
        "127.0.0.1",
        "0.0.0.0",
        "::1",
        "169.254.169.254",
        "metadata.google.internal",
    }
)


def json_path_get(payload: Any, path: str) -> Any:
    cur: Any = payload
    for part in [p for p in str(path or "").split(".") if p]:
        if isinstance(cur, dict):
            cur = cur.get(part)
            continue
        if isinstance(cur, list) and part.isdigit():
            idx = int(part)
            if idx < 0 or idx >= len(cur):
                return None
            cur = cur[idx]
            continue
        return None
    return cur


def _first_present(payload: Any, paths: list[str] | tuple[str, ...]) -> Any:
    seen: set[str] = set()
    for path in paths:
        text = str(path or "").strip()
        if not text or text in seen:
            continue
        seen.add(text)
        found = json_path_get(payload, text)
        if found not in (None, ""):
            return found
    return None


_SUCCESS_TOKENS = frozenset(
    {"succeed", "succeeded", "success", "successful", "done", "completed", "complete"}
)
_FAIL_TOKENS = frozenset({"fail", "failed", "failure", "error", "cancelled", "canceled"})


def _norm_token(value: str) -> str:
    return str(value or "").strip().lower()


def _is_success_token(value: str) -> bool:
    return _norm_token(value) in _SUCCESS_TOKENS


def _matches_token(value: str, expected: set[str], extras: frozenset[str]) -> bool:
    norm = _norm_token(value)
    if not norm or (_is_success_token(norm) and extras is _FAIL_TOKENS):
        return False
    if norm in {_norm_token(item) for item in expected}:
        return True
    return norm in extras


def _failure_detail(payload: Any, status: str) -> str:
    for path in _FAIL_MESSAGE_PATHS:
        found = json_path_get(payload, path)
        text = str(found or "").strip()
        if text and not _is_success_token(text):
            return text
    return status or "任务失败"


def _status_paths(configured: str) -> list[str]:
    paths = [configured]
    if configured.endswith(".status"):
        paths.append(configured[: -len(".status")] + ".task_status")
    paths.extend(("data.0.task_status", "data.0.status", "data.task_status", "data.status"))
    return paths


def _result_paths(configured: str) -> list[str]:
    return [configured, *_RESULT_PATHS]


def _https_url(value: Any) -> str:
    if isinstance(value, str) and value.strip().startswith("https://"):
        return value.strip()
    return ""


def _walk_output_urls(node: Any, depth: int = 0, *, inside_result: bool = False) -> list[str]:
    if depth > 6 or node is None:
        return []
    if isinstance(node, str):
        url = _https_url(node)
        return [url] if url else []
    if isinstance(node, list):
        listed: list[str] = []
        for item in node:
            listed.extend(_walk_output_urls(item, depth + 1, inside_result=inside_result))
        return listed
    if not isinstance(node, dict):
        return []
    found: list[str] = []
    for key in _RESULT_CONTAINER_KEYS:
        if key in node:
            found.extend(_walk_output_urls(node[key], depth + 1, inside_result=True))
    if found:
        return found
    if inside_result and "images" in node:
        found.extend(_walk_output_urls(node["images"], depth + 1, inside_result=True))
    if found:
        return found
    if inside_result:
        for key in _URL_KEYS:
            url = _https_url(node.get(key))
            if url:
                found.append(url)
        return found
    if "images" in node:
        return _walk_output_urls(node["images"], depth + 1, inside_result=True)
    return []


def _pick_result_url(payload: Any, paths: list[str], skip: set[str]) -> str:
    for path in paths:
        url = _https_url(json_path_get(payload, path))
        if url and url not in skip:
            return url
    body = payload.get("data") if isinstance(payload, dict) else payload
    for url in _walk_output_urls(body):
        if url not in skip:
            return url
    return ""


def _remote_error_text(resp: httpx.Response, payload: Any | None = None) -> str:
    if payload is None:
        try:
            payload = resp.json()
        except (json.JSONDecodeError, ValueError):
            payload = None
    if isinstance(payload, dict):
        message = str(payload.get("message") or payload.get("msg") or "").strip()
        code = payload.get("code")
        if message:
            if code not in (None, 0, "0", 200, "200"):
                return f"远端返回 {resp.status_code}: {message} (code {code})"
            return f"远端返回 {resp.status_code}: {message}"
    text = (resp.text or "").strip().replace("\n", " ")
    if len(text) > 300:
        text = text[:300]
    if text:
        return f"远端返回 {resp.status_code}: {text}"
    return f"远端返回 {resp.status_code}"


def _raise_for_status(resp: httpx.Response) -> None:
    try:
        resp.raise_for_status()
    except httpx.HTTPStatusError as exc:
        raise ValueError(_remote_error_text(resp)) from exc


def _raise_if_remote_error(resp: httpx.Response, payload: Any) -> None:
    if resp.status_code >= 400:
        raise ValueError(_remote_error_text(resp, payload))
    if not isinstance(payload, dict):
        return
    code = payload.get("code")
    if code in (None, 0, "0", 200, "200"):
        return
    raise ValueError(_remote_error_text(resp, payload))


def interpolate(text: str, variables: dict[str, str]) -> str:
    def repl(match: re.Match[str]) -> str:
        key = match.group(1)
        if key.startswith("field."):
            return variables.get(key, variables.get(key[6:], ""))
        return variables.get(key, "")

    return TOKEN_RE.sub(repl, str(text or ""))


def render_json(value: Any, variables: dict[str, str]) -> Any:
    if isinstance(value, str):
        return interpolate(value, variables)
    if isinstance(value, dict):
        return {str(k): render_json(v, variables) for k, v in value.items()}
    if isinstance(value, list):
        return [render_json(item, variables) for item in value]
    return value


def _plugin_allowed_hosts() -> list[str]:
    path = Path(__file__).resolve().parent / "config.json"
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    hosts = raw.get("allowed_domains") if isinstance(raw, dict) else None
    if not isinstance(hosts, list):
        return []
    return [str(h).strip().lower() for h in hosts if str(h).strip() and str(h).strip() != "*"]


def promote_result_url(url: str, extra_hosts: list[str] | None = None) -> str:
    """Upgrade an allow-listed result URL from http to https.

    Qwen-Audio TTS returns ``http://dashscope-result-*.aliyuncs.com/...``.
    The host is already on the plugin allow list; the download still uses https.
    """
    text = str(url or "").strip()
    parsed = urlparse(text)
    if parsed.scheme.lower() != "http" or not text.lower().startswith("http://"):
        return text
    host = (parsed.hostname or "").strip().lower()
    if not host or host in BLOCKED_HOSTS:
        return text
    allowed = [*(extra_hosts or []), *_plugin_allowed_hosts()]
    allowed = [item.split(":")[0].lower() for item in allowed if item and item != "*"]
    if any(host == item or host.endswith("." + item) for item in allowed):
        return "https://" + text[len("http://") :]
    return text


def host_allowed(url: str, extra_hosts: list[str] | None = None) -> str:
    parsed = urlparse(str(url or "").strip())
    if parsed.scheme.lower() != "https":
        raise ValueError("只允许 https URL")
    host = (parsed.hostname or "").strip().lower()
    if not host:
        raise ValueError("URL 缺少 host")
    if host in BLOCKED_HOSTS:
        raise ValueError(f"禁止的 host: {host}")
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            raise ValueError(f"禁止访问内网地址: {host}")
    except ValueError as exc:
        if "禁止" in str(exc):
            raise
    allowed = [*(extra_hosts or []), *_plugin_allowed_hosts()]
    allowed = [h.split(":")[0].lower() for h in allowed if h]
    if "*" in allowed:
        return host
    ok = any(host == item or host.endswith("." + item) for item in allowed)
    if not ok:
        raise ValueError(f"host 不在允许列表: {host}")
    return host


def build_variables(
    *,
    prompt: str,
    model: str,
    secret: str,
    endpoint: str,
    field_values: dict[str, str],
    extra: dict[str, str] | None = None,
) -> dict[str, str]:
    out = {
        "prompt": prompt,
        "model": model,
        "secret": secret,
        "endpoint": endpoint.rstrip("/"),
        "task_id": "",
    }
    if extra:
        out.update({k: str(v) for k, v in extra.items()})
    for key, val in field_values.items():
        text = str(val or "")
        out[key] = text
        out[f"field.{key}"] = text
    return out


def _merge_hosts(*groups: Any) -> list[str]:
    extra: list[str] = []
    seen: set[str] = set()
    for group in groups:
        if not isinstance(group, list):
            continue
        for host in group:
            text = str(host or "").strip()
            if not text or text in seen:
                continue
            seen.add(text)
            extra.append(text)
    return extra


def _request(
    client: httpx.Client,
    method: str,
    url: str,
    *,
    headers: dict[str, str],
    body: Any,
    timeout: float,
    extra_hosts: list[str] | None = None,
) -> httpx.Response:
    host_allowed(url, extra_hosts)
    if method == "GET":
        return client.request(method, url, headers=headers, timeout=timeout, follow_redirects=True)
    if isinstance(body, (dict, list)):
        return client.request(
            method,
            url,
            headers=headers,
            json=body,
            timeout=timeout,
            follow_redirects=True,
        )
    return client.request(
        method,
        url,
        headers=headers,
        content=str(body or "").encode("utf-8"),
        timeout=timeout,
        follow_redirects=True,
    )


def _assert_final_url(resp: httpx.Response, extra_hosts: list[str] | None = None) -> None:
    host_allowed(str(resp.url), extra_hosts)


def _suffix_for(media: str, content_type: str, url: str) -> str:
    blob = f"{content_type} {url}".lower()
    if media == "tts" or "audio" in blob or url.endswith((".mp3", ".wav", ".m4a", ".aac", ".flac")):
        if "wav" in blob:
            return ".wav"
        if "flac" in blob:
            return ".flac"
        if "m4a" in blob or "mp4" in blob:
            return ".m4a"
        return ".mp3"
    if media == "video" or "video" in blob:
        return ".webm" if "webm" in blob else ".mp4"
    if "jpeg" in blob or "jpg" in blob:
        return ".jpg"
    if "webp" in blob:
        return ".webp"
    return ".png"


def save_bytes(media: str, raw: bytes, *, hint: str = "", canvas_id: Any = None) -> tuple[str, str]:
    from library_paths import resolve_generate_dir

    root = resolve_generate_dir(canvas_id)
    root.mkdir(parents=True, exist_ok=True)
    suffix = _suffix_for(media, "", hint)
    name = f"cgen_{uuid.uuid4().hex}{suffix}"
    dest = root / name
    dest.write_bytes(raw)
    return name, str(dest)


def run_http_generate(
    http: dict[str, Any],
    *,
    media: str,
    variables: dict[str, str],
    extra_hosts: list[str] | None = None,
    timeout_sec: int = 600,
    cancel_event: Any = None,
    canvas_id: Any = None,
    on_task_id: Callable[[str], None] | None = None,
) -> tuple[str, str]:
    """Return (filename, absolute_path)."""
    extra = _merge_hosts(extra_hosts, http.get("allowed_hosts"))
    method = str(http.get("method") or "POST").upper()
    url = interpolate(str(http.get("url") or ""), variables)
    host_allowed(url, extra)
    headers_raw = http.get("headers")
    headers_in = headers_raw if isinstance(headers_raw, dict) else {}
    headers = {
        str(k): interpolate(str(v), variables)
        for k, v in headers_in.items()
    }
    body = _drop_blank(render_json(http.get("body"), variables))
    poll_raw = http.get("poll")
    poll: dict[str, Any] | None = poll_raw if isinstance(poll_raw, dict) else None
    response_raw = http.get("response")
    response_spec: dict[str, Any] = response_raw if isinstance(response_raw, dict) else {}
    kind = str(response_spec.get("kind") or "url").strip().lower()
    deadline = time.monotonic() + max(30, int(timeout_sec or 600))
    timeout = httpx.Timeout(connect=15.0, read=min(120.0, float(timeout_sec or 600)), write=30.0, pool=15.0)

    with httpx.Client(timeout=timeout, follow_redirects=True) as client:
        if cancel_event is not None and getattr(cancel_event, "is_set", lambda: False)():
            raise ValueError("已取消")
        resume = str(http.get("resume_task_id") or "").strip()
        if poll and resume:
            variables["task_id"] = resume
            poll["task_id"] = resume
            return _poll_or_raise(
                client,
                poll,
                variables,
                headers,
                http,
                extra,
                kind,
                deadline,
                timeout,
                media,
                canvas_id,
                cancel_event,
                poll=poll,
                on_task_id=on_task_id,
            )
        resp = _request(
            client,
            method,
            url,
            headers=headers,
            body=body,
            timeout=float(timeout_sec or 600),
            extra_hosts=extra,
        )
        _assert_final_url(resp, extra)
        if kind == "binary" and not poll:
            _raise_for_status(resp)
            return save_bytes(
                media,
                resp.content,
                hint=str(resp.headers.get("content-type") or url),
                canvas_id=canvas_id,
            )
        payload: Any
        try:
            payload = resp.json()
        except json.JSONDecodeError as exc:
            raise ValueError(f"HTTP 响应不是 JSON: {resp.status_code}") from exc
        if poll:
            _raise_if_remote_error(resp, payload)
            task_path = str(poll.get("task_id_path") or "").strip()
            task_id = _first_present(
                payload,
                [task_path, *_TASK_ID_PATHS],
            )
            variables["task_id"] = str(task_id or "")
            poll["task_id"] = variables["task_id"]
            if not variables["task_id"]:
                detail = _remote_error_text(resp, payload)
                raise ValueError(detail or "创建任务未返回任务号")
            return _poll_or_raise(
                client,
                poll,
                variables,
                headers,
                http,
                extra,
                kind,
                deadline,
                timeout,
                media,
                canvas_id,
                cancel_event,
                poll=poll,
                on_task_id=on_task_id,
            )
        _raise_for_status(resp)
        result = json_path_get(payload, str(response_spec.get("json_path") or ""))
        return _materialize(media, kind, result, http, client, extra, canvas_id)


def _drop_blank(node: Any) -> Any:
    if isinstance(node, dict):
        out: dict[str, Any] = {}
        for key, value in node.items():
            child = _drop_blank(value)
            if child in ("", [], {}):
                continue
            out[str(key)] = child
        return out
    if isinstance(node, list):
        kept = []
        for item in node:
            child = _drop_blank(item)
            if child in ("", [], {}):
                continue
            kept.append(child)
        return kept
    return node


def _poll_saved(
    client: httpx.Client,
    poll: dict[str, Any],
    variables: dict[str, str],
    headers: dict[str, str],
    http: dict[str, Any],
    extra: list[str],
    kind: str,
    deadline: float,
    timeout: httpx.Timeout,
    media: str,
    canvas_id: Any,
    cancel_event: Any,
) -> tuple[str, str]:
    poll_url = interpolate(str(poll.get("url") or ""), variables)
    host_allowed(poll_url, extra)
    status_path = str(poll.get("status_path") or "status")
    done = {str(x) for x in (poll.get("done_values") or [])}
    fail = {str(x) for x in (poll.get("fail_values") or [])}
    interval = max(1, int(poll.get("interval_sec") or 5))
    result_paths = _result_paths(str(poll.get("result_path") or ""))
    skip_urls = {
        value
        for value in variables.values()
        if isinstance(value, str) and value.startswith("https://")
    }
    empty_done = 0
    while True:
        if cancel_event is not None and getattr(cancel_event, "is_set", lambda: False)():
            raise ValueError("已取消")
        if time.monotonic() > deadline:
            raise ValueError("轮询超时")
        poll_resp = client.get(poll_url, headers=headers, timeout=timeout)
        _assert_final_url(poll_resp, extra)
        try:
            poll_resp.raise_for_status()
        except httpx.HTTPStatusError as exc:
            raise ValueError(_remote_error_text(poll_resp)) from exc
        payload = poll_resp.json()
        _raise_if_remote_error(poll_resp, payload)
        status = str(_first_present(payload, _status_paths(status_path)) or "")
        if _matches_token(status, fail, _FAIL_TOKENS):
            raise ValueError(f"远端失败: {_failure_detail(payload, status)}")
        if _matches_token(status, done, _SUCCESS_TOKENS) or not done:
            result = _pick_result_url(payload, result_paths, skip_urls)
            if result:
                return _materialize(media, kind, result, http, client, extra, canvas_id)
            empty_done += 1
            if empty_done >= 4:
                raise ValueError("任务已完成，但响应里没有图片地址")
            time.sleep(interval)
            continue
        empty_done = 0
        time.sleep(interval)


def _materialize(
    media: str,
    kind: str,
    result: Any,
    http: dict[str, Any],
    client: httpx.Client,
    extra_hosts: list[str] | None = None,
    canvas_id: Any = None,
) -> tuple[str, str]:
    if result is None or result == "":
        raise ValueError("响应中没有结果路径")
    extra = _merge_hosts(extra_hosts, http.get("allowed_hosts"))
    if kind == "base64":
        raw = base64.b64decode(str(result), validate=False)
        return save_bytes(media, raw, canvas_id=canvas_id)
    if kind == "binary":
        return save_bytes(
            media,
            result if isinstance(result, bytes) else str(result).encode("utf-8"),
            canvas_id=canvas_id,
        )
    url = promote_result_url(str(result).strip(), extra)
    host_allowed(url, extra)
    dl = client.get(url, timeout=httpx.Timeout(connect=15.0, read=180.0, write=30.0, pool=15.0))
    _assert_final_url(dl, extra)
    dl.raise_for_status()
    return save_bytes(
        media,
        dl.content,
        hint=f"{dl.headers.get('content-type','')} {url}",
        canvas_id=canvas_id,
    )
