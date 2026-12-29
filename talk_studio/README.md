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


## v0.23.0 · 分镜模式起步：数据层 + 素材视觉分析（`analyze_materials`）

**数据层（schema.sql / storage.py）**
- `ext_talk_studio_projects` 新增 `mode`（`monologue` 口播默认 / `storyboard` 实拍分镜）、`script_json`、`gen_settings`
- `ext_talk_studio_materials` 新增 `role`（first_frame / ref / empty_shot / detail / proof）、`analysis_json`（素材卡）、`width`、`height`、`duration`
- 新表 `ext_talk_studio_shots`（一行 = 一个镜头：idx / t0 / t1 / scene_no / shot_size / camera / action / evidence / light / speaker / dialogue / performance / sfx / ref_material_ids / ref_voice_material_id / prompt / engine / task_id / state / file_name / duration / error）+ 索引
- `storage.conn()` 里在 `executescript(SCHEMA)` 后调 `_migrate(c)`：旧库自动 `ALTER TABLE ADD COLUMN` 补齐新列（项目/素材），对已有数据只加不改
- `DEFAULT_SETTINGS` 新增 `vision_model=qwen3-vl-plus`、`material_analysis_max_side=1024`
- `create_project(..., mode="storyboard")` 新增 `mode` 参数；`_project_view` 把 `gen_settings` / `script_json` 解析成对象返回（`gen_settings` / `script`）；`_material_view` 把 `analysis_json` 解析成 `analysis`

**插件内 LLM 技能（`llm_skills/material_analyst/`，第 1 个多模态技能）**
- `SKILL.md`（name/version 1.0.0，model qwen3-vl-plus，temperature 0.2，`shared: true`，`schema: schemas/material_card.json`）
- 硬规则：只看图说话（不推测味道/价格/年代/身份）；`text_in_image` 只抄清晰可读文字、拿不准不写、不靠 logo 猜品牌；caption ≤20 字可当卖点；usable_as 五个值（first_frame / ref / empty_shot / detail / proof）+ quality（good/fair/poor）
- `schemas/material_card.json`：9 个字段的 JSON 结构（compose 时自动附在 system 末尾）

**services.py**
- `vision_chat(image_path, system, user_text, model="", temperature=0.2, max_side=1024, timeout=120)`：百炼 OpenAI 兼容多模态接口（`compatible-mode/v1/chat/completions`，`response_format=json_object`），图片先压到最长边 ≤ max_side 的 JPEG data URI（PIL 不可用时退回原文件 base64）
- `image_size(path)`：读图片宽高；`_image_data_uri(path, max_side)`

**actions.py：`analyze_materials(id, material_ids?, force?)`**
- 逐张图调 `qwen3-vl-plus` → `_json_from_llm` 抠 JSON → `_norm_material_card` 规整（枚举白名单、长度截断、去重）→ 写 `materials.analysis_json` + `role`（为空时取 suggested_role）+ `width/height`
- 已有 `analysis_json` 默认跳过（缓存）；`force=1` 重分析；`material_ids` 支持 `m:3` / `3,4` / 列表；并发 3 路（ThreadPoolExecutor）；每张卡片带 `skill / model / analyzed_at`
- 写 task（step=`analyze`，result_json 带 `skill: material_analyst@1.0.0`）；返回 `data.cards[] / errors[] / analyzed / cached / failed / model / skill`
- 辅助：`_json_from_llm`、`_norm_material_card`、`_material_id_list`、`PROJECT_MODES`

**config.json**：`version 0.22.0 → 0.23.0`；新增工具 `talk_studio__analyze_materials`（params: id / material_ids / force）→ 共 46 个工具

**技能文档同步**：`workbench_ops/references/tools.md` 新增「K. 分镜模式（v0.23.0 起）」；`storyboard.md` 标注 ① 素材分析已上线（其余仍规划）；`workbench_ops/SKILL.md` 模式判定同步；`llm_skills/README.md` 增补技能清单

**联调（真实 DB，测试后已清理）**：临时分镜项目 3 张图（bb_bridge 900×1600 / 人物照 1920×2560 / 贺杰形象 864×1536）→ 并发 3 路 4.6s 出 3 张素材卡（caption / usable_as / quality 正常）；二次调用命中缓存（cached=3）；`force=1, material_ids="m:14"` 单张重分析通过；`get_project` 返回 materials[].analysis、width/height、role；任务记录带 skill tag；测试项目/素材/任务已删除


## v0.24.0 · 分镜脚本：`script_director` + `gen_script` / `update_script` / `list_shots`

**llm_skills（2 个新技能）**
- `llm_skills/script_director/SKILL.md`（version 1.0.0，deepseek-flash，temperature 0.7，`shared: true`，`schema: schemas/script.json`）：输入素材卡 + 目标时长 + 比例 + 单镜上下限 → 输出 script JSON（title / total_sec / aspect / structure / shots[]）。五组硬规则：① 时长与编号（Σ=目标、t0/t1 连续、单镜 ∈[1.5,上限]、镜头数 × 上限 ≥ 目标 ≥ 镜头数 × 1.5）② 素材绑定（ref_materials 只用素材卡 id `m:N`、1~2 张、优先按 usable_as 匹配、同图 ≤2 镜）③ 每镜必填字段 ④ 台词（≤ 时长×4 字、口语短句、开头 2 秒钩子、结尾记忆点）⑤ 不编造（价格/地址/年代/评价；品牌只在 text_in_image 出现时照抄）
- `llm_skills/script_critic/SKILL.md`（temperature 0.2）：校验失败时回灌——只改错误列表点到的镜头，输出修正后的完整 script JSON；附错误码对照（shot_count / dialogue_too_long / missing_field / missing_evidence / shot_no_ref / duration_mismatch）

**storyboard.py（新模块，纯函数）**
- `normalize_script(raw, target_sec, max_shot_sec, min_shot_sec, image_ids, audio_ids, default_voice_id, aspect, title_hint) → (script, errors, warnings)`
  - 解析 / 规整：idx 重排 1..N；ref_materials 统一 `m:N` 并过滤不存在的 id（warning）；ref_voice 只在 audio_ids 内（否则回退默认音色）；speaker 归一到 3 个合法值；structure 缺失时按镜头 scene 归并；scene_no 重映射 1..k
  - 时长适配 `_fit_durations`：按比例缩放 + 逐镜夹逼到 [min,max] + 残差补到有余量的镜头 → 尽量精确凑满目标（1 位小数）
  - 校验（errors）：`shot_count`（镜头数容纳不了目标时长）/ `dialogue_too_long`（**按适配后最终时长**判字数）/ `missing_field`（shot_size/camera/action）/ `missing_evidence` / `shot_no_ref` / `duration_mismatch` / `no_shots` / `bad_json`
  - warnings：`invalid_ref_dropped` / `ref_too_many` / `invalid_voice_dropped` / `speaker_fixed` / `evidence_duplicate` / `dur_clamped` / `dur_default`
  - 工具：`dialogue_chars` / `dialogue_limit`（×4.5 字/秒）/ `parse_ref_ids` / `ref_label` / `shot_from_row` / `shot_to_row_params` / `sync_shots` / `script_from_base`（DB 行 ↔ script.shots 互转）

**数据层**
- `ext_talk_studio_shots` 新增 `audio_file`、`audio_dur`（v0.23.0 建表时漏了按镜配音的落点）；`_migrate` 对已有 shots 表 `ALTER ADD COLUMN`
- `DEFAULT_SETTINGS` 新增 `sb_duration=15`、`sb_max_shot_sec=10`、`sb_min_shot_sec=1.5`；`save_settings` allowed 同步

