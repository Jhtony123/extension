---
name: canvas_edit
description: >-
  按用户指令创建/重命名印象画布，并增删改节点、连接节点。工作区聊生图/生视频提示词后要落到画布、
  或用户说「建一张画布」「做到画布上」「加个生图节点」「改提示词」「连上素材」时使用。
  先查画布并确认目标，再确认节点，最后才写入。人类明确要求生成时改走 skill generate_run。
---

# 印象画布 — 画布编排（canvas_edit）

## 何时使用

- 用户要**新建画布**、**改画布名**、或在已有画布上**加/改/删节点、连线**。
- 用户在**工作区对话**（没打开画布）里先聊生图 / 生视频提示词，随后说「做到画布上」「去画布实现」，或主脑自己规划要落到画布。
- 会话已激活本插件工具组（`/ext:fashion_studio`）。本 skill 在 Design Mode 点选发送后也会装入。
- **不要**点页面生成按钮。人类明确要求生成 → skill `generate_run`（`28-generate-run.md`）。白模 / 画板 / 工具走 skill `node_run`。其它节点加好后若未授权生成，停在确认点。`canvas_run_generate` 默认 `ensure_upstream` 会先本地跑空的上游工具/画板/白模 latch；空 RH/Comfy 会挡住。关画布不取消进行中的 Job。

对外 skill 名：`ext_fashion_studio__canvas_edit`（origin=`extension`）。

## 文档索引

激活后先读 `ext_fashion_studio__handbook`（`list_refs` → `load` 分册）。本 skill 管确认点与写入。

| 需要 | load |
|------|------|
| 节点选型 / 案例 | `references/10-nodes-catalog.md` |
| RH / Comfy | `references/22-generate-runninghub.md` / `23-generate-comfyui.md` |
| 画布工具顺序 | `references/30-canvas-ops.md` |
| 历史 / 召回 / 日志 | `references/33-runtime.md` |
| 组合配方 | `references/40-recipes.md`（`qwen_still` / `ref_swap` / `look_batch` 可用 `canvas_apply_recipe`） |
| 分镜表协同 / 原子改格 | `references/41-storyboard-table.md` |

## 工作区落到画布（必守）

工作区可以先写提示词、对方案。一旦要**进画布实现**（用户要求或主脑规划），必须停在确认点，禁止直接 `add_node` / `patch_node`。**例外：本轮已明确授权出图**（任务开头说「帮我生成 / 出图」）视为画布+Look+引擎已确认，当轮直接落节点，不要再问。

1. **查画布**：先 `fashion_studio__canvas_current`。本会话已经在改的那张记为 A（上一轮写入，或对话里已确认的 `canvas_id`）。
   - **本会话还没有 A**：已挂载就用返回的 `canvas_id`（告诉用户「正在用打开中的《name》」）。用户点名另一张则用点名的。`none_mounted` 再 `fashion_studio__query_canvases`。**0 张**：`fashion_studio__canvas_create`（`name` 用对话主题），把 `canvas_id` 与 `open_hash` 告诉用户。**≥1 张**：列出 `id` + `name`，**问用户用哪一张**。用户说「新建」再 `canvas_create`。未点名禁止猜一张就写。
   - **已有 A，当前打开的仍是 A，或 `none_mounted`**：继续改 A。没打开不要因此去问列表或新建。
   - **已有 A，当前打开的是另一张 B，且用户点名了 B**（画布名、「当前这张」「我刚建的」，或 cite 的 canvasId 是 B）：改到 B，告诉用户已从《A》换到《B》。
   - **已有 A，当前打开的是 B，这句话没点名换画布**：先停，问「这场对话一直在改《A》，你现在打开的是《B》。继续改 A，还是改到 B？」得到回答前禁止写入。
