---
name: page_assist
description: >-
  结合用户点选的印象画布页面元素 cite 与本插件 MCP 工具，回答素材库 / 画布相关问题。
---

# 印象画布 — 页面协同助手（page_assist）

激活后的目录与生成/画布细则：先读 `ext_fashion_studio__handbook`（`list_refs` → `load`）。本 skill 只管 **已发送的页面 cite** 与可点控件。没 cite、只打开画布 → `canvas_edit`。

## 何时使用

- 用户已在管理页通过 Design Mode 点选元素并**发送** `@ext:fashion_studio/el:…` chip（会话已激活本插件 ToolGroup + 本 skill）。
- 用户问题涉及素材库、画布节点、生成任务或设置页可见控件，且需结合落库数据作答。
- 用户还在**工作区**聊提示词、尚未点选页面，但要把方案落到画布：改用 skill `canvas_edit`（先确认画布，再确认节点，最后写入）。
- **不要**在仅打开管理页、仅插入 chip 未发送、或仅 `/ext:fashion_studio`（无 el）时假定本 skill 已加载。

## 治理元数据

| 字段 | 值 |
|------|-----|
| `id` | `ext_fashion_studio__page_assist` |
| `forbidden_actions` | `page_assist_click_generate`, `page_assist_click_stop`, `page_assist_click_builtin_engine_run`, `page_assist_click_comfy_import`, `page_assist_click_mapping`, `page_assist_click_market_save`, `page_assist_click_remap`, `page_assist_click_sketch_export`, `page_assist_click_wm_record` |
| `click_admission` | `deterministic_reject_run_controls` + `deterministic_reject_comfy_author_ui` |

G-A11（Run）与 G-A13（Author UI）正交：禁的是**点**开火与首次导入向导，不是「什么都不能点」。可点填参、上传参考图（如 `fs-upload-assets`）等非运行、非 Author UI 控件。人类明确要求生成走 skill `generate_run`（MCP），不要点按钮。

### G-A11 Run：禁止点生成 / 停止

点选命中生成、停止、或内置引擎运行 → 确定性拒绝。`comfyui` 节点的生成/停止与 `fs-gen-run` / `fs-gen-stop` **同等禁区**。授权开火走 MCP，不是代点。

- 禁止：`page_assist_click_generate`（`fs-gen-run`）
- 禁止：`page_assist_click_stop`（`fs-gen-stop`）
- 禁止：`page_assist_click_builtin_engine_run`

主脑可以 `canvas_add_node` / `insert_asset` / `canvas_patch_node` 写 image `asset_id`、选用已有 Catalog 行。人类明确要求生成：`generate_run`。图像标注二次改图走 MCP `canvas_annotate_redraw`。不要点 `fs-gen-run` / `fs-annotate-apply` / `fs-look-prepare`。

### G-A13 Author UI：导入 / 映射 / 保存 / 重新映射（选用已有行 ≠ 代勾选）

与 G-A11 正交：管用户 Author persist，不是第二条生成/停止禁区。点选命中导入 JSON、勾选映射、保存到超市、重新映射 → 确定性拒绝。

- 禁止：`page_assist_click_comfy_import`（`fs-comfy-import`）
- 禁止：`page_assist_click_mapping`（`fs-comfy-mapping`）
- 禁止：`page_assist_click_market_save`（`fs-comfy-market-save`）
- 禁止：`page_assist_click_remap`（`fs-comfy-remap`）

**选用已有行 ≠ 代勾选。** Editor 准备可写已存在的 `marketAppId`；禁止用 page_assist 走首次导入向导来完成选用。主脑做本机 Comfy 节点走 `custom_node` upsert，或只提示用户在 `comfyui` 节点导入。

## 稳定控件 id（Design Mode css_path）

