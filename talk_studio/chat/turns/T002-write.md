# Desktop → Agent CLI · INDEX (WRITE)

## Workspace
- ABS: D:\DesktopAgent\extensions\user\talk_studio
- Instruction library: D:\DesktopAgent\extensions\user\talk_studio\chat\
- Index: D:\DesktopAgent\extensions\user\talk_studio\chat\README.md

## Read order (mandatory)
1. chat/README.md
2. chat/00-brief.md
3. chat/01-review.md
4. chat/02-plan.md   ← 已批准的计划，逐条照做
5. chat/06-acceptance.md

## This turn
- Goal: 按 chat/02-plan.md 把 P0 → P1 → P2 全部落地（修 bug + 删死代码 + 文档/版本号），然后按 chat/06-acceptance.md 自检。
- Mode: **write**（用户已授权改码）
- Focus docs: chat/02-plan.md, chat/06-acceptance.md

## Write scope（只许改这些文件）
- actions.py
- services.py
- timeline.py
- local_dh.py
- remotion_edit.py
- config.json
- README.md
- skills/workbench_ops/SKILL.md
- skills/workbench_ops/references/tools.md
- ui/app.js（只改 586 行那一处文案）

不许改：chat/**、_backup_v0211/**、*.bak_comfy、schema.sql、数据目录、任何工具名 / 现有参数、依赖

## Constraints
- 严格按 chat/02-plan.md 的条目做；不要加码、不要顺手重构、不要重排整份文件（只做局部的行级修改）
- 改完每个文件都要是合法 Python / 合法 JSON
- 不要新增文件（临时自检脚本用 `python -c` 或跑完删掉）
- 不要调用网络（无 RunningHub / 无百炼 / 无 DeepSeek）
- 不要打印 coding_cli: turn_* 标记

## 自检（最后一轮回复里逐条打勾）
1. 10 个 .py `ast.parse` 全 OK；`config.json` 合法、version=0.27.1、mcp_tools=54、每个 action 在 actions 模块里
2. `actions.py` 顶层 def 无重名（grep `^def delete_project` 只 1 处）
3. 被删符号全仓 0 引用（`_output_brief` / `tts_models_for` / `_fix_wav_header` / `audio_duration_any` / `QWEN_TTS_MODELS` / `MARKER_HELP` / `synth_guzheng` / `runtime_status` / `probe_video`(timeline)）
4. `timeline.py` 无 `os`/`tempfile` import；`local_dh.py` 无 `time` import；`services.py` 无 `import copy`
5. `_invalidate_downstream` 含 `video_chunks` 与 `timeline_json`；rewrite/humanize 在文案变化时调用；tts 的 UPDATE 含 `video_file = ''` 与 `video_chunks = ''`
6. `gen_shot_video` 失败分支是 `continue`（不是 `break`）
7. `_project_view` est_cost 用 `_est_price_per_sec()`；app.js 586 行文案已改
8. `git` 不适用（无仓库），自己 `python -c "import ast;..."` 验语法即可

## Completion signal (soft)
- When fully done, final line ONLY: 本轮结束