**actions.py**
- `gen_script(id, duration=0, extra="")`：素材卡（只取已分析的图片）+ 目标时长 → `script_director` → `sb.normalize_script` → 若 errors 回灌 `script_critic`（最多共 3 次调用）→ 仍不过返回 `script_invalid` + 错误列表（task failed）。通过则写 `projects.script_json` / `mode=storyboard` / `status=script` + `sb.sync_shots` 整表重建 shots 行 + task（step=script，result_json 带 skill tag / attempts / warnings）。返回 `script` / `shots` / `warnings` / `attempts`
- `update_script(id, shot_idx?, patch?, script_json?)`：① 整份替换（重新 normalize_script，不过返回 `script_invalid`；通过整表重建 shots）② 单镜 patch（13 个字段；`dur` 改动会顺延后续镜头 t0/t1、总时长随之变化；台词按新时长校验字数；ref/voice 校验 id；任何改动 → 该镜 `state=pending`、清 task/file/prompt，改台词/说话人/音色还清 `audio_file`/`audio_dur` 并返回 `audio_dirty=true`）；改完从 shots 行重建 `script_json.shots` 与 `total_sec`
- `list_shots(id)`：列全部镜头（`_project_full` 也新增 `shots`，`get_project` 直接带）
- `_sb_aspect` / `_sb_limits` / `_sb_sets`（只收有素材卡的图片）/ `_sb_card_line` / `_sb_user_msg` / `_sb_critic_msg` / `_sb_clean`
- `_norm_material_card`：`text_in_image` 过滤占位词（「未看清」「看不清」「无」「N/A」「-」等，`_OCR_PLACEHOLDER`）——联调时 qwen3-vl 确实返回过 `["[未看清]"]`

**config.json**：`version 0.23.0 → 0.24.0`；新增 `talk_studio__gen_script`（id/duration/extra）、`talk_studio__update_script`（id/shot_idx/patch/script_json）、`talk_studio__list_shots`（id）→ 共 49 个工具

**技能文档同步**：`workbench_ops/SKILL.md`（模式判定 + 分镜状态机）、`references/tools.md`（分镜脚本 3 工具 + 设置键）、`references/storyboard.md`（② 标 ✅，写清参数/返回/规则）、`llm_skills/README.md`（目录树 + 技能清单）

**联调（真实 DB + 真实 DeepSeek，测试后已清理）**
- 用视频里 5 张实拍帧（裁掉字幕区）建分镜项目 → `add_material` ×5 → `analyze_materials` 9.2s 出 5 张素材卡（吧台 / 桌面特写 / 室内大厅 / 庭院 / 人物，usable_as 合理，OCR 认出 SELF SERVICE PLEASE / 古早味）
- `gen_script(id, duration=15)` → 1 次调用 16.9s 通过全部校验：6 镜 / 15.0 秒，4 个场景（门口大厅 → 吧台 → 桌面特写 → 河畔露台），每镜 2.5s，参考图 m:17~m:21 各绑 1 张，evidence [B01]~[B06]，台词 8~11 字/镜（限额 11），无 warnings
- `update_script`：改台词 ✓；台词 25 字 → 正确拒绝（>2.5s 限额 11 字）；`ref_materials=["m:999"]` → 正确拒绝并列出可用 id；`dur=3.5` → 后续镜头顺延（total 15→16.0）；换参考图 + speaker ✓；整份 `script_json` 回灌 ✓
- critic 路径（mock deepseek_chat）：首稿 2 镜/6s 带 dialogue_too_long + 缺 evidence → 第 2 次（critic，temp 0.2）修好 → attempts=2 通过；修不好 → `script_invalid` 并列出 2 条错误
- 清理：测试项目 14（projects/materials/tasks/shots）已删，5 张 sbtest_*.jpg 已从 uploads 删除


## v0.24.1 · HappyWan 成为默认引擎：480p / 单段 ≤30s / 提示词按 douyin-daihuo-video 公式（含 BGM + 音效）

**用户定策（2026-12-27）**：插件默认走 HappyWan；单段时长不超过 30 秒（官方支持 45 秒但实测很慢，不用）；分辨率默认 480p；HappyWan 提示词按 `skills/user/douyin-daihuo-video` 的调研（`references/happywan-standard.md` §3 高级公式 + `references/happywan-bgm-sound.md` 声音设计）重写。

**默认值（storage.DEFAULT_SETTINGS）**
- `video_engine`：`runninghub` → **`happywan`**
- `happywan_resolution`：`720p` → **`480p`**（≈0.38 元/秒；720p ≈0.75 元/秒）
- `happywan_chunk_sec`：`10` → **`30`**（单段上限）
- 新增 `happywan_bgm`（BGM 主题描述；留空 = 内置默认「轻快不吵闹的器乐垫底：拨弦 + 木琴，约 95 BPM，五声调式，好奇、轻快」；填 none/off/0/无 = 不要配乐）
- 新增 `happywan_sfx`（环境底音 / 音效描述；留空 = 默认「与画面场景一致的低音量环境底噪（室内轻响 / 室外风声）」）
- `save_settings` allowed + 空值可写白名单加入这 4 个键；`config.json` 的 `save_settings.params` 补齐 `happywan_bgm / happywan_sfx / sb_duration / sb_max_shot_sec / sb_min_shot_sec`（v0.24.0 漏了 sb_* 三个）
- **一次性迁移**（`ensure_seed`，flag `happywan_defaults_0241`）：库里的旧默认值 `video_engine=runninghub`→happywan、`happywan_resolution=720p`→480p、`happywan_chunk_sec=10`→30（值等于旧默认才改；已在真实库执行并验证）

**happywan.py（重写提示词）**
- 常量：`MAX_SEC = 30`、`MIN_SEC = 2`、`DEFAULT_RESOLUTION = "480p"`、`DUR_OPTIONS = 2..30`；`duration_opt()` 上限 45→30；`submit_overrides()` duration 超 30 强制 30、resolution 缺省 480p
- `build_prompt(duration, dialogue, scene, action, subject, title, bgm, sfx, aspect, tone)` → 按 HappyWan 高级公式六段：
  - **【概要】** X 秒 竖屏 9:16 真人口播短片《标题》，单镜不切镜，口型与音频1 严格同步
  - **【参考素材绑定】** 图1＝出镜人物（只参考五官/发型/服装/配饰，不参考原背景）；音频1＝口播配音（音色/语速/台词以音频1 为准）
  - **【整体设定】** 画幅 / 场景（happywan_scene）/ 人物（半身中景·平视·固定机位·居中）/ 风格（实拍写实、真实电影摄影质感、自然光、柔和胶片颗粒）/ 同一人物同一服装同一场景 / 无字幕无可读文字
  - **【声音设定】** BGM（主题+乐器+约BPM+调式 + 「从本段第 1 秒持续到最后一秒，不中断、不渐弱到静音；无歌词、无人声演唱；音量低于人声，不遮盖对白」）+ 环境底音 + 声音主次（台词 ＞ 关键音效 ＞ BGM）
  - **【分镜设计】** `[00:00–00:28] 镜头1｜半身中景·平视·固定机位：… 用音频1 的声音说：「台词」<自然口语>。BGM 第 0 秒进入，持续到段尾不淡出。`（官方声音语法：台词 `「」`、语气 `<>`、音效 `{}`）
  - **【负向提示】** 不要字幕/水印/可读文字；不要歌词、不要人声演唱、不要旁白解说、不要喜庆锣鼓 / 短视频神曲；不要画面外多余人；不换脸不变年龄不变服装；不切镜（BGM 关时加「不要配乐、不要背景音乐」）
- 新 helper：`_tc()` mm:ss、`_trim()` 去尾标点、`bgm_enabled()`
- 走查：`build_prompt(duration=15, …)` 671 字；带 happywan_scene / 28s / 157 字台词 830 字；BGM off 变体正确切换声音设定与负向

**actions.py（`_gen_video_happywan`）**
- 默认分辨率取 `hw.DEFAULT_RESOLUTION`（480p，非法值回 480p）；`chunk_sec` 默认 30、夹逼上限 30（原为 15）
- 分片：`total ≤ min(chunk_sec, 30)` 不切；否则 `sv.plan_chunks(chunk_sec, min_dur=max(4, chunk_sec×0.5), max_dur=min(30, chunk_sec+1))` —— 实测 53.35s 配音 → 27.64 + 25.71（都 ≤30，`duration_opt` = 28 / 26）
- `build_prompt(...)` 传入 `aspect` / `happywan_bgm` / `happywan_sfx`
- `gen_video` 的 engine 缺省值 `runninghub` → `happywan`；docstring 同步
- 提交回执文案：去掉「每段约 3~5 分钟」，改为「单段 ≤30 秒、时长越长越慢」

