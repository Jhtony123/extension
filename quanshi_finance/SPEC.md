# 泉市财务管理插件（quanshi_finance）· SPEC

## 1. 范围三句
- 把《泉市鲜活牛肉店 · 财务 1 号位资料包 v0.2》的 DOC-01～DOC-07 口径落成一个本地财务驾驶舱插件。
- 模块：经营总览、经营参数、标准成本 BOM、整牛分割分摊、日清对账（资金/食材/券）、渠道穿透、三种 BEP + 敏感性矩阵、入职尽调与 CSV 数据对接。
- 内置接近真实的 mock 数据（2026-12-01 起 14 天，11 部位 × 14 天 × 9 通道），每项参数带数据状态标签，可逐项换成门店真实数据。

## 2. 数据模型（SQLite · `ext_qsfin_*`）
| 表 | 说明 | 来源口径 |
|---|---|---|
| `ext_qsfin_meta` | 门店名 / 期间 / 版本 | — |
| `ext_qsfin_params` | 参数唯一入口：base / fixed / variable / cashflow / wholecow / threshold | 06 参数输入 |
| `ext_qsfin_cuts` | 部位：进价、净料率、摆盘标准、公差、售价、经验系数、每头出成 | 02 参数_净料率 |
| `ext_qsfin_bom` | 鲜切菜品 BOM（堂食/外卖双口径由计算生成） | 02 BOM标准成本卡 |
| `ext_qsfin_recipe` | 多料配方（锅底/小料/丸滑/配菜/豆制品） | 02 配方BOM_多料 |
| `ext_qsfin_offcuts` | 边角料/副产品冲减 | 02 边角料冲减 |
| `ext_qsfin_channels` | 5 渠道：占比、折扣、佣金、投流、食材率、包材、税 | 06 渠道结构 / DOC-05 |
| `ext_qsfin_cash_daily` | 资金日清（T+0/T+1、灯号、差异原因） | 03 资金日清 |
| `ext_qsfin_beef_daily` | 牛肉食材日清（期初→期末闭环） | 03 牛肉食材日清 |
| `ext_qsfin_vouchers` | 代金券/套餐核销台账（含净到账、到账差异） | 03 代金券核销台账 |
| `ext_qsfin_dd` | 入职尽调 20 项（17 核心 + 3 补充） | inputs/due_diligence_fill.csv |
| `ext_qsfin_sources` / `ext_qsfin_import_log` | 数据源清单与导入记录 | — |
| `ext_qsfin_non_sales` | 非销售耗用登记（员工福利/招待/报损，按日期+部位+kg） | v0.4 新增 |
| `ext_qsfin_transfer` / `ext_qsfin_deliveries` | 内部调拨价 / 每日三配明细 | v0.2 |
| `ext_qsfin_suppliers` | 供应商主数据（全部类型：屠宰分割/牛肉批发/蔬菜配送/酒水饮料/包材耗材/冷链物流/设备维修/布草洗涤/物业租金/系统服务…），字段含联系人/电话/地址/主营品项/结算方式/账期天数/发票类型/税率/纳税人识别号/开户行账号/合同号/合同起止/状态/评级/对接人/首次合作日 | v0.5 新增 |
| `ext_qsfin_sc_purchases.supplier_code` | 采购批次→供应商主数据的外键（`_migrate` 自动加列并按名称回填） | v0.5 新增 |
| `ext_qsfin_store_params` | 门店独立参数（store_code + key + value + note）：每店一套完整 base/fixed/variable/cashflow；rent/labor/other_fixed 与 stores 表双向同步 | v0.6 新增 / v0.7 改为独立一套 |
| `ext_qsfin_po` | 采购订单（买牛）：头数 / 预估活重 / 计价 / 金额 / 屠宰场 / 定金比例 / 账期 / 推导状态 | P1 新增 |
| `ext_qsfin_po_receive` | 活牛验收单：头数 / 活重 / 检疫证 / 差异率；回写 PO 金额与实收活重 | P1 新增 |
| `ext_qsfin_slaughter_order` | 送宰单（委外加工）：头数 / 屠宰场 / 承运 / 运费 | P1 新增 |
| `ext_qsfin_payment` | 付款台账：定金 / 尾款 / 加工费 / 运费 / 其他；状态仅 `已付` / `已冲销`；`operator` 留痕 | P1 新增 |
| `ext_qsfin_proc_fee` / `ext_qsfin_inventory_move` / `ext_qsfin_inventory_count` / `ext_qsfin_recon` | P2/P3 空表，P1 只建表不写数据 | P1 铺路 |
| `ext_qsfin_sc_purchases.po_no / slaughter_no / live_weight_kg` | 屠宰批次挂 PO / 送宰单 / 验收活重 | P1 `_migrate` 补列 |
| `ext_qsfin_payable_opening` | 供应商应付期初（supplier_code PK，金额 / 日期 / 备注） | P2 新增 |

