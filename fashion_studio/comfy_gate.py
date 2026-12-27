"""Static Schema Gate for generate specs and Catalog writes.

Challenge only — never rewrite path / type / public URLs to localhost.
"""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any

# key may contain '.' because Comfy composite widgets flatten sub-fields as
# "widget.subfield" (e.g. resize_type.width). Only the nodeId segment and the
# literal ".inputs." separator are strict; the key keeps its full dotted name.
MAPPING_PATH_RE = re.compile(r"^(?P<nodeId>[^.]+)\.inputs\.(?P<key>.+)$")
MAPPING_KINDS = frozenset({"text", "int", "float", "image"})
GENERATE_BACKENDS = frozenset({"comfyui", "model_bus", "http_json"})
GENERATE_MEDIA = frozenset({"image", "video", "tts"})
HTTP_RESPONSE_KINDS = frozenset({"url", "base64", "binary"})
HOST_RE = re.compile(r"^[a-zA-Z0-9]([a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?(?:\.[a-zA-Z0-9]([a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)*$")
MAX_ALLOWED_HOSTS = 16
MAX_ALLOW_MODEL_IDS = 64


def validate_mapping_path(path: str) -> tuple[str, str]:
    text = str(path or "").strip()
    m = MAPPING_PATH_RE.fullmatch(text)
    if not m:
        raise ValueError(f"非法 mapping.path: {path!r}（须为 {{nodeId}}.inputs.{{key}}）")
    return m.group("nodeId"), m.group("key")


def compute_spec_revision(normalized: dict[str, Any]) -> str:
    payload = {k: v for k, v in normalized.items() if k != "revision"}
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _clamp_timeout(raw: Any, *, default: int = 0) -> int:
    try:
        timeout_sec = int(raw) if raw not in (None, "") else default
    except (TypeError, ValueError):
        timeout_sec = default
    if timeout_sec < 0:
        timeout_sec = default
    if timeout_sec > 2400:
        timeout_sec = 2400
    return timeout_sec


def _normalize_allow_model_ids(raw: Any) -> list[str]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValueError("generate.allow_model_ids 必须是数组")
    out: list[str] = []
    seen: set[str] = set()
    for item in raw:
        rid = str(item or "").strip()
        if not rid or rid in seen:
            continue
        seen.add(rid)
        out.append(rid)
        if len(out) >= MAX_ALLOW_MODEL_IDS:
            break
    return out


def _normalize_allowed_hosts(raw: Any) -> list[str]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValueError("generate.http.allowed_hosts 必须是数组")
    out: list[str] = []
    seen: set[str] = set()
    for item in raw:
        host = str(item or "").strip().lower().split(":")[0]
        if not host or host in seen:
            continue
        if not HOST_RE.fullmatch(host):
            raise ValueError(f"非法 allowed_hosts: {item!r}")
        seen.add(host)
        out.append(host)
        if len(out) >= MAX_ALLOWED_HOSTS:
            break
    return out


def _normalize_http_block(gen: dict[str, Any], field_ids: set[str]) -> dict[str, Any]:
    http = gen.get("http")
    if not isinstance(http, dict):
        raise ValueError("generate.backend=http_json 必须包含 generate.http")
    method = str(http.get("method") or "POST").strip().upper()
    if method not in {"GET", "POST", "PUT"}:
        raise ValueError("generate.http.method 须为 GET | POST | PUT")
    url = str(http.get("url") or http.get("url_template") or "").strip()
    if not url:
        raise ValueError("generate.http.url 不能为空")
    headers = http.get("headers")
    if headers is None:
        headers = {}
    if not isinstance(headers, dict):
        raise ValueError("generate.http.headers 必须是对象")
    clean_headers = {
        str(k).strip(): str(v) for k, v in headers.items() if str(k).strip()
    }
    body = http.get("body")
    if body is None:
        body = {}
    if not isinstance(body, (dict, list, str)):
        raise ValueError("generate.http.body 须为对象、数组或字符串")
    resp = http.get("response")
    if not isinstance(resp, dict):
        raise ValueError("generate.http.response 必须是对象")
    kind = str(resp.get("kind") or "url").strip().lower()
    if kind not in HTTP_RESPONSE_KINDS:
        raise ValueError("generate.http.response.kind 须为 url | base64 | binary")
    json_path = str(resp.get("json_path") or "").strip()
    if kind != "binary" and not json_path:
        raise ValueError("generate.http.response.json_path 不能为空")
    poll_raw = http.get("poll")
    poll: dict[str, Any] | None = None
    if poll_raw not in (None, "", False):
        if not isinstance(poll_raw, dict):
            raise ValueError("generate.http.poll 必须是对象或空")
        poll_url = str(poll_raw.get("url") or poll_raw.get("url_template") or "").strip()
        if not poll_url:
            raise ValueError("generate.http.poll.url 不能为空")
        done = poll_raw.get("done_values") or ["SUCCEEDED", "SUCCESS", "done", "success"]
        fail = poll_raw.get("fail_values") or ["FAILED", "ERROR", "failed"]
        if not isinstance(done, list) or not isinstance(fail, list):
            raise ValueError("poll done_values / fail_values 必须是数组")
        try:
            interval = int(poll_raw.get("interval_sec") or 5)
        except (TypeError, ValueError):
            interval = 5
        interval = max(1, min(60, interval))
        poll = {
            "url": poll_url,
            "interval_sec": interval,
            "status_path": str(poll_raw.get("status_path") or "status").strip() or "status",
            "task_id_path": str(poll_raw.get("task_id_path") or "").strip(),
            "result_path": str(poll_raw.get("result_path") or json_path).strip(),
            "done_values": [str(x).strip() for x in done if str(x).strip()],
            "fail_values": [str(x).strip() for x in fail if str(x).strip()],
        }
        if not poll["result_path"]:
            raise ValueError("generate.http.poll.result_path 不能为空")
    unknown = {fid for fid in _template_field_ids(url, clean_headers, body) if fid not in field_ids}
    if unknown:
        raise ValueError(f"http 模板引用了不存在的 field: {sorted(unknown)}")
    return {
        "method": method,
        "url": url,
        "headers": clean_headers,
        "body": body,
        "allowed_hosts": _normalize_allowed_hosts(http.get("allowed_hosts")),
        "response": {"kind": kind, "json_path": json_path},
        "poll": poll,
    }


