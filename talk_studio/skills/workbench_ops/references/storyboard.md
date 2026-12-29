# 分镜模式（storyboard）· 配方与上线状态

> **状态（v0.27.0）**：**全链路已上线**——① 素材视觉分析（`analyze_materials`）、② 分镜脚本（`gen_script` / `update_script` / `list_shots`）、③ 按镜配音（`gen_script_tts`）、④ 逐镜 HappyWan 生成（`estimate_cost` / `gen_shot_video` / `shot_status`）、⑤ 成片拼接（`assemble_storyboard`）+ 质检（`qa_report`）。
> 规则：对应工具只有出现在你的工具列表里才可用；**禁止编造调用**。

## 目标链路（对齐 Eli 视频里的 8 步）

```
实拍照片(多张) + 声音样本
  → ① 素材视觉分析（素材卡）          ✅ v0.23.0
  → ② 分镜脚本（场景结构 + 逐秒镜头 + 参考图绑定 + 台词 + 发声窗口）  ✅ v0.24.0
  → ③ 按镜配音（克隆音色，每镜独立 wav）          ✅ v0.25.0
  → ④ 逐镜 HappyWan 参考生视频（每镜：参考图 1~2 张 + 该镜配音 + 六段提示词）  ✅ v0.26.0
  → ⑤ 拼接 + 逐镜字幕 + 可选 BGM → 质检（qa_report）→ 交付   ✅ v0.27.0
```

## v0.29.0 通道化：场景素材 / 角色 / 音色 / BGM 独立通道 + 生成开关

- **素材通道 `materials.channel`**：`scene` 场景照片（`add_material` 图片默认；只有它做素材卡 / 进 `ref_materials`）、`character` 角色图（四视图 / 形象照，逐镜参考板右格，`voice_id` 绑定克隆音色）、`bgm` BGM 音频（拼接成片混入，`projects.bgm_material_id`）。`channel=''` 的旧图片视同 scene；`bgm` 音频不进 `ref_voice` 候选。
- **通道操作**：`add_material(id, file, kind, name, channel="character"|"bgm")`、`update_material(id, material_id, channel=…, voice_id=…, name=…)`（改通道 / 绑定音色；移出 scene 会清素材卡）、`set_storyboard_options(id, use_ref_voice=…, gen_bgm=…, gen_sfx=…, character_id=…, bgm_material_id=…)`。
- **角色 ↔ 音色绑定**：`update_material(voice_id=<list_voices 的 voice_id>)`。`gen_script_tts` 配音优先级：显式 `voice_id` > 角色绑定音色 > `projects.voice_id` > 默认音色。音色本身用 `enroll_voice(name, audio_file)` 上传参考音频克隆（工作台 ③ 通道）。
- **生成开关**（`projects.gen_settings`，默认全开）：`use_ref_voice=0` → 音频1 静音、本镜无台词（不要求配音）；`gen_bgm=0` → 提示词「本段不要配乐」；`gen_sfx=0` → 不要音效 / 环境底音。
- **角色进提示词**：有 character → 每镜参考板 左格＝场景图第 1 张 / 右格＝角色四视图，`【参考素材绑定】` 写「右格＝「角色设定图「名字」」…参考它的五官、发型、服装与配饰（不参考它自己的背景）」；`gen_script` 用户消息带「出镜角色：名字（m:xx，绑定音色：…）」。
- **提示词展示**：`gen_shot_video(dry_run=1)` 的每镜提示词也写回 `shots.prompt`（工作台 ⑥ 每镜下方 `<details>提示词 prompt</details>` 可展开看）。

## v0.30.0 爆款口播提示词 v2 + 清除配音 + 智能拆段生成任务

