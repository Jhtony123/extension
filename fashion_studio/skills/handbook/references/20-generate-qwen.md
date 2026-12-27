# 内置图像节点（`aiGenerate`，少用）

少用。预置 id `bailian_qwen_image_3_pro`（adapter `http_json`）。侧栏名「图像生成」，在「生成」下。节点内再选模型。用户只说生图时不要用本节点。

操作 skill：`canvas_edit`。人类明确要求生成：`generate_run`（`28-generate-run.md`）。缺 Key / 要换型号：`model_config` + `32-models.md`。

## 何时用

- 用户要出静帧：商品图、模特换装、背景、海报。
- 仅当用户点名这个内置图像节点时使用。用户只说「生图 / 出图」不要打开本分册，走 `28` + RunningHub 或 Comfy。
- 线稿上色：上游 `sketchBoard` → 本节点（见 `26-sketch-board.md`）。
- 已有结果上圈选再改：skill `image_annotate`，默认 `canvas_annotate_redraw` 做完（见 `27-annotate-dsl.md`）。

不要用本节点：要视频（`aiVideoGenerate`）、要跑 RH 应用（`runninghub`）、要本机 Comfy 工作流（`comfyui`）。

## 可写字段（NVC）

先 `canvas_get_node`。常见可写：

| 字段 | 含义 | 默认 / 枚举 |
|------|------|-------------|
| `prompt` / `promptText` | 提示词（主字段，二者同步） | 空 |
| `size` | 出图像素 | `1024*1024`；`768*1024` `1024*768` `720*1280` `1280*720` `512*512`。写成 `1024x1024` 或 `1024×1024` 会收成星号 |
| `aspect` | 宽高比 | `auto` `1:1` `3:4` `4:3` `9:16` `16:9` |
| `quality` | 质量 | `low` `medium` `high` |
| `resolution` | 档位 | `1k` `2k` `4k` |
| `label` | 节点标题 | 可改成「白裙棚拍」 |

参考图**不要**写进 vars。建 `mediaInput`（`asset_id`）再 `canvas_connect`（`kind=media`）。禁止 `mediaAssetIds`。

换装时衣服材质不够清：`get_asset` 看图后自主 `fashion_studio__asset_crop` 截局部入库，把新 `asset_id` 当参考挂上（见 `31-assets.md`）。不要点页面裁切。

**上限：最多 3 个参考素材。** 超过会在提交生成时失败。接了 Look 时不要在本节点再挂参考。

## 提示词契约

`incomingMedia[].token` 用 `图1` `图2` `图3`（按 media 边顺序）。禁止 `image1`。

```text
图1 是产品平铺：保持款式与颜色，换成棚拍正面，浅灰背景。
```

线稿上游时节点会带默认句，**勿删**：

```text
图1 是线稿：保持构图、轮廓与透视，补全材质、光影与细节；不要把线稿当最终画风。
```

## 用法（工具顺序）

1. `canvas_edit`：确认画布 → `canvas_get_graph` → 确认要建/写入 `aiGenerate`。
2. 无节点：`canvas_add_node(type=aiGenerate, prompt="…")`。可同时 `connect_from` 已有素材节点。
3. 有参考：`insert_asset` 或用库/`发送AI` 已给的 `asset_id` → `canvas_add_node(type=mediaInput, asset_id)` → `connect_to` 本节点。
4. `canvas_patch_node` 写 `prompt`/`size`/`aspect`/`resolution`。接 Look 时不要写 prompt。只改文案时不要动连线。
5. 人类已明确要求生成：skill `generate_run` → `canvas_run_generate`。不要点 `fs-gen-run`。未授权则停在确认点。

Key 未配：先 `fashion_studio__list_models`，再走 `model_config` 让用户在本轮给出百炼 Key（`secret_slot=dashscope`）。

## 案例

### A. 纯文生图

用户：「出一张米色西装外套，影棚正面，1:1」。

- add `aiGenerate`
- patch `{ "prompt": "米色西装外套，影棚正面，商业静物，浅灰无缝背景", "aspect": "1:1", "size": "1024*1024" }`
- 人类说「出一张」即已授权：patch 后立刻 `canvas_run_generate`

### B. 一件衣服换到模特（2 张参考）

- `mediaInput` 衣服（图1）+ `mediaInput` 模特（图2）→ `aiGenerate`
- prompt：`图1 的服装穿到图2 模特上：保持版型与花色，姿势与五官跟随图2，影棚光。`
- 需要第三张风格图再加一个 `mediaInput`（图3），不要加到 4 张

### C. 线稿上色

- `sketchBoard` → `aiGenerate`（`kind=media`）
- 只补材质描述，保留默认「图1 是线稿」句

### D. 批量 look

Look 批量见 `28-generate-run.md`。图像可写 `systemPrompt`；视频 Look 不要写。

## 禁止

- 未授权就 `canvas_run_generate` / 点 `fs-gen-run` / `startJob`
- 写 `mediaAssetIds` 或臆造 `asset_id`
- 未授权却堆一套生图。本轮已出图授权则立刻搭节点并开火
- Look 下挂两台引擎，或在已接 Look 的生图节点写 prompt/参考
- 把会话附件顺序当成 图1/图2（以连线为准）