**UI / 配置**
- `ui/index.html`：引擎选项文案 → 「RunningHub · HappyWan 参考生视频（默认 · 付费，480p 约 0.38 元/秒，单段 ≤30 秒）」；分辨率文案 → 「默认 480p ≈0.38 元/秒；720p ≈0.75 元/秒」；分片上限 15→30 并改文案；新增 2 个输入：`set-happywan-bgm`（BGM 主题）、`set-happywan-sfx`（环境底音 / 音效）
- `ui/app.js`：默认回落值 → `happywan` / `480p` / `30`；读写 `happywan_bgm`、`happywan_sfx`
- `config.json`：version 0.24.0 → **0.24.1**；`gen_video` 描述重写（默认 happywan / 480p / ≤30s / 公式）；`save_settings.params` 补 5 个键 → 49 个工具不变

**技能文档同步**：`workbench_ops/SKILL.md`（计费门）、`references/tools.md`（engine 段 + 设置键）、`references/gates.md`（报价表：happywan 默认行）、`references/monologue.md`、`references/storyboard.md`、`page_assist/SKILL.md`

**未做（等用户确认后再继续）**：v0.25 按镜配音 `gen_script_tts`（暂停中）；分镜逐镜 HappyWan 提示词（v0.26 `shot_prompt_writer`）将直接复用本版的公式与声音规范


## v0.25.0 · 按镜配音：`gen_script_tts`（每镜一条独立 wav + 时长比对 + retime）

**actions.py**
- `_sb_voice_ctx(c, row, settings, voice_id, model, tone, instruction, speech_rate)`：按镜配音的音色上下文，优先级与 `tts()` 一致（显式 > 项目上次 `voice_id`/`tts_model`/`tts_rate`/`tts_tone` > 设置默认 > 音色自带 model）；跨家族换模型报错；`tone=none` 不加语气指令，其余用 `_TTS_TONES` 预设
- `_sb_audio_name(pid, idx)` → `sb_p{pid}_s{idx:02d}.wav`；`_sb_purge_audio(pid, keep)` 清掉不再引用的按镜 wav
- **`gen_script_tts(id, shot_idx?, voice_id?, tone?, speech_rate?, instruction?, model?, force?, retime?)`**
  - `shot_idx` 留空 = 全部有台词的镜头；`3` / `"3,4"` 只配这几镜；`prompt` 文本用 `shots.dialogue` 原文（保留【停顿】等 CosyVoice 标记）
  - 已有 `audio_file` 默认跳过（`skipped.reason=cached`）；无台词跳过（`no_dialogue`）；`force=1` 重配
  - 合成走 `sv.synth_tts(...)` 写 tmp 再 `os.replace`（失败不破坏上一版）；回写 `shots.audio_file / audio_dur`
  - **时长比对**（配音 vs 镜头 t1−t0）：`audio_dur > shot_dur + 0.05` → warning `over`；`audio_dur < shot_dur − 0.8` → warning `under`
  - **`retime=1`**：按每镜 `audio_dur` 重排 `t0/t1`（无配音的镜头保持原时长、下限 1.0s；按 idx 顺延）、`script.total_sec` 同步；只要项目里有已配音镜头就生效（即便本次 0 镜新配，走缓存）
  - 写 task step=`script_tts`（result_json: voice/model/rate/tone/done/skipped/failed/over/under/retimed）
  - 返回 `shots` / `done` / `skipped` / `failed` / `warnings` / `retimed` / `voice{voice_id,name,model,rate,tone,pause_ms}`
- `gen_script` 重新生成后、`update_script(script_json=…)` 整份替换后 → `_sb_purge_audio(pid, set())` 清旧按镜 wav（新脚本镜头都未配音）

**config.json**：0.24.1 → **0.25.0**；新增 `talk_studio__gen_script_tts`（params: id / shot_idx / voice_id / tone / speech_rate / instruction / model / force / retime）→ 共 50 个工具

**文档同步**：`workbench_ops/SKILL.md`（分镜状态机 → 含 gen_script_tts）、`references/tools.md`（K 节新增一行 + 未上线清单）、`references/storyboard.md`（③ 标 ✅，参数/告警/retime 说明）

**联调（真实 DB + 真 qwen-audio-3.1-tts-flash 音色「潘儿音色」rate 1.45，测试后已清理）**
- 新建分镜项目 15（5 张实拍帧）→ 素材卡 → `gen_script(15)` 6 镜 15.0s（每镜 2.5s）→ `gen_script_tts` 14.3s 完成 6 镜，audio_dur 2.15 / 1.93 / 2.48 / 1.93 / 2.04 / 2.26（合计 12.79s，均 ≤ 2.5s，无告警）；wav 文件名 `sb_p15_s01..06.wav` 落盘，`wav_duration` 与 audio_dur 一致
- 缓存：第二次调用 done=0、skipped=6；`shot_idx="3", force=1` 只重配 1 镜 2.0s
- 改台词 `update_script(shot_idx=4, patch={"dialogue":"端上盘就能走到河边"})` → `audio_dirty=true`、该镜 audio_file 清空 → `gen_script_tts(id)` 只补配第 4 镜（done=1, skipped=5, 2.21s）
- `retime=1`：6 镜 → 2.15 / 1.93 / 2.48 / 2.21 / 2.04 / 2.26，t0/t1 连续，`script.total_sec` 13.1
- 告警路径：`speech_rate=0.55` 重配 shot3 → audio 5.96s → `over` 告警（附「用 update_script(dur=)」建议），默认语速重配回 1.77s；台词改「准没错」→ audio 0.83s vs 2.26s → `under` 告警
- 错误路径：`shot_idx=99` → 「没有匹配的镜头」；清理：项目 15（projects/materials/tasks/shots）已删、6 个 wav 已删、5 张 sbtest 图已删

## v0.26.0 · 逐镜 HappyWan 参考生视频：`estimate_cost` / `gen_shot_video` / `shot_status`

**happywan.py**
- `PRICE_PER_SEC = {"480p": 0.38, "720p": 0.75, "1080p": 1.5}`（单价只在这里；设置 `happywan_price_*` 可覆盖）
- **`build_shot_prompt(...)`**：分镜单镜的 HappyWan 高级公式六段提示词（纯正面 + 负向单列）
  - `【概要】第 i 镜（共 N 镜），X 秒 竖屏 9:16 实拍短视频《标题》片段：[B0x] 信息任务。单镜不切镜，口型与音频1 严格同步。`
  - `【参考素材绑定】`：图1＝「caption」：description；参考它的场景/构图与光线（按素材卡 `role` 选参考点：`first_frame`→场景构图光线、`ref`→主体外观、`empty_shot`→环境氛围、`detail`→细节质感、`proof`→主体与细节）；2 张参考图 → 「图1 是素材参考板（左右两格拼图…）左格＝… 右格＝…」；`- 音频1＝口播配音：音色、语速、台词内容全部以音频1 为准。`（无人声 → `本镜无台词`）
  - `【整体设定】` 画幅 + 风格（`实拍写实、真实电影摄影质感、自然光、柔和胶片颗粒`）+ 跨镜一致；`【声音设定】` BGM 主题（`happywan_bgm`，写「同一段 BGM 主题贯穿全片…从本段第 1 秒持续到最后一秒，不中断、不渐弱到静音；无歌词、无人声演唱；音量低于人声」）+ 环境底音（`happywan_sfx`）+ 主次（台词清晰最突出 ＞ 关键音效 ＞ BGM）
  - `【分镜设计】[00:00–00:0X] 镜头i｜景别/角度·运镜：动作；光线：…；说话人用音频1 的声音说：「台词」<表演>{sfx}。BGM 第 0 秒进入，持续到段尾不淡出。`
  - `【负向提示】不要字幕、不要水印、不要任何可读文字；…不要歌词、不要人声演唱、不要喜庆锣鼓 / 短视频神曲；…不换脸、不变年龄、不变服装；不切镜。`（`_neg_voice(speaker)`：`画外音旁白` 镜不加「不要旁白解说」——自相矛盾；其它角色加）
  - `_sfx_clean(sfx)`：模型把「BGM 延续 / 配乐」写进 sfx 字段 → 过滤掉（BGM 归【声音设定】）；`_trim()` 去尾标点（避免「。；」）
  - `MAX_SEC = 30`（单段上限）；`duration_opt(sec)` → `str(max(2, ceil(sec)))`（2~30 整数秒；2.5s → 3 秒）
