# PRD · v0.29.0 分镜通道化（场景素材 / 角色 / 音色 / BGM 独立通道 + 生成开关 + 提示词展示）

- 日期：2026-12-27
- 触发：用户需求「素材是场景照片等；角色和音色要有独立上传通道，BGM 也要有独立上传通道；AI 分析素材 → 用户可以填写要求 → 独立上传角色和音色 → 音色和角色要有绑定对应关系 → 视频可以选择是否需要参考音色、生成 BGM 或音效；插件中需要展示 LLM 生成的视频提示词 prompt」
- 范围：talk_studio 分镜模式（storyboard）后端 actions/storage/happywan/schema + 前端 ui/* + config.json + README

## 1. 通道模型（materials.channel）

| 通道 | channel | 类型 | 入口 | 用途 |
|---|---|---|---|---|
| 场景素材 | `scene` | image | ① 导入素材（sb-files / btn-sb-upload） | AI 素材卡 → 分镜脚本 ref_materials → 逐镜参考图 |
| 角色 | `character` | image | ③ 角色通道（sb-char-files / btn-sb-char-upload） | 逐镜参考板右格（人物四视图）；可绑定一个克隆音色 |
| BGM | `bgm` | audio | ③ BGM 通道（sb-bgm-file / btn-sb-bgm-upload） | 拼接成片时混入（projects.bgm_material_id） |
| 音色 | （voices 表） | audio→克隆音色 | ③ 音色通道（sb-voice-file / btn-sb-voice-enroll → enroll_voice） | 绑定给角色；按镜配音 / 视频参考音色用它 |

- materials 新增列：`channel TEXT DEFAULT ''`、`voice_id TEXT DEFAULT ''`（仅角色行用：绑定的克隆音色 voice_id）。
- 迁移：channel 列新增时把已有图片回填 `scene`；角色图由用户在「角色」通道重传 / 用「设为角色」调整。
- 兼容：channel='' 的旧图片视为 scene；channel='' 的旧音频仍算普通音频（可做 ref_voice），channel='bgm' 的音频不再进 ref_voice 候选。
- 角色图 / BGM 不做素材卡（analyze_materials、_sb_sets、_sb_cards_map 全部只收 channel=scene 的图）。

## 2. 角色 ↔ 音色绑定

- 绑定存在 materials.voice_id（channel=character 的行）：值 = ext_talk_studio_voices.voice_id。
- `update_material(id, material_id, channel=None, name=None, voice_id=None)`：改通道 / 名称 / 绑定音色（voice_id 必须已存在于音色库；"" = 解绑）。
- 配音 / 参考音色优先级：显式 voice_id 参数 > 角色绑定音色 > projects.voice_id > 默认音色。
- 改通道：离开 scene 时清掉该素材的 analysis_json / role（避免角色图当场景参考）。

## 3. 生成开关（projects.gen_settings JSON）

`{"use_ref_voice": 1, "gen_bgm": 1, "gen_sfx": 1, "character_id": 0}`

- `use_ref_voice` 视频是否用「参考音色」：1 = 该镜配音（克隆音色 TTS wav）当音频1 喂 HappyWan，提示词写「音频1＝口播配音」；0 = 音频1 用静音，提示词写「音频1＝静音（本镜不用参考音色）」「本镜无台词」，且不要求该镜有配音。
- `gen_bgm` 提示词里是否让 HappyWan 生成 BGM：1 = 【声音设定】BGM 行（默认主题）；0 = 「本段不要配乐」+ 负向「不要配乐」。
- `gen_sfx` 是否生成音效 / 环境底音：1 = 镜头 sfx + 环境底音行；0 = 不写 {sfx}、写「本段不要任何音效、不要环境底音」。
- `character_id`：用哪个角色素材当人物参考；0 = 自动取第一个 character。
- 新 action `set_storyboard_options(id, use_ref_voice, gen_bgm, gen_sfx, character_id, bgm_material_id)`：写 gen_settings + projects.bgm_material_id。
- 默认（gen_settings 为空）：三个开关全开。

## 4. 角色如何进提示词

- 有角色：每镜参考板 = 左格＝场景参考图（shot.ref_materials 第 1 张），右格＝角色四视图；`hw.build_shot_prompt` 的 【参考素材绑定】 写 `左格＝… / 右格＝…`，角色 role 短语 =「五官、发型、服装与配饰（不参考它自己的背景）」。
- 无角色：保持原样（1~2 张场景参考图 / 参考板）。
- gen_script 的用户消息里多一行：出镜角色（m:xx）+ 绑定音色名。
- 每镜仍只送 HappyWan 1 张图（参考板）；音频1 = 该镜配音（或静音）。

## 5. LLM 提示词 prompt 展示

- `gen_shot_video(dry_run=1)` 生成的每镜提示词写回 shots.prompt（之前只在提交时写）；提交时照旧写。
- UI ⑤⑥ 逐镜生成列表每镜显示 `<details>提示词 prompt</details>`（shot.prompt）；「预览提示词」按钮结果仍进 #sb-prompt-box。
- 任何 update_script 改动会清空该镜 prompt（已有行为）。

## 6. UI 变更（ui/index.html / app.js / styles.css）

- 新增 `#sb-step-cast`（步骤号 3）：「角色 · 音色 · BGM」：
  - `#sb-char-files` `#sb-char-name` `#btn-sb-char-upload` `#status-sb-char` → `#sb-char-list`（缩略图 + 名称 + 绑定音色下拉 `[data-sb-char-voice]` + 删除 `[data-sb-mat-del]`）
  - `#sb-voice-file` `#sb-voice-name` `#btn-sb-voice-enroll` `#status-sb-voice` → `#sb-voice-list`
  - `#sb-bgm-file` `#btn-sb-bgm-upload` `#status-sb-bgm` → `#sb-bgm-list`（audio + 设为成片 BGM `[data-sb-bgm-use]` + 删除）
- 原 sb-step-3..6 步骤号改成 4..7（id 不变）。
- ⑥ 逐镜生成（sb-step-5）新增开关：`#sb-opt-ref-voice` `#sb-opt-bgm` `#sb-opt-sfx`（改 → set_storyboard_options）。
- ① 导入素材提示改为「场景照片」；renderSbMaterials 只列 channel=scene 的图。
- 每镜视频行加 `<details class="sb-video__prompt">` 展示 shot.prompt。
- `openProject` 对 storyboard 项目先 `loadVoices()` 再渲染（绑定音色下拉要用 state.voices）。

## 7. 验收

- ast.parse：actions.py / storage.py / happywan.py 语法通过；node --check ui/app.js 通过；index.html id 无重复、app.js $() 引用全在。
- 临时项目单测：add_material(channel=character) → update_material(voice_id=…) → set_storyboard_options → _sb_shot_prompt(use_llm=False) 出现「右格＝角色」+ 开关生效（无 BGM / 无音效 / 无参考音色 文案）。
- 真浏览器冒烟：storyboard 项目显示 7 个步骤面板；角色/音色/BGM 列表渲染；开关勾选回显；shot prompt details 可见。
- 数据订正：项目 23 的四视图素材 #44 → channel=character。
