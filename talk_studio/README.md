# 口播工作台

- id: `talk_studio`
- activate: `/ext:talk_studio`
- entry: `run.py` → `run(*, progress, params, ctx)`
- auth.mode: `none`

## 取数浏览器（仅 `cdp_reuse`）

1. 管理页点「准备浏览器」→ `POST /agent/extensions/talk_studio/ensure-debug-chrome`
2. 在打开的独立 Chrome 窗口登录
3. 「开始取数」（作业侧也会自动 ensure）
4. `run()` 内用 `ctx["cdp_endpoint"]` → `connect_over_cdp`

CLI：`.\packaging\start_debug_chrome.ps1` 或 `python -m extensions.debug_chrome`

按 `extension_creator` SOP 补全 auth / sources / 抓取逻辑。


## 数字人视频（RunningHub AI 应用）

- 应用：`rh_app_id`（默认 2132020791385616385「MinimaxH3音乐数字人V3多图参考升级版」）
- 节点映射：人物图 → 306、场景图（settings.scene_file，留空用人物图本身）→ 343、音频 → 317、生成秒数 → 319（0 = 整段音频）、提示词 → 214、比例/像素 → 344
- 提交后 `video_task_id` 存 RunningHub taskId；`video_status` 轮询 `/openapi/v2/query`，完成后自动下载到 downloads/ 并回写 `video_file`
- 旧的本地 ComfyUI 链路已移除（`.bak_comfy` 文件仅作备份）


## v0.4.0 · 工作台打磨（对齐原视频 7 步流水线）

1. **获取文案（第 1 步）**
   - 粘贴抖音分享链接/分享文案 → `extract_copy`：解析短链 → iesdouyin 分享页 `_ROUTER_DATA` 取 `play_addr` → 下载视频 → ffmpeg 抽 16k mp3 → 百炼 `qwen3-asr-flash` 转写 → 写入 `source_text`（同时记 `source_url`）
   - 上传本地视频/音频（≤50MB）→ `extract_copy_file`：同一条 ffmpeg + ASR 链路
   - 或手工粘贴参考文案（老路径保留）
2. **文案改写**：新增 5 种改写风格 `natural/hook/concise/pro/warm`（默认值存 settings.rewrite_style）；改写提示词加了「不要分镜说明/emoji/markdown」约束
3. **下游失效**：`update_project` 修改 `copy_text` 且确有变化 → 自动清空 `audio_file/video_file/video_status/video_task_id`，避免成片与文案不一致
4. **预估**：项目视图新增 `copy_chars`、`est_duration`（4.2 字/秒）、`est_cost`（0.055 元/秒）；工作台 2/4/5 步显示「X 字 · 预计口播 N 秒 · 数字人约 ¥Y（约 N 分钟）」
5. **一键到配音**：工具栏按钮 → rewrite_copy(style) → gen_titles → tts 串行执行并逐步回显状态
6. UI：步骤 1 改名「获取文案」（链接输入+提取按钮 / 上传文件+从文件提取 / 原文案文本框 / 来源提示）；修复 `setDot` 类名重复前缀导致运行中/失败圆点不显示颜色的问题；`.row > input[type=text]` flex 排版修复


## v0.4.1 · 配音自然度（语气指令 + 段落停顿）

- 现状（问题）：CosyVoice v3.5-plus 默认语气偏平；`speech_rate=1.0`；整段一次合成，段间无停顿；未传 `instruction`
- 改动：
  - `cosyvoice_tts(..., instruction, pause_ms)`：透传 CosyVoice `instruction` 语气指令（≤128 字）；按空行切段逐段合成，段间插入 `pause_ms` 静音（默认 450ms），每段首尾静音自动裁掉
  - 注意：cosyvoice-v3.5-plus **不支持 SSML `<break>`**（会把标签念出来），所以停顿用 PCM 拼接实现
  - 语气预设 `_TTS_TONES`：natural（自然口语）/ lively（热情有活力）/ calm（沉稳可信）/ warm（亲切温柔）；写在 actions.tts
  - settings 新增 `tts_tone`（默认 natural）、`tts_pause_ms`（默认 450）；工作台第 4 步可选语气；tts 任务 result_json 记录 tone/instruction/speech_rate/pause_ms


## v0.4.2 · 文案语气标记（【笑】【停顿】… → TTS 演出）

- **实测结论**：CosyVoice v3.5-plus 不认 SSML/语气标签——`【笑】`→念成「笑」，`[laughter]`→念成「laughter」，`<break>` 也照念。所以标记不能直接传，必须在插件层解析
- 标记语法（中文全角【】）：
  - `【笑】` → 插入同音色合成的「哈哈哈。」（instruction: 自然大笑三声）
  - `【叹气】` → 插入「唉。」（长叹一口气）
  - `【停顿】` / `【停顿600】` → 静音（默认用 settings.tts_pause_ms，带数字则按毫秒）
  - `【轻声】…【/轻声】`、`【重音】…【/重音】`（同 `【强调】`）、`【快】…【/快】`、`【慢】…【/慢】` → 切段合成，段级 instruction / speech_rate 变化
- 实现：`services.parse_tts_script(text)` → `cosyvoice_tts` 逐段合成、裁首尾静音、PCM 拼接插静音
- 改写：`rewrite_copy(markers="1")` 时 system prompt 追加 `_MARKERS_RULE`，user 追加「务必使用 2～4 个标记」；`markers="0"` 时明确禁止任何【】标记；settings `rewrite_markers` 默认 "1"
- 统计/标题：`strip_markers()` 后算字数与时长；gen_titles 也先剥标记
- UI：第 2 步新增复选框「让文案带语气标记」；第 4 步加标记语法提示

## v0.5.0 · 第 6 步「成片剪辑」（自动字幕 + 标题样式 + 导入剪映）

- **自动字幕** `gen_subtitle(id, max_chars=14)`：`services.split_subtitle_lines` 把文案按句号/问号/感叹号切条（长句再按逗号切，默认每行 ≤14 字）→ `services.align_subtitles` 用 faster-whisper（small, CPU int8）逐词时间戳 + difflib 字符级对齐，得到每条字幕的 `start/end` → 写 `subs_p{id}_{ts}.srt`，同时把字幕条存进 `subtitle_json`
  - 没有配音/whisper 不可用时自动退回「按字数比例」估算
- **样式烧制** `apply_edit(id, ...样式)`：`services.build_ass` 生成 ASS（两个 Style：Sub/Title，`\pos(x%, y%)` 定位，颜色/描边/字号/字体可调）→ `services.burn_ass` 用 ffmpeg libass 滤镜烧进 `video_file` → 输出 `edit_p{id}_{ts}.mp4`（`edit_file`），原成片保留
  - 样式参数（存 `edit_style` JSON）：`font`（Microsoft YaHei / SimHei / DengXian / Noto Sans SC / KaiTi）、`sub_enabled/sub_size/sub_color/sub_outline_color/sub_outline_w/sub_x/sub_y`、`title_enabled/title_text/title_size/title_color/title_outline_color/title_outline_w/title_x/title_y`、`max_chars`
  - `title_text` 留空时取「标题和话题」第一条
  - 字体用 Windows 系统字体名（libass 走真名解析，中文正常）
