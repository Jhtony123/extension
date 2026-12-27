---
name: generate_run
description: >-
  人类明确要求完成印象画布生成（出图/视频/音频/跑 RH/Comfy/自定义/Look 批量）时，经 MCP 提交任务。
  也可授权取消或召回。先确认引擎与核心参数；Look 只挂一台引擎并从 Look 开火。未明确授权时不要用。
---

# 授权生成（generate_run）

人类说「帮我生成图片/视频/音频」「出图」「跑一下」时使用。只搭节点、改尺寸 → `canvas_edit`，不要本 skill 开火。

对外名：`ext_fashion_studio__generate_run`。手册：`ext_fashion_studio__handbook` → `references/28-generate-run.md`。

## 必守

1. **授权门。** 本轮必须有明确生成指令。任务开头已说「帮我生成 / 出图 / 跑一下」= **本轮已授权**，后面不要再问、不要 `present_structured_options` 让人自己挂节点。
2. **引擎。** 已点名立刻 `canvas_add_node` + `connect`。没点名：出图或出视频问一次用哪条 RunningHub 应用或 Comfy 超市行，不要自己挂 `aiGenerate` / `aiVideoGenerate`。只有用户点名这两个内置节点才用，且不要在方案里主动提起。配音 → `aiTts`。先 `canvas_current`。本会话已经在改画布 A 时：打开的仍是 A 或未挂载就继续 A；打开的是另一张且用户没点名，先问再写。尺寸、时长、分辨率人没改就用节点默认，不要复述追问。
3. **独立节点的参数。** 没接 Look 时，提示词写在这个生成节点的 `prompt` 上，图号用 `incomingMedia` 的 `图1` / `视频1` / `音频1`。`aiGenerate` / 文生视频 / `aiTts` / 自定义 HTTP 提示词为空会本机拒绝。接了 Look 则提示词只写在 Look 上。
4. **Comfy / RH 超市。** `canvas_list_workflows` 列出已有行。标题唯一匹配或用户已点名 → 立刻 patch `marketAppId`。服务端会把该行拉到节点上（RH：`webappId` + `nodeInfoList`；Comfy：映射 `nodeInfoList`）。`canvas_get_node` 看到这些字段后再写 `prompt` 并提交。0 条或多种都像 → 只问一次。禁止代导入、禁止整表 `nodeInfoList`、禁止发明 id、禁止只写应用名就提交。
5. **Look。** 只 connect 一个生成节点。提示词和参考只写在 Look 上。已授权只调 `canvas_look_run`（会先准备）。不要让人去 Dock 挂。
   - `looks="1"` / `"1,3"` 写成勾选；`"all"` 跑全部。不传则跟节点勾选和 runLimit，新建 Look 默认全部。已在跑或已成功的不重提。姿势或景别要重抽已成功的某一条时，`looks` 只写那一条并传 `force=1`。
   - 不要对子节点 `canvas_run_generate`，不要传 x/y，不要自己 add 子节点。
6. **开火。** 单节点 `canvas_run_generate`。Look 只 `canvas_look_run`。不要点 `fs-gen-run`。
7. **提交后等到终态。** 立刻用 `canvas_get_node.runtime.jobId` / `status`。`query_tasks(job_id=…)` 若 `code=not_indexed` 表示历史行未落库，不要当成没提交。`status` 一次只能填一个。终态后 `canvas_result` 看产物与 `heal_hints`。失败再 `query_logs`。看返回的 `code` / hints：`empty_prompt` / `missing_reference` / `market_not_selected` / `upstream_blocked` / `latch_timeout`。可修项 **自动修一次** 再重提；仍失败则停下来问人。
8. **看图闭环。** 人说「看看图 / 不对再改 / 自动修好」时用 `canvas_result` 的 `file_path` / `preview_url` 看图，再 patch + 授权重提。落地或出图后可用 `canvas_focus`（add / recipe 默认已 follow）。
9. **停 / 召回。** 人类说「停一下 / 取消」→ `fashion_studio__canvas_cancel`。说「召回 / 找回结果」→ `fashion_studio__canvas_recall`（已有文件会 `already_present`）。不要点 `fs-gen-stop` / 历史页召回。
10. 自定义 `kind=generate`（http_json / model_bus）也走 `canvas_run_generate`。`backend=comfyui` 改走 `comfyui` 节点 + 超市行，禁止 `custom_generate`。工具 / 画板 / 白模走 `node_run`。空的上游 RH/Comfy 不自动提交。`canvas_apply_recipe`（`qwen_still` / `ref_swap` / `look_batch`）不自动开火。