def _template_field_ids(url: str, headers: dict[str, str], body: Any) -> set[str]:
    blob = url + json.dumps(headers, ensure_ascii=False) + json.dumps(body, ensure_ascii=False)
    found: set[str] = set()
    for match in re.finditer(r"\{\{\s*field\.([a-zA-Z0-9_]+)\s*\}\}", blob):
        found.add(match.group(1))
    return found


def _normalize_generate_block(
    raw: dict[str, Any],
    field_ids: set[str],
) -> dict[str, Any]:
    gen = raw.get("generate")
    if not isinstance(gen, dict):
        raise ValueError("kind=generate 必须包含 generate 对象")
    backend = str(gen.get("backend") or "").strip().lower()
    if backend not in GENERATE_BACKENDS:
        raise ValueError("generate.backend 必须为 comfyui | model_bus | http_json")
    timeout_sec = _clamp_timeout(gen.get("timeout_sec"), default=0)
    allow_ids = _normalize_allow_model_ids(gen.get("allow_model_ids"))
    if backend == "comfyui":
        workflow = gen.get("workflow")
        if not isinstance(workflow, dict) or not workflow:
            raise ValueError("generate.workflow 必须是非空对象")
        mappings = gen.get("mappings")
        if mappings is None:
            mappings = []
        if not isinstance(mappings, list):
            raise ValueError("generate.mappings 必须是数组")
        clean_maps: list[dict[str, Any]] = []
        for item in mappings:
            if not isinstance(item, dict):
                raise ValueError("mapping 必须是对象")
            field = str(item.get("field") or "").strip()
            if field not in field_ids:
                raise ValueError(f"mapping.field 不在 fields: {field!r}")
            path = str(item.get("path") or "").strip()
            validate_mapping_path(path)
            kind = str(item.get("kind") or "text").strip().lower()
            if kind not in MAPPING_KINDS:
                raise ValueError(f"不支持的 mapping.kind: {kind}")
            clean_maps.append({"field": field, "path": path, "kind": kind})
        promised = gen.get("promised_kinds") or []
        if not isinstance(promised, list):
            raise ValueError("generate.promised_kinds 必须是数组")
        clean_promised = [str(x).strip() for x in promised if str(x).strip() in {"image", "video"}]
        return {
            "backend": "comfyui",
            "base_url": str(gen.get("base_url") or "").strip(),
            "timeout_sec": timeout_sec,
            "promised_kinds": clean_promised,
            "workflow": workflow,
            "mappings": clean_maps,
            "allow_model_ids": allow_ids,
        }
    media = str(gen.get("media") or "").strip().lower()
    if media not in GENERATE_MEDIA:
        raise ValueError("generate.media 须为 image | video | tts")
    if timeout_sec == 0:
        timeout_sec = 600
    out: dict[str, Any] = {
        "backend": backend,
        "media": media,
        "timeout_sec": timeout_sec,
        "allow_model_ids": allow_ids,
    }
    if backend == "http_json":
        out["http"] = _normalize_http_block(gen, field_ids)
    return out


def static_gate_generate(spec: object) -> dict[str, Any]:
    """Normalize a generate spec in-place-safe copy; raise ValueError on illegal input."""
    if not isinstance(spec, dict):
        raise ValueError("spec 必须是对象")
    field_ids = {
        str(f.get("id"))
        for f in (spec.get("fields") or [])
        if isinstance(f, dict) and f.get("id")
    }
    generate = _normalize_generate_block(spec, field_ids)
    out = dict(spec)
    out["generate"] = generate
    revision = str(spec.get("revision") or "").strip() or compute_spec_revision(out)
    out["revision"] = revision
    return out
