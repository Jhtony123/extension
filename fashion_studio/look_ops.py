"""Look batch prepare / run for fashion_studio MCP (one template engine)."""
from __future__ import annotations

import copy
from typing import Any

import canvas_ops
import incoming_media

# Same gaps as ui-src batchLookFanoutPlan.placeLookChild.
LOOK_CHILD_GAP_X = 64
LOOK_CHILD_GAP_Y = 16

ENGINE_TYPES = frozenset(
    {"aiGenerate", "aiVideoGenerate", "aiTts", "runninghub", "comfyui"}
)
BATCH_TYPES = frozenset({"batchLook", "batchMultiLook"})
RUNTIME_KEYS = (
    "status",
    "runStatus",
    "errorMessage",
    "jobId",
    "lastJobId",
    "taskId",
    "historyTaskId",
    "comfyPromptId",
    "remoteTaskId",
    "resultUrl",
    "resultAssetId",
    "urls",
    "resultMediaKind",
    "mediaFitUrl",
    "mediaAspect",
    "annotatePrev",
    "tags",
)
SKIP_CLONE_KEYS = frozenset(
    {
        *RUNTIME_KEYS,
        "prompt",
        "promptText",
        "promptLocked",
        "promptSourceNodeId",
        "label",
        "batchLookSourceId",
        "batchLookIndex",
        "lookLiveRefKey",
        "mediaUrl",
        "imageUrl",
        "mediaSlots",
    }
)


def _as_dict(raw: Any) -> dict[str, Any]:
    return dict(raw) if isinstance(raw, dict) else {}


def look_rows(data: dict[str, Any]) -> list[str]:
    raw = data.get("looks")
    if isinstance(raw, str):
        return [raw.replace("\r", "")]
    if not isinstance(raw, list) or not raw:
        return [""]
    return [str(item or "").replace("\r", "") for item in raw]


def classify_look_request(raw: Any) -> tuple[str, list[int] | None]:
    """('omit', None) | ('all', None) | ('some', indexes). Explicit all is not omit."""
    if raw is None or raw == "" or isinstance(raw, bool):
        return "omit", None
    if isinstance(raw, str) and raw.strip().lower() in {"all", "全部", "*"}:
        return "all", None
    if isinstance(raw, (list, tuple)) and len(raw) == 1:
        token = str(raw[0]).strip().lower()
        if token in {"all", "全部", "*"}:
            return "all", None
    indexes = parse_look_numbers(raw)
    if not indexes:
        return "omit", None
    return "some", indexes


SHARED_LOOK_ENGINE_MESSAGE = (
    "一台生成节点只能接一个 Look。"
    "超过 8 条请拆成多个 Look，并为每个 Look 单独新建生成节点后再连接。"
)


def foreign_look_on_engine(
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
    source_id: str,
    target_id: str,
) -> str | None:
    """Block a second Look from feeding a generate node that already has one."""
    src = next((n for n in nodes if str(n.get("id") or "") == source_id), None)
    dst = next((n for n in nodes if str(n.get("id") or "") == target_id), None)
    if src is None or dst is None:
        return None
    if str(src.get("type") or "") not in BATCH_TYPES:
        return None
    if not is_look_engine_type(str(dst.get("type") or "")):
        return None
    for edge in edges:
        if str(edge.get("target") or "") != target_id:
            continue
        if incoming_media.is_prompt_edge(edge):
            continue
        other_id = str(edge.get("source") or "")
        if not other_id or other_id == source_id:
            continue
        other = next((n for n in nodes if str(n.get("id") or "") == other_id), None)
        if other is not None and str(other.get("type") or "") in BATCH_TYPES:
            return SHARED_LOOK_ENGINE_MESSAGE
    return None


def engines_with_multiple_looks(
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
) -> list[str]:
    grouped: dict[str, set[str]] = {}
    by_id = {str(n.get("id") or ""): n for n in nodes}
    for edge in edges:
        if incoming_media.is_prompt_edge(edge):
            continue
        src = by_id.get(str(edge.get("source") or ""))
        dst = by_id.get(str(edge.get("target") or ""))
        if src is None or dst is None:
            continue
        if str(src.get("type") or "") not in BATCH_TYPES:
            continue
        dst_id = str(dst.get("id") or "")
        if not dst_id or not is_look_engine_type(str(dst.get("type") or "")):
            continue
        grouped.setdefault(dst_id, set()).add(str(src.get("id") or ""))
    return [dst_id for dst_id, sources in grouped.items() if len(sources) > 1]


