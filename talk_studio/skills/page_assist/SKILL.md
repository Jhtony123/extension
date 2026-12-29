---
name: page_assist
description: >-
  口播工作台「页面协同」助手：用户已在管理页用 Design Mode 点选元素（@ext:talk_studio/el:… cite chip）或在界面 LLM 功能点点「问 AI」送来上下文芯片时读本篇。
  负责把页面上下文对应到 talk_studio__* 工具、回填结果、提示用户刷新。全权代操作（用户没在页面上点选）走 ext_talk_studio__workbench_ops。
---

# 口播工作台 — 页面协同助手（page_assist）

## 何时用

- 用户消息里有 `@ext:talk_studio/el:…` cite chip（点选了管理页元素）。
- 用户消息里有 `[DESKTOP_AGENT_ASK_WRAP] ### 文案改写 · #11 …` / `标题话题 · #…` / `镜头提示词 · #…` 这类「问 AI」上下文芯片。
- 用户就管理页上的某个按钮/字段提问（「这个按钮干嘛的」「为什么视频没出来」）。

**不是**这些场景（用户直接在对话里让你用工作台做视频）→ 读 `ext_talk_studio__workbench_ops`，工具参数去它的 `references/tools.md`，本篇不重复。

## 页面上下文约定

- cite 里的 `#id` 就是项目 id；`data.project` 每次返回都含 全部字段 + `materials` + `outputs` + `final_output` / `final_url`。
- 快照可能过期：动手前先 `talk_studio__get_project(id)` 拿最新状态。
- 改完提醒用户在工作台点「↻ 刷新项目」看结果；改 `copy_text` 会清空下游配音/成片（需重做）。
- 工具都走 `talk_studio__*`（工具全表见 `ext_talk_studio__workbench_ops/references/tools.md`）。

## 「问 AI」芯片处理

| 芯片 | 做法 |
|---|---|
| 文案改写 | 能走内置链路就 `talk_studio__rewrite_copy(id, style, markers, extra)` / `humanize_copy(id, extra)`；要逐句精修就 `update_project(id, copy_text=…)` |
| 标题话题 | `talk_studio__gen_titles(id, extra)` 或直接 `update_project(id, title_text=…, topics=…)` |
| 镜头提示词 | `talk_studio__gen_video_prompt(id, extra)`；把结果回填到回复里，或让用户点界面的「AI 生成镜头提示词」（会带上 `video_prompt_extra`） |
| 其他芯片 | 按芯片里的项目 id + 用户原话，对应到工具；不确定就 `get_project` 后问一句 |

## 页面常见问答口径

- **报价**：`gen_video` 默认引擎 happywan（480p ≈0.38 元/秒、单段 ≤30 秒）；`engine=runninghub` 约 0.055 元/秒；`local_comfyui` 0 元；**未经用户明确同意不调 `gen_video`**。其余步骤（改写/标题/配音/字幕/烧制）不额外扣 RunningHub。
- **视频进度**：提交后不要反复轮询 `video_status`；告知用户在工作台看进度，或隔一会再查一次。
- **剪映**：`export_to_jianying` 只导包（`downloads/jianying_p{id}/`），不调剪映 MCP 代剪；用户剪完回传路径 → `import_output(id, path=…)`。
- **未上传的本地文件**：让用户在界面选文件上传到插件 uploads，再把文件名传进工具。
- 综合 cite 摘要与工具结果作答；禁止自动 `/ext:` 或静默激活。

对外 skill 名：`ext_talk_studio__page_assist`（origin=`extension`）。
