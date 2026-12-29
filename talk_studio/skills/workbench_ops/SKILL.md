---
name: workbench_ops
description: >-
  口播工作台（talk_studio）全权操作技能：用户在对话里让你用插件做视频（而不是他自己在管理页点选）时读本篇。
  覆盖 建项目→素材→文案（提取/改写/去AI味/标题）→克隆音色与配音→数字人口播视频（RunningHub / HappyWan / 本地 ComfyUI）→字幕→精剪（Remotion / 时间轴）→质检→导出交付；
  含模式判定、状态机、计费确认门、异步轮询与失败恢复。用户在管理页点选元素发来 cite 芯片时走 page_assist。
---

# 口播工作台 · 全权操作（workbench_ops）

用户说「用口播工作台 / talk_studio 做一条片」「这几张素材帮我出条视频」「把 12 号项目配音重录一下」等，而**没有**在管理页点选元素 → 读本篇。所有操作都走 `talk_studio__*` 工具，不要让用户去界面手点。

## 0. 开场三件事（每轮都做）

1. `talk_studio__check_env` —— 看百炼 Key / 大模型 Key / RunningHub Key 与余额，缺哪个先说哪个。
2. 有 id 就 `talk_studio__get_project(id)`；没有就 `talk_studio__list_projects()` 找（按标题/时间认）。**动手前必须拿到最新 project**（materials / outputs / final_url 都在里面）。
3. 看 `project.status` 与 `video_status` 判定卡在哪一步，只做「下一步」。

## 1. 模式判定

| 信号 | 模式 | 配方 |
|---|---|---|
| 有口播文案 / 抖音链接要改写 / 要数字人口播 / 上传的是人物形象图 + 音色 | **monologue 口播**（现行） | `references/monologue.md` |
| 一堆实拍照片 + 想「自动写分镜脚本、逐镜用参考图生成」 | **storyboard 分镜**（v0.23 起逐步上线：素材卡 + 分镜脚本已可用） | `references/storyboard.md` |

分镜模式工具**只在工具列表里真的出现时才调用**。截至 v0.27.0 全链路已上线：`analyze_materials`（看图 → 素材卡）、`gen_script`（素材卡 → 分镜脚本）、`update_script`、`list_shots`、`gen_script_tts`（按镜配音）、`estimate_cost` / `gen_shot_video` / `shot_status`（逐镜 HappyWan，480p 默认 ≈0.38 元/秒）、`assemble_storyboard`（按镜拼接 + 逐镜字幕 + 可选 BGM → 分镜成片）、`qa_report`。禁止假装调用或编造结果。

分镜模式状态机（下一步唯一工具）：`没项目 → create_project(mode="storyboard")` → `add_material(file=…)` → `analyze_materials(id)` → `gen_script(id, duration?)` → `update_script(id, shot_idx, patch)` 改单镜 → `gen_script_tts(id)`（可按 `retime=1` 贴合配音）→ `estimate_cost(id)` 报价 → 用户确认 → `gen_shot_video(id, confirm=1)`（可先 `dry_run=1` 看提示词）→ `shot_status(id)` → 全部 done → `assemble_storyboard(id)` → `qa_report(id)` 质检。**分镜逐镜生成也要先过计费门**（`confirm=1` 才提交）。

## 2. 口播模式状态机（唯一「下一步」）

```
draft → source → copy → audio → video → done
①  建项目   ② 原文案    ③ 文案    ④ 配音   ⑤ 数字人视频  ⑥ 精剪+质检
```

