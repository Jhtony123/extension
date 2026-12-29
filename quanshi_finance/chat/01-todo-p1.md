# 01-todo · P1 任务书（Cursor 逐条执行）

> 施工图在 `docs/采购闭环-实施方案-Cursor.md` §2，本文只列**做事的顺序与勾选清单**。
> 每一步做完可停下来验证，不要一口气写完再测。

## A. Schema（10 分钟）

- [ ] A1 `schema.sql` 末尾追加 4 张 P1 表：`ext_qsfin_po`、`ext_qsfin_po_receive`、`ext_qsfin_slaughter_order`、`ext_qsfin_payment`（DDL 抄实施方案 §2.1）
- [ ] A2 `schema.sql` 追加 4 张 P2/P3 空表：`ext_qsfin_proc_fee`、`ext_qsfin_inventory_move`、`ext_qsfin_inventory_count`、`ext_qsfin_recon`（字段按 PRD §8.2）
- [ ] A3 `seed_mock._migrate()` 补 `sc_purchases` 三列：`po_no` / `slaughter_no` / `live_weight_kg`（幂等）
- [ ] A4 `seed_mock.seed_all(reset=True)` 的清表清单加入 4 张新表
- [ ] A5 `supply_seed.seed_suppliers` 增加 `S015 临安牧歌生态养牛场（活牛养殖）`、`S016 杭州牛源活牛批发行（活牛批发）`

## B. 后端工具（`actions.py` + `config.json`）

- [ ] B1 `_next_no(conn, prefix, table, col)` 单号生成（`PO-` / `YS-` / `SZ-` / `FK-`）
- [ ] B2 `_payable_of(conn, po_no)`：应付 = 活牛 amount + 运费(送宰单 freight) + 加工费(批次 processing_fee)；已付 = payment 合计；返回 `{live, freight, proc, total_due, paid, total_balance}`
- [ ] B3 `_po_status(conn, po)`：按单据实时推导 8 个状态并回写 PO 缓存列（用 try/except 兼容空表）
- [ ] B4 `po_list(date_from, date_to, status, q)` → 每行附 `received_heads / live_weight_kg / actual_amount / paid_amount / payable_balance / stage`
- [ ] B5 `po_get(po_no)` → `{po, receives, slaughter_orders, payments, batches, payable}`
- [ ] B6 `po_upsert(...)` 校验：供应商类型 ∈ {活牛养殖, 活牛批发, 牛肉批发}；头数/活重/单价 > 0；屠宰场（若传）必须屠宰分割类；`amount = per_head ? 头数×价 : 活重×价`；编号自动 `PO-YYMMDD-NN`
- [ ] B7 `po_delete(po_no)`：有验收 / 送宰 / 付款则拒绝
- [ ] B8 `receive_upsert(...)`：累计头数 ≤ PO 头数；回写 PO amount 与 live_weight_kg；算 `weight_diff_rate`，|diff| > 3% 在 summary 里提示 ⚠
- [ ] B9 `slaughter_upsert(...)`：PO 必须已验收；送宰头数（累计）≤ 验收头数；屠宰场必须屠宰分割类；编号 `SZ-YYMMDD-NN`
- [ ] B10 `payment_list(...)`（含按 kind 汇总）与 `payment_upsert(...)`（单据存在、金额 ≤ 应付余额、`已支付` 时写 `paid_at`、编号 `FK-YYMMDD-NN`）
- [ ] B11 `procurement_cockpit()`：6 kpis + todos + alerts + cost_mix（规则见实施方案 §2.4）
- [ ] B12 `config.json` 加 9 个工具（JSON 见实施方案 §5.3），`version` 升到 `0.2.0`

## C. 前端（`index.html` / `app.js` / `styles.css`）

- [ ] C1 `GROUPS` purchase.subs = `["cockpit","po","purchase-entry","payments","suppliers","supply"]`；`loaders` 加 `cockpit` / `po` / `payments`
- [ ] C2 `index.html` 采购 section 加 3 个 `.subtab[data-subpage]` + 3 个 `.subpage[data-subpage-panel]`（DOM 骨架见实施方案 §2.5）
- [ ] C3 `loadCockpit()`：6 KPI `.stat` + 待办列表（可跳转）+ 红灯清单 + 成本构成 `.bar-row`
- [ ] C4 `loadPo()`：`#po-summary-strip` 汇总 + 工具条（新建 / 状态筛选 / 搜索）+ 列表（阶段进度点）+ 行点击开抽屉
- [ ] C5 PO 抽屉：查看态（时间线 + 验收 / 送宰 / 付款记录）与新建态（表单 + 实时订单金额）；内联「录入验收 / 登记送宰 / 登记付款」小表单
- [ ] C6 `loadPayments()`：汇总条（按 kind）+ 筛选 + 列表 + 新增付款抽屉
- [ ] C7 样式：`.stage-dots`、`.timeline`，复用 `.pe-drawer` / `.pe-table`（若抽公共类请全局一致）
- [ ] C8 全局日期（`gRange()`）在驾驶舱 / PO / 付款三页均生效

## D. 演示数据

- [ ] D1 `supply_seed.seed_supply` 末尾生成 8–10 张 PO + 验收 + 送宰 + 付款（最近 10 天），并回填最近 8 天 `sc_purchases.po_no`；留 2 张 `ORDERED`、1 张 `RECEIVED`、1 张超期未付
- [ ] D2 重复调用不重复插数（`INSERT OR IGNORE` 或先查计数）

## E. 文档同步

- [ ] E1 `SPEC.md`：信息架构（采购子页 6 个）、新表、新工具
- [ ] E2 `README.md`：变更记录一行 + 版本
- [ ] E3 `skills/finance_copilot/SKILL.md`：9 个新工具一句话

## F. 自验

- [ ] F1 `node --check ui/app.js`；`python -m py_compile actions.py seed_mock.py supply_seed.py`；`json.load(config.json)`
- [ ] F2 后端 10 条用例（实施方案 §6.2）逐条跑，记录输出
- [ ] F3 Playwright 冒烟（可选）：cockpit 渲染 / PO 新建→验收→状态变化 / 付款超额提示
- [ ] F4 回复里给出：文件清单、表/工具/页面清单、验收输出、遗留