- **导入剪映** `export_to_jianying(id)`：导出 `downloads/jianying_p{id}_{ts}/` 素材包（`01_视频.mp4`、`02_配音.wav`、`03_字幕.srt`、`04_标题.txt`、`05_文案.txt`）+ 生成一句剪映指令（含全部绝对路径），存 `jy_export` JSON
  - 插件不直接调 MCP：把指令复制到对话里，由 Agent 用 `@mcp:jianying` / `/jianying-create`（`create_and_submit_task` 或 `open_and_submit_task`）把素材建成剪映多轨草稿
- **下游失效**：改文案 → 清 `subtitle_file/subtitle_json/edit_file`；重新配音 → 同样清；重新提交视频 → 清 `edit_file`（字幕保留）
- **DB**：projects 新增 `subtitle_file / subtitle_json / edit_file / edit_style / jy_export`（`storage._migrate` 自动补列）
- **UI**：工作台新增第 6 步面板（自动生成字幕 / 字幕样式 / 标题样式 / 应用样式出成片 / 剪辑成片预览 / 导出到剪映 + 指令复制）
- **MCP 工具新增**：`talk_studio__gen_subtitle`、`talk_studio__apply_edit`、`talk_studio__export_to_jianying`

### v0.5.0 联调结论（剪映 MCP）

- 实测：`create_and_submit_task(kind=editor, attachments=[mp4+wav+srt])` → 剪映报「部分附件未能导入，任务未发送」（视频可导入，wav/srt 不能作附件）；改为**只传 mp4** 后成功：视频主轨 + 剪映自动识别字幕（4 句）+ 顶部标题文本，约 1 分钟完成，可用 `preview_video` 预览。
- 因此导出时 `01_视频.mp4` 优先用**原片**（不带烧录字幕），字幕交给剪映自动识别；已烧录版另存 `01b_视频_已烧录字幕.mp4`。


## v0.6.0 · 多项目工程 + 项目素材 + 多版成片 + AI-native

- **首页项目列表**：工作台首页改为项目卡片墙（`#home-view`），每个项目是独立工程；卡片带最终成片 `<video>` 预览、字数/素材数/成片数、进入编辑 / 删除；`#btn-new-project` 展开「新建项目」面板（名称 + 参考文案 + 多选上传素材）
- **项目详情**：原 6 步工作台收进 `#editor-view`，顶部加「← 项目列表」，项目下拉切换照旧
- **项目素材** `ext_talk_studio_materials`（project_id / kind image|video|audio|other / name / file_name(uploads) / size）：新建项目时可一起传，详情页新增「项目素材」面板（多选上传、缩略图/播放预览、删除）
- **成片版本** `ext_talk_studio_outputs`（project_id / kind avatar|edit|jianying|upload / label / file_name(downloads) / source / duration / width / height / is_final / meta_json）：
  - `video_status` 成功 → 自动登记「数字人原片」；`apply_edit` → 自动登记「字幕标题版」；`import_output` → 剪映/外部成片
  - 详情页新增「成片版本」面板：每个版本可预览、设为最终成品、删除；删除最终版自动回落到最新一版
  - 项目视图新增 `final_output / final_url / final_label`，`list_projects` 额外带 `materials_count / outputs_count / final_url` 供卡片预览
- **剪映成片回传**：`import_output(id, path)` 支持任意本地绝对路径 / downloads 文件名 / uploads 文件名，复制进 downloads 并登记为 `jianying` 版本（默认设最终成品）；详情页「成片版本」面板提供「按路径同步」「上传并同步」；`export_to_jianying` 的剪映指令追加「导出后把 mp4 路径发回，同步成片版本」
- **AI-native**：新增 MCP 工具 `list_materials / add_material / delete_material / list_outputs / set_final_output / delete_output / import_output / run_pipeline`（默认 rewrite→titles→tts，不提交付费视频任务）；`create_project` 增加 `materials` 参数；`get_project` 返回 materials/outputs/final_url。全部界面操作都有对话等价工具（见 `skills/page_assist/SKILL.md`）
- 删除项目会一并清理素材、成片版本记录

## v0.6.1 · 长音频分段出片（RunningHub OOM 修复）+ 标题/字幕自适应

- **问题**：整段音频（84.5 秒）一次提交 RunningHub 数字人应用 → 失败 `torch.OutOfMemoryError @ SamplerCustomAdvanced`（失败不扣费）
- **修复**：`gen_video` 按 `settings.video_chunk_sec`（默认 15 秒，5~30）把音频切成多段，逐段用节点 318（从第几秒开始）+ 319（生成秒数）提交；项目新增 `video_chunks` 列存各段 taskId/offset/dur
- `video_status` 轮询全部分段 → 成功即下载到 `downloads/_chunks/p{id}/` → 全部完成后 `services.concat_videos`（ffmpeg concat demuxer，copy 失败回退重编码）拼成 `video_p{id}_{ts}.mp4` 并登记「数字人原片」成片版本；失败会带 exception_type/node_name
- 实测：84.5 秒 6 段并行提交，约 9 分钟全部完成并拼接成功（768×1376，85.4 秒）
- **样式自适应**：`build_ass` 标题过长自动缩字号并优先在标点处折成两行；字幕按最长一条自动收字号，避免出画
- 成片版本登记补齐 duration/width/height；`apply_edit` / `export_to_jianying` 返回完整 project（含 outputs）

## v0.6.2 · 分段接缝：切点落在停顿 + 音轨零漂移

- **问题**：分段拼接后段与段之间有「停顿丢失 / 上一句刚完下一句立刻蹦出」的观感。实测根因有两个：
  1. 直接 `concat -c copy` 拼接各段 mp4：每段 AAC 编码延迟 + 视频比请求时长多约 0.06s 尾巴 → 每过一个接缝音轨滞后约 0.1s，到第 5 段已漂 0.5s（画面口型与声音错位）
  2. 固定 15 秒切点常落在句子中间（如 30s、60s），下一段从形象底图重新起态 → 接缝处画面/口型跳变
- **修复**
  - `services.plan_chunks(audio, chunk_sec)`：按 20ms RMS 包络找 ≥0.22s 静音段，切点取静音段中点（最接近 k×chunk_sec 且在 6~20s 内），保证每段在停顿处起止
  - `services.assemble_chunks(chunks, durs, audio, out)`：每段重编码裁到精确 dur（去尾巴）→ 拼纯视频轨 → 用**原始连续配音**做音轨（AAC 160k）→ 成片时长与配音完全一致，句间停顿原样保留、零漂移
  - `gen_video` 改用 plan_chunks；`video_status` 汇总时用 assemble_chunks（缺参数时回退 concat_videos）
