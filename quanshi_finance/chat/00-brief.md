# 00-brief · quanshi_finance 采购闭环 P1（买牛 → 验收 → 送宰 → 付款 → 驾驶舱）

## 背景

`quanshi_finance` 是 Desktop Agent 的用户插件（鲜切牛肉火锅 · 供应链 + 多门店财务经营驾驶舱）。
插件当前只有**屠宰批次**这一段（v1.1：列表优先 + 抽屉编辑，胴体 / 单价 / 加工费 / 出成）。
真实业务是 **先买牛 → 送屠宰场 → 屠宰分割 → 加工费结算 → 入库 → 三配门店 → 付款 → 对账**。

本次要补的是**闭环前半段（P1）**：

1. 采购订单 PO（买牛）
2. 活牛验收单（过磅 / 检疫）
3. 送宰单（委外加工单）
4. 付款台账（定金 / 尾款 / 加工费 / 运费）
5. 采购驾驶舱（老板首页：KPI + 今日待办 + 红灯清单）
6. 状态推导（ORDERED → RECEIVED → AT_SLAUGHTER → CUT_DONE → FEE_CONFIRMED → IN_STOCK → SETTLED → CLOSED）

## 范围（可写）

- `quanshi_finance/` 下所有文件：`schema.sql`、`seed_mock.py`、`supply_seed.py`、`actions.py`、`config.json`、`ui/index.html`、`ui/app.js`、`ui/styles.css`、`README.md`、`SPEC.md`、`skills/finance_copilot/SKILL.md`
- 主参考：`docs/采购闭环-实施方案-Cursor.md` §2（Sprint 1 施工图，逐条照做）
- 背景参考：`docs/PRD-采购模块.md`

## 系统边界（重要）

本插件**只做数据承载、汇总、逻辑计算**：**不做审批流、不做权限/登录、不做状态审批**。
- 单据没有「待审批 / 已审批 / 驳回」；录进来即生效（只做数据校验：类型不符、超头数、超余额、金额 ≤ 0 拒绝）
- 付款单 `status` 只有 `已付 / 已冲销`；字段用 `operator`（登记人）留痕，无 `approved_by` / `oa_no`

## 非目标（不要做）

- 不做 P2/P3（加工费结算单、入库单、库存流水、盘点、对账中心、ERP 接口）—— 只需在 schema 里**建空表**（`ext_qsfin_proc_fee` / `ext_qsfin_inventory_move` / `ext_qsfin_inventory_count` / `ext_qsfin_recon`）
- 不改现有 40 个工具的名字 / action / 参数含义；不改 `compute.py` 口径；不动 `upsert_purchase` / `sc_batches` / `sc_overview` 既有行为
- 不加任何依赖（无 pip、无 npm、无构建工具）
- 不改「采购日录入」已完成的列表优先 + 抽屉范式
- 不 push、不改数据目录 `D:\DesktopAgent\data\extensions\quanshi_finance\**`（库由插件运行时自己建/迁移）

## 验收（做完必须自验并把结果写进回复）

1. `node --check ui/app.js`、`python -m py_compile actions.py seed_mock.py supply_seed.py`、`config.json` 可被 `json.load`
2. 后端 10 条用例（见实施方案 §6.2）：供应商类型拦截、PO 建单、验收回写金额与差异率、超头数拦截、送宰、错误屠宰场拦截、定金付款、超余额拦截、po_get 详情、cockpit 结构
3. 前端（可选 Playwright）：`#/cockpit` 渲染、`#/po` 列表→新建抽屉→保存→行→登记验收、`#/payments` 汇总与校验

## 交付回复

列出：改了哪些文件、加了哪些表/工具/页面、验收命令与输出摘要、遗留问题。
