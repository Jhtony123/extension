# talk_studio 工具全表（v0.27.1 基线 54 个 → v0.30.1 共 58 个；v0.29 以后新增 / 改动的见文末「v0.29–v0.30.1 增补」）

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

`engine` 取值（**默认 happywan**，留空用设置 `video_engine`）：
- `happywan`（默认）：RunningHub HappyWan 参考生视频，**480p ≈0.38 元/秒**（720p ≈0.75），按停顿分 **≤30 秒**段（45s 太慢不用）；提示词按 HappyWan 高级公式（概要 / 参考素材绑定 / 整体设定 / 声音设定 BGM+环境底音 / 分镜设计 台词「」语气<>音效{} / 负向提示）。设置：`happywan_resolution`（默认 480p）`happywan_chunk_sec`（默认 30，上限 30）`happywan_scene` `happywan_bgm`（BGM 主题，空=内置轻快器乐垫底，none=不要配乐）`happywan_sfx`（环境底音/音效）
- `runninghub`：约 0.055 元/秒，长音频自动分段
- `local_comfyui`：0 元，约 13 分钟/段串行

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
| `save_settings` | 任意设置键：`video_engine` `rh_aspect` `tts_model` `speech_rate` `rewrite_style` `rewrite_markers` `video_chunk_sec` `happywan_resolution` `happywan_chunk_sec` `happywan_scene` `happywan_bgm` `happywan_sfx` `sb_duration` `sb_max_shot_sec` `sb_min_shot_sec` `auto_edit_*` `illustrate_provider` `export_dir` … | 保存设置 |
| `qa_report` | `id`, `output_id?` | 质检：长停顿 / 响度 LUFS / 字幕回读 CER / 抽帧拼图 → `qa_json` |

## K. 分镜模式（v0.23.0 起）

| 工具 | 关键参数 | 做什么 | 备注 |
|---|---|---|---|
| `analyze_materials` | `id`, `material_ids?`（留空=全部图片；`m:3` / `3,4` 均可）, `force?`（1=重分析） | 逐张图做视觉分析（百炼 qwen3-vl-plus）→ 素材卡写回 `materials.analysis_json`，并回填 `width/height/role` | 已有分析默认跳过（缓存）；并发 3 路，单张约 4~10 秒；按 token 计费（很便宜，不扣 RunningHub） |

素材卡字段（`materials[].analysis`）：`caption` 一句话看点 ｜ `description` 画面描述 ｜ `subjects[]` ｜ `scene` ｜ `light` ｜ `text_in_image[]`（画面文字 OCR）｜ `usable_as[]` ｜ `suggested_role` ｜ `quality`（good/fair/poor）；另有 `skill` / `model` / `analyzed_at`。
`usable_as` / `suggested_role` 取值：`first_frame` 开场定场 ｜ `ref` 参考图（一致性锚点）｜ `empty_shot` 空镜 ｜ `detail` 细节特写 ｜ `proof` 证据镜头。

### 分镜脚本（v0.24.0）

| 工具 | 关键参数 | 做什么 | 备注 |
|---|---|---|---|
| `gen_script` | `id`, `duration?`（默认设置 `sb_duration`=15；3~120）, `extra?` | 素材卡 + 目标时长 → 逐秒分镜脚本：`script_json`（title / total_sec / aspect / structure / shots[]）+ 写 `shots` 表 | LLM 走 `llm_skills/script_director`，程序校验（`storyboard.normalize_script`）不过回灌 `script_critic` 最多 2 轮；仍不过 → `script_invalid` + 错误列表。返回 `script` / `shots` / `warnings` / `attempts` |
| `list_shots` | `id` | 列全部镜头（也随 `get_project` 的 `shots` 返回） | 每行含 `state`（pending / …）/ `audio_file` / `file_name` |
| `gen_script_tts` | `id`, `shot_idx?`（空=全部有台词镜头；`3` / `"3,4"`）, `voice_id?`, `tone?`, `speech_rate?`, `model?`, `force?`, `retime?` | 按镜配音（克隆音色）→ 每镜一条 wav `sb_p{id}_s{序号}.wav`，回写 `shots.audio_file` / `audio_dur` | 已有配音默认跳过（缓存），`force=1` 重配；对比镜头时长给告警 `over`（配音更长）/`under`（短很多=尾部静音）；`retime=1` 按配音实际时长重排 t0/t1（total_sec 更新）；`gen_script` / 整份替换 script 会清掉旧按镜 wav |
| `update_script` | `id`, `shot_idx?` + `patch?`；或 `script_json?` | ① `shot_idx`+`patch` 改单镜（`dialogue` `speaker` `ref_materials` `ref_voice` `dur` `shot_size` `camera` `action` `evidence` `light` `performance` `sfx` `scene_name`）；② `script_json` 整份替换（重新校验） | 改 `dur` 顺延后续镜头时间轴；改台词校验字数（≤ 时长×4.5）；任何改动 → 该镜 `state=pending`（视频失效），改台词/说话人/音色还清空 `audio_file`（返回 `audio_dirty=true`） |

