# 主脑授权生成（明确要求才开火）

印象画布是**原生 AI 操作插件**：搭节点、写参数、提交生成都走 MCP。人类点按钮仍然可用；主脑**不要点** `fs-gen-run` / `fs-look-prepare`。

操作 skill：`generate_run`。画布确认仍走 `canvas_edit`。

## 授权门

只有人类本轮明确要求完成生成才开火，例如：

- 「帮我生成图片 / 视频 / 音频」
- 「出图」「跑这段视频」「开始合成」「提交生成」

不够授权：只说「建个生图节点」「改成 16:9」「先看看参数」。此时只搭图、写字段，停在确认点。

任务开头已经授权出图：本轮后续不要再确认、不要让人自己挂引擎。人类说「先别生成」则不要调用 `canvas_run_generate` / `canvas_look_run`。

## 引擎（已点名或能看出图/视频就挂，不要问）

| 用户在说 | type | 不要用 |
|----------|------|--------|
| 出图 / 静帧，未点名引擎 | `runninghub` 或 `comfyui` | `aiGenerate`（仅用户点名该节点） |
| 出视频 / 首帧，未点名引擎 | `runninghub` 或 `comfyui` | `aiVideoGenerate`（仅用户点名该节点）；`videoMotion` 只是运镜词 |
| 配音 / TTS | `aiTts` | ASR |
| 点名 RunningHub / RH 应用 | `runninghub` | 当默认生图 |
| 点名 Comfy / 本机工作流 | `comfyui` | 代导入 JSON |
| 自定义 HTTP / 模型总线种类 | 该 `kind=generate` type | toolbox / 代导入 Comfy |

已点名（nano banana2 / IMAGE 2.5 / RH 应用名 / Comfy 工作流）立刻 add+connect。没点名：问一次用哪条 RH 应用或 Comfy 行，不要挂内置图像/视频节点。配音 → `aiTts`。尺寸、时长、分辨率人没说就留节点默认。

未接 Look 的单个生成节点，参数写在该节点上，授权后 `canvas_run_generate`：

| type | 要写的参数 | 超市 |
|------|------------|------|
| `runninghub` | 主提示词用 `prompt`。歌名、风格等其它栏用 `canvas_get_node` schema 的 `nodeId:fieldName` 或唯一标题，禁止整表 `nodeInfoList` | patch `marketAppId` 后 schema 应出现各工作流参数 |
| `comfyui` | 工作流有提示词字段时 `prompt` 必填，服务端写入 `fieldValues`；其它映射参数同样按 schema id 写 | patch `marketAppId` 后 schema 应出现各映射参数 |
| `aiTts` | `prompt` 必填；`voice` 用默认；克隆音频走上游 `mediaInput` | 无 |
| `aiGenerate` | 少用，仅用户点名。`prompt` 必填；尺寸人没说用默认 | 无 |
| `aiVideoGenerate` | 少用，仅用户点名。文生视频 `prompt` 必填；时长人没说用默认 | 无 |
| 自定义 HTTP / 模型总线 | `prompt` 必填 | 无。`backend=comfyui` 的种类改走 `comfyui` 节点选用超市行 |

图号用该节点 `incomingMedia` 的 `图1` / `视频1` / `音频1`。只写了应用名、没 patch `marketAppId`，不要提交。

## Look：一台引擎，提示词/素材在 Look 上

`batchLook`（各 look 共用参考）/ `batchMultiLook`（每 look 可不同参考）规范了素材与提示词。

1. Look **只连接一个**生成节点（上表之一）。不要挂两台引擎。
2. 生成节点上 **不要** 写 `prompt` / 不要再挂参考图。Look 写 `looks` / `refAssetIds` 或 `lookRefAssetIds`；图像任务才写 Look `systemPrompt`，视频任务禁止写。
3. 在模板生成节点上只设引擎参数（尺寸、时长、分辨率、已选工作流）。
4. 已授权立刻 `canvas_look_run`（会先准备）。点名第几条传 `looks=1` 或 `"1,3"`（从 1 数，写成勾选）。不传则跟节点勾选和 runLimit；新建 Look 默认全部。已在跑或已成功的 look 不重提。重抽已成功的某一条时，`looks` 只写那一条并传 `force=1`。不要传 x/y，不要自己 add 子节点。RH 要等到图片落库，不要把「已提交」当成出图完成。
5. 不要对 Look 的子节点单独改 prompt；改文案回 Look 的 `looks[i]`。

## 工具顺序（单节点）

1. `canvas_edit` 确认画布与节点。
2. 已点名，或话里是出图/出视频/配音：立刻 `canvas_add_node` + `connect`。图和视频都看不出来才问一次。
3. `canvas_get_node`。Comfy/RH：`canvas_list_workflows`，标题唯一匹配或已点名 → 立刻 patch `marketAppId`。再读节点：RH 应有 `webappId` 与 `nodeInfoList`，Comfy 应有映射 `nodeInfoList`。0 条或多种都像才问一次。
4. 独立节点把提示词 patch 到 `prompt`。尺寸、时长人没说就留默认。接了 Look 则不要在引擎上写 prompt。
5. **已授权**才 `canvas_run_generate`。返回 `job_id`。
6. **等到终态**：先 `canvas_get_node.runtime`（`jobId` / `status`）。`query_tasks(job_id=…)` 若 `code=not_indexed` 不是没提交，稍后再查。`status` 一次只能填一个。终态后 `canvas_result`。失败看 `code` / `heal_hints`（`empty_prompt` / `missing_reference` / `market_not_selected` / `upstream_blocked` / `latch_timeout`），再 `query_logs`。可修项自动改一次再重提；修过一次仍失败则问人。
7. **看图**：人要求看结果 / 不对再改时读 `canvas_result.file_path` 或 `preview_url`，再 patch。需要镜头跟上用 `canvas_focus`。
8. **停 / 召回**（须本轮明确要求）：`canvas_cancel` / `canvas_recall`。已有文件召回返回 `already_present`。不要点 `fs-gen-stop` 或历史页按钮。

## 工具顺序（Look）

1. 确认 Look 类型（参考是否共用）。
2. 确认引擎 type（已点名或本轮已授权出图 = 已确认）→ **自己** add 一个生成节点 → `connect(kind=media, source=Look, target=引擎)`。不要让人去 Dock 挂。多出来的引擎先断开。
3. `canvas_get_node` 引擎，只 patch 尺寸/时长/工作流等；**不要** patch prompt。
4. Look 上写 looks / 参考栏（见 `10-nodes-catalog.md`）。
5. 已授权立刻 `canvas_look_run`。`looks` 规则见上一节。不要再问引擎挂好了没有。一条失败会继续交其余 look。对每个 `results[].job_id` 用 `query_tasks` 等到终态，再 `canvas_result` 看 `children`。失败则 `query_logs` 后改 Look 文案再提。

## 禁区

- 未授权就提交
- 点页面生成 / 准备 / 停止
- Look 下挂多个引擎，或在子引擎上改 prompt/参考
- 发明 `webappId` / `marketAppId` / `draftId`；代导入 Comfy JSON；整表勾选 `nodeInfoList`
- 工具 / 画板 / 白模走 skill `node_run`（`canvas_run_node`），不要点页面按钮
- 未授权不要 `canvas_cancel` / `canvas_recall`
- 空的上游 RunningHub / Comfy 不会因为「出图」自动提交；要对那个节点再说一次
