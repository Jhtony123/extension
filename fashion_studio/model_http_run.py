"""HTTP engine for a model-bus ``http_json`` row.

``model_dispatch.open_model`` chooses this path for Kling and other host-added
HTTP models. ``extras.request`` / ``extras.task`` / ``extras.auth`` become the
request. DashScope rows do not enter here.
"""
from __future__ import annotations

import base64
import copy
import ipaddress
import json
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

import httpx

from http_generate import RemoteTaskError, build_variables, run_http_generate
from job_common import (
    _build_asset_generation,
    _insert_probed_asset,
    _ref_from_asset,
)
from providers.credentials import resolve_provider_api_key
from providers.model_bus import get_model
from storage import get_asset, insert_task, update_task

_MEDIA_NODE = {
    "image": "aiGenerate",
    "video": "aiVideoGenerate",
    "tts": "aiTts",
}
_MEDIA_MODULE = {
    "image": "ai_generate",
    "video": "ai_video_generate",
    "tts": "ai_tts",
}
_MEDIA_KIND = {"image": "image", "video": "video", "tts": "audio"}
_SLOT_TYPES = {"image", "audio", "video"}


def try_http_model_generate(
    provider_name: str,
    media: str,
    params: dict[str, Any],
    progress: Callable[[int, str], None],
    ctx: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Return a job result for an ``http_json`` model, or None to keep the preset path."""
    name = str(provider_name or "").strip()
    if not name:
        return None
    row = get_model(name)
    if not isinstance(row, dict):
        return None
    if str(row.get("adapter") or "").strip() != "http_json":
        return None
    if row.get("enabled", True) is False:
        return _fail(params, media, f"模型 {name} 已停用", progress)
    row_media = str(row.get("media") or "").strip().lower()
    if not _media_matches(row_media, media):
        return _fail(
            params,
            media,
            f"模型 {name} 的媒体类型是 {row_media or '未知'}，不能用于当前节点",
            progress,
        )
    try:
        filename, abs_path, spec = execute_model_http(
            name, media, params, progress, ctx, row=row
        )
    except RemoteTaskError as exc:
        return _fail(params, media, str(exc), progress, external_task_id=exc.task_id)
    except ValueError as exc:
        return _fail(
            params,
            media,
            str(exc),
            progress,
            external_task_id=str(getattr(exc, "task_id", "") or ""),
        )
    except Exception as exc:  # noqa: BLE001
        return _fail(params, media, str(exc), progress)

    prompt = str(params.get("prompt") or params.get("text") or "")
    media_kind = _MEDIA_KIND.get(media, "image")
    asset_id = _insert_probed_asset(
        local_path=abs_path,
        filename=filename,
        file_path=abs_path,
        ai_metadata=_build_asset_generation(
            {**params, "provider": name, "prompt": prompt},
            node_type=_MEDIA_NODE.get(media, "aiGenerate"),
            prompt=prompt,
            media_kind=media_kind,
            params_snap={"provider": name, "model": row.get("model") or ""},
            tags=["ai_generated", media_kind],
        ),
    )
    history_id = _write_history(
        params,
        media,
        status="done",
        provider=name,
        output_asset_ids=[asset_id],
        prompt_used=prompt,
        model_name=str(row.get("model") or name),
        external_task_id=str((spec.get("poll") or {}).get("task_id") or "") or None,
    )
    progress(100, "完成")
    return {
        "ok": True,
        "status": "success",
        "module": _MEDIA_MODULE.get(media, media),
        "asset_id": asset_id,
        "output_asset_ids": [asset_id],
        "filename": filename,
        "file_path": abs_path,
        "provider": name,
        "history_task_id": history_id,
        "remote_task_id": str((spec.get("poll") or {}).get("task_id") or params.get("remote_task_id") or ""),
        "result_media_kind": media_kind,
        "message": "done",
        "row_count": 1,
    }


def _as_dict(value: Any) -> dict[str, Any]:
    return dict(value) if isinstance(value, dict) else {}


def http_spec_from_row(row: dict[str, Any]) -> dict[str, Any]:
    extras = _as_dict(row.get("extras"))
    request = _as_dict(extras.get("request"))
    auth = _as_dict(extras.get("auth"))
    task = _as_dict(extras.get("task"))
    endpoint = str(row.get("endpoint") or request.get("url") or "").strip()
    if not endpoint:
        raise ValueError("模型未配置 endpoint")
    headers = _auth_headers(auth, bool(str(row.get("secret_slot") or "").strip()))
    extra_headers = request.get("headers")
    if isinstance(extra_headers, dict):
        for key, value in extra_headers.items():
            headers[str(key)] = str(value)
    body = request.get("body_template")
    if body is None:
        raw_body = request.get("body")
        body = raw_body if isinstance(raw_body, (dict, list)) else {}
    poll: dict[str, Any] | None = None
    poll_url = ""
    if task.get("async"):
        poll, poll_url = _poll_spec(task)
    hosts = _hosts_for([endpoint, poll_url])
    extra_hosts = extras.get("allowed_hosts")
    if isinstance(extra_hosts, list):
        hosts.extend(str(h).strip().lower() for h in extra_hosts if str(h).strip())
    response = _as_dict(extras.get("response"))
    return {
        "method": str(request.get("method") or "POST").upper(),
        "url": endpoint,
        "headers": headers,
        "body": body,
        "allowed_hosts": hosts,
        "poll": poll,
        "response": {
            "kind": str(response.get("kind") or "url"),
            "json_path": str(response.get("json_path") or (poll or {}).get("result_path") or ""),
        },
    }


def execute_model_http(
    provider_name: str,
    media: str,
    params: dict[str, Any],
    progress: Callable[[int, str], None],
    ctx: dict[str, Any] | None = None,
    *,
    row: dict[str, Any] | None = None,
) -> tuple[str, str, dict[str, Any]]:
    """Send the model row's HTTP request and return the saved file."""
    name = str(provider_name or "").strip()
    model_row = row if isinstance(row, dict) else get_model(name)
    if not isinstance(model_row, dict):
        raise ValueError(f"找不到模型 {name}")
    spec = http_spec_from_row(model_row)
    values = scalar_field_values(params)
    _normalize_qwen_audio_voice(model_row, values, media)
    spec["body"] = apply_model_params(spec.get("body"), _ui_fields(model_row), values)
    secret = _secret_for(model_row)
    channel = _channel_variables(model_row, secret)
    resume = str(params.get("remote_task_id") or "").strip()
    resuming = bool(resume and spec.get("poll"))
    if resuming:
        spec["resume_task_id"] = resume
        extra, repeats = {}, {}
        media_items: list[dict[str, str]] = []
    else:
        progress(12, "上传参考图…")
        extra, repeats = bind_reference_images(model_row, params)
        media_items = _media_items(
            model_row, params, secret=secret, model=str(model_row.get("model") or "")
        )
    if media_items:
        repeats = {**repeats, "media_items": media_items}
        if any(str(item.get("url") or "").startswith("oss://") for item in media_items):
            spec.setdefault("headers", {})["X-DashScope-OssResourceResolve"] = "enable"
    spec["body"] = expand_repeated_contents(spec.get("body"), repeats)
    spec["body"] = expand_each_items(spec.get("body"), repeats)
    if not resuming:
        _require_voice(model_row, values, media)
    inference_base = str(channel.get("inference_base") or "")
    spec["url"] = rewrite_dashscope_api_url(str(spec.get("url") or ""), inference_base)
    poll = spec.get("poll")
    if isinstance(poll, dict) and poll.get("url"):
        poll["url"] = rewrite_dashscope_api_url(str(poll.get("url") or ""), inference_base)
    variables = build_variables(
        prompt=str(params.get("prompt") or params.get("text") or ""),
        model=str(model_row.get("model") or model_row.get("id") or ""),
        secret=secret,
        endpoint=str(spec.get("url") or model_row.get("endpoint") or ""),
        field_values=values,
        extra={**extra, **channel},
    )
    progress(20, "请求模型接口…" if not resuming else "查询远端任务…")
    cancel = ctx.get("cancel_event") if isinstance(ctx, dict) else None

    def _note_task(task_id: str) -> None:
        _write_history(
            params,
            media,
            status="running",
            provider=name,
            external_task_id=task_id,
        )

    filename, abs_path = run_http_generate(
        spec,
        media=media,
        variables=variables,
        extra_hosts=list(spec.get("allowed_hosts") or []),
        timeout_sec=_timeout(model_row),
        cancel_event=cancel,
        canvas_id=params.get("canvas_id"),
        on_task_id=_note_task,
    )
    return filename, abs_path, spec


def apply_model_params(
    body: Any,
    ui_fields: list[dict[str, Any]],
    values: dict[str, str],
) -> Any:
    bool_ids = {str(f.get("id") or "") for f in ui_fields if str(f.get("type") or "") == "boolean"}
    number_ids = _numeric_field_ids(ui_fields)
    known = {str(f.get("id") or "") for f in ui_fields if str(f.get("id") or "")}
    copied = copy.deepcopy(body)
    overlaid = _overlay(copied, values, known, bool_ids, number_ids)
    _alias_enabled(overlaid, values)
    return overlaid


def bind_reference_images(
    row: dict[str, Any],
    params: dict[str, Any],
    *,
    publish_image: Callable[[bytes, str, str], str] | None = None,
) -> tuple[dict[str, str], dict[str, list[str]]]:
    specs = _repeat_image_inputs(row)
    try_on = _try_on_pair(specs)
    if try_on is not None:
        return _bind_try_on(try_on, params, publish_image)
    many = next((item for item in specs if item[1] > 1), None)
    single = next((item for item in specs if item[1] == 1), None)
    if many is None:
        return reference_variables(row, params, publish_image=publish_image), {}
    publisher = publish_image or publish_temp_image
    paired = _role_image_urls(params, publisher)
    list_id, list_max, list_required = many
    single_id = single[0] if single else ""
    if single_id:
        clothes = [url for role, url in paired if role != single_id][:list_max]
    else:
        clothes = [url for _role, url in paired][:list_max]
    person = next((url for role, url in paired if single_id and role == single_id), "")
    if list_required and not clothes:
        raise ValueError("缺少服饰图")
    if single and single[2] and not person:
        raise ValueError("缺少模特图")
    extra: dict[str, str] = {}
    if clothes:
        extra[list_id] = clothes[0]
        extra[f"{list_id}_url"] = clothes[0]
    if single and person:
        extra[single[0]] = person
        extra[f"{single[0]}_url"] = person
    return extra, {f"{list_id}_urls": clothes}


def _try_on_pair(
    specs: list[tuple[str, int, bool]],
) -> tuple[tuple[str, int, bool], tuple[str, int, bool]] | None:
    product = next((item for item in specs if item[0] == "product_image"), None)
    person = next((item for item in specs if item[0] == "person_image"), None)
    if product is None or person is None:
        return None
    return product, person


def _bind_try_on(
    pair: tuple[tuple[str, int, bool], tuple[str, int, bool]],
    params: dict[str, Any],
    publish_image: Callable[[bytes, str, str], str] | None,
) -> tuple[dict[str, str], dict[str, list[str]]]:
    """Kling virtual try-on accepts one garment URL and one model URL."""
    product, person = pair
    publisher = publish_image or publish_temp_image
    paired = _role_image_urls(params, publisher)
    clothes = [url for role, url in paired if role != person[0]]
    model = next((url for role, url in paired if role == person[0]), "")
    if person[2] and not model:
        raise ValueError("缺少模特图")
    if product[2] and not clothes:
        raise ValueError("缺少服饰图")
    if len(clothes) > 1:
        raise ValueError("该模型只支持 1 张服饰图和 1 张模特图")
    extra: dict[str, str] = {}
    if clothes:
        extra[product[0]] = clothes[0]
        extra[f"{product[0]}_url"] = clothes[0]
    if model:
        extra[person[0]] = model
        extra[f"{person[0]}_url"] = model
    return extra, {f"{product[0]}_urls": clothes[:1]}


def expand_each_items(body: Any, repeats: dict[str, list[Any]]) -> Any:
    """Turn one ``_each`` template into one object per url or media item.

    Kling's ``contents`` collapse stays in ``expand_repeated_contents``.
    """
    if isinstance(body, dict):
        return {str(key): expand_each_items(value, repeats) for key, value in body.items()}
    if isinstance(body, list):
        expanded: list[Any] = []
        for item in body:
            if isinstance(item, dict) and item.get("_each"):
                expanded.extend(_each_copies(item, repeats))
                continue
            expanded.append(expand_each_items(item, repeats))
        return expanded
    return body


def _each_copies(item: dict[str, Any], repeats: dict[str, list[Any]]) -> list[Any]:
    key = str(item.get("_repeat") or "").strip()
    values = repeats.get(key) or []
    try:
        limit = int(item.get("_max") or len(values) or 0)
    except (TypeError, ValueError):
        limit = len(values)
    template = {name: value for name, value in item.items() if not str(name).startswith("_")}
    copies: list[Any] = []
    for raw in values[: max(0, limit)]:
        if isinstance(raw, dict):
            filled = _fill_named(template, {str(k): str(v) for k, v in raw.items()})
        else:
            filled = _fill_repeat_url(template, str(raw))
        if _has_payload(filled):
            copies.append(filled)
    return copies


def _fill_named(node: Any, fields: dict[str, str]) -> Any:
    if isinstance(node, dict):
        return {str(key): _fill_named(value, fields) for key, value in node.items()}
    if isinstance(node, list):
        return [_fill_named(item, fields) for item in node]
    if isinstance(node, str) and "{{" in node:
        name = node.strip().removeprefix("{{").removesuffix("}}").strip()
        return fields.get(name, "")
    return node


def _has_payload(node: Any) -> bool:
    if isinstance(node, dict):
        return any(_has_payload(value) for value in node.values())
    if isinstance(node, list):
        return any(_has_payload(item) for item in node)
    return bool(str(node or "").strip())


def expand_repeated_contents(body: Any, repeats: dict[str, list[str]]) -> Any:
    if not isinstance(body, dict) or not repeats:
        return body
    contents = body.get("contents")
    if not isinstance(contents, list):
        return body
    expanded: list[Any] = []
    for item in contents:
        if not isinstance(item, dict):
            expanded.append(item)
            continue
        key = str(item.get("_repeat") or "").strip()
        urls = repeats.get(key) or []
        if not key:
            expanded.append(item)
            continue
        template = {name: value for name, value in item.items() if not str(name).startswith("_")}
        try:
            limit = int(item.get("_max") or len(urls) or 0)
        except (TypeError, ValueError):
            limit = len(urls)
        filled = [url for url in urls[: max(0, limit)] if url]
        if not filled:
            continue
        if len(filled) > 1:
            raise ValueError("该模型只支持 1 张服饰图和 1 张模特图")
        expanded.append(_fill_repeat_url(template, filled[0]))
    return {**body, "contents": expanded}


def _fill_repeat_url(node: Any, url: str) -> Any:
    if isinstance(node, dict):
        return {str(key): _fill_repeat_url(value, url) for key, value in node.items()}
    if isinstance(node, list):
        return [_fill_repeat_url(item, url) for item in node]
    if isinstance(node, str) and "{{" in node:
        return url
    return node


def _repeat_image_inputs(row: dict[str, Any]) -> list[tuple[str, int, bool]]:
    extras = _as_dict(row.get("extras"))
    raw = extras.get("inputs")
    if not isinstance(raw, dict):
        return []
    specs: list[tuple[str, int, bool]] = []
    for key, spec in raw.items():
        if not isinstance(spec, dict):
            continue
        kind = str(spec.get("type") or "").lower()
        if "image" not in kind:
            continue
        many = "[]" in kind
        try:
            maximum = int(spec.get("max") or (9 if many else 1))
        except (TypeError, ValueError):
            maximum = 9 if many else 1
        maximum = max(1, min(9 if many else 1, maximum))
        try:
            required = int(spec.get("min") or 0) > 0
        except (TypeError, ValueError):
            required = False
        specs.append((str(key), maximum, required))
    return specs


def reference_variables(
    row: dict[str, Any],
    params: dict[str, Any],
    *,
    publish_image: Callable[[bytes, str, str], str] | None = None,
) -> dict[str, str]:
    publisher = publish_image or publish_temp_image
    fields = [f for f in _ui_fields(row) if str(f.get("type") or "") in _SLOT_TYPES]
    pools = {
        "image": _urls_for(params, "image"),
        "audio": _urls_for(params, "audio"),
        "video": _urls_for(params, "video"),
    }
    cursor = {"image": 0, "audio": 0, "video": 0}
    extra: dict[str, str] = {}
    for field in fields:
        kind = str(field.get("type") or "")
        fid = str(field.get("id") or "").strip()
        label = str(field.get("label") or fid or "素材")
        idx = cursor.get(kind, 0)
        bucket = pools.get(kind) or []
        url = bucket[idx] if idx < len(bucket) else ""
        cursor[kind] = idx + 1
        if not url and field.get("required"):
            raise ValueError(f"缺少{label}")
        if url.startswith("file:"):
            raise ValueError(f"{label}需要公网 https 地址，本地文件无法直接提交")
        if kind == "image" and url and not _is_public_https(url):
            url = _public_image_url(url, label, publisher)
        if fid:
            extra[fid] = url
            extra[f"{fid}_url"] = url
    if not fields:
        images = pools["image"]
        if images:
            extra["image_url"] = images[0]
            extra["reference_url"] = images[0]
    return extra


def _normalize_qwen_audio_voice(
    model_row: dict[str, Any],
    values: dict[str, str],
    media: str,
) -> None:
    """Map a saved 3.0 voice id onto the 3.1 catalog before SpeechSynthesizer."""
    if media != "tts":
        return
    model = str(model_row.get("model") or "")
    if "qwen-audio" not in model.lower() or "tts" not in model.lower():
        return
    from agent.tts.voices import normalize_voice

    values["voice"] = normalize_voice(str(values.get("voice") or ""), backend="api", model=model)


def scalar_field_values(params: dict[str, Any]) -> dict[str, str]:
    out: dict[str, str] = {}
    for key in ("extra_params", "parameters", "model_params", "modelParams"):
        raw = params.get(key)
        if not isinstance(raw, dict):
            continue
        for name, value in raw.items():
            if isinstance(value, (dict, list)) or value is None:
                continue
            if isinstance(value, bool):
                out[str(name)] = "true" if value else "false"
            else:
                out[str(name)] = str(value)
    voice = params.get("voice")
    if voice not in (None, ""):
        out.setdefault("voice", str(voice))
    for key in ("size", "negative_prompt", "seed", "resolution", "ratio", "duration", "watermark", "prompt_extend"):
        raw = params.get(key)
        if raw in (None, "") or isinstance(raw, (dict, list)):
            continue
        if isinstance(raw, bool):
            out.setdefault(key, "true" if raw else "false")
        else:
            text = str(raw).strip()
            if key == "size":
                text = text.replace("x", "*").replace("X", "*")
            out.setdefault(key, text)
    return out


_DASHSCOPE_API_ROOTS = (
    "https://dashscope.aliyuncs.com/api/v1",
    "https://dashscope-intl.aliyuncs.com/api/v1",
)


def _inference_base(secret: str, workspace_id: str, region: str) -> str:
    """Bailian inference host.

    Token Plan keys stay on the token-plan host. A configured workspace id
    sends pay-as-you-go / workspace keys to ``{WorkspaceId}.{region}.maas``.
    """
    from agent.config.dashscope_channel import is_token_plan_key
    from providers.credentials import dashscope_http_base

    if is_token_plan_key(secret):
        return dashscope_http_base(secret).rstrip("/")
    ws = str(workspace_id or "").strip()
    reg = str(region or "cn-beijing").strip() or "cn-beijing"
    if ws:
        return f"https://{ws}.{reg}.maas.aliyuncs.com/api/v1"
    return dashscope_http_base(secret).rstrip("/")


def rewrite_dashscope_api_url(url: str, inference_base: str) -> str:
    """Point a literal dashscope.aliyuncs.com API URL at the inference host."""
    text = str(url or "").strip()
    base = str(inference_base or "").rstrip("/")
    if not text or not base:
        return text
    for root in _DASHSCOPE_API_ROOTS:
        if text.startswith(root) and base != root:
            return base + text[len(root):]
    return text


def _channel_variables(row: dict[str, Any], secret: str) -> dict[str, str]:
    from providers.credentials import dashscope_http_base, resolve_wan_workspace

    extras = _as_dict(row.get("extras"))
    endpoint = str(row.get("endpoint") or "")
    payg = dashscope_http_base(secret).rstrip("/") if secret else ""
    ws, region = resolve_wan_workspace(
        config_workspace_id=str(extras.get("workspace_id") or row.get("workspace_id") or "")
    )
    if "{{workspace_id}}" in endpoint and not ws:
        raise ValueError(
            "未配置万相 WorkspaceId。请在插件「设置」填写业务空间 ID（与 API Key 同空间）"
        )
    region_s = region or "cn-beijing"
    return {
        "dashscope_base": payg,
        "inference_base": _inference_base(secret, ws, region_s),
        "workspace_id": ws,
        "region": region_s,
    }


def _require_voice(row: dict[str, Any], values: dict[str, str], media: str) -> None:
    if media != "tts":
        return
    for field in _ui_fields(row):
        if str(field.get("id") or "") == "voice" and field.get("required") and not str(values.get("voice") or "").strip():
            raise ValueError("请选择音色")


def _media_items(
    row: dict[str, Any],
    params: dict[str, Any],
    *,
    secret: str,
    model: str,
) -> list[dict[str, str]]:
    upload = _as_dict(_as_dict(row.get("extras")).get("upload"))
    if str(upload.get("mode") or "") != "dashscope_oss":
        return []
    items: list[dict[str, str]] = []
    for key in ("media", "reference_media"):
        raw = params.get(key)
        if not isinstance(raw, list):
            continue
        for item in raw:
            if not isinstance(item, dict):
                continue
            url = _hosted_media_url(item, upload, secret, model)
            if not url:
                continue
            kind = _item_kind(item)
            declared = str(item.get("type") or "").strip()
            if declared in {"", "image", "video", "audio"}:
                declared = {
                    "image": "reference_image",
                    "video": "reference_video",
                    "audio": "reference_audio",
                }.get(kind or "image", "reference_image")
            items.append({"type": declared, "url": url})
    return items


def _hosted_media_url(item: dict[str, Any], upload: dict[str, Any], secret: str, model: str) -> str:
    url = _url_for_item(item)
    if not url or url.startswith("file:"):
        asset = _asset_of(item)
        if isinstance(asset, dict):
            url = str(asset.get("file_path") or url)
    if _is_public_https(url):
        return url
    if str(upload.get("mode") or "") == "dashscope_oss":
        return _dashscope_oss_upload(url, secret, model, str(upload.get("policy_url") or ""))
    if _item_kind(item) == "image":
        return _public_image_url(url, "参考图", publish_temp_image)
    raise ValueError("参考素材需要公网 https 地址，本地文件无法直接提交")


def _dashscope_oss_upload(value: str, secret: str, model: str, policy_url: str) -> str:
    raw, filename = _bytes_of(value)
    policy = policy_url.strip() or "https://dashscope.aliyuncs.com/api/v1/uploads"
    if "{{" in policy:
        from providers.credentials import dashscope_http_base

        policy = policy.replace("{{dashscope_base}}", dashscope_http_base(secret).rstrip("/"))
    response = httpx.get(
        policy,
        headers={"Authorization": f"Bearer {secret}"},
        params={"action": "getPolicy", "model": model},
        timeout=60,
    )
    if response.status_code != 200:
        raise ValueError(f"获取上传凭证失败: {response.text[:180]}")
    payload = response.json()
    data = payload.get("data") if isinstance(payload, dict) else {}
    data = data if isinstance(data, dict) else {}
    key = f"{data.get('upload_dir')}/{filename}"
    uploaded = httpx.post(
        str(data.get("upload_host") or ""),
        files={
            "OSSAccessKeyId": (None, str(data.get("oss_access_key_id") or "")),
            "Signature": (None, str(data.get("signature") or "")),
            "policy": (None, str(data.get("policy") or "")),
            "x-oss-object-acl": (None, str(data.get("x_oss_object_acl") or "")),
            "x-oss-forbid-overwrite": (None, str(data.get("x_oss_forbid_overwrite") or "")),
            "key": (None, key),
            "success_action_status": (None, "200"),
            "file": (filename, raw),
        },
        timeout=180,
    )
    if uploaded.status_code != 200:
        raise ValueError(f"上传媒体失败: {uploaded.text[:180]}")
    return f"oss://{key}"


def _bytes_of(value: str) -> tuple[bytes, str]:
    text = str(value or "").strip()
    if text.lower().startswith("data:") and ";base64," in text.lower():
        raw, filename, _mime = _image_bytes(text)
        return raw, filename
    path = Path(text[5:]) if text.lower().startswith("file:") else Path(text)
    if path.is_file():
        return path.read_bytes(), path.name
    raise ValueError("无法读取本地素材")


def _ui_fields(row: dict[str, Any]) -> list[dict[str, Any]]:
    extras = _as_dict(row.get("extras"))
    raw = extras.get("ui_fields")
    if not isinstance(raw, list):
        return []
    return [item for item in raw if isinstance(item, dict)]


def _media_matches(row_media: str, wanted: str) -> bool:
    if wanted == "tts":
        return row_media in {"tts", "audio"}
    return row_media == wanted


def _secret_for(row: dict[str, Any]) -> str:
    slot = str(row.get("secret_slot") or "").strip()
    if not slot:
        return ""
    resolved = resolve_provider_api_key(slot)
    key = str(getattr(resolved, "api_key", "") or "").strip()
    if not key:
        raise ValueError(f"未配置密钥槽 {slot}，请到插件设置填写 API Key")
    return key


def _auth_headers(auth: dict[str, Any], has_slot: bool) -> dict[str, str]:
    kind = str(auth.get("type") or ("bearer" if has_slot else "none")).strip().lower()
    if kind in {"none", ""}:
        return {}
    header = str(auth.get("header") or "Authorization")
    prefix = auth.get("prefix")
    prefix_s = "Bearer " if prefix is None else str(prefix)
    return {header: f"{prefix_s}{{{{secret}}}}"}


def _poll_spec(task: dict[str, Any]) -> tuple[dict[str, Any], str]:
    create = _as_dict(task.get("create"))
    query = _as_dict(task.get("query"))
    method = str(query.get("method") or "GET").upper()
    if method != "GET":
        raise ValueError(f"任务查询暂只支持 GET，当前为 {method}")
    url = str(query.get("url") or "").strip()
    if not url:
        raise ValueError("模型未配置任务查询地址")
    param = str(query.get("task_id_param") or "task_id").strip() or "task_id"
    if "{{" not in url:
        joiner = "&" if "?" in url else "?"
        url = f"{url}{joiner}{param}={{{{task_id}}}}"
    statuses = _as_dict(query.get("statuses"))
    done = _status_list(statuses.get("success"))
    fail = _status_list(statuses.get("failed"))
    if not done:
        raise ValueError("模型未配置任务成功状态（task.query.statuses.success）")
    try:
        interval = max(1, int(query.get("interval_sec") or 3))
    except (TypeError, ValueError):
        interval = 3
    poll = {
        "task_id_path": str(create.get("task_id_path") or "data.task_id"),
        "url": url,
        "status_path": str(query.get("status_path") or "status"),
        "done_values": done,
        "fail_values": fail,
        "result_path": str(query.get("output_url_path") or query.get("result_path") or ""),
        "interval_sec": interval,
    }
    if not poll["result_path"]:
        raise ValueError("模型未配置结果地址（task.query.output_url_path）")
    return poll, url


def _status_list(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(item) for item in value if str(item).strip()]
    if value is None or str(value).strip() == "":
        return []
    return [str(value)]


def _hosts_for(urls: list[str]) -> list[str]:
    hosts: list[str] = []
    seen: set[str] = set()
    for url in urls:
        host = (urlparse(str(url or "")).hostname or "").strip().lower()
        if not host:
            continue
        for item in (host, _parent_domain(host)):
            if item and item not in seen:
                seen.add(item)
                hosts.append(item)
    return hosts


def _parent_domain(host: str) -> str:
    labels = [part for part in host.split(".") if part]
    if len(labels) <= 2:
        return host
    if len(labels) >= 3 and labels[-1] == "cn" and labels[-2] in {"com", "net", "org", "gov"}:
        return ".".join(labels[-3:])
    return ".".join(labels[-2:])


def _overlay(
    node: Any,
    values: dict[str, str],
    known: set[str],
    bool_ids: set[str],
    number_ids: set[str],
) -> Any:
    if isinstance(node, dict):
        out: dict[str, Any] = {}
        for key, value in node.items():
            raw = values.get(key)
            if key in known and raw not in (None, "") and not isinstance(value, (dict, list)):
                out[key] = _coerce(key, raw, bool_ids, number_ids)
            else:
                out[key] = _overlay(value, values, known, bool_ids, number_ids)
        return out
    if isinstance(node, list):
        return [_overlay(item, values, known, bool_ids, number_ids) for item in node]
    return node


def _alias_enabled(node: Any, values: dict[str, str]) -> None:
    if isinstance(node, dict):
        for key, child in node.items():
            flag = f"{key}_enabled"
            raw = values.get(flag)
            if (
                raw not in (None, "")
                and isinstance(child, dict)
                and "enabled" in child
                and not isinstance(child.get("enabled"), (dict, list))
            ):
                child["enabled"] = _as_bool(raw)
            else:
                _alias_enabled(child, values)
        return
    if isinstance(node, list):
        for item in node:
            _alias_enabled(item, values)


def _numeric_field_ids(ui_fields: list[dict[str, Any]]) -> set[str]:
    """Number inputs, and selects whose options are numeric, stay numbers in the body."""
    ids: set[str] = set()
    for field in ui_fields:
        fid = str(field.get("id") or "").strip()
        if not fid:
            continue
        kind = str(field.get("type") or "").strip().lower()
        if kind == "number":
            ids.add(fid)
            continue
        if kind != "select":
            continue
        options = field.get("options")
        if not isinstance(options, list):
            continue
        for item in options:
            raw = item.get("value") if isinstance(item, dict) else item
            if isinstance(raw, bool):
                continue
            if isinstance(raw, (int, float)):
                ids.add(fid)
                break
            text = str(raw or "").strip()
            if text and text.lstrip("-").replace(".", "", 1).isdigit():
                ids.add(fid)
                break
    return ids


def _coerce(key: str, raw: str, bool_ids: set[str], number_ids: set[str]) -> Any:
    if key in bool_ids:
        return _as_bool(raw)
    if key in number_ids:
        text = str(raw).strip()
        try:
            return float(text) if "." in text else int(text)
        except ValueError:
            return raw
    return raw


def _as_bool(value: str) -> bool:
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def _role_image_urls(
    params: dict[str, Any],
    publisher: Callable[[bytes, str, str], str],
) -> list[tuple[str, str]]:
    paired: list[tuple[str, str]] = []
    for key in ("reference_media", "media"):
        raw = params.get(key)
        if not isinstance(raw, list):
            continue
        for item in raw:
            if not isinstance(item, dict):
                continue
            kind = _item_kind(item)
            if kind and kind != "image":
                continue
            url = _url_for_item(item)
            if not url or url.startswith("file:"):
                continue
            if not _is_public_https(url):
                url = _public_image_url(url, "参考图", publisher)
            paired.append((str(item.get("role") or "").strip(), url))
    return paired


def _urls_for(params: dict[str, Any], wanted: str) -> list[str]:
    items: list[dict[str, Any]] = []
    for key in ("reference_media", "media"):
        raw = params.get(key)
        if isinstance(raw, list):
            items.extend(item for item in raw if isinstance(item, dict))
    urls: list[str] = []
    for item in items:
        kind = _item_kind(item)
        if kind and kind != wanted:
            continue
        url = _url_for_item(item)
        if url:
            urls.append(url)
    return urls


def _item_kind(item: dict[str, Any]) -> str:
    raw = str(
        item.get("media_kind") or item.get("mediaKind") or item.get("kind") or item.get("type") or ""
    ).strip().lower()
    if "audio" in raw:
        return "audio"
    if "video" in raw and "image" not in raw:
        return "video"
    if raw:
        return "image"
    return ""


def _url_for_item(item: dict[str, Any]) -> str:
    url = str(item.get("url") or "").strip()
    if _is_public_https(url):
        return url
    asset = _asset_of(item)
    if asset:
        resolved = _ref_from_asset(asset)
        if resolved:
            return resolved
    return url


def _asset_of(item: dict[str, Any]) -> dict[str, Any] | None:
    raw = item.get("asset_id") if item.get("asset_id") not in (None, "") else item.get("assetId")
    if raw in (None, ""):
        return None
    try:
        asset_id = int(raw)
    except (TypeError, ValueError):
        return None
    if asset_id <= 0:
        return None
    asset = get_asset(asset_id)
    return asset if isinstance(asset, dict) else None


def _public_image_url(
    value: str,
    label: str,
    publisher: Callable[[bytes, str, str], str],
) -> str:
    try:
        raw, filename, mime = _image_bytes(value)
    except ValueError as exc:
        raise ValueError(f"{label}：{exc}") from exc
    hosted = str(publisher(raw, filename, mime) or "").strip()
    if not _is_public_https(hosted):
        raise ValueError(f"{label}上传后没有得到公网 https 地址")
    return hosted


def _image_bytes(value: str) -> tuple[bytes, str, str]:
    text = value.strip()
    lower = text.lower()
    if lower.startswith("data:") and ";base64," in lower:
        header, payload = text.split(",", 1)
        mime = "image/jpeg"
        if "image/png" in header.lower():
            mime = "image/png"
        elif "image/webp" in header.lower():
            mime = "image/webp"
        raw = base64.b64decode(payload, validate=False)
        if not raw:
            raise ValueError("图片内容为空")
        ext = {"image/png": "png", "image/webp": "webp"}.get(mime, "jpg")
        return raw, f"ref.{ext}", mime
    raise ValueError("当前素材不是公网 https 图片，也无法读取本地文件")


def publish_temp_image(raw: bytes, filename: str, mime: str) -> str:
    """Host a local image where a non-DashScope API can fetch it.

    Bailian's temporary upload returns ``oss://`` with a private ACL. Only
    DashScope can read it, and only with ``X-DashScope-OssResourceResolve``.
    Kling and other https callers still need a public image host.
    """
    errors: list[str] = []
    for upload in (_upload_picui, _upload_litterbox, _upload_tmpfiles):
        try:
            return upload(raw, filename, mime)
        except Exception as exc:  # noqa: BLE001
            errors.append(_short_upload_error(exc))
    detail = "；".join(item for item in errors if item) or "未知错误"
    raise ValueError(f"参考图上传失败，远端只要公网图片地址：{detail}")


def _short_upload_error(exc: Exception) -> str:
    text = str(exc).strip().replace("\n", " ")
    if "10054" in text or "10060" in text or "Connection reset" in text or "timed out" in text.lower():
        return "图床连接失败"
    if len(text) > 80:
        return text[:80]
    return text or "上传失败"


def _upload_picui(raw: bytes, filename: str, mime: str) -> str:
    response = httpx.post(
        "https://www.picui.cn/api/v1/upload",
        headers={"Accept": "application/json"},
        data={"permission": "1"},
        files={"file": (filename, raw, mime or "image/jpeg")},
        timeout=httpx.Timeout(15.0, read=45.0),
    )
    try:
        payload = response.json()
    except json.JSONDecodeError:
        payload = None
    if response.status_code >= 400:
        message = ""
        if isinstance(payload, dict):
            message = str(payload.get("message") or "").strip()
        raise ValueError(message or f"图床返回 {response.status_code}")
    return _picui_url(payload)


def _picui_url(payload: Any) -> str:
    body = payload if isinstance(payload, dict) else {}
    if not body or body.get("status") is False:
        message = str(body.get("message") or "").strip()
        raise ValueError(message or "图床拒绝上传")
    data_raw = body.get("data")
    data = data_raw if isinstance(data_raw, dict) else {}
    links_raw = data.get("links")
    links = links_raw if isinstance(links_raw, dict) else {}
    url = str(links.get("url") or "").strip()
    if not url.startswith("https://"):
        raise ValueError("图床没有返回图片地址")
    return url


def _upload_litterbox(raw: bytes, filename: str, mime: str) -> str:
    response = httpx.post(
        "https://litterbox.catbox.moe/resources/internals/api.php",
        data={"reqtype": "fileupload", "time": "1h"},
        files={"fileToUpload": (filename, raw, mime or "image/jpeg")},
        timeout=60,
    )
    text = (response.text or "").strip().split()[0] if (response.text or "").strip() else ""
    if response.status_code >= 400 or not text.startswith("https://"):
        raise ValueError(f"临时图床返回 {response.status_code}")
    return text


def _upload_tmpfiles(raw: bytes, filename: str, mime: str) -> str:
    response = httpx.post(
        "https://tmpfiles.org/api/v1/upload",
        files={"file": (filename, raw, mime or "image/jpeg")},
        timeout=60,
    )
    payload = response.json()
    data = payload.get("data") if isinstance(payload, dict) else None
    url = str(data.get("url") or "") if isinstance(data, dict) else ""
    if response.status_code >= 400 or not url.startswith("https://"):
        raise ValueError(f"临时图床返回 {response.status_code}")
    parsed = urlparse(url)
    if (parsed.hostname or "").endswith("tmpfiles.org") and "/dl/" not in parsed.path:
        url = f"{parsed.scheme}://{parsed.netloc}/dl{parsed.path}"
    return url


def _is_public_https(url: str) -> bool:
    parsed = urlparse(url)
    if parsed.scheme.lower() != "https":
        return False
    host = (parsed.hostname or "").strip().lower()
    if not host or host in {"localhost", "127.0.0.1", "::1"}:
        return False
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return True
    return not (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved)


def _timeout(row: dict[str, Any]) -> int:
    extras = _as_dict(row.get("extras"))
    try:
        return max(30, int(extras.get("timeout_sec") or 600))
    except (TypeError, ValueError):
        return 600


def _fail(
    params: dict[str, Any],
    media: str,
    message: str,
    progress: Callable[[int, str], None],
    *,
    external_task_id: str = "",
) -> dict[str, Any]:
    progress(100, f"失败：{message}")
    fields: dict[str, Any] = {
        "status": "failed",
        "error_message": message,
        "prompt_used": str(params.get("prompt") or ""),
    }
    task_id = str(external_task_id or "").strip()
    if task_id:
        fields["external_task_id"] = task_id
    _write_history(params, media, **fields)
    out: dict[str, Any] = {
        "ok": False,
        "status": "failed",
        "message": message,
        "errors": [message],
    }
    if task_id:
        out["remote_task_id"] = task_id
    return out


def _write_history(params: dict[str, Any], media: str, **fields: Any) -> int | None:
    raw = params.get("history_task_id")
    if raw in (None, ""):
        raw = params.get("task_row_id")
    payload = {
        "module": _MEDIA_MODULE.get(media, media),
        **fields,
    }
    canvas_id = params.get("canvas_id")
    node_id = params.get("canvas_node_id")
    if canvas_id not in (None, ""):
        payload["canvas_id"] = canvas_id
    if node_id not in (None, ""):
        payload["canvas_node_id"] = str(node_id)
    try:
        history_id = int(raw) if raw not in (None, "") else 0
    except (TypeError, ValueError):
        history_id = 0
    if history_id > 0:
        update_task(history_id, **payload)
        return history_id
    if payload.get("status") == "done":
        return int(insert_task(**payload))
    return None
