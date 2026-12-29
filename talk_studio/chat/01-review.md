# 01-review · Desktop 预审证据（静态扫描，2026-12-27）

> 目的：给 Agent CLI 的起点证据。CLI 需自行复核这些结论并补充自己的发现。

## 1. 文件规模（行数）

| 文件 | 行数 | 顶层 def |
|---|---|---|
| actions.py | 4582 | 124（其中 54 个 = config 里的 mcp_tool action） |
| services.py | 1429 | 57 |
| timeline.py | 648 | 21 |
| storyboard.py | 468 | 13 |
| happywan.py | 317 | 14 |
| storage.py | 292 | 15 |
| remotion_edit.py | 212 | 6 |
| local_dh.py | 346 | 18 |
| illustrate.py | 107 | 6 |
| run.py | 51 | 1 |

## 2. 确认的问题

### A. `actions.py` 重复定义 `delete_project`（真 bug）

- 第一次定义：约 L350（删 projects + tasks + materials + outputs）
- 第二次定义：约 L783（只删 projects + tasks）
- Python 后定义覆盖前定义 → **实际生效的是 L783 那份**：不删 `ext_talk_studio_materials` / `ext_talk_studio_outputs` / `ext_talk_studio_shots` → 删项目后留孤儿行。
- 两份都**不删磁盘文件**（uploads / downloads 下该项目产物），需判断是否要删（建议：只删 DB 行，不动文件 → 保持可恢复；但至少在 summary 说明）。
- 另外 `shots` 表（v0.23+）也要清。
- 建议：只留一份，删 5 张表（shots / materials / outputs / tasks / projects）。

### B. 定义但全插件无人调用（候选死代码）

| 文件 | 函数 | 行号 |
|---|---|---|
| actions.py | `_output_brief` | 222 |
| services.py | `tts_models_for` | 446 |
| services.py | `_fix_wav_header` | 638 |
| services.py | `audio_duration_any` | 669 |
| timeline.py | `probe_video` | 30 |
| timeline.py | `synth_guzheng` | 367 |
| remotion_edit.py | `runtime_status` | 52 |

（扫描方法：AST 取顶层 def 名，正则 `\bname\b` 在 10 个 .py 全文统计；计数 ≤1 的判为未引用 → 需 CLI 复核有没有 getattr / 字符串动态调用 / UI 调。）

### C. 未使用的 import

- `timeline.py`: `os`、`tempfile`
- `local_dh.py`: `time`
- （`from __future__ import annotations` 不算）

### D. 静态检查过的事实

- `config.json` 54 个 `mcp_tools`，`action` 全部能在 `actions.py` 顶层 def 里找到 ✓
- `ui/app.js` 里 `call("…")` 的 40 个 action 全在 config 里 ✓；14 个 action 没被 UI 调（storyboard 系列 / illustrate / run_pipeline / list_materials / list_outputs / qa_report）→ 走 Agent 工具路径，非死代码
- 无未定义名（10 个 .py 的 Name-Load 集合 ⊆ 模块内定义 ∪ 内置）✓
- 无裸 `except:`；无 TODO/FIXME
- 长函数（≥150 行）：`auto_edit` 241、`update_script` 178、`gen_shot_video` 168、`assemble_storyboard` 152、`gen_video` 150、`storyboard.normalize_script` 231 → 只评估，不强制拆（拆了 diff 大）

## 3. 待 CLI 复核 / 补查的方向

- `actions.py` 里是否还有「后定义覆盖前定义」以外的语义重复（例如同逻辑多份实现）
- `services.py` 里是否有死分支 / 大段注释掉的代码
- `storage.py` 的 `_migrate` / `_DEFAULTS` 有没有与实际列不一致的项
- `happywan.py` / `storyboard.py` 与 `actions.py` 的调用参数是否一致（签名漂移）
- `ui/app.js` 有没有调用已删除的字段 / 写的字段名 BACKEND 不认（轻量核对即可）
- 文档（README / skills）里的事实错误（例如工具数、版本号、已删功能）
