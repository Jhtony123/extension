# Chat instruction index · quanshi_finance / 采购闭环

- Workspace: `D:\DesktopAgent\extensions\user\quanshi_finance`
- Status: done（P1 完成：T004 注册/前端骨架，T005 补齐三页函数 + 文档 + 10 条用例全过）
- Current focus: P1 已验收（节点 ①买牛 PO / ②活牛验收 / ③付款 / ④送宰 / 驾驶舱）；下一步 P2（加工费结算 / 入库 / 库存）
- Mode next: plan（P2）

## Documents

| File | Role | Updated |
|---|---|---|
| chat/README.md | 本索引 | 2026-12-29 |
| chat/00-brief.md | 简报：目标 / 范围 / 非目标 / 验收 | 2026-12-29 |
| chat/01-todo-p1.md | 给 Cursor 的 P1 任务书（只做 P1，不改口径） | 2026-12-29 |
| docs/PRD-采购模块.md | PRD v3.0：财务统一数据看板（只做承载/汇总/计算，不做审批与权限；9 节点闭环、状态机、报表、指标灯、数据模型、ERP 数据同步、分期） | 2026-12-29 |
| docs/采购闭环-实施方案-Cursor.md | Cursor 施工图：DDL、工具签名、状态推导、页面 id、验收用例（Sprint 1/2/3）；无审批字段 | 2026-12-29 |
| SPEC.md / README.md / skills/finance_copilot/SKILL.md | 现有规格与说明（实施后须同步） | — |

## Read order（Cursor 开工前）

1. chat/README.md
2. chat/00-brief.md
3. chat/01-todo-p1.md
4. docs/采购闭环-实施方案-Cursor.md
5. docs/PRD-采购模块.md（背景；P1 只做 §4 的 ①②③④ 节点）

## 运行方式（Desktop 侧）

```powershell
python "D:\DesktopAgent\skills\coding_cli\scripts\run_coding_cli.py" --provider cursor --workspace "D:\DesktopAgent\extensions\user\quanshi_finance" --mode write --prompt-file "D:\DesktopAgent\extensions\user\quanshi_finance\chat\00-brief.md"
```

| chat/turns/T001-write.md | T001 索引包（P1 write） | 2026-12-29 |