def is_look_engine_type(node_type: str) -> bool:
    """Builtin generate nodes plus custom kind=generate (http / model bus / comfy)."""
    ntype = str(node_type or "").strip()
    if ntype in ENGINE_TYPES:
        return True
    if not ntype:
        return False
    import custom_nodes

    spec = custom_nodes.get_spec(ntype)
    return isinstance(spec, dict) and str(spec.get("kind") or "") == "generate"


def is_implicit_all_selected(data: dict[str, Any]) -> bool:
    raw = data.get("selected")
    return raw is None or raw == "" or (isinstance(raw, list) and len(raw) == 0)


def read_selected_indexes(data: dict[str, Any], count: int) -> list[int]:
    """Same as batchLook.readSelectedIndexes. Empty / missing selected = every row."""
    if count <= 0:
        return []
    if is_implicit_all_selected(data):
        return list(range(count))
    raw = data.get("selected")
    picked: list[int] = []
    if isinstance(raw, list):
        for item in raw:
            try:
                num = int(item)
            except (TypeError, ValueError):
                continue
            if num >= 0 and num < count and num not in picked:
                picked.append(num)
    picked.sort()
    return picked


def read_run_choice(data: dict[str, Any]) -> str | int:
    """Same as batchLook.readRunChoice. Unset runLimit is 全部."""
    raw = data.get("runLimit")
    if raw in {"all", "全部"}:
        return "all"
    if raw in {"remaining", "剩余"}:
        return "remaining"
    if raw in {"selected", "指定"}:
        return "selected"
    if raw in (None, ""):
        return "all"
    try:
        num = int(raw)
    except (TypeError, ValueError):
        return "all"
    if num == 0:
        return "all"
    if num < 0:
        return "remaining"
    return min(99, num)


def is_runnable_look(look: str, system_prompt: str = "") -> bool:
    row = str(look or "").strip()
    if not row:
        return False
    sys = str(system_prompt or "").strip()
    return not sys or row != sys


def is_preparable_look(look: str, system_prompt: str = "") -> bool:
    """Empty copy can still be prepared. A row that is only 共用约束 cannot."""
    row = str(look or "").strip()
    if not row:
        return True
    return is_runnable_look(row, system_prompt)


def _look_result_status(data: dict[str, Any], index: int) -> str:
    raw = data.get("lookResults")
    if not isinstance(raw, list) or index < 0 or index >= len(raw):
        return ""
    row = raw[index]
    if not isinstance(row, dict):
        return ""
    return str(row.get("status") or "")


def pick_prepare_indexes(data: dict[str, Any], look_count: int) -> list[int]:
    """勾选行（空选=全部），空文案也可以铺开。不受 runLimit 截断。"""
    rows = look_rows(data)
    count = max(look_count, len(rows))
    sys = str(data.get("systemPrompt") or "")
    return [
        i
        for i in read_selected_indexes(data, count)
        if is_preparable_look(rows[i] if i < len(rows) else "", sys)
    ]


def pick_run_indexes(data: dict[str, Any], look_count: int) -> list[int]:
    """Same as batchLook.pickBatchRunIndexes."""
    raw_looks = data.get("looks")
    has_stored = isinstance(raw_looks, str) or (isinstance(raw_looks, list) and len(raw_looks) > 0)
    rows = look_rows(data)
    count = max(look_count, len(rows) if has_stored else look_count)
    selected = read_selected_indexes(data, count)
    sys = str(data.get("systemPrompt") or "")

    def filled(index: int) -> bool:
        if not has_stored or index >= len(rows):
            return True
        return is_preparable_look(rows[index], sys)

    unfinished = [i for i in selected if _look_result_status(data, i) != "ok"]
    unfinished_filled = [i for i in unfinished if filled(i)]
    selected_filled = [i for i in selected if filled(i)]
    all_filled = [i for i in range(count) if filled(i)]
    choice = read_run_choice(data)
    if choice == "all":
        return all_filled
    if choice == "remaining":
        return unfinished_filled
    if choice == "selected":
        return selected_filled
    limit = int(choice)
    if limit <= 0 or limit >= len(unfinished_filled):
        return unfinished_filled
    return unfinished_filled[:limit]


