# 画布节点目录

`canvas_add_node` 的 `type` 必须用下表。侧栏未列出的类型（`imageEdit` / `imageOutput` / `sceneBrief`）仍可被旧图画到，**不要新建** `sceneBrief`。

写字段前先 `fashion_studio__canvas_get_node`，以返回的 `schema` 为准。本表只帮选型。

## 怎么选（先看意图）

| 意图 | 首选 type | 不要用 |
|------|-----------|--------|
| 放一张已有图/视频/音频当参考 | `mediaInput` | 往消费节点写 `mediaAssetIds` |
| 出图 / 生视频，未点名引擎 | `runninghub` 或 `comfyui` | 不要默认 `aiGenerate` / `aiVideoGenerate` |
| 已有图上圈选、二次局部改 | 在该节点写 `annotateDsl`，默认 `canvas_annotate_redraw`（skill `image_annotate`） | 用 `imageEdit` 当重绘 |
| 配音 | `aiTts` | 不要当 ASR 节点 |
| 同一套参考、多条 look 文案 | `batchLook` | `batchMultiLook` |
| 每条 look 各配参考 | `batchMultiLook` | `batchLook` |
| T 台/站位/运镜灰盒 | `whiteModelMotion` | `sketchBoard` / `videoMotion` |
| 2D 线稿构图 | `sketchBoard` | `whiteModelMotion` |
| 已有 RH 应用 | `runninghub` | 自定义 HTTP 生成壳 |
| 本机 Comfy / 已有超市行 | `comfyui` | 代用户首次导入 |
| 新厂商 HTTP / 新种类 | `custom_node` upsert 后再 add | 改内置 `aiGenerate` 源码 |
| 提示词便签接到生图 | `textNote`（`kind=prompt`） | 把长文塞进节点 `label` |
| 分镜记录表（先对齐再写生成 / Look） | `dataTable` | 一堆便签 / 把表接到引擎 / 让主脑 startJob |
| 改分辨率 / 改画幅比例 | `resize` | 用 `imageEdit` 当缩放；只写 width/height 却想改比例 |

## 核心生成

| type | 侧栏名 | 作用 | 典型接法 | 案例 |
|------|--------|------|----------|------|
| `aiGenerate` | 图像生成（生成） | 少用。仅用户点名该节点。节点内切换图像模型。千问参考图最多 3；可灵换衣是 1 张服饰图 + 1 张模特图 | `mediaInput`→本节点 `media` | 不要当默认出图 |
| `aiVideoGenerate` | 视频生成（生成） | 少用。仅用户点名该节点。节点内切换视频模型 | 白模→本节点 `media` 时才会切 `mode=reference` | 不要当默认出视频 |
| `aiTts` | 音频生成（生成） | TTS；节点内切换音频模型。有克隆音频则忽略预设音色 | 音频 `mediaInput`→本节点 | 「用音色 A 读这段口播」 |
| `runninghub` | RunningHub | 跑已选 RH 应用 | 参考图必须 `mediaInput`+`connect` | 「用超市里那个换装应用」 |
| `comfyui` | ComfyUI | 本机 workflow；可 patch **已有** `marketAppId` | 同 RH：媒体走连线 | 「用已保存的本机生图工作流」 |

细则默认 `22-generate-runninghub.md` / `23-generate-comfyui.md`。`20` / `21` 仅用户点名内置图像或视频节点时再读。人类明确要求生成走 `28-generate-run.md` + skill `generate_run`。先确认引擎与核心参数（RH/Comfy：先 `canvas_list_workflows`）。不要点页面生成按钮。

## 批量与编排

| type | 侧栏名 | 作用 | 素材怎么写 | 案例 |
|------|--------|------|------------|------|
| `batchLook` | single-look批量 | 多行 look **共用**一套参考 | patch `refAssetIds`（先 `insert_asset`） | 同一件衣服出春夏秋冬文案 |
| `batchMultiLook` | multi-look批量 | 每行 look **可各配**参考 | patch `lookRefAssetIds`（与 `looks` 对齐，一行 CSV） | look A 白裙正面、look B 红裙侧面 |
| `textJoin` | 文本拼接 | 把上游提示词拼成一段 | `kind=prompt` 连到生成节点 | 电影感 + 肖像词接到生图 |
| `textNote` | 便签 | 多行提示词/备注；可拖宽高 | `kind=prompt` → 生图 | 先写方案再接到 `aiGenerate` |
| `dataTable` | 分镜表 | 画布上展开的类型化网格（帽 50×12）。默认镜号/时长/机位/提示词/参考素材 | 不接线。确认后把行信息写到生成节点或 Look | 长脚本分镜，先和主脑对齐再开拍 |