- **提示词 v2**（`llm_skills/script_director/SKILL.md` 2.0.0，温度 0.7→0.5）：口播是对一个人说话，不是给画面配字幕；好台词 4 判据（说给人听 / 有信息增量 / 有情绪反差 / 值得转述，都不占 → `speaker=无人声`、`dialogue=""`）；6 型钩子 + `angle / hook_type / hook_line`；正例 10 句 + 反例（项目 23 的 10 句，三宗罪）；输出前自检 8 条。
- **`gen_script` 新参数**：`audience`（目标人群）/ `persona`（账号人设）/ `selling_point`（主推点）。`_sb_user_msg` 加「素材卡之外一律没有」红线 + 餐饮常识卡（纸杯≠外带、磨豆机≠现磨…）+ 看点标注。
- **程序质检 `storyboard.normalize_script(…, material_texts=…)`**：
  - error：`claim_not_in_source`（素材卡没有的经营事实：外带 / 带走 / 现磨 / 现打 / 现烤 / 座位 / 优惠 / 人均…）、`absolute_term`、`hook_banned_opening`（先别 / 今天 / 大家好 / 街边…）、`hook_too_long`（首镜 >12 字）
  - warning：`dialogue_echoes_evidence`（台词复述画面）、`dialogue_visual_words`、`sentence_too_long`（>14 字）、`rhyme_couplet`、`parallel_repeat`、`no_audience`（全片没「你/我/咱」）、`evidence_weak`（`[B0x] 交代/展示…`）、`number_not_in_source`、`dialogue_dense`（> 时长×3.0 字）、`vessel_conflict`
  - `dialogue_limit` 4.5 → **3.5 字/秒**
- **`clear_script_tts(id, shot_idx="")`**（新工具，57 个）：清 shots.audio_file / audio_dur 并删掉不再引用的 `downloads/sb_p{id}_s*.wav`；UI ⑤ 每行有「清除」按钮 `[data-sb-tts-clear]`，行上方「清空全部配音」`#btn-sb-tts-clear-all`。
- **智能拆段生成任务（新表 `ext_talk_studio_segs`）**：相邻镜头自动分组，一段 = 1~N 个连续镜头（≤30 秒、≤5 镜，场景变了就分段；设置 `sb_seg_max_sec` / `sb_seg_max_shots` / `sb_seg_group_by_scene`）。段状态由段内镜头派生，不落库；每次读项目都按当前镜头对账（`_segs_for` 在 `get_project` 的 `project.segs[]`）。
- **段提示词** `happywan.build_segment_prompt`：六段公式多镜版（【分镜设计】每镜一行、段内相对时间码，BGM 尾句只加最后一行）；参考板 = 段内场景图（≤2 张）+ 角色四视图；`_sb_seg_prompt` = 模板 → `shot_prompt_writer` 2.0.0（多镜）LLM 润色 → `_sb_prompt_ok` 校验（每句台词「」逐字）→ 不过回模板。
- **段音频** `_sb_seg_audio`：按段内偏移把各镜 `sb_p{id}_s{NN}.wav` 的 PCM 拼进一条 24k 单声道 wav → 音频1（use_ref_voice=0 → 段长静音）。
- **`gen_shot_video(id, seg_no="", …)`**：按**段**提交（一段一个 HappyWan 任务，duration = `duration_opt(段总时长)`）；`shot_idx` 仍可用（选含这些镜头的段）；`dry_run=1` 出每段提示词并写回 `segs.prompt` + `shots.prompt`；`confirm=1` 前先 `need_confirm` 报价（N 段 / 合计秒数 / 金额）。
- **`shot_status(id)`**：段 SUCCESS → 下载 `segs_p{id}_g{NN}.mp4` → 按段内偏移切出 `shot_p{id}_s{NN}.mp4`（ffmpeg 重编码）→ 该段镜头 done；FAILED → 段内镜头 failed。返回加 `segs[] / seg_counts`。
- **`estimate_cost(id)`**：按段计价（`Σ duration_opt(段时长) × 单价`），返回 `segs[] / total_sec / total_cost / pending_cost`。
- **UI**：④ 加 `#sb-audience` `#sb-persona` `#sb-selling`；⑥ `renderSbVideo` 改成**段卡片** `.sb-seg`（段号 · 镜号区间 · 时长 · 状态 · 只提交/重做这一段 · 引用素材缩略图 · 段内逐镜成片 · 可展开 `details.sb-seg__prompt`）；「算一下费用」文案按段；确认框「N 段 合计 M 秒 ≈ ¥X」。

