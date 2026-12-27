# talk_studio 工具全表（45 个，v0.21.1）

所有工具名带前缀 `talk_studio__`；返回统一为 `{ok, status, summary, data, error}`——`ok=false` 时看 `error.message`。
凡参数写「uploads」的，指插件 `uploads/` 目录里的**文件名**（不是绝对路径）；上传的文件才能被项目引用。

## A. 状态与项目

| 工具 | 关键参数 | 做什么 / 返回要点 | 前置 / 费用 |
|---|---|---|---|
| `check_env` | — | 百炼配音 Key、大模型 Key、RunningHub Key 与余额 | 免费，开场先调 |
| `list_projects` | `limit` | 项目列表（含 final_url / materials_count / outputs_count） | 免费 |
| `get_project` | `id` | 项目全字段 + materials + outputs + final_url | 免费，动手前先调 |
| `create_project` | `source_text`, `title`, `materials` | 新建项目；materials 为 uploads 文件名列表 | 免费 |
| `update_project` | `id` + 任意：`copy_text` `title_text` `topics` `voice_id` `avatar_id` `source_text` `title` `video_prompt_extra` `bgm_material_id` | 改字段；**改文案会清空下游配音/成片** | 免费 |
| `delete_project` | `id` | 删除项目 | 不可逆 |

## B. 项目素材（图片/视频/音频）

| 工具 | 关键参数 | 做什么 |
|---|---|---|
| `list_materials` | `id` | 列项目素材（含 `m:<id>` 形式 id） |
| `add_material` | `id`, `file`, `kind?`, `name?` | 把 uploads 里的文件名登记为项目素材（后期剪辑用） |
| `delete_material` | `id`, `material_id` | 删一条素材记录 |

## C. 文案

| 工具 | 关键参数 | 做什么 | 备注 |
|---|---|---|---|
| `extract_copy` | `id`, `link` | 抖音分享链接/分享文案 → 下载视频 + ASR → `source_text` | 联网下载 |
| `extract_copy_file` | `id`, `file` | uploads 里的音视频 → ASR → `source_text` | |
| `rewrite_copy` | `id`, `style`, `markers`, `extra` | 改写 `source_text` → `copy_text`；style：natural / hook / concise / pro / warm；markers=1 带【笑】【停顿】等标记 | 调 DeepSeek（llm_skills/rewrite） |
| `humanize_copy` | `id`, `extra` | 去 AI 味（humanizer-zh 规则），润色当前 `copy_text` | llm_skills/humanize |
| `gen_titles` | `id`, `extra` | 生成 3 个标题 + 5~8 个话题 → `title_text` / `topics` | llm_skills/titles |
| `run_pipeline` | `id`, `steps`（默认 `rewrite,humanize,titles,tts`）, `style`, `tone`, `markers`, `speech_rate`, `voice_id`, `model` | 一键跑 改写→去AI味→标题→配音 | **不提交视频任务** |

## D. 配音与音色

| 工具 | 关键参数 | 做什么 | 备注 |
|---|---|---|---|
| `enroll_voice` | `name`, `audio_file`, `ref_text?`, `model?` | 用 uploads 参考音频克隆音色 | model 决定家族：cosyvoice 换型号要重新克隆；qwen 家族 3.1/3.0 通用 |
| `list_voices` | — | 已克隆音色（含 id / model / is_default） | |
| `voice_preview` | `id` | 返回可播放 URL；本地无参考音频时可能走一次 TTS | 小额 |
| `set_default_voice` / `delete_voice` | `id` | 设默认 / 删记录 | |
| `tts` | `id`, `voice_id?`, `speech_rate?`, `tone?`（none/natural/lively/calm/warm）, `instruction?`, `model?` | 用克隆音色合成配音 → `audio_file` / `audio_duration` | 百炼计费（很小）；CosyVoice 解析【笑】【停顿】等标记 |

## E. 数字人形象

| 工具 | 关键参数 | 做什么 |
|---|---|---|
| `list_avatars` | — | 形象列表（含 id / name / prompt / is_default） |
| `add_avatar` | `name`, `image_file`（uploads 文件名）, `prompt?`, `width?`, `height?` | 新增形象；`prompt` 是形象自带的镜头提示词 |
| `set_default_avatar` / `delete_avatar` | `id` | 设默认 / 删记录 |

## F. 数字人视频

| 工具 | 关键参数 | 做什么 | 费用 |
|---|---|---|---|
| `gen_video_prompt` | `id`, `extra?` | LLM 生成单镜镜头提示词，只返回文本 | 免费（llm_skills/video_prompt） |
| `gen_video` | `id`, `engine?`, `prompt?`, `duration?`, `aspect?`, `megapixels?`, `prompt_extra?` | 提交数字人视频；`prompt` 留空 = 形象 prompt 或 LLM 动态生成 | **计费，先过确认门** |
| `video_status` | `id` | 查进度；全部片段完成自动下载+拼接 → 登记成片版本（kind=avatar，设为 final） | 免费 |