- `make_ref_board(paths, out_path, cell=900)`：2 张参考图 → 左右两格素材参考板（900px 格子、白底、居中留白 → JPEG 90）

**actions.py**
- `_sb_refs_for_shot(shot, cards)`：读 `shots.ref_materials`（JSON 字符串 `["m:29"]` 或 `"m:29, m:30"` → `storyboard.parse_ref_ids` 已支持 JSON 数组字符串）→ 取素材卡（caption / description / role）+ 图片路径
- `_sb_shot_prompt(shot, cards, settings, *, total, aspect, title, bgm, amp, prompt_extra)`：模板初稿 → `llm_skills/shot_prompt_writer` LLM 润色（输入：镜头字段 + 模板全文 + 参考绑定命名字段）→ `_sb_prompt_ok` 校验（六段标题齐全 / 长度 ≤1600 / 台词「」逐字在 / 含「音频1」/ 开了 BGM 必须含「从本段第 1 秒持续到最后一秒」/ 画外音镜不得出现「不要旁白解说」）→ 不过回模板；`prompt_source` = `llm` / `template`
  - 进 HappyWan 前清洗：`_sb_strip_ref_marks(action)` 去掉脚本内部记号「（参考 m:29）」（参考图绑定由【参考素材绑定】统一写）；`shot["sfx"] = hw._sfx_clean(...)`；`prompt_extra` 追加在末尾
- `_sb_silence_wav(dur, path)`：无人声镜头 → 等长静音 wav（24k 单声道）当音频1
- **`estimate_cost(id, engine?, resolution?)`**：按每镜 `duration_opt` × `_sb_price(settings, resolution)` 算 `shots[]`（shot_idx / dur / duration_opt / cost / state）+ `total_cost` / `pending_cost` / `resolution` / `price_per_sec`；不扣费
- **`gen_shot_video(id, shot_idx?, resolution?, force?, confirm?, dry_run?, prompt_extra?)`**
  - `dry_run=1` → 只返回每镜 `prompts[]`（shot_idx / dur / prompt / prompt_source / refs / audio_file）；不提交、不扣费
  - **计费门（硬门）**：`confirm` 不是 1 → `{"code":"need_confirm", "message":"还没确认：本次 N 镜 ≈ X 元（HappyWan 480p，0.38 元/秒）；确认后加 confirm=1 再调（可先 dry_run=1 看提示词）"}`（返回 ok:false，不提交）
  - 选镜：`shot_idx` 空 → 全部 `pending`（`queued/running/done` 跳过；`pending` 与 `failed` 都会入选）；`force=1` → 指定的/全部重做；都 done → 「没有待生成的镜头（都已生成/生成中）；要重做传 force=1」
  - 前置检查：有台词缺 `audio_file` → 报错「第 N 镜还没有配音，先 gen_script_tts」；参考图缺失/未分析 → 报错
  - 每镜：参考图 1 张 → 直接上传；2 张 → 拼参考板（`downloads/_shots/p{id}/board_s{NN}.jpg`）→ `sv.rh_app_upload` → `rh_app_upload` 音频 → `hw.submit_overrides(image_name, audio_name, prompt, duration_opt, resolution, aspect)`（节点 2 / 6 / 8 / 1）→ `sv.rh_app_submit(hw.APP_ID, overrides)` → `shots.task_id`、`state=queued`、`prompt`、`prompt_source`
  - 单镜提交失败不拖累其它镜：收进 `failed[]`（shot_idx / error）；返回 `submitted[]` / `failed[]` / `cost_est` / `resolution` / `engine: "happywan"`
  - 并发：逐镜串行（每镜 1 次上传图片 + 1 次上传音频 + 1 次提交）
- **`shot_status(id, shot_idx?)`**：逐镜查 `sv.rh_query(task_id)`（`queued/running`，查过仍 RUNNING → `running`）；`SUCCESS` → `sv.rh_result_url` → `sv.rh_download` 到 `downloads/shot_p{id}_s{NN}.mp4` → `state=done`、`file_name`、`video_dur`（`sv.video_meta` 探测）；`FAILED` → `state=failed`、`error`（`errorMessage`）；返回 `shots[]`（idx / state / task_id / file_name / video_dur / error / prompt）+ `counts`（done / running / queued / failed / pending）+ `all_done`；全部 done → 提示「下一步 assemble_storyboard（v0.27 上线：拼接 + 逐镜字幕 + 精剪）」

**storage.py**：`_DEFAULTS` 新增 `happywan_price_480p=0.38` / `happywan_price_720p=0.75` / `happywan_price_1080p=1.5`

**llm_skills/shot_prompt_writer/SKILL.md**（新）：「把一镜的模板提示词润色成 HappyWan 提示词」——硬约束：六段齐全且顺序不变 / 台词「」逐字不改 / 参考绑定（图1、图2、音频1）不改名 / BGM 行逐字保留 / 动作不删台词不增情节 / 负向句不删改 / 只输出提示词正文。`llm_skills/README.md` 补第 9 个技能。

**config.json**：version 0.25.0 → **0.26.0**；新增 `talk_studio__estimate_cost`（id / engine / resolution）、`talk_studio__gen_shot_video`（id / shot_idx / resolution / force / confirm / dry_run / prompt_extra）、`talk_studio__shot_status`（id / shot_idx）→ **53 个工具**

**技能文档同步**：`skills/workbench_ops/SKILL.md`（状态机到 ④ + 分镜计费门）、`references/tools.md`（新增「逐镜 HappyWan 生成」表 + 移除「尚未上线」）、`references/storyboard.md`（④ ✅ v0.26.0 + 引擎只留 HappyWan，**删除 Seedance 措辞**（未接入，用户确认移除）；v0.27 只留 assemble_storyboard）

**联调（真实 DB；提交走 mock 不扣费；测试项目 16 已清理）**
- `parse_ref_ids('["m:29"]')` → `[29]`（JSON 数组字符串修好）
- `gen_shot_video(16, dry_run=1)`（真 DeepSeek）：6 镜提示词 22s，全部 `prompt_source=llm`；2 张参考图 → 素材参考板提示词（图1 左右两格）✓；「（参考 m:29）」内部记号已剔除 ✓；`sfx` 混进「BGM 收尾一记轻音」→ 被 `_sfx_clean` 过滤 ✓
- 计费门：不带 confirm → need_confirm「本次 6 镜 ≈ 6.46 元」；`estimate_cost` 6 镜 3/3/3/3/3/2 秒（cost 1.14×5 + 0.76 = 6.46 元）✓
- mock 提交流程：6 镜 → 12 次上传（6 图含 1 张参考板 + 6 wav）、6 次 `rh_app_submit(hw.APP_ID, …)`，节点 1 = `{duration: 2..3, resolution: 480p, aspectRatio: 9:16, referenceTaskType: reference, outputFormat: mp4, watermark: false}`，node keys `1/2/6/8/100/101` ✓；`shot_status` → 6 镜 done、`all_done=true`、下载 `shot_p16_s01..06.mp4` ✓
- 失败路径：mock FAILED → `state=failed`、error 提示原因、counts `{done:5, failed:1}`；`gen_shot_video(shot_idx=3, confirm=1, force=1)` 重提交 1 镜 1.14 元 ✓
- 清理：项目 16 四表删除、6 个 mp4 / sb_p16_*.wav / `_shots/p16` / 5 张 sbtest 图已删；`scripts/mock_rh.py` 留在会话工作区（不属插件）