### v0.30.1 段提示词就地编辑 + LLM 优化

- 工作台 ⑥ 每段卡片里 `<details class="sb-seg__prompt">` 展开就是提示词编辑器（textarea 自动长高）；展开空稿会自动建模板稿。
- 工具 `seg_prompt(id, seg_no, mode="build"|"save"|"optimize", prompt="", instruction="")`：build 重建模板稿；save 存手改稿（manual）；optimize 把当前稿交 shot_prompt_writer 优化（可带优化要求；校验不过报错不改库 → llm 稿）。
- `gen_shot_video` 提交时优先用已保存的 `segs.prompt`（不再每次都重新生成）；`dry_run=1` 也不覆盖 manual / llm 稿（force=1 才重生成）。
- `set_storyboard_options` 开关变了 → 清空各段已存提示词（`cleared_prompts`），展开时重建。
- 原「预览提示词」按钮 `#btn-sb-preview` / `#sb-prompt-box` 已移除（API 的 `gen_shot_video(dry_run=1)` 仍保留给 Agent 用）。

### v0.30.3 音色参考模式（默认）：音频1＝绑定音色的参考音频样本

- HappyWan 官方「音色参考」：音频1 只当音色样本（`音频1＝音色参考（「贺杰音色」的声音样本）：只参考说话音色…不使用音频1 的原台词…本段台词一律以下方「」为准，由模型念出`），台词写「用音频1 的音色说：「…」」，负向加「不要复述音频1 的原台词」。
- `gen_shot_video` 默认 `audio_mode=voice_ref`：上传 `uploads/<绑定音色 ref_audio>` 当音频1（音色同 gen_script_tts），**不用按镜配音、不自动 TTS**；`set_storyboard_options(voice_ref_src="tts")` 切回 v0.30.2 旧路（按镜 TTS → 拼段音频）；`use_ref_voice=0` → `silent`。
- 无可用音色 / 参考音频文件缺失 → 报错并提示去 ③ 绑音色或 ⑥ 改回「按镜配音」。

### v0.30.2 提交时自动补配音（绑定音色）

- `gen_shot_video(..., auto_tts=1)`（默认开）：`use_ref_voice` 开 + 有台词但 `audio_file` 空的镜头 → 提交前自动 `gen_script_tts(shot_idx=…)`（音色：角色绑定音色 > 项目音色 > 默认音色）→ 回填 → 拼段音频 → 提交。不用先手动按镜配音。
- `auto_tts=0`：保持旧行为（缺配音直接报错）。`无人声` / dialogue 空不配；`use_ref_voice=0` 不补配音。

## v0.30.6 拆段修正（≤30 秒 = 1 段）+ 官方 @图N / @音频1 引用 + 多参考图直传

