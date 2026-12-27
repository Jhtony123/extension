# RunningHub 节点（`runninghub`）

跑用户在节点 Dock / 超市里**已经选好**的 RH AI 应用。未点名引擎时，出图优先走这里或 Comfy，不要改挂内置图像节点。

操作 skill：`canvas_edit`。人类明确要求生成：`generate_run`。Key：`model_config`（`secret_slot=runninghub`）。新节点种类不要做成 RH 导入壳（走 `custom_node`）。

## 何时用

- 用户点名「用 RunningHub」「RH 那个换装/放大应用」。
- 画布上已有 `runninghub` 节点，要改提示词或挂参考图。
- 用户消息带 `【RH API对接】`、接口地址和接口文档：走下面「API 对接」，只调 `canvas_import_rh_api`。

用户只说「生图」、还没点应用名：问一次超市里哪一条，不要改挂 `aiGenerate`。本机 workflow → `comfyui`。

## 可写 / 只读

| 字段 | 可写 | 说明 |
|------|------|------|
| `prompt` / `promptText` | 是 | 应用吃的文本；token 用 `图1`/`视频1`/`音频1` |
| `appName` | 是 | 显示名，可补 |
| `label` | 是 | 节点标题 |
| `mediaAssetIds` | **否** | 只读。直接写 id 预览必坏 |
| `mediaSlotLabels` / `mediaSlotKinds` | **否** | 只读图例；建上游时对齐种类 |

应用本体来自已上架超市行。主脑 `canvas_list_workflows(kind=runninghub)`：用户已点名或标题唯一匹配（如 nano banana2 → IMAGE 2.5）则立刻 patch `marketAppId`。0 条或多种都像才问一次。不要发明 webappId。除下面「API 对接」外，不要走超市写入工具。

## API 对接（唯一允许的超市写入）

用户消息带 `【RH API对接】`（芯片 label 或 `[DESKTOP_AGENT_ASK_WRAP]` 里 `### RH API对接` 正文）时，先看接口地址属于哪一种，然后立刻 `canvas_import_rh_api`。`canvas_id` 和 `node_id` 从同一段正文里的 `@ext:fashion_studio/node:{canvasId}:{nodeId}` 读。气泡上只有「RH API对接」，没有这条 cite。不要改成自定义 HTTP 节点，不要停下来让用户二选一。

**AI 应用**（地址是 `api-detail/{id}` 或 `/run/ai-app/{id}`）：

1. 从文档抄 `nodeInfoList`（每项必须有文档里的 `nodeId` + `fieldName`；文档写了才带 `fieldType` / `description` / `fieldValue`）。
2. 对不齐 id 就停，不要猜数字 id。

**标准模型**（地址是 `openapi/v2/` 后的路径，或裸路径如 `rhart-video/minimax-h3-rh-enhanced/ref2va`。参数是 prompt / resolution / duration 这类扁平字段，没有 nodeInfoList、没有 webappId）：

1. 把文档参数表收成 `node_info_list`。每项只要 `fieldName`；`nodeId` 省略。文档写了才带 `fieldType` / `description` / `fieldValue` / `options`。
2. 图片、视频、音频字段的 `fieldType` 用文档里的类型（IMAGE / VIDEO / AUDIO）。不要发明文档没有的字段。

两种都：

3. 调 `canvas_import_rh_api(canvas_id, node_id, endpoint_url, title, node_info_list)`。`endpoint_url` 用用户给的地址原文。`title` 用文档标题。
4. `canvas_get_node` 确认 `nodeInfoList`。AI 应用再确认 `webappId`；标准模型确认 `rhApiKind=standard` 且 `apiEndpoint` 是该路径（`webappId` 应为空）。不要整表 patch `nodeInfoList`。导入这一步不要 `canvas_run_generate`。

人类之后明确要求生成时：标准模型直接 `canvas_run_generate`。不要因为它没有 `webappId` 再去选 AI 应用。服务端按 `apiEndpoint` 提交 OpenAPI v2，参考素材走 v2 上传。AI 应用仍走原来的 `webappId`。

文档没有参数表就问一次，不要编。其它情况仍禁止超市写入。普通「用某个 RH 应用」只 `canvas_list_workflows` + patch `marketAppId`。

## 参考图怎么挂

1. `insert_asset` 或使用库/`发送AI` 已给的 `asset_id`。
2. `canvas_add_node(type=mediaInput, asset_id=…)`（`mediaKind` 对齐槽：image/video/audio）。
3. `canvas_connect(kind=media, source=mediaInput, target=runninghub)`。
4. `canvas_get_node` 看 `incomingMedia` / `mediaSlotLabels`，再 patch 提示词。授权开火时服务端按上游槽上传到 RH，不要发明文件名、不要把超市 demo 哈希当参考图。

禁止：给 RH 节点写 `mediaAssetIds`；禁止 `mediaInput`→`batchLook` 这种挂法套到 RH（batch 是另一套栏位）。

批量：参考写在 batch 栏里。Look **只连一台** `runninghub`，这台 RH 也不要再接第二个 Look。确认「用 RH」后 add+connect；不要在 RH 节点写 prompt/参考。授权后 `canvas_look_run`。

## 用法

1. 确认画布。用户已点名 RH / nano banana / IMAGE 2.5 或本轮已授权出图：不要再等确认，直接加节点。
2. `canvas_add_node(type=runninghub)`。
3. `canvas_list_workflows(kind=runninghub)`。标题唯一匹配或用户已点名 → 立刻 patch `id` 到 `marketAppId`。**选用已有应用 ≠ 主脑代导入。** 服务端写入 `webappId`、`appName`、`nodeInfoList`。不要发明 webappId，不要只把标题写进 `appName`。
4. `canvas_get_node` 确认工作流参数已在 schema 里（id 为 `nodeId:fieldName`，标题唯一时可直接 patch 标题）。歌名、风格、歌词各自写入对应参数，不要全塞进 `prompt`。`prompt` 只同步主提示词那一栏。禁止整表 patch `nodeInfoList`。未接 Look 时挂参考；接 Look 时主提示词写在 Look 上，其余参数仍 patch 到本节点。
5. 人类已明确要求生成：`canvas_run_generate`。不要点 `fs-gen-run`。

未配 RH Key：`list_models` 看 `runninghub` 行 → `set_model_secret(secret_slot=runninghub)`，明文必须用户本轮给出。

## 案例

### A. 已有 RH 换装应用 + 两张图

- 两个 `mediaInput` → `runninghub`
- prompt：`图1 为服装，图2 为模特，保持脸与姿势。`
- `list_workflows` → patch `marketAppId` → `get_node` 见 `webappId` + `nodeInfoList` → 独立节点写 prompt → `canvas_run_generate`

### B. 工作区方案落到 RH

- 先确认画布，并确认用的是哪条 RH 应用
- add `runninghub` + 按需 `textNote`（`kind=prompt`）
- 不要在用户没选应用时假装已经能跑

### C. 批量 look

Look 批量见 `28-generate-run.md`。视频 RH 不要写 `systemPrompt`。

## 禁止

- 写 `mediaAssetIds`
- 新增超市写入 / `market_write` / 代用户保存市场应用（**例外**：消息带 `【RH API对接】` 时只许 `canvas_import_rh_api`）
- 未授权就提交 / 点 `fs-gen-run` / `startJob`
- Look 下挂两台引擎，或在已接 Look 的 RH 节点写 prompt
- 发明 `webappId`
- 把 RH 节点当成自定义 HTTP 生成脚手架（那是 `custom_node` + `http_json`）
