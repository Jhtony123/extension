"""RunningHub.cn AI-app client (MVP: cn site only)."""
from __future__ import annotations

import mimetypes
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import httpx

RH_BASE = "https://www.runninghub.cn"
RH_HOST = "www.runninghub.cn"
RH_V2_BASE = f"{RH_BASE}/openapi/v2"
API_KEY_ENV = "RUNNINGHUB_API_KEY"


class RunningHubError(RuntimeError):
    def __init__(self, message: str, *, code: Any = None, status: int | None = None):
        super().__init__(message)
        self.code = code
        self.status = status


def api_key_configured() -> bool:
    try:
        from .credentials import LOGICAL_RUNNINGHUB, resolve_provider_api_key

        return bool(resolve_provider_api_key(LOGICAL_RUNNINGHUB).api_key)
    except Exception:  # noqa: BLE001
        return False


def get_api_key() -> str:
    try:
        from .credentials import LOGICAL_RUNNINGHUB, resolve_provider_api_key

        key = resolve_provider_api_key(LOGICAL_RUNNINGHUB).api_key
    except Exception:  # noqa: BLE001
        key = ""
    if not key:
        raise RunningHubError(
            "未配置 RunningHub API Key（请在插件设置中填写）",
            code="missing_key",
        )
    return key


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _headers(api_key: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {api_key}",
        "Host": RH_HOST,
    }


def _raise_if_bad(data: dict[str, Any], *, action: str) -> None:
    code = data.get("code")
    if str(code) == "0":
        return
    msg = str(data.get("msg") or data.get("message") or f"RH {action} 失败")
    raise RunningHubError(f"{msg} (code={code})", code=code)


def fetch_app_info(webapp_id: str, *, timeout: float = 60.0) -> dict[str, Any]:
    api_key = get_api_key()
    webapp_id = str(webapp_id or "").strip()
    if not webapp_id:
        raise RunningHubError("webappId 必填", code="bad_request")
    qs = urlencode({"apiKey": api_key, "webappId": webapp_id})
    url = f"{RH_BASE}/api/webapp/apiCallDemo?{qs}"
    with httpx.Client(timeout=timeout, follow_redirects=True) as client:
        resp = client.get(url, headers=_headers(api_key))
        resp.raise_for_status()
        data = resp.json()
    if not isinstance(data, dict):
        raise RunningHubError("RH app-info 响应无效")
    _raise_if_bad(data, action="app-info")
    payload = _as_dict(data.get("data"))
    node_info = payload.get("nodeInfoList") or payload.get("node_info_list") or []
    if not isinstance(node_info, list):
        node_info = []
    cover_url = ""
    covers = payload.get("covers")
    if isinstance(covers, list) and covers:
        first = _as_dict(covers[0])
        cover_url = str(
            first.get("thumbnailUri")
            or first.get("url")
            or first.get("uri")
            or ""
        ).strip()
    if not cover_url:
        cover_url = str(
            payload.get("coverUrl")
            or payload.get("cover")
            or payload.get("thumbnail")
            or ""
        ).strip()
    return {
        "webappId": webapp_id,
        "appName": str(
            payload.get("webappName")
            or payload.get("appName")
            or payload.get("name")
            or ""
        ),
        "name": str(payload.get("name") or payload.get("appName") or ""),
        "nodeInfoList": node_info,
        "coverUrl": cover_url,
        "site": "cn",
    }


def _coerce_standard_value(value: Any, field_type: str = "") -> Any:
    """Only documented numeric fields become JSON numbers. Enum strings stay strings."""
    if not isinstance(value, str):
        return value
    kind = str(field_type or "").strip().upper()
    if kind not in {"NUMBER", "INTEGER", "INT", "FLOAT"}:
        return value
    text = value.strip()
    if kind == "FLOAT" and re.fullmatch(r"-?\d+(?:\.\d+)?", text):
        return float(text)
    if re.fullmatch(r"-?\d+", text):
        return int(text)
    if kind == "NUMBER" and re.fullmatch(r"-?\d+\.\d+", text):
        return float(text)
    return value