## 3. 关键计算（compute.py）
- 会计 BEP = 固定费用 ÷ (1 − 变动成本率合计)
- 现金流 BEP = (固定费用 − 折旧 + 现金流调整合计) ÷ 边际贡献率
- 渠道：折算食材率 = 标价食材率 ÷ (1 − 折扣率)；变动成本率 = 折算食材率 + 佣金 + 投流 + 包材 + 税；加权边际贡献 → 渠道穿透 BEP
- 敏感性：翻台率(1.5–4.5) × 牛肉率(28%–42%) 的月度利润 / 现金流盈余；客单价(70–120) × 牛肉率 的 BEP 所需翻台率
- BOM：毛料 g = 摆盘 g ÷ 净料率；单份成本 = 毛料 g ÷ 1000 × 进价；外卖口径 1.15 标价、12% 佣金、1.5 元包材
- 整牛：待分摊净成本 = 采购总成本 − 边角料冲减；相对售价法 ∥ 经验系数法

## 4. 工具（action）
overview / get_params / set_param / reset_mock / get_bom / update_cut / get_recipes / get_wholecow /
add_cut / cut_atlas / get_cash_daily / get_beef_daily / get_vouchers / get_channels / update_channel / get_bep /
sc_overview / sc_batches / sc_deliveries / list_stores / store_detail /
period_list / period_overview / update_store / get_store_daily / upsert_store_daily / upsert_purchase /
get_dd / update_dd / get_sources / import_csv
tier_matrix / bom_bridge / add_non_sales / delete_non_sales / light_board（v0.4 新增：梯队矩阵、双层 BOM 穿透、非销售耗用、灯号看板）
list_suppliers / upsert_supplier / delete_supplier（v0.5 新增：供应商主数据，含采购台账统计）
get_params(store_code) / set_store_param（v0.6 新增；v0.7 改为门店独立一套参数，集团参数 = 各店加总）
procurement_cockpit / po_list / po_get / po_upsert / po_delete / receive_upsert / slaughter_upsert / payment_list / payment_upsert（v0.2.0 P1 采购闭环：驾驶舱、PO、验收、送宰、付款；不做审批）
procurement_pipeline / payable_by_supplier / opening_list / opening_upsert / inventory_balance（v0.3.0 P2：管线、按供应商应付、期初维护、派生库存）
yield_variance / yield_variance_detail（v0.4.0 P3：胴体出肉量差异，理论 = 胴体 × Σ部位cow_kg/cow_weight_kg，实际 = Σ cut_output；四级灯 green/yellow/orange/red）
P4（v0.5.0）：批次归属 source_code / source_name / slaughter_house_code（sc_purchases 新列）；yield_variance 增 by_source / by_channel / by_slaughter 三段与 rows 归属字段、detail attribution；upsert_purchase 追加可选 source_code、slaughter_house_code；`#/cockpit` 拆 3 板块 tab（总览 / 出肉差异 / 应付与账龄；v0.13.0 P13 移除「采购管线」tab：7 节点进度条拆入总览「采购进度」紧凑 7 格，卡住节点拆入红灯清单「管线挂起」类），出肉差异内按 分部位 / 牛源供应商 / 渠道类型 / 屠宰场 切换

add_cut：补录图谱参考部位（脖仁/三花趾/牛尾/牛骨/牛油）到 ext_qsfin_cuts，status=【图谱补录·待实测】。

update_cut 改 plate_g / price_menu 时同步写回该部位 BOM 菜品的摆盘克重与售价，保证单份成本与毛利率口径一致。

## 5. 管理页（ui.mode=custom · 五入口 + 子页 subtabs，v0.3 信息架构）
顶层入口（ui.pages）：`#/overview` 总览 · `#/purchase` 采购 · `#/store` 门店 · `#/base` 基础数据 · `#/guide` 口径说明
子页（hash 可直达）：overview | cockpit, po, payments, suppliers, supply | stores, daily, channels, bep, tier | base-stores, bom, atlas, wholecow, params, data | guide
（v0.20.0 起 `store-entry` 页已撤：UI 不再提供任何「录入 / 登记」界面，数据走系统同步 / CSV 导入 / agent 工具；`upsert_store_daily` 等工具保留）
（v0.19.0 起 `purchase-entry` 页已撤：分割批次录入改为采购订单抽屉内的「分割批次 · 出成」小节，无 PO 的补录走 出肉差异页「＋ 补录批次」按钮；`upsert_purchase` 工具与后端不变）