`engine` 取值：`runninghub`（默认，约 0.055 元/秒，长音频自动分段）/ `happywan`（RunningHub HappyWan 参考生视频，约 0.8 元/秒，按停顿 ≤10s 分段，导演稿提示词）/ `local_comfyui`（本地 ComfyUI MiniMax H3，0 元，约 13 分钟/段串行）。留空用设置 `video_engine`。

## G. 字幕与剪辑

| 工具 | 关键参数 | 做什么 | 备注 |
|---|---|---|---|
| `gen_subtitle` | `id`, `max_chars?` | 文案分句 + 对齐配音 → SRT（`subtitle_file` + `subtitle_json`） | 免费 |
| `apply_edit` | `id` + 字幕/标题样式（sub_size / sub_color / sub_x / sub_y / title_text / title_enabled …） | 把字幕/标题烧进成片 → `edit_file`，登记 kind=edit | ffmpeg |
| `auto_edit` | `id`, `shots?`, `title_text?`, `ending_text?`, `tighten?`, `fade?`, `bgm?`, `bgm_vol?`, `label?`, `set_final?` | 内置时间轴引擎一键成片（收气口 + 空镜叠化 + 逐句字幕 + BGM） | bgm 传素材 id（`m:12`）；**省略=沿用项目 bgm_material_id；传 ""/none=不加** |
| `remotion_edit` | `id`, `ending_text?`, `title_text?`, `bgm?`, `bgm_vol?`, `label?`, `set_final?` + 字幕/标题样式 | **首选**：Remotion 逐帧精剪（动感字幕/标题滑入/收尾大字/叠化/进度条） | 首次 npm install；53s 片约 3~5 分钟（同步等待） |
| `export_to_jianying` | `id` | 只导出剪映导入包（成片+配音+SRT+说明）到 `downloads/jianying_p{id}/` | **不代剪**，交给用户手动导入 |

## H. 成片版本与交付

| 工具 | 关键参数 | 做什么 |
|---|---|---|
| `list_outputs` | `id` | 全部成片版本（含 id / kind / label / is_final / 时长） |
| `set_final_output` | `id`, `output_id` | 设最终成品 |
| `delete_output` | `id`, `output_id` | 删一个版本 |
| `import_output` | `id`, `path`, `label?`, `kind?`, `source?`, `set_final?` | 外部成片（剪映导出 mp4）收进项目，默认设为 final |
| `export_output` | `id`, `output_id?`（默认 final）, `dest?`（文件夹或 .mp4 全路径；空=设置 export_dir/桌面）, `filename?` | 另存成片，返回保存后完整路径 → 随后 `share_deliverable` |
| `open_output_dir` | `id`, `output_id?`, `path?` | 资源管理器打开并选中 |
| `pick_folder` | `title?`, `initial?` | 弹系统选文件夹对话框（HITL，用户在场才用） |

## I. 配图（可选）

| 工具 | 关键参数 | 做什么 | 费用 |
|---|---|---|---|
| `illustrate` | `id`, `provider?`（comfyui / runninghub）, `prompts?`, `count?` | 按文案生成配图提示词并出图，自动登记为项目素材（固定命名 `配图_p{id}_NN.png`，重复生成覆盖） | comfyui 本地 0 元；runninghub 计费 |

## J. 任务 / 设置 / 质检

| 工具 | 关键参数 | 做什么 |
|---|---|---|
| `list_tasks` | `limit?`, `project_id?` | 任务记录（step / status / message / result_json） |
| `get_settings` | — | 读设置（不含 Key 明文） |
| `save_settings` | 任意设置键：`video_engine` `rh_aspect` `tts_model` `speech_rate` `rewrite_style` `rewrite_markers` `video_chunk_sec` `happywan_resolution` `happywan_chunk_sec` `happywan_scene` `auto_edit_*` `illustrate_provider` `export_dir` … | 保存设置 |
| `qa_report` | `id`, `output_id?` | 质检：长停顿 / 响度 LUFS / 字幕回读 CER / 抽帧拼图 → `qa_json` |

## 常用枚举值

- `rewrite_copy.style`：`natural` `hook` `concise` `pro` `warm`
- `tts.tone`：`none`（不加语气指令）`natural` `lively` `calm` `warm`
- `gen_video.engine`：`runninghub` `happywan` `local_comfyui`
- `illustrate.provider`：`comfyui` `runninghub`
- 成片版本 `kind`：`avatar`（数字人原片）`edit`（自动剪辑/字幕版）`jianying`（外部导入）