def standard_payload_from_node_info(node_info_list: list[dict[str, Any]] | None) -> dict[str, Any]:
    """Flat OpenAPI v2 body. nodeId is a local placeholder and is not sent."""
    payload: dict[str, Any] = {}
    for item in node_info_list or []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("fieldName") or item.get("field_name") or "").strip()
        if not name:
            continue
        value = item.get("fieldValue")
        if value is None:
            value = item.get("field_value")
        if value in (None, ""):
            continue
        field_type = str(item.get("fieldType") or item.get("field_type") or "")
        payload[name] = _coerce_standard_value(value, field_type)
    return payload


def _normalize_standard_endpoint(endpoint: str) -> str:
    text = str(endpoint or "").strip().strip("/")
    lowered = text.lower()
    if lowered.startswith("openapi/v2/"):
        text = text[len("openapi/v2/") :].strip("/")
    if not text or text.startswith("/") or any(part in {".", ".."} for part in text.split("/")):
        raise RunningHubError("标准模型接口路径无效", code="bad_request")
    return text


def submit_standard_model(
    endpoint: str,
    payload: dict[str, Any] | None = None,
    *,
    timeout: float = 60.0,
) -> dict[str, Any]:
    api_key = get_api_key()
    path = _normalize_standard_endpoint(endpoint)
    body = dict(payload or {})
    with httpx.Client(timeout=timeout, follow_redirects=True) as client:
        resp = client.post(
            f"{RH_V2_BASE}/{path}",
            headers={**_headers(api_key), "Content-Type": "application/json"},
            json=body,
        )
        resp.raise_for_status()
        data = resp.json()
    if not isinstance(data, dict):
        raise RunningHubError("RH submit 响应无效")
    code = data.get("code")
    inner = data.get("data") if isinstance(data.get("data"), dict) else data
    if not isinstance(inner, dict):
        inner = data
    if code not in (None, "", 0, "0") and not inner.get("taskId"):
        msg = str(data.get("msg") or data.get("message") or "RH submit 失败")
        raise RunningHubError(f"{msg} (code={code})", code=code)
    error_code = str(inner.get("errorCode") or inner.get("error_code") or "").strip()
    error_message = str(inner.get("errorMessage") or inner.get("error_message") or "").strip()
    task_id = str(inner.get("taskId") or inner.get("task_id") or "").strip()
    if (error_code or error_message) and not task_id:
        raise RunningHubError(error_message or error_code, code=error_code or None)
    if not task_id:
        raise RunningHubError("RH submit 未返回 taskId")
    return {"taskId": task_id, "site": "cn", "protocol": "v2"}


def map_standard_query(data: dict[str, Any], *, task_id: str) -> dict[str, Any]:
    """Normalize an OpenAPI v2 /query body onto the AI-app query shape."""
    status = str(data.get("status") or "").strip().upper()
    error_code = str(data.get("errorCode") or data.get("error_code") or "").strip()
    error_message = str(data.get("errorMessage") or data.get("error_message") or "").strip()
    if status in {"CANCEL", "CANCELED"}:
        status = "CANCELLED"
    if error_code and status not in {"CREATE", "QUEUED", "RUNNING", "SUCCESS", "SUCCEEDED", "DONE"}:
        status = "FAILED"
    if not status and error_code:
        status = "FAILED"
    results = data.get("results")
    urls, texts = split_rh_output_items(results if isinstance(results, list) else [])
    return {
        "status": status or "UNKNOWN",
        "code": data.get("code"),
        "urls": urls,
        "texts": texts,
        "failReason": error_message or None,
        "site": "cn",
        "taskId": task_id,
        "protocol": "v2",
    }


def query_standard_task(task_id: str, *, timeout: float = 60.0) -> dict[str, Any]:
    api_key = get_api_key()
    task_id = str(task_id or "").strip()
    if not task_id:
        raise RunningHubError("taskId 必填", code="bad_request")
    with httpx.Client(timeout=timeout, follow_redirects=True) as client:
        resp = client.post(
            f"{RH_V2_BASE}/query",
            headers={**_headers(api_key), "Content-Type": "application/json"},
            json={"taskId": task_id},
        )
        resp.raise_for_status()
        data = resp.json()
    if not isinstance(data, dict):
        raise RunningHubError("RH query 响应无效")
    inner = data.get("data") if isinstance(data.get("data"), dict) and "status" not in data else data
    if not isinstance(inner, dict):
        inner = data
    return map_standard_query(inner, task_id=task_id)