### 5.1 全局年 / 月 / 日 维度（顶栏筛选条）
- `period_list`：有数据的年/月/日（来自门店日报）；驱动顶栏全局筛选条
- **顶栏全局筛选条**（#period-bar，位于页面头部与导航之间）：年 select(`#g-year`) → 月 select(`#g-month`，含「全年」) → 日 select(`#g-day`，含「全月/全年」) + 「当前期间」chip(`#g-label`) + 「回到最新月」按钮(`#g-reset`)。状态保存在前端 `gPeriod`，辅助函数 `gPeriodStr()`（`YYYY` / `YYYY-MM` / `YYYY-MM-DD`）、`gRange()`（→`date_from`/`date_to`）、`gDefaultDate()`（录入表单预填日期）
- 切换任一下拉即重新加载当前子页。作用范围：总览(`period_overview`) · 供应链(`sc_overview`/`sc_batches`/`sc_deliveries`) · 采购录入列表(`sc_batches` 期间) · 采购录入表单日期预填 · 门店对比(`list_stores`/`store_detail`) · 门店录入列表(`get_store_daily`) · 门店录入表单日期预填 · 日清对账(`get_cash_daily`/`get_beef_daily`/`get_vouchers`，含通道/部位汇总与灯号分布)
- 不受日期影响：基础数据（门店信息/BOM/参数/部位图谱）、渠道穿透、BEP 模型（静态参数模型）
- 后端支持 `date_from`/`date_to` 的工具：`get_cash_daily`、`get_beef_daily`、`get_vouchers`、`get_store_daily`、`sc_overview`、`sc_batches`、`sc_deliveries`、`list_stores`、`store_detail`；半开区间语义为 `date >= date_from AND date <= date_to`，空串=不限
- `period_overview(period)`：period = `2026` / `2026-12` / `2026-12-05`；返回集团营业额/客流/客单价、整牛采购/分割出成/制丸、内部结算额、供应链毛利、营业趋势（年→按月、月→按日）、各门店对比（营收、接客、内部结算、牛肉成本率、固定费用、BEP、安全边际）
- 各子页自身保留的局部筛选只剩「通道/部位/灯号/门店/时段/平台」等非日期维度；日期一律以顶栏全局为准

### 5.2 基础数据层
- 门店信息 `ext_qsfin_stores`：code/name/区域/地址/area_m2(面积㎡)/seats/tables/rent/labor/other_fixed/decoration(装修)/deposit(押金)/status/manager/open_date；`update_store` 可逐字段改
- 菜单与 BOM：`ext_qsfin_bom` + `ext_qsfin_recipe` + `ext_qsfin_cuts`（部位参数）
- 经营参数、整牛分割、部位图谱、数据对接/尽调

