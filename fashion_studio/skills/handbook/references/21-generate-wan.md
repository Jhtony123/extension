# 内置视频节点（`aiVideoGenerate`，少用）

少用。预置 id `bailian_wan3_video`（adapter `http_json`）。文生 / 首帧 / 首尾帧 / 全能参考。须与 API Key 同一业务空间的 WorkspaceId。用户只说生视频时不要用本节点。

操作 skill：`canvas_edit`。人类明确要求生成：`generate_run`。白模运镜：`white_model`。配 Key / Workspace：`model_config`。

## 何时用

- 用户要出视频：走秀、运镜、产品转动、口播画面。
- 仅当用户点名这个内置视频节点时使用。用户只说「生视频」不要打开本分册，走 `28` + RunningHub 或 Comfy。
- 白模 previz 当镜头参考：`whiteModelMotion` → 本节点。

不要用：只要静帧（`aiGenerate`）；只要运镜**词**（`videoMotion`）；3D 站位请走白模而不是本节点手填 mode。

## 模式（`mode`，连线/Dock 决定；MCP 提交时按节点当前 mode）

| mode | 侧栏 | 需要的上游 | 载荷 |
|------|------|------------|------|
| `t2v` | 文生视频 | 无媒体 | `media=[]`，prompt 必填 |
| `first_frame` | 首帧 | 恰好 1 张图 | `first_frame` ×1 |
| `first_last_frame` | 首尾帧 | 首帧图 + 尾帧图各 1 | 不可缺一张 |
| `reference` | 全能参考 | ≥1 个图/视频/音频 | 图≤10、视频≤5、音频≤5；**不可**再混 first/last_frame |

`whiteModelMotion` 连上后前端会切 `mode=reference`，并把 previz 当作 `reference_video`（提示词里是 `视频1`）。

`mode` 已在 `canvas_get_node` schema 里，可 `canvas_patch_node({"mode":"first_frame"})`。**不要靠猜改**；用户明确要换模式再写。优先用连线表达：一张图当首帧、白模当参考视频、两张图当首尾帧。

## 可写字段

| 字段 | 含义 | 默认 / 枚举 |
|------|------|-------------|
| `prompt` / `promptText` | 提示词 | 空；t2v 必填 |
| `mode` | 文生/首帧/首尾帧/参考 | `t2v`；`first_frame` `first_last_frame` `reference` |
| `resolution` | 分辨率 | `720P`；`480P` `1080P` |
| `duration` | 秒 | `5` |
| `ratio` | 画幅 | `adaptive`；也可 `16:9` / `9:16` / `1:1` |

参考媒体走 `mediaInput` 或白模/工具输出，再 `connect`（`kind=media`）。禁止 `mediaAssetIds`。

## 提示词契约

token 按种类 1-based：`图1` `视频1` `音频1`。白模默认句**勿删**：

```text
视频1 是灰盒 previz：只继承镜头路径、取景、体块站位与角色位移；不要继承灰模材质、线框或网格地面。身份、服装与场地以其它参考图为准。
```

首帧例：`图1 是首帧：镜头缓慢前推，模特向右转身，保持服装与人脸。`

## 用法

1. 确认画布与节点（`canvas_edit`）。
2. `canvas_add_node(type=aiVideoGenerate)`，patch `prompt` / `duration` / `resolution` / `ratio`。
3. 按模式挂上游：
   - t2v：只写 prompt
   - 首帧：1 个 image `mediaInput` → 本节点
   - 首尾帧：2 个 image 输入（或 `framePair` 抽帧后再连）
   - 参考：图/视频/音频输入；白模连上即可
4. 时长、分辨率、画幅人没说就留默认。已授权：`canvas_run_generate`。白模录制走 `canvas_run_node`，不要点页面。

未配 Key / WorkspaceId：`list_models` 看 `bailian_wan3_video`；`upsert_model` 可补 `extras.workspace_id`；Key 用 `set_model_secret(secret_slot=dashscope)`，明文必须用户本轮给出。

## 案例

### A. 文生 5 秒横版

```json
{ "prompt": "影棚内模特穿米色西装缓慢转身，商业广告感，稳定云台", "duration": 5, "ratio": "16:9", "resolution": "720P" }
```

### B. 产品图做首帧

- `mediaInput`(产品) → `aiVideoGenerate`
- prompt 写清「图1 是首帧」+ 运动（推/摇/绕）
- patch `mode=first_frame`。已授权则 `canvas_run_generate`

### C. 白模运镜 + 服装参考

- `whiteModelMotion`（sceneDsl）→ `aiVideoGenerate`
- 另挂服装/模特 `mediaInput`（`图1`）
- 保留默认 `视频1` 句，补：`身份与服装以图1 为准。`
- `canvas_run_node` 录白模，再对视频节点 `canvas_run_generate`。不要让人点白模按钮

### D. 从成片抽首尾帧再补中间

- `mediaInput`(成片视频) → `framePair` → 两张帧再进 `aiVideoGenerate`（首尾帧模式）
- `framePair` 走 `canvas_run_node`，成片 `canvas_run_generate`。不要让人分别点按钮

### E. 批量 look

Look 批量见 `28-generate-run.md`。视频 Look 不要写 `systemPrompt`。

## 禁止

- 未授权就 `canvas_run_generate` / 点 `fs-gen-run` / `startJob`
- Look 下挂两台引擎，或在已接 Look 的视频节点写 prompt/参考
- 把 `videoMotion` 当成 3D 场景
- 全能参考里再塞 first_frame/last_frame
- 超过参考个数上限
- 手改白模连线后的约束句去「继承灰模材质」
- 白模录制走 `canvas_run_node`，不要点页面
