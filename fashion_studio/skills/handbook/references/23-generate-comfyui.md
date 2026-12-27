# ComfyUI 节点（`comfyui`）

本机 Comfy 工作流。运行壳与 RH 类似，但源是本机 / 已保存的 Catalog 行。未点名引擎时可以走这里，不要改挂内置图像节点。

操作 skill：`canvas_edit`。人类明确要求生成：`generate_run`。本机 Comfy 用 `comfyui` 节点选超市行，不要做成 `backend=comfyui` 的自定义种类。页面点选：`page_assist`（G-A13 禁首次导入向导）。

## 何时用

- 用户点名「Comfy」「本机工作流」「用超市里那条 Comfy」。
- 节点已有 `marketAppId`，只需改提示词或挂参考。

不要用：默认云端生图（`aiGenerate`）；RH 云应用（`runninghub`）；用户还没有工作流、要主脑代导入 JSON。

## 可写 / 只读

| 字段 | 可写 | 说明 |
|------|------|------|
| `marketAppId` | **仅已存在的 Catalog 行** | 选用已有行。不要编造 id |
| `prompt` / `promptText` | 是 | 与 mapping 吃的文本对齐；token 用 `图1`… |
| `appName` | 是 | 显示名 |
| `label` | 是 | 节点标题 |
| `source` | 否 | 恒为 `comfyui` |
| `nodeInfoList` | **否** | Dock 投影。禁止整表代勾选映射。各参数用 `canvas_get_node` schema 的 `nodeId:fieldName`（或唯一标题）写入 |

**选用已有行 ≠ 代勾选。** 禁止整表 patch `nodeInfoList`，禁止整表改 workflow 指针代替用户勾选映射。

首次导入 JSON / 勾选映射 / 保存到超市 / 重新映射 = 用户在 Comfy Dock 完成。禁止点：`fs-comfy-import` / `fs-comfy-mapping` / `fs-comfy-market-save` / `fs-comfy-remap`。

导入对照只暂存到节点（`draftId`，`listed=0`），**不会**出现在超市列表。点「保存到超市」才上架。从超市选中已上架行后二次导入 JSON、重新对照，点「覆盖保存」用同一 `marketAppId` 覆盖原工作流与映射。不要代点保存。

## 准备节点

1. 确认画布与「用 Comfy」。
2. `canvas_add_node(type=comfyui)`。
3. `canvas_list_workflows(kind=comfyui)`。标题唯一匹配或用户已点名 → 立刻 patch `marketAppId`。0 条或多种都像才问一次。服务端写入 `appName` 与映射 `nodeInfoList`。不要发明 id，不要整表写 `nodeInfoList`。
4. `canvas_get_node` 确认映射已在。schema 里每个非素材参数的 id 是 `nodeId:fieldName`，标题唯一时也可 patch 标题；禁止整表写 `nodeInfoList`。未接 Look 时：参考图 `mediaInput` + `connect`（`kind=media`），并 patch `prompt`（有提示词字段时必填，服务端写入 `fieldValues`；空着会本机拒绝）。接 Look 时主提示词写在 Look 上，其余工作流参数仍可 patch 到本节点。不要写 `mediaAssetIds`。不要为「参考图」再 upsert 一个 Comfy 自定义种类。
5. 人类已明确要求生成：`canvas_run_generate`。不要点 `fs-gen-run`。G-A13 导入四键仍禁止代点。

本机地址只走插件模型行 `adapter=comfyui` 的 `extras.base_url`（默认 `http://127.0.0.1:8188`）。禁止写公网 Comfy 地址（`public_comfy_url`）。

瞬时失败（gate / unreachable / no output 等）后端会自动重试 2 次；主脑不要自己循环 `startJob`。

Look 见 `28-generate-run.md`。只连一台 `comfyui`，这台也不要再接第二个 Look。

## 案例

### A. 画布上已有 Comfy 节点，只改提示词

- cite 或 graph 定位 → `canvas_get_node`
- 只 patch `prompt`；**不要**带上 `nodeInfoList` / 空的 `marketAppId`
- 参考图已在左侧则不要重挂

### B. 新建 Comfy 节点并选用已有超市行

- add `comfyui`
- 标题唯一匹配或已点名：立刻 patch `marketAppId`，再 `canvas_get_node` 确认映射 `nodeInfoList`
- 挂 `mediaInput`；授权后 `canvas_run_generate`

### C. 用户说「帮我导入这个 workflow JSON」

- **拒绝代操作 Author UI**
- 说明：请在 Comfy 节点 Dock 导入 → 勾选映射 → 保存超市
- 主脑可以准备空 `comfyui` 节点并写 prompt 草稿

### D. 新做一个「永远用这套 Comfy 图」的种类

- 用 `comfyui` 节点选超市行。不要 add `backend=comfyui` 的自定义 generate

## 与 page_assist

点到 `fs-node-comfyui-*`：先 `canvas_get_node` 再答。生成/停止与 `fs-gen-run` / `fs-gen-stop` 同等禁区（G-A11）。导入四键 G-A13。

## 禁止

- 整表 `nodeInfoList` / 代勾选映射
- 公网 Comfy URL
- 超市写入工具（`market_write`）
- 未授权提交；点生成、导入、保存超市、重新映射
- Sidecar 超时不得 `/interrupt` 还在跑或排队的图；不要在提交前 `/free`
- 发明 `marketAppId`
- 用 `update_canvas.flow_json` 塞 workflow