**未做（下一步 v0.27）**：`assemble_storyboard`（按镜拼接 + 逐镜字幕 + BGM 精剪）；`shot_status` 全 done 时只提示、不自动拼

## v0.27.0 · 分镜成片拼接：`assemble_storyboard`（按镜拼接 + 逐镜字幕 + 可选 BGM）

**timeline.py**
- `has_audio(path)`：ffprobe 看有没有音轨
- **`concat_clips(clips, out_path, *, width, height, fps=30, crf=16, preset="veryfast")`**：逐镜 mp4 → 一条音画连续的视频（纯函数）
  - 每镜 `[i:v]fps→scale→pad(等比+补边)→yuv420p→tpad=stop_mode=clone:stop_duration=目标时长→trim=duration=目标时长→setpts=PTS-STARTPTS`
  - 音频 `[i:a]aresample=48000→aformat stereo→apad=pad_dur=目标时长→atrim=0:目标时长→asetpts=PTS-STARTPTS`（镜头比脚本时长短 → 冻最后一帧 + 补静音）
  - 无音轨的镜头 → `-f lavfi -t dur -i anullsrc=r=48000:cl=stereo` 垫静音
  - 末尾 `concat=n=N:v=1:a=1[vcat][acat]` → libx264 veryfast crf16 + aac 192k

**actions.py**
- `_sb_story_subs(shots, style, max_chars=0)`：逐镜字幕
  - 每镜 `dialogue`（`strip_markers` 去【笑】等）→ `sv.split_subtitle_lines(max_chars)` 切条
  - 时间窗：`start = t0 + 0.06`；有 `audio_dur` → `end = min(t1−0.04, start + audio_dur + 0.12)`，没有 → 铺到 `t1−0.08`；多条按字数比例分配；`speaker=无人声` 跳过
- **`assemble_storyboard(id, label?, bgm?, bgm_vol?, set_final?, title_text?, ending_text?, crf?, fps?)`**
  - 前置：shots 必须全部 `state=done` 且 `downloads/shot_p{id}_s{NN}.mp4` 在 → 否则 `shots_not_ready`「还有镜头没生成好：第 2 镜（failed）…」
  - 画幅取第一镜 probe（`width×height`）；`fps` 默认 `auto_edit_fps`=30、`crf` 默认 `auto_edit_crf`=20；总时长 = Σ 各镜 `t1−t0`
  - **字幕字号按画幅宽度等比缩放**：`sub_size = round(style.sub_size × width/1080)`（480p → 26 号；不缩 58 号 13 字 = 754px 在 480 宽里左右出画 —— 实测第一版就出了），`sub_outline_w` 同比例；`max_chars = min(style.max_chars, width×0.92/sub_size)`
  - `tl.concat_clips` → `tl.timeline_ass`（subs / title_text / ending_text 可选）→ `tl.render_timeline(concat, [], ass, tmp, …, bgm=bgm_path, bgm_vol=vol)` → `os.replace` → `downloads/storyboard_p{id}.mp4`；`storyboard_p{id}.srt`（`sv.to_srt`）
  - BGM：`bgm is None` → 沿用 `bgm_material_id`（没设就不加）；`""`/`none` → 不加；`m:<素材id>`/文件名/绝对路径 → `_resolve_bgm`；音量默认 `auto_edit_bgm_vol` 0.12
  - 回写 `edit_file` / `subtitle_file` / `subtitle_json` / `edit_style`；`_register_output(kind="edit", label=label or "分镜成片", source="storyboard_engine", overwrite=True, set_final=…走 _bool_on(set_final, True))`；`tasks` step=`assemble`
  - 返回 `data.file_name` / `data.plan`（engine/duration/fps/crf/shots[]/subs/sub_size/max_chars/bgm/bgm_vol/title/ending）/ `data.project`
  - 中间片留在 `_runtime/p{id}/sb_concat.mp4`、`sb.ass`
- `shot_status` 全部 done 的提示改为「下一步 talk_studio__assemble_storyboard(id=…)：按镜拼接 + 逐镜字幕 + BGM」

**config.json**：version 0.26.0 → **0.27.0**；新增 `talk_studio__assemble_storyboard`（id / label / bgm / bgm_vol / set_final / title_text / ending_text / crf / fps）→ **54 个工具**

**技能文档同步**：`skills/workbench_ops/SKILL.md`（状态机补 `assemble_storyboard → qa_report`，改为「全链路上线」）、`references/tools.md`（新增「分镜成片拼接」表）、`references/storyboard.md`（「已上线 ⑤：成片拼接（v0.27.0）」整节 + 状态行改「全链路已上线」）

**联调（合成镜头，测试项目 17/18 已清理）**
- 造 4 个假镜头（480×854 3s 有声 / 480×854 3s **无音轨** / 480×854 **只有 2s** 要补到 2.5s / 720×1280 3s 不同分辨率）
- `assemble_storyboard(17)` → `storyboard_p17.mp4` 11.5s、480×854、30fps、aac 48k 双声道 ✓；`plan.subs=5`
- 抽帧看字幕：第一版 `sub_size=58` → 「门一开，蓝色墙和螺旋楼梯」左右出画（看到「一开…」）；改成按宽度缩放 26 号后复验：三帧字幕完整、居中、位于画面下部 ✓；第 3 镜（无人声）无字幕 ✓
- 字幕切条：3s 镜 `audio_dur=2.2` → 0.06–2.38；无 audio_dur 的 3s 镜 3 条按字数比例 3.06–3.83 / 3.83–5.15 / 5.15–5.92 ✓；无人声镜不出字幕 ✓
- 错误路径：`shots_not_ready`「第 2 镜（failed）」→ 恢复 done 后可拼 ✓；项目不存在 / 缺 id ✓
- BGM：`add_material(audio)` → `bgm="m:<id>"` vol 0.2 → plan.bgm 写入；原静音的 4s 处 mean_volume −38 dB（说明 BGM 混进去了）✓；`bgm="none"` 不加
- 幂等：重复调用 outputs 仍只 1 条（同 id 原地覆盖、仍 is_final）✓；`title_text` / `ending_text` 可加片头 / 收尾大字 ✓
- `qa_report(18)` 跑通（最终成品 = storyboard_p18.mp4，subtitle_json 可用；合成音无语音所以 CER=1.0 属预期；whisper 首次加载约 2 分钟）
- 耗时：480p 11.5s 4 镜 ≈ 2.1s
- 清理：项目 17/18（projects/materials/outputs/tasks/shots）已删、`shot_p17_s*` / `storyboard_p17|18.mp4/.srt` / `bgmtest_p18.wav` / `qa_p18.jpg` / `_runtime/p17|18` 已删

## v0.27.1 · 全面 review 修复 + 死代码清理

- **`delete_project`**：去掉重复定义，按 `project_id` 清 5 张表（shots / materials / outputs / tasks / projects）；只清库，不动磁盘文件
- **下游失效补全**：`rewrite_copy` / `humanize_copy` 在文案确有变化时调用 `_invalidate_downstream`；`update_project` 改文案同样走该 helper（补清 `video_chunks` / `timeline_json`）
- **`tts`**：成功写回时补清 `video_file` / `video_chunks` / `timeline_json`（保留新配音）
- **`gen_shot_video`**：单镜提交失败改为 `continue`，其余镜头继续提交
- **死代码 / 未用 import**：删除 `_output_brief`、`tts_models_for`、`_fix_wav_header`、`audio_duration_any`、`QWEN_TTS_MODELS`、`MARKER_HELP`、`timeline.probe_video`、`synth_guzheng`、`runtime_status`；去掉 `timeline.py` 的 `os`/`tempfile`、`local_dh.py` 的 `time`、`services.py` 的 `import copy`
- **预估费用**：`_project_view.est_cost` 跟随当前引擎单价（happywan 按分辨率、local_comfyui 为 0、其它 0.055）
- **文档数字**：`workbench_ops` 工具全表改为 54 个 / v0.27.1；`config.json` 补 `create_project.mode` 与 `save_settings` 的 `happywan_price_*`