### 5.3 日维度录入（采购 / 门店）
- 采购日录入：`upsert_purchase(batch_no?, date, supplier, carcass_kg, unit_price, outputs, note?, supplier_code?, processing_rate?)`，outputs JSON（部位→kg，「碎肉/边角料」→边角料制丸）；同批次号覆盖；**整牛采购仅限「屠宰分割」类供应商**（传其他类型 supplier_code/supplier 报错）
- 批次加工费（v1.0）：`ext_qsfin_sc_purchases` 新增 `processing_rate`（元/kg 胴体，留空取集团参数 sc_processing_rate）、`processing_fee`（= 胴体 × 费率）；**批次成本 = total_cost（采购价）+ processing_fee**，total_cost 不含加工费；`sc_overview` / `period_overview` 的加工费改为各批次 `processing_fee` 合计（不再用胴体 × 参数重复估算）
- 采购日录入页（v1.1 列表优先 + 抽屉编辑）：主视图 = 台账列表（汇总 chip 条 + 新增按钮 + 供应商筛选 + 关键字搜索 + 行点击编辑）；新增/编辑均在右侧抽屉（日期/供应商/批次号、胴体/单价/加工费、批次成本与实时 chip、备注、出成网格、保存/取消）。不再有页面上方录入表单与「载入」回填
- 采购闭环 P1（v0.2.0）：`#/po` 列表优先 + 抽屉（新建 / 验收 / 送宰 / 付款）；`#/payments` 付款台账。全局日期作用于这三页。PO 供应商限活牛养殖 / 活牛批发 / 牛肉批发；屠宰场限屠宰分割。状态由单据实时推导：ORDERED → RECEIVED → AT_SLAUGHTER → CUT_DONE → FEE_CONFIRMED → IN_STOCK → SETTLED → CLOSED
- 采购首页 P2（v0.3.0）：`#/cockpit` 结论条 + 4 卡（本期采购 / 应付余额 / 超期 / 总仓在库）+ 7 节点管线（可点击跳转）+ 按供应商应付表（含期初）+ 红灯 + 成本构成。「维护期初」抽屉调用 `opening_upsert`。采购日录入未传 `po_no` 时自动匹配未分割完的送宰单。库存结存 = 分割出成 − 三配出库，不写 `inventory_move`
- 出肉量差异 P3（v0.4.0）：理论出成率 = Σ(部位 cow_kg，剔除碎肉/边角料) ÷ cow_weight_kg；单批理论 = 胴体 × 出成率；实际 = Σ sc_cut_output。差异率阈值 yield_var_green 0.015 / yellow 0.03 / red 0.05，|差异 kg| < yield_var_min_kg 0.5 直接绿灯。等级：正常 / 关注 / 预警 / 异常。`#/cockpit` 管线后有出肉面板，行点击抽屉看分部位；阈值走 `set_param`。应付表增加账龄列：未到期 / 1-30 / 31-60 / 60+（期初不进账龄）
- 出肉差异来源分段 P4（v0.5.0）：`yield_variance` / `yield_variance_detail` 增加按牛源供应商（source）/ 渠道类型（channel：活牛养殖直采 / 活牛批发 / 牛肉批发 / 未归属）/ 屠宰场（slaughter house）的汇总与批次归属；归属优先级 PO.supplier_code → 批次 source_code → 空；屠宰场 slaughter_order.slaughter_house_code → 批次 slaughter_house_code → 屠宰分割类 supplier_code。`#/cockpit` 改为 4 板块 tab。
- 部位成本分摊 P11（v0.12.0）：集团参数 `wholecow.cost_alloc_method`（数值：1 系数法（默认）2 售价法 3 均摊法，可 set_param 或页面「阈值」抽屉切换）。系数法：可分摊成本 = 整牛采购成本 + 加工费 − 边角料冲减；部位单位成本 = 可分摊成本 ÷ Σ(cow_kg × exp_coef) × exp_coef。`yield_variance` 的 `cut_summary` 与 `yield_variance_detail.cuts` 增 `exp_coef`、`unit_cost`、`theory_cost`、`actual_cost`；`summary` 增 `cost_method` / `cost_method_label` / `unit_cost_avg`；`std` 增 `cost_method*`、`unit_cost_coef`、`unit_cost_rel`、`unit_cost_avg`；返回顶层增 `cost_alloc_methods`。`amount_impact` 随之按所选方法重算。
- 出肉成本 P10（v0.11.0）：`yield_variance` / `yield_variance_detail` 批次行增 `unit_price`（元/kg 胴体）、`purchase_cost`（胴体×单价）、`processing_fee`、`total_cost`、`cost_per_head`（单头成本 = total_cost ÷ heads）、`cost_per_kg_carcass`、`cost_per_kg_actual`（= total_cost ÷ 实际出肉 kg）、`cost_per_kg_theory`（= total_cost ÷ 理论出肉 kg）、`cost_gap_per_kg`（实际 − 理论，>0 为出肉不足导致每 kg 成本上升）；summary 增 purchase_cost / processing_fee / total_cost / cost_per_head / cost_per_kg_actual / cost_per_kg_theory；分组增 total_cost / cost_per_head / cost_per_kg_actual。
- 出肉数量与出肉率 P9（v0.10.0）：`yield_variance` / `yield_variance_detail` 增 `heads`（每批牛只数 = 所属 PO 下单头数在批次数间整除分摊，未挂 PO 记 1 头）、`carcass_per_head`；summary 的 `heads` 为期间合计。分部位（cut_rows / cut_summary）增 `theory_rate`（标准出肉率 = 部位 cow_kg ÷ cow_weight_kg）、`actual_rate`（实际出肉率 = 实际出成 ÷ 该批胴体）、`rate_gap_pp`（差百分点）。分组（by_source / by_channel / by_slaughter）增 `heads`。
- 出肉差异点击联动 P8（v0.9.0）：前端 `yvFilter`（kind=level|cut|source|channel|slaughter）——点等级 chip 或维度汇总行 → 过滤下方批次明细并显示筛选条（N / 总数）与清除按钮，再次点击同一项取消；切维度或刷新数据自动清空。批次行新增 `cuts_bad`（该批非绿灯部位名），支撑「部位行 → 批次」联动。红灯清单「出肉异常」条目可点击 → 切到出肉差异板块并打开该批明细抽屉。
- 全屏信息密度 P7（v0.8.0）：≥1500px 时 `.head` / `.period-bar` / `.ext-nav` / `main` 内边距压紧（数据区上移约 145px）；`section[data-group]` 变两列网格（.page-head 与直接子 `.subtabs` 同一行，其余子元素跨列）；`[data-subpage-panel="cockpit"]` 三列网格（#ck-tabs 左、#ck-range 右同行、.ck-pane 跨列）；`.stat__num` 28px（≥1900px 30px）、`table` 13px、`.ck-hero` 15px、`.panel h3` 16px；出肉差异 `.yv-chips-row` 让 chips 与等级计数同一行；≥1900px 总览列比 2.35fr:1fr、`.ck-yv-two` 1fr:1.38fr。
- 宽屏自适应 P6（v0.7.0）：`.shell` 宽度 100%、最大 2200px（原 1180px 硬上限），`body` 左右内边距 `clamp(12px, 1.4vw, 30px)`；≥1400px 总览板块变为网格（#ck-hero / #ck-kpis 通栏，红灯清单 2.15fr + 成本构成 1fr 并排），≥1500px 出肉差异的维度汇总表与批次明细表并排（`.ck-yv-two`），≤1100px 红灯卡片单列。
- 红灯清单 P5（v0.6.0）：`procurement_cockpit` 新增 `alert_groups`（按类目：出肉异常 / 应付超期 / 活重差异 / 屠宰率；含 count/danger/warn/level/amount/items，danger 且金额最大在前）与 `alert_summary`（total/danger/warn/kinds）；每条告警带 `doc_no/party/amount/rate/sub/due_date`。前端按类目卡片展示：左侧严重度色带、严重/关注徽标、涉及金额、默认预览 4 条可展开其余/折叠，「出肉异常」卡片带跳转到出肉差异板块的入口。
- 产品设计文档：`docs/PRD-采购模块.md`（v3.0 财务统一数据看板（只做数据承载/汇总/逻辑计算，不做审批与权限）：单链账灯、9 节点闭环、PO 状态推导机、驾驶舱/单头成本卡/应付/库存/对账报表、指标红灯、数据模型、ERP 数据同步边界、分期与风险）
- 实施方案（Cursor 施工图）：`docs/采购闭环-实施方案-Cursor.md`（Sprint 1 P1 DDL/工具签名/状态推导/页面 id/验收用例；Sprint 2–3 概要）+ `chat/README.md`（Cursor 交接索引）
- 门店日录入：`upsert_store_daily(store_code, date, revenue, guests?)`，写 `ext_qsfin_store_daily`（date, store_code, revenue, guests, note）
- CSV 对接：`import_csv` 支持 store_daily / purchases / cut_output（以及 params/channels/cuts/cash_daily/beef_daily/vouchers/dd）
- mock 扩容：75 天（2026-10-01 ~ 2026-12-14），4 店 × 75 天门店日报 300 条、采购 172 批次、配送 9,900 条

