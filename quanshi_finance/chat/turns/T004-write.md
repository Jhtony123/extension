# Desktop → Agent CLI · INDEX (T004 · 续 P1 收尾)

## Workspace
- ABS: D:\DesktopAgent\extensions\user\quanshi_finance   （独立 git 仓库，插件目录 = 仓库根）
- Index: chat/README.md

## Read order (mandatory)
1. chat/README.md
2. chat/00-brief.md
3. chat/01-todo-p1.md
4. docs/采购闭环-实施方案-Cursor.md（§2 Sprint 1 施工图 + §5 实现片段 + §6 验收）

## State（前几轮已落盘，先 `git status` / 读文件确认，不要推翻）
- ✅ schema.sql：P1 四表（ext_qsfin_po / ext_qsfin_po_receive / ext_qsfin_slaughter_order / ext_qsfin_payment）+ P2/P3 四空表
- ✅ seed_mock._migrate 补列（po_no / slaughter_no / live_weight_kg）；reset 清表清单
- ✅ supply_seed：供应商 S015 / S016 与 P1 演示数据
- ✅ actions.py：已写 9 个新工具与辅助函数（_next_no / _payable_of / _po_status / _po_stage / procurement_cockpit / po_list / po_get / po_upsert / po_delete / receive_upsert / slaughter_upsert / payment_list / payment_upsert），py_compile 通过，**但未自验**
- ⬜ 未做：config.json 注册 9 个工具（仍 40 个、version 0.1.0）· ui/index.html 三个子页 DOM · ui/app.js 三个 loader 与抽屉 · ui/styles.css · README / SPEC / SKILL 同步 · 后端 10 条用例自验

## This turn
- Goal: 收尾 P1 —— B12 config.json 注册 → C1–C8 前端三页（驾驶舱 / 采购订单 / 付款台账）→ E1–E3 文档 → F1–F3 自验
- Mode: write

## Constraints
- 只做 P1；不做审批/权限；不加依赖；不改现有 40 个工具名/action；不改 compute.py 口径
- 前端原生 JS，「列表优先 + 抽屉」
- 自验：node --check、py_compile、json.load、后端 10 条用例（实施方案 §6.2）
- 不要 push；不要开 IDE/GUI；不要输出 turn_* 标记

## Completion signal (soft)
- 全部完成后最后一行只写：本轮结束
