# 06-acceptance · 验收清单

> Desktop 会用这个清单逐项核对。CLI write 轮结束时也要逐项自检。

## 必须通过（硬）

1. `python -c "import ast; [ast.parse(open(f,encoding='utf-8').read()) for f in [...]]"` — 10 个 .py 全部语法 OK。
2. `import actions`（在 venv 下，sys.path 加 Desktop 根 + 插件目录）成功；`config.json` 是合法 JSON，`version` 为 `0.27.1` 或 `0.28.0`（bump 一次），`len(mcp_tools) == 54`，每个 `action` 都在 `actions` 模块里存在。
3. `actions.py` 顶层 def **无重名**（`delete_project` 只能剩 1 个）。
4. `delete_project` 生效版本清理 5 张表：`ext_talk_studio_projects / tasks / materials / outputs / shots`（可用 sqlite 临时库验证：插 5 表各 1 行 → 调 delete_project → 5 表该 project_id 均为 0 行）。
5. 没有因清理而死调用：全 .py 文中，每个被删函数名 0 次引用（除了要删的 def 自身）。
6. 未使用 import 已清（`timeline.os` / `timeline.tempfile` / `local_dh.time`）。
7. 公共契约不变：54 个 tool 名称 / action 名不变；现有参数不删（只许可选新增）。
8. 没有新增依赖。
9. 未引入大片重排（diff 应当集中在改动的函数附近）。

## 应该通过（软）

10. README.md 加一条本次修复条目（版本号写清楚）；若改了工具描述 / 文档事实，同步 `skills/workbench_ops/references/*.md`。
11. 代码里没有新增 `TODO`；不要留调试 print。
12. 自检脚本（可选）：`chat/` 外的临时测试脚本用后删除。

## 非目标确认

- 未改 `chat/**`
- 未动 `_backup_v0211/`、`*.bak_comfy`
- 未调用 RunningHub / 百炼（无网络付费调用）
- 未改 `D:\DesktopAgent\data\extensions\talk_studio\**`

---

## 验收结果（Desktop，2026-12-27）

> 注：cursor write 轮（Grok）跑了 ~104 次工具调用后 vendor stream 空闲 90s 被 runner 终止（exit=1），**未完成 `timeline.synth_guzheng` 的删除**；Desktop 复核 diff 后补齐（删 timeline.py 原 L340–L458 整段 119 行）。
> 其余 11 项全部由 cursor 落地。以下为 Desktop 逐条复验结果（脚本 `scripts/acceptance_check.py`）。