### 5.33 经营参数分两层（经营参数页，v0.7 重构）
- **两层独立，不互相覆盖**：
  - **集团参数**（`ext_qsfin_params` 中 `supply` / `wholecow` / `threshold` 三组，共 14 项）：供应链（屠宰加工费、冷链单趟、内部结算加价率、标准胴体价）、整牛分割（采购总成本、胴体总重）、日清阈值与渠道基数。所有门店共用。
  - **门店参数**（`ext_qsfin_store_params`，每个门店一套完整的 `base` / `fixed` / `variable` / `cashflow` 四组，共 21 项）：月营业天数、餐位、翻台率、客单价、房租、物业能耗、人工、营销、折旧、其他固定、各项变动成本率、现金流调整项。门店之间互不影响。
  - 门店参数中的 `rent / labor / other_fixed` 与门店信息表双向同步（`update_store` 或 `set_store_param` 任一入口都会同步另一处）。
- **集团模型 = 各门店模型加总**：营收、固定费用、现金流相加；边际贡献率按营收加权（`compute.group_model_from_stores`）；总览、BEP、渠道穿透里的集团口径都用加总模型。敏感性矩阵用「按营收加权的集团等效参数」（`compute.group_params_from_stores`）。
- `get_params(group?, store_code?)`：不传 store_code = 集团参数 + 集团汇总模型 + `stores_summary`（各店模型一览）；传 store_code = 该门店的 21 项门店参数（value 为该店自己的值，`from_store_table` 标记 3 项同步字段）+ 门店模型
- `set_param(key, value)`：仅接受集团参数（supply / wholecow / threshold），传门店参数报错并提示用 `set_store_param`
- `set_store_param(store_code, key, value, note?)`：只改该门店自己的参数；集团参数报错提示用 `set_param`；rent/labor/other_fixed 同步写回门店信息表；无「继承 / 清除覆盖」概念
- 逐店模型：`get_bep.stores`、`list_stores`、`period_overview` 门店对比、`store_detail` 全部使用该店自己的参数集
- 演示数据（`supply_seed.seed_store_params`）：4 店各一套完整参数，差异见 `STORE_DIFF`（折旧按各自装修额 60 个月摊销、物业能耗、翻台率、客单价、牛肉食材率、设备分期、总部管理费、贷款本息）
- 旧库兼容：`_migrate` 检查 `store_params` 行数 < 门店数 × 门店参数项数 → 重建整套（旧版「覆盖」行会被替换成完整一套）
- 页面（v0.8 重构）：**基础数据 · 门店档案**（`#/base-stores`）= 一家门店一套完整资料：顶部门店卡片选择 + 门店模型摘要 + 门店信息表单（名称/区域/地址/店长/状态/开业日/面积/餐位/桌数/装修/押金）+ 该店 21 项独立经营参数（base/fixed/variable/cashflow）；租金/人工/其他固定在固定费用参数中维护并与门店信息表同步。**基础数据 · 集团参数**（`#/params`）= 14 项集团参数 + 集团汇总模型 + 「各门店独立参数模型」一览表（每行可跳转到对应门店档案）

### 5.34 供应商管理（采购 · #/suppliers，v0.5 新增）
- 主数据表 `ext_qsfin_suppliers`：屠宰场（临安屠宰场、衢州飞云屠宰场）、牛肉批发、蔬菜配送、丸滑豆制品、调味干货、酒水饮料、包材耗材、冷链物流、设备维修、布草洗涤、物业/租金、系统服务、服务耗材 共 14 家演示供应商
- `list_suppliers(supplier_type?, status?, q?)`：清单 + 按类型/状态分布 + 采购台账统计（`sc_purchases.supplier_code` 汇总批次/胴体kg/金额）+ 选项字典（类型/状态/结算方式）
- `upsert_supplier(code?, ...20 个字段)`：code 留空自动生成 S0xx（按已有最大号 +1）；code 存在则局部更新；同一次调用可同时指定 code + 字段
- `delete_supplier(code)`：被采购批次引用时拒绝（提示改 status），否则删除
- 采购日录入联动：`#pe-supplier` 由文本输入改为 `<select>`（数据来自 list_suppliers，屠宰分割类排前），`upsert_purchase` 新增 `supplier_code` 参数，写入批次时回填 `supplier` 名称；CSV 导入 purchases 也支持 supplier_code 列
- 页面：筛选（类型/状态/关键字）+「显示完整字段」开关（默认只显示 编码/名称/类型/主营品项/联系人/电话/结算/账期/状态/评级/对接人/采购批次/金额；勾选后展开地址/发票类型/税率/纳税人识别号/开户行账号/合同号/合同起/合同止/首次合作/备注）+ 逐格编辑即时保存 + 底部「新增供应商」表单 + 行尾删除
- 旧库兼容：`seed_mock._migrate` 自动 ADD COLUMN `supplier_code` 并回填「%屠宰%」批次为 S001；`ext_qsfin_suppliers` 为空时自动灌入演示清单