脚本硬规则（校验器会拦）：Σ 时长 = 目标 ｜ 单镜 1.5~10 秒（`sb_min_shot_sec` / `sb_max_shot_sec`）｜ `t0/t1` 连续从 0 ｜ `ref_materials` 只能用已分析的图片素材 id（`m:N`）1~2 张 ｜ `ref_voice` 只能是项目音频素材 id ｜ 台词字数（不含标点）≤ 时长 × 4.5 ｜ 每镜有 `shot_size` `camera` `action` `evidence`。
`shots[]` 字段：`idx / t0 / t1 / dur / scene_no / scene_name / shot_size / camera / action / evidence / light / ref_materials[] / ref_voice / speaker（画外音旁白|博主出镜口播|无人声）/ dialogue / performance / sfx` + 状态 `state / audio_file / file_name / prompt / task_id`。

### 逐镜 HappyWan 生成（v0.26.0）

| 工具 | 关键参数 | 做什么 | 备注 |
|---|---|---|---|
| `estimate_cost` | `id`, `engine?`, `resolution?` | 分镜费用预估（每镜 `ceil(时长)` 秒 × 单价：480p 0.38 / 720p 0.75 / 1080p 1.5 元/秒，设置 `happywan_price_*` 可改） | 返回 `shots[]`（shot_idx / dur / duration_opt / cost / state）+ `total_cost` / `pending_cost`；不扣费 |
| `gen_shot_video` | `id`, `shot_idx?`, `resolution?`, `force?`, `confirm?`, `dry_run?`, `prompt_extra?` | 逐镜提交 HappyWan 参考生视频（参考图 1~2 张 + 该镜配音 + 该镜六段提示词） | **硬门**：`confirm` 不是 1 → 只返回 `need_confirm` + 预估，不提交；`dry_run=1` → 只返回每镜提示词（不扣费）；`shot_idx` 空 = 全部 pending（queued/running/done 跳过），`force=1` 重做；2 张参考图自动拼素材参考板；无人声镜自动静音 wav；状态 → `queued` |
| `shot_status` | `id`, `shot_idx?` | 查逐镜进度：SUCCESS → 下载 `shot_p{id}_s{NN}.mp4` → `state=done`；FAILED → `state=failed`（`error` 原因） | 返回 `shots[]` / `counts` / `all_done`；全部 done → `all_done=true` |

### 分镜成片拼接（v0.27.0）

| 工具 | 关键参数 | 做什么 | 备注 |
|---|---|---|---|
| `assemble_storyboard` | `id`, `label?`（默认「分镜成片」）, `bgm?`, `bgm_vol?`, `set_final?`（默认 1）, `title_text?`, `ending_text?`, `crf?`, `fps?` | 按镜头顺序拼接（每镜裁到 `t1−t0`，短了冻帧 / 没音轨垫静音 / 不同分辨率缩放）+ 逐镜字幕（烧 ASS）+ 可选 BGM → `storyboard_p{id}.mp4` + `.srt`；登记成片版本（kind=edit，overwrite 原地覆盖） | 有镜没 done → `shots_not_ready`（列出缺哪几镜）；字幕字号 = 样式字号 × 宽/1080（480p → 26 号）；`bgm` 不传 = 沿用 `bgm_material_id`，`""`/`none` = 不加，`m:<素材id>` = 额外叠一条（分镜每镜自带 HappyWan BGM，通常不用再叠）；回写 `edit_file` / `subtitle_file` / `subtitle_json`；之后可 `qa_report(id)` 质检 |

## 常用枚举值

- `rewrite_copy.style`：`natural` `hook` `concise` `pro` `warm`
- `tts.tone`：`none`（不加语气指令）`natural` `lively` `calm` `warm`
- `gen_video.engine`：`runninghub` `happywan` `local_comfyui`
- `illustrate.provider`：`comfyui` `runninghub`
- 成片版本 `kind`：`avatar`（数字人原片）`edit`（自动剪辑/字幕版）`jianying`（外部导入）

## v0.29–v0.30.1 增补（表未逐行重写，以本节为准）