- 实测（项目 #7 已有 6 段素材重拼，无新增费用）：85.63s → 84.488s，与配音逐采样对齐，接缝前后帧无跳变


## v0.7.0 · 内置时间轴引擎 + 可选配音引擎 + 可选配图

- **自动剪辑 `auto_edit`**（本地 ffmpeg，不依赖剪映 Agent）：
  - 死气口收紧：按 20ms RMS 找静音段，超过 `auto_edit_pause_target`（默认 0.32s）的停顿裁到该值（`auto_edit_tighten=1` 开）
  - 字幕：文案分句 → faster-whisper 逐词对齐 → 按裁剪点重映射时间轴
  - 配图：项目素材里的图片按「句子边界」自动落点（`shots` 参数可显式指定 file/start/end 在原时间轴上的位置，`space=orig|final`），全屏空镜 + 0.4s 叠化（`auto_edit_fade`）
  - 标题：取 `title_text` 第一行（或参数 title_text），自动折行，华文行楷金色；收尾大字 `ending_text`（默认从片尾前 1.15s 起）
  - BGM：`auto_edit_bgm_mode=guzheng` 时程序合成古筝拨弦垫乐（Karplus-Strong，D 宫五声），`volume` 默认 0.12 并淡入淡出；也可传 `bgm` 文件名/路径
  - 输出 30fps / CRF 20（`auto_edit_fps`/`auto_edit_crf`），成片登记 `kind=edit`「自动剪辑版」
  - 时间轴以**成片视频自身的音轨**为准（配音重做过而视频未重生成时也不会错位）
- **质检 `qa_report`**：长停顿(≥0.45s)列表、EBU R128 响度、字幕回读 CER（whisper vs 字幕文本）、每 2 秒抽帧拼图；写入 `projects.qa_json`
- **可选配音引擎**：`tts_model` 设为 `qwen-audio-3.1-tts-plus` / `qwen-audio-3.1-tts-flash` 时，`enroll_voice` 走 Qwen 声音复刻（`bl speech voice clone`）、`tts` 走 `bl speech synthesize`（捆绑百炼 CLI，按量付费 Key）；cosyvoice 继续走 SDK
- **可选配图 `illustrate`**：`illustrate_provider = none | comfyui | runninghub`；不传 prompts 时用 DeepSeek 按文案出提示词（要求画面无可辨文字）；comfyui 走本地 127.0.0.1:8188 MOSS 工作流，runninghub 需要 `rh_t2i_app_id`（+ `rh_t2i_prompt_node`，默认 214）
- **设置新增**：`illustrate_provider / illustrate_count / rh_t2i_app_id / rh_t2i_prompt_node / auto_edit_fps / auto_edit_crf / auto_edit_fade / auto_edit_tighten / auto_edit_pause_target / auto_edit_bgm_mode / auto_edit_bgm_vol`
- **MCP 新工具**：`illustrate / auto_edit / qa_report`；`enroll_voice` 增加 `model` 参数
- **UI**：设置页新增 配图来源 / RH 文生图应用 ID / 自动剪辑 BGM，配音模型输入框带候选（cosyvoice v3.5 plus/flash、qwen-audio-3.1-tts plus/flash）；第 6 步新增「自动剪辑」面板（收尾大字、停顿收紧 ms、一键出成片）


## v0.8.0 · 数字人视频引擎可选：本地 ComfyUI（MiniMax H3 Tela R2V，0 费用）

- **引擎可选**：设置 `video_engine = runninghub | local_comfyui`（`gen_video(..., engine=...)` 可按次覆盖）。
  - `runninghub`：原有付费云应用（约 0.055 元/秒，每 15 秒段约 8 分钟）。
  - `local_comfyui`：本机 ComfyUI `minimax_h3_tela_R2V` 图（参考图 + 参考音轨 → 口播视频，**0 费用**，约 13 分钟 / 10 秒段，串行排队）。
- **本地引擎流程**（`local_dh.py`）：
  1. 人物照按 `local_dh_crop_x`（默认 0.5，脸偏左就调小，本机人物照用 0.2）裁成 768×1365 的 9:16 竖图；
  2. 用 `services.plan_chunks` 在停顿处把配音切成 ≤ `local_dh_chunk_sec`（默认 10s，上限 11s，下限 6s）的片段；
  3. 每段：切 wav → 上传 ComfyUI input → 生成六段式 Ref2VA 提示词（`<Subject 1>` 人物 / `<Picture 1>` 构图锚点 / `<Audio 1>` 音轨，`detailed_description` 按字幕时间轴逐句写 `<d>[Chinese] …</d>`）→ 提交 API 图（去掉了原工作流的「参考视频」与 aspect 节点，直接用 `9:16 (Portrait Widescreen)`）；
  4. `video_status` 轮询 ComfyUI `/history`，逐段 `/view` 下载，全部完成后用 `services.assemble_chunks` 按精确时长裁切 + 原连续配音做音轨拼接（消除 17 帧栅格取整带来的 0.1~0.6s 尾巴，口型不漂移）；
  5. 成片登记为 `avatar` 版本（label「数字人原片（本地 ComfyUI）」，source=local_comfyui）。
- **设置新增**：`video_engine / comfyui_url / local_dh_chunk_sec / local_dh_crop_x / local_dh_vram / local_dh_seed`
- **UI**：设置页新增「数字人视频引擎」「本地 ComfyUI 地址」「人物照横向裁切中心」；视频生成状态文案改为引擎无关。
- 注意：本地引擎要求 ComfyUI 在跑（默认 127.0.0.1:8188）；ComfyUI 不在会直接报错提示。每段 17 帧栅格会让实际帧数 ≥ 请求时长，由拼接阶段裁齐。

## v0.9.0 · 文案去 AI 味（humanizer-zh）

- 来源：`explainer-video-studio/references/humanizer-zh.md`（31 条 AI 味模式 + 口播场景补充），提示词收敛在 `actions._HUMANIZE_SYSTEM`
- 铁律：不新增事实/数字/引文；保留否定、范围、条件、归因与限定词（可能/据称/传说…）；不改观点不做摘要；原文已有【笑】【停顿】【轻声】等语气标记原样保留；保留分段；只输出正文
- 重点改法：短句连发（连续 5 句以上 ≤10 字判断句）合并成 8–35 字自然长句、设问自答 ≤4–5 处、删起跑式铺垫/假对比/套话收尾/AI 高频空泛词/句尾拔高、中文「的」层叠与「进行+动词」等；长度 ±10%
- 新增 action `humanize_copy(id)`：润色当前 `copy_text`（空则用 `source_text`）→ 写回 `copy_text`，任务记录 step=`humanize`；模型仍为 DeepSeek `deepseek-flash`（temperature 0.7）
- `run_pipeline` 默认 steps 改为 `rewrite,humanize,titles,tts`，也支持单跑 `steps="humanize"`
- UI：「AI 改写」旁新增「去 AI 味」按钮；「一键到配音」在改写后自动去 AI 味
- MCP 工具新增 `talk_studio__humanize_copy`（共 39 个）