def write_look_scope(
    canvas_id: int,
    node_id: str,
    kind: str,
    indexes: list[int] | None,
) -> None:
    """Persist an explicit looks= argument onto the same checkboxes the button reads."""
    if kind == "all":
        patch: dict[str, Any] = {"runLimit": "all", "selected": []}
    elif kind == "some":
        patch = {"runLimit": "selected", "selected": list(indexes or [])}
    else:
        return
    canvas_ops.merge_node_data(int(canvas_id), str(node_id), patch)


def runnable_look_count(canvas_id: int, node_id: str) -> int:
    doc, _row = canvas_ops.load_flow(int(canvas_id))
    nodes = [n for n in doc["nodes"] if isinstance(n, dict)]
    batch = next((n for n in nodes if str(n.get("id") or "") == str(node_id)), None)
    if batch is None or str(batch.get("type") or "") not in BATCH_TYPES:
        return 0
    return sum(1 for row in look_rows(_as_dict(batch.get("data"))) if str(row or "").strip())


def parse_look_numbers(raw: Any) -> list[int] | None:
    """1-based labels ('1', 'look1', '1,3') to 0-based indexes. None means all."""
    if raw is None or raw == "" or isinstance(raw, bool):
        return None
    if isinstance(raw, (list, tuple)):
        items: list[Any] = list(raw)
    else:
        text = str(raw).strip()
        if not text or text.lower() in {"all", "全部", "*"}:
            return None
        items = [part.strip() for part in text.replace("，", ",").split(",") if part.strip()]
    out: list[int] = []
    for item in items:
        token = str(item).strip().lower()
        if token.startswith("look"):
            token = token[4:].strip(" -_")
        if token.startswith("第") and token.endswith(("条", "个")):
            token = token[1:-1].strip()
        try:
            num = int(token)
        except ValueError as exc:
            raise ValueError(f"无法识别 look 序号: {item}") from exc
        if num <= 0:
            raise ValueError("look 序号从 1 开始（look 1 是第一条）")
        idx = num - 1
        if idx not in out:
            out.append(idx)
    return out or None


def compose_look_prompt(system_prompt: str, look: str) -> str:
    sys = str(system_prompt or "").strip()
    row = str(look or "").strip()
    if not row or (sys and row == sys):
        return ""
    if sys:
        return f"{sys}\n\n{row}"
    return row


def is_look_child(data: dict[str, Any], batch_id: str) -> bool:
    return str(data.get("batchLookSourceId") or "").strip() == str(batch_id)


def look_index(data: dict[str, Any]) -> int | None:
    raw = data.get("batchLookIndex")
    if raw is None or raw == "":
        return None
    try:
        num = int(raw)
    except (TypeError, ValueError):
        return None
    return num if num >= 0 else None


def find_engine(
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
    batch_id: str,
) -> dict[str, Any] | None:
    connected: list[dict[str, Any]] = []
    seen: set[str] = set()
    for edge in edges:
        if str(edge.get("source") or "") != batch_id:
            continue
        data = _as_dict(edge.get("data"))
        if str(data.get("kind") or "") == "prompt":
            continue
        dst_id = str(edge.get("target") or "")
        dst = next((n for n in nodes if str(n.get("id") or "") == dst_id), None)
        if dst is None or not is_look_engine_type(str(dst.get("type") or "")):
            continue
        if dst_id in seen:
            continue
        seen.add(dst_id)
        connected.append(dst)
    foreign = [n for n in connected if not is_look_child(_as_dict(n.get("data")), batch_id)]
    own = [n for n in connected if is_look_child(_as_dict(n.get("data")), batch_id)]
    own.sort(key=lambda n: look_index(_as_dict(n.get("data"))) or 999)
    if foreign:
        return foreign[0]
    if own:
        return own[0]
    return None


