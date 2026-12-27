"""Node Variable Contract (NVC): schema + whitelist patch for canvas nodes."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import custom_nodes

# looks[0] / looks.0 — sparse string[] index write (omit other keys / rows).
_INDEXED_FIELD_RE = re.compile(
    r"^([A-Za-z_][A-Za-z0-9_]*)(?:\[(\d+)\]|\.(\d+))$"
)
# looks[4]_file / looks.4_file — read UTF-8 body from disk (host FC ~12KB cap).
_INDEXED_FILE_RE = re.compile(
    r"^([A-Za-z_][A-Za-z0-9_]*)(?:\[(\d+)\]|\.(\d+))_file$"
)
_LOOK_FILE_MAX_BYTES = 256 * 1024

# Shared with canvas_ops / UI aiGenerate defaults.
SIZE_ENUM = (
    "1024*1024",
    "768*1024",
    "1024*768",
    "720*1280",
    "1280*720",
    "512*512",
)
RESOLUTION_ENUM = ("1k", "2k", "4k")
ASPECT_ENUM = ("auto", "1:1", "3:4", "4:3", "9:16", "16:9")
QUALITY_ENUM = ("low", "medium", "high")
_SIZE_ENUM_DESC = (
    "出图像素，星号分隔：1024*1024、768*1024、1024*768、720*1280、1280*720、512*512。"
    "写成 1024x1024 或 1024×1024 会收成星号"
)
MEDIA_KIND_ENUM = ("image", "video", "audio")
REF_ROLE_ENUM = ("hero", "pairing", "model", "style")
VIDEO_MODE_ENUM = ("t2v", "first_frame", "first_last_frame", "reference")
RESIZE_FIT_ENUM = ("cover", "contain", "inside", "fill")
RESIZE_ASPECT_ENUM = (
    "custom",
    "1:1",
    "2:3",
    "3:2",
    "4:5",
    "5:4",
    "4:3",
    "3:4",
    "16:9",
    "9:16",
    "21:9",
    "9:21",
    "2:1",
    "1:2",
    "3:1",
    "1:3",
)
RESIZE_EDGE_ENUM = ("long", "short")
COMBINE_DIR_ENUM = ("horizontal", "vertical")
IMAGE_EDIT_TYPE_ENUM = ("crop", "adjust", "filter")

_FIELD_TYPES = frozenset({"string", "text", "enum", "number", "string[]", "boolean", "json"})


def _field(
    fid: str,
    ftype: str,
    *,
    writable: bool = True,
    enum: tuple[str, ...] | list[str] | None = None,
    description: str = "",
    storage: str = "data",
) -> dict[str, Any]:
    if ftype not in _FIELD_TYPES:
        raise ValueError(f"unsupported field type: {ftype}")
    out: dict[str, Any] = {
        "id": fid,
        "type": ftype,
        "writable": bool(writable),
        "description": description,
        "storage": storage,
    }
    if enum:
        out["enum"] = list(enum)
    return out


ANNOTATE_DSL_TYPES = frozenset(
    {
        "aiGenerate",
        "mediaInput",
        "mediaOutput",
        "comfyui",
        "runninghub",
        "resize",
        "combine",
        "gridCrop",
        "gridEditor",
        "framePair",
    }
)


def _label() -> dict[str, Any]:
    return _field("label", "string", description="节点标题")


def _annotate_dsl_field() -> dict[str, Any]:
    return _field(
        "annotateDsl",
        "json",
        description=(
            "图像标注 DSL（对象）。坐标 0..1 左上原点。"
            "rect 例：{\"op\":\"rect\",\"at\":[0.32,0.08],\"size\":[0.36,0.18]}。"
            "at/size 也接受 {x,y}/{w,h} 或平铺 x,y,w,h；stroke=width；文字 size=fontSize。"
            "仅 canvas_patch_node 时 apply:true 会立刻烧图。"
            "canvas_apply_annotate / canvas_annotate_redraw 不要把 apply 写进本 JSON。"
            "二次局部改用 canvas_annotate_redraw（默认烧图+新建生图+提交）。"
        ),
    )


def _with_annotate_dsl(fields: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if any(str(f.get("id") or "") == "annotateDsl" for f in fields):
        return fields
    return [*fields, _annotate_dsl_field()]


def _prompt_pair() -> list[dict[str, Any]]:
    return [
        _field(
            "promptText",
            "text",
            description=(
                "提示词（主字段）。引用上游素材必须用 图1/图2/视频1/音频1，"
                "与 incomingMedia[].token / mediaSlotLabels 一致；"
                "禁止 image1/video1；忽略 cite 附件顺序，以画布 media 边为准"
            ),
        ),
        _field("prompt", "text", description="提示词别名，与 promptText 同步"),
    ]


def _incoming_legend_fields() -> list[dict[str, Any]]:
    return [
        _field(
            "mediaSlotLabels",
            "string[]",
            writable=False,
            description="只读：图1/视频1/音频1，按 media 连线顺序、按种类 1-based",
        ),
        _field(
            "mediaSlotKinds",
            "string[]",
            writable=False,
            description="只读：各槽 image/video/audio，与 mediaSlotLabels 对齐",
        ),
    ]


_MINIMAL_PROMPT = [_label(), *_prompt_pair()]

_SCENE_BRIEF = [
    _label(),
    _field("productInfo", "text", description="产品信息"),
    _field("style", "text", description="风格"),
    _field("size", "enum", enum=SIZE_ENUM, description=_SIZE_ENUM_DESC),
    _field("resolution", "enum", enum=RESOLUTION_ENUM, description="分辨率"),
    _field("extra", "text", description="补充需求"),
    _field("variants", "string[]", description="多条提示词"),
    _field("selected", "string[]", description="勾选的变体下标（字符串数字）"),
]

_BATCH_SHARED = [
    _label(),
    _field("systemPrompt", "text", description="共用约束（可空）"),
    _field(
        "looks",
        "string[]",
        description=(
            "每个元素一条 look；元素内可含换行。"
            "单次 patch JSON 须 <~12KB：禁止一次倒入全部 looks。"
            "改长度先写极短骨架 looks:[\"\",\"\",…]；正文逐条 looks[i]/looks.i。"
            "单条仍超上限或曾被截断：先落 UTF-8 文件再 looks[i]_file。"
            "looks[i]_file 可用绝对路径或工作区相对路径（如 output/files/looks/look01.txt）。"
            "可同一次混写 {\"looks[0]\":\"…\",\"looks[4]_file\":\"path\"}；成功 ack 不要跟 archive。"
            "单个 Look 最多 8 条；超过请再建一个 batchLook 或 batchMultiLook。"
            "勿顺带重写 lookRef* / ref*"
        ),
    ),
    _field("selected", "string[]", description="勾选的 look 下标（字符串数字）；空=全部"),
    _field(
        "jobGapSec",
        "number",
        description="两次 Job 提交间隔秒数，默认 3。下游为 ComfyUI 时忽略（一次入队，由 Comfy 串行）",
    ),
    _field(
        "runStrategy",
        "enum",
        enum=["stagger", "sequential"],
        description="stagger=提交后隔 N 秒再交下一条；sequential=等上一条完成后隔 N 秒再启动（逐个生成）。下游 ComfyUI 忽略",
    ),
    _field(
        "runConcurrency",
        "number",
        description="并发策略下同时在跑的 look 上限，默认 5；逐个策略忽略。下游 ComfyUI 忽略",
    ),
    _field(
        "lookRetry",
        "number",
        description="一条 look 失败后自动再提交的次数，默认 2，适用于所有下游引擎",
    ),
    _field(
        "runLimit",
        "string",
        description="本次范围：1/2/…=先生成N条未完成；remaining=剩余；all 或 0=全部重跑",
    ),
]

_BATCH_LOOK = [
    *_BATCH_SHARED,
    _field(
        "refAssetIds",
        "string[]",
        description=(
            "节点内全局参考素材 id。先 insert_asset，再把 last_row_id 写入本栏；"
            "不要建 mediaInput。参考图已正确时不要 patch 本栏"
        ),
    ),
    _field(
        "refRoles",
        "string[]",
        description="与 refAssetIds 对齐的角色：hero/pairing/model/style；可省略",
    ),
    _field(
        "refKinds",
        "string[]",
        description="与 refAssetIds 对齐的种类 image/video/audio；可省略，缺省按素材库补",
    ),
]

_BATCH_MULTI_LOOK = [
    *_BATCH_SHARED,
    _field(
        "lookRefAssetIds",
        "string[]",
        description=(
            "每行 look 各自的素材 id，与 looks 对齐；一行内多个 id 用逗号"
            "（如 [\"12,13\", \"14\"]）。先 insert_asset 再写入本栏。"
            "参考图已正确时不要 patch 本栏；可用 lookRefAssetIds[i] 只改一行"
        ),
    ),
    _field(
        "lookRefRoles",
        "string[]",
        description="与 lookRefAssetIds 对齐的角色 CSV；可省略",
    ),
    _field(
        "lookRefKinds",
        "string[]",
        description="与 lookRefAssetIds 对齐的种类 CSV；可省略",
    ),
]

_SCHEMAS: dict[str, list[dict[str, Any]]] = {
    "sceneBrief": _SCENE_BRIEF,
    "batchLook": _BATCH_LOOK,
    "batchMultiLook": _BATCH_MULTI_LOOK,
    "aiGenerate": [
        _label(),
        *_prompt_pair(),
        *_incoming_legend_fields(),
        _field("size", "enum", enum=SIZE_ENUM, description=_SIZE_ENUM_DESC),
        _field("aspect", "enum", enum=ASPECT_ENUM, description="宽高比"),
        _field("quality", "enum", enum=QUALITY_ENUM, description="质量"),
        _field("resolution", "enum", enum=RESOLUTION_ENUM, description="分辨率"),
    ],
    "comfyui": [
        _label(),
        *_prompt_pair(),
        _field("marketAppId", "string", description="Catalog 指针（已有超市行）"),
        _field("source", "string", writable=False, description="comfyui"),
        _field("appName", "string", description="应用名"),
        _field(
            "nodeInfoList",
            "string",
            writable=False,
            description="Dock 投影；禁止整表代勾选",
        ),
    ],
    "runninghub": [
        _label(),
        *_prompt_pair(),
        _field("appName", "string", description="应用名"),
        _field(
            "marketAppId",
            "string",
            description="Catalog 指针（canvas_list_workflows 已有 RunningHub 行）。不要编造",
        ),
        _field(
            "rhApiKind",
            "string",
            writable=False,
            description="ai_app 或 standard。standard 时 webappId 为空，接口在 apiEndpoint",
        ),
        _field(
            "apiEndpoint",
            "string",
            writable=False,
            description="标准模型 OpenAPI v2 路径，如 rhart-video/minimax-h3-rh-enhanced/ref2va",
        ),
        _field(
            "mediaAssetIds",
            "string[]",
            writable=False,
            description=(
                "只读：勿写入。参考图须 insert_asset 后建 mediaInput（asset_id），"
                "再 canvas_connect kind=media 连到本节点；直接写 id 预览必坏"
            ),
        ),
        _field(
            "mediaSlotLabels",
            "string[]",
            writable=False,
            description="只读：图1/图2/视频1…每个空槽对应一个上游 mediaInput",
        ),
        _field(
            "mediaSlotKinds",
            "string[]",
            writable=False,
            description="只读：各槽 image/video/audio，建上游节点时对齐种类",
        ),
    ],
    "mediaInput": [
        _label(),
        _field(
            "assetId",
            "number",
            description="素材 id。仅素材承载节点可写；消费节点禁止写素材",
        ),
        _field("mediaKind", "enum", enum=MEDIA_KIND_ENUM, description="素材类型"),
    ],
    "mediaOutput": [
        _label(),
        _field("assetId", "number", description="素材 id"),
        _field("mediaKind", "enum", enum=MEDIA_KIND_ENUM, description="素材类型"),
    ],
    "textNote": [
        _label(),
        _field("text", "text", description="备注/提示词"),
        _field("promptText", "text", description="提示词别名"),
    ],
    "dataTable": [
        _label(),
        _field(
            "columns",
            "json",
            writable=False,
            description="只读列定义。禁止整表回写。改列用 table_edit_columns；改格用 table_set_cells",
        ),
        _field(
            "rows",
            "json",
            writable=False,
            description="只读行。禁止整表回写 rows。继续编辑用 table_get + table_insert_rows / table_set_cells",
        ),
    ],
    "aiVideoGenerate": [
        *_MINIMAL_PROMPT,
        *_incoming_legend_fields(),
        _field(
            "mode",
            "enum",
            enum=VIDEO_MODE_ENUM,
            description="文生/首帧/首尾帧/全能参考；优先用连线表达，用户明确要求时再改",
        ),
        _field(
            "resolution",
            "enum",
            enum=["480P", "720P", "1080P"],
            description="视频分辨率",
        ),
        _field("duration", "number", description="时长（秒）"),
        _field("ratio", "string", description="画幅比例，如 16:9 / adaptive"),
    ],
    "aiTts": [
        *_MINIMAL_PROMPT,
        *_incoming_legend_fields(),
        _field("voice", "string", description="预设音色 id；有克隆音频时忽略"),
    ],
    "sketchBoard": [
        _label(),
        *_prompt_pair(),
        _field(
            "sketchDsl",
            "json",
            description=(
                "2D 线稿 DSL（对象）。strokes[].op=path|line|rect|ellipse；"
                "rect 的 at/size 为 [x,y]/[w,h]（也接受 {x,y}/{w,h} 或平铺 x,y,w,h）。"
                "坐标 0..1 左上原点。写入后编译为 dslStrokes，不覆盖用户手绘。"
                "主脑只写本字段。画幅 ratio：1:1/4:3/3:4/16:9/9:16"
            ),
        ),
        _field(
            "ratio",
            "enum",
            enum=["1:1", "4:3", "3:4", "16:9", "9:16"],
            description="画幅",
        ),
        _field("background", "string", description="画板底色 #rrggbb；不带通道导出时填充此色"),
        _field(
            "resolution",
            "enum",
            enum=["720P", "1K", "2K", "4K"],
            description="导出分辨率（短边），保持画幅宽高比。16:9 的 720P=1280×720",
        ),
        _field(
            "alpha",
            "boolean",
            description="带通道：透明底 PNG；不带通道：不透明并填充 background",
        ),
    ],
    "cinematic": _MINIMAL_PROMPT,
    "videoMotion": _MINIMAL_PROMPT,
    "whiteModelMotion": [
        _label(),
        *_prompt_pair(),
        _field(
            "sceneDsl",
            "json",
            description=(
                "灰盒场景 DSL（对象）。objects[].figure 或 prim + at/size（米，[x,y,z] 或 {x,y,z}）；"
                "camera.keys[].t 0..1、pos/look 为米。写入后编译为 scene/anim。"
                "主脑只写本字段，不要手拼 scene.boxes"
            ),
        ),
        _field("durationSec", "number", description="视频时长（秒，1-60）"),
        _field("fps", "number", description="帧率（12-60，常用 24/25/30）。点输入框后直接打数字，失焦提交"),
        _field(
            "ratio",
            "enum",
            enum=["16:9", "9:16", "1:1", "4:3", "2.39:1"],
            description="画幅",
        ),
        _field(
            "resolution",
            "enum",
            enum=["720p", "1080p", "4k"],
            description="导出分辨率：720P / 1080P / 4K",
        ),
        _field(
            "objectCount",
            "number",
            writable=False,
            description="当前体块数量（只读）",
        ),
    ],
    "multiAngleVisual": _MINIMAL_PROMPT,
    "portraitMaster": _MINIMAL_PROMPT,
    "poseMaster": _MINIMAL_PROMPT,
    "textJoin": _MINIMAL_PROMPT,
    "resize": [
        _label(),
        _field(
            "sizePreset",
            "enum",
            enum=RESIZE_ASPECT_ENUM,
            description="尺寸：custom 自定义宽高，或主流比例（16:9 等）",
        ),
        _field("width", "number", description="自定义目标宽度（像素）；比例模式忽略"),
        _field("height", "number", description="自定义目标高度（像素）；比例模式忽略"),
        _field(
            "edge",
            "enum",
            enum=RESIZE_EDGE_ENUM,
            description="比例模式：long 按原图长边，short 按原图短边",
        ),
        _field("fit", "enum", enum=RESIZE_FIT_ENUM, description="适配：cover / contain / inside / fill"),
    ],
    "combine": [
        _label(),
        _field(
            "direction",
            "enum",
            enum=COMBINE_DIR_ENUM,
            description="拼接方向：horizontal / vertical；输入 2–12 张，输出可再接入下游拼接节点",
        ),
    ],
    "gridCrop": [
        _label(),
        _field("rows", "number", description="行数"),
        _field("cols", "number", description="列数"),
    ],
    "imageEdit": [
        _label(),
        _field(
            "editType",
            "enum",
            enum=IMAGE_EDIT_TYPE_ENUM,
            description="编辑类型：crop / adjust / filter；裁切框等细节仍走节点面板",
        ),
    ],
    "videoEdit": [
        _label(),
        _field("inMs", "number", description="入点（毫秒）"),
        _field("outMs", "number", description="出点（毫秒）"),
    ],
}


def _custom_schema(spec: dict[str, Any]) -> list[dict[str, Any]]:
    fields = [_label(), *_prompt_pair()]
    for item in spec.get("fields") or []:
        if not isinstance(item, dict):
            continue
        fid = str(item.get("id") or "").strip()
        if not fid:
            continue
        raw_t = str(item.get("type") or "text").strip().lower()
        opts = item.get("options") or []
        clean_opts = [str(x).strip() for x in opts if str(x).strip()]
        if raw_t == "select" and clean_opts:
            ftype, enum = "enum", clean_opts
        elif raw_t == "textarea":
            ftype, enum = "text", None
        else:
            ftype, enum = "string", None
        fields.append(
            _field(
                fid,
                ftype,
                enum=enum,
                description=str(item.get("label") or fid),
                storage="fieldValues",
            )
        )
    if spec.get("media_in"):
        fields.extend(_incoming_legend_fields())
    return fields


def schema_for(node_type: str) -> list[dict[str, Any]]:
    tid = str(node_type or "").strip()
    if tid in _SCHEMAS:
        fields = [dict(f) for f in _SCHEMAS[tid]]
    else:
        spec = custom_nodes.get_spec(tid)
        if spec:
            fields = _custom_schema(spec)
            if str(spec.get("kind") or "") == "generate":
                return _with_annotate_dsl(fields)
            return fields
        fields = [_label(), *_prompt_pair()]
    if tid in ANNOTATE_DSL_TYPES:
        return _with_annotate_dsl(fields)
    return fields


def writable_ids(schema: list[dict[str, Any]]) -> list[str]:
    return [str(f["id"]) for f in schema if f.get("writable")]


def _alias_token(text: str) -> str:
    return re.sub(r"[\s\-]+", "_", str(text or "").strip().lower())


def _workflow_item_label(item: dict[str, Any]) -> str:
    for key in ("description", "fieldLabel", "descriptionEn", "fieldName"):
        text = str(item.get(key) or "").strip()
        if text:
            return text
    return "参数"


def _workflow_value_kind(item: dict[str, Any]) -> str:
    if _is_rh_boolean_item(item):
        return "boolean"
    t = _rh_field_type(item)
    widget = _rh_comfy_widget_type(item)
    if t in {"number", "float", "integer", "int"} or widget in {
        "number",
        "float",
        "integer",
        "int",
    }:
        return "number"
    return "text"


def workflow_param_fields(data: dict[str, Any]) -> list[dict[str, Any]]:
    """Expose each non-media nodeInfoList slot as a fieldValues var.

    The workflow definition stays read-only. Agents write the current value
    by ``nodeId:fieldName`` or by a unique title / fieldName.
    """
    info = data.get("nodeInfoList")
    if not isinstance(info, list):
        return []
    raw_values = data.get("fieldValues")
    values = raw_values if isinstance(raw_values, dict) else {}
    drafts: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in info:
        if not isinstance(item, dict) or _is_rh_media_item(item):
            continue
        node_id = item.get("nodeId")
        field_name = item.get("fieldName")
        if node_id is None or field_name is None or str(field_name).strip() == "":
            continue
        fid = f"{node_id}:{field_name}"
        if fid in seen:
            continue
        seen.add(fid)
        current = values.get(fid)
        if current in (None, ""):
            current = item.get("fieldValue")
            if current in (None, ""):
                current = item.get("defaultValue")
        label = _workflow_item_label(item)
        kind = _workflow_value_kind(item)
        hint = "布尔写 true/false" if kind == "boolean" else ("数字" if kind == "number" else "文本")
        drafts.append(
            {
                "id": fid,
                "label": label,
                "field_name": str(field_name),
                "kind": hint,
                "fallback": "" if current is None else current,
                "alias_sources": [
                    str(field_name),
                    str(item.get("description") or ""),
                    str(item.get("fieldLabel") or ""),
                    str(item.get("descriptionEn") or ""),
                    label,
                ],
            }
        )
    token_owners: dict[str, set[str]] = {}
    for draft in drafts:
        for source in draft["alias_sources"]:
            token = _alias_token(source)
            if not token or token == _alias_token(draft["id"]):
                continue
            token_owners.setdefault(token, set()).add(draft["id"])
    fields: list[dict[str, Any]] = []
    for draft in drafts:
        aliases = [
            token
            for token, owners in token_owners.items()
            if owners == {draft["id"]}
        ]
        field = _field(
            draft["id"],
            "text",
            description=(
                f"工作流参数「{draft['label']}」（{draft['kind']}）。"
                f"patch 用 {draft['id']}，标题唯一时也可直接用标题。"
                "禁止整表改 nodeInfoList；清空该值写空字符串。"
            ),
            storage="fieldValues",
        )
        if aliases:
            field["aliases"] = aliases
        if draft["fallback"] not in (None, ""):
            field["fallback"] = draft["fallback"]
        fields.append(field)
    return fields


def schema_for_node(node_type: str, data: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Static NVC plus this node's workflow parameter slots."""
    base = schema_for(node_type)
    if str(node_type or "") not in {"runninghub", "comfyui"} or not isinstance(data, dict):
        return base
    have = {str(f.get("id") or "") for f in base}
    extra = [f for f in workflow_param_fields(data) if str(f.get("id") or "") not in have]
    if not extra:
        return base
    return [*base, *extra]


