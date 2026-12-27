"""RunningHub runtime Job ops (upload / submit / query / cancel)."""
from __future__ import annotations

import base64
import mimetypes
import time
from pathlib import Path
from typing import Any, Callable

from extensions.paths import plugin_files_dir
from providers import runninghub_client as rh
from storage import get_asset

from job_common import (
    PLUGIN_NAME,
    _build_asset_generation,
    _insert_probed_asset,
    _rh_saved_file_is_usable,
    _save_rh_output,
)

from media_types import MODEL_IMAGE_MAX_EDGE, bytes_for_model_media

RH_IMAGE_MAX_EDGE = MODEL_IMAGE_MAX_EDGE


def _parse_library_asset_id(url: str) -> int | None:
    raw = str(url or "").strip()
    if not raw or "asset_id=" not in raw:
        return None
    from urllib.parse import parse_qs, urlparse

    parsed = urlparse(raw if "://" in raw else f"http://local.invalid{raw}")
    try:
        aid = int((parse_qs(parsed.query).get("asset_id") or [""])[0])
    except (TypeError, ValueError):
        return None
    return aid if aid > 0 else None


def _bytes_for_rh_image(path: Path, *, filename: str, mime: str) -> tuple[bytes, str, str]:
    try:
        return bytes_for_model_media(path, filename=filename, mime=mime)
    except ValueError as exc:
        raise rh.RunningHubError(str(exc), code="bad_request") from exc


def _effective_rh_asset_id(params: dict[str, Any]) -> int | None:
    raw = params.get("asset_id")
    if raw not in (None, ""):
        try:
            aid = int(raw)
        except (TypeError, ValueError):
            aid = 0
        if aid > 0:
            return aid
    return _parse_library_asset_id(str(params.get("url") or ""))


def _resolve_linked_origin(asset: dict[str, Any]) -> Path | None:
    try:
        from asset_link import resolve_fs_asset_path
    except ImportError:  # Job vs package import
        from extensions.user.fashion_studio.asset_link import resolve_fs_asset_path

    return resolve_fs_asset_path(asset)


def _resolve_rh_upload_file(params: dict[str, Any]) -> tuple[Path, dict[str, Any]]:
    asset_id = _effective_rh_asset_id(params)
    url = str(params.get("url") or "").strip()
    if asset_id is not None:
        asset = get_asset(asset_id)
        if not asset:
            raise rh.RunningHubError(f"素材不存在: {asset_id}")
        path = _resolve_linked_origin(asset)
        if path is None or not path.is_file():
            raise rh.RunningHubError(
                f"源文件不可用: {asset.get('origin_path') or asset.get('file_path')}",
                code="not_found",
            )
        return path, asset
    if not url:
        raise rh.RunningHubError("url 或 asset_id 必填")
    path = Path(url)
    if not path.is_file():
        path = plugin_files_dir(PLUGIN_NAME) / Path(url).name
    if not path.is_file():
        raise rh.RunningHubError(f"本地文件不存在: {path}", code="not_found")
    return path, {"filename": path.name}


def _persist_rh_outputs(
    q: dict[str, Any],
    *,
    provider: str = "runninghub",
    params: dict[str, Any] | None = None,
) -> tuple[list[int], list[str], list[str]]:
    local_urls: list[str] = []
    local_asset_ids: list[int] = []
    media_kinds: list[str] = []
    job_params = params or {}
    pending: list[tuple[str, str, str, str]] = []
    for remote in q.get("urls") or []:
        saved = _save_rh_output(str(remote), canvas_id=job_params.get("canvas_id"))
        if saved is None:
            continue
        fname, fpath, kind = saved
        if not _rh_saved_file_is_usable(fpath):
            try:
                Path(fpath).unlink(missing_ok=True)
            except OSError:
                pass
            continue
        pending.append((str(remote), fname, fpath, kind))

    keep_urls = {
        url
        for url, _kind in rh.drop_audio_companion_images(
            [(remote, kind) for remote, _fname, _fpath, kind in pending]
        )
    }
    for remote, fname, fpath, kind in pending:
        if remote not in keep_urls:
            try:
                Path(fpath).unlink(missing_ok=True)
            except OSError:
                pass
            continue
        mime = mimetypes.guess_type(fname)[0]
        if not mime:
            mime = (
                "video/mp4"
                if kind == "video"
                else "audio/mpeg"
                if kind == "audio"
                else "image/png"
            )
        abs_path = str(Path(fpath).resolve())
        aid = _insert_probed_asset(
            local_path=fpath,
            filename=fname,
            file_path=abs_path,
            source="ai_generated",
            mime_type=mime,
            ai_metadata=_build_asset_generation(
                job_params,
                node_type=str(job_params.get("node_type") or "runninghub"),
                prompt=str(job_params.get("prompt") or ""),
                params_snap={
                    "provider": provider,
                    "webappId": job_params.get("webapp_id")
                    or job_params.get("webappId"),
                },
                remote_url=str(remote),
                media_kind=kind,
                tags=["ai_generated", kind, "runninghub"],
                provider=provider,
            ),
        )
        local_urls.append(abs_path)
        local_asset_ids.append(aid)
        media_kinds.append(kind)
    return local_asset_ids, local_urls, media_kinds