| 工具 | 关键参数 | 做什么 / 备注 |
|---|---|---|
| `add_material`（改） | 多 `channel?`（`scene`/`character`/`bgm`）、`voice_id?` | v0.29 通道化：图片默认 scene；character=角色四视图；bgm=BGM 音频 |
| `update_material`（新） | `id`, `material_id`, `channel?`, `voice_id?`, `name?` | 改通道 / 改名 / 角色绑定克隆音色（`voice_id` 来自 `list_voices`） |
| `set_storyboard_options`（改） | `id`, `use_ref_voice?`, `gen_bgm?`, `gen_sfx?`, `character_id?`, `bgm_material_id?`, **`voice_ref_src?`（v0.30.3：`sample` 默认 / `tts`）** | 分镜生成开关（projects.gen_settings）；`voice_ref_src=sample` = 音频1＝绑定音色的参考音频样本（音色参考，模型按提示词「」念台词，不用先配音）；`tts` = 按镜配音拼段音频；**开关变了会清空各段已存提示词**（返回 `cleared_prompts`） |
| `gen_script`（改） | `id`, `duration?`, `extra?`, **`audience?`**, **`persona?`**, **`selling_point?`** | v0.30 爆款口播提示词 v2：好台词 4 判据 / 6 型钩子 / `angle`·`hook_type`·`hook_line`；字数上限 **3.5 字/秒**；文案质检 error：`claim_not_in_source` `absolute_term` `hook_banned_opening` `hook_too_long` |
| `update_script`（改） | `id`, `shot_idx?`+`patch?`；或 `script_json?` | 同走 3.5 字/秒 + 文案质检（material_texts 来源校验）；改动该镜 → 含它的段提示词清空 |
| `clear_script_tts`（新） | `id`, `shot_idx?`（空=全部） | 清除按镜配音：清 `audio_file`/`audio_dur` + 删无引用 `downloads/sb_p{id}_s*.wav` |
| `estimate_cost`（改） | `id`, `engine?`, `resolution?` | v0.30 按**段**算：`segs[]`（seg_no / shot_idxs / dur / duration_opt / cost / state）+ `total_sec` / `total_cost` / `pending_cost` |
| `gen_shot_video`（改） | `id`, **`seg_no?`**, `shot_idx?`, `resolution?`, `force?`, `confirm?`, `dry_run?`, `prompt_extra?`, **`auto_tts?`（默认 1，仅 tts 模式）** | v0.30 按**生成任务（段）**提交（一段 = 1~N 个连续镜头 / ≤30 秒，duration = `duration_opt(段时长)`）；`shot_status` 完成后按段内偏移切回 `shot_p{id}_s{NN}.mp4`；**v0.30.1：提交时优先用已保存的 `segs.prompt`**；**v0.30.3：音频1 默认＝绑定音色的参考音频样本（`audio_mode=voice_ref`，HappyWan 音色参考：模型按提示词「」念台词，不用先配音、不自动 TTS）**；`voice_ref_src=tts` 才走 v0.30.2 的按镜配音自动补配（auto_tts=0 关）；返回 `audio_mode` / `voice_ref` |
| `shot_status`（改） | `id`, `shot_idx?` | v0.30 按段查：返回 `shots` + `segs[]` + `counts` + `seg_counts` + `all_done` |
| `seg_prompt`（新，v0.30.1） | `id`, `seg_no`, `mode`（`build`/`save`/`optimize`）, `prompt?`, `instruction?` | 查看/编辑/LLM 优化某段（生成任务）的 HappyWan 提示词：build 模板稿（template）/ save 手改稿（manual）/ optimize LLM 润色（llm，校验不过报错不改库）；写 `segs.prompt` + 段内各镜 `shots.prompt` |

- `get_project` 新增 `project.segs[]`：`seg_no / shot_idxs / t0 / t1 / dur / duration_opt / state / task_id / prompt / prompt_source / error / file_name / refs[]（场景 m:id + 角色）/ shots[]`；段状态由段内镜头派生，不落库，每次读项目按当前镜头对账。
- 拆段规则（v0.30.6）：**只在总时长 > `sb_seg_max_sec`（30 秒）时才拆**——≤30 秒整片 1 段；`sb_seg_max_shots` 默认 0（不限）、`sb_seg_group_by_scene` 默认 0（不按场景切）；>30 秒必须拆多段时按「相邻段共用参考素材最少」选切点（素材池去重）。提示词/参考图：按官方指南 `@图1..@图N` + `@音频1`，参考图按上传顺序直传 LoadImage 图01..图N（不拼参考板）。
