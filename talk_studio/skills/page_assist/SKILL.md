---
name: page_assist
description: >-
  结合用户点选的页面元素 cite 与本插件 MCP 工具，回答管理页相关问题、代用户操作口播工作台。
  AI-native：除了在界面上手点，所有操作（建项目/加素材/改写/配音/出片/精剪/选最终成品/同步外部成片）都可以在对话里用 talk_studio__* 工具完成。
---

# 口播工作台 — 页面协同助手（page_assist）

## 何时使用

- 用户已在管理页通过 Design Mode 点选元素并**发送** `@ext:talk_studio/el:…` chip（会话已激活本插件 ToolGroup + 本 skill）。
- 用户直接用对话要求做口播项目：新建项目、补素材、改写文案、生成标题话题、配音、生成数字人视频、字幕剪辑、Remotion 精剪、导出剪映导入包（手动剪）/ 同步外部成片、挑选最终成品。

## AI-native 约定

- 界面上的每一步都有对应工具，**用户说一句话就能完成整条流水线**；不要只说"请去界面点"。
- 报价/扣费要先讲：数字人视频走 RunningHub（约 0.055 元/秒），**未经用户明确同意不要调 `talk_studio__gen_video`**；其余步骤（改写/标题/配音/字幕/烧制/导入）不额外扣 RunningHub。
- 每次返回里的 `data.project` 包含：全部字段 + `materials`（项目素材）+ `outputs`（成片版本）+ `final_output` / `final_url`（当前最终成品）。
- 多轮操作先 `talk_studio__get_project`（或 `list_projects`）确认现状，再动手。

## 工具地图（全部 `talk_studio__*`）

- 状态：`check_env`、`list_projects`（返回值带 `final_url` / `materials_count` / `outputs_count`，可直接给用户列卡片）、`get_project`
- 项目：`create_project`（`title` / `source_text` / `materials` 素材文件名列表）、`update_project`、`delete_project`
- 项目素材（图片/视频/音频，供后期剪辑）：`list_materials`、`add_material`（`file` = 已上传到插件 uploads 的文件名）、`delete_material`
- 获取文案：`extract_copy`（抖音分享链接/分享文案 → 下载 + ASR）、`extract_copy_file`（uploads 里本地视频/音频）
- 文案：`rewrite_copy`（style：natural/hook/concise/pro/warm；`markers` 控制语气标记；`extra` 用户补充要求）、`humanize_copy`（去 AI 味：按 humanizer-zh 规则润色当前文案，不改事实/限定/语气标记；`extra` 用户补充要求）、`gen_titles`（`extra` 用户补充要求）
- 配音：`tts`（克隆音色，返回 audio_file / audio_duration；`model` 可显式指定合成模型对比，不传按 项目上次 `tts_model` > 音色绑定的 model 兜底；同家族可换型号，跨家族会报错要重新复刻音色）
- 可用的百炼配音模型：`cosyvoice-v3.5-plus / cosyvoice-v3.5-flash / cosyvoice-v3-plus / cosyvoice-v3-flash / cosyvoice-v2 / qwen-audio-3.1-tts-plus / qwen-audio-3.1-tts-flash / qwen-audio-3.0-tts-plus / qwen-audio-3.0-tts-flash`（`enroll_voice(model=…)` 克隆音色时指定；qwen 家族同一 voice_id 可通用于 3.1/3.0 的 plus/flash；cosyvoice 换模型要重新克隆）
- 一键流水线：`run_pipeline`（steps 默认 `rewrite,humanize,titles,tts`，可只跑其中几步；不会提交视频任务）
- 视频：`gen_video`（RunningHub 数字人，约 5 分钟/10 秒；`prompt` 留空时先用形象自带 prompt，否则由 LLM 按项目信息动态生成镜头提示词）→ `video_status` 查进度（完成后自动登记一个 `avatar` 成片版本）
- 镜头提示词：`gen_video_prompt`（按项目标题/口播文案/形象/场景图/画面比例用 LLM 生成镜头提示词，`extra` = 用户补充要求（不传则用项目里保存的 `video_prompt_extra`），只返回文本，不提交视频、不扣费）
- 剪辑：`gen_subtitle`（文案分句 + faster-whisper 对齐 → SRT）、`apply_edit`（字幕/标题样式烧进成片，自动登记一个 `edit` 成片版本）、`export_to_jianying`（**只导出剪映导入包**到 `downloads/jianying_p{id}/`，给用户自己手动导入剪映剪；返回 `bundle` 目录 + `guide` 手动导入说明；**不要用剪映 MCP 替用户剪**）
- Remotion 精剪（推荐，第 6 步主引擎）：`remotion_edit(id, ending_text, title_text, bgm, bgm_vol, ending_size, label, set_final, ...字幕样式同名字段)` —— React 逐帧渲染：逐句弹入字幕 + 强调底线 / 标题滑入 / 收尾大字 / 配图空镜叠化 / BGM 淡入淡出 / 底部进度条 → `remotion_p{id}.mp4`，登记成片版本「Remotion 精剪版」。字幕用已有 `subtitle_json`（没有就现场对齐生成）；配图按句子边界自动分配项目素材里的图片；BGM 语义同 auto_edit。首次使用自动 npm install，53 秒片约 4 分钟（同步等待）
- 自动剪辑：`auto_edit`（ffmpeg 时间轴引擎出成片；含死气口收紧；BGM 用 `bgm` 传**项目素材里的音频素材 id**（`m:12` 或 `12`）；**不传 bgm = 沿用项目里保存的 BGM 选择（`bgm_material_id`，界面下拉选的）**；传 `""` 或 `none` = 明确不加；剪映曲库同步不了，先把音频用 `add_material` 加进项目素材）
- 成片版本（多版本 + 选最终成品）：`list_outputs`、`set_final_output`、`delete_output`、`import_output`（把外部成片路径收进项目，默认设为最终成品）
- 成片另存 / 打开目录：`export_output`（`dest` 传文件夹或完整 .mp4 路径，留空 = 上次导出目录 / 桌面；返回保存后的完整路径）、`open_output_dir`（资源管理器打开成片所在目录并选中文件；可传 `path` 打开另存后的文件或导入包文件夹）、`pick_folder`（弹系统「选择文件夹」框，返回选中路径；取消返回 cancelled=true）
- 外部成片回传：用户自己用剪映手动导出后，拿到 mp4 路径 → `talk_studio__import_output(id, path=videoPath, label="剪映成片（手动）", kind="jianying")`，成片同步回项目并成为最终成品
- 素材库：`list_voices`、`enroll_voice`、`voice_preview`（音色试听：本地参考音频缺失时自动从百炼取回，再不行合成一句试听）、`list_avatars`、`add_avatar`；其他：`list_tasks`、`get_settings`、`save_settings`