def clone_engine_data(
    template: dict[str, Any],
    *,
    batch_id: str,
    index: int,
    prompt: str,
    refs: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    import node_contract

    src = _as_dict(template.get("data"))
    next_data: dict[str, Any] = {}
    for key, value in src.items():
        if key in SKIP_CLONE_KEYS:
            continue
        next_data[key] = copy.deepcopy(value)
    engine_type = str(template.get("type") or "")
    next_data["prompt"] = prompt
    next_data["promptText"] = prompt
    next_data["promptLocked"] = True
    next_data["acceptsPrompt"] = True
    next_data["batchLookSourceId"] = batch_id
    next_data["batchLookIndex"] = int(index)
    next_data["label"] = f"Look {index + 1}"
    next_data["status"] = "idle"
    next_data["runStatus"] = "idle"
    node_contract.lock_workflow_prompt(next_data, prompt)
    if engine_type == "comfyui" and refs:
        node_contract.lock_workflow_media(next_data, refs)
    return next_data


def refresh_child_look_data(
    child_data: dict[str, Any],
    *,
    engine_type: str,
    prompt: str,
    refs: list[dict[str, Any]],
) -> dict[str, Any]:
    import node_contract

    next_data = dict(child_data)
    next_data["prompt"] = prompt
    next_data["promptText"] = prompt
    next_data["promptLocked"] = True
    node_contract.lock_workflow_prompt(next_data, prompt)
    if engine_type == "comfyui":
        node_contract.lock_workflow_media(next_data, refs)
    extra: dict[str, Any] = {
        "prompt": prompt,
        "promptText": prompt,
        "promptLocked": True,
    }
    if isinstance(next_data.get("fieldValues"), dict):
        extra["fieldValues"] = next_data["fieldValues"]
    return extra


def _node_box(node: dict[str, Any]) -> tuple[float, float, float, float]:
    pos = _as_dict(node.get("position"))
    w = node.get("width")
    h = node.get("height")
    if not w or not h:
        dw, dh = canvas_ops.node_size(str(node.get("type") or ""))
        w = w or dw
        h = h or dh
    return (
        float(pos.get("x") or 0),
        float(pos.get("y") or 0),
        float(w),
        float(h),
    )


def stack_look_positions(
    batch: dict[str, Any],
    children: list[dict[str, Any]],
) -> list[tuple[str, int, int]]:
    """One column on the Look's right. Spread gaps when the Look is taller."""
    ordered = sorted(children, key=lambda n: look_index(_as_dict(n.get("data"))) or 0)
    if not ordered:
        return []
    bx, by, bw, bh = _node_box(batch)
    x = round(bx + bw + LOOK_CHILD_GAP_X)
    heights = [_node_box(node)[3] for node in ordered]
    gap = float(LOOK_CHILD_GAP_Y)
    if len(ordered) > 1:
        spread = (bh - sum(heights)) / (len(ordered) - 1)
        if spread > gap:
            gap = spread
    y = by
    placed: list[tuple[str, int, int]] = []
    for node, height in zip(ordered, heights):
        placed.append((str(node.get("id") or ""), x, round(y)))
        y += height + gap
    return placed


def look_child_slot(
    batch: dict[str, Any],
    index: int,
    tw: float,
    th: float,
    column: int = 0,
) -> tuple[int, int]:
    """Stack children to the right of the Look, one column, look-index order."""
    bx, by, bw, _bh = _node_box(batch)
    x = bx + bw + LOOK_CHILD_GAP_X + column * (tw + LOOK_CHILD_GAP_X)
    y = by + index * (th + LOOK_CHILD_GAP_Y)
    return round(x), round(y)


def _boxes_overlap(
    a: tuple[float, float, float, float],
    b: tuple[float, float, float, float],
    pad: float = 24,
) -> bool:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    return not (
        ax + aw + pad <= bx
        or bx + bw + pad <= ax
        or ay + ah + pad <= by
        or by + bh + pad <= ay
    )


def _pick_look_column(
    batch: dict[str, Any],
    indexes: list[int],
    tw: float,
    th: float,
    nodes: list[dict[str, Any]],
    exclude_ids: set[str],
) -> int:
    if not indexes:
        return 0
    batch_id = str(batch.get("id") or "")
    min_i = min(indexes)
    max_i = max(indexes)
    _x0, y0 = look_child_slot(batch, min_i, tw, th, 0)
    col_h = (max_i - min_i + 1) * (th + LOOK_CHILD_GAP_Y) - LOOK_CHILD_GAP_Y
    others: list[tuple[float, float, float, float]] = []
    for node in nodes:
        nid = str(node.get("id") or "")
        if nid in exclude_ids:
            continue
        if is_look_child(_as_dict(node.get("data")), batch_id):
            continue
        others.append(_node_box(node))
    for col in range(8):
        x, _y = look_child_slot(batch, min_i, tw, th, col)
        rect = (float(x), float(y0), tw, max(1.0, col_h))
        if not any(_boxes_overlap(rect, box) for box in others):
            return col
    return 0


def _ensure_look_edge(canvas_id: int, batch_id: str, child_id: str, index: int) -> None:
    doc, _row = canvas_ops.load_flow(canvas_id)
    edges = [e for e in doc.get("edges") or [] if isinstance(e, dict)]
    handle = f"look-{index}"
    for edge in edges:
        if str(edge.get("source") or "") != batch_id:
            continue
        if str(edge.get("target") or "") != child_id:
            continue
        data = _as_dict(edge.get("data"))
        if str(data.get("kind") or "") == "prompt":
            continue
        edge["sourceHandle"] = handle
        edge["targetHandle"] = edge.get("targetHandle") or "image"
        data["kind"] = "media"
        data["batchLookIndex"] = index
        data["lookLabel"] = f"Look {index + 1}"
        edge["data"] = data
        doc["edges"] = edges
        canvas_ops.save_canvas_flow(canvas_id, doc)
        return
    canvas_ops.connect_nodes(
        canvas_id,
        batch_id,
        child_id,
        kind="media",
        source_handle=handle,
        extra_data={"batchLookIndex": index, "lookLabel": f"Look {index + 1}"},
    )


def align_batch_children(canvas_id: int, batch_id: str) -> int:
    """Move existing Look children into the human column. Does not create nodes."""
    cid = int(canvas_id)
    bid = str(batch_id or "").strip()
    doc, _row = canvas_ops.load_flow(cid)
    nodes = [n for n in doc["nodes"] if isinstance(n, dict)]
    batch = next((n for n in nodes if str(n.get("id") or "") == bid), None)
    if batch is None or str(batch.get("type") or "") not in BATCH_TYPES:
        return 0
    children = [
        n
        for n in nodes
        if is_look_child(_as_dict(n.get("data")), bid) and look_index(_as_dict(n.get("data"))) is not None
    ]
    if not children:
        return 0
    moved = 0
    for node_id, x, y in stack_look_positions(batch, children):
        node = next(n for n in children if str(n.get("id") or "") == node_id)
        pos = _as_dict(node.get("position"))
        if abs(float(pos.get("x") or 0) - x) < 1 and abs(float(pos.get("y") or 0) - y) < 1:
            continue
        canvas_ops.update_node(cid, node_id, x=x, y=y)
        moved += 1
    return moved


def _existing_child(
    nodes: list[dict[str, Any]],
    batch_id: str,
    index: int,
) -> dict[str, Any] | None:
    for node in nodes:
        data = _as_dict(node.get("data"))
        if is_look_child(data, batch_id) and look_index(data) == index:
            return node
    return None


def prepare_look(
    canvas_id: int,
    node_id: str,
    only_indexes: list[int] | None = None,
) -> dict[str, Any]:
    cid = int(canvas_id)
    bid = str(node_id or "").strip()
    doc, row = canvas_ops.load_flow(cid)
    nodes = [n for n in doc["nodes"] if isinstance(n, dict)]
    edges = [e for e in doc["edges"] if isinstance(e, dict)]
    batch = next((n for n in nodes if str(n.get("id") or "") == bid), None)
    if batch is None:
        raise ValueError(f"节点不存在: {bid}")
    btype = str(batch.get("type") or "")
    if btype not in BATCH_TYPES:
        raise ValueError("canvas_look_prepare 只用于 batchLook / batchMultiLook")
    engine = find_engine(nodes, edges, bid)
    if engine is None:
        raise ValueError("请先把 Look 连到一个生成节点（图像/视频/TTS/RH/Comfy）")
    extras = [
        n
        for n in nodes
        if str(n.get("id") or "") != str(engine.get("id") or "")
        and is_look_engine_type(str(n.get("type") or ""))
        and not is_look_child(_as_dict(n.get("data")), bid)
        and any(
            str(e.get("source") or "") == bid and str(e.get("target") or "") == str(n.get("id") or "")
            for e in edges
        )
    ]
    if extras:
        raise ValueError("每个 Look 只连接一个生成节点，请先断开多余引擎")
    engine_type = str(engine.get("type") or "aiGenerate")
    data = _as_dict(batch.get("data"))
    rows = look_rows(data)
    sys = str(data.get("systemPrompt") or "")
    planned: list[tuple[int, str, list[dict[str, Any]]]] = []
    for index, look in enumerate(rows):
        text = str(look or "").strip()
        if text and not is_preparable_look(text, sys):
            continue
        prompt = compose_look_prompt(sys, look) if text else ""
        refs = incoming_media.look_ref_slots(btype, data, index)
        planned.append((index, prompt, refs))
    if only_indexes is None:
        wanted = set(pick_prepare_indexes(data, len(rows)))
        planned = [item for item in planned if item[0] in wanted]
    else:
        for index in only_indexes:
            if index < 0 or index >= len(rows):
                raise ValueError(f"look {index + 1} 超出范围（共 {len(rows)} 条）")
        wanted = set(only_indexes)
        planned = [item for item in planned if item[0] in wanted]
    if not planned:
        raise ValueError("没有可铺开的 look" if only_indexes is None else "指定的 look 无法准备")
    engine_id = str(engine.get("id") or "")
    template_is_child = is_look_child(_as_dict(engine.get("data")), bid)
    missing = False
    child_ids: set[str] = set()
    for index, _prompt, _refs in planned:
        child = _existing_child(nodes, bid, index)
        if child is None:
            missing = True
        else:
            child_ids.add(str(child.get("id") or ""))
    tw, th = _node_box(engine)[2:]
    exclude = {bid, *child_ids}
    if missing and not template_is_child:
        exclude.add(engine_id)
    column = _pick_look_column(
        batch, [index for index, _p, _r in planned], tw, th, nodes, exclude
    )
    targets: list[dict[str, Any]] = []
    created = 0
    claimed = False
    for index, prompt, refs in planned:
        slot_x, slot_y = look_child_slot(batch, index, tw, th, column)
        doc, _ = canvas_ops.load_flow(cid)
        nodes = [n for n in doc["nodes"] if isinstance(n, dict)]
        child = _existing_child(nodes, bid, index)
        cloned = clone_engine_data(
            engine, batch_id=bid, index=index, prompt=prompt, refs=refs
        )
        if child is None and not template_is_child and not claimed:
            canvas_ops.update_node(cid, engine_id, x=slot_x, y=slot_y)
            canvas_ops.merge_node_data(cid, engine_id, cloned)
            _ensure_look_edge(cid, bid, engine_id, index)
            claimed = True
            child_id_out = engine_id
        elif child is None:
            added = canvas_ops.add_node(
                cid,
                engine_type,
                touch=False,
                nudge=False,
                x=slot_x,
                y=slot_y,
                data=cloned,
            )
            child_id_out = str(added["node"]["id"])
            _ensure_look_edge(cid, bid, child_id_out, index)
            created += 1
        else:
            child_id_out = str(child.get("id") or "")
            canvas_ops.update_node(cid, child_id_out, x=slot_x, y=slot_y)
            extra = refresh_child_look_data(
                _as_dict(child.get("data")),
                engine_type=engine_type,
                prompt=prompt,
                refs=refs,
            )
            canvas_ops.merge_node_data(cid, child_id_out, extra)
            _ensure_look_edge(cid, bid, child_id_out, index)
        targets.append({"index": index, "node_id": child_id_out, "prompt": prompt})
    if not targets:
        raise ValueError("没有可铺开的 look")
    align_batch_children(cid, bid)
    labels = "、".join(f"look {int(item['index']) + 1}" for item in targets)
    summary = f"已准备 {len(targets)} 条（{labels}），新建 {created} 个子节点"
    if only_indexes is not None:
        summary += "。未点名的 look 不创建、不提交"
    return {
        "ok": True,
        "canvas_id": cid,
        "node_id": bid,
        "engine_id": str(engine.get("id") or ""),
        "engine_type": engine_type,
        "created": created,
        "looks": [int(item["index"]) + 1 for item in targets],
        "targets": targets,
        "name": row.get("name"),
        "summary": summary,
    }