## v0.10.0 · 配音模型下拉补齐（百炼 TTS）+ 自动剪辑 BGM 改为项目素材上传

- **配音模型**：设置页「配音模型」从 `input + datalist`（下拉会被当前值过滤，只看到 cosyvoice-v3.5-plus）改为真正的 `<select>`，列出百炼 TTS 模型目录 `services.TTS_MODEL_OPTIONS`：
  `cosyvoice-v3.5-plus / cosyvoice-v3.5-flash / cosyvoice-v3-plus / cosyvoice-v3-flash / cosyvoice-v2 / qwen-audio-3.1-tts-plus / qwen-audio-3.1-tts-flash / qwen-audio-3.0-tts-plus / qwen-audio-3.0-tts-flash`
  - 素材库「创建音色」新增「克隆用的配音模型」下拉（`voice-model`），`enroll_voice(model=…)`；音色与模型绑定，换模型要重新克隆
  - 配音下拉选项显示 `名称 · 模型`，方便区分 cosyvoice 与 qwen-audio 音色
- **自动剪辑 BGM**：剪映音乐库没有对外接口/MCP（剪映 MCP 只有建工程/提交任务/导出等），无法同步 → **移除内置古筝（合成）选项**，改为**项目内上传 BGM**：
  - `auto_edit(bgm=...)`：传项目素材里的音频素材 id（`m:12` 或 `12`，也兼容文件名/绝对路径）；空或 `none` = 不加 BGM；原来 `guzheng` 分支已删除
  - projects 新增列 `bgm_material_id`（`_migrate` 自动补），记住上次选用的 BGM 素材
  - UI 第 6 步「自动剪辑」面板新增 BGM 下拉（只列项目素材的音频）+ 「上传 BGM 到项目」文件选择（走 uploads → `add_material(kind=audio)` 并自动选中）
  - 设置页删除「自动剪辑 BGM」选项（`auto_edit_bgm_mode` 旧值不再参与）

## v0.11.0 · 移除默认镜头提示词，改为 LLM 按项目信息动态生成

- **设置页**：删除「默认镜头提示词」(`video_prompt`) 输入项及保存；`DEFAULT_SETTINGS.video_prompt` 置空，不再预置那段固定文案
- **动态生成**：`actions._generate_video_prompt(row, av, settings, scene_file)` 用内置 DeepSeek 按项目信息（标题、口播文案前 400 字、形象名/备注、是否有场景图、画面比例）生成镜头提示词
  - 系统提示词 `_VIDEO_PROMPT_SYSTEM` 固化硬约束：只输出正文 / 90–160 字 / 必须写「主角是图片1的人物」、有场景图写「背景保持图片2的场景」否则写「图片1人物自带的环境」/ 必含景别、正对镜头、口型与音频同步、表情自然、镜头固定 / 可按主题微调语气但不编造事实 / 不写字幕 BGM 转场
  - LLM 失败或不可用时退回 `_VIDEO_PROMPT_FALLBACK` 兜底句
- **生成视频 `gen_video`**：`prompt` 显式传入 > 形象自带 `prompt` > **LLM 动态生成**（原来第三级读 settings.video_prompt 已删除）
- **新 MCP 工具** `talk_studio__gen_video_prompt(id)`：只生成并返回提示词，不提交视频、不扣费
- **UI**：第 5 步「镜头提示词」新增「AI 生成镜头提示词」按钮；点「生成视频」时若输入框为空，先用 LLM 生成并填进输入框（留档可见），再提交

## v0.12.0 · 音色试听修复（素材库「我的音色」预览不响）

- 根因：种子音色的 `ref_audio = 音色.mp3` 在 uploads 里已不存在（被清掉），`list_voices` 仍返回 `ref_audio_url` → `<audio>` 404 无法播放
- 修复：
  - `list_voices` 只在本地参考音频文件真实存在时才返回 `ref_audio_url`
  - 新增 action `voice_preview(id)`：① 本地参考音频在 → 直接返回 URL；② 不在 → 调百炼 `bl speech voice preview --id <voice_id>` 取回参考音频，存 uploads 并回填 `ref_audio`（不扣费）；③ 仍失败 → 用该音色合成一句「你好，这是我的声音试听。谢谢。」（走一次 TTS）
  - `services.download_voice_ref(voice_id, out_path)`：调用 voice preview 并落盘（兼容只返回 resource_link 的情况）
  - 素材库音色卡片常驻 `<audio>` + 「试听」按钮（按需取音频，不自动请求）
  - MCP 工具新增 `talk_studio__voice_preview`

## v0.12.1 · 不再把项目名当顶部标题烧进画面

- 根因：`apply_edit` / `auto_edit` 取顶部标题时，若「标题和话题」为空会回落到 `row.title`（项目名，常是人名/备注，如「贺韬」），于是每条成片头顶都烧出这个名字
- 修复：顶部标题只取「标题和话题」第一条或显式传入的 `title_text`，都没有就不烧标题（不再回落项目名）

## v0.13.0 · 成片另存到指定路径 + 打开成片目录

- 新增 action `export_output(id, output_id, dest, filename)`：把成片另存到指定文件夹/完整文件路径（不存在自动创建），默认用上次导出目录 / 桌面；文件名默认 `项目名_版本名_时间戳.mp4`；成功后记住 `export_dir` 设置
- 新增 action `open_output_dir(id, output_id, path)`：资源管理器打开成片所在目录并选中该文件（`explorer /select,`）
- 设置新增 `export_dir`（允许保存）
- UI：第 6 步「成片版本」面板新增「另存到文件夹」输入框 + 「另存最终成品」「打开成片目录」按钮；每个成片版本卡片增加「另存为」「打开目录」按钮
- MCP 工具新增 `talk_studio__export_output`、`talk_studio__open_output_dir`（共 43 个）

## v0.13.1 · 系统「选择文件夹」对话框

- 新增 action `pick_folder(title, initial)`：在 sidecar 里起一个子进程跑 tkinter `filedialog.askdirectory`（win32 原生目录框，`-topmost` 置前，无黑色控制台），返回选中路径；取消返回 `cancelled=true`
- UI：第 6 步「成片版本」面板「另存到文件夹」旁新增「选择文件夹…」按钮，选完自动填进输入框，再点「另存最终成品」即可
- MCP 工具新增 `talk_studio__pick_folder`（共 44 个）


## v0.14.0 · 本地 ComfyUI 显存优化（防爆显存）

