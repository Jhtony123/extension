# 常见配方（意图 → 节点）

先走 `canvas_edit` 确认画布与节点。未授权才等人点头；本轮已出图授权则落地后立刻开火。前三条可用 `canvas_apply_recipe` 一次落地（不自动开火，授权后再 `generate_run`）。白模 / 画板 / 工具走 skill `node_run`。取消 / 召回授权后走 `canvas_cancel` / `canvas_recall`。出图后 `canvas_result` 看图；失败按 `heal_hints` 修一次。**§16 图像标注二次改图**默认做完全程。

## 1. 工作区提示词 → 已点名的 RH / Comfy

确认画布后按 `22` 或 `23` 加一台引擎并写 prompt。不要用 `qwen_still` 当默认静帧。人类要求生成后 `canvas_run_generate`，再 `canvas_result`。

## 2. 参考图换装（最多 3 张）

换装走 RunningHub 或 Comfy：`mediaInput` 挂参考，prompt 用 `图1`/`图2`/`图3`。不要用 `ref_swap` 默认挂内置图像节点，除非用户点名该节点。

## 3. 电商：同一件衣服多条 look

- 共用参考：`canvas_apply_recipe(recipe_id=look_batch, looks=…, asset_ids=…, engine=runninghub)` 或 `engine=comfyui`。`engine` 必填；省略会落到内置图像节点。
- 每 look 不同图 → 仍手搭 `batchMultiLook`：`lookRefAssetIds`（本 recipe 不覆盖）
- 接到图像引擎时可用 `systemPrompt` 写共用约束；接到视频引擎时**不要写**这一栏，词都放 `looks[i]`
- **一台引擎。** 不要在引擎上写 prompt/参考。授权后 `canvas_look_run`，再 `canvas_result` 看 `children`。

## 4. 线稿 → 上色成片

`sketchBoard`（`sketchDsl`）→ `canvas_run_node` 出线稿 → 用户点名的 RH 或 Comfy（保留线稿约束句）。见 `26-sketch-board.md`。不要默认接内置图像节点。

## 5. 白模运镜 → 已点名的视频引擎

`whiteModelMotion`（`sceneDsl`）→ `canvas_run_node` 录白模（画布须已打开）→ 用户点名的 RH 或 Comfy。见 `25-white-model.md`。不要默认接内置视频节点。

## 6. 文生视频 / 首帧视频

- 纯文或首帧：加用户点名的视频引擎。首帧再接 1 张 `mediaInput`。
- 首尾帧：两张图或 `framePair` 抽帧。见 `28-generate-run.md`。不要默认 `aiVideoGenerate`。

## 7. 用已有 RunningHub 应用

add `runninghub` → `canvas_list_workflows`；标题唯一匹配或用户已点名则立刻 patch `marketAppId` → `mediaInput`+connect → 授权后 `canvas_run_generate`。见 `22-generate-runninghub.md`。

## 8. 用已有 Comfy 超市行

add `comfyui` → `canvas_list_workflows` → 标题唯一匹配则 patch 已有 `marketAppId` → `get_node` 见映射后再提交。见 `23-generate-comfyui.md`。

## 9. 新厂商 HTTP 生图种类

`custom_node_schema` → 复制 `custom_image_generate` 改 type → upsert → `upsert_model(adapter=http_json)` → add 到画布。见 `24-generate-custom.md`。

## 10. 库里的图直接挂节点

`query_assets` → 拿到 id。batch 写栏位；其它节点 `mediaInput`。发送AI 已带 id 则不要再 insert。见 `31-assets.md`。

## 11. 还没 Key

先 `32-models.md`：用户本轮给明文 → `set_model_secret`。再回头建节点。不要空跑「请去设置中心」。

## 12. 页面点选了节点壳

读 `page_assist`：先 `canvas_get_node`。禁点生成/停止/Comfy 导入四键。没 cite、只打开画布 → 改走 `canvas_edit`。

## 13. 长脚本表 → 已点名的引擎

原子操作与对表口令见 `41-storyboard-table.md`。

1. 确认画布后提议：`dataTable` 记分镜。先和用户对齐表，不要把表连到引擎。
2. 读 `table_get`。改格 `table_set_cells`（列名 + 数字素材 id，`append` 不覆盖）；加行 `table_insert_rows`。整表 xlsx 才用 `table_import`（会覆盖）。不要外挂 `mediaInput`。禁止 patch 整表 `rows`。
3. 确认后另建用户点名的 RH / Comfy，或 Look。把该行提示词、时长、参考素材 id 写进目标节点；Look 写 `looks[i]` / `refAssetIds` 或 `lookRefAssetIds`。提示词按目标节点 incomingMedia 用 `图1`/`视频1`/`音频1`。
4. 确认引擎后挂一台生成节点。Look 写完后授权则 `canvas_look_run`。禁止 `dataTable` → 引擎。禁止点页面按钮。

## 14. 上次生成没回来 / 要召回 / 查失败日志

load `33-runtime.md`。`query_tasks` 看 `status` 与 `output_asset_ids`。已有文件 → `get_asset` 挂画布。`running` 要停 → `canvas_cancel`。文件缺失且人类要求找回 → `canvas_recall`。再 `query_logs(scope=system, filter=fashion_studio, level=ERROR)`。禁止点历史页按钮。

## 15. 改画幅 / 统一尺寸

`mediaInput` 或上游生成结果 → `resize`（`kind=media`）。先 `canvas_get_node`。

- 主流比例（如 16:9、9:16）：patch `sizePreset` + `edge`（`long`/`short`）+ `fit`。按**原图**长边或短边算框，不要只写 width/height。
- 指定像素：`sizePreset="custom"` + `width` + `height` + `fit`。

取值与例子见 `10-nodes-catalog.md`「resize 怎么 patch」。授权后 `canvas_run_node`，禁止 `startJob`。

## 16. 生成图圈选后二次局部改

load `27-annotate-dsl.md` + skill `image_annotate`。确认已有图的节点后默认 `canvas_annotate_redraw`（烧图 → 新建 `aiGenerate` + `connect(kind=media)` → 提交）。prompt 用 `图1` + note。人类说「先别生成 / 只圈不改」才把 `run` / `apply` 关掉。