`looks` 每个元素一条 look，元素内可换行。**一个 single-look 或 multi-look 最多 8 条**；超过 8 条在画布再建一个 Look，不要写进同一个节点。增删靠数组长度（先极短骨架）；正文逐条 `looks[i]`，单次 patch JSON <~12KB，禁止一次倒入全部 looks。单条超上限或曾被截断：先落 UTF-8 文件再 `looks[i]_file`（可与 `looks[0]` 等同一次混写）。`systemPrompt`（共用约束）会拼到每一条 look 前面：**只给图像任务写**；接到 `aiVideoGenerate` / 生视频 Comfy / 视频 RH 时禁止写（有残留则清空），否则每个 look 都被公共词污染。禁止 `mediaInput` → batch / `dataTable`。禁止 `dataTable` → 引擎。**Look 只连一台生成节点，一台生成节点也只接一个 Look**（`aiGenerate` / `aiVideoGenerate` / `aiTts` / `runninghub` / `comfyui`）。超过 8 条拆开后，每个 Look 单独 add 一台再 connect，禁止多台 Look 接到同一台。确认引擎后 add+connect；素材与提示词写在 Look 上，不要在生成节点写 prompt/参考。授权生成后 `canvas_look_prepare` / `canvas_look_run`（不要点 `fs-look-prepare`）。点「刷新记录」清掉 `lookResults` 和已接引擎的结果预览（不删素材库文件）。并发可设间隔秒数与「同时」批次数（满员后补位）；接到 ComfyUI 时一次入队、由 Comfy 串行，Look 上的逐个/N秒/同时不展示也不调度。「重试」对所有下游引擎自动再提交失败 look。

表格协同细则：`41-storyboard-table.md`。读 `table_get`；改格 `table_set_cells`；加行 `table_insert_rows`。禁止 `canvas_patch_node` 传整表 `rows`/`columns`。整表 Excel 走 `table_import`（会覆盖）/ `table_export`。`include=table` 只带列定义和前 3 行预览。禁止把表连到引擎，禁止 `startJob`。人和主脑先对着表确认；再把某行提示词 / 时长 / 参考素材 id 写进 `aiGenerate` / `aiVideoGenerate` / `batchLook` / `batchMultiLook`。用户可右键表节点「发送主脑」。

## 灰盒 / 线稿

| type | 侧栏名 | 主脑只写 | 授权后 MCP | 接到下游 |
|------|--------|----------|------------|----------|
| `whiteModelMotion` | 白模运镜 | `sceneDsl` | `canvas_run_node`（画布须已打开） | → 用户点名的视频引擎 |
| `sketchBoard` | 画板 | `sketchDsl` | `canvas_run_node` 出线稿 | → 用户点名的图像引擎（`图1` 是线稿） |

DSL 与禁区：skill `white_model` / `sketch_board`；案例：`25-white-model.md` / `26-sketch-board.md`。

## 提示词工具箱（只产词，不跑 Job）

| type | 侧栏名 | 用法 |
|------|--------|------|
| `cinematic` | 电影感 | 光影/镜头词 → `prompt` 连到生图/生视频 |
| `videoMotion` | 视频运镜 | **词库**，不是 3D 场景。3D 走白模 |
| `multiAngleVisual` | 可视化多角度 | 多视角描述接到生图 |
| `portraitMaster` | 肖像大师 | 人像五官/气质词 |
| `poseMaster` | 姿态大师 | 姿态/关节词 |
| `sceneBrief` | 场景出图 | **旧节点**。菜单不再新增；已有可 patch，不要 `add_node` |

工具箱默认产 `promptText`。先 `canvas_get_node` 再决定连 `prompt` 还是抄词到生成节点。