| # | 项 | 结果 |
|---|---|---|
| 1 | 10 个 .py ast.parse | ✅ 10/10 |
| 2 | config.json 合法 / version=0.27.1 / mcp_tools=54 | ✅ 0.27.1, 54 |
| 3 | 54 个 action 都能在 actions 模块找到 | ✅ missing=[] |
| 4 | actions.py 顶层 def 无重名（delete_project 只 1 处） | ✅ 无 dup |
| 5 | 被删符号全仓 0 引用 | ✅ `_output_brief` 0 / `tts_models_for` 0 / `_fix_wav_header` 0 / `audio_duration_any` 0 / `QWEN_TTS_MODELS` 0 / `MARKER_HELP` 0 / `synth_guzheng` 0 / `runtime_status` 0 / timeline `def probe_video` 0 |
| 6 | 未用 import 已清 | ✅ timeline 只剩 `import subprocess`（json/math/os/tempfile/wave 随删函数一起去）；local_dh 无 `import time`；services 无 `import copy` |
| 7 | `_invalidate_downstream` 含 video_chunks / timeline_json；rewrite/humanize 调用；tts 清 video_file/video_chunks | ✅ 三处均确认；tts 的 UPDATE 8 个占位符与实参对齐（内存 sqlite 实跑 OK） |
| 8 | gen_shot_video 失败分支 continue | ✅ 循环内 `break` 0 处 |
| 9 | `_project_view` est_cost 用 `_est_price_per_sec` | ✅ happywan 480p→0.38 / 720p→0.75 / local_comfyui→0.0 / runninghub→0.055；app.js「视频约 ¥」 |
| 10 | 临时 DB：delete_project 清 5 表 | ✅ 4 张子表 + projects 行都 0 |
| 11 | 临时 DB：update_project 文案变更 → 清空含 video_chunks/timeline_json；文案不变 → 不清 | ✅ invalidated True → 字段全空；同文案 → False，audio_file 保留 |
| 12 | 真实库只读冒烟 | ✅ list_projects / get_project(11) / get_settings / list_voices 正常；项目 11 est_cost 25.61（67.4s × 0.38） |
| 13 | 未改 chat/**（除本文件）、_backup_v0211、*.bak_comfy、schema.sql、数据目录 | ✅ |
| 14 | 无新依赖、无工具名/现有参数改动 | ✅（config 只加可选 mode / happywan_price_*） |

---

## v0.28.0 验收结果（实拍分镜工作台 UI，2026-12-27，Desktop）

| 轮次 | 结果 | 证据 |
|---|---|---|
| T003 write（模式切换 + ① 导入素材 + ② 素材分析） | ✅ exit=0 | `#new-project-mode` / `#project-mode-badge` / 6 个 `data-sb` 占位 / `applyProjectMode` / `renderSbMaterials` / `renderSbCards` + 上传/删除/分析事件 |
| T004 write（③ 分镜脚本 + ④ 按镜配音） | ✅ exit=0 | `#sb-step-3` / `#sb-step-4` 控件、`renderSbShots`（镜头卡 + 行内编辑）、`renderSbTts`、`btn-sb-gen-script` / `btn-sb-tts-all` / `data-sb-edit/save/cancel/tts` |
| T005 write（⑤ 逐镜生成 + ⑥ 拼接成片 + 质检 + 收尾） | ✅ exit=0 | `#sb-step-5` / `#sb-step-6`、`renderSbVideo` / `renderSbFinal` / `startSbPolling` / `stopSbPolling`、`btn-sb-quote/preview/generate/refresh`、`data-sb-regen`、`btn-sb-assemble`、`btn-sb-qa`；config 0.28.0；README v0.28.0 |

静态检查（`scripts/ui_check.py` + 人工）：
- `node --check ui/app.js` ✅ 0
- `index.html` id 230 个，无重复；`app.js` 里 144 个 `$("…")` 引用全部能在 HTML 找到
- PRD 里 §5 的全部 id 都在（`sb-step-1..6`、`sb-duration`、`sb-resolution`、`sb-quote`、`sb-prompt-box`、`sb-video-list`、`sb-final`、`sb-qa-result` …）
- `data-sb="1"` 6 个；常量 `SB_STATE_LABEL / SB_ROLE_LABEL / SB_QUALITY_LABEL / SB_SPEAKERS` 已在
- `config.json` version 0.28.0，mcp_tools 54（未动）；10 个 .py 未改（mtime 未变，ast ok）

真浏览器冒烟（playwright + sidecar 8765 实际页面 `http://127.0.0.1:8765/extensions/talk_studio/ui/index.html#/workbench`，临时分镜项目 20/21 → 已删）：
- 分镜项目：`#project-mode-badge` = 实拍分镜；`sb-step-1..6` 全部可见；`step-1..6` / `step-materials` / `btn-run-to-voice` 全部隐藏；`step-outputs` 可见
- `#sb-material-grid` 2 张缩略图（`共 2 张`）；`#sb-card-list` 1 张素材卡（`已分析 1/2 张`）；`#sb-shot-list` 3 镜；`#sb-tts-list` `已配 2 / 3 镜`；`#sb-video-list` `done 1 / 3 镜`；`#sb-duration` 默认 15
- 点 `[data-sb-edit="1"]` → 行内编辑区显示 ✅
- 点 `#btn-sb-quote` → `#sb-quote` 文本：「待生成 2 镜 ≈ ¥2.28 · 全部 3 镜 ≈ ¥3.42（HappyWan 480p，0.38 元/秒）」✅（estimate_cost 只读）
- 口播项目 11 回归：`sb-step-1` 隐藏、`step-1` 可见、`btn-run-to-voice` 可见、badge=口播 ✅
- 控制台只有 1 个 404（冒烟里造的假 `shot_p21_s01.mp4` —— 合成数据无文件，属预期）
- 截图：`output/files/ui_smoke/sb_workbench.png`（整页）、`sb_edit_open.png`


---

## v0.29.0 验收结果（分镜通道化 + 生成开关 + 提示词展示，2026-12-27，Desktop）

PRD：`chat/04-prd-v029-channels.md`

| 项 | 结果 | 证据 |
|---|---|---|
| 迁移 channel / voice_id | ✅ | 真库 PRAGMA 有列；project 23 六张旧图回填 scene；素材 #44 用 update_material 改 character（`角色四视图 贺杰`） |
| add_material channel | ✅ | image 默认 scene；channel=character / bgm 生效；角色通道拒收音频 |
| update_material | ✅ | 绑定已有音色 OK；不存在的音色被拒；改名 OK；移出 scene 清素材卡 |
| set_storyboard_options | ✅ | 三开关写 gen_settings（1/0）、bgm_material_id 落 projects；只改一个其余保持；character_id 指非角色被拒 |
| 通道过滤 | ✅ | `_sb_sets` 只收 scene 图、音频排除 bgm；`_sb_cards_map` 只要 scene；`_sb_character` 取到角色 + 绑定音色 |
| 角色进提示词 | ✅ | `_sb_shot_prompt(use_llm=False)` 输出含「左格＝「咖啡馆门头外景」」「右格＝「角色设定图「贺杰」」」「五官、发型、服装与配饰」 |
| 开关文案 | ✅ | 全开：音频1＝口播配音 + 台词 + 「从本段第 1 秒持续到最后一秒」+ 环境底音 + {街道人声}；全关：音频1＝静音（本镜不用参考音色）、台词不进、本段不要配乐、本段不要任何音效、不要音效不要环境音、sfx 不进 |
| 无角色回退 | ✅ | 回到 `图1＝「咖啡馆门头外景」` 单图绑定 |
| `_sb_prompt_ok` | ✅ | 开关感知：接受关参考音色稿；旧规则仍能拒绝不达标稿 |
| 配音音色优先级 | ✅ | `_sb_voice_ctx` 取到角色绑定音色（儿子音频 / qwen-audio-3.1-tts-flash） |
| gen_script 用户消息 | ✅ | `_sb_user_msg` 带「出镜角色：贺杰（…已绑定音色：我的音色）」 |
| dry_run 落库 prompt | ✅ | 临时项目 1 镜 + 假 `_sb_shot_prompt`：gen_shot_video(dry_run=1) 后 shots[0].prompt = FAKE-PROMPT-1，kwargs 含 character / opts |
| 后端单测合计 | ✅ 36 项全过 | `scripts/test_v029_backend.py`（临时项目 24/26 已删） |
| 静态 | ✅ | ast：actions/storage/happywan/storyboard；node --check app.js 0；html id 250 无重复；所有 `$()` 引用存在；PRD 20 个新 id 齐全；data-sb=7 |
| 浏览器冒烟 | ✅ | `scripts/ui_smoke_v029.py`（临时项目 25 已删）：7 步面板（1..7）；cast 面板 角色 1 · 音色 3 · BGM 1；绑定音色下拉 4 项且选中已绑定音色；开关 参考音色✓ / BGM✓ / 音效✗（setup 设 gen_sfx=0）；点 BGM 开关 → 保存成功且重渲染为 ✗；`details.sb-video__prompt` 1 条 134 字；口播项目回归不显示 cast 面板；截图 `output/files/ui_smoke/sb_workbench_v029.png` |
| 已知 404 | 预期 | 冒烟用的假 `shot_p25_s01.mp4` 没文件（合成数据） |
| 文档 | ✅ | README v0.29.0 条目；skills/workbench_ops/references/storyboard.md 加 v0.29.0 通道化小节；config version 0.29.0 / 56 tools |

---

## v0.30.0 验收结果（爆款口播提示词 v2 + 清除配音 + 智能拆段生成任务，2026-12-27，Desktop）

PRD：`chat/05-prd-v030.md`；会诊：`output/files/script_director_review/report.md`

| 项 | 结果 | 证据 |
|---|---|---|
| 静态 | ✅ | ast：actions/storyboard/happywan/storage/services；`node --check ui/app.js` 0；config version 0.30.0；mcp_tools 56 → 57（+ clear_script_tts） |
| normalize v2 | ✅ | 正例 10 句 errors=[]；`claim_not_in_source`（纸杯也能带走 / 现磨现打）、`hook_banned_opening`（街边这扇深绿门…）、`hook_too_long`（15 字）、`absolute_term`（最好）→ error；`evidence_weak`×10、`rhyme_couplet`、`no_audience`、`dialogue_echoes_evidence`、`dialogue_visual_words` → warning；`CHARS_PER_SEC` 3.5（3s→10 字）；不传 material_texts 时跳过来源校验（兼容） |
| 拆段 `_sb_seg_plan` | ✅ | 10 镜 · 4 场景 → 4 段 [1,2]/[3,4,5]/[6,7,8]/[9,10]；by_scene=False → 按 5 镜上限 2 段；11 镜 33s → 至少 2 段且每段 ≤30s |
| 段视图 `get_project.segs` | ✅ | 4 段（shot_idxs / t0 / t1 / dur / duration_opt / state / refs / shots）；`_sb_reconcile_segs` 幂等；refs = 场景图 ≤2 + 角色四视图 |
| 段提示词 | ✅ | 模板：`第 1 段（共 4 段）… 共 3 个镜头（镜头 1–3）`；3 行 `[00:00–00:03] 镜头1｜…`；参考板 左格/中格/右格 + 角色；BGM 尾句只出现 1 次；开关全关 → 音频1＝静音 / 本段不要配乐 / 本段不要任何音效；无角色 2 图 → 2 格板；单图 → `图1＝「…」` |
| `_sb_prompt_ok` | ✅ | 接受模板稿；改掉一句台词 → 拒绝 |
| `_sb_user_msg` | ✅ | 带 目标人群 / 账号人设 / 主推点；红线「素材卡之外一律没有」+ 餐饮常识卡；看点标注（不得当卖点照抄） |
| 段音频 `_sb_seg_audio` | ✅ | 24k 单声道 9.00s（=段长）；镜1 在 0s、镜2 在 3s 偏移处有声音；1.0–3.0s 为静音；use_ref=False → 段长静音 |
| `estimate_cost` | ✅ | 4 段：9/9/9/3 秒 → 3.42/3.42/3.42/1.14 元，total 11.4 = pending 11.4（480p 0.38 元/秒） |
| `gen_shot_video(dry_run=1)` | ✅ | 4 段提示词写回 `segs.prompt` + `shots.prompt`；不过 confirm → `need_confirm`「本次 4 段（合计 30 秒）≈ 11.4 元」；confirm=1 但缺配音 → 拦下（未提交、未扣费） |
| `clear_script_tts` | ✅ | 清单镜 → cleared=[1] 且只删该 wav；清空全部 → 2 wav 都删；再调 → 「本来就没有配音」；shots.audio_file 全空 |
| `shot_status` | ✅ | 无 task → 10 镜 pending / 4 段 pending（不发网络请求） |
| `update_script(script_json=…)` | ✅ | 含「纸杯也能带走」→ 被 normal（3.5 字/秒 + claim_not_in_source）打回 |
| 后端单测合计 | ✅ 68 项全过 | `scripts/test_v030_backend.py`（临时项目 27–34 已删；`delete_project` 现同时删 segs 行） |
| 真 LLM 段提示词 | ✅ | UI 冒烟里 `gen_shot_video(dry_run=1)` 4 段全 `prompt_source=llm`（>1000 字，LLM 润色稿通过 `_sb_prompt_ok`） |
| 浏览器冒烟 | ✅ | `scripts/ui_smoke_v030.py`（临时项目 32/33 已删，console error 0，404 0）：`#sb-audience/#sb-persona/#sb-selling` 在；`#btn-sb-tts-clear-all` 在；`[data-sb-tts-clear]` 2 个 → 点清除镜 1 → audio1 空 / audio2 留；清空全部 → voiced 0；⑥ 4 张 `.sb-seg` 卡片（段 1 镜头 1–3 9s 待生成…），11 张引用素材缩略图全部加载成功；dry_run 后 4 个 `details.sb-seg__prompt` 可展开（1157 字）；「算一下费用」→「待生成 4 段 ≈ ¥11.4 · 全部 4 段（共 30 秒）≈ ¥11.4（HappyWan 480p，0.38 元/秒 · 每段 ≤30 秒）」；项目 23 → 4 段卡片；口播项目 11 回归正常；截图 `output/files/ui_smoke/sb_workbench_v030.png` |
| 项目 23 重跑 gen_script（新提示词） | ✅ | 51s，10 镜 / 30 秒，attempts=1，errors=[]，仅剩 1 条 warning（镜 5 台词 13 字偏密）；旧稿备份 `output/files/script_p23_v029_backup.json` |
| 项目 23 新台词 | 见下 | 钩子「六点就关门，别白跑。」（数字型，8 字）；3 镜 `无人声`（纯氛围镜不再硬写解说）；全片有「你」；无外带/现磨/座位等素材卡外事实；无押韵对仗 |

**项目 23：v0.29 旧 10 句 → v0.30 新 10 句**

| # | v0.29（旧） | v0.30（新） |
|---|---|---|
| 1 | 街边这扇深绿门，先别急着走 | 六点就关门，别白跑。 |
| 2 | 纸杯也能带走，门口先喝两口 | 你只有白天能来。 |
| 3 | 吧台四块蛋糕，摆在机器前面 | 先挑蛋糕，再点咖啡。 |
| 4 | 手捧一杯拉花，心叶浮在杯面 | （无人声） |
| 5 | 豆子现磨现打，香气先飘出来 | 杯里那片叶子，是奶泡倒出来的。 |
| 6 | 捧在手里这杯，才叫下班时间 | 先喝一口，别急着拍。 |
| 7 | 可颂配咖啡，坐着就不想离开 | 你一个人来，点这三样。 |
| 8 | 窗边座位不多，晒着太阳犯懒 | （无人声） |
| 9 | 九点到六点，绿门守在这头 | （无人声） |
| 10 | 路过别空手，进来喝完再走 | 第一次来，先点拉花那杯。 |

- 标题：`给下午想坐会儿的人，30秒看完`；angle `下午想找地方坐一会儿的人`；hook_type `数字型`；hook_line `六点就关门，别白跑。`
- 修正点：`dialogue_echoes_evidence` 改为只与 `action` 比（evidence 现在写「观众知道：__」= 台词要交付的信息，拿它比必然重合）

---

## v0.30.1 验收结果（段提示词就地编辑 + LLM 优化，去掉「预览提示词」按钮，2026-12-27，Desktop）

| 项 | 结果 | 证据 |
|---|---|---|
| 静态 | ✅ | ast：actions.py；`node --check ui/app.js` 0；`#btn-sb-preview` / `#sb-prompt-box` 在 html 与 app.js 中均已无引用；所有 `$("id")` 在 index.html 有定义（missing ids = []）；新钩子 `data-sb-prompt-details/-text/-ins/-build/-save/-opt/-status`、`.sb-seg__src` 均在 |
| 配置 | ✅ | config version 0.30.0 → **0.30.1**；mcp_tools 57 → **58**（+ `talk_studio__seg_prompt`：id / seg_no / mode / prompt / instruction）；`gen_shot_video` 描述 +v0.30.1 |
| 后端单测 | ✅ 34 项全过 | `scripts/test_v0301_backend.py`（临时项目 35–39 已删）：build→template 且写 segs.prompt + 段内镜 shots.prompt；save→manual（空稿拒、不合规提醒但仍存）；optimize→llm（user 消息带优化要求、以当前稿为初稿、system=shot_prompt_writer）；优化稿丢台词→报错且保留原稿；空段 optimize 先建模板稿；dry_run 保留 manual/llm（force 才重生成）；**提交 HappyWan 的 prompt = 已保存的 LLM 稿**（submitted.prompt_source=llm，段内 3 镜 queued）；开关变了 cleared_prompts=4 且 segs.prompt 清空；同值保存不清；段号/mode/id 校验 |
| 回归 v0.30 单测 | ✅ 68 项全过 | `scripts/test_v030_backend.py`（临时项目 40 已删） |
| 浏览器冒烟 | ✅ | `scripts/ui_smoke_v0301.py`（临时项目 41/44 已删，console error 0，404 0）：`#btn-sb-preview` / `#sb-prompt-box` 不存在；4 段各 1 个 `details.sb-seg__prompt` + textarea + 3 按钮 + 优化要求输入，初始来源「未生成」；点开段 1 → 自动模板稿（1091 字，来源「模板」，segs[0].prompt_source=template）；手改 +「保存修改」→ 来源「手动改过」（1105 字，manual）；填优化要求 +「LLM 优化」→ 6~9s 返回 1205~1213 字，来源「LLM 优化」（llm）；再展开段 2 → 模板稿 1077 字，段 1 保持展开；`openProject` 重开后段 1 仍是 LLM 稿且展开状态保留；「算一下费用」回归正常（4 段 ≈ ¥11.4） |
| 截图 | ✅ | `output/files/ui_smoke/sb_workbench_v0301.png`（整页）、`sb_seg_card_v0301.png`（段 1 卡片：textarea 提示词正文 + 优化要求输入 + 重建模板稿 / 保存修改 / LLM 优化） |
| 清理 | ✅ | 临时项目 35–44 已删（`delete_project` 连带删 segs 行）；downloads 下 `_test_seg_34/40_*.wav`、`_shots/p38|p39` 已删；库内仅剩项目 10/11/23 |

---

## v0.30.2 验收结果（提交生成时缺配音 → 自动用绑定音色补配音，2026-12-27，Desktop）

问题：用户点「提交生成」报「第 1 镜还没有配音：先调 talk_studio__gen_script_tts(id=23, shot_idx=1)」——角色已绑音色（贺杰音色）却要先手动按镜配音。

| 项 | 结果 | 证据 |
|---|---|---|
| 静态 | ✅ | ast：actions.py；`node --check ui/app.js` 0；config version 0.30.1 → **0.30.2**；`gen_shot_video.params` 加 `auto_tts`（id / seg_no / shot_idx / resolution / force / confirm / dry_run / prompt_extra / auto_tts） |
| 后端单测 | ✅ 20 项全过 | `scripts/test_v0302_backend.py`（临时项目 45–47 已删；TTS 用 stub 写 1.0s 非静音 wav、RunningHub 打桩）：need_confirm 带「其中 7 镜有台词还没配音 → 确认后会自动用绑定音色补配音」；`auto_tts=0` → 仍报「第 1 镜还没有配音」（不补配）；`confirm=1` → 自动补 7 镜（只在有台词的 7 镜上调 TTS，3 镜无人声不配），**voice_id = 角色绑定音色**，文本 = 各镜台词；7 镜 audio_file/audio_dur 回填、wav 存在；提交 4 段、10 镜 queued；段音频 seg_g01 9.00s，镜1 配音在 0s、镜2 在 3s、1.0–3.0s 静音；已有配音重做不再调 TTS |
| 真机 TTS（项目 23） | ✅ | sidecar `talk_studio__gen_script_tts(id=23)` 17.1s：7 镜完成（3 镜无人声跳过），**音色 = 贺杰音色**（角色绑定），rate 1.45；audio_dur 1.99/1.60/2.26/2.92/2.04/2.32/2.21s，合计 15.34s / 镜头 30s；6 条「配音偏短」告警（尾部静音，非阻塞）。`data/sb_p23_s01..wav` 生成 |
| 浏览器确认框 | ✅ | playwright 打开项目 23 → 点 `#btn-sb-generate`（dialog 被 dismiss，未提交）：文案「将提交 6 段（合计 31 秒，HappyWan 480p）≈ ¥11.78。\n有 7 镜还没配音（1、2、3、5、6、7、10）→ 提交时会自动用绑定音色补配音。\n每段 = 1~N 个连续镜头（≤30 秒）…」；dismiss 后 10 镜仍 pending、status 空（无提交） |
| UI 文案 | ✅ | ⑤ 提示改「没配音的镜头不用先在这里配 —— ⑥ 点「提交生成」时会自动用绑定音色补配音再提交」；确认后状态栏「正在用绑定音色自动补配音 N 镜，然后提交 M 段…」 |
| 项目 23 现状 | — | 已用绑定音色（贺杰音色）配好 7 镜，⑤ 显示 已配 7 / 10 镜；未提交 HappyWan（等用户点「提交生成」确认框：6 段 31 秒 ≈ ¥11.78 480p） |

## v0.30.3 验收结果（HappyWan 音色参考：音频1＝绑定音色参考音频，模型按台词念，2026-12-27，Desktop）

用户纠偏：HappyWan 不需要传配好音的台词，可以直接用角色绑定音色的参考音频当「参考音色」，模型按提示词里的台词念（官方《提示词指南》：「女主（@音频1 音色）说：『台词』」＋「女主的说话音色参考 @音频1，不使用原台词、音乐或其他声音」）。

| 项 | 结果 | 证据 |
|---|---|---|
| 静态 | ✅ | ast：actions.py / happywan.py；`node --check ui/app.js` 0；html id 无重复；app.js 的 `$()` 引用全部在 index.html 有定义；config version 0.30.2 → **0.30.3**；`set_storyboard_options.params` + `voice_ref_src`（6 → 7 个）；工具数 58 不变 |
| 后端单测 | ✅ 42 项全过 | `scripts/test_v0303_backend.py`（临时项目 50/51 已删；RunningHub 上传/提交打桩）：音色参考稿六段（绑定 / 概要 / 人声行 / 出镜口播与画外音「用音频1 的音色说」/ 负向「不要复述音频1 的原台词」）齐全，且不含「口播配音 / 口型与音频1 严格同步 / 用音频1 的声音说」；不传 voice_ref 的旧稿不受影响；无台词段 →「音色参考（备用）」；项目 23 绑定音色「贺杰音色」→ 样本 `音色.mp3`（存在）；`seg_prompt(build)` 默认出音色参考稿（带音色名）；`_sb_prompt_ok` 音色参考稿缺「音色」→ 拒；**`gen_shot_video(confirm=1)`：不调任何 TTS、不写 audio_file，4 段音频上传全部是 `音色.mp3`、无 seg_g*.wav，提交提示词为音色参考稿，10 镜 → queued，`audio_mode=voice_ref`**；need_confirm 带「音频1＝绑定音色「贺杰音色」的参考音频（音色参考，不用先配音）」；切 `voice_ref_src=tts` → cleared_prompts≥1、模板稿回到「音频1＝口播配音」、`auto_tts=0` 缺配音仍报错；`use_ref_voice=0` → `silent`（上传段静音 wav） |
| 回归 | ✅ | `test_v0302_backend.py`（先切 tts 模式）21 项全过；`test_v0301_backend.py` 34 项全过；`test_v030_backend.py` 68 项全过 |
| 浏览器冒烟 | ✅ | `scripts/ui_smoke_v0303.py`（临时项目 55 已删，console error 0）：⑥ 出现 `#sb-opt-voice-src`（选项 sample / tts），默认 `sample`，「参考音色」默认勾选，标签含「音色」；切 `tts` 触发 change → `gen_settings.voice_ref_src=tts`；切回 `sample` → 落库 `sample`；`node --check` 0 |
| 截图 | ✅ | `output/files/ui_v0303_opts.png` |
| 文档 | ✅ | README v0.30.3 节；`skills/workbench_ops/references/storyboard.md` v0.30.3 节；`tools.md` set_storyboard_options / gen_shot_video 行；`llm_skills/shot_prompt_writer/SKILL.md` 音色参考写法说明 |

---

## v0.30.4 验收结果（修复：RunningHub 成功但插件显示失败 → 段视频切片 `subprocess` 未导入，2026-12-27，Desktop）

现象：用户提交项目 23 第 1 段，RunningHub SUCCESS，插件 2 镜 `failed`，error = `段视频切片失败：name 'subprocess' is not defined`。

| 项 | 结果 | 证据 |
|---|---|---|
| 根因 | ✅ | `actions._sb_cut_clip`（actions.py L4731）用 `subprocess.run`，但 `actions.py` 顶层没有 `import subprocess`（其它处是函数内 `import subprocess as _sp`）→ NameError 被 `shot_status` catch 成 `state=failed`；`segs_p23_g01.mp4`（2438046 B，6.04s，480x854 h264+aac）其实已下载成功 |
| 修复 | ✅ | `actions.py` 顶层加 `import subprocess`；symtable 扫 actions / happywan / storyboard / timeline 未定义全局名 = 0（services 仅 `__file__` 正常） |
| 项目 23 恢复 | ✅ | `reload_extension_runtime` 后调 `talk_studio__shot_status(id=23)`：段 1 done，镜 1 `shot_p23_s01.mp4` 3.000s、镜 2 `shot_p23_s02.mp4` 2.500s（ffprobe：h264 480x854 + aac 音轨；volumedetect 镜1 mean -21.1dB / max -4.4dB，非静音）；未重新提交、未重复扣费；当前 done 2 / pending 7（5 段：done 1，pending 4） |
| 抽帧核验 | ✅ | `output/files/p23_s01_frames/f01_a.jpg`（0.3s）`f01_b.jpg`（1.5s）`f02_a.jpg`（镜2 1.0s）：同一男性角色（黑 Polo）、嘴部有开合在说话；镜1（门头街边）与镜2（手持纸杯）明显是切换后的不同镜头；无字幕 / 水印 / 可读文字 |
| 回归单测 | ✅ 15 项全过 | `scripts/test_v0304_backend.py`（临时项目 57 已删）：symtable 未定义名 0；真 ffmpeg 6s 480x854 测试段 → 切 0s/3.0s = 3.000s、切 3s/2.5s = 2.500s、带音轨；源不存在 → RuntimeError「段视频切片失败」；shot_status 打桩全链路：坏文件 → failed「段视频切片失败」→ 换好文件再查 → done 2 镜、文件时长 3.000/2.500、段 done、已 done 段不再查 RunningHub |
| 静态 | ✅ | ast：actions.py；config version 0.30.3 → **0.30.4**；工具数 58 不变、参数无变 |
| 文档 | ✅ | README v0.30.4 节；本节 |

---

## v0.30.5 验收结果（修复：HappyWan 提交带上了 app demo 的 9 张示例图；核对第 1 段 payload，2026-12-27，Desktop）

用户核对第 1 段发 RunningHub 的请求后提出「传参是否正确、音色好像没传给 audio」。

| 项 | 结果 | 证据 |
|---|---|---|
| 音频核对 | ✅ 传对了 | 请求里 `LoadAudio` 音频01（node 6）= `api/1976b3234acf1f9283ec517b350e763dfba09a814828074e166741a3d0b0f158.mp3`；sha256 == `uploads/音色.mp3`（562414 B，23.43s，44.1k 立体声，ASR：「大家好，今天想跟你聊一个很实在的话题…」）= 贺杰音色 `ref_audio`；角色四视图（id 44）绑的 voice_id 正是贺杰音色 |
| 其它参数核对 | ✅ | node 2 图01 = `api/24745d61…jpg`，sha256 == `downloads/_shots/p23/board_g01.jpg`（3 格参考板）；node 8 = 第 1 段 LLM 音色参考稿（含「九点到六点，你别跑空。」）；node 1 duration 6 / 480p / 9:16 / reference / mp4 / watermark false / skip_error false；node 100 false；node 101 true；`webappId` 粘贴里 …1000 是 JS 浮点显示，实际 int 2136051583078191106 |
| 发现的真问题 | ❌→✅ | 请求里 图02..图10（node 9/13/14/15/16/17/18/19/20）= `openapi/…` —— 与 `input/happywan_schema.json`（apiCallDemo 默认）逐项一致：app demo 自带 10 张示例图，`rh_app_submit` 只覆盖 node 2 → 9 张示例图每次都跟着发（v0.26 起）；而提示词只说了「图1 是素材参考板」 |
| 修复 | ✅ | `services.rh_app_submit`：未被 overrides 覆盖的 `LoadImage`→`""`、`LoadVideo/LoadAudio`→`"None"`；显式覆盖照旧（含 `@file:`） |
| 单测 | ✅ 23 项全过 | `scripts/test_v0305_payload.py`：默认 10 张非空 LoadImage 复现；提交后只有 node 2 = board_g01.jpg、图02..图50 空；LoadAudio 只有 node 6 = 音色.mp3、其余 None；LoadVideo 全 None；node 1/8/100/101 不变；webappId int 精确；@file: 上传路径；显式空串保持空；只覆盖提示词 → 50 个 LoadImage 全空 |
| 回归 | ✅ | `test_v0304_backend.py` 15 项、`test_v0303_backend.py` 43 项 全过 |
| 顺带观察 | — | 第 1 段成片人声 ASR = 「9点到6点，你别跑空。」✓ 台词对；但 utility 听觉对比说生成人声与 音色.mp3 不像同一人（参考样本 23.4s，偏长）——样本/提示词写法（官方用 `@音频1`，我们是 `音频1`）待复查，先看修掉 9 张示例图后重做第 1 段的效果 |
| 文档 | ✅ | README v0.30.5 节；本节 |

## v0.30.6 验收结果（拆段修正 ≤30 秒 = 1 段 + 官方 @图N/@音频1 引用 + 多参考图直传，2026-12-27，Desktop）

| 项 | 结果 | 证据 |
|---|---|---|
| 30 秒不再切 5 段 | ✅ | 项目 23：`_sb_seg_plan`（默认 max_shots=0 / by_scene=False）→ 1 段 [1..9] 30.0s；老库 settings 迁移 sb_seg_max_shots 5→0、sb_seg_group_by_scene 1→0 |
| 素材池去重 | ✅ | 段内 `_sb_seg_refs` 场景图去重全保留（38/45/39/40/41）+ 角色 44 → 6 张；>30s 拆多段时 DP 选「相邻段共用参考素材最少」 |
| 官方 @ 引用 | ✅ | 模板：`@图1＝「…」…` ×6、`@音频1＝音色参考…`、每镜 `镜头N（参考 @图1、@图6）｜…`、`（@音频1 音色）说：「…」`、负向 `不要复述 @音频1 的原台词`；无「图1」「用音频1 的声音说」旧写法 |
| 多参考图直传 | ✅ | `submit_overrides(image_names=[6 张])` → LoadImage 节点 2/9/13/14/15/16；其余槽位由 v0.30.5 `rh_app_submit` 清空 |
| 校验 / 长度 | ✅ | 30s 9 镜模板 3063 字（≤6000）；`_sb_prompt_ok` 校验 @图N / @音频1 |
| 单测 | ✅ | `scripts/test_v0306_backend.py` |

