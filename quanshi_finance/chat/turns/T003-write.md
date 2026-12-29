# Desktop → Agent CLI · INDEX (T003 · 续 P1)

## Workspace
- ABS: D:\DesktopAgent\extensions\user\quanshi_finance   （独立 git 仓库，插件目录 = 仓库根）
- Index: chat/README.md

## Read order (mandatory)
1. chat/README.md
2. chat/00-brief.md
3. chat/01-todo-p1.md
4. docs/采购闭环-实施方案-Cursor.md（§2 Sprint 1 施工图）

## State（T001 中断，已落盘并提交）
- 已完成：schema.sql（P1 四表 + P2/P3 四空表）、seed_mock._migrate 补列、supply_seed 供应商 S015/S016 与演示数据
- 未完成：actions.py 9 个新工具及辅助函数、config.json 注册、ui/app.js、ui/index.html、ui/styles.css、README/SPEC/SKILL、自验
- 改前先 `git status`，别推翻已提交的 schema/seed

## This turn
- Goal: 完成 chat/01-todo-p1.md 的 B2–B12 → C1–C8 → E1–E3 → F1–F3，并自验
- Mode: write

## Constraints
- 只做 P1；不做审批/权限；不加依赖；不改现有 40 个工具名/action；不改 compute.py 口径
- 前端原生 JS，「列表优先 + 抽屉」
- 自验：node --check、py_compile、json.load、后端 10 条用例（实施方案 §6.2）
- 不要 push；不要开 IDE/GUI；不要输出 turn_* 标记

## Completion signal (soft)
- 全部完成后最后一行只写：本轮结束