## 本地图像 / 视频工具（授权后 `canvas_run_node`）

| type | 侧栏名 | 作用 | 案例 |
|------|--------|------|------|
| `mediaInput` | 上传素材 | 承载 `assetId`；消费节点的参考入口 | 库里白裙挂到生图左侧 |
| `mediaOutput` | 输出素材 | 接生成结果；可另存入库 | 生图右侧收图 |
| `resize` | 尺寸调整 | 本地缩放：自定义宽高，或主流比例 + 长边/短边 | 生图后改成 16:9；指定 1024×1536 |
| `combine` | 图像拼接 | 2–12 张拼一张；可再串拼接节点 | 四张 look 拼海报后再纵向拼标题图 |
| `gridCrop` | 宫格裁剪 | 切宫格 | 九宫格拆单张 |
| `gridEditor` | 宫格编辑 | 槽位重排再合成 | 调换宫格顺序 |
| `imageCompare` | 图像对比 | 左右对比；左侧两个 + 为图层1 / 图层2，断线后从同一 + 接回保持图层 | 原图 vs 生成图 |
| `imageEdit` | 图像编辑 | 裁切/滤镜（旧图可能有） | 不要当生图引擎 |
| `framePair` | 首尾帧获取 | 从视频抽首尾帧 | 抽帧再交给 wan 首尾帧模式 |
| `videoEdit` | 视频编辑 | 本地剪辑导出 | 裁 6 秒片段 |

### `resize` 怎么 patch

先 `canvas_get_node`，以 `schema` 为准。接法：`mediaInput` 或上游结果 → `resize`（`kind=media`）。授权后 `canvas_run_node`，不要点「运行」。

两种模式看 `sizePreset`（未写则当 `custom`）：

| 模式 | 必写 | 忽略 |
|------|------|------|
| 自定义 | `sizePreset="custom"` + `width` + `height` + `fit` | — |
| 比例 | `sizePreset` 为下列之一 + `edge` + `fit` | `width` / `height`（按原图像素现算） |

`sizePreset`：`custom` · `1:1` · `2:3` · `3:2` · `4:5` · `5:4` · `4:3` · `3:4` · `16:9` · `9:16` · `21:9` · `9:21` · `2:1` · `1:2` · `3:1` · `1:3`

`edge`：`long`（原图较长边变成输出长边，默认）或 `short`（原图较短边变成输出短边）。例：2000×1000 原图、`1:1`：`long`→2000×2000，`short`→1000×1000。

`fit`：`cover`（改画幅常用）/ `contain` / `inside` / `fill`。

```json
{"sizePreset":"9:16","edge":"long","fit":"cover"}
{"sizePreset":"custom","width":1024,"height":1536,"fit":"cover"}
```

末节点点生成会先跑空的上游可运行工具（resize/combine 等）。关画布**不**取消进行中的 Job。Dock / MCP 两边计划的共享子集由夹具 `tests/fixtures/fashion_studio/pipeline_plan/` 锁住；可跑/阻断集合由 `pipeline_policy.json` 锁，文案仍在计划器代码里。

## 自定义种类

侧栏还会出现用户 `custom_node` 定义的 type。`kind=generate` 外观对齐预置生图/生视频/TTS；`kind=toolbox` 只产词。见 `24-generate-custom.md`。

## 连线速记

| kind | 何时 |
|------|------|
| `media` | 素材/结果 → 生成或工具；白模→视频；画板→生图；batch→引擎 |
| `prompt` | `textNote` / 工具箱 → 生图或其它吃提示词的节点 |

禁止：`mediaInput` → `batchLook` / `batchMultiLook` / `dataTable`。

## 主脑怎么落地一个节点

1. 按上表选型，向用户复述「要建 type=…，用来…」，空画布或未 cite 时等确认。
2. `fashion_studio__canvas_add_node`（`canvas_id` + `type`）。省略 `x`/`y`；有锚点用 `connect_from` / `connect_to`。
3. `canvas_get_node` → `canvas_patch_node` 只写要改的键。
4. 人类明确要求生成走 skill `generate_run`。工具 / 画板 / 白模走 skill `node_run`。
