"""Prompt template + RunningHub market catalog Job ops."""
from __future__ import annotations

from typing import Any, Callable

from storage import (
    delete_prompt_category,
    delete_prompt_template,
    delete_rh_app,
    delete_rh_category,
    ensure_builtin_templates,
    export_rh_market,
    get_rh_app,
    get_template,
    import_rh_market,
    list_prompt_categories,
    list_rh_apps,
    list_rh_categories,
    list_templates,
    reorder_rh_apps,
    reorder_rh_categories,
    restore_prompt_template,
    unhide_prompt_template,
    upsert_prompt_category,
    upsert_prompt_template,
    upsert_rh_app,
    upsert_rh_category,
    _new_rh_id,
)

from job_common import _as_list, _as_node_info_json, _parse_task_row_id


def dispatch_prompt_ops(
    op: str,
    params: dict[str, Any],
    progress: Callable[[int, str], None],
) -> dict[str, Any] | None:
    if op == "seed_templates":
        n = ensure_builtin_templates()
        progress(100, "模板已就绪")
        return {
            "ok": True,
            "status": "success",
            "message": "templates seeded",
            "added": n,
            "row_count": n,
        }

    # ---- 提示词模板 CRUD ----
    if op == "list_prompt_categories":
        kind = params.get("kind")
        kind_s = str(kind).strip() if kind else None
        rows = list_prompt_categories(kind=kind_s)
        progress(100, "完成")
        return {"ok": True, "status": "success", "categories": rows, "row_count": len(rows)}

    if op == "upsert_prompt_category":
        cid = upsert_prompt_category(
            category_id=str(params.get("id") or params.get("category_id") or ""),
            kind=str(params.get("kind") or "image"),
            label_zh=str(params.get("label_zh") or params.get("labelZh") or ""),
            label_en=str(params.get("label_en") or params.get("labelEn") or ""),
            description_zh=str(params.get("description_zh") or ""),
            description_en=str(params.get("description_en") or ""),
            sort_order=int(params.get("sort_order") or 0),
            is_builtin=int(params.get("is_builtin") or 0),
        )
        progress(100, "已保存分类")
        return {"ok": True, "status": "success", "id": cid}

    if op == "delete_prompt_category":
        try:
            ok = delete_prompt_category(str(params.get("id") or params.get("category_id") or ""))
        except ValueError as e:
            progress(100, "失败")
            return {"ok": False, "status": "failed", "message": str(e)}
        progress(100, "完成")
        return {"ok": ok, "status": "success" if ok else "failed"}

    if op == "list_prompt_templates":
        rows = list_templates(
            module=str(params["module"]).strip() if params.get("module") else None,
            kind=str(params["kind"]).strip() if params.get("kind") else None,
            category_id=str(params["category_id"]).strip() if params.get("category_id") else None,
            include_hidden=bool(params.get("include_hidden")),
            source=str(params["source"]).strip() if params.get("source") else None,
        )
        q = str(params.get("q") or params.get("search") or "").strip().lower()
        if q:
            rows = [
                r
                for r in rows
                if q in str(r.get("title_zh") or "").lower()
                or q in str(r.get("prompt_zh") or "").lower()
                or q in str(r.get("title_en") or "").lower()
            ]
        limit = params.get("limit")
        if limit is not None:
            try:
                rows = rows[: max(1, min(int(limit), 5000))]
            except (TypeError, ValueError):
                pass
        progress(100, "完成")
        return {"ok": True, "status": "success", "templates": rows, "row_count": len(rows)}

    # 一次 Job 返回分类+模板（避免前端并行 startJob 触发单飞 Busy）
    if op == "list_prompt_library":
        kind = str(params["kind"]).strip() if params.get("kind") else None
        cats = list_prompt_categories(kind=kind)
        rows = list_templates(
            kind=kind,
            include_hidden=bool(params.get("include_hidden")),
            source=str(params["source"]).strip() if params.get("source") else None,
        )
        limit = params.get("limit")
        if limit is not None:
            try:
                rows = rows[: max(1, min(int(limit), 5000))]
            except (TypeError, ValueError):
                pass
        progress(100, "完成")
        return {
            "ok": True,
            "status": "success",
            "categories": cats,
            "templates": rows,
            "row_count": len(rows),
        }

    if op == "upsert_prompt_template":
        try:
            tid_i = _parse_task_row_id(params, "id", "template_id")
            tags = _as_list(params.get("tags"))
            attachments = _as_list(params.get("attachments"))
            row = upsert_prompt_template(
                template_id=tid_i,
                kind=str(params.get("kind") or "image"),
                category_id=str(params.get("category_id") or "") or None,
                title_zh=str(params.get("title_zh") or params.get("name") or ""),
                title_en=str(params.get("title_en") or ""),
                description_zh=str(params.get("description_zh") or ""),
                description_en=str(params.get("description_en") or ""),
                prompt_zh=str(params.get("prompt_zh") or params.get("prompt_template") or ""),
                prompt_en=str(params.get("prompt_en") or ""),
                negative_zh=str(params.get("negative_zh") or ""),
                negative_en=str(params.get("negative_en") or ""),
                tags=[str(t) for t in tags],
                attachments=[a for a in attachments if isinstance(a, dict)],
                module=str(params.get("module") or "edit"),
            )
        except (ValueError, TypeError) as e:
            progress(100, "失败")
            return {"ok": False, "status": "failed", "message": str(e)}
        progress(100, "已保存模板")
        return {"ok": True, "status": "success", "template": row}

    if op == "delete_prompt_template":
        tid = _parse_task_row_id(params, "id", "template_id")
        if tid is None:
            progress(100, "失败")
            return {"ok": False, "status": "failed", "message": "id 无效"}
        out = delete_prompt_template(tid)
        progress(100, "完成")
        return {"ok": bool(out.get("ok")), "status": "success", **out}

    if op == "restore_prompt_template":
        tid = _parse_task_row_id(params, "id", "template_id")
        if tid is None:
            progress(100, "失败")
            return {"ok": False, "status": "failed", "message": "id 无效"}
        try:
            row = restore_prompt_template(tid)
        except (TypeError, ValueError) as e:
            progress(100, "失败")
            return {"ok": False, "status": "failed", "message": str(e)}
        progress(100, "已还原默认")
        return {"ok": True, "status": "success", "template": row}

    if op == "unhide_prompt_template":
        tid = _parse_task_row_id(params, "id", "template_id")
        if tid is None:
            return {"ok": False, "status": "failed", "message": "id 无效"}
        ok = unhide_prompt_template(tid)
        progress(100, "完成")
        return {"ok": ok, "status": "success" if ok else "failed"}

    if op == "get_prompt_template":
        tid = _parse_task_row_id(params, "id", "template_id")
        if tid is None:
            return {"ok": False, "status": "failed", "message": "id 无效"}
        row = get_template(tid)
        progress(100, "完成")
        return {
            "ok": bool(row),
            "status": "success" if row else "failed",
            "template": row,
        }
    return None