2. **读图**：有 `canvas_id` 后立刻 `fashion_studio__canvas_get_graph`，看已有节点的 id / type / 提示词摘要。要 looks / sceneDsl / 标注 / 表格时加 `include=looks,sceneDsl,annotateDsl,table`（表格只是预览，全表 `table_get`；禁止把 `get_node.vars.rows` 当写回底稿）；多节点用 `canvas_get_nodes`。节点若已有圈选会带 `annotate_marks` / `annotate_note`。
3. **确认节点后再写**：
   - **画布空**：先提出要建的节点（类型 + 用途，如 `textNote` 放提示词、`runninghub` 或 `comfyui` 出图、`batchLook` 共用参考批量 / `batchMultiLook` 每 look 各配参考），**等用户点头**再 `canvas_add_node`。方案若是 Look 批量且**尚未授权出图**，默认只提议 Look 节点。**本轮已授权出图或用户已点名引擎**：同一轮把 Look + 一台引擎一起 add+connect，不要再问、不要让人去 Dock 挂。未点名引擎时用 RH 或 Comfy，不要默认内置图像/视频节点。
   - **已有节点**：先复述现有节点，问是写入其中哪些，还是再加新节点。未确认禁止 patch / 再堆一套。
   - 用户已 cite `@ext:fashion_studio/node:{canvasId}:{nodeId}` → 该节点视为已确认，可直接 `canvas_get_node` 后按需 patch。
4. **写入**：节点确认并落地后，才 `canvas_patch_node` / `connect` 写提示词、素材、连线。人类明确要求生成走 `generate_run`。图像标注二次改图走 `image_annotate`。

## 节点类型（`type`）

| type | 含义 |
|------|------|
| `mediaInput` | 上传/引用素材 |
| `aiGenerate` | AI 生图。已有结果上圈选走 skill `image_annotate`（默认 `canvas_annotate_redraw` 做完烧图+二次生图） |
| `aiVideoGenerate` | AI 视频 |
| `textNote` | 便签（侧栏可加；多行；右下角拖宽高；prompt 可接到生图） |
| `mediaOutput` | 输出素材 |
| `imageEdit` / `resize` / `combine` / `gridCrop` / `gridEditor` | 图像工具。`resize` 比例模式写 `sizePreset`（如 16:9）和 `edge`（long/short）；自定义才写 width/height。授权后 `canvas_run_node`（`gridEditor` 除外） |
| `runninghub` | RunningHub |
| `cinematic` / `portraitMaster` / `poseMaster` / `textJoin` | 提示词工具箱 |
| `whiteModelMotion` | 白模灰盒 previz。主脑只写 `sceneDsl`（米、Y-up、硬地板 `terrain.stamps`）；不要代点录制 / `startJob`。详见 skill `white_model` |
| `sketchBoard` | 2D 画板线稿。主脑只写 `sketchDsl`（坐标 0..1）；不要代点「生成图片」。详见 skill `sketch_board` |
| `batchLook` | single-look 批量：多行 look **共用**一套参考素材。写 `refAssetIds` |
| `batchMultiLook` | multi-look 批量：每行 look **可各配**参考素材。写 `lookRefAssetIds` |
| `dataTable` | 分镜表：画布上展开的记录表。读写用 `table_get` / `table_set_cells` / `table_insert_rows`，禁止 patch 整表 `rows`。xlsx 整表替换才用 `table_import`。不接到生成；确认后把行信息写进生成 / Look 节点 |

## 两个 Look 节点怎么选

两条都是「多行 look 文案 → 接到下游引擎批量跑」。**差别只在参考素材是否共用**，不是「能不能写多条 look」。

| | `batchLook`（single-look） | `batchMultiLook`（multi-look） |
|---|---|---|
| 适用 | 同一套参考图/视频/音频，只换 look 文案 | 每条 look 要自己的参考素材 |
| 例子 | 同一件衣服、同一模特底图，出春夏秋冬 / 多套穿搭文案 | look A 用白裙正面，look B 用红裙侧面 |
| 素材栏 | 全局 `refAssetIds`（所有 look 共用） | 每行 `lookRefAssetIds[i]`（可不同；一行多个 id 用逗号） |