def rewrite_patch_aliases(patch: dict[str, Any], schema: list[dict[str, Any]]) -> dict[str, Any]:
    """Map a unique field title onto its nodeId:fieldName id."""
    ids = {str(f.get("id") or "") for f in schema}
    alias_to_id: dict[str, str] = {}
    for field in schema:
        fid = str(field.get("id") or "")
        for alias in field.get("aliases") or []:
            token = _alias_token(str(alias))
            if token and token not in ids:
                alias_to_id[token] = fid
    out: dict[str, Any] = {}
    for key, raw in patch.items():
        key_s = str(key)
        if key_s in ids or _INDEXED_FIELD_RE.match(key_s) or _INDEXED_FILE_RE.match(key_s):
            out[key_s] = raw
            continue
        mapped = alias_to_id.get(_alias_token(key_s))
        out[mapped or key_s] = raw
    return out


def ports_for(
    node_type: str,
    *,
    media_in: bool,
    media_out: bool,
    prompt_in: bool,
    prompt_out: bool,
) -> dict[str, bool]:
    return {
        "mediaIn": bool(media_in),
        "mediaOut": bool(media_out),
        "promptIn": bool(prompt_in),
        "promptOut": bool(prompt_out),
    }


def _read_stored(data: dict[str, Any], field: dict[str, Any]) -> Any:
    fid = str(field["id"])
    if field.get("storage") == "fieldValues":
        values = data.get("fieldValues")
        if isinstance(values, dict) and fid in values:
            return values.get(fid)
        fallback = field.get("fallback")
        if fallback not in (None, ""):
            return fallback
    if fid in data:
        return data.get(fid)
    if field.get("storage") == "fieldValues":
        values = data.get("fieldValues")
        if isinstance(values, dict):
            return values.get(fid)
    return None