def submit_task(
    *,
    webapp_id: str,
    node_info_list: list[dict[str, Any]] | None = None,
    instance_type: str | None = None,
    timeout: float = 60.0,
) -> dict[str, Any]:
    api_key = get_api_key()
    webapp_id = str(webapp_id or "").strip()
    if not webapp_id:
        raise RunningHubError("webappId 必填", code="bad_request")
    body: dict[str, Any] = {
        "apiKey": api_key,
        "webappId": webapp_id,
        "nodeInfoList": node_info_list or [],
        "taskType": "ASYNC",
    }
    if instance_type:
        body["instanceType"] = str(instance_type)
    with httpx.Client(timeout=timeout, follow_redirects=True) as client:
        resp = client.post(
            f"{RH_BASE}/task/openapi/ai-app/run",
            headers={**_headers(api_key), "Content-Type": "application/json"},
            json=body,
        )
        resp.raise_for_status()
        data = resp.json()
    if not isinstance(data, dict):
        raise RunningHubError("RH submit 响应无效")
    _raise_if_bad(data, action="submit")
    inner = _as_dict(data.get("data"))
    task_id = str(inner.get("taskId") or "").strip()
    if not task_id:
        raise RunningHubError("RH submit 未返回 taskId")
    return {"taskId": task_id, "site": "cn"}


def query_task(task_id: str, *, timeout: float = 60.0) -> dict[str, Any]:
    api_key = get_api_key()
    task_id = str(task_id or "").strip()
    if not task_id:
        raise RunningHubError("taskId 必填", code="bad_request")
    with httpx.Client(timeout=timeout, follow_redirects=True) as client:
        resp = client.post(
            f"{RH_BASE}/task/openapi/outputs",
            headers={**_headers(api_key), "Content-Type": "application/json"},
            json={"apiKey": api_key, "taskId": task_id},
        )
        resp.raise_for_status()
        data = resp.json()
    if not isinstance(data, dict):
        raise RunningHubError("RH query 响应无效")
    code = str(data.get("code") if data.get("code") is not None else "")
    status = "UNKNOWN"
    if code == "0":
        status = "SUCCESS"
    elif code == "804":
        status = "RUNNING"
    elif code == "813":
        status = "QUEUED"
    elif code == "805":
        status = "FAILED"
    items = _collect_output_items(data.get("data"))
    urls, texts = split_rh_output_items(items)
    fail = data.get("data")
    fail_reason = None
    if isinstance(fail, dict):
        raw = fail.get("failedReason") or fail.get("failReason")
        if isinstance(raw, str):
            fail_reason = raw
        elif isinstance(raw, dict):
            fail_reason = str(raw.get("exception_message") or raw.get("message") or raw)
    return {
        "status": status,
        "code": data.get("code"),
        "urls": urls,
        "texts": texts,
        "failReason": fail_reason,
        "site": "cn",
        "taskId": task_id,
    }


def cancel_task(task_id: str, *, timeout: float = 60.0) -> dict[str, Any]:
    api_key = get_api_key()
    task_id = str(task_id or "").strip()
    if not task_id:
        raise RunningHubError("taskId 必填", code="bad_request")
    with httpx.Client(timeout=timeout, follow_redirects=True) as client:
        resp = client.post(
            f"{RH_BASE}/task/openapi/cancel",
            headers={**_headers(api_key), "Content-Type": "application/json"},
            json={"apiKey": api_key, "taskId": task_id},
        )
        resp.raise_for_status()
        data = resp.json()
    if not isinstance(data, dict):
        raise RunningHubError("RH cancel 响应无效")
    _raise_if_bad(data, action="cancel")
    return {"taskId": task_id, "site": "cn"}