- **问题（项目 23「实拍demo」30 秒 9 镜 4 场景）**：`_sb_seg_plan` 同时按「场景变就分段 / ≤5 镜 / ≤30 秒」三条切 → 30 秒被切成 5 段（[1,2]/[3,4]/[5,6]/[7]/[8,9]）。图片素材只有 5 张，被拆到多段里反复当锚点（m:40 段2+段4、m:45 段1+段5、m:41 段3+段5）→ 多段独立生成大量重复镜头。
- **拆段规则（v0.30.6）**：**只在总时长超过单段上限（`sb_seg_max_sec`=30 秒）时才拆**；`sb_seg_max_shots` 默认 `0`（不限）、`sb_seg_group_by_scene` 默认 `0`（不按场景切），旧库一次性迁移（5→0 / 1→0，标记 `sb_seg_defaults_0306`）。必须拆多段时用 DP 在「段数最少」的切法里选**相邻段共用参考素材最少**的切法（素材池去重约束）。项目 23 → 1 段 [1..9] 30s。
- **素材池去重（提示词内）**：同一段内场景图引用去重全部保留（`_sb_seg_refs` 不再截 2 张）；【整体设定】+【负向提示】写明「同一参考图用于多个镜头时，必须改变景别 / 机位 / 构图 / 动作，不得复刻同一画面；不要重复机位与构图」。
- **官方 @ 引用（HappyWan 视频生成 Prompt 指南）**：`@图1..@图N`、`@音频1` 按上传顺序编号；`_ref_line` 写 `@图N＝「…」：…；参考它的…`；【分镜设计】每镜 `镜头N（参考 @图1、@图6）｜…`（场景图 + 出镜口播镜的角色设定图）；音色参考写 `画面中的人物（@音频1 音色）说：「…」` / `画外音旁白（说话人不在画面里）用 @音频1 的音色说：「…」`；`@音频1＝音色参考…不使用 @音频1 的原台词…`；口播模式改 `@音频1＝口播配音` / `用 @音频1 的声音说`；口播数字人 `build_prompt` 同步改 @ 写法。
- **多参考图直传（不再拼参考板）**：`happywan.IMAGE_NODE_IDS`（图01=2、图02=9、图03=13…图50=60，同 `input/happywan_schema.json`）；`submit_overrides(image_names=[…])` 按顺序写 LoadImage 图01..图N；`gen_shot_video` 逐张 `rh_app_upload` 后直传（最多 50 张）；未传槽位仍由 `rh_app_submit` 清空（v0.30.5）。
- **校验 / 技能**：`_sb_prompt_ok` 长度 2600 → 6000（9 镜 30 秒模板约 3.1k 字）；要求 `@音频1`（用参考音色时）和每个 `@图N` 都还在稿里；`shot_prompt_writer` 2.1.0 明确官方 @ 语法、`ref_tags` 逐镜照抄、同图多镜要换构图。
- **UI**：⑥ 提示文案改「≤30 秒整段 1 次生成；>30 秒才拆」；③ 角色图说明改「参考图之一（@图N）」。

## 已上线 ①：素材视觉分析（v0.23.0）

```
create_project(title="…", mode="storyboard")            # 建分镜项目
add_material(id, file="门头.jpg") × N                    # 实拍照片登记进项目（uploads 里的文件名）
analyze_materials(id)                                    # 逐张 → 素材卡（material_ids="m:3,4" 只分析部分；force=1 重分析）
```
返回 `data.cards[]`：`material_id / file_name / role / width / height / analysis{caption, description, subjects, scene, light, text_in_image, usable_as, suggested_role, quality}`。
- 已有分析的图片默认跳过（缓存，`cached` 计数）；失败的看 `data.errors[]`。
- 讲给用户听：每张图「一句话看点 + 能拿来干嘛（first_frame 开场 / ref 参考图 / empty_shot 空镜 / detail 特写 / proof 证据）+ 画面上有什么字」。
- 项目里没有图片素材 → 先 `add_material`（file 必须是 uploads 里的文件名）。

## 已上线 ②：分镜脚本（v0.24.0）

