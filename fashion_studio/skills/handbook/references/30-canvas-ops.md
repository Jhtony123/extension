# 画布操作手册

操作 skill：`canvas_edit`（确认点与 Look 栏位以它为准）。本分册是工具顺序与页面地图。

## 页面

| 页面 | hash | 主脑 |
|------|------|------|
| 创作中心 | `#/studio` | 列表入口；要落地先查画布 |
| 画布编辑器 | `#/canvas?id=<canvas_id>` | 创建/改节点会切到该 hash；用户关右侧栏不卸画布 |
| 素材库 | `#/assets` | skill `asset_library` |
| 提示词模板 | `#/prompts` | 用户自选模板；主脑用节点字段 |
| 历史 | `#/history` | `query_tasks` 只读；授权后 `canvas_recall`，不要点历史页召回 |
| 设置 | `#/settings` | 模型/Key 走 `model_config`，不要去宿主设置中心 |

## 找或建画布

1. 先 `fashion_studio__canvas_current`。本会话已经在改的那张记为 A。
   - **还没有 A**：已挂载 → 该 `canvas_id` 已确认（告诉用户正在用《name》）。用户点名另一张则用点名的。
   - **已有 A**：打开的仍是 A，或 `none_mounted`，继续 A。打开的是 B 且用户点名了 B（名称、「当前这张」「我刚建的」、cite 的 canvasId）才换到 B。打开的是 B 但没点名，先问继续 A 还是改到 B，得到回答前禁止写入。
2. 还没有 A 且 `none_mounted` 时，再 `fashion_studio__query_canvases`（`group_id` / `keyword` / `limit`）。`keyword` 按画布名模糊匹配。已有 A 且未挂载：不要改去问列表。
3. **0 张且还没有 A**：`fashion_studio__canvas_create(name=对话主题)`，名称必须全局唯一，把 `canvas_id` + `open_hash` 告诉用户。重名会失败，不要加 `_id` 后缀凑数。删除画布会把文件夹改名为 `原名_已删除画布`，同名可再建。
4. **≥1 张、未挂载、且还没有 A**：列出 `id` + `name`，**问用哪一张**。用户说「新建」再 create。未点名禁止猜一张就写。
5. 立刻 `fashion_studio__canvas_get_graph(canvas_id)` 看 id / type / 提示词摘要。需要 looks / sceneDsl / 标注 / 表格时加 `include=looks,sceneDsl,annotateDsl,table`（可选 `refAssetIds,lookRefAssetIds`）；长提示词用 `prompt_chars`（默认 240）。多节点契约用 `canvas_get_nodes`。有圈选的节点默认带 `annotate_marks` / `annotate_note`。

## 读节点再写