## 常见对话配方

0. **「问 AI」送来的上下文芯片**（`[DESKTOP_AGENT_ASK_WRAP] ### 文案改写 · #11 …` / `标题话题 · #…` / `镜头提示词 · #…`）：
   用户在管理页的 LLM 功能点填了「补充要求」后点了「问 AI」，宿主把上下文快照附在消息后面。做法：
   - 先 `get_project(id)` 确认最新状态（快照可能是点按钮那一刻的，可能已过期）；
   - 按用户要求直接动手：能走内置链路就传 `extra`（`rewrite_copy(id, style, markers, extra)` / `humanize_copy(id, extra)` / `gen_titles(id, extra)` / `gen_video_prompt(id, extra)`）；要逐句精修就直接 `update_project(id, copy_text=…)`（标题用 `title_text` / `topics`）；镜头提示词就回填到回复里，或让用户在界面点「AI 生成镜头提示词」（会把 `video_prompt_extra` 带上）；
   - 改完提醒用户在工作台点「↻ 刷新项目」看结果；改 `copy_text` 会按既有规则清空下游配音/成片，需要重做。

1. 新建项目 + 素材：`create_project(title, source_text, materials=[...uploads 文件名])`；素材文件须先上传到插件 uploads（界面「新建项目」可一起传）。
2. 一句话到配音：`run_pipeline(id)`（或 `steps="rewrite,titles"`、`steps="humanize"`、`steps="tts"` 单独跑）。
3. 出片（先确认扣费）：`gen_video(id)` → 告诉用户已提交、约需 X 分钟 → 用户回来或稍后 `video_status(id)`；完成后 `outputs` 里多一条「数字人原片」。
4. 精剪成片（动效字幕/标题/收尾大字/配图空镜/BGM）：`talk_studio__remotion_edit(id, ending_text=…, bgm=…)`（同步等待约 4 分钟/53 秒片）→ 完成后告诉用户在「成片版本」预览。
   要剪映手动剪：`export_to_jianying(id)` 只给素材包（`bundle` 目录 + `guide`）→ 把路径和导入说明给用户，让用户自己在剪映里剪；**不要调用剪映 MCP 代剪**。用户剪完发回路径 → `import_output(id, path=…)`。
5. 挑最终成品：`list_outputs(id)` 给用户列版本 → 用户选 → `set_final_output(id, output_id)`；首页项目卡片立即换成该版本的预览。

## 注意

- 视频生成耗时数分钟：提交后不要反复轮询 `video_status`；告知用户可在工作台看进度，或隔一会再查一次。
- 综合 cite 摘要与工具结果作答；禁止自动 `/ext:` 或静默激活。
- 未上传的本地文件：可让用户在界面选文件，或遵循宿主上传工具把文件送进插件 `/uploads` 后再传入文件名。

对外 skill 名：`ext_talk_studio__page_assist`（origin=`extension`）。