### 5.35 梯队与穿透（#/tier，v0.4 新增；跟随全局日期）
- `tier_matrix`：每头牛可出品份数（出成 × 净料率 ÷ 摆盘克重）× 单份毛利 = 每头毛利贡献 → 累计占比分档：A ≤70%、B 70–90%、C 90–100%、D = 单份毛利 ≤0 或毛利率 <20%
- `bom_bridge(date_from, date_to, cut?)`：双层 BOM 差异穿透（正=有利，负=泄漏）
  - 供应链层 `supply`：价差 =（实际胴体均价 − `cow_std_unit_price`）× 胴体kg；分割量差 =（实际出成 − 标准出成 × 头数）× 部位单位成本（边角料以采购批次 `offcut_kg` 为实际）；副产品冲减
  - 门店层 `store`：出成量差 =（实际出成 − 标准净料）× 内部结算价；损耗量差只计超出 `beef_loss_green` 的部分（阈值按「日×部位」逐行判定后汇总）；异常损耗与 `ext_qsfin_non_sales` 对冲，剩余为「待归因」
  - 两端口径交叉提示已写在返回 `notes`
- `add_non_sales(date, cut, kind, kg, note)` / `delete_non_sales(id)`：非销售耗用登记（员工福利/招待/报损/其他）
- `light_board(date_from, date_to)`：按日 × 三维度（资金/食材/券核销）红黄绿灯矩阵 + 汇总 + 红灯明细；挂在「门店 · 日清对账」页顶部
- 页面结构：① 供应链层 ② 门店层 ③ 非销售耗用登记 ④ A-D 梯队矩阵

### 5.36 单店 BEP 三视图与对照案例（v0.4 新增）
- `get_bep` 新增 `stores`：每店 会计 BEP / 现金流 BEP / 渠道穿透 BEP、安全边际（会计/现金流）、渠道净贡献（堂食 / 团购 / 外卖）、月现金流盈余；固定费用取门店基础数据 + 折旧/现金流调整参数
- `get_wholecow` 新增 `case`：对照案例「1 头活牛 24,000 元 / 可售净肉 240 斤（120 kg）」，按相对售价法分摊 → 平均 200 元/kg，逐部位对比基线单位成本与菜品毛利率（案例口径，非实测）
- 新增参数 `cow_std_unit_price`（标准胴体采购单价，默认 72 元/kg，【待实测校准】）——旧库通过 `seed_mock._migrate` 的 `INSERT OR IGNORE` 自动补齐，不覆盖已有值
- 账务铁律（口径说明页）：总账/外账不设「材料成本差异」科目，实际成本入账；价差/量差只在管理报表层（梯队与穿透页）拆解

### 5.4 旧页面归位
- 原 dashboard（单店 BEP 总览）保留 `overview` 工具与 loadDashboard 代码未挂载；BEP 模型在「门店 · BEP 模型」
- supply → 采购 · 供应链总览；stores → 门店 · 多门店；daily/channels/bep → 门店；bom/atlas/wholecow/params/data → 基础数据

## 5.2 供应链 + 多门店（业务模式：统一采购整牛→屠宰分割→边角料制丸→每日三配→内部结算）
表：ext_qsfin_stores / ext_qsfin_sc_purchases / ext_qsfin_sc_cut_output / ext_qsfin_transfer / ext_qsfin_deliveries。
参数组 supply：sc_processing_rate（屠宰分割加工费 元/kg 胴体）、sc_logistics_trip（冷链单趟 元/趟）、sc_markup（内部结算加价率）。
- 供应链视角 #/supply：KPI（采购头数/胴体/出成率/制丸/内部结算收入/毛利）、内部结算损益、时段分布（早午晚）、分割出成条形图、采购批次表、配送明细（按门店/时段筛选）
- 多门店 #/stores：门店列表（接货kg、月内部结算额、估算月营收、固定费用、BEP、安全边际、牛肉成本率）；点行切换门店详情（部位/时段/日趋势）
- 内部结算价 = 整牛分摊单位成本（相对售价法）×(1+加价率)；牛肉丸按「碎肉/边角料」单位成本
- 供应链毛利 = 结算收入 + 副产品收入（非碎肉的边角料） − 采购成本 − 加工费 − 冷链
- mock：4 店（临安/余杭/萧山/滨江）、每日 2 头牛（周末 3 头）、3 时段 × 4 店配送，14 天约 1848 条配送明细