def is_standard_api(params: dict[str, Any] | None) -> bool:
    raw = params if isinstance(params, dict) else {}
    kind = str(raw.get("apiKind") or raw.get("api_kind") or "").strip().lower()
    if kind == "standard":
        return True
    return bool(str(raw.get("apiEndpoint") or raw.get("api_endpoint") or "").strip())


def upload_asset_by_id(asset_id: int, *, standard: bool = False) -> str:
    """Upload a library asset. AI apps return fileName; standard models return download_url."""
    from media_types import resolve_upload_meta

    path, asset = _resolve_rh_upload_file({"asset_id": int(asset_id)})
    mime, fname = resolve_upload_meta(
        asset, path_name=str(asset.get("filename") or path.name)
    )
    raw, fname, mime = _bytes_for_rh_image(path, filename=fname, mime=mime)
    out = (
        rh.upload_bytes_v2(raw, filename=fname, mime=mime)
        if standard
        else rh.upload_bytes(raw, filename=fname, mime=mime)
    )
    name = str(out.get("download_url") or out.get("fileName") or "").strip()
    if not name:
        raise rh.RunningHubError(
            "RH upload 未返回 download_url" if standard else "RH upload 未返回 fileName"
        )
    return name


_RH_DONE = frozenset({"SUCCESS", "SUCCEEDED", "DONE", "0"})
_RH_FAIL = frozenset({"FAILED", "FAIL", "ERROR", "CANCELLED", "CANCELED", "CANCEL"})


def _stamp_rh_task(params: dict[str, Any], task_id: str) -> None:
    cid = params.get("canvas_id")
    nid = str(params.get("canvas_node_id") or "").strip()
    if cid in (None, "") or not nid or not task_id:
        return
    try:
        from canvas_ops import merge_node_data

        merge_node_data(
            int(cid),
            nid,
            {"taskId": task_id, "remoteTaskId": task_id},
        )
    except Exception:
        return


def _write_rh_node_result(
    params: dict[str, Any],
    *,
    asset_ids: list[int],
    urls: list[str],
    kinds: list[str],
    status: str = "done",
    error: str = "",
) -> None:
    cid = params.get("canvas_id")
    nid = str(params.get("canvas_node_id") or "").strip()
    if cid in (None, "") or not nid:
        return
    try:
        canvas_id = int(cid)
    except (TypeError, ValueError):
        return
    try:
        from canvas_ops import apply_generation_result_to_node, load_flow, merge_node_data

        if status != "done":
            merge_node_data(
                canvas_id,
                nid,
                {
                    "status": status,
                    "runStatus": status,
                    "errorMessage": error,
                },
            )
            return
        doc, _row = load_flow(canvas_id)
        node = next(
            (n for n in doc.get("nodes") or [] if str(n.get("id") or "") == nid),
            None,
        )
        raw_data = node.get("data") if isinstance(node, dict) else None
        data = raw_data if isinstance(raw_data, dict) else {}
        batch_id = str(data.get("batchLookSourceId") or "").strip()
        if batch_id:
            import look_ops

            look_ops.align_batch_children(canvas_id, batch_id)
        aid = asset_ids[0] if asset_ids else None
        apply_generation_result_to_node(
            canvas_id,
            nid,
            result_url=urls[0] if urls else None,
            result_media_kind=kinds[0] if kinds else None,
            result_asset_id=aid,
            status="done",
        )
    except Exception:
        return


def _remember_rh_history(params: dict[str, Any], task_id: str) -> int | None:
    try:
        from storage import insert_task

        webapp_id = str(params.get("webappId") or params.get("webapp_id") or "").strip()
        if is_standard_api(params):
            endpoint = str(params.get("apiEndpoint") or params.get("api_endpoint") or "").strip()
            if endpoint:
                webapp_id = f"std:{endpoint}"
        return int(
            insert_task(
                module="runninghub",
                status="running",
                provider="runninghub",
                external_task_id=task_id,
                canvas_id=str(params.get("canvas_id") or "") or None,
                canvas_node_id=str(params.get("canvas_node_id") or "") or None,
                webapp_id=webapp_id or None,
                prompt_used=str(params.get("prompt") or "") or None,
            )
        )
    except Exception:
        return None


