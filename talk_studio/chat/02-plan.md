# 02-plan · 已批准的修复计划（Desktop 复核后定稿）

> 来源：T001（cursor plan，`.coding_cli/last_plan.md`）+ Desktop 逐条复核（行号已核对，2026-12-27）。
> 用户已授权 write。**本计划就是 write 轮的验收依据**。

## P0（必修）

### P0-1 `delete_project` 重复定义 + 孤儿行
- `actions.py:350-359` 与 `actions.py:783-790` 两处 `def delete_project`；后定义（L783，只删 projects/tasks）生效。
- 改法：**只留一份**（建议保留 L350 的位置、删掉 L783 的重复 def 及多余空行），并按 `project_id` 清 **5** 张表：
  `ext_talk_studio_shots / ext_talk_studio_materials / ext_talk_studio_outputs / ext_talk_studio_tasks / ext_talk_studio_projects`。
- 不删 uploads/downloads 磁盘文件。summary 里写明「已删项目 #id（仅清库，不动磁盘文件）」。

### P0-2 `rewrite_copy` / `humanize_copy` 改文案不清下游
- `actions.py:949-953`（rewrite）、`actions.py:1000-1004`（humanize）只 UPDATE `copy_text`。
- 新增模块级 helper：`_invalidate_downstream(c, pid)` → 一条 UPDATE，清：
  `audio_file=''`、`audio_duration=0`、`video_file=''`、`video_status=''`、`video_task_id=''`、`video_chunks=''`、
  `subtitle_file=''`、`subtitle_json=''`、`edit_file=''`、`timeline_json=''`（+ `updated_at`）。
- 调用时机：`rewrite_copy` / `humanize_copy` 在写 `copy_text` 的同一个 `with st.conn()` 里，**仅当新文案 != 旧 copy_text**（strip 后比较）才调用。
  返回的 `data` 加 `"invalidated": bool`（跟 update_project 一致），summary 末尾加「（文案已改，配音/成片已清空）」之类提示。

## P1

### P1-1 `update_project` 失效列表补 `video_chunks` / `timeline_json`
- `actions.py:773-775` 现有列表：audio_file / audio_duration / video_file / video_status / video_task_id / subtitle_file / subtitle_json / edit_file。
- 改为调用 `_invalidate_downstream`（或把列表补全为同一组 10 个字段）——**必须含 `video_chunks=''` 与 `timeline_json=''`**。
- 注意 update_project 里可能同时显式传了 `video_file` 等字段：保持现有行为（显式传的字段仍然写入，`sets` 里后出现的覆盖前面即可；不要为这个改结构）。

### P1-2 `tts` 成功写回时补清 `video_file` / `video_chunks`
- `actions.py:1141-1147` 的 UPDATE 里，现有 `video_status='', video_task_id='', subtitle_file='', subtitle_json='', edit_file=''`；
  追加 `video_file='', video_chunks='', timeline_json=''`（**不要**清 audio_file，那是新配音）。

### P1-3 `gen_shot_video` 单镜提交失败后 `break` → `continue`
- `actions.py:4259-4265`：失败分支里 `break` 改成 `continue`，让其余镜头继续提交（与 README「单镜提交失败不拖累其它镜」一致）。

### P1-4 死代码删除（全仓 0 引用，已复核）
| 文件 | 删什么 |
|---|---|
| actions.py | `_output_brief`（约 L222-226） |
| services.py | `tts_models_for`、`_fix_wav_header`、`audio_duration_any`、常量 `QWEN_TTS_MODELS`、常量 `MARKER_HELP` |
| timeline.py | `probe_video`（L30-48）、`synth_guzheng`（L367-481，整段） |
| remotion_edit.py | `runtime_status`（L52-L58 附近） |

- 删函数时连带删它自己的 docstring / 紧邻的注释行，不要留下空 `# ---` 段头孤悬。

### P1-5 未使用 import
- `timeline.py`：删 `os`、`tempfile`
- `local_dh.py`：删 `time`
- `services.py`：删 `import copy`
- （`from __future__ import annotations` 保留）

## P2（文档 / 小修）

### P2-1 文档数字
- `skills/workbench_ops/references/tools.md` 第 1 行：`# talk_studio 工具全表（45 个，v0.21.1）` → `# talk_studio 工具全表（54 个，v0.27.1）`
- `skills/workbench_ops/SKILL.md` 第 67 行「45 个工具的完整参数…」→「54 个工具的完整参数…」

### P2-2 `_project_view` 的 `est_cost` 跟随当前引擎单价
- `actions.py:83-84`：`est_cost = est * 0.055` 是旧 RunningHub 单价；默认引擎现在是 happywan 480p 0.38 元/秒。
- 改法：加一个 `_est_price_per_sec()` helper（读 `st.get_settings()`）：
  - `video_engine == "local_comfyui"` → `0.0`
  - `video_engine == "happywan"` → `_float(settings.get(f"happywan_price_{res}"), hw.PRICE_PER_SEC.get(res, 0.38))`（res = `happywan_resolution`，缺省 480p）
  - 其它 → `0.055`
- `_project_view` 里 `out["est_cost"] = round(est * price, 2) if est else 0.0`。
- `ui/app.js:586` 文案 `RunningHub 约 ¥${cost.toFixed(2)}` → `视频约 ¥${cost.toFixed(2)}`（只改这几个字，其余不动）。

### P2-3 `config.json`
- `version`: `0.27.0` → **`0.27.1`**
- `talk_studio__create_project.params` 追加 `"mode"`（函数已支持）
- `talk_studio__save_settings.params` 追加 `"happywan_price_480p"`, `"happywan_price_720p"`, `"happywan_price_1080p"`（`save_settings` 的 allowed 里已有）
- 其余 54 个 tool 名 / params 一律不动

### P2-4 README
- 文末加一段 `## v0.27.1 · 全面 review 修复 + 死代码清理`（列表写：delete_project 五表；rewrite/humanize/update_project 下游失效补全；tts 清 video_file/video_chunks；gen_shot_video 失败不中断；死代码/未用 import 删除清单；est_cost 跟引擎；文档数字）。

## 不做（明确排除）

- 不动 `chat/**`、`_backup_v0211/**`、`*.bak_comfy`、`schema.sql`、数据目录
- 不改工具名 / 删工具 / 删现有 params；不加依赖
- 不重排整份文件（只做局部的行级修改，diff 集中在改动处）
- 长函数不拆（auto_edit / update_script / gen_shot_video / assemble_storyboard / gen_video / normalize_script）
- `auto_edit_bgm_mode` 旧设置键保留（兼容）
- 不做分镜模式 UI、不加新 tool