## 5.1 部位图谱页（#/atlas，v2 矢量分割图）
- SVG 标记由 `scripts/gen_atlas_svg.py` 生成到 `ui/atlas-svg.js`（window.ATLAS_SVG），页面 fetch 不需要，script 直接加载。
- 侧视牛体（牛头在左，含角/耳/眼/鼻/口/蹄/尾）：躯干连续分区 匙仁·匙柄（肩）→ 吊龙（背脊）→ 嫩肉（臀/后腿）→ 胸口油（前胸）→ 肥胸（胸腹侧）→ 牛腩（腹肋）→ 五花趾（后腿下段）；前腿下段 三花趾；头部 牛舌；尾部 牛尾。
- 参考分区（资料包 v0.2 未收录，虚线描边，灰字）：脖仁（颈背）、三花趾、牛尾、牛骨、牛油；点击显示参考参数 + 「补录到经营参数」按钮（add_cut）。补录前不进标准成本与整牛分摊。
- 底部虚线区：牛百叶、毛肚、碎肉/边角料（收录）+ 牛骨、牛油（参考）。
- 分区填充按部位进价做亮/暗色阶；选中高亮酸黄；无标签重叠（已程序化校验 bbox）。
- 点击（或键盘 Enter/Space）任一部位 → 右侧详情；改 7 个字段自动保存并重算；改摆盘/售价时同步写回该部位 BOM 菜品。
- 几何为解剖位置近似示意，仅用于财务口径对照，不作分割工艺依据。

## 6. 待办/边界
- 时间序列券台账按渠道结构折扣率 mock，正式用门店平台账单替换。
- 03 旧模板净料率（0.75/150g）与 02 v0.2（0.88/120g）冲突：插件统一采用 02 v0.2 口径，DOC-03 日清参数以 02 为准。
- 不做远程库、不做公司 Open API 直连；真实数据通过 CSV 导入或手动录入。

P14（v0.14.0）：`procurement_pipeline` / `procurement_cockpit.pipeline` 每节点追加 `items_done`、`items_stuck`（PO 摘要 po_no/date/supplier/heads/recv_heads/amount/status）与 `stuck_hint`；页面「采购进度」改为 7 张独立卡片，点击开抽屉看该节点明细（不跳子页）。

P15（v0.15.0）：顶层导航「采购」改名「采购驾驶舱」；原两层 tab（subtabs + #ck-tabs）合并为一条统一标签栏（驾驶舱总览/出肉差异/应付与账龄 + 采购订单/采购日录入/付款台账/供应商管理/供应链总览，data-subpage="cockpit" + data-ck 区分驾驶舱内 3 个板块，当前项高亮，期间 chip 在标签栏右侧）；openYieldDetail 加请求令牌，抽屉关闭后迟到结果丢弃。

P16（v0.16.0）：总览板块取消 ≥1400px 左右两栏（红灯清单 + 成本构成），改上下通栏；`.alt-grid` 固定 2 列（<1300px 单列），`.alt-row` 结构改为 严重标签 + 两行主区（alt-line1: 单号 + 右对齐数值；alt-meta 整行换行不再 ellipsis）；`#ck-mix` 改为 4 张 `.mix-card`（名称 / 金额 / 占比 / 进度条）+ 合计与单头均价脚注。

P17（v0.17.0）：采购订单建模修正。① 阶段推导从「有无一条记录」改为「头数进度」：新增 `_batch_heads_map`（批次头数 = 所属送宰单头数在批次数间分摊）、`_po_progress`（ordered/received/slaughtered/cut/fee/stock 头数 + stages 数组 + is_partial + status_text），`_po_status` 基于它；部分验收时订单金额 = 已验收实收 + 未验收部分按订单预估（_refresh_po_receive / po_upsert）；`_po_node_flags` 与管线按头数判「走完」，卡住头数取 remain；`_yield_heads_map` 改用 `_batch_heads_map`（旧口径会把整单头数摊到单个批次）。② `ext_qsfin_po` 增 `po_type`（LIVE 默认 / MATERIAL），新增 `ext_qsfin_po_item`；`po_upsert` 追加 `po_type`、`items`（JSON 明细）参数；物料单供应商须非活牛类、只走 ORDERED→SETTLED，拒收验收/送宰；管线只统计 LIVE；`procurement_cockpit` 的 hero/kpis/cost_mix 拆分 活牛 与 物料金额。