- 背景：插件跑本地 `minimax_h3` 经常爆显存，人工在 ComfyUI 里跑同一个工作流不会。对比人工工作流 `minimax_h3_tela_R2V.json` 与插件 API 图 + ComfyUI 日志（`[Mie-Tela] render_settings … budget=…` / `dit_load budget_mib=…`），找到 4 个差异：
  1. 人工工作流 `MieTelaRuntimeSettings.vram_budget = auto`（Tela 自适应显卡，本机 24G 卡 243 帧时 `budget_mib≈20743`）；插件写死 `16gb`（`budget_mib=15422`，被逼流式 + 每跑都有 `heap_parks` 告警）
  2. 人工工作流末尾挂 `LayerUtility: PurgeVRAM V2 (true,true)`，每跑完一次就卸模型、清显存缓存；插件 API 图里没有这一步
  3. 插件一次把 N 段全部塞进 ComfyUI 队列，段与段之间不释放显存、不检查队列/显存
  4. 插件没有任何「显存不足」识别与恢复——OOM 一次就整单失败
- 改造（对齐「人手动跑」的行为）：
  - **显存预算默认 auto**：`DEFAULT_SETTINGS.local_dh_vram = "auto"`；旧库里由旧版默认写死的 `16gb` 自动迁移成 `auto`（`local_dh_vram_migrated` 标记只迁一次，之后用户手动选的 16gb 不会再被改）
  - **串行派发**：`_gen_video_local` 只提交第 1 段，后续段 `state=pending`，由 `video_status`（`_video_status_local`）在前一段完成后依次提交；同一时刻队列里只有 1 段
  - **段间清显存**：每段下载完立刻 `POST /free {unload_models:true, free_memory:true}` —— ComfyUI 在下一段开跑前 unload + gc + soft_empty_cache，等价于人工工作流末尾的 PurgeVRAM V2
  - **显存预检**：提交下一段前看 `/system_stats`：可用显存 < 总显存 55% → 先 `/free`；`/queue` 里还有别人的任务（queue_running / queue_pending）→ 不排队，等它跑完再提交
  - **OOM 自动降档重试**：`/history` 报错命中 `local_dh.is_oom_error`（CUDA out of memory / Insufficient free GPU memory / Tela worker exited …）→ 该段自动降一档预算重试（`auto → 16gb → 12gb → 8gb → 6gb`，最多 2 次，`_LOCAL_OOM_RETRIES`）；仍是 OOM 才判失败，并给出可操作提示（调小分片秒数 / 关其它占显存程序 / 手动降预算）
  - **设置 / UI**：设置页新增「本地 ComfyUI 显存预算」（auto / 24gb / 16gb / 12gb / 8gb / 6gb）与「本地分片秒数」（6~11）；`save_settings` 支持 `local_dh_vram / local_dh_chunk_sec`
  - `local_dh.py` 新增 `comfy_free(url)` / `is_oom_error(text)` / `next_budget(current)`；`_video_finish` 抽出拼接收尾逻辑，两条引擎共用
- 兼容：旧格式 `video_chunks`（只有 task_id/offset/dur）仍可被 `video_status` 处理；已下载的分段文件直接判完成


## v0.15.0 · 重新生成的产物一律覆盖 + 语速/语气不再被重置

- 问题：① 配音每次生成都另存 `audio_p{id}_{ts}.wav`，越积越多（实测 16 份 48MB）；② 同名音色/形象重复创建会堆出重复记录；③ 点「生成配音」后语速/语气被 `renderProject()` 重置回设置默认值
- **固定文件名覆盖**（「成片版本」类除外）：
  - 配音 `audio_p{pid}.wav`（先写 `.tmp.wav` 再 `os.replace`，失败不破坏上一版；成功后删掉上一版文件及旧时间戳遗留）
  - 字幕 `subs_p{pid}.srt`、剪辑成片 `edit_p{pid}.mp4`、自动剪辑 `auto_p{pid}.mp4`、质检抽帧 `qa_p{pid}.jpg`、剪映导入包目录 `jianying_p{pid}/`、试听 `voice_preview_{vid}.wav` / `voice_ref_{vid}.wav`、配图 `配图_p{pid}_{i:02d}.png`
  - 本地 ComfyUI 中间产物：`_dh/p{pid}/seg{idx}.wav`、`avatar_9x16.jpg`、`_runtime/p{pid}/src.mp4|src.mp3` 等固定名，每次重新生成前先清空 `_dh/p{pid}` 与 `_chunks/p{pid}`
  - 数字人原片 `video_p{pid}_{ts}.mp4` 保持每次新增一个「成片版本」（按约定不覆盖）
  - 覆盖不新增版本：`_register_output(..., overwrite=True)` 对 `kind=edit` 同 label 的旧版本记录原地更新（剪辑成片 / 自动剪辑版各一条），不再出现多条指向同一文件的重复版本
  - `services.assemble_chunks` 拼完即删 `video_*_asm` 中间目录
- **同名音色 / 形象覆盖**：`enroll_voice` 同名（trim 后）→ 更新原记录的 voice_id/model/ref_audio/ref_text（返回 `overwritten: true`，提示「已覆盖更新」）；`add_avatar` 同名同理
- **语速/语气持久化**：projects 新增列 `tts_rate` / `tts_tone`，`tts` 成功后写回；`tts` 未显式传参时按 项目值 > 全局设置 兜底；UI `renderProject()` 改为回显 `p.tts_rate / p.tts_tone`（之前写死读 settings 默认 → 每次生成完就被重置）；同时回显 `p.voice_id` 到音色下拉
- **缓存击穿**：`renderOutputs` / 项目卡片视频 URL 统一加 `bust(url)` 时间戳参数（固定文件名下防止浏览器播放旧缓存）
- **一次性清理**（`legacy_files_swept` 标记，只跑一次）：删掉 downloads 里旧时间戳命名且没有被任何项目 / 成片版本引用的文件（`audio|subs|edit|auto|qa_p{n}_{ts}.ext`）与 `video_*_asm` / `jianying_p{n}_{ts}` 目录；被引用的文件和全部 `video_p*` 原片一律保留
- UI 刷新：配音进度/状态逻辑不变；`app.js` 增加 `bust()` 辅助函数

## v0.16.0 · Qwen-Audio-TTS 改为「整段一次合成」（配音不自然的根因）

- 排查结论：**不是流式传输**。`services.qwen_tts` 调 `bl speech synthesize` 从未传 `--stream`，走的是非流式 REST（POST 返回音频 URL 再下载）。
- 真正原因（对 283 字文案实测）：
  1. **拆段过碎**：按空行 + 每个【】标记把文案切成 10 段（5~82 字不等，其中一段以「。」开头），每段单独一次 API 调用 → 每小段都从零开始起调，句尾降调被截断，段间没有上下文连贯
  2. **机械静音**：每段 `_trim_silence` 裁首尾（只留 60ms）+ 段间硬插 450ms 全零静音 → 停顿长度高度一致（实测 21 处 ≈0.55~0.60s），呼吸/尾音被剪
  3. **语气指令没传**：`qwen_tts` 从未把 `instruction` 拼进 `--instruction`，「自然口语 / 热情有活力 / 沉稳可信 / 亲切温柔」对 qwen 音色完全无效
  4. 【重音】段还把语速乘 0.95 → 段内局部变速更突兀