| 工具 | 何时 |
|------|------|
| `canvas_get_node` | 每个要改的 cite / 目标节点先读 `vars` `schema` `ports` `incomingMedia` 和只读 `runtime` |
| `canvas_get_nodes` | 同一画布批量读契约（最多 20，`node_ids`） |
| `canvas_patch_node` | 精确改字段；**patch 只含要改的键** |
| `canvas_annotate_redraw` | 标注默认收口：烧图 + 新建 `aiGenerate` + 提交。人类禁止时把 `apply`/`redraw`/`run` 设 false |
| `canvas_apply_annotate` | 只把已有 `annotateDsl` 烧进像素 |
| `canvas_run_generate` | 提交已准备好的生成节点（默认 `ensure_upstream`：空工具/画板/白模 latch 先本地跑） |
| `canvas_run_node` | 本地节点：`resize`/`combine`/`gridCrop`/`framePair`、画板出线稿、白模 latch（须编辑器已打开） |
| `canvas_current` | 打开中画布（最近心跳）。无挂载 `none_mounted` |
| `canvas_cancel` | 授权后停节点 / Look 子节点。不要点停止 |
| `canvas_recall` | 授权后召回；已有文件 `already_present` |
| `canvas_focus` | 视口对准节点（nonce latch）。add / apply_plan / recipe 默认 follow |
| `canvas_apply_recipe` | 命名配方 → apply_plan：`qwen_still` / `ref_swap` / `look_batch`。`recipe_id=list` 列目录。不开火 |
| `canvas_result` | 终态产物 + `heal_hints` + `preview_url` / `file_path`。Look 带 `children` |
| `canvas_add_nodes` / `canvas_patch_nodes` | 同一画布批量（最多 20）。每项字段与单条 add/patch 相同 |
| `canvas_apply_plan` | 原子编排 add/patch/connect/delete（合计 20）。先 `dry_run=true`（预检含 connect/delete 与同单 add 的 `node_id`）；失败整单回滚。**不要**先手动 snapshot，本工具会自己拍 |
| `canvas_validate` | 改图后只读 lint：悬空连线、batch 外挂、图N 无 incoming、source_missing、空提示词 |
| `canvas_snapshot` / `list_snapshots` / `restore` | 快照列表（每画布 20 份，带 note）。**不是** `since_version` 的字段 diff。restore 可用 `expected_version` 走 CAS |
| `canvas_update_node` | 旧 prompt 或只改 `x`/`y`；精确字段优先 patch |
| `canvas_import_rh_api` | 仅 `【RH API对接】`：AI 应用或标准模型 openapi/v2 路径都写入超市并绑定当前 `runninghub` 节点。不要编参数、不要改成自定义节点、不要提交 |
| `canvas_add_node` | 新节点。`type` 见 `10-nodes-catalog.md`。省略坐标；`connect_from`/`connect_to` 会避让 |
| `canvas_delete_node` | 删节点及连线 |
| `canvas_connect` | `kind=media\|prompt` |
| `table_get` | 按列名读分镜表；`offset`/`limit`/`columns` 切片。不要整表回写 |
| `table_set_cells` | 只改列出的格子。`col` 用列名；素材列写数字 id；`mode=set\|append\|remove\|clear` |
| `table_insert_rows` | 追加或插入行，不改已有行。`at=append` 先填表尾空行 |
| `table_delete_rows` / `table_edit_columns` | 按行下标或 id 删行；`op=add\|remove\|update` 改列 |
| `table_import` / `table_export` | 整表替换（会覆盖）/ 导出 xlsx。继续编辑不要 import |
| `canvas_disconnect` | `edge_id` 或 source+target |
| `canvas_rename` | 改画布名 |

cite：`@ext:fashion_studio/node:{canvasId}:{nodeId}`。可多条，各 get 一次再分别 patch。

打开中的画布由编辑器 version CAS 自动保存。禁止 `update_canvas.flow_json` / `canvas_save_flow`。

## 素材怎么进节点

| 目标 | 做法 |
|------|------|
| `batchLook` | `insert_asset` → patch `refAssetIds`（可选 `refRoles`/`refKinds`） |
| `batchMultiLook` | patch `lookRefAssetIds` 与 `looks` 对齐；一行多个 id 用逗号 |
| `dataTable` | `table_get` + `table_set_cells` / `table_insert_rows`。参考写数字 id，`append` 不覆盖。`table_import` 会整表替换。不接线。细则 `41-storyboard-table.md` |
| 其它生成/工具 | `mediaInput` + `asset_id` + `connect_to`（`kind=media`） |
| 库「发送AI」 | 正文已有 `asset_id`/`title`，**直接用**，不要再 insert 会话路径 |
| 用户只说了名称 | `asset_library` 查到 id 再挂 |

只改某一行 look：`{"looks[1]":"新词"}` 或 `{"looks":{"1":"新词"}}`。勿整表替换 `looks`+`lookRef*`。`systemPrompt` 只给图像 Look；视频任务不要写（会拼进每一条 look）。

## 连线

