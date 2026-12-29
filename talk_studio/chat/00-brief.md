# 00-brief · talk_studio 插件全面 review + 修复 + 死代码清理

## 背景

`talk_studio` 是 Desktop Agent 的用户插件（口播工作台 / 实拍分镜工作台），当前版本 **0.27.0**，54 个 mcp_tools。
从 v0.4 → v0.27 一路迭代，代码是"多轮 append / copy"长大的：

- `actions.py`（约 4600 行，124 个顶层函数，其中 54 个是 config 里的 mcp 工具入口）
- `services.py`（约 1430 行，外部服务：百炼 TTS / DeepSeek / RunningHub / whisper 字幕对齐）
- `timeline.py`（约 650 行，ffmpeg 时间轴 / ASS 字幕 / 拼接）
- `storyboard.py`（约 470 行，分镜脚本校验）
- `happywan.py`（约 320 行，HappyWan 参考生视频提示词 / 提交参数）
- `storage.py`（约 290 行，SQLite + 迁移 + 设置）
- `remotion_edit.py` / `local_dh.py` / `illustrate.py` / `run.py`
- `ui/app.js`（约 70KB 原生 JS 工作台界面）、`ui/index.html`、`ui/styles.css`
- 文档：`README.md`（更新日志）、`skills/workbench_ops/**`、`skills/page_assist/**`、`llm_skills/**`、`config.json`

## 目标

1. **全面 review**：找出真 bug、隐患、重复实现、死代码、不一致（文档 ↔ 代码 ↔ config）。
2. **修复**发现的真 bug（不改变对外契约：54 个 tool 名不变、参数不删）。
3. **清理死代码**：未被引用的函数 / 未被使用的 import / 被后定义覆盖的重复 def / 遗留常量。
4. 输出一份可验收的结论（改了什么、为什么、怎么验的）。

## 范围（可写）

- `D:\DesktopAgent\extensions\user\talk_studio\**`（.py / config.json / skills / llm_skills / README.md）
- `ui/app.js` / `ui/index.html` / `ui/styles.css` 只修明确 bug，不做大重构、不改视觉。
- **不要**改 `chat/**` 以外的流程文件（chat 由 Desktop 维护，本插件目录内除 chat 外的文件都可改）。

## 非目标（不要做）

- 不改工具名 / 不删工具 / 不改 `config.json` 里 tool 的 `action` 映射；新增参数只许可选带默认值。
- 不引入新依赖 / 不引入 pip 包 / 不引入构建工具。
- 不重格式化全文件（禁止黑格式化 / 大面积缩进变化；只改必要行，便于 review diff）。
- 不动 `_backup_v0211/`、`*.bak_comfy` 等备份文件（它们不是可执行代码）。
- 不改数据目录 `D:\DesktopAgent\data\extensions\talk_studio\**`，不发起 RunningHub / 百炼付费调用。
- 不做产品级新功能（不做分镜模式 UI、不加新 tool）。
- 不改 `chat/` 下的文档。

## 已确认的「咬人」点（Desktop 预审，见 01-review.md）

- `actions.py` 顶层 **`delete_project` 定义了两次**（约 L350 与 L783）——后者覆盖前者，**实际生效的是只删 projects + tasks 的那份**（不删 materials / outputs / shots → 留下孤儿行）。
- 一批「定义了但全插件没人调用」的函数（`_output_brief`、`services.tts_models_for`、`services._fix_wav_header`、`services.audio_duration_any`、`timeline.probe_video`、`timeline.synth_guzheng`、`remotion_edit.runtime_status`）。
- 未使用的 import：`timeline.py` 的 `os` / `tempfile`，`local_dh.py` 的 `time`。

## 验收要点

见 `chat/06-acceptance.md`。