- 结果：拆段版 70.6s（4.05 字/秒，偏赶）；整段一次调用 79.5s（3.57 字/秒，与 720 字长文实测 3.59 一致）→ 节奏被压快了约 13%
- 改造（`services.qwen_tts`）：
  - `qwen_plain_text()`：剥掉【笑】【叹气】【停顿】【轻声】【重音】【快】【慢】等标记（Qwen 不支持这些标记，实测 SSML `<break>` 也会被念成 "break time 800ms"），段落直接连成一段，只留正文与标点
  - **整段一次调用**；只有超过 `_QWEN_CHUNK_CHARS=800` 字（实测 720 字单次正常）才按句末标点切成最少的大段，多段时才裁接缝静音 + 200ms 间隔
  - `--instruction` 真正透传（语气下拉生效）、`--rate` 照传（0.5~2.0）
  - 单段不再裁静音、不再插数字静音，保留模型自己的停顿与呼吸
- UI：第 4 步提示语按音色模型切换：Qwen 音色提示「整段一次合成；【】标记只对 CosyVoice 生效，语气用下拉控制」，CosyVoice 音色保持原文案
- CosyVoice 路径（按标记逐段合成）保持不变

## v0.17.0 · 第 4 步配音新增「模型」下拉（同家族可切换型号对比）

- UI：第 4 步「配音」新增 **模型** 下拉（`#tts-model-select`，在音色后面）：
  - 按当前音色的**家族**列出可切换的模型：Qwen 音色列出 `qwen-audio-3.1-tts-plus / 3.1-tts-flash / 3.0-tts-plus / 3.0-tts-flash`；CosyVoice 音色列出 cosyvoice 系列
  - 默认回显：项目上次配音用的 `tts_model` → 音色自己的模型；换音色后同家族内保留当前选择
  - 提示语 `updateTtsHint()` 也改为按所选模型（而不是音色）判断 Qwen / CosyVoice
  - 「生成配音」「一键到配音」都会把所选模型传给后端
- 后端：
  - `services.tts_model_family()` / `services.tts_models_for()`：模型家族（qwen / cosyvoice）判定与可选模型列表
  - `actions.tts(..., model="")`：显式 model > 项目上次 `tts_model` > 音色自己的 model；**跨家族直接报错**（提示到素材库重新复刻音色）
  - `actions.run_pipeline(..., model="")` 透传给 tts
  - projects 表新增列 `tts_model`（`schema.sql` + `storage._migrate`），配音成功后写回，`get_project` 自动带出
  - 任务记录 message/result_json 带 `model`
- config.json：`talk_studio__tts` / `talk_studio__run_pipeline` 的 params 增加 `model`
- 实测：同一 qwen 克隆音色（qwen-audio-3.1-tts-flash 复刻）可被 3.1-plus / 3.1-flash / 3.0-plus / 3.0-flash 全部正常调用

## v0.18.0 · LLM 功能点加「补充要求」输入框 + 「问 AI」转发 Composer

- **补充要求输入框**（LLM 会照做）：
  - 第 2 步 `#rewrite-extra`：AI 改写 / 去 AI 味共用，透传 `extra` 给 `rewrite_copy` / `humanize_copy`
  - 第 3 步 `#titles-extra`：透传 `extra` 给 `gen_titles`
  - 第 5 步 `#video-prompt-extra`（镜头提示词 details 内）：透传 `extra` 给 `gen_video_prompt` / `gen_video(prompt_extra)`；并写入 projects 新列 `video_prompt_extra`（`update_project` 可存），下次打开还在、留空自动生成时也带上
  - 「一键到配音」也会带上 `rewrite-extra` / `titles-extra`
- **「问 AI」按钮**：每个 LLM 功能点（文案改写、标题话题、镜头提示词）各一个，点击用宿主桥
  `postMessage({ type: "extension:ask-ai", plugin: "talk_studio", text, wraps: [{ label, body }] })` 把「功能点上下文 + 用户要求」送进对话输入框（宿主补 `/ext:talk_studio` 并画芯片）；
  用户回车发送后主脑按上下文直接调工具介入（`wraps.label` ≤40 字：`文案改写 · #11 贺杰1` / `标题话题 · …` / `镜头提示词 · …`）
- **工具栏新增「↻ 刷新项目」**（`#btn-reload-project`）：在对话里让 AI 改过项目后，一键重新读取最新内容
- 后端：`rewrite_copy / humanize_copy / gen_titles / gen_video_prompt` 增加 `extra` 参数；`gen_video` 增加 `prompt_extra`；`_generate_video_prompt` 把补充要求附进 LLM 提示（系统提示新增第 7 条：补充要求逐条落实、冲突时以硬性要求为准）
- config.json：对应工具 params 补 `extra` / `prompt_extra` / `video_prompt_extra`
- SKILL.md（page_assist）：补「问 AI 上下文芯片」处理流程与 `extra` 参数说明

## v0.19.0 · 自动剪辑 BGM 不生效修复（选完文件没点「上传 BGM」→ 现在选完自动上传）

- 现象：用户「上传了 BGM」后点「自动剪辑，一键出成片」，成片没有 BGM。
- 根因（查 sidecar 访问日志）：23:45~23:53 只有 `/mcp-tools/execute` 没有 `/uploads` 请求，uploads 目录也没有新文件、projects 11 没有 audio 素材 → **文件只是选进了 `<input id=auto-bgm-file>`，并没有点「上传 BGM」按钮**；`#auto-bgm-select` 还是「不加 BGM」，auto_edit 收到的 `bgm=""`，timeline 里 `"bgm": ""`。
  （BGM 混音链路本身没问题：单测 `timeline.render_timeline(bgm=…)` 立体声 mp3 + 单声道视频，ffmpeg 成功，频谱 440Hz 出现）
- 修复：
  - `#auto-bgm-file` 的 `change` 事件 → 自动 `uploadBgmAndSelect()`：上传 → `add_material(kind=audio)` → `openProject` → 下拉自动选中新素材 → `update_project(bgm_material_id=…)` 写回项目；选完文件不用再点按钮（「上传 BGM」按钮保留为手动重传）
  - `#auto-bgm-select` 的 `change` → 立即 `update_project(bgm_material_id=…)`（空 = 不加 BGM），换项目/刷新页面后仍记得选择
  - `btn-auto-edit`：若文件框里还有未上传的文件 → 先 `uploadBgmAndSelect` 再出片；完成后状态/toast 明确写出「已混入 BGM：xxx（音量 N%）」或「未加 BGM（下拉选的是「不加 BGM」）」
  - 后端 `auto_edit`：`bgm` 默认值改为 `None`（区分「没传」与「传空」）——不传 bgm（AI/脚本调用）→ 沿用项目保存的 `bgm_material_id`；显式传 `""`/`none`/`off` → 不加；返回 summary 与任务记录带 BGM 文件名/音量
  - `update_project` 允许字段新增 `bgm_material_id`（config.json params 同步）
  - index.html：BGM 区块文案改为「选完文件就自动上传并选为 BGM」，加提示「选好文件 → 自动上传 → 下拉自动选中 → 再点一键出片」