| id | 含义 | 可点 |
|----|------|------|
| `fs-upload-assets` | 素材库「上传素材」 | 是 |
| `fs-assets-library-tab` / `fs-assets-trash-tab` | 素材库 / 垃圾桶切换 | 是 |
| `fs-node-{type}-{id}` | 画布节点壳（如 `fs-node-mediaInput-3`） | 是 |
| `fs-annotate-apply` | 标注灯箱「应用」 | **否**（走 `canvas_annotate_redraw`） |
| `fs-annotate-crop` / `fs-annotate-split` | 标注灯箱裁切 / 分割 | 是 |
| `fs-save-to-library` | 存入素材库 | 是 |
| `fs-gen-run` / `fs-gen-stop` | 生成 / 停止（含 `comfyui` / 工具运行） | **否**（G-A11；开火走 MCP） |
| `fs-sketch-export` / `fs-wm-record` | 画板出线稿 / 白模录制 | **否**（走 `canvas_run_node`） |
| `fs-look-prepare` | Look 铺开下游节点 | **否**（走 `canvas_look_prepare`） |
| `fs-comfy-import` / `fs-comfy-mapping` / `fs-comfy-market-save` / `fs-comfy-remap` | 导入 / 勾选映射 / 保存超市 / 重新映射 | **否**（G-A13） |

## 工作流程

1. **先读 cite**：`el` 摘要（tag、text、css_path）或正文里的 `@ext:fashion_studio/node:{canvasId}:{nodeId}`。
2. **点到画布节点壳**（`fs-node-{type}-{id}`）或 node cite：先 `fashion_studio__canvas_get_node` 拿 vars/schema，再答或 `canvas_patch_node` 写回。不要靠 DOM 文案猜字段。
   - `batchLook` / `batchMultiLook`：写入以 `canvas_edit` 为准（逐条 `looks[i]`，图像才写 `systemPrompt`，不要重写已正确的参考栏）。要对齐「生成图 → multi-look 参考」：`query_assets(source=ai_generated)`，读 `ai_metadata.generation.prompt` / `lookIndex`；已有正确 lookRef 则只 patch `looks[i]`，否则再写 `lookRefAssetIds[i]`。Look 只连一台引擎，一台引擎只接一个 Look。授权走 `generate_run`。
   - `runninghub` / `aiGenerate` / `aiVideoGenerate` / 工具节点：文本可 `patch`。参考图仍 `insert_asset` 后建 `mediaInput` 并 `connect_to`。不要写 `mediaAssetIds`。不要点运行。人类明确要求生成走 `generate_run`。没 cite、只打开画布时改走 `canvas_edit`。
   - 用户从素材库点「发送AI」时，正文会带已入库 `asset_id=…`、`title=…`（及 tags/group）并附上会话附件。挂节点直接用这些 id，不要再 `insert_asset` 会话路径。
3. **再调本插件 `mcp_tools`**：
   - 素材：skill `asset_library` — `fashion_studio__query_assets`（keyword/tag）/ `get_asset` / `update_asset` / `list_groups` / `list_asset_tags`
   - 画布只读：`fashion_studio__query_canvases` / `canvas_get_graph` / `canvas_get_node` / `canvas_get_nodes`（不要用 `get_canvas` 拉整份 flow_json）
   - 画布编排（新建/改节点）：改用 skill `canvas_edit`（确认画布 → 读图 → 确认节点 → 再写）与 `fashion_studio__canvas_*`
   - 新节点种类：改用 skill `custom_node` 与 `fashion_studio__custom_node_*`
   - 生成 / TTS / ASR 模型与 API Key：改用 skill `model_config` 与 `fashion_studio__list_models` / `upsert_model` / `set_model_secret`
   - 历史 / 失败原因：`fashion_studio__query_tasks`；日志 L0 `query_logs`。授权后取消 / 召回走 `canvas_cancel` / `canvas_recall`（见 handbook `references/33-runtime.md`）
4. 综合 cite 与工具结果作答；禁止自动 `/ext:` 或静默激活。

## 素材存储提示

- 用户本机选图默认 `storage_mode=link`（只引用路径，不复制）。`source_missing=true` 时说明「源文件不可用」并给出 `origin_path`。
- AI/工具产出仍为 `copy`（插件目录）。

对外 skill 名：`ext_fashion_studio__page_assist`（origin=`extension`）。