- 素材 → 生图/RH/Comfy/工具：`media`
- 白模 → 视频：`media`
- 画板 → 生图：`media`
- 便签/工具箱 → 生图：`prompt`
- **禁止** `mediaInput` → batch / `dataTable`
- **禁止** `dataTable` → 引擎
- Look 只连一台已确认的生成节点，一台生成节点也只接一个 Look。超过 8 条拆开后每个 Look 单独 add 一台再 connect（素材/提示词在 Look 上）

## 确认点（工作区落到画布）

工作区可以先对方案。一旦「做到画布上」：

1. 查画布并确认目标（上节）。
2. **空画布**：提出要建的节点清单（type + 用途），等点头再 add。
3. **已有节点**：复述现有，问写入哪些还是再加新的。未确认禁止再堆一套。
4. 已 cite 的节点视为已确认，get 后按需 patch。
5. 人类明确要求生成走 skill `generate_run`（`canvas_run_generate` / `canvas_look_run`）。不要点页面按钮。白模 / 画板 / 工具走 skill `node_run`。取消 / 召回走 `canvas_cancel` / `canvas_recall`。图像标注二次改图走 `canvas_annotate_redraw`。关画布不取消进行中的 Job。

## 工具边界（读不全 / 不能批 / 勿踩）

| 事实 | 含义 |
|------|------|
| `canvas_get_graph` 是摘要 | 默认每节点：id/type/x/y/label/`prompt` 前 240 字/`status`/`asset_id`/`incomingMedia`；有圈选时 `annotate_marks` / `annotate_note`。`include=looks,sceneDsl,annotateDsl,table,refAssetIds,lookRefAssetIds` 才带这些字段；`table` 只有列和前 3 行预览，全表用 `table_get`；`prompt_chars` 改截断；`fields` 只留指定键（id/type 始终保留）。**没有** schema |
| `canvas_get_node` 是 NVC + runtime | `vars` 只含 `schema_for(type)` 白名单（含 `aiVideoGenerate.mode` 与 resize 的 `sizePreset`/`edge`/`width`/`height`/`fit`，以及 combine/gridCrop/imageEdit/videoEdit 常用字段）。`runtime` 只读：`status` / `resultUrl` / `resultAssetId` / `errorMessage` / `historyTaskId` / `jobId` / `lastJobId` / `comfyPromptId` / `remoteTaskId` / `taskId`。不要把 runtime 写回 patch |
| `canvas_current` | 打开中画布（最近心跳）。先调它。本会话已在改 A 时，打开的若是另一张且用户没点名，先问再写 |
| 批量 MCP | `canvas_add_nodes` / `canvas_patch_nodes` / `canvas_get_nodes` 同一画布最多 20 项。connect/delete 要一批走 `canvas_apply_plan`（合计 ≤20）。同单要 patch/connect 刚 add 的节点时，`add[].node_id` 必填。Look 正文逐条 `looks[i]` / `looks[i]_file`，禁止一次倒入整个 `looks` |
| `query_canvases` | 可用 `keyword` 按名称模糊匹配。仅当本会话还没有画布、且 `canvas_current` 为 `none_mounted` 时才问用哪张 |
| `query_tasks` | 可用 `canvas_id` 收窄；`offset` 翻页；`summary=true` 省略 `prompt_used`/`params_json` |
| `canvas_patch_node` 被拒 | 返回 `writable_keys`（来自 `schema_for`），按白名单改 patch，不要猜字段 |
| `get_canvas` / `update_canvas` / `canvas_save_flow` / `insert_task` | 已从 Agent ToolGroup 隐藏；UI 编辑器仍可用。**禁止**当读图/改图/补历史用 |
| FC schema 几乎全是 string | `patch` / `nodes` / `patches` 用对象或 JSON 字符串皆可。`canvas_id` 也可当字符串。别发明未声明参数（`additionalProperties: false`） |

`resize` 字段（`sizePreset` / `edge` / 自定义宽高）见 `10-nodes-catalog.md`「resize 怎么 patch」。比例模式不要只写 `width`/`height`。主脑用 `canvas_add_node`，不必代点侧栏。