## v0.28.0 · 实拍分镜工作台 UI（可见的分镜六步）

- 新建项目可选 **口播** / **实拍分镜**；分镜项目进编辑器显示 ① 导入素材 ② 素材分析 ③ 分镜脚本 ④ 按镜配音 ⑤ 逐镜生成 ⑥ 拼接成片
- 只改前端 `ui/index.html` `ui/app.js` `ui/styles.css` + `config.json` 的 `version`（`0.27.1` → `0.28.0`）；不改 `.py`、不动 `mcp_tools`

## v0.29.0 · 分镜通道化：场景素材 / 角色 / 音色 / BGM 独立通道 + 生成开关 + 提示词展示

- **素材通道 `materials.channel`**（新列，迁移把旧图片回填 scene）：`scene` 场景照片（① 导入素材；AI 素材卡 / 分镜参考图只用它）/ `character` 角色图（四视图·形象照，逐镜参考板右格）/ `bgm` BGM 音频（拼接成片混入）；角色行 `materials.voice_id` 绑定克隆音色
- **新工具（56 个）**：`talk_studio__update_material`（改通道 / 改名 / 角色绑定音色）、`talk_studio__set_storyboard_options`（use_ref_voice / gen_bgm / gen_sfx / character_id / bgm_material_id → projects.gen_settings）；`add_material` 加 `channel` / `voice_id` 参数
- **角色 ↔ 音色绑定**：`gen_script_tts` 配音优先级 = 显式 voice_id > 角色绑定音色 > projects.voice_id > 默认音色
- **角色进提示词**：有角色 → 参考板 左格＝场景图第 1 张 / 右格＝角色四视图，`【参考素材绑定】` 写「右格＝「角色设定图「名字」」…参考它的五官、发型、服装与配饰（不参考它自己的背景）」；`gen_script` 用户消息带「出镜角色：名字（m:xx，已绑定音色：…）」
- **生成开关**（projects.gen_settings，默认全开）：use_ref_voice=0 → 音频1 静音、本镜无台词、不要求配音；gen_bgm=0 → 提示词「本段不要配乐」；gen_sfx=0 → 不要音效 / 环境底音（happywan.build_shot_prompt 新增 use_ref_voice / gen_sfx 参数）
- **提示词展示**：`gen_shot_video(dry_run=1)` 的每镜提示词也写回 shots.prompt；工作台 ⑥ 每镜下方 `<details>提示词 prompt</details>` 可展开看
- **UI**：新增 ③「角色 · 音色 · BGM」面板 `#sb-step-cast`（角色上传 `#sb-char-files` + 绑定音色下拉 `[data-sb-char-voice]`；音色上传 `#sb-voice-file` → `enroll_voice`；BGM 上传 `#sb-bgm-file` + 设为成片 BGM）；原 ③~⑥ 步骤号顺延成 ④~⑦（id 不变 sb-step-3..6）；⑥ 逐镜生成加三个开关 `#sb-opt-ref-voice` / `#sb-opt-bgm` / `#sb-opt-sfx`；① 导入素材只收场景照片（renderSbMaterials 只列 channel=scene）
- **容错**：`analyze_materials` / `_sb_sets` / `_sb_cards_map` 只认 channel=scene 的图；角色图 / BGM 不进素材卡、不进 ref_voice 候选

## v0.30.0 · 爆款口播提示词 v2 + 清除配音 + 智能拆段生成任务（≤30 秒 / 段）

- **提示词 v2**（`llm_skills/script_director/SKILL.md` 2.0.0，`temperature` 0.7 → 0.5）：角色改成「对一个人说话的口播编导」；好台词 4 判据（说给人听 / 有信息增量 / 有情绪反差 / 值得转述；都不占 → `speaker=无人声`、`dialogue=""`）；写前 3 步（定人群 → 6 型钩子 → 信息顺序）；正例 10 句（同 5 图 / 30 秒 / 无价格无店名）+ 反例（项目 23 实测 10 句，三宗罪：看图写解说词 / 编造经营事实 / 顺口溜对仗）；事实红线（画面物件 ≠ 经营事实：纸杯≠外带、磨豆机≠现磨、窗框≠有座…）；输出前自检 8 条
- **schema**：顶层新增可选 `angle / hook_type / hook_line`；`evidence` 改 `[B0x] 观众知道：___`（首镜 `[钩子:类型]`，纯气氛镜 `演绎（无事实断言）`）；`dialogue` 描述改「≤ 时长×3.5 字、单句 ≤14 字、无新信息留空」
- **`script_critic` 2.0.0**：新增文案错误码对照（`hook_banned_opening / hook_too_long / absolute_term / claim_not_in_source / dialogue_echoes_evidence / dialogue_visual_words / dialogue_dense / sentence_too_long / rhyme_couplet / parallel_repeat / no_audience / evidence_weak / number_not_in_source / vessel_conflict`），允许整段重写台词
- **`shot_prompt_writer` 2.0.0**：改成「一段 N 镜」多行【分镜设计】（段内相对时间码、镜头号用全局 idx、BGM 尾句只加最后一行、【本段开关】优先）
- **`storyboard.normalize_script(…, material_texts=, extra_text=)`**：新增 `_check_dialogue_quality` —— error：`claim_not_in_source` / `absolute_term` / `hook_banned_opening` / `hook_too_long`；warning：`dialogue_echoes_evidence` / `dialogue_visual_words` / `sentence_too_long` / `rhyme_couplet` / `parallel_repeat` / `no_audience` / `evidence_weak` / `number_not_in_source` / `dialogue_dense` / `vessel_conflict`；`CHARS_PER_SEC` 4.5 → **3.5**
- **`gen_script` 新参数** `audience / persona / selling_point`；`_sb_user_msg` 加红线、餐饮常识卡、看点标注；`_sb_material_texts` 汇总素材卡文字当事实来源
- **新工具 `talk_studio__clear_script_tts`**（id, shot_idx）= 清除按镜配音（清 `audio_file/audio_dur` + 删无引用 `downloads/sb_p{id}_s*.wav`）→ **57 个工具**
- **智能拆段**（新表 `ext_talk_studio_segs`）：`_sb_seg_plan` ≤30 秒 / ≤5 镜 / 场景变就分段（settings `sb_seg_max_sec` / `sb_seg_max_shots` / `sb_seg_group_by_scene`）；`_sb_reconcile_segs` 每次读项目对账；段状态由镜头派生；`get_project` 返回 `project.segs[]`（含 prompt / refs / shots）
- **段提示词** `happywan.build_segment_prompt`（六段公式多镜版，参考板 = 段内场景图 ≤2 + 角色四视图）；`_sb_seg_prompt` = 模板 → LLM 润色 → `_sb_prompt_ok` → 回模板
- **段音频** `_sb_seg_audio`：按段内偏移拼各镜配音 wav（24k 单声道）；use_ref_voice=0 → 段长静音
- **`gen_shot_video(id, seg_no=…, shot_idx=…, confirm=1, force=1, dry_run=1)`**：按段提交 HappyWan（一段一个任务，duration = `duration_opt(段时长)`）；`shot_status(id)`：段 SUCCESS → 下载 `segs_p{id}_g{NN}.mp4` → 按偏移切片 `shot_p{id}_s{NN}.mp4` → 镜头 done，返回加 `segs / seg_counts`；`estimate_cost` 按段计价（`segs[] / total_sec / total_cost / pending_cost`）
- **UI**：④ `#sb-audience` `#sb-persona` `#sb-selling`；⑤ 每行 `[data-sb-tts-clear]` 清除按钮 + `#btn-sb-tts-clear-all`；⑥ `renderSbVideo` 改成段卡片 `.sb-seg`（提示词 `details.sb-seg__prompt` 可展开、引用素材缩略图 `.sb-seg__refs img`、段内逐镜成片 `.sb-seg__clip video`、`[data-sb-regen]` = seg_no）
- **`delete_project`** 同时删 `ext_talk_studio_segs` 行