def upload_bytes(
    raw: bytes,
    *,
    filename: str = "asset.png",
    mime: str = "image/png",
    timeout: float = 120.0,
) -> dict[str, Any]:
    api_key = get_api_key()
    if not raw:
        raise RunningHubError("上传内容为空", code="bad_request")
    files = {"file": (filename, raw, mime)}
    data = {"apiKey": api_key, "fileType": "input"}
    with httpx.Client(timeout=timeout, follow_redirects=True) as client:
        resp = client.post(
            f"{RH_BASE}/task/openapi/upload",
            headers=_headers(api_key),
            data=data,
            files=files,
        )
        resp.raise_for_status()
        payload = resp.json()
    if not isinstance(payload, dict):
        raise RunningHubError("RH upload 响应无效")
    _raise_if_bad(payload, action="upload")
    inner = _as_dict(payload.get("data"))
    file_name = str(inner.get("fileName") or "").strip()
    if not file_name:
        raise RunningHubError("RH upload 未返回 fileName")
    return {
        "fileName": file_name,
        "fileType": str(inner.get("fileType") or mime),
        "site": "cn",
    }


def v2_upload_reference(download_url: str, file_name: str = "") -> str:
    """Prefer a reusable address. A bare download_url yields to fileName when that is openapi/ or http."""
    url = str(download_url or "").strip()
    name = str(file_name or "").strip()

    def reusable(value: str) -> bool:
        lowered = value.lower()
        return lowered.startswith(("http://", "https://")) or lowered.startswith("openapi/")

    if reusable(url):
        return url
    if reusable(name):
        return name
    return url


def upload_bytes_v2(
    raw: bytes,
    *,
    filename: str = "asset.png",
    mime: str = "image/png",
    timeout: float = 120.0,
) -> dict[str, Any]:
    """OpenAPI v2 binary upload. Submit fields want data.download_url, not an AI-app fileName."""
    api_key = get_api_key()
    if not raw:
        raise RunningHubError("上传内容为空", code="bad_request")
    files = {"file": (filename, raw, mime)}
    with httpx.Client(timeout=timeout, follow_redirects=True) as client:
        resp = client.post(
            f"{RH_V2_BASE}/media/upload/binary",
            headers=_headers(api_key),
            files=files,
        )
        resp.raise_for_status()
        payload = resp.json()
    if not isinstance(payload, dict):
        raise RunningHubError("RH upload 响应无效")
    code = payload.get("code")
    if code not in (None, "", 0, "0"):
        msg = str(payload.get("msg") or payload.get("message") or "RH upload 失败")
        raise RunningHubError(f"{msg} (code={code})", code=code)
    inner = payload.get("data") if isinstance(payload.get("data"), dict) else payload
    if not isinstance(inner, dict):
        inner = {}
    download_url = str(inner.get("download_url") or inner.get("downloadUrl") or "").strip()
    file_name = str(inner.get("fileName") or inner.get("file_name") or "").strip()
    reference = v2_upload_reference(download_url, file_name)
    if not reference:
        raise RunningHubError("RH upload 未返回 download_url")
    return {
        "download_url": reference,
        "fileName": reference,
        "fileType": str(inner.get("type") or mime),
        "site": "cn",
        "protocol": "v2",
    }


def upload_local_file(path: Path) -> dict[str, Any]:
    path = Path(path)
    if not path.is_file():
        raise RunningHubError(f"本地文件不存在: {path}", code="not_found")
    mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    return upload_bytes(path.read_bytes(), filename=path.name, mime=mime)


def upload_remote_url_v2(url: str, *, timeout: float = 120.0) -> dict[str, Any]:
    url = str(url or "").strip()
    if not url.startswith(("http://", "https://")):
        raise RunningHubError("仅支持 http(s) URL", code="bad_request")
    with httpx.Client(timeout=timeout, follow_redirects=True) as client:
        resp = client.get(url)
        resp.raise_for_status()
        raw = resp.content
        mime = resp.headers.get("content-type", "application/octet-stream").split(";")[0].strip()
    name = url.split("?")[0].rstrip("/").split("/")[-1] or "asset.bin"
    if "." not in name:
        ext = mimetypes.guess_extension(mime) or ".bin"
        name = f"asset{ext}"
    return upload_bytes_v2(raw, filename=name, mime=mime or "application/octet-stream")


