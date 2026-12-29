# Desktop → Agent CLI · INDEX (resume)

## Workspace
- ABS: D:\DesktopAgent\extensions\user\quanshi_finance
- Instruction library: D:\DesktopAgent\extensions\user\quanshi_finance\chat\
- Index: D:\DesktopAgent\extensions\user\quanshi_finance\chat\README.md

## Read order (mandatory)
1. chat/README.md
2. chat/00-brief.md
3. chat/01-todo-p1.md
4. docs/采购闭环-实施方案-Cursor.md（§2 Sprint 1 = 施工图）

## State (上一轮 T001 被中断，已落盘部分)
- 已完成：schema.sql 新增 P1 四表 + P2/P3 四空表；seed_mock._migrate 补列；supply_seed 供应商 S015/S016 + 演示数据
- 未完成：actions.py 的 9 个新工具与辅助函数、config.json 注册、ui/app.js、ui/index.html、ui/styles.css、README/SPEC/SKILL 同步、自验

## This turn
- Goal: 接着完成 chat/01-todo-p1.md 的剩余项（B2–B12 → C1–C8 → E → F），并自验
- Mode: write
- 先 `git status` / 读已改文件，避免重复改动；不要推翻已完成的 schema/seed

## Constraints
- 只做 P1；不做审批、不做权限；不加依赖；不改现有 40 个工具名/action；不改 compute.py 口径
- 前端原生 JS，「列表优先 + 抽屉」范式
- 改完跑：node --check、py_compile、json.load、后端 10 条用例（实施方案 §6.2）
- 不要 push；不要打开 IDE/GUI；不要输出 turn_* 标记

## Completion signal (soft)
- 全部做完后，最后一行只写：本轮结束
