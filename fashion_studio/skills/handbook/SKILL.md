---
name: handbook
description: >-
  印象画布激活后的目录索引。用户要生图/生视频/白模/线稿/图像标注/RunningHub/Comfy/自定义节点/素材库/配模型/加画布节点，
  或查生成历史/召回/失败日志，或刚打开插件不知从哪下手时使用。先 list_refs，再按意图 load 分册与对应操作 skill。
---

# 印象画布 — 技能手册（handbook）

插件 ToolGroup 激活后**先读本 skill**。本文件只做路由；细则用 `list_refs` → `load`。

对外 skill 名：`ext_fashion_studio__handbook`（origin=`extension`）。

## 渐进加载

| 层 | 动作 |
|----|------|
| L1 | 本文件（意图 → 分册 / 操作 skill） |
| L2 | `skill_find` `{"action":"list_refs","name":"ext_fashion_studio__handbook"}` |
| L2 | `{"action":"load","name":"ext_fashion_studio__handbook","ref":"references/<分册>.md"}` |
| 操作 | 再 `read` 对应操作 skill（`canvas_edit` / `asset_library` / …）后调工具 |

**不要**把全部分册一次 load。按用户当前意图只 load 1–2 份。

## 意图 → 分册 / skill

| 用户在说 | load 分册 | 再读操作 skill |
|----------|-----------|----------------|
| 刚激活 / 「画布怎么用」/ 「有哪些节点」 | `references/10-nodes-catalog.md` | `canvas_edit` |
| 生图 / 出图 / 换装 / 静帧 | `references/28-generate-run.md` | `generate_run`；引擎用 `22` 或 `23` |
| 生视频 / 首帧 / 首尾帧 | `references/28-generate-run.md` | `generate_run`；引擎用 `22` 或 `23` |
| 用户自己点名内置图像节点或内置视频节点 | `references/20-generate-qwen.md` / `21-generate-wan.md` | 不要主动建议；明确生成时 `generate_run` |
| RunningHub / RH 应用 | `references/22-generate-runninghub.md` | `canvas_edit`；明确生成时 `generate_run` |
| RunningHub API 对接 / 粘贴 call-api 文档 | `references/22-generate-runninghub.md` | `canvas_edit`；只调 `canvas_import_rh_api`，不要提交 |
| ComfyUI / 本机 workflow / 超市行 | `references/23-generate-comfyui.md` | `canvas_edit`；明确生成时 `generate_run`；新种类走 `custom_node` |
| 「做一种新节点」/ HTTP 厂商 / 品牌工具箱 | `references/24-generate-custom.md` | `custom_node` |
| 白模 / T 台 / 运镜灰盒 | `references/25-white-model.md` | `white_model` |
| 线稿 / 2D 画板 / 草图 | `references/26-sketch-board.md` | `sketch_board` |
| 圈选 / 标注 / 局部重绘指示 | `references/27-annotate-dsl.md` | `image_annotate` |
| 帮我生成 / 出图 / 跑视频 / Look 批量开火 | `references/28-generate-run.md` | `generate_run` |
| 停一下 / 取消生成 / 召回 / 找回结果 | `references/33-runtime.md` | `generate_run`（`canvas_cancel` / `canvas_recall`） |
| 运行缩放/拼接 / 出线稿 / 录白模 | `references/28-generate-run.md` | `node_run` |
| 建画布 / 改节点 / 连线 / 落到画布 | `references/30-canvas-ops.md` | `canvas_edit` |
| 素材库 / 分组 / 标签 / 「库里那张」/ 材质细节不够清要局部截参考 | `references/31-assets.md` | `asset_library` |
| 配 Key / 加模型 / 默认供应商 | `references/32-models.md` | `model_config` |
| 生成失败 / 卡住 / 历史 / 召回 / 取消 / 查日志 | `references/33-runtime.md` | `query_tasks` + L0 `query_logs`；明确要求后 `canvas_cancel` / `canvas_recall` |
| 电商批量 / 线稿生图 / 白模生视频 等组合 | `references/40-recipes.md` | `canvas_apply_recipe` + 配方里点名的 skill |
| 分镜表 / 对着表改格子 / 把一行抄到生成 | `references/41-storyboard-table.md` | `canvas_edit` |
| Design Mode 点选了页面元素 | — | `page_assist`（禁点生成/导入） |

## 硬规则（所有分册共用）

