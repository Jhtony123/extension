---
name: finance_copilot
description: 泉市财务管理插件说明书：查询经营总览/BEP/日清/渠道穿透，改参数重算模型，导入门店真实数据，更新尽调记录。
---

# 泉市财务管理 · 使用说明（给 AI 与财务 1 号位）

插件是鲜切牛肉火锅**单店财务经营驾驶舱**，数据全部落本地 SQLite（`data/extensions/quanshi_finance/plugin.db`）。

## 什么时候用
- 问「这个月能不能保本 / BEP 多少 / 利润多少 / 渠道折扣影响多大」
- 看资金日清与牛肉食材日清灯号、红灯事项
- 调客单价、翻台率、房租、牛肉成本率、渠道占比后重算
- 把门店真实 CSV（POS / 银行流水 / 屠宰过磅 / 平台账单）导入替换演示数据
- 填入职尽调清单

## 信息架构（v0.3）
- 顶层四入口：**总览**（年/月/日）· **采购驾驶舱**（页内一条统一标签栏：驾驶舱总览 / 出肉差异 / 应付与账龄 ｜ 采购订单 / 付款台账 / 供应商管理 / 供应链总览）· **门店**（多门店 / 日清对账 / 渠道穿透 / BEP 模型 / 梯队与穿透）· **基础数据**（门店档案 / 菜单与 BOM / 部位图谱 / 整牛分割 / 集团参数 / 数据对接·尽调）+ 口径说明
- **界面只读（P20 v0.20.0）**：UI 上没有任何「录入 / 登记」表单——数据一律来自系统对接同步、用户发表格让 agent 用工具导入（`import_csv` / `upsert_*` / `po_upsert` / `receive_upsert` / `slaughter_upsert` / `payment_upsert` / `upsert_store_daily` / `add_non_sales` 等）。保留可编辑的只有参数与主数据类（经营参数、门店档案、渠道、部位参数、阈值、供应商新增、应付期初维护、CSV 导入面板）。采购订单抽屉是只读详情（订单信息栅格 + 阶段 + 牛只台账 + 验收/送宰/分割批次/付款记录）。
- 基础数据是底层：**门店档案**（每家门店一套完整资料：门店信息 + 该店独立经营参数）、菜单 BOM、部位参数、**集团参数**（供应链 / 整牛 / 阈值，所有门店共用）
- 期间查询：`period_list` → `period_overview(period)`，period = `2026` | `2026-12` | `2026-12-05`
- **全局日期（顶栏筛选条）**：页面头部下方一条「全局日期」筛选条（年/月/日下拉 + 当前期间 + 回到最新月），切换后总览 / 采购 / 门店（含日清对账）全部按同一期间刷新；日清子页不再有单独的日期下拉。不受影响的只有静态参数类页面：基础数据、渠道穿透、BEP 模型
- 日维度录入：`upsert_purchase`（采购批次+分割出成）、`upsert_store_daily`（门店营业额/客流）；基础数据修改 `update_store` / `update_cut` / `update_channel` / `set_param`
- **梯队与穿透（门店 · #/tier，v0.4）**：`tier_matrix`（A-D 部位毛利贡献梯队）、`bom_bridge`（双层 BOM 差异穿透：供应链价差/分割量差 + 门店切配量差/损耗量差 + 待归因）、`add_non_sales` / `delete_non_sales`（非销售耗用：员工福利/招待/报损）
- **灯号看板**：`light_board(date_from,date_to)` 按日 × 资金/食材/券红黄绿灯矩阵 + 红灯明细（挂在日清页顶部）
- **单店 BEP 三视图**：`get_bep` 的 `stores` 字段（会计/现金流/渠道 BEP + 堂食/团购/外卖渠道净贡献）
- **对照案例**：`get_wholecow` 的 `case` 字段（1 头活牛 24,000 元 / 240 斤净肉 → 200 元/kg，逐部位对比基线）
- **账务铁律**：总账不设「材料成本差异」科目；价差/量差只在管理报表层拆解，不回写总账
- **供应商主数据（采购 · #/suppliers，v0.5）**：`list_suppliers`（全部类型：屠宰分割/牛肉批发/蔬菜/酒水/包材/冷链/设备/物业/系统服务…，含采购台账统计）、`upsert_supplier`（code 留空自动 S0xx）、`delete_supplier`（被采购引用时拒绝）；采购日录入的「供应商」下拉来自这里且**只列屠宰分割类**（整牛采购口径统一，其他类型供应商不能用于整牛批次），`upsert_purchase` 可传 `supplier_code`、`processing_rate`（加工费 元/kg 胴体，留空取集团参数 sc_processing_rate）。**批次成本 = total_cost（胴体×单价）+ processing_fee（胴体×加工费）**；采购设计文档见 `docs/PRD-采购模块.md`
- **牛只台账逐头 P18（v0.18.0）**：每个 PO 按头数自动生成占位牛只（`PO-261214-01-01`，`animal_list` 可查），耳标号在验收时可选逐头登记（`receive_upsert` 的 `animals`）；送宰 `slaughter_upsert` 可用 `animals` 指定哪几头；分割 `upsert_purchase` 用 `animal_weights` 给逐头胴体重（不传 = 一批 1 头、均分）；牛只状态 在途→待宰→在屠→已分割→已入库 自动派生；出肉差异「牛只数」由逐头台账驱动（无台账才退回按送宰单分摊）；单头成本 = 活重×单价（按头则单价）+ 胴体重×约定加工费率；改耳标/重量用 `animal_update`。系统不强迫逐头录，不填按占位号+平均分；要精细到每头成本就录耳标和逐头重量。
- **采购订单建模 P17（v0.17.0）**：`po_type` = LIVE（活牛，默认）/ MATERIAL（物料：配菜·酱料·包材，`items` JSON 明细行，只有 已下单→已结算）；活牛单阶段按头数进度推导（`progress.stages`、`is_partial`、`status_text` 如「已验收 1/3 头」），支持部分验收、分批送宰、多头分送不同屠宰场（`houses`）；批次头数按送宰单分摊（`_batch_heads_map`）
- **采购闭环 P1（v0.2.0，不做审批/权限）**：`procurement_cockpit` 看在途/待宰/在屠/在库/应付/超期 KPI 与红灯清单；`po_list` / `po_get` / `po_upsert` / `po_delete` 维护买牛订单（供应商限活牛养殖/活牛批发/牛肉批发）；`receive_upsert` 验收过磅并回写金额与活重差异；`slaughter_upsert` 登记送宰（屠宰场须屠宰分割类）；`payment_list` / `payment_upsert` 登记定金/尾款/加工费/运费（必须挂单、不得超应付余额，状态仅已付/已冲销）
- **采购首页 P2（v0.3.0）**：`procurement_cockpit` 返回 hero / 4 卡 / pipeline / payable；`procurement_pipeline` 7 节点完成与卡住；`payable_by_supplier` = 期初 + 本期应付 − 已付；`opening_list` / `opening_upsert` 维护期初（仅活牛类与屠宰分割）；`inventory_balance` 派生结存（出成 − 三配）；`upsert_purchase` 可传 `po_no` / `slaughter_no`，不传则自动匹配送宰单
- **出肉量差异 P3（v0.4.0）**：`yield_variance` 按批次比较理论出肉 vs 实际分割，四级灯（正常/关注/预警/异常）；`yield_variance_detail` 看分部位。阈值 `yield_var_green/yellow/red/min_kg` 可用 `set_param` 改。`payable_by_supplier` 每行带 aging 四档
- **出肉差异来源分段 + 驾驶舱分板块 P4（v0.5.0）**：批次归属 `source_code`（牛源供应商）/ `slaughter_house_code`（屠宰场）；`yield_variance` 返回 `by_source` / `by_channel`（活牛养殖直采·活牛批发·牛肉批发）/ `by_slaughter` 三段汇总与每行归属字段，`yield_variance_detail` 带 `attribution`；`upsert_purchase` 可传 `source_code`、`slaughter_house_code`。`#/cockpit` 拆为 3 个板块 tab：总览（结论条 + 4 卡 + 采购进度 7 格 + 红灯 + 成本构成）/ 出肉差异（分部位·牛源供应商·渠道类型·屠宰场 四维切换）/ 应付与账龄（v0.14.0 采购进度为 7 张独立卡片，点击开抽屉看节点 PO 明细，不跳页；v0.13.0 起移除独立「采购管线」tab：7 节点进度并入总览「采购进度」，卡住节点并入红灯清单「管线挂起」类）
- **红灯清单卡片化 P5（v0.6.0）**：`procurement_cockpit` 的 `alert_groups` 按类目（出肉异常 / 应付超期 / 活重差异 / 屠宰率）分组，带 count / danger / warn / amount / items；`alert_summary` 给 total / danger / warn / kinds；告警自带 doc_no / party / amount / rate。页面按类目卡片呈现，严重红 / 关注黄，默认每类预览 4 条可展开、可折叠类目
- **宽屏自适应 P6（v0.7.0）**：页面容器由 1180px 固定上限改为流式（最大 2200px）；浏览器最大化时 ≥1400px 总览「红灯清单 + 成本构成」并排、≥1500px 出肉差异「维度汇总 + 批次明细」并排，≤1100px 回落单列
- **部位成本分摊 P11（v0.12.0）**：集团参数 `cost_alloc_method`（1 系数法 exp_coef 默认 / 2 售价法 / 3 均摊法）；分部位表与明细抽屉带 系数、单位成本、理论成本、实际成本；单位成本 = 可分摊成本 ÷ Σ(cow_kg×exp_coef) × exp_coef
- **出肉成本 P10（v0.11.0）**：出肉差异的批次 / 分组 / summary 都带成本金额（purchase_cost 采购额、processing_fee 加工费、total_cost 总成本、cost_per_head 单头成本、cost_per_kg_carcass、cost_per_kg_actual 实际出成成本/kg、cost_per_kg_theory、cost_gap_per_kg）；页面「出肉差异」与明细抽屉展示单头成本、实际出成成本
- **出肉数量与出肉率 P9（v0.10.0）**：出肉差异的批次/分组/summary 都有 `heads`、`carcass_per_head`；分部位有 `theory_rate`（标准出肉率 = 部位 cow_kg ÷ cow_weight_kg）、`actual_rate`（实际出成 ÷ 该批胴体）、`rate_gap_pp`；明细抽屉展示 头数 / 胴体 / 出肉率 / 偏差 与口径说明
- **出肉差异点击联动 P8（v0.9.0）**：出肉差异板块里点等级 chip 或维度汇总行可筛选下方批次明细（带筛选条与清除）；红灯「出肉异常」条目点击直接跳转并打开该批分部位；`yield_variance` 每行新增 `cuts_bad`（非绿灯部位名）
- **全屏信息密度 P7（v0.8.0）**：≥1500px 顶部 chrome 压紧（数据区上移约 145px），页面标题+说明与子页 tab 同行，驾驶舱期间 chip 与板块 tab 同行，指标数字 28/30px、表格 13px