def dispatch_rh_catalog_ops(
    op: str,
    params: dict[str, Any],
    progress: Callable[[int, str], None],
) -> dict[str, Any] | None:
    if op == "list_rh_categories":
        rows = list_rh_categories()
        progress(100, "完成")
        return {"ok": True, "status": "success", "categories": rows, "row_count": len(rows)}

    if op == "upsert_rh_category":
        try:
            row = upsert_rh_category(
                category_id=str(params.get("id") or params.get("category_id") or "") or None,
                name=str(params.get("name") or ""),
                sort_order=int(params["sort_order"]) if params.get("sort_order") is not None else None,
            )
        except (ValueError, TypeError) as e:
            progress(100, "失败")
            return {"ok": False, "status": "failed", "message": str(e)}
        progress(100, "已保存分类")
        return {"ok": True, "status": "success", "category": row}

    if op == "delete_rh_category":
        ok = delete_rh_category(str(params.get("id") or params.get("category_id") or ""))
        progress(100, "完成")
        return {"ok": ok, "status": "success" if ok else "failed"}

    if op == "reorder_rh_categories":
        ids = _as_list(params.get("ids"))
        rows = reorder_rh_categories([str(i) for i in ids])
        progress(100, "完成")
        return {"ok": True, "status": "success", "categories": rows, "row_count": len(rows)}

    if op == "list_rh_apps":
        cat = params.get("category_id")
        cat_s = None if cat is None else str(cat)
        src = str(params.get("source") or "").strip().lower() or None
        listed_only = bool(params.get("listed_only") or params.get("listedOnly"))
        rows = list_rh_apps(
            category_id=cat_s,
            q=str(params.get("q") or params.get("search") or "") or None,
            source=src,
            listed_only=listed_only,
        )
        progress(100, "完成")
        return {"ok": True, "status": "success", "apps": rows, "tools": rows, "row_count": len(rows)}

    if op == "list_rh_market":
        cats = list_rh_categories()
        src = str(params.get("source") or "").strip().lower() or None
        listed_only = bool(params.get("listed_only") or params.get("listedOnly"))
        apps = list_rh_apps(
            q=str(params.get("q") or params.get("search") or "") or None,
            source=src,
            listed_only=listed_only,
        )
        progress(100, "完成")
        return {
            "ok": True,
            "status": "success",
            "categories": cats,
            "apps": apps,
            "tools": apps,
            "row_count": len(apps),
        }

    if op == "upsert_rh_app":
        try:
            aid = str(params.get("id") or params.get("app_id") or "") or None
            workflow = params.get("workflow")
            rel = str(params.get("workflow_relpath") or "") or None
            digest = str(params.get("workflow_file_hash") or "") or None
            if isinstance(workflow, dict) and workflow:
                from comfy_catalog import save_catalog_workflow

                aid = aid or _new_rh_id()
                rel, digest = save_catalog_workflow(aid, workflow)
            elif str(params.get("source") or "") == "comfyui" and aid and (not rel or not digest):
                existing = get_rh_app(aid)
                if existing:
                    rel = rel or str(existing.get("workflow_relpath") or "") or None
                    digest = digest or str(existing.get("workflow_file_hash") or "") or None
            row = upsert_rh_app(
                app_id=aid,
                webapp_id=str(params.get("webappId") or params.get("webapp_id") or ""),
                title=str(params.get("title") or ""),
                description=str(params.get("description") or ""),
                cover_url=str(params.get("coverUrl") or params.get("cover_url") or ""),
                category_id=str(params.get("categoryId") or params.get("category_id") or "") or None,
                rh_site=str(params.get("rhSite") or params.get("rh_site") or "cn"),
                sort_order=int(params["sort_order"]) if params.get("sort_order") is not None else None,
                source=str(params.get("source") or "runninghub"),
                timeout_sec=params.get("timeout_sec") if params.get("timeout_sec") not in (None, "") else None,
                node_info_json=_as_node_info_json(params),
                workflow_relpath=rel,
                workflow_file_hash=digest,
                listed=params.get("listed", 1),
            )
        except (ValueError, TypeError) as e:
            progress(100, "失败")
            return {"ok": False, "status": "failed", "message": str(e)}
        except Exception as e:  # noqa: BLE001 — surface DB errors to UI
            progress(100, "失败")
            return {
                "ok": False,
                "status": "failed",
                "message": f"{type(e).__name__}: {e}",
            }
        progress(100, "已保存应用")
        return {
            "ok": True,
            "status": "success",
            "app": row,
            "tool": row,
            "row_count": 1,
            "message": "已保存应用",
        }

    if op == "get_rh_app":
        aid = str(params.get("id") or params.get("app_id") or "").strip()
        row = get_rh_app(aid) if aid else None
        if not row:
            progress(100, "未找到")
            return {"ok": False, "status": "failed", "message": "应用不存在"}
        workflow = None
        rel = str(row.get("workflow_relpath") or "").strip()
        if rel:
            try:
                from comfy_catalog import load_catalog_workflow

                workflow = load_catalog_workflow(rel)
            except (OSError, ValueError, TypeError):
                workflow = None
        progress(100, "完成")
        return {
            "ok": True,
            "status": "success",
            "app": row,
            "workflow": workflow,
        }

    if op == "delete_rh_app":
        ok = delete_rh_app(str(params.get("id") or params.get("app_id") or ""))
        progress(100, "完成")
        return {"ok": ok, "status": "success" if ok else "failed"}

    if op == "reorder_rh_apps":
        ids = _as_list(params.get("ids"))
        rows = reorder_rh_apps([str(i) for i in ids])
        progress(100, "完成")
        return {"ok": True, "status": "success", "apps": rows, "tools": rows, "row_count": len(rows)}

    if op == "export_rh_market":
        payload = export_rh_market()
        progress(100, "完成")
        return {"ok": True, "status": "success", "backup": payload, **payload}

    if op == "import_rh_market":
        try:
            raw = params.get("backup") if isinstance(params.get("backup"), dict) else params
            mode = str(params.get("mode") or "replace")
            out = import_rh_market(raw if isinstance(raw, dict) else {}, mode=mode)
        except ValueError as e:
            progress(100, "失败")
            return {"ok": False, "status": "failed", "message": str(e)}
        progress(100, "导入完成")
        return {"ok": True, "status": "success", **out}

    return None


def dispatch_catalog_ops(
    op: str,
    params: dict[str, Any],
    progress: Callable[[int, str], None],
) -> dict[str, Any] | None:
    handled = dispatch_prompt_ops(op, params, progress)
    if handled is not None:
        return handled
    return dispatch_rh_catalog_ops(op, params, progress)