- **本轮已授权出图**（任务开头说「帮我生成 / 出图」）：画布、Look、引擎都视为已确认。立刻 add+connect 并开火，不要再问，不要让人自己挂节点。未授权才走下面的确认。
- **未授权才确认后再写。** 先 `canvas_current`。本会话还没写过画布：打开中的视为已确认；否则 `query_canvases` → 0 张才 `canvas_create`，≥1 张且未挂载再问用哪张。本会话已经在改画布 A：打开的仍是 A 或未挂载就继续 A；打开的是 B 且用户点名了 B（名称、「当前这张」「我刚建的」、cite 的 canvasId）才换；没点名则先问继续 A 还是改到 B，得到回答前禁止写入。然后 `canvas_get_graph` → 确认节点 → 才 `add` / `patch` / `connect`。用户 cite 了 `@ext:fashion_studio/node:{canvasId}:{nodeId}` 视为该节点已确认。
- **明确授权才开火。** 人类说「帮我生成图片/视频/音频」等才 `canvas_run_generate` / `canvas_look_run`。任务开头已经授权则写完 Look 立刻开火，不要再弹选项。运行缩放/出线稿/录白模走 `canvas_run_node`（skill `node_run`）。停 / 召回走 `canvas_cancel` / `canvas_recall`。未授权只搭图写参数。不要点 `fs-gen-run` / `fs-gen-stop` / `fs-sketch-export` / `fs-wm-record`。细则 `28-generate-run.md`。空的上游 RH/Comfy 不自动提交。
- **Look 一台引擎，一台引擎一个 Look。** `batchLook` / `batchMultiLook` 只 connect **一个**生成节点；同一台生成节点也只接 **一个** Look。超过 8 条拆成多个 Look 后，每个 Look 单独 `add` 一台再 connect，禁止多台 Look 接到同一台。素材与提示词写在 Look 上，不要在生成节点写 prompt/参考。用户已点名引擎或本轮已授权出图 → **立刻** add+connect；授权后从 Look 提交。不要让人去 Dock 挂。
- **素材 token：** 写生成节点提示词必须用 `canvas_get_node` 的 `incomingMedia[].token`（`图1`/`图2`/`视频1`/`音频1`）。**`dataTable` 单元格按该行 `asset[]` 参考的 kind 从 1 编号**（行内第一张视频是 `视频1`），不要去读表节点的 incomingMedia（表没有）。禁止 `image1`/`video1`。以画布 media 连线顺序为准，忽略会话附件顺序。
- **patch 只含要改的键。** 未知键会被拒。参考图已正确时不要重写 `refAssetIds` / `lookRef*`。
- **禁止**整表重写 `update_canvas.flow_json` / `canvas_save_flow`（那是编辑器 CAS）。
- **分镜表**读写走 `table_get` / `table_set_cells` / `table_insert_rows` / `table_delete_rows` / `table_edit_columns`。禁止 `canvas_patch_node` 传 `rows`/`columns`。素材列写数字 id，继续编辑用 `append` / `insert`，不要整表替换。
- **Look / 分镜表**不要外挂 `mediaInput`；`dataTable` 参考写单元格，且不要把表连到生成引擎。其它生成/工具节点参考图才 `mediaInput` + `connect`（`kind=media`）。禁止写 `mediaAssetIds`。
- **Look 共用约束 `systemPrompt` 只给图像。** `batchLook` / `batchMultiLook` 这一栏会拼进每一条 look。接到视频引擎时禁止写（有残留则清空），公共词写进各行 `looks[i]`。

## 操作 skill 速查

| skill | 公开名 | 何时 |
|-------|--------|------|
| `handbook` | `ext_fashion_studio__handbook` | 激活后路由；本文件 |
| `canvas_edit` | `ext_fashion_studio__canvas_edit` | 建画布、增删改节点、连线 |
| `asset_library` | `ext_fashion_studio__asset_library` | 查/改素材、分组、标签 |
| `model_config` | `ext_fashion_studio__model_config` | 模型行与 API Key |
| `custom_node` | `ext_fashion_studio__custom_node` | 新节点种类（不是往画布拖内置节点） |
| `white_model` | `ext_fashion_studio__white_model` | 只写 `sceneDsl` |
| `sketch_board` | `ext_fashion_studio__sketch_board` | 只写 `sketchDsl` |
| `image_annotate` | `ext_fashion_studio__image_annotate` | 圈选后默认 `canvas_annotate_redraw` 做完全程 |
| `generate_run` | `ext_fashion_studio__generate_run` | 人类明确要求生成后 MCP 提交 |
| `node_run` | `ext_fashion_studio__node_run` | 授权后跑工具 / 画板 / 白模闩锁 |
| `page_assist` | `ext_fashion_studio__page_assist` | 已发送页面 cite；G-A11/G-A13 |

## 工具域（激活后已在 ToolGroup）

| 域 | 工具前缀 | 先读 |
|----|----------|------|
| 画布图操作 | `fashion_studio__canvas_*` | `30-canvas-ops.md` + `canvas_edit` |
| 分镜表 | `fashion_studio__table_get` / `table_set_cells` / `table_insert_rows` / `table_delete_rows` / `table_edit_columns` / `table_import` / `table_export` | `41-storyboard-table.md` |
| 素材 | `fashion_studio__query_assets` / `get_asset` / `insert_asset` / `asset_crop` / `update_asset` / `*_group*` | `31-assets.md` |
| 模型 | `fashion_studio__list_models` / `get_model_schema` / `upsert_model` / `set_model_secret` | `32-models.md` |
| 自定义种类 | `fashion_studio__custom_node_*` | `24-generate-custom.md` |
| 白模场景库 | `fashion_studio__wm_scene_*` | `white_model` |
| 任务历史 | `fashion_studio__query_tasks` / `canvas_cancel` / `canvas_recall` / `canvas_current` / `canvas_result` | `33-runtime.md`；query 只读；停/召回须授权；终态看图走 result |
| 系统日志 | L0 `query_logs` | `33-runtime.md`；`scope=system` + `filter=fashion_studio` |

下一步：`list_refs` 看分册树，再 `load` 上表对应 `references/*.md`。