## v0.30.1 · 段提示词就地编辑 + LLM 优化（去掉「预览提示词」独立按钮）

- **UI**：删掉「预览提示词」按钮 `#btn-sb-preview` 与 `#sb-prompt-box`；改为**每段卡片内** `<details class="sb-seg__prompt">` 展开即可查看 / 修改：
  - `<textarea class="sb-seg__prompt-edit" data-sb-prompt-text="N">`（随内容自动长高，rows 8~40）
  - 工具条：优化要求输入 `[data-sb-prompt-ins]` + 「重建模板稿」`[data-sb-prompt-build]` + 「保存修改」`[data-sb-prompt-save]` + 「LLM 优化」`[data-sb-prompt-opt]` + 状态 `[data-sb-prompt-status]`
  - 摘要里显示来源 `.sb-seg__src`：未生成 / 模板 / 手动改过 / LLM 优化；展开状态 `sbPromptOpen` 在重渲染（轮询、openProject）后保留，切项目清空
  - **展开空提示词会自动建模板稿**（`toggle` 捕获监听 → `seg_prompt(mode="build")`）
- **新工具 `talk_studio__seg_prompt`**（id, seg_no, mode, prompt, instruction）→ **58 个工具**：
  - `mode=build`：按段内镜头重建模板稿（不调 LLM）→ `prompt_source=template`
  - `mode=save`：保存手改稿 → `prompt_source=manual`（不合规只提醒、仍保存）
  - `mode=optimize`：把当前稿（传了 prompt 用它，否则已保存的；都没有先建模板稿）交 `shot_prompt_writer` LLM 优化（`instruction` = 优化要求）；校验不过（六段 / 台词「」逐字 / 声音设定）报错且**不改库**，通过 → `prompt_source=llm`
  - 写 `segs.prompt` + 段内各镜 `shots.prompt`
- **`gen_shot_video`**：提交时**优先用已保存的 `segs.prompt`**（没有才现生成 `_sb_seg_prompt`）；`dry_run=1` 不再覆盖 `manual` / `llm` 稿（`force=1` 才重生成）
- **`set_storyboard_options`**：生成开关（use_ref_voice / gen_bgm / gen_sfx / character_id）真的变了 → 清空该项目各段已存提示词（返回 `cleared_prompts`），展开时重建模板稿
- 内部重构：`_sb_seg_shot_payload(seg)`（段内相对时间字段）、`_sb_llm_polish(seg, draft, …)`（模板稿 / 手改稿 → LLM 润色，可带优化要求）由 `_sb_seg_prompt` 与 `seg_prompt` 共用

## v0.30.2 · 提交生成时缺配音 → 自动用绑定音色补配音

- **问题**：点「提交生成」报「第 1 镜还没有配音：先调 talk_studio__gen_script_tts(...)」—— 明明角色已经绑了音色（贺杰音色），却要先手动跑一遍按镜配音。
- **`gen_shot_video` 新参数 `auto_tts`（默认 1）**：`use_ref_voice` 开着时，有台词但还没配音（`audio_file` 空）的镜头，**提交前自动调 `gen_script_tts(shot_idx=…)` 补配音**（音色优先级同 gen_script_tts：角色绑定音色 > 项目音色 > 默认音色）→ 回填 `audio_file/audio_dur` → 再拼段音频 / 提交；返回 `auto_tts` 说明（如「缺配音 7 镜 → 已自动用音色「贺杰音色」补配 7 镜」）。`auto_tts=0` 关掉（缺配音就报错）。
- **need_confirm 文案**：多一句「其中 N 镜有台词还没配音 → 确认后会自动用绑定音色补配音」。
- **UI**：⑤ 提示改成「没配音的镜头不用先配，⑥ 提交生成时会自动用绑定音色补配」；⑥ 点「提交生成」的确认框加「有 N 镜还没配音（idx…）→ 提交时会自动用绑定音色补配音」；确认后状态栏「正在用绑定音色自动补配音 N 镜，然后提交 M 段…」。
- **只补有台词的镜头**（`无人声` / dialogue 空 → 不配，段音频里留静音）；已有配音的镜头不重配；`use_ref_voice=0` 不补配音（音频1 静音）。

## v0.30.3 · HappyWan「音色参考」：音频1＝绑定音色的参考音频样本，模型按提示词「」念台词

- **问题**：v0.30.2 走的是「按镜 TTS → 拼段音频 → 音频1 当口播配音」，用户指出 HappyWan 官方支持**音色参考**：音频1 只需要是「音色样本」，台词写在提示词里由模型念出，不用先配好一整条台词。
- **官方口径**（《HappyWan 提示词指南》）：`「女主（@音频1 音色）说：『台词』」` + 「女主的说话音色参考 @音频1，不使用原台词、音乐或其他声音」。
- **`happywan.build_segment_prompt / build_shot_prompt` 新参数 `voice_ref / voice_name`**：
  - 【参考素材绑定】`- 音频1＝音色参考（「贺杰音色」的声音样本）：只参考说话音色（音高、共鸣、咬字质感），不使用音频1 的原台词、音乐或其他声音；本段台词一律以下方「」为准，由模型念出。`
  - 【概要】`口型与台词同步；台词用音频1 的音色念出。`；【声音设定】`人声：全部台词用音频1 的音色（贺杰音色）念出；…`
  - 【分镜设计】`画面中的人物用音频1 的音色说：「台词」` / `画外音旁白（说话人不在画面里）用音频1 的音色说：「台词」`
  - 【负向提示】加 `不要复述音频1 的原台词`
  - 段内全无台词时：`音频1＝音色参考（备用）…不要发声`
  - 不传 `voice_ref` → 旧「口播配音 / 口型与音频1 严格同步 / 用音频1 的声音说」写法一字不变（tts 兼容模式用）
- **`gen_shot_video`**：音频1 三种模式 `audio_mode`：
  - `voice_ref`（**默认**）：`use_ref_voice=1` 且 `voice_ref_src` 不为 `tts` → 上传**绑定音色的参考音频样本**（`ext_talk_studio_voices.ref_audio`，取音色同 gen_script_tts：角色绑定音色 > 项目音色 > 默认音色 > 最新音色）当音频1 → 提交提示词用音色参考稿；**不要求按镜配音、不自动 TTS、不给镜头写 audio_file**；返回 `audio_mode` / `voice_ref{voice_id,voice_name,file_name}`。
  - `tts`：`voice_ref_src=tts` → v0.30.2 旧路（缺配音自动补配音 → 拼段音频 → 口播配音稿）。
  - `silent`：`use_ref_voice=0` → 段长静音 wav。
  - 没有可用绑定音色 / 参考音频文件缺失 → 明确报错（提示去 ③ 绑音色或 ⑥ 改回「按镜配音」）。
  - need_confirm 文案多一句「音频1＝绑定音色「贺杰音色」的参考音频（HappyWan 音色参考：模型按提示词台词念，不用先配音）」。
- **`set_storyboard_options` 新参数 `voice_ref_src`**（`sample` 默认 / `tts`）：写 `gen_settings.voice_ref_src`；开关变化同样清空已存段提示词。
- **`seg_prompt`**：`voice_ref_src=sample` 时 build/optimize 都走音色参考稿（`_sb_prompt_ok` 加 `voice_ref`：音色参考稿必须写到「音色」）；`tts` 时回到口播配音稿。
- **shot_prompt_writer SKILL**：说明「用音频1 的声音说」（口播配音）与「用音频1 的音色说」（音色参考）两种写法不能互改，音色参考稿要保留「不使用音频1 的原台词」「不要复述音频1 的原台词」。
- **UI**：⑥ 新增「音色参考来源」下拉 `#sb-opt-voice-src`（`sample` 绑定音色样本（音色参考 · 模型按台词念，不用先配音）/ `tts` 按镜配音（TTS wav 拼成音频1）），改动即 `set_storyboard_options(voice_ref_src=…)`；「参考音色」勾选框文案改「参考音色（音频1；关 = 音频1 静音、本镜无台词）」；⑤/⑥ 提示改成音色参考口径。
- 工具数不变：58。