- SKILL.md：`auto_edit` 的 bgm 语义更新（不传 = 用项目保存的 BGM 选择；"" = 不加）

## v0.20.0 · Remotion 精剪上线；剪映只留「导入包」手动剪辑（不再让 AI 代剪）

- **剪映链路收口**（实测剪映 MCP 的 AI 剪辑不可用 → 移除）：
  - `export_to_jianying`：只导出素材包到 `downloads/jianying_p{id}/`（01_视频.mp4 / 02_配音.wav / 03_字幕.srt / 04_标题.txt / 05_文案.txt + 手动导入说明 `guide`）；**不再生成「剪映指令」prompt**，不引导 Agent 用剪映 MCP 建工程；旧 `jy_export.prompt` 自动清掉
  - UI 第 6 步：删掉「剪映指令」textarea 和「复制剪映指令」按钮 → 换成「打开导入包文件夹」（`open_output_dir(path=…/jianying_p{id})`，`open_output_dir` 现在也接受目录）
  - 成片版本区：「剪映导出后同步回项目」改称「外部成片同步回项目」（自己用剪映手动导出 / 其它软件剪的 mp4），`import_output` 的 label 用「剪映成片（手动）」
- **Remotion 精剪（第 6 步新引擎，替代/升级 ffmpeg 时间轴）**：
  - 插件目录 `remotion/`：Remotion 4.0.550 + React 19 + TS 独立小工程（`src/index.ts` → `Root.tsx` → `Main.tsx`）
  - 成片效果：逐句字幕 spring 弹入（缩放+上滑+淡出）+ 黄色强调底线；顶部标题开场滑入 4.2s 后淡出；收尾大字居中 overshoot 放大定格；配图空镜按句子边界叠化盖在主视频上；BGM 循环 + 淡入 1.2s / 淡出 2.4s；底部进度条；首 8 帧淡入 / 尾 10 帧淡出
  - 新模块 `remotion_edit.py`：`ensure_runtime()`（缺 node_modules 自动 npm install）、`render(...)`（input.mp4 / shot_XX / bgm 拷进 `<plugin_data>/_runtime/p{id}/remotion/public/`，props 写 `props.json`，调 `node node_modules/@remotion/cli/remotion-cli.js render src/index.ts Main <out> --props=… --public-dir=… --codec=h264 --crf --pixel-format=yuv420p --browser-executable=<本机 Edge/Chrome>`；不额外下载 Chrome Headless Shell）
  - 新动作 `talk_studio__remotion_edit`：字幕优先用项目 `subtitle_json`（没有就现场对齐生成并写 SRT）；字体/字号/颜色/描边/Y 位置照「字幕样式 / 标题样式」控件（与 `_edit_style` 同源）；收尾大字起点 = max(片长-1.15s, 末句 start+0.3)；配图按 `timeline.auto_plan_shots` 句子边界分配；BGM 语义同 `auto_edit`（省略 = 沿用 `bgm_material_id`，""/"none" = 不加，`m:<id>` / 文件名 / 绝对路径 = 指定）；产物 `downloads/remotion_p{id}.mp4`，登记成片版本「Remotion 精剪版」（source=remotion，覆盖式更新，默认设最终成品），`timeline_json` 记 `engine: remotion` 的计划
  - UI：第 6 步新增「Remotion 精剪（推荐）」折叠块（`btn-remotion-edit` / `status-remotion-edit`）；BGM 区独立成块（自动剪辑 / Remotion 精剪共用）；「应用样式」按钮改名「应用样式，生成静态字幕版」；自动剪辑折叠块默认收起
  - 性能（本机 RTX 3090 / 8 核实测）：53.4s 768×1376 成片（1601 帧，并发 4）约 4 分钟；300 帧基准 c4=77s < c6=86s < c8=127s（并发不是越高越好）；`--hardware-acceleration=if-possible --gl=angle --image-format=jpeg` 反而更慢（90s），保持默认 CPU 编码
  - 修 bug：字幕强调底线取错对象（`s.accent` 应为 `props.accent`）→ accent 改为显式传参给 Caption，`tsc --noEmit` 通过
- config.json：新增 `talk_studio__remotion_edit`；`export_to_jianying` / `list_outputs` / 顶层 description 更新
- 任务记录 STEP_LABEL 补 auto_edit / remotion / apply_edit / jianying / import_output / qa

## v0.20.1 · 卡片底部控件自适应修复（「删除」按钮被卡片裁掉）

- 现象：页面宽度变化时，「成片版本」卡片底部的「删除」按钮看不到（截图：4 个按钮一行，「删除」被卡片右边缘切掉）。
- 根因：`.out-item__actions` 是不换行的 flex 行，4 个 `.btn`（`white-space: nowrap` + `flex: 1 1 auto`，min-width=auto）最小总宽 278px；卡片在 `out-list: minmax(220px, 1fr)` 下内容宽只有 199~249px → 行溢出 29~79px，被 `.out-item { overflow: hidden }` 裁掉（实测 scrollWidth 278 > clientWidth 249@1500 / 199@980）。
- 修复（styles.css）：
  - `.out-item__actions` 加 `flex-wrap: wrap`；`.btn` 加 `min-width: 0; padding: 4px 8px`
  - `.out-item__actions .btn--primary { flex: 1 1 100% }`：「设为最终成品」独占一行，其余「另存为 / 打开目录 / 删除」在下一行等分卡片宽度（已是最终成品的卡片没有主按钮 → 三个按钮一行等分）
  - `.proj-card__actions` 加 `flex-wrap: wrap` + `.btn { min-width: 0 }`；`.card__actions`（音色/形象卡片）加 `flex-wrap: wrap` 兜底
- 验证（Playwright，项目 #11，1500/1180/980/820/700/600/480 七档宽度）：所有卡片子元素越界数 = 0；`row.scrollWidth === row.clientWidth`；抽帧确认主按钮整行、次按钮一行三等分

## v0.21.0 · 新增 RunningHub · HappyWan 参考生视频引擎；RunningHub 应用 ID 改下拉选择