P18（v0.18.0）：牛只台账（逐头）。新增表 `ext_qsfin_animal(animal_no 主键=占位号 PO 号-序号, po_no, seq, ear_tag, recv_no, live_weight_kg, slaughter_no, batch_no, carcass_kg, note)`，索引 po_no / batch_no；PO 保存（LIVE）时 `_animals_sync` 按 head_count 补齐占位牛只（幂等，删多余的空占位）；首启 / 旧库由 `_animals_backfill` 按 PO→验收→送宰→批次日期顺序一次性分配（已有台账则跳过）。状态派生：无验收单=在途 TRANSIT，有验收单=待宰 WAITING，有送宰单=在屠 SLAUGHTER，有批次=已分割 CUT，批次已有分割出成=已入库 STOCK。`receive_upsert` 追加 `animals`（JSON 数组或「每行 耳标 活重」文本，条数=验收头数，耳标不可重复；不传按头均活重挂占位号）；`slaughter_upsert` 追加 `animals`（指定 animal_no/耳标，不传按 seq 取）；`upsert_purchase` 追加 `animal_weights`（逐头胴体重，条数=该批头数；不传默认一批 1 头、胴体重=批次 carcass_kg/头数）。`_batch_heads_map` 改为优先逐头：该 PO 有台账则批次头数=挂的牛只数（未挂批次按 1 头兜底），无台账才走旧送宰单分摊。新工具 `animal_list(po_no,status,q)`（rows + counts + statuses，单头成本 live_cost = 活重×单价（按头计价则单价）+ 胴体×约定加工费率，cost_est 合计）、`animal_update(animal_no, ear_tag, live_weight_kg, carcass_kg, note)`；`po_get` 增 `animals`，`procurement_cockpit` 增 `animals` 各状态头数。前端：驾驶舱「牛只位置」卡（`.stat--go`）点击 → 牛只台账抽屉（状态 chip 筛选，点 PO 号跳订单）；采购订单抽屉增「牛只台账」表；验收表单增「逐头登记（可选）」文本域。口径：一批多头须在批次录入时用 `animal_weights` 逐个给出（或 animal_update 补录），默认一批一头。工具总数 58（只追加，不改旧签名）。


P19（v0.19.0）：撤掉「采购日录入」标签，分割批次并入采购订单链路。① `GROUPS.purchase.subs` 去掉 `purchase-entry`（6→5），移除 `loaders.purchase-entry` / `loadPurchaseEntry` / `loadPurchaseList` / `peBatches`；`#pe-list`、`#pe-summary-strip`、`#pe-filter-*`、`#btn-pe-new` 随面板一起删；`#pe-drawer` 从 subpage 面板移到 section 顶层常驻。② 采购订单抽屉新增「分割批次 · 出成」小节（`#po-batch-box`）：列出该 PO 的 `batches`（批次号/日期/胴体/单价/加工费/出成率），行内「编辑」→ `editBatch(batchNo)`（`sc_batches` 取含 outputs 的完整批次再开抽屉），「＋ 录入分割批次」→ `openPurchaseDrawer(null, {po_no, supplier_code, date})`，`#pe-po` 自动填当前 PO 并禁用（`peFromPo`），保存后回到该 PO 抽屉并刷新；从出肉差异页「＋ 补录批次」（`#btn-yv-add`，原 `#btn-yv-list` 跳转已删）进入时 `peFromPo` 为空，可自由选 PO 或留空自动匹配。③ `PIPE_NODES` 的 cut / fee 节点 `go` 由 `purchase-entry` 改为 `po`。④ 采购订单抽屉内的验收/送宰/分割/付款四段对外不变，工具签名与后端零改动。


P20（v0.20.0）：撤掉全部人工录入 / 登记记录界面。① 采购订单抽屉改纯只读：`openPoDrawer(poNo)` 只接受已有 PO；新增 `poKv()` + `.po-kv-grid` 订单信息栅格；验收/送宰/分割批次/付款四段改只读表（分割批次新增 出成kg / 出成率 列）；底部只剩「关闭」。删除 `poFormHtml` / `bindPoForm` / `rebindPoForm` / `poItemsHtml` / `poItemsCollect` / `poItemRowHtml` / `poRecalcAmount` / `savePoForm` / `deleteCurrentPo` / `savePoReceive` / `savePoSlaughter` / `savePoPayment` / `editBatch` / `ensurePoSuppliers`，`po_upsert` / `po_delete` / `receive_upsert` / `slaughter_upsert` / `payment_upsert` 工具保留给 agent。② 付款台账删「＋ 登记付款」按钮与 `#pay-drawer`（连同 `closePayDrawer` / `fillPayPoOptions` / `updatePayBalanceHint` / `openPayDrawer` / `savePayForm`）。③ 出肉差异删「＋ 补录批次」按钮，分割批次录入抽屉 `#pe-drawer` 与 `ensurePeFormReady` / `openPurchaseDrawer` / `closePurchaseDrawer` / `savePurchaseEntry` / `peRecalc` 等一并移除。④ 删「门店日录入」子页（`store-entry`：subtab、面板、`loadStoreEntry` / `saveStoreEntry` / `loadStoreDailyList`、loaders 条目、`GROUPS.store.subs`）；「门店日报」列表随之撤（`get_store_daily` 工具保留）。⑤ 梯队与穿透「③ 非销售耗用剥离」只留只读清单（去 toolbar / `btn-ns-add` / 删除按钮）；`add_non_sales` / `delete_non_sales` 工具保留。⑥ Esc 抽屉栈只剩 yv → op → po。保留：经营参数/门店档案/渠道/部位/阈值编辑、供应商新增、应付期初维护、CSV 导入。工具签名与表结构零改动（仍 58 个工具）。