选节点时先问清参考是否共用。共用 → `batchLook`；要按 look 换参考 → `batchMultiLook`。不要用 `batchLook` 硬套「每行不同图」，也不要只因「有多条 look」就上 `batchMultiLook`。

### 下游生成：确认引擎后挂一台

Look 只连 **一个**生成节点，一台生成节点也只接 **一个** Look。超过 8 条拆成多个 Look 后，每个 Look 单独 add 一台再 connect，禁止接到同一台。用户已点名引擎或本轮已授权出图 = 已确认，立刻 add+connect。没点名且未授权才不要先挂：

- `canvas_add_node` 一台 `aiGenerate` / `aiVideoGenerate` / `aiTts` / `runninghub` / `comfyui`，`connect(kind=media)`
- 不要给同一 Look 再挂第二台引擎
- 不要在生成节点写 prompt / 参考素材（Look 已规范）
- 参数写在引擎上；授权生成后走 skill `generate_run`（`canvas_look_prepare` + `canvas_look_run`）。不要点 `fs-look-prepare`

### 共用约束栏（`systemPrompt`）

两个 Look 节点都有全局「共用约束」文本栏。运行时会拼到**每一条** look 前面（`systemPrompt` + 空行 + `looks[i]`）。

| 下游任务 | 能不能写 `systemPrompt` | 公共口径写哪 |
|----------|-------------------------|--------------|
| **图像**（`aiGenerate`、生图 Comfy / 生图 RH） | 可以。品牌/光线/不要变形等共用约束写这里 | `systemPrompt` + 各行 `looks[i]` |
| **视频**（`aiVideoGenerate`、生视频 Comfy / MiniMax、视频 RH） | **禁止写**。写了会污染每个 look | 全部写进对应 `looks[i]`；已有残留则 `systemPrompt=""` |

不确定下游、或同一 Look 会接到视频引擎时，按视频处理：不要写、不要补、有则清。不要把分镜/运镜公共词塞进这一栏。

## 工具顺序

1. **找或建画布（先确认，见上方「工作区落到画布」）**
   - 一律先 `fashion_studio__canvas_current`。本会话还没有写过画布：已挂载则用该 `canvas_id`；`none_mounted` 再 `fashion_studio__query_canvases`（`group_id` / `keyword` / `limit`）。
   - 本会话已经在改画布 A：打开的仍是 A 或未挂载，继续 A。打开的是 B 且用户点名了 B（名称、「当前这张」「我刚建的」、cite 的 canvasId），才换到 B。打开的是 B 但没点名，先问继续 A 还是改到 B，得到回答前禁止写入。
   - 0 张且本会话还没有 A：`fashion_studio__canvas_create`（`name`）。返回 `canvas_id` 与 `open_hash`（如 `#/canvas?id=3`），告诉用户可打开该 hash。
   - ≥1 张、未挂载、且本会话还没有 A：列出供用户选；点名「新建」才 create。不要默默用第一张。