- **新引擎 `happywan`**（RunningHub AI 应用 2136051583078191106「Alibaba HappyWan 标准参考生视频」，付费约 0.8 元/秒、720p）：
  - 新模块 `happywan.py`：按该应用的导演稿格式拼提示词（【生成目标】【人物参考与身份锁定】【场景参考与空间锁定】【摄影与视觉质感】【完整导演时间轴】【声音设计】【连续性与负向约束】）；`duration_opt()` 把秒数落到应用可选整数时长（2~45）；`aspect_of()` 把 `rh_aspect` 映射成 `9:16` 等；`submit_overrides()` 组 `apiCallDemo` 节点覆盖（2 图01 / 6 音频01 / 8 提示词 / 1 duration·resolution·aspectRatio·referenceTaskType=reference·outputFormat=mp4·watermark=false / 100 提示词补全=false / 101 生成原声=true）
  - `actions._gen_video_happywan`：按停顿把配音切成 ≤ `happywan_chunk_sec`（4~15，默认 10）秒的段 → 每段切片上传 RunningHub + 上传人物图 → 用该段的台词生成导演稿提交一个任务；轮询/下载复用原 RunningHub 通道；全部完成后 `concat_videos` 拼成片（保留每段模型原声，不另换音轨），登记成片版本「数字人原片（RunningHub · HappyWan）」（source=runninghub_happywan，默认设最终成品）
  - 项目「镜头提示词补充要求」（`video_prompt_extra`，如「适度增加手势」）会写进导演稿的时间轴动作描述
  - 设置新增：`happywan_app_id / happywan_resolution(480p|720p|1080p) / happywan_chunk_sec / happywan_scene`（场景描述留空 = 沿用人物图背景）；UI 设置页对应新增 4 个控件，引擎下拉新增「RunningHub · HappyWan 参考生视频」
  - 实测（项目「贺杰1」10 秒 720p）：耗时约 3 分 20 秒，成片 720×1280 / 24fps，ASR 回读台词与音频一致，人物与背景跨帧稳定，费用约 7.9 元
- **RunningHub AI 应用 ID 改为下拉选择**：`#set-rh-app-id` 从自由输入改为下拉（默认项 `2132020791385616385` MinimaxH3 音乐数字人 V3 多图参考升级版）；已保存的其它值加载时自动补一条「（当前值）」；`save_settings` 校验 `rh_app_id / happywan_app_id / rh_t2i_app_id` 必须全数字

## v0.21.1 · 隐藏 AI 应用 ID 字段（引擎选定后自动加载默认应用）

- 设置页移除「RunningHub AI 应用（数字人）」下拉与「HappyWan 应用 ID」输入框；`get_settings` / `save_settings` 返回的 settings 不再包含 `rh_app_id`、`happywan_app_id`
- 引擎选定后后端自动取默认应用 ID：`runninghub` → `sv.DEFAULT_RH_APP_ID`（2132020791385616385）、`happywan` → `hw.APP_ID`（2136051583078191106）；`save_settings` 仍接受这两个 key（API 可覆盖，界面不再暴露）
- 删除因此不再使用的 `fillSelectWithValue` 前端工具函数


## v0.22.0 · 技能体系拆分：llm_skills（插件内 LLM）+ workbench_ops（Agent 操作）

**背景**：v0.21 之前，提示词字符串散在 `actions.py` 里，给 Agent 的技能只有 `page_assist` 一篇（偏页面协同）。本版把「两套技能」落地：
- **A 套 · Agent 操作技能** `skills/`（config.json `skills` 登记、公开名 `ext_talk_studio__*`）
- **B 套 · 插件内 LLM 技能** `llm_skills/`（不登记、不暴露，只给插件代码 `compose()` 读）

### B 套：`llm_skills/`（新增）

- 新包 `llm_skills/`：`loader.py`（front matter 解析 + 变体/schema/共享纪律拼接 + 缓存）、`__init__.py`（`compose / list_skills / reload_all`）、`_shared/common_rules.md`（公共纪律 v1：只输出要求内容 / 事实纪律 / 不确定留空 / 简体中文 / 补充要求不回写规则 / 不输出思考过程）
- 存量 5 个提示词 **原文 1:1 迁入**（行为零变化），`actions.py` 删掉 7 个内联常量，5 处调用改为 `ls.compose(...)`：
  - `rewrite/SKILL.md` + `variants/markers_on.md`、`markers_off.md`（原 `_REWRITE_SYSTEM` / `_MARKERS_RULE` / `_MARKERS_OFF_RULE`，`compose("rewrite", variant=…)`）
  - `humanize/SKILL.md`（原 `_HUMANIZE_SYSTEM`）、`titles/SKILL.md`（原 `_TITLES_SYSTEM`）、`video_prompt/SKILL.md`（原 `_VIDEO_PROMPT_SYSTEM`；`_VIDEO_PROMPT_FALLBACK` 留在 actions.py 作 LLM 失败兜底）、`illustrate/SKILL.md`（原 `_ILLUSTRATE_SYSTEM`）
- front matter 带 `name / version / description / model: deepseek-flash / temperature / shared`；调用方传 `temperature=sk["temperature"], model=sk["model"] or None`
- `services.deepseek_chat(..., model=None)` 新增可选 `model` 参数（留空仍用 `DEEPSEEK_MODEL`）
- 追溯：rewrite / humanize / titles / illustrate 的 `tasks.result_json` 增加 `"skill": "rewrite@1.0.0+markers_on"` 这类 tag
- 验证：`compose()` 输出与迁移前常量逐个 `==`（rewrite×2 变体、humanize、titles、video_prompt、illustrate 共 6 项 ALL_SAME=True）；`import actions` 成功；6 个旧常量名在 actions.py 残留引用 = 0

### A 套：`skills/` 拆分

- 新增 `skills/workbench_ops/`（主技能，用户没在页面上点选、让 Agent 全权操作时读）：
  - `SKILL.md`：开场三件事、模式判定（monologue / storyboard）、口播状态机（draft→source→copy→audio→video→done 的「下一步唯一工具」表）、5 条硬门（计费确认 / 改文案清下游 / 异步不忙等 / 失败先读错误 / 不编造）、参考路由
  - `references/tools.md`：45 个工具全表（参数 / 返回 / 前置 / 计费）+ 常用枚举值
  - `references/monologue.md`：口播 8 步操作配方
  - `references/storyboard.md`：分镜模式（v0.23+ 上线）设计与调用顺序，**标注当前未上线、禁止编造调用**
  - `references/gates.md`：计费确认门话术、异步轮询纪律、失败恢复表、改稿重跑代价
  - `references/qa.md`：验收清单（qa_report 字段怎么读、人工核对、交付、不该交付的情况）
- `skills/page_assist/SKILL.md` 瘦身：只留页面协同（cite chip、「问 AI」上下文芯片对应表、页面常见问答口径），工具细节改为指向 `workbench_ops/references/tools.md`
- `config.json`：`version 0.21.1 → 0.22.0`；`skills: ["workbench_ops", "page_assist"]`；45 个 mcp_tools 不变
- 备份：本次改动前的 actions.py / config.json / services.py / README.md / page_assist SKILL.md 在 `_backup_v0211/`