```
gen_script(id, duration=15, extra="")            # 素材卡 + 目标时长 → script_json + shots 行
list_shots(id)                                   # 看全部镜头（也随 get_project 的 shots 返回）
update_script(id, shot_idx=3, patch={"dialogue": "…", "dur": 3.0, "ref_materials": ["m:18"]})
update_script(id, script_json="…")               # 整份替换（会重新校验）
```
- **`gen_script` 返回**：`data.script`（title / total_sec / aspect / structure / shots[]）、`data.shots`（带 state 的镜头行）、`data.warnings`（已自动修正的小问题）、`data.attempts`（模型调用次数，含 critic 修复）。
  - 生成走 `llm_skills/script_director` → 程序校验（`storyboard.normalize_script`）→ 不过就回灌 `script_critic` 修，最多 2 轮 → 还不过返回 `script_invalid` + 错误列表。
  - 校验规则：Σ 时长 = 目标；单镜 ∈ [1.5, 10] 秒（`sb_min_shot_sec` / `sb_max_shot_sec`）；`t0/t1` 连续从 0；`ref_materials` 只能用已分析的图片素材 id（`m:N`），每镜 1~2 张；`ref_voice` 只能是项目音频素材 id；台词字数（不含标点）≤ 该镜时长 × 4.5。
  - 默认时长 = 设置 `sb_duration`（15 秒）；`duration` 可传 3~120。
- **`update_script` patch 可改**：`dialogue` / `speaker` / `ref_materials` / `ref_voice` / `dur` / `shot_size` / `camera` / `action` / `evidence` / `light` / `performance` / `sfx` / `scene_name`。
  - 改 `dur` 会把后面镜头的时间轴整体顺延（总时长随之变化）；改台词会校验字数上限，超了会报错（提示删字或先加 `dur`）。
  - 任何改动 → 该镜 `state=pending`（视频失效，task/file 清空）；改台词/说话人/音色还会清空该镜的 `audio_file`。
  - 返回 `data.audio_dirty`（True = 该镜配音要重做）。
- **讲给用户听**：报「X 镜 / Y 秒」+ 每镜一句话（时间、场景、内容、台词）+ 哪些镜头用了哪张素材图。

## 已上线 ③：按镜配音（v0.25.0）

```
gen_script_tts(id)                                   # 全部有台词的镜头逐镜合成 → 每镜一条 wav
gen_script_tts(id, shot_idx=3)                       # 只配第 3 镜（"3,4" 可多镜）
gen_script_tts(id, shot_idx=3, force=1)              # 已有配音也重配
gen_script_tts(id, retime=1)                         # 按每镜配音实际时长重排 t0/t1（total_sec 更新）
```
- 音色：`voice_id` 留空 → 项目 `voice_id` → 默认音色（`list_voices` 的 is_default）；`tone`（none/natural/lively/calm/warm）、`speech_rate` 留空用项目上次 / 设置默认；`model` 同家族可换。
- 语音文件：`downloads/sb_p{id}_s{序号}.wav`，写回 `shots.audio_file` / `audio_dur`。
- 已有 `audio_file` 的镜头默认跳过（`skipped[].reason="cached"`）；`无台词` 的镜头跳过（`no_dialogue`）。
- **告警** `data.warnings[]`：`code=over`（配音比镜头时长长 → `update_script(shot_idx=…, patch={"dur": …})` 或删台词）；`code=under`（配音比镜头短 0.8s 以上 → 尾部静音，可缩短 dur 或加台词）。
- `retime=1`：把每镜时长改成它的配音时长（无配音的镜头保持原时长）、`t0/t1` 顺延、`script.total_sec` 更新。
- `gen_script` 重新生成 / `update_script(script_json=…)` 整份替换后，旧按镜 wav 自动清掉（`_sb_purge_audio`）。

## 已上线 ④：逐镜 HappyWan 生成（v0.26.0）