2. **改图前先读图**：`fashion_studio__canvas_get_graph`（`canvas_id`）拿节点 id / 类型 / 提示词摘要；`include` 可带 looks/sceneDsl/annotateDsl/table。`table` 只是预览，全表用 `table_get`。空画布先确认节点清单再 add；有节点先确认写入目标。多节点契约用 `canvas_get_nodes`。
3. **改节点字段**（用户把一个或多个节点发给主脑，含 `mediaInput` / `mediaOutput` 预览节点；cite 为 `@ext:fashion_studio/node:{canvasId}:{nodeId}`，可多条）
   - 每个 cite 先 `fashion_studio__canvas_get_node`（`canvas_id` + `node_id`）拿 `vars` / `schema` / `ports`。多选时对每个节点各读一次，再按用户意图分别 patch 或对照素材。
   - 发给主脑时，节点 cite 在芯片「节点」或「画廊」的正文里（输入框只显示 `/ext:fashion_studio` 和芯片名）。若同时有图片/视频附件，**先看附件做识别**，再 `canvas_get_node` 读 vars；写回用 `canvas_patch_node`。媒体节点优先用 `vars` 里的 `assetId` / 芯片正文里的 `asset_id`，不要把附件再入库成新行。
   - 再 `fashion_studio__canvas_patch_node`（`patch` **只含要改的键**；未出现的键原样保留）。未知键会被拒绝。
   - **精准更新（必守）**：先 `canvas_get_node` 看现有 vars。节点上参考图已正确时，**只 patch 文本**（`looks[i]` / 图像任务才写 `systemPrompt` / `prompt`），**禁止**把 `refAssetIds` / `lookRefAssetIds` / `lookRefRoles` / `lookRefKinds` 一并重写或写成空数组。不要把 get_node 的整份 vars 回灌。视频 Look **不要**写 `systemPrompt`。
   - **写 looks（必守，单次 FC 上限 ~12KB）**：禁止一次 patch 整表 `looks: ["…", …]` 把全部 look 倒进去（常见 40KB 会被截断成非法 JSON）。look1=`looks[0]`，look5=`looks[4]`。
     1. 需要改长度时先极短骨架：`{"looks": ["", "", "", "", ""]}`（空字符串占位）。
     2. 再**逐条** `canvas_patch_node`：`{"looks[i]": "这一条全文"}`，每次只写 1 条（或合计 JSON <12KB 的几条）。
     3. **单条仍超 12KB / 已被截断**（如 look5）：先 L0 `Write` 落到 UTF-8 文件，再 `{"looks[4]_file": "<绝对或工作区路径>"}`。可与短的 look 同一次：`{"looks[0]": "look1 全文", "looks[4]_file": "…/look5.txt"}`。
     4. 勿为改文案而带 `lookRef*`。
   - **增删 look 行**：只用极短骨架改长度，正文仍走 `looks[i]` / `looks[i]_file`。不要一次提交全部 look 正文。**一个 `batchLook` / `batchMultiLook` 最多 8 条。** 第 9 条起另建一个 Look，不要把 `looks[8]` 写进同一个节点。
   - **batchLook / batchMultiLook：素材写进节点栏**（仅当用户要改参考图时）。先 `insert_asset`（会话附件会入库到 `uploads/`），再 `canvas_patch_node`：
     - `batchLook`：`refAssetIds=["<id>", "<id>"]`（可选 `refRoles` / `refKinds`）
     - `batchMultiLook`：`lookRefAssetIds` 与 `looks` 对齐，一行多个 id 用逗号，如 `["12,13", "14"]`；也可 `lookRefAssetIds[i]` 只改一行
     - 不要为这两个节点再建 `mediaInput`。
   - **`dataTable`**：先 load `41-storyboard-table.md`。先 `table_get`。改格 `table_set_cells`（`col` 用列名，素材列写数字 id，`append` 不覆盖）；加行 `table_insert_rows`；删行 `table_delete_rows`；改列 `table_edit_columns`。禁止 `canvas_patch_node` 传 `rows`/`columns`。`table_import` 会整表替换，继续编辑不要用。不要外挂 `mediaInput`，不要把表连到生成引擎，不要写 `bindings`。确认后把行里的提示词 / 时长 / 参考 id 写到 `aiGenerate` / `aiVideoGenerate` / `batchLook` / `batchMultiLook`。
   - **其它消费节点**（`runninghub` / `aiGenerate` / `aiVideoGenerate` / 工具节点）参考图仍挂上游：`insert_asset` → `canvas_add_node(type=mediaInput, asset_id)` → `connect_to`。不要写 `mediaAssetIds`。
   - **素材库「发送AI」**：元数据在芯片「素材」的正文里（`asset_id`、`title`、`library=?asset_id=`，`file_path` 为可打开的绝对路径）。`uploads|files|downloads` 叶子才带 Composer 附件。识别先看附件，否则 `get_asset` 后打开 `resolved_path`；不要打开 `link/` 库内键。挂节点**直接用这些 id**，不要再 `insert_asset` 会话附件路径。
   - 用户用名称/分组/标签指已有素材时：先用 skill `asset_library`（`query_assets` / `get_asset`）定位，再挂节点。
   - 文本用 `canvas_patch_node` 写 `prompt` / `promptText`；Look 正文用 `looks[i]`（超限 `looks[i]_file`）。`systemPrompt` 只给**图像** Look；视频 Look 禁止写。人类明确要求生成走 skill `generate_run`。
   - **上游素材 token（必守）**：`canvas_get_node` / `canvas_get_graph` 会给出 `incomingMedia`（`token`/`kind`/`sourceId`）。写生图/生视频/TTS/自定义生成提示词时必须用 `图1`/`图2`/`视频1`/`音频1`，与 `incomingMedia[].token` 一一对应。**写 `dataTable` 单元格时按该行参考素材的 kind 从 1 数**（不要读表节点 incomingMedia，表没有）。禁止 `image1`/`video1`。**以画布 media 连线顺序为准**，忽略用户转发附件的顺序。
   - **looks 语义**：`looks` 是字符串数组，**每个元素一条 look**；元素内可含换行（多段提示词）。增删 look 靠改数组长度，**不要**用换行拆成多条。形状正确：`looks: ["角色A\n身高170", "角色B"]`。写入时拆成 `looks[0]` / `looks[1]`，不要把整表塞进一次 patch。错误：把两条 look 拼成一段再指望按行拆。
   - **用已生成图对齐 multi-look**：`query_assets(source=ai_generated)` → 读每条 `ai_metadata.generation`（`prompt` / `lookIndex` / `nodeType`）→ 若节点已有正确 `lookRefAssetIds`，**只** patch 对应 `looks[i]`；仅当需要挂参考图时再写 `lookRefAssetIds[i]=String(asset_id)`。
