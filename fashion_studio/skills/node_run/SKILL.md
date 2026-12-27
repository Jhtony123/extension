---
name: node_run
description: >-
  人类明确要求运行印象画布本地步骤（缩放/拼接/宫格裁/抽帧、画板出线稿、白模录视频）时，
  经 MCP 提交。生成类出图仍走 generate_run。未明确授权时不要用。
---

# 授权运行本地节点（node_run）

人类说「运行缩放」「出线稿」「生成白模视频」「先把上游跑完再出图」时使用。只改字段 → `canvas_edit`。远端出图 / Look → `generate_run`。

对外名：`ext_fashion_studio__node_run`。远端出图不要读 `28-generate-run.md`。

## 必守

1. **授权门。** 本轮必须有明确运行 / 导出指令。只说「改成 9:16」「画个 T 台」不够。
2. **MCP，不点按钮。** `fashion_studio__canvas_run_node`。不要点工具「运行」、`fs-sketch-export`、`fs-wm-record`、`fs-gen-run`。
3. **默认先跑空的本地上游**（缩放 / 拼接 / 画板 / 已打开画布的白模闩锁）。空的 RunningHub / Comfy **不**自动提交（要跑就对人点名那个节点再说一次）。
4. **画板**出线稿后不要自动 `canvas_run_generate`。成片另走 `generate_run`。
5. **白模**须该画布编辑器已打开过（含回到创作中心但未卸）。未挂载会返回 `editor_not_mounted` + `open_hash`，请人打开后再调一次。单独录白模：接单后 `canvas_get_node` 等到 `resultAssetId`。作为出图上游时，MCP 会等到有片或 `latch_timeout`（约 `max(90, durationSec+30)` 秒）才提交引擎。
6. 宫格编辑 / 视频剪辑灯箱仍须人在节点内完成。
7. 失败看 `code`：`editor_not_mounted` / `latch_timeout` / `latch_failed` / `upstream_blocked` / `upstream_no_output`。终态后 `canvas_result` 看产物 / `heal_hints`；白模未挂载先 `canvas_current` 请人打开。