## v0.30.4 · 修复：RunningHub 成功但插件显示失败（段视频切片 `subprocess` 未导入）

- **现象**：项目 23 第 1 段 HappyWan 提交成功、RunningHub 上也 SUCCESS，插件里 2 镜都变成 `failed`，error = `段视频切片失败：name 'subprocess' is not defined`。
- **原因**：v0.30.0 的 `_sb_cut_clip`（段视频按镜头偏移切 `shot_p{id}_s{NN}.mp4`）调用 `subprocess.run(...)`，而 `actions.py` 顶层没有 `import subprocess`（文件里其它地方都是函数内 `import subprocess as _sp`）→ `shot_status` 下载完段视频后一切片就抛 `NameError`，被 catch 后写 `state=failed`。单测里 RunningHub 都是打桩，切片没真跑过，所以 v0.30.0–0.30.3 都没暴露。
- **修复**：`actions.py` 顶层加 `import subprocess`。之后 `shot_status` 对 failed 的段会重新查询 RunningHub（SUCCESS）→ 重新下载 → 重新切片 → 两镜 `done`，**不重新提交、不重复扣费**。
- **回归**（`scripts/test_v0304_backend.py`，15 项）：
  - symtable 静态扫 `actions.py` 未定义全局名 = 0（以后这类漏 import 能被扫出来）；
  - 真 ffmpeg 生成 6s 480x854 测试段视频 → `_sb_cut_clip(0s,3.0)` = 3.000s、`_sb_cut_clip(3s,2.5)` = 2.500s、都带音轨；源文件不存在 → `RuntimeError「段视频切片失败：…」`；
  - `shot_status` 全链路（打桩 rh_query/rh_download）：坏文件 → 镜头 failed「段视频切片失败」；换好文件再查 → 两镜 done、`shot_p{id}_s01/s02.mp4` 3.000s / 2.500s；段 done；已 done 的段不再查 RunningHub。
- 项目 23 现状：第 1 段（镜头 1–2）已 `done`，`shot_p23_s01.mp4` 3.0s / `shot_p23_s02.mp4` 2.5s（480x854，h264+aac），其余 4 段 / 7 镜 pending。

## v0.30.5 · 修复：HappyWan 提交把 app demo 的 9 张示例图一起发了（只覆盖了 图01）

- **现象**：核对第 1 段（项目 23）发往 RunningHub 的请求：`LoadImage` 图01..图10 全有值 —— 图01 = `api/24745d61…jpg`（我们的参考板 ✓），**图02..图10 = `openapi/347bb1c2…` 等 9 张不是我们的文件**。
- **原因**：`apiCallDemo` 返回的 nodeInfoList 自带 app 作者的 demo 默认值：`LoadImage` 图01..图10 十张示例图（`openapi/...`）。`rh_app_submit` 只覆盖 `overrides` 里列出的节点（2=图01 / 6=音频01 / 8 / 1 / 100 / 101），其余 9 个 `LoadImage` 的 demo 默认值原样带进每次提交（v0.26 起的 HappyWan 提交都受影响）。提示词只绑定了「图1 是素材参考板」，模型却收到 10 张图。
- **修复**：`services.rh_app_submit` —— 未被 `overrides` 覆盖的 `LoadImage` / `LoadVideo` / `LoadAudio` 节点一律清空（`LoadImage` → `""`，`LoadVideo` / `LoadAudio` → `"None"`，与 apiCallDemo 的空槽写法一致）；显式覆盖（含 `@file:` 上传）照旧。
- **核对结论（音频没问题）**：`LoadAudio` 音频01（node 6）= `api/1976b323….mp3`，sha256 == `uploads/音色.mp3` ✓（= 贺杰音色的 `ref_audio`，角色四视图绑的 voice_id 也是这个音色）；node 1 = 6 / 480p / 9:16 / reference / mp4 / watermark false / skip_error false ✓；node 100 提示词补全 false、node 101 生成原声 true ✓；node 8 = 第 1 段 LLM 音色参考稿 ✓。请求里 `webappId` 显示 `…1000` 是浏览器 JS 浮点显示（>2^53），实际提交的是 Python int `2136051583078191106`（payload 单测断言精确值）。
- **单测** `scripts/test_v0305_payload.py`（23 项，拦 `_rh_http` 看 payload）：修复后 LoadImage 只有 node 2 = board_g01.jpg、图02..图50 全空；LoadAudio 只有 node 6 = 音色.mp3、其余 None；LoadVideo 全 None；@file: 覆盖先上传再写入；显式覆盖空串保持空；只覆盖提示词时 50 个 LoadImage 全空。
- 注意：第 1 段（镜头 1–2）是修复前提交的（带了 9 张 demo 示例图）；如需重做，`gen_shot_video(id=23, seg_no=1, force=1, confirm=1)`（480p 6 秒 ≈ 2.28 元）。

## v0.30.6 · 拆段修正（≤30 秒 = 1 段）+ 官方 @图N/@音频1 引用 + 多参考图直传

- **问题**（项目 23「实拍demo」30 秒 / 9 镜 / 4 场景 / 5 张场景图）：`_sb_seg_plan` 按「场景变就分段 + ≤5 镜 + ≤30 秒」三条切 → 30 秒被切 5 段（[1,2]/[3,4]/[5,6]/[7]/[8,9]）；素材只 5 张，被拆到多段里反复当锚点（m:40 段2+段4、m:45 段1+段5、m:41 段3+段5）→ 多段独立生成大量重复镜头。
- **拆段**：`_sb_seg_plan` 默认只看时长——`int(段时长+0.999) ≤ int(max_sec)` 内尽量并成一段（30 秒 = 1 段 1 次生成）；`sb_seg_max_shots` 默认 `0`（不限）、`sb_seg_group_by_scene` 默认 `0`（不按场景切）；老库 `ensure_seed` 一次性迁移（5→0 / 1→0，标记 `sb_seg_defaults_0306`）。>30 秒必须拆多段时 DP 在「段数最少」切法里选**相邻段共用参考素材最少**（素材池去重约束）。项目 23 → 1 段 [1..9] 30s。
- **多参考图直传**：`happywan.IMAGE_NODE_IDS`（图01=2 / 图02=9 / 图03=13 … 图50=60，同 `input/happywan_schema.json`）+ `submit_overrides(image_names=[…])`；`gen_shot_video` 把段内参考图逐张 `rh_app_upload` → 按顺序写 LoadImage 图01..图N（不再 `make_ref_board` 拼参考板）；`_sb_seg_refs` 场景图去重全部保留（不再截 2 张）。
- **官方 @ 引用**（HappyWan 视频生成 Prompt 指南）：`@图1..@图N` / `@音频1` 按上传顺序编号；【参考素材绑定】`@图1＝「…」：…；参考它的…`；【分镜设计】每镜 `镜头N（参考 @图1、@图6）｜…`（`_sb_seg_shot_payload.ref_tags` = 本镜 ref_materials 的 @图N + 出镜口播镜的角色 @图N）；音色参考 `画面中的人物（@音频1 音色）说：「…」` / `画外音旁白（说话人不在画面里）用 @音频1 的音色说：「…」`；`@音频1＝音色参考…不使用 @音频1 的原台词…`；tts 模式 `@音频1＝口播配音`、`用 @音频1 的声音说`；口播 `build_prompt` 同步 @ 写法。
- **提示词校验 / 技能**：`_sb_prompt_ok` 长度 2600 → 6000（9 镜 30 秒模板约 3.1k 字），有参考音色时要求 `@音频1`、并校验每个 `@图N` 仍在稿里；`shot_prompt_writer` 2.1.0（官方 @ 语法 / ref_tags 逐镜照抄 / 同图多镜要换构图）；【整体设定】【负向提示】加防重复镜头约束。
- **UI**：⑥ 提示改「≤30 秒整段 1 次生成；>30 秒才拆」；③ 角色图说明改「参考图之一（@图N）」。