4. **改图结构**
   - 同一画布要连续 add/patch/connect/delete：用 `canvas_apply_plan`（合计 ≤20；先 `dry_run=true`）。工具自己会拍快照，不要先手动 `canvas_snapshot`。同单要连/改刚 add 的节点时带上 `add[].node_id`。失败整单回滚。不要用 apply_plan 开火。Look 只连一台已确认的引擎；一台引擎只接一个 Look，拆开的多个 Look 各接各的生成节点。改完可用 `canvas_validate` 只读 lint。
   - 添加：`fashion_studio__canvas_add_node`（`canvas_id` + `type`）。生图可带 `prompt`；可 `connect_from` / `connect_to` 立刻连线。除 `batchLook` / `batchMultiLook` / `dataTable` 外，参考图用 `type=mediaInput` + `asset_id` + `connect_to`。`dataTable` 参考写单元格，生成 / Look 的参考仍走各自栏位或 `mediaInput`。
   - **位置**：不要硬编同一组 `x/y`；省略坐标让服务端按已有节点避让放置。有锚点时用 `connect_from` / `connect_to`（会放在右侧/左侧并自动躲开重叠）。
   - 改位置或兼容旧 prompt：`fashion_studio__canvas_update_node`（`node_id` + `prompt` 或 `x`/`y`）。精确字段优先 patch。
   - 删除：`fashion_studio__canvas_delete_node`。
5. **连线**：`fashion_studio__canvas_connect`（`source` + `target`，`kind=media|prompt`）。素材→生图/RH/工具用 `media`；`whiteModelMotion`→`aiVideoGenerate` 用 `media`（previz 视频作 `reference_video`）；`textNote`→生图用 `prompt`。**禁止** `mediaInput` → `batchLook` / `batchMultiLook` / `dataTable`（应 patch 栏位或单元格）。**禁止** `dataTable` → 任何生成引擎。Look 只连一台已确认的生成节点，一台生成节点只接一个 Look。断开用 `fashion_studio__canvas_disconnect`。
6. **重命名**：`fashion_studio__canvas_rename`。
7. **新节点种类**（不是往画布加内置节点）：改用 skill `custom_node` 与 `fashion_studio__custom_node_*`。