```
estimate_cost(id, resolution="480p")                     # 只估费用，不扣钱
gen_shot_video(id, dry_run=1)                            # 只出每镜提示词（不提交、不扣费）——给用户看
gen_shot_video(id, confirm=1)                            # 提交全部未完成镜头（要用户先确认！）
gen_shot_video(id, shot_idx=3, confirm=1, force=1)       # 只重做第 3 镜
shot_status(id)                                          # 查进度 → 下载 shot_p{id}_s{NN}.mp4 → state=done
```
- **计费门（硬门）**：`gen_shot_video` 不带 `confirm=1` 只会返回 `need_confirm` + 预估（本次 N 镜 ≈ X 元）。把预估报给用户、等点头，再带 `confirm=1` 调。单价：HappyWan 480p ≈0.38 元/秒、720p ≈0.75（默认跟设置 `happywan_resolution`，默认 480p）；每镜按 `ceil(时长)` 取整秒计费（2.5s → 3 秒）。例：6 镜 15 秒 ≈ 6.46 元。
- `shot_idx` 留空 = 全部「未完成」镜头（`pending` 才提交；`queued/running/done` 跳过）；`force=1` 连已完成/生成中的也重做。
- 提交前自动检查：有台词的镜头必须已有配音（否则报错让先 `gen_script_tts`）；参考图必须存在且已做视觉分析。
- 参考图（v0.30.6）：按上传顺序直传 LoadImage 图01..图N（不再拼参考板），提示词按官方指南写 `@图1..@图N`；单张 → `@图1`。
- 无人声镜头（无台词）→ 自动生成等长静音 wav 当音频1（提示词写「本镜无台词」）。
- 提示词：模板初稿（`happywan.build_shot_prompt`，HappyWan 高级公式六段 + 官方 `@图N` / `@音频1` 引用）→ `shot_prompt_writer` LLM 润色 → 合规校验（六段齐全 / 台词「」逐字 / `@图N` `@音频1` 引用都在 / BGM 行在 / 画外音镜不写「不要旁白解说」）→ 不过回模板。`prompt_extra` 追加到提示词末尾。
- 提交参数：HappyWan AI 应用 `2136051583078191106`（图01..图N→LoadImage 节点 2 / 9 / 13..60 / 音频1→节点6 / 提示词→节点8 / duration·resolution·aspect→节点1）；`duration = ceil(段/镜时长)`（2~30）。
- 每镜状态 `shots[].state`：`pending → queued → running → done / failed`；`file_name` = `shot_p{id}_s{NN}.mp4`（downloads 下），`duration` = 实际视频时长；`error` = 失败原因。
- `shot_status`: 每镜仍在 queued/running 的查 RunningHub；SUCCESS → 下载；FAILED → state=failed；**全部镜头 done → `all_done=true`**。
- 讲给用户听：几镜提交、多久、多少钱；查进度时报「done / running / failed 各几个」；失败镜用 `gen_shot_video(id, shot_idx=N, confirm=1, force=1)` 重做。

## 已上线 ⑤：成片拼接（v0.27.0）

```
assemble_storyboard(id)                              # 按镜头顺序拼接 + 逐镜字幕 → storyboard_p{id}.mp4
assemble_storyboard(id, bgm="m:12", bgm_vol=0.12)    # 额外叠一条 BGM（默认不加：每镜音频自带 HappyWan 的 BGM）
assemble_storyboard(id, title_text="…", ending_text="…")   # 可选片头标题 / 收尾大字
qa_report(id)                                        # 成片质检（长停顿 / 响度 / 字幕 CER / 抽帧拼图）→ qa_json
```
- **前提**：全部镜头 `state=done` 且文件在 `downloads/shot_p{id}_s{NN}.mp4`；有镜没生成好 → 报 `shots_not_ready` 并列出缺哪几镜（先 `shot_status` 查 / `gen_shot_video(shot_idx=…, confirm=1)` 补）。
- **拼接**：按 `idx` 顺序，每镜**裁到脚本时长 `t1−t0`**（HappyWan 按 `ceil` 生成会多零点几秒，裁掉）；镜头比脚本时长短 → 冻最后一帧补齐；没音轨 → 垫静音；分辨率不同 → 等比缩放 + 补边；统一 fps（`auto_edit_fps`，默认 30）与 48k 立体声。
- **逐镜字幕**：每镜 `dialogue`（去【】语气标记）→ 按 `max_chars` 切条（默认 14）；字幕窗口落在本镜 `[t0, t1]`：起点 `t0+0.06`，有 `audio_dur` 就压实到「配音时长 + 0.12s」，没有就铺满整镜；多条时按字数比例分配。
  - **字号按画幅宽度等比缩放**：`sub_size × 宽/1080`（480p 竖屏 58 → 26 号），描边同比例；`max_chars` 同时受 `宽×0.92/字号` 约束 —— 不缩会左右出画。
  - 字幕样式沿用项目 `edit_style`（`sub_color` / `sub_y` 默认 72% / 字体微软雅黑）。