def upload_remote_url(url: str, *, timeout: float = 120.0) -> dict[str, Any]:
    url = str(url or "").strip()
    if not url.startswith(("http://", "https://")):
        raise RunningHubError("仅支持 http(s) URL", code="bad_request")
    with httpx.Client(timeout=timeout, follow_redirects=True) as client:
        resp = client.get(url)
        resp.raise_for_status()
        raw = resp.content
        mime = resp.headers.get("content-type", "application/octet-stream").split(";")[0].strip()
    name = url.split("?")[0].rstrip("/").split("/")[-1] or "asset.bin"
    if "." not in name:
        ext = mimetypes.guess_extension(mime) or ".bin"
        name = f"asset{ext}"
    return upload_bytes(raw, filename=name, mime=mime or "application/octet-stream")


_NON_MEDIA_MARKERS = (
    ".json",
    ".txt",
    ".html",
    ".htm",
    ".xml",
    ".zip",
    ".csv",
    ".md",
    ".log",
    ".latent",
    ".safetensors",
    "application/json",
    "text/html",
    "text/plain",
    "text/csv",
    "application/zip",
    "application/xml",
)
_NON_MEDIA_TYPES = frozenset(
    {
        "json",
        "text",
        "txt",
        "html",
        "htm",
        "xml",
        "zip",
        "csv",
        "md",
        "log",
        "latent",
        "safetensors",
        "prompt",
        "workflow",
    }
)


def classify_rh_output(
    url: str = "",
    *,
    file_type: str = "",
    output_type: str = "",
    content_type: str = "",
) -> str | None:
    """Return image|video|audio, or None for sidecar / non-library output."""
    path = str(url or "").split("?", 1)[0].lower()
    ctype = str(content_type or "").lower()
    declared = (
        str(file_type or output_type or "")
        .strip()
        .lower()
        .lstrip(".")
    )
    if declared in _NON_MEDIA_TYPES or "text" in declared:
        return None
    blob = f"{path} {ctype} {declared}"
    if any(marker in blob for marker in _NON_MEDIA_MARKERS):
        return None
    if declared in {"mp4", "webm", "mov", "avi", "mkv", "video"} or any(
        x in blob for x in (".mp4", ".webm", ".mov", "video/", "/video")
    ):
        return "video"
    if declared in {"mp3", "wav", "m4a", "aac", "flac", "ogg", "audio"} or any(
        x in blob
        for x in (".mp3", ".wav", ".m4a", ".aac", ".flac", "audio/")
    ):
        return "audio"
    if declared in {"png", "jpg", "jpeg", "webp", "gif", "bmp", "image"}:
        return "image"
    return "image" if (url or declared or ctype) else None


def drop_audio_companion_images(
    media: list[tuple[str, str]],
) -> list[tuple[str, str]]:
    """Drop stills that accompany audio (Suno cover / preview frames).

    Image-only and video+image batches stay unchanged.
    """
    if any(kind == "audio" for _url, kind in media):
        return [(url, kind) for url, kind in media if kind != "image"]
    return list(media)


def split_rh_output_items(items: Any) -> tuple[list[str], list[str]]:
    """Split RH output items into library media URLs vs text payloads."""
    media: list[tuple[str, str]] = []
    texts: list[str] = []
    for it in items or []:
        if not isinstance(it, dict):
            continue
        remote = (
            it.get("fileUrl")
            or it.get("file_url")
            or it.get("downloadUrl")
            or it.get("url")
            or it.get("resultUrl")
        )
        if not remote:
            continue
        remote_s = str(remote)
        ftype = str(it.get("fileType") or it.get("type") or "")
        otype = str(it.get("outputType") or "")
        kind = classify_rh_output(
            remote_s,
            file_type=ftype,
            output_type=otype,
        )
        if kind is None or "text" in ftype.lower() or otype.lower() == "text":
            if kind is None and not (
                remote_s.startswith("http://") or remote_s.startswith("https://")
            ):
                texts.append(remote_s)
            continue
        media.append((remote_s, kind))
    return [url for url, _kind in drop_audio_companion_images(media)], texts


def _collect_output_items(data: Any) -> list[Any]:
    if data is None:
        return []
    if isinstance(data, list):
        return data
    if not isinstance(data, dict):
        return []
    for key in ("outputs", "results", "files", "data", "images", "output"):
        val = data.get(key)
        if isinstance(val, list):
            return val
        if isinstance(val, dict) and (val.get("fileUrl") or val.get("url")):
            return [val]
    if data.get("fileUrl") or data.get("url"):
        return [data]
    return []