## 规则

- 先 `canvas_get_graph` 或 `canvas_get_node` 再改，禁止臆造 `node_id`。
- **确认后再写。** 画布与节点都得到用户确认（或用户 cite 了节点）之后，同一轮才可连续 add / connect / patch。禁止工作区聊完提示词就直接建节点写入。**本轮已授权出图**视为已确认，不要再停在确认点。
- 打开中的画布由编辑器 version CAS 自动保存，不必再提醒用户停手。
- 不要整表重写 `fashion_studio__update_canvas.flow_json`，也不要用 `canvas_save_flow`（那是编辑器 CAS）。节点操作走 get/patch/add/connect。
- 不要改宿主 router。
- 不要点页面生成按钮。人类明确要求生成走 skill `generate_run`。白模 / 画板 / 工具走 skill `node_run`。取消 / 召回走 `canvas_cancel` / `canvas_recall`。电商批量按参考是否共用选 `batchLook` 或 `batchMultiLook`；确认引擎后只挂一台。图像标注二次改图走 `image_annotate`。
- **明确授权才开火。** 可 `canvas_add_node`、写 image `asset_id`、选用已有 Catalog 行。未授权生成不要 `canvas_run_generate` / `canvas_look_run`。图像标注二次改图除外，走 `image_annotate`。
- **`runninghub` / `comfyui`：** 可 patch **已存在**的 `marketAppId`（选用已有行）。服务端从超市拉工作流：RH 写入 `webappId` + `nodeInfoList`，Comfy 写入映射 `nodeInfoList`。**选用已有行 ≠ 代勾选**：禁止整表 patch `nodeInfoList`。首次导入 / 勾选 / 保存超市 / 重新映射由用户在节点 Dock 完成。工作流上的文本、数字、选项在 `canvas_get_node` 的 schema / vars 里，id 为 `nodeId:fieldName`；标题唯一时也可直接 patch 标题。写入后落在 `fieldValues`。`prompt` 只同步主提示词那一栏，不要把歌名、风格描述都塞进 `prompt`。清空某参数写空字符串，不要删 `nodeInfoList` 条目。素材槽仍走 `mediaInput` + `connect`。`canvas_update_node` 的 `data_json` 同样只接受这些键；返回里的 `ignored_keys` 表示没落盘。独立节点再写参数；接了 Look 则主提示词只写在 Look 上，其余工作流参数仍可 patch 到生成节点。
- **Look 节点**：参考共用 → `batchLook`；每 look 各配参考 → `batchMultiLook`（见上方「怎么选」）。画布菜单已不再新增 `sceneBrief`。
  - **入口 A（cite 了节点）**：`canvas_get_node` → 只 patch 需要改的键。改文案：逐条 `looks[i]` / 超限用 `looks[i]_file`，禁止一次整表 `looks`；**仅图像任务**才写 `systemPrompt`。改素材才 `insert_asset` 后写 `refAssetIds` 或 `lookRefAssetIds`（可下标）。参考图已在节点上则不要重写素材栏。
  - **入口 B（只打开了画布，没有 cite）**：`query_canvases` / 打开中画布拿 `canvas_id` → `canvas_get_graph`。没有 batch 节点时先说明要建 `batchLook` 还是 `batchMultiLook`，**确认后再** `canvas_add_node`，再写入素材栏与 looks。不要只空谈「请用户自己加节点」，也不要未确认就落节点。
  - **一台引擎。** 用户已点名或本轮已授权出图 → 立刻 add+connect 一台。不要给 Look 再挂第二台，也不要让人去 Dock 挂。授权后 `canvas_look_run`（会先准备）。
  - **禁止**点 `fs-look-prepare` / `fs-gen-run`。MCP 提交走 `generate_run`。
