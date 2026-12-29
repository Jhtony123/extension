# Desktop → Agent CLI · INDEX

## Workspace
- ABS: D:\DesktopAgent\extensions\user\quanshi_finance
- Instruction library: D:\DesktopAgent\extensions\user\quanshi_finance\chat\
- Index: D:\DesktopAgent\extensions\user\quanshi_finance\chat\README.md

## Read order (mandatory)
1. chat/README.md
2. chat/00-brief.md
3. chat/01-todo-p1.md
4. docs/采购闭环-实施方案-Cursor.md（§2 Sprint 1 是施工图，DDL/工具签名/状态推导/页面 id 全在里面）
5. docs/PRD-采购模块.md §4 / §5 / §8（背景与口径）

## This turn
- Goal: 按 chat/01-todo-p1.md 完成采购闭环 P1（PO / 活牛验收 / 送宰 / 付款台账 / 采购驾驶舱），并自验
- Mode: write
- Focus docs: chat/00-brief.md · chat/01-todo-p1.md · docs/采购闭环-实施方案-Cursor.md

## Constraints
- 只做 P1；P2/P3 只建空表，不写功能
- 不做审批、不做权限/登录；单据录进来即生效（只做数据校验）
- 不加依赖；不改现有 40 个工具的 name/action；不改 compute.py 口径
- 前端保持原生 JS，继续用「列表优先 + 抽屉」范式
- 改完跑验收：node --check、py_compile、json.load、后端 10 条用例
- 不要 push；不要打开 IDE/GUI
- 不要输出 turn_* 标记

## Completion signal (soft)
- 全部做完后，最后一行只写：本轮结束