## 常用查询
- 总览：`quanshi_finance__overview`（月营收/边际贡献率/三种 BEP/安全边际/日清灯号/红灯）
- 参数（两层独立）：**集团参数** = supply / wholecow / threshold（14 项）→ `get_params()` 查看、`set_param(key,value)` 修改；**门店参数** = 每店一套 base/fixed/variable/cashflow（21 项）→ `get_params(store_code=…)` 查看、`set_store_param(store_code,key,value)` 修改。两层互不覆盖；rent/labor/other_fixed 与门店信息表同步。集团模型 = 各门店模型加总（营收/固定费用相加、边际贡献率按营收加权）
- BEP 与敏感性矩阵：`quanshi_finance__get_bep`
- 日清：`quanshi_finance__get_cash_daily` / `quanshi_finance__get_beef_daily`（date_from/date_to/channel|cut/light）
- 渠道穿透：`quanshi_finance__get_channels`；改渠道：`quanshi_finance__update_channel`
- 标准成本：`quanshi_finance__get_bom` / `get_recipes`；改部位：`quanshi_finance__update_cut`
- 整牛分割：`quanshi_finance__get_wholecow`
- 部位图谱：`quanshi_finance__cut_atlas`（可按 cut 过滤单部位）；管理页 `#/atlas` 可点击牛体分区查看/修改部位参数
- 补录图谱参考部位（脖仁/三花趾/牛尾/牛骨/牛油，资料包未收录）：`quanshi_finance__add_cut`
- 券台账：`quanshi_finance__get_vouchers`（platform/date_from/date_to）
- 供应链视角：`quanshi_finance__sc_overview`（采购/出成/三配/内部结算损益，支持 date_from/date_to）、`sc_batches`（date_from/date_to/limit）、`sc_deliveries`（date_from/date_to/store_code/slot/cut）
- 采购闭环：`quanshi_finance__procurement_cockpit`、`po_list` / `po_get` / `po_upsert`、`receive_upsert`、`slaughter_upsert`、`payment_list` / `payment_upsert`
- 采购 P2：`procurement_pipeline`、`payable_by_supplier`、`opening_list` / `opening_upsert`、`inventory_balance`
- 采购 P3：`yield_variance`、`yield_variance_detail`
- 多门店视角：`quanshi_finance__list_stores`（各店接货/BEP/牛肉成本率，支持 date_from/date_to）、`store_detail`（store_code 必填，支持 date_from/date_to）
- 期间过滤约定：以上工具统一以 `date_from` / `date_to`（`YYYY-MM-DD`，闭区间，空串不限）过滤；按「年」时传 `YYYY-01-01`~`YYYY-12-31`，按「月」传 `YYYY-MM-01`~`YYYY-MM-31`，按「日」传同日
- 尽调：`quanshi_finance__get_dd` / `update_dd`
- 数据源：`quanshi_finance__get_sources`；导入：`quanshi_finance__import_csv`

## 口径红线
1. 带【待实测校准】/【调研推算】的参数只能做结构演示，**不得对外报数**。
2. 变动成本率与渠道穿透加权边际贡献率差异应 ≤ 2pt，否则先查重复/漏计。
3. 渠道实收占比合计须 = 100%。
4. 损耗量 = 期初 + 标准净料 − 期末盘点 − 理论销量；理论销量永远用标准净料反推。
5. 私户/个人收款码收款一律红灯，单独登记。
6. 现金流 BEP 剔除折旧摊销、计入本息/分期/补缴/资本支出；利息已费用化时本息只计本金。

## 改数后
每次改参数/渠道/部位，工具会返回重算后的 model；回报用户时给出变化前后对比（月营收、边际贡献率、BEP、利润）。

## 管理页
`/ext:quanshi_finance` 或直接打开独立页 `http://127.0.0.1:8765/extensions/quanshi_finance/ui/`。10 页：经营总览 / 经营参数 / 标准成本 / 整牛分割 / 部位图谱 / 日清对账 / 渠道穿透 / BEP 模型 / 尽调对接 / 口径说明。
