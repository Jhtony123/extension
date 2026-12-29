# Chat instruction index · quanshi_finance / 采购闭环

- Workspace: `D:\DesktopAgent\extensions\user\quanshi_finance`
- Status: P3 已上线（2a8c292 / 远程 24f8567）；T008 write · P4 实施中
- Current focus: P4 —— 出肉差异按「牛源/渠道/屠宰场」分段 + 驾驶舱 4 板块 tab（总览/管线/出肉差异/应付与账龄）
- Mode next: write → 验收 review

## P4 文档
- chat/05-prd-p4-source-tabs.md（设计稿：归属字段 / 分段返回 / tabs / 验收）
- chat/turns/T008-write.md（本轮索引包）

## P3 文档
- chat/04-prd-p3-yield.md（设计稿：口径 / 阈值 / 工具 / 前端 / 验收）
- chat/turns/T007-write.md（本轮索引包）

## P2 文档
- chat/02-prd-p2-cockpit.md（需求全文：A 首页 / B 管线 / C 自动串联 / D 期初 / E 验收 / F 返回结构）
- chat/03-todo-p2.md（勾选清单）
- chat/turns/T006-write.md（本轮索引包）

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