def extract_vars(data: dict[str, Any], schema: list[dict[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for field in schema:
        fid = str(field["id"])
        raw = _read_stored(data, field)
        if raw is None:
            if field["type"] == "string[]":
                out[fid] = []
            elif field["type"] == "boolean":
                out[fid] = False
            elif field["type"] == "json":
                out[fid] = {}
            elif field["type"] == "number":
                continue
            else:
                out[fid] = ""
            continue
        try:
            out[fid] = coerce_value(raw, field, writing=False)
        except ValueError:
            out[fid] = raw
    _hydrate_runninghub_prompt_vars(data, out)
    _hydrate_runninghub_media_vars(data, out)
    return out


def _rh_item_blob(item: dict[str, Any]) -> str:
    return " ".join(
        str(item.get(k) or "")
        for k in ("fieldName", "fieldLabel", "description", "descriptionEn")
    ).lower()


def _is_rh_negative_prompt(item: dict[str, Any]) -> bool:
    blob = _rh_item_blob(item)
    return any(tok in blob for tok in ("negative", "负向", "负面", "反向"))


def _is_rh_prompt_item(item: dict[str, Any]) -> bool:
    if not isinstance(item, dict):
        return False
    t = str(item.get("fieldType") or item.get("fieldDataType") or "").lower()
    if any(tok in t for tok in ("image", "file", "media", "video", "audio")):
        return False
    if t in {"number", "float", "integer", "int", "boolean", "list", "combo", "enum", "select"}:
        return False
    blob = _rh_item_blob(item)
    if any(tok in blob for tok in ("prompt", "positive", "negative", "提示", "输入文本")):
        return True
    return "text" in blob and "textbox" not in blob


def rh_primary_prompt_field_key(data: dict[str, Any]) -> str | None:
    """Match UI `rhPrimaryPromptFieldKey` — `nodeId:fieldName` in fieldValues."""
    info = data.get("nodeInfoList")
    if not isinstance(info, list):
        return None
    prompts = [it for it in info if isinstance(it, dict) and _is_rh_prompt_item(it)]
    if not prompts:
        return None
    chosen = next((it for it in prompts if not _is_rh_negative_prompt(it)), prompts[0])
    node_id = chosen.get("nodeId")
    field_name = chosen.get("fieldName")
    if node_id is None or field_name is None or str(field_name) == "":
        return None
    return f"{node_id}:{field_name}"


def _sync_runninghub_prompt_into_field_values(
    data: dict[str, Any],
    text: str,
) -> None:
    key = rh_primary_prompt_field_key(data)
    if not key:
        return
    values = dict(data["fieldValues"]) if isinstance(data.get("fieldValues"), dict) else {}
    values[key] = text
    data["fieldValues"] = values


_COMFY_PROMPT_TYPES = frozenset(
    {
        "cliptextencode",
        "primitivestringmultiline",
        "primitive_string_multiline",
        "textbox",
        "welchoi4-textbox",
        "multilinestring",
        "multiline_string",
    }
)
_COMFY_IMAGE_FIELDS = frozenset({"image", "img", "image_1", "image_2"})


def _node_info_key(item: dict[str, Any]) -> str:
    return f"{item.get('nodeId')}:{item.get('fieldName')}"


def _comfy_class_type(item: dict[str, Any]) -> str:
    return str(item.get("description") or "").split(".", 1)[0].strip().lower()


_COMFY_TEXT_WIDGETS = frozenset(
    {"text", "prompt", "positive", "negative", "value", "string"}
)
_COMFY_NUMERIC_TYPES = frozenset(
    {"int", "float", "number", "integer", "boolean", "bool"}
)


def _compact_comfy_class(class_type: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(class_type or "").lower())


def _comfy_title_blob(item: dict[str, Any]) -> str:
    return " ".join(
        str(item.get(key) or "")
        for key in ("nodeTitle", "fieldLabel", "description", "title")
    ).lower()


def _comfy_is_negative_blob(blob: str) -> bool:
    return any(tok in blob for tok in ("negative", "负", "反"))


def _comfy_is_prompt_title(blob: str) -> bool:
    return any(tok in blob for tok in ("提示", "prompt", "正向"))


def _comfy_is_string_prompt_class(class_type: str) -> bool:
    compact = _compact_comfy_class(class_type)
    lowered = str(class_type or "").lower()
    if compact in _COMFY_PROMPT_TYPES or lowered in _COMFY_PROMPT_TYPES:
        return True
    if compact in {"string", "primitivestring", "primitivestringmultiline"}:
        return True
    return any(tok in compact for tok in ("cliptext", "multiline", "textbox", "prompt"))


def _comfy_is_numeric_item(item: dict[str, Any]) -> bool:
    field_type = str(item.get("fieldType") or item.get("fieldDataType") or "").lower()
    if field_type in _COMFY_NUMERIC_TYPES:
        return True
    value = item.get("fieldValue", item.get("defaultValue"))
    return isinstance(value, (int, float, bool)) and not isinstance(value, str)


def comfy_primary_prompt_field_key(data: dict[str, Any]) -> str | None:
    """Pick the look-prompt slot. Titled 提示词 text wins over other `value` widgets."""
    info = data.get("nodeInfoList")
    if not isinstance(info, list):
        return None
    prompt_key = ""
    prompt_rank = 0
    negative_key = ""
    for item in info:
        if not isinstance(item, dict) or not item.get("fieldName"):
            continue
        if _comfy_is_numeric_item(item):
            continue
        name = str(item.get("fieldName") or "").lower()
        ct = _comfy_class_type(item)
        blob = _comfy_title_blob(item)
        value = item.get("fieldValue", item.get("defaultValue"))
        rank = 0
        if _comfy_is_string_prompt_class(ct) and name in _COMFY_TEXT_WIDGETS:
            rank = 2
        elif name in {"text", "prompt", "positive", "negative"} or (
            name == "value" and isinstance(value, str) and len(value) > 8
        ):
            rank = 1
        if _comfy_is_prompt_title(blob) and name in _COMFY_TEXT_WIDGETS:
            rank = max(rank, 3)
        if rank <= 0:
            continue
        key = _node_info_key(item)
        if _comfy_is_negative_blob(blob) or name == "negative":
            if not negative_key:
                negative_key = key
            continue
        if rank > prompt_rank:
            prompt_rank = rank
            prompt_key = key
    return prompt_key or negative_key or None


def lock_workflow_prompt(data: dict[str, Any], text: str) -> None:
    """Write look/prompt into RH or Comfy fieldValues (UI prompt lock)."""
    rh_key = rh_primary_prompt_field_key(data)
    if rh_key:
        _sync_runninghub_prompt_into_field_values(data, text)
        return
    key = comfy_primary_prompt_field_key(data)
    if not key:
        return
    values = dict(data["fieldValues"]) if isinstance(data.get("fieldValues"), dict) else {}
    values[key] = text
    data["fieldValues"] = values


def _comfy_media_group(item: dict[str, Any]) -> str | None:
    name = str(item.get("fieldName") or "").lower()
    base = name
    for suffix in ("_1", "_2", "_3"):
        if base.endswith(suffix):
            base = base[: -len(suffix)]
            break
    if base in _COMFY_IMAGE_FIELDS or base == "image":
        return "image"
    ct = _comfy_class_type(item)
    blob = f"{name} {ct}"
    if "video" in blob:
        return "video"
    if "audio" in blob:
        return "audio"
    if "image" in blob or "img" in blob:
        return "image"
    return None


def lock_workflow_media(data: dict[str, Any], refs: list[dict[str, Any]]) -> None:
    """Map look refs onto Comfy image/video/audio fieldValues. RH uploads at fire."""
    info = data.get("nodeInfoList")
    if not isinstance(info, list) or not refs:
        return
    keys: dict[str, list[str]] = {"image": [], "video": [], "audio": []}
    for item in info:
        if not isinstance(item, dict) or not item.get("fieldName"):
            continue
        group = _comfy_media_group(item)
        if group:
            keys[group].append(_node_info_key(item))
    values = dict(data["fieldValues"]) if isinstance(data.get("fieldValues"), dict) else {}
    for key in (*keys["image"], *keys["video"], *keys["audio"]):
        values[key] = ""
    used = {"image": 0, "video": 0, "audio": 0}
    for ref in refs:
        kind = str(ref.get("kind") or "image")
        if kind not in used:
            kind = "image"
        aid = ref.get("assetId") if "assetId" in ref else ref.get("asset_id")
        if aid in (None, ""):
            continue
        pool = keys[kind]
        idx = used[kind]
        if idx < len(pool):
            values[pool[idx]] = str(aid)
            used[kind] += 1
    data["fieldValues"] = values


_RH_BOOLEAN_TYPES = frozenset({"boolean", "bool", "switch", "toggle"})
_RH_NON_MEDIA_TYPES = _RH_BOOLEAN_TYPES | frozenset(
    {
        "list",
        "select",
        "combo",
        "enum",
        "dropdown",
        "number",
        "float",
        "integer",
        "int",
    }
)


def _rh_field_type(item: dict[str, Any]) -> str:
    return str(item.get("fieldType") or item.get("fieldDataType") or "").lower()


def _rh_comfy_widget_type(item: dict[str, Any]) -> str:
    raw = item.get("fieldData")
    parsed: Any = raw
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return ""
        try:
            parsed = json.loads(text)
        except (TypeError, ValueError):
            return ""
    if isinstance(parsed, list) and parsed and isinstance(parsed[0], str):
        return parsed[0].lower()
    return ""


def _is_rh_boolean_item(item: dict[str, Any]) -> bool:
    if not isinstance(item, dict):
        return False
    if _rh_field_type(item) in _RH_BOOLEAN_TYPES:
        return True
    return _rh_comfy_widget_type(item) in _RH_BOOLEAN_TYPES


_DESCRIBED_ENUM_RE = re.compile(
    r"(?:枚举值|enum)\s*[:：]\s*[\[［]([^\]］]+)[\]］]",
    re.IGNORECASE,
)


def _has_described_enum(item: dict[str, Any]) -> bool:
    text = " ".join(
        str(item.get(key) or "")
        for key in ("description", "fieldLabel", "descriptionEn")
    )
    return _DESCRIBED_ENUM_RE.search(text) is not None


def _standard_media_kind(item: dict[str, Any]) -> str:
    """Reference files named in a standard-model doc, not an enum."""
    desc = " ".join(str(item.get(key) or "") for key in ("description", "fieldLabel"))
    if _has_described_enum(item):
        return ""
    name = re.sub(r"[_\-\s]", "", str(item.get("fieldName") or "")).lower()
    if re.fullmatch(r"refvideoaudio\d*", name):
        return "video"
    if re.fullmatch(r"(ref)?images?\d*", name) or re.fullmatch(r"(ref)?imgs?\d*", name):
        return "image"
    if re.fullmatch(r"imageurls?\d*", name):
        return "image"
    if re.fullmatch(r"(ref)?videos?\d*", name) or re.fullmatch(r"videourls?\d*", name):
        return "video"
    if re.fullmatch(r"(ref|drive)?audios?\d*", name) or re.fullmatch(r"audiourls?\d*", name):
        return "audio"
    if re.search(r"参考视频|项视频|视频文件|上传视频", desc):
        return "video"
    if re.search(r"参考音频|项音频|音频文件|上传音频", desc):
        return "audio"
    if re.search(r"参考图|项图片|图片文件|上传图片", desc):
        return "image"
    return ""


def _is_rh_media_item(item: dict[str, Any]) -> bool:
    if not isinstance(item, dict):
        return False
    if _is_rh_boolean_item(item):
        return False
    t = _rh_field_type(item)
    if t in _RH_NON_MEDIA_TYPES:
        return False
    widget = _rh_comfy_widget_type(item)
    if widget in _RH_NON_MEDIA_TYPES:
        return False
    n = str(item.get("fieldName") or "").lower()
    if any(tok in t for tok in ("image", "img", "file", "media")):
        return True
    if t in {"video", "audio"} or n in {"image", "file", "video", "audio", "img"}:
        return True
    return bool(_standard_media_kind(item))


def _rh_media_kind(item: dict[str, Any]) -> str:
    standard = _standard_media_kind(item)
    if standard:
        return standard
    blob = " ".join(
        str(item.get(k) or "")
        for k in ("fieldType", "fieldDataType", "fieldName", "description")
    )
    lowered = blob.lower()
    if "video" in lowered or "视频" in blob:
        return "video"
    if "audio" in lowered or "音频" in blob:
        return "audio"
    return "image"


def _rh_slot_token(kind: str, index1: int) -> str:
    n = max(1, int(index1))
    if kind == "video":
        return f"视频{n}"
    if kind == "audio":
        return f"音频{n}"
    return f"图{n}"


def list_rh_media_fields(data: dict[str, Any]) -> list[dict[str, Any]]:
    info = data.get("nodeInfoList")
    if not isinstance(info, list):
        return []
    return [it for it in info if isinstance(it, dict) and _is_rh_media_item(it)]


def rh_media_slot_meta(data: dict[str, Any]) -> tuple[list[str], list[str]]:
    labels: list[str] = []
    kinds: list[str] = []
    counts = {"image": 0, "video": 0, "audio": 0}
    for item in list_rh_media_fields(data):
        kind = _rh_media_kind(item)
        counts[kind] = counts.get(kind, 0) + 1
        labels.append(_rh_slot_token(kind, counts[kind]))
        kinds.append(kind)
    return labels, kinds


def normalize_media_asset_ids(raw: Any, slot_count: int) -> list[str]:
    if raw is None:
        items: list[str] = []
    elif isinstance(raw, str):
        items = [p.strip() for p in raw.replace("\r", "").split("\n")]
    elif isinstance(raw, list):
        items = ["" if x is None else str(x).strip() for x in raw]
    else:
        items = [str(raw).strip()]
    cleaned: list[str] = []
    for item in items:
        if item in {"", "0"}:
            cleaned.append("")
            continue
        try:
            num = int(item)
        except ValueError:
            cleaned.append("")
            continue
        cleaned.append(str(num) if num > 0 else "")
    if slot_count <= 0:
        return cleaned
    out = list(cleaned[:slot_count])
    while len(out) < slot_count:
        out.append("")
    return out


def _hydrate_runninghub_media_vars(
    data: dict[str, Any],
    vars_out: dict[str, Any],
) -> None:
    if "mediaSlotLabels" not in vars_out and "mediaAssetIds" not in vars_out:
        return
    labels, kinds = rh_media_slot_meta(data)
    if "mediaSlotLabels" in vars_out:
        vars_out["mediaSlotLabels"] = labels
    if "mediaSlotKinds" in vars_out:
        vars_out["mediaSlotKinds"] = kinds
    if "mediaAssetIds" in vars_out:
        vars_out["mediaAssetIds"] = normalize_media_asset_ids(
            data.get("mediaAssetIds"),
            len(labels),
        )


def _hydrate_runninghub_prompt_vars(
    data: dict[str, Any],
    vars_out: dict[str, Any],
) -> None:
    if "promptText" not in vars_out and "prompt" not in vars_out:
        return
    if str(vars_out.get("promptText") or vars_out.get("prompt") or "").strip():
        return
    key = rh_primary_prompt_field_key(data)
    values = data.get("fieldValues")
    if not key or not isinstance(values, dict):
        return
    raw = values.get(key)
    if raw is None or str(raw).strip() == "":
        return
    text = str(raw)
    if "promptText" in vars_out:
        vars_out["promptText"] = text
    if "prompt" in vars_out:
        vars_out["prompt"] = text


def coerce_value(value: Any, field: dict[str, Any], *, writing: bool) -> Any:
    ftype = str(field.get("type") or "string")
    fid = str(field.get("id") or "")
    if ftype == "boolean":
        if isinstance(value, bool):
            return value
        if isinstance(value, (int, float)) and value in (0, 1):
            return bool(value)
        text = str(value).strip().lower()
        if text in {"1", "true", "yes", "on"}:
            return True
        if text in {"0", "false", "no", "off", ""}:
            return False
        raise ValueError(f"{fid} 应为布尔值")
    if ftype == "number":
        if value is None or value == "":
            if writing:
                raise ValueError(f"{fid} 应为数字")
            return None
        try:
            if isinstance(value, bool):
                raise ValueError
            if isinstance(value, float) and value.is_integer():
                return int(value)
            if isinstance(value, (int, float)):
                return int(value) if float(value).is_integer() else float(value)
            return int(str(value).strip())
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{fid} 应为数字") from exc
    if ftype == "string[]":
        if value is None:
            return []
        if isinstance(value, str):
            # One string = one element (internal newlines stay in that look).
            text = value.replace("\r", "")
            if writing:
                return [text]
            return [text] if text.strip() else []
        if isinstance(value, list):
            out: list[str] = []
            for x in value:
                text = str(x).replace("\r", "")
                # Strip ends of the whole element; keep internal newlines.
                stripped = text.strip()
                if writing:
                    out.append(stripped)
                elif stripped:
                    out.append(stripped)
            return out
        raise ValueError(f"{fid} 应为字符串数组")
    if ftype == "json":
        allow_list = fid in {"columns", "rows"}
        if value is None or value == "":
            if writing:
                raise ValueError(f"{fid} 须为对象")
            return [] if allow_list else {}
        if isinstance(value, dict):
            return value
        if isinstance(value, list) and allow_list:
            return value
        if isinstance(value, str):
            try:
                parsed = json.loads(value)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{fid} 不是合法 JSON") from exc
            if isinstance(parsed, dict):
                return parsed
            if isinstance(parsed, list) and allow_list:
                return parsed
            raise ValueError(f"{fid} 必须是对象")
        raise ValueError(f"{fid} 必须是对象")
    text = "" if value is None else str(value)
    if ftype == "enum":
        allowed = [str(x) for x in (field.get("enum") or [])]
        stripped = _fold_enum_token(text.strip(), allowed)
        if writing and allowed and stripped not in allowed:
            raise ValueError(f"{fid} 须为 {', '.join(allowed)} 之一")
        return stripped
    return text if ftype == "string" else text


def _fold_enum_token(text: str, allowed: list[str]) -> str:
    """Map model spellings onto the enum. Size uses ``*``; ``x`` / ``×`` fold when that hits."""
    if not text or text in allowed:
        return text
    folded = (
        text.replace("×", "*")
        .replace("x", "*")
        .replace("X", "*")
        .replace(" ", "")
    )
    for candidate in (folded, text.lower(), text.upper(), folded.lower()):
        if candidate in allowed:
            return candidate
    return text


def _as_str_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(x).replace("\r", "") for x in value]


def _file_ref_from_raw(raw: Any) -> str | None:
    if isinstance(raw, dict):
        for key in ("file", "from_file", "path"):
            val = raw.get(key)
            if isinstance(val, str) and val.strip():
                return val.strip()
    return None


def _resolve_look_file(file_path: str) -> Path:
    raw = str(file_path or "").strip()
    if not raw:
        raise ValueError("look 文件路径为空")
    path = Path(raw)
    try:
        if path.is_file():
            return path.resolve()
    except OSError:
        pass
    try:
        from asset_link import resolve_external_media_path

        hit = resolve_external_media_path(raw)
        if hit is not None:
            return hit
    except Exception:
        pass
    candidates: list[Path] = [Path.cwd() / raw]
    try:
        from extensions.paths import plugin_files_dir

        candidates.append(plugin_files_dir("fashion_studio") / Path(raw).name)
    except Exception:
        pass
    for cand in candidates:
        try:
            if cand.is_file():
                return cand.resolve()
        except OSError:
            continue
    raise ValueError(f"找不到 look 文件: {raw}")


def _read_look_file(file_path: str) -> str:
    resolved = _resolve_look_file(file_path)
    try:
        size = resolved.stat().st_size
    except OSError as exc:
        raise ValueError(f"无法读取 look 文件: {file_path}") from exc
    if size > _LOOK_FILE_MAX_BYTES:
        raise ValueError(
            f"look 文件超过 {_LOOK_FILE_MAX_BYTES} 字节: {file_path}"
        )
    try:
        text = resolved.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError(f"look 文件须为 UTF-8: {file_path}") from exc
    except OSError as exc:
        raise ValueError(f"无法读取 look 文件: {file_path}") from exc
    return text.replace("\r", "").strip()


def _coerce_sparse_string(raw: Any) -> str:
    path = _file_ref_from_raw(raw)
    if path is not None:
        return _read_look_file(path)
    return str(raw).replace("\r", "").strip()


def _parse_sparse_index_map(raw: dict[str, Any], *, field_id: str) -> dict[int, str]:
    out: dict[int, str] = {}
    for key, val in raw.items():
        try:
            idx = int(str(key).strip())
        except (TypeError, ValueError) as exc:
            raise ValueError(
                f"{field_id} 稀疏写须用数字下标键（如 \"0\"），收到: {key!r}"
            ) from exc
        if idx < 0:
            raise ValueError(f"{field_id} 下标不可为负: {idx}")
        out[idx] = _coerce_sparse_string(val)
    return out


MAX_LOOKS_PER_NODE = 8


def _enforce_look_cap(base: list[str], nxt: list[str]) -> list[str]:
    """One Look holds at most 8 rows. Nodes already over the cap stay editable."""
    limit = max(MAX_LOOKS_PER_NODE, len(base))
    if len(nxt) > limit:
        raise ValueError(
            f"单个 Look 节点最多 {MAX_LOOKS_PER_NODE} 条"
            f"（现有 {len(base)} 条，这次会变成 {len(nxt)} 条）。"
            "超过 8 条请在画布再建一个 batchLook 或 batchMultiLook，"
            "并为每个 Look 单独新建一台生成节点再连接。"
        )
    return nxt


def _sparse_merge_string_array(
    base: list[str],
    updates: dict[int, str],
) -> list[str]:
    out = list(base)
    for idx in sorted(updates):
        while len(out) <= idx:
            out.append("")
        out[idx] = updates[idx]
    return out


def _resolve_string_array_write(
    current: Any,
    raw: Any,
    field: dict[str, Any],
    *,
    sparse: dict[int, str] | None,
) -> list[str]:
    fid = str(field.get("id") or "")
    base = _as_str_list(current)
    if sparse is not None:
        if raw is not None:
            raise ValueError(f"{fid} 不可同时整表与下标稀疏写")
        nxt = _sparse_merge_string_array(base, sparse)
    elif isinstance(raw, dict):
        nxt = _sparse_merge_string_array(base, _parse_sparse_index_map(raw, field_id=fid))
    else:
        nxt = coerce_value(raw, field, writing=True)
    if fid == "looks":
        return _enforce_look_cap(base, list(nxt))
    return nxt


def apply_patch(
    data: dict[str, Any],
    schema: list[dict[str, Any]],
    patch: dict[str, Any],
) -> dict[str, Any]:
    patch = rewrite_patch_aliases(patch, schema)
    writable = {str(f["id"]): f for f in schema if f.get("writable")}
    # field_id -> (raw_or_None, sparse_or_None)
    planned: dict[str, tuple[Any, dict[int, str] | None]] = {}

    def _plan_indexed(fid: str, idx: int, text: str, key_s: str) -> None:
        field = writable.get(fid)
        if field is None:
            raise ValueError(f"不可写或未知字段: {fid}（来自 {key_s}）")
        if str(field.get("type") or "") != "string[]":
            raise ValueError(f"{key_s} 仅支持 string[] 下标写入")
        if idx < 0:
            raise ValueError(f"{key_s} 下标不可为负")
        prev_raw, prev_sparse = planned.get(fid, (None, None))
        if prev_raw is not None:
            raise ValueError(f"{fid} 不可同时整表与下标稀疏写")
        sparse = dict(prev_sparse or {})
        if idx in sparse:
            raise ValueError(f"重复下标: {key_s}")
        sparse[idx] = text
        planned[fid] = (None, sparse)

    for key, raw in patch.items():
        key_s = str(key)
        m_file = _INDEXED_FILE_RE.match(key_s)
        if m_file:
            fid = m_file.group(1)
            idx = int(m_file.group(2) or m_file.group(3) or "0")
            _plan_indexed(fid, idx, _read_look_file(str(raw).strip()), key_s)
            continue
        m = _INDEXED_FIELD_RE.match(key_s)
        if m:
            fid = m.group(1)
            idx = int(m.group(2) or m.group(3) or "0")
            _plan_indexed(fid, idx, _coerce_sparse_string(raw), key_s)
            continue
        if key_s not in writable:
            raise ValueError(f"不可写或未知字段: {key_s}")
        prev_raw, prev_sparse = planned.get(key_s, (None, None))
        if prev_sparse is not None:
            raise ValueError(f"{key_s} 不可同时整表与下标稀疏写")
        if prev_raw is not None:
            raise ValueError(f"重复字段: {key_s}")
        planned[key_s] = (raw, None)

    out = dict(data)
    values = dict(out["fieldValues"]) if isinstance(out.get("fieldValues"), dict) else {}
    for key, (raw, sparse) in planned.items():
        field = writable[key]
        if str(field.get("type") or "") == "string[]":
            storage_cur = (
                values.get(key)
                if field.get("storage") == "fieldValues"
                else out.get(key)
            )
            coerced = _resolve_string_array_write(
                storage_cur, raw, field, sparse=sparse
            )
        else:
            coerced = coerce_value(raw, field, writing=True)
        if field.get("storage") == "fieldValues":
            values[key] = coerced
        else:
            out[key] = coerced
    touched = set(planned)
    if "promptText" in touched and "prompt" in writable and "prompt" not in touched:
        out["prompt"] = out.get("promptText")
    if "prompt" in touched and "promptText" in writable and "promptText" not in touched:
        out["promptText"] = out.get("prompt")
    if "text" in touched and "promptText" in writable and "promptText" not in touched:
        out["promptText"] = out.get("text")
    if values:
        out["fieldValues"] = values
    if (
        ("promptText" in touched or "prompt" in touched)
        and isinstance(out.get("nodeInfoList"), list)
    ):
        _sync_runninghub_prompt_into_field_values(
            out,
            str(out.get("promptText") or out.get("prompt") or ""),
        )
        if not rh_primary_prompt_field_key(out):
            lock_workflow_prompt(
                out,
                str(out.get("promptText") or out.get("prompt") or ""),
            )
    primary = rh_primary_prompt_field_key(out) or comfy_primary_prompt_field_key(out)
    if (
        primary
        and primary in touched
        and "prompt" not in touched
        and "promptText" not in touched
    ):
        text = str(values.get(primary) or "")
        out["prompt"] = text
        out["promptText"] = text
    if "sceneDsl" in touched:
        import wm_dsl

        compiled = wm_dsl.compile_wm_dsl(out.get("sceneDsl"))
        out["scene"] = compiled["scene"]
        out["anim"] = compiled["anim"]
        out["objectCount"] = compiled["objectCount"]
        if "durationSec" not in touched:
            out["durationSec"] = compiled["durationSec"]
        if "fps" not in touched:
            out["fps"] = compiled["fps"]
        if "promptText" not in touched and "prompt" not in touched:
            out["promptText"] = compiled["promptText"]
            out["prompt"] = compiled["promptText"]
    if "sketchDsl" in touched:
        import sketch_dsl

        compiled = sketch_dsl.compile_sketch_dsl(out.get("sketchDsl"))
        out["dslStrokes"] = compiled["strokes"]
        if "ratio" not in touched:
            out["ratio"] = compiled["ratio"]
        if "background" not in touched:
            out["background"] = compiled["background"]
        if "promptText" not in touched and "prompt" not in touched:
            out["promptText"] = compiled["promptText"]
            out["prompt"] = compiled["promptText"]
    if "annotateDsl" in touched:
        import annotate_dsl

        out["annotateDsl"] = annotate_dsl.compile_annotate_dsl(out.get("annotateDsl"))
    return out