| 项目现状 | 下一步唯一工具 | 备注 |
|---|---|---|
| 没项目 | `create_project(title, source_text?, materials?)` | materials = uploads 里的文件名列表 |
| `source_text` 空、有链接 | `extract_copy(id, link)` | 抖音分享链接/文案 → 下载 + ASR |
| `source_text` 空、有本地音视频 | 先 `add_material(id, file)` → `extract_copy_file(id, file)` | file 必须在 uploads |
| 没文案 | `rewrite_copy(id, style, markers, extra)` 或 `humanize_copy` 或 `run_pipeline` | 用户只给了想法没给原文 → 先 `update_project(source_text=…)` 写入，再改写 |
| 文案有了、没标题话题 | `gen_titles(id, extra)` | |
| 没音色 | `enroll_voice(name, audio_file, model?)` → `list_voices` | audio_file 必须在 uploads；音色与模型绑定 |
| 没配音 | `tts(id, voice_id?, speech_rate?, tone?, model?)` | 改文案会清空下游配音/成片（`update_project` 有提示） |
| 有配音、没视频 | `gen_video(id, engine?, prompt?, duration?, prompt_extra?)` | **先过 gate（见 §3）**；可先 `gen_video_prompt` 预览提示词（不扣费） |
| `video_status=running` | `video_status(id)` 轮询 | 见 `references/gates.md` §轮询 |
| 有 video_file、没字幕 | `gen_subtitle(id, max_chars?)` | |
| 要出成片 | `remotion_edit(id, …)`（首选）或 `auto_edit(id, …)`（快） | 字幕/标题/BGM 参数都有默认值，先用默认出一版 |
| 要质检 | `qa_report(id, output_id?)` | 看长停顿 / LUFS / 字幕 CER |
| 要交付 | `export_output(id, dest?, filename?)` → `share_deliverable` | 另存后把路径交付给用户 |

详细参数与坑：`references/monologue.md`。

## 3. 硬门（不可越过）

1. **计费确认**：`gen_video`（**默认引擎 happywan**，480p ≈0.38 元/秒、720p ≈0.75 元/秒、单段 ≤30 秒；`engine=runninghub` 约 0.055 元/秒；`engine=local_comfyui` 本地 0 元但约 13 分钟/段）**未经用户明确同意不得调用**。调用前用一句话报：引擎、总时长、预估费用/耗时，等用户点头。
2. **改文案会清空下游**：`update_project(copy_text=…)` / `rewrite_copy` / `humanize_copy` 之后，配音与成片视为失效，要明确告诉用户「配音/成片需要重做」。
3. **异步不忙等**：`gen_video` 返回后只做一次 `video_status`，running 就告诉用户「已提交，预计 X 分钟，回来说一声/我稍后再查」，不要把轮询写成死循环。
4. **失败先读错误**：工具返回 `ok=false` 时把 `error.message` 原文给用户，按 `references/gates.md` §失败恢复 处理，不重复提交同一个会扣费的任务。
5. **不编造**：视频没生成完不许说成片好了；费用、时长、文件名一律取工具返回值。

## 4. 参考文件路由

| 要什么 | 读哪篇 |
|---|---|
| 54 个工具的完整参数 / 返回 / 前置条件 / 计费 | `references/tools.md` |
| 口播模式 8 步操作配方 + 常用参数值 | `references/monologue.md` |
| 分镜模式（v0.23+）配方与上线状态 | `references/storyboard.md` |
| 确认门话术、异步轮询、失败恢复 | `references/gates.md` |
| 验收清单（字幕/时长/响度/抽帧） | `references/qa.md` |

`/explainer-video-studio` 管「怎么做出好视频」（写稿方法论、humanizer-zh、审片打分）；工作台技能只管「用哪些工具、什么参数、什么门」。

## 5. 纪律

- 只操作**当前项目**；不确定 id 时先 `list_projects` 让用户确认，不猜。
- 一个回合内能并行的只读调用（`get_project` + `list_voices` + `list_avatars`）可以同批发；写操作一次一个。
- 每完成一步向用户报「做了什么 + 产物（文件/链接/时长）+ 下一步建议」，不贴原始 JSON。
- 敏感项：`get_settings` 不含 Key 明文，可以直接读；不要向用户复述 Key。