- **BGM**：`bgm` 不传 = 沿用项目 `bgm_material_id`（没设就不加）；`""` / `"none"` = 不加；`"m:<素材id>"` / 文件名 / 绝对路径 = 额外 `amix` 一条配乐（淡入 2s / 淡出 3.4s，音量 `bgm_vol` 默认 `auto_edit_bgm_vol`=0.12）。**分镜每镜的 HappyWan 音频自带 BGM/环境声，通常不用再叠**。
- **产物**：`downloads/storyboard_p{id}.mp4` + `downloads/storyboard_p{id}.srt`；回写项目 `edit_file` / `subtitle_file` / `subtitle_json` / `edit_style`；登记成片版本 `kind=edit`、`label` 默认「分镜成片」（`overwrite` 原地覆盖，同项目只有一条）、默认设为最终成品（`set_final=0` 可关）；`_runtime/p{id}/` 留 `sb_concat.mp4`（拼接中间片）、`sb.ass`。
- **返回**：`data.file_name`、`data.plan`（duration / fps / crf / shots[] / subs / sub_size / max_chars / bgm / bgm_vol / title / ending）、`data.project`（含 outputs / final_url）。
- **耗时**：480p 11.5s 的 4 镜成片约 2s（两道 libx264：拼接 crf16 → 字幕+BGM crf20）。
- 讲给用户听：几镜、多长、几条字幕、有没有加 BGM；成片在「成片版本」里（最终成品）。

## 引擎

- 只用 **HappyWan**（RunningHub AI 应用 `2136051583078191106`，参考图 + 参考音频 + HappyWan 高级公式提示词，单段 ≤30 秒，默认 480p ≈0.38 元/秒）。
- Seedance 未接入（2026-12-27 用户确认移除）。

## 分镜脚本硬规则（已写进 llm_skills/script_director，程序在 storyboard.py 复核）

1. Σ 镜头时长 = 目标时长；每镜 1.5 ~ 10 秒。
2. 每镜 `ref_materials` 只能引用素材卡里存在的 id（`m:N`），1~2 张。
3. 每镜必须有：景别/角度、运镜、画面与动作、信息任务（`[B0x]` 编号唯一）、光线、说话人、台词、表演；`sfx` 可空。
4. 台词字数 ≤ 镜头时长 × 3.5（不含标点）；单句 ≤14 字；首镜 ≤12 字；`speaker=无人声` 时台词必须为空。
   4b. v0.30.0 文案质检：禁绝对化用语 / 禁写素材卡之外的经营事实（纸杯≠外带、磨豆机≠现磨、窗框≠有座）/ 禁描写式开场 / 台词不复述画面 / 不押韵对仗 / 全片要有「你」。
5. 不编造素材卡里没有的事实；店名/品牌只能在 `text_in_image` 出现时照抄。

## 与口播模式的差别（一句话）

| | 口播模式 | 分镜模式 |
|---|---|---|
| 输入 | 一篇文案 + 1 张人物图 | 一堆实拍图 + 声音样本 |
| 文案来源 | 改写 / 提取 / 人写 | LLM 看图写分镜脚本 |
| 视频生成 | 整段音频 → 数字人（1 张图） | 逐镜 → 参考生视频（每镜多张参考图） |
| 最小单元 | 项目 | 镜头（shots） |
| 返工粒度 | 整片 | 单镜（`update_script(shot_idx=…)`） |