def _observe_rh_until_done(
    params: dict[str, Any],
    task_id: str,
    progress: Callable[[int, str], None],
    *,
    query: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Poll RH, save files into the library, and paint the canvas node."""
    if not task_id:
        progress(100, "失败")
        return {"ok": False, "status": "failed", "message": "RH submit 未返回 taskId"}
    history_id = _remember_rh_history(params, task_id)
    if history_id and params.get("canvas_id") not in (None, "") and params.get("canvas_node_id"):
        try:
            from canvas_ops import merge_node_data

            merge_node_data(
                int(params["canvas_id"]),
                str(params["canvas_node_id"]),
                {"historyTaskId": history_id, "taskId": task_id, "remoteTaskId": task_id},
            )
        except Exception:
            pass
    last_error = ""
    query_task = query or rh.query_task
    for attempt in range(480):
        try:
            q = query_task(task_id)
        except Exception as exc:  # noqa: BLE001
            last_error = str(exc)
            progress(min(90, 5 + attempt // 8), "查询失败，重试")
            time.sleep(3)
            continue
        rh_status = str(q.get("status") or "").strip().upper()
        if rh_status in _RH_DONE:
            ids, urls, kinds = _persist_rh_outputs(q, params=params)
            _write_rh_node_result(params, asset_ids=ids, urls=urls, kinds=kinds)
            if history_id:
                try:
                    from storage import update_task

                    update_task(
                        history_id,
                        status="done",
                        output_asset_ids=ids,
                        error_message="",
                    )
                except Exception:
                    pass
            progress(100, "完成")
            preview_url = ""
            if ids:
                try:
                    from library_paths import preview_url_for_asset

                    preview_url = preview_url_for_asset(int(ids[0]))
                except Exception:
                    preview_url = ""
            return {
                "ok": True,
                "status": "success",
                "taskId": task_id,
                "asset_ids": ids,
                "output_asset_ids": ids,
                "urls": urls,
                "preview_url": preview_url,
                "media_kinds": kinds,
            }
        if rh_status in _RH_FAIL:
            err = str(q.get("failReason") or q.get("message") or "RunningHub 任务失败")
            _write_rh_node_result(
                params, asset_ids=[], urls=[], kinds=[], status="failed", error=err
            )
            if history_id:
                try:
                    from storage import update_task

                    update_task(history_id, status="failed", error_message=err)
                except Exception:
                    pass
            progress(100, "失败")
            return {"ok": False, "status": "failed", "message": err, "taskId": task_id}
        progress(min(90, 10 + attempt // 8), rh_status or "等待")
        time.sleep(3)
    err = last_error or "RunningHub 等待超时"
    _write_rh_node_result(
        params, asset_ids=[], urls=[], kinds=[], status="failed", error=err
    )
    progress(100, "失败")
    return {"ok": False, "status": "failed", "message": err, "taskId": task_id}


def dispatch_rh_ops(
    op: str,
    params: dict[str, Any],
    progress: Callable[[int, str], None],
) -> dict[str, Any] | None:
    # ---- RunningHub MVP ----

    if op == "rh_status":
        progress(100, "完成")
        return {
            "ok": True,
            "status": "success",
            "api_key_env": rh.API_KEY_ENV,
            "api_key_configured": rh.api_key_configured(),
            "site": "cn",
            "base_url": rh.RH_BASE,
        }

    if op == "rh_app_info":
        try:
            info = rh.fetch_app_info(str(params.get("webappId") or params.get("webapp_id") or ""))
        except rh.RunningHubError as e:
            progress(100, "失败")
            return {"ok": False, "status": "failed", "message": str(e), "code": e.code}
        except Exception as e:  # noqa: BLE001
            progress(100, "失败")
            return {"ok": False, "status": "failed", "message": str(e)}
        progress(100, "已获取应用信息")
        return {"ok": True, "status": "success", "appInfo": info}

    if op == "rh_upload_asset":
        try:
            from media_types import resolve_upload_meta

            url = str(params.get("url") or "").strip()
            standard = is_standard_api(params)
            upload_raw = rh.upload_bytes_v2 if standard else rh.upload_bytes
            if _effective_rh_asset_id(params) is None and url.startswith("http"):
                out = rh.upload_remote_url_v2(url) if standard else rh.upload_remote_url(url)
            elif _effective_rh_asset_id(params) is None and url.startswith("data:"):
                header, b64 = url.split(",", 1)
                mime, fname = resolve_upload_meta(data_header=header)
                out = upload_raw(base64.b64decode(b64), filename=fname, mime=mime)
            else:
                aid = _effective_rh_asset_id(params)
                if aid is not None:
                    uploaded = upload_asset_by_id(int(aid), standard=standard)
                    out = (
                        {"fileName": uploaded, "download_url": uploaded}
                        if standard
                        else {"fileName": uploaded}
                    )
                else:
                    path, asset = _resolve_rh_upload_file(params)
                    mime, fname = resolve_upload_meta(
                        asset, path_name=str(asset.get("filename") or path.name)
                    )
                    raw, fname, mime = _bytes_for_rh_image(path, filename=fname, mime=mime)
                    out = upload_raw(raw, filename=fname, mime=mime)
        except rh.RunningHubError as e:
            progress(100, "失败")
            return {"ok": False, "status": "failed", "message": str(e), "code": e.code}
        except Exception as e:  # noqa: BLE001
            progress(100, "失败")
            return {"ok": False, "status": "failed", "message": str(e)}
        progress(100, "上传完成")
        return {"ok": True, "status": "success", **out}

    if op in {"rh_submit", "rh_generate"}:
        try:
            node_info = params.get("nodeInfoList") or params.get("node_info_list") or []
            if not isinstance(node_info, list):
                node_info = []
            node_info_dicts = [x for x in node_info if isinstance(x, dict)]
            if is_standard_api(params):
                endpoint = str(params.get("apiEndpoint") or params.get("api_endpoint") or "").strip()
                out = rh.submit_standard_model(
                    endpoint,
                    rh.standard_payload_from_node_info(node_info_dicts),
                )
            else:
                out = rh.submit_task(
                    webapp_id=str(params.get("webappId") or params.get("webapp_id") or ""),
                    node_info_list=node_info_dicts,
                    instance_type=str(params.get("instanceType") or "").strip() or None,
                )
        except rh.RunningHubError as e:
            progress(100, "失败")
            return {"ok": False, "status": "failed", "message": str(e), "code": e.code}
        except Exception as e:  # noqa: BLE001
            progress(100, "失败")
            return {"ok": False, "status": "failed", "message": str(e)}
        task_id = str(out.get("taskId") or "").strip()
        _stamp_rh_task(params, task_id)
        if op == "rh_generate":
            query = rh.query_standard_task if is_standard_api(params) else None
            return _observe_rh_until_done(params, task_id, progress, query=query)
        progress(100, "已提交")
        return {"ok": True, "status": "success", **out}

    if op == "rh_query":
        try:
            task_id = str(params.get("taskId") or params.get("task_id") or "")
            q = (
                rh.query_standard_task(task_id)
                if is_standard_api(params)
                else rh.query_task(task_id)
            )
            local_urls: list[str] = []
            local_asset_ids: list[int] = []
            media_kinds: list[str] = []
            rh_st = str(q.get("status") or "").strip().upper()
            if rh_st in {"SUCCESS", "SUCCEEDED", "DONE", "0"}:
                ids, urls, kinds = _persist_rh_outputs(q, params=params)
                local_asset_ids.extend(ids)
                local_urls.extend(urls)
                media_kinds.extend(kinds)
            progress(100, str(q.get("status") or "query"))
            return {
                "ok": True,
                "status": "success",
                "rh_status": q.get("status"),
                "code": q.get("code"),
                "urls": local_urls or q.get("urls") or [],
                "remote_urls": q.get("urls") or [],
                "media_kinds": media_kinds,
                "texts": q.get("texts") or [],
                "failReason": q.get("failReason"),
                "asset_ids": local_asset_ids,
                "taskId": q.get("taskId"),
                "site": q.get("site"),
            }
        except rh.RunningHubError as e:
            progress(100, "失败")
            return {"ok": False, "status": "failed", "message": str(e), "code": e.code}
        except Exception as e:  # noqa: BLE001
            progress(100, "失败")
            return {"ok": False, "status": "failed", "message": str(e)}

    if op == "rh_cancel":
        try:
            out = rh.cancel_task(str(params.get("taskId") or params.get("task_id") or ""))
        except rh.RunningHubError as e:
            progress(100, "失败")
            return {"ok": False, "status": "failed", "message": str(e), "code": e.code}
        except Exception as e:  # noqa: BLE001
            progress(100, "失败")
            return {"ok": False, "status": "failed", "message": str(e)}
        progress(100, "已取消")
        return {"ok": True, "status": "success", **out}

    return None
