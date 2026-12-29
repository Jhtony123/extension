# P2 任务清单（Cursor 逐项勾选）

> 需求全文：`chat/02-prd-p2-cockpit.md`（以它为准，本文件只是勾选顺序）
> 规模不小：分 3 个提交块做，每块做完先自验再继续。

## 第 1 块 · 数据层 + 后端工具

- [ ] 1.1 `schema.sql` 追加 `ext_qsfin_payable_opening`（DDL 见 02-prd §D1）
- [ ] 1.2 `seed_mock.seed_all(reset=True)` 清表清单加入 `ext_qsfin_payable_opening`
- [ ] 1.3 `supply_seed.seed_supply` 末尾写演示期初（S015 8000 / S016 5000 / S001 1200，`INSERT OR IGNORE`）
- [ ] 1.4 `upsert_purchase`：新增 `po_no=""`、`slaughter_no=""` 参数；未传时按 §C1 SQL 自动匹配送宰单；返回值 `data.linked = {po_no, slaughter_no, auto}` 或 `null`
- [ ] 1.5 `inventory_balance(warehouse="", store_code="", item="")`：结存 = Σ cut_output − Σ deliveries；返回含 `rows / totals / by_item`（§C3）
- [ ] 1.6 `opening_list()` / `opening_upsert(supplier_code, opening_amount, opening_date="", note="")`（§D2，含类型校验）
- [ ] 1.7 `payable_by_supplier(as_of="")`（§D3：opening + current_due − current_paid、overdue、totals）
- [ ] 1.8 `procurement_pipeline(date_from="", date_to="")`（§B：7 节点 done/stuck/heads/hint）
- [ ] 1.9 改 `procurement_cockpit` 返回新结构 `hero / kpis / pipeline / payable / alerts / cost_mix`（§F），保留旧 kpi 字段兼容；库存改用 `inventory_balance` 口径
- [ ] 1.10 `config.json` 追加 4 个工具：`procurement_pipeline` / `payable_by_supplier` / `opening_list` / `opening_upsert` / `inventory_balance`（5 个），版本升 `0.3.0`

## 第 2 块 · 前端

- [ ] 2.1 `index.html` 驾驶舱：加 `#ck-hero` 结论条、`#ck-kpis` 改 4 卡、`#ck-pipeline` 管线容器、`#ck-payable` 应付面板 + 期初抽屉（`.pe-drawer` 复用，id 前缀 `op-`）
- [ ] 2.2 `loadCockpit()` 重写：渲染结论条、4 卡、7 节点管线（可点击跳 `po` / `purchase-entry` / `supply`）、应付表（含合计行）、红灯、成本构成
- [ ] 2.3 管线 CSS：`.pipe / .pipe-node / .pipe-arrow / .has-stuck`，窄屏换行
- [ ] 2.4 「维护期初」按钮 → `#op-drawer`：列出供应商（活牛类 + 屠宰分割类）、填期初金额与日期 → `opening_upsert` → 刷新
- [ ] 2.5 采购日录入抽屉：顶部加一行「关联采购订单」显示（自动/手动下拉），`savePurchaseEntry` 传 `po_no`
- [ ] 2.6 Esc 关闭 `#op-drawer`（扩展全局 keydown）
- [ ] 2.7 `node --check ui/app.js`

## 第 3 块 · 文档 + 验收

- [ ] 3.1 `README.md` / `SPEC.md` / `skills/finance_copilot/SKILL.md`：新工具、首页结构、期初
- [ ] 3.2 后端 10 条用例（02-prd §E1）+ P1 原 10 条回归，隔离临时库跑，跑完删脚本
- [ ] 3.3 回复里给出：改动文件、新增表/工具、验收输出摘要、遗留
