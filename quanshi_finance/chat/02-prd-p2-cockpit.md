# P2 需求 · 采购首页（老板视角）+ 管线流程图 + 数据自动串联 + 应付期初

> 面向 Cursor 实施。定位仍是**汇总看板**：不做审批、不做业务流程流转；数据来自同步 / 线下表格。
> 前置：P1 已上线（PO / 验收 / 送宰 / 付款台账 / 驾驶舱骨架，49 个工具，version 0.2.0）。

---

## 0. 用户原话（需求来源）

> 采购的专案需要继续实施，首页要一眼看清重点（作为老板视角），流程图管线，数据的自动串联。对于各供应商的应付款，可以增加期初数的可维护项。

拆成 4 个可交付物：

| # | 交付物 | 一句话 |
|---|---|---|
| A | **老板一眼看清的首页** | 结论条 + 4 张核心卡 + 管线 + 应付 + 红灯，30 秒看完 |
| B | **流程图管线** | 买牛 → 验收 → 送宰 → 分割 → 加工费 → 入库 → 结算，7 节点横向流程，显示「完成 / 卡住」，可点击跳转 |
| C | **数据自动串联** | 一次录入、多处派生：采购日录入自动挂 PO/送宰单；加工费/库存由批次与出成自动派生，不重复录 |
| D | **应付期初可维护** | 每个供应商一条「期初应付」，按供应商汇总 = 期初 + 本期应付 − 已付；页面可改 |

---

## A. 首页（采购驾驶舱 `#/cockpit`）老板视角

自上而下 5 段，全部一屏能看完（1440×900 不滚动也能看到结论条 + 4 卡 + 管线）：

```
┌ 结论条（hero，一句话）──────────────────────────────────────────────┐
│ 12 月采购 42 头 · ¥298,000 · 单头均成本 ¥7,096 · 应付余额 ¥86,400  │
│ （期初 ¥14,200 + 本期 ¥72,200）· 超期 2 笔 ¥12,300 · 在库 1,240kg  │
└──────────────────────────────────────────────────────────────────┘
┌ 核心 4 卡（stat-grid，4 列）──────────────────────────────────────┐
│ 本期采购额 ¥298,000 / 42 头 / 单头 ¥7,096   ✅                     │
│ 应付余额 ¥86,400（期初 + 本期 − 已付）       ⚠ 超期 2 笔           │
│ 超期金额 ¥12,300（2 笔）                     🔴                     │
│ 总仓在库 1,240 kg（¥88,000）                 ✅                     │
└──────────────────────────────────────────────────────────────────┘
┌ 采购管线（流程图，7 节点）─────────────────────────────────────────┐
│ ①买牛PO → ②活牛验收 → ③送宰 → ④屠宰分割 → ⑤加工费 → ⑥入库 → ⑦结算 │
│ 42 批    38 批      36 批    34 批       34 批     34 批    30 批     │
│ 卡 4     卡 2       卡 2     卡 0  …                                 │
│ （节点可点击：①→PO 列表；④→采购日录入；⑤→采购日录入；⑥→库存）        │
└──────────────────────────────────────────────────────────────────┘
┌ 应付（按供应商，含期初）────────────────────────────────────────────┐
│ 供应商 | 期初 | 本期应付 | 已付 | 余额 | 超期金额 | 最早期 | 操作      │
│ …                                            [维护期初]              │
└──────────────────────────────────────────────────────────────────┘
┌ 红灯清单 ───────────────────────────────────────────────────────────┐
│ （沿用 P1：应付超期 / 活重差异 / 屠宰率）                              │
└──────────────────────────────────────────────────────────────────┘
┌ 近 30 天成本构成 ───────────────────────────────────────────────────┐
│ （沿用 P1：活牛款 / 运输 / 加工费 / 其他 + 单头均成本）                 │
└──────────────────────────────────────────────────────────────────┘
```

### A1. 结论条 `#ck-hero`
文本由前端拼（数据来自 `procurement_cockpit` 返回）：
`{期间} 采购 {heads} 头 · {amount} · 单头均成本 {per_head} · 应付余额 {payable}（期初 {opening} + 本期 {current}）· 超期 {overdue_count} 笔 {overdue_amt} · 在库 {stock_kg}kg`

### A2. 核心 4 卡 `#ck-kpis`
| 卡 | 主值 | 副文 |
|---|---|---|
| 本期采购 | 采购额（已验收金额合计；无验收用 PO 金额） | `{heads} 头 · 单头均成本 ¥…` |
| 应付余额 | 全部供应商余额合计 | `期初 ¥… + 本期 ¥… − 已付 ¥…` |
| 超期 | 超期笔数 / 金额 | `最早到期 {date}` |
| 总仓在库 | kg | `估值 ¥…（按最近单位成本）` |

> 现有 6 张 KPI（在途/待宰/在屠/在库/应付/超期）改为这 4 张 + 管线里体现「在途/待宰/在屠」的头数（管线节点副文），避免重复。

### A3. 管线 `#ck-pipeline`（见 B）

### A4. 应付表 `#ck-payable`（见 D）

---

## B. 流程图管线 `procurement_pipeline()`

### B1. 7 个节点（从左到右）

| # | key | 标签 | 进入条件（PO 已有…） | 点击跳转 |
|---|---|---|---|---|
| 1 | `po` | 买牛 PO | 存在 PO | `#/po`（全部） |
| 2 | `receive` | 活牛验收 | 有验收单 | `#/po`（状态 RECEIVED 及之后） |
| 3 | `slaughter` | 送宰 | 有送宰单 | `#/po`（状态 AT_SLAUGHTER 及之后） |
| 4 | `cut` | 屠宰分割 | 有 `sc_purchases`（po_no 挂上） | `#/purchase-entry` |
| 5 | `fee` | 加工费 | 批次 `processing_fee > 0` | `#/purchase-entry` |
| 6 | `stock` | 入库 | 由出成派生：该 PO 有切出成记录 | `#/supply`（或 `#/purchase-entry`） |
| 7 | `settled` | 结算 | `_payable_of(po).total_balance <= 0.004` 且已有入库 | `#/po`（状态 SETTLED） |

### B2. 每个节点返回

```json
{"key":"receive","label":"活牛验收","done":38,"stuck":2,"heads_done":36,"heads_stuck":4,"amount":182000,"hint":"2 批已下单未验收"}
```

- `done`：该节点已完成（进入）的 PO 批次数
- `stuck`：**停在上一个节点**（该节点未完成，而前一个节点已完成）的 PO 批次数
- `heads_done` / `heads_stuck`：对应头数
- `amount`：该节点涉及金额（已完成批次金额合计）
- `hint`：给老板看的一句话（如「4 头已下单未验收」「2 头已验收未送宰」）；无卡住则 `""`

### B3. 工具签名

`procurement_pipeline(date_from = "", date_to = "") -> dict`
返回 `{"nodes":[...7 个节点...], "summary": {"total_po":42, "total_heads":42, "amount":298000}}`，日期过滤作用于 PO.date。

**实现方式**：复用 `_po_status(conn, raw)`；对每个 PO 求状态 → 该状态对应「已进入的最大节点序号」。
节点完成判定：
- `receive`：`_recv_totals(conn, po_no)[0] > 0` 或 status ∈ RECEIVED 及之后
- `slaughter`：有 slaughter_order 或 status ∈ AT_SLAUGHTER 及之后
- `cut`：`sc_purchases.po_no = po_no` 存在
- `fee`：该 PO 关联批次 `SUM(processing_fee) > 0`
- `stock`：该 PO 关联批次在 `sc_cut_output` 有行（派生入库）
- `settled`：状态 == SETTLED 或 CLOSED

> 没有 PO 的历史屠宰批次（`po_no` 为空）不计入管线，但在管线下方用一行小字给出「另有 N 批历史屠宰批次未挂 PO」。

### B4. 前端渲染

```html
<div class="pipe" id="ck-pipeline"></div>  <!-- 每个节点 .pipe-node，箭头用 ::after 或独立 .pipe-arrow -->
```

- 每个节点：序号圆点 + 标签 + `已进入 X 批` + 卡住徽标（`卡 Y` 黄/红）+ 金额
- 节点可点击（`data-pipe-go="po|purchase-entry|supply"`），激活 `activateSub("purchase", sub)` + 可选带筛选
- 卡住 > 0 的节点加 `.has-stuck` 样式（左边框黄），卡住头数写进 `hint`
- 窄屏（< 1100px）自动换行成 2 行（`flex-wrap`）

---

## C. 数据自动串联（一次录入、多处派生）

### C1. 采购日录入自动挂 PO / 送宰单

`upsert_purchase(...)` 新增可选参数：`po_no=""`、`slaughter_no=""`。
- 两个都传：按传入写入 `sc_purchases.po_no / slaughter_no`
- 只传 `slaughter_no`：按送宰单反查 `po_no`
- 都不传（页面默认）：**自动匹配** 一张「已送宰、尚未分割完」的送宰单：
  ```sql
  SELECT o.slaughter_no, o.po_no, o.slaughter_house_code, o.date, o.head_count
  FROM ext_qsfin_slaughter_order o
  WHERE o.date <= ?
    AND (o.slaughter_house_code = ? OR ? = '')
    AND (o.head_count > (SELECT COUNT(*) FROM ext_qsfin_sc_purchases p WHERE p.slaughter_no = o.slaughter_no))
  ORDER BY o.date ASC, o.slaughter_no ASC LIMIT 1
  ```
  （`?` 依次：批次日期、批次 supplier_code、supplier_code；`supplier_code` 为屠宰场时匹配）→ 命中则写入 `po_no / slaughter_no`，并在返回 `data` 里带 `linked: {po_no, slaughter_no, auto: true}`
- 未命中：`po_no` / `slaughter_no` 留空，返回 `linked: null`（历史/独立批次）
- 页面「采购日录入」抽屉顶部显示一行：`关联采购订单：PO-xxx（自动）` 或 `未关联（独立批次）`，可用下拉手动改（选 PO 下拉，来自 `po_list` 状态不在 CLOSED 的）

### C2. 加工费自动派生（不新增手工单据）

- 加工费金额 = 批次 `carcass_kg × processing_rate`，已由 `upsert_purchase` 写入 `processing_fee`（P1 已有）
- `PROC` 类型付款仍挂 PO 号，应付余额 `_payable_of` 已包含 `processing_fee` 合计 → 无需新表、无需另录
- 首页/PO 抽屉显示的加工费直接用批次值

### C3. 库存自动派生（不手工入库）

新增工具 `inventory_balance(warehouse = "", store_code = "", item = "")`：
```
结存(部位) = Σ sc_cut_output.kg（按批次） − Σ deliveries.kg（按 cut，三配出库）
```
- 单位成本：批次 `(total_cost + processing_fee) ÷ Σ部位出成` 的加权平均
- 返回 `{rows:[{item, in_kg, out_kg, balance_kg, unit_cost, amount}], totals:{balance_kg, amount, top:[...]}, days: {in_latest, note}}`
- `sc_cut_output.cut` 与 `deliveries.cut` 名称一致（吊龙 / 匙仁/匙柄 …）；「碎肉/边角料」不在 deliveries 中，作为 `item` 单独一行
- 不新增 `inventory_move` 表写入（保留表给 P3 盘点/调整用）

> 采购驾驶舱「总仓在库」改为 `inventory_balance().totals.balance_kg`（目前是 cut_output 合计，口径改为扣掉三配出库）。

### C4. 供应商应付期初（见 D）

### C5. 自动串联效果（验收时可演示）

写一张 PO（10 头）→ 验收 → 送宰 → 在「采购日录入」保存一个批次（不选 PO，自动挂上该送宰单）→ `po_get` 显示该批次挂在 PO 下、状态推进到 CUT_DONE → 驾驶舱管线 5 个节点都 +1。

---

## D. 应付期初（可维护）

### D1. 表 `ext_qsfin_payable_opening`

```sql
CREATE TABLE IF NOT EXISTS ext_qsfin_payable_opening (
  supplier_code TEXT PRIMARY KEY,
  supplier_name TEXT NOT NULL DEFAULT '',
  opening_amount REAL NOT NULL DEFAULT 0,
  opening_date TEXT NOT NULL DEFAULT '',
  note TEXT NOT NULL DEFAULT '',
  updated_at TEXT NOT NULL DEFAULT ''
);
```
- `schema.sql` 追加；`seed_mock._migrate()` 不需要补列（新表由 schema.sql 建）
- `seed_mock.seed_all(reset=True)` 清表清单加入此表
- 演示数据（`supply_seed.seed_supply` 末尾，`INSERT OR IGNORE`）：`S015 临安牧歌生态养牛场 8000`（opening_date 2026-11-30）；`S016 杭州牛源活牛批发行 5000`；`S001 临安屠宰场 1200`（加工费期初）

### D2. 工具

| tool | params | 返回 |
|---|---|---|
| `opening_list` | 无 | `{rows:[{supplier_code, supplier_name, supplier_type, opening_amount, opening_date, note, updated_at}]}`（全部活牛 + 屠宰分割类供应商，没有期初的显示 0） |
| `opening_upsert` | `supplier_code, opening_amount, opening_date?="", note?=""` | `{supplier_code, opening_amount}`；`opening_amount=0` 表示清除（保留行或删除都行）；校验 supplier 存在且类型 ∈ {活牛养殖, 活牛批发, 牛肉批发, 屠宰分割} |
| `payable_by_supplier` | `as_of?=""`（可选，截止日；空=今天） | 见 D3 |

### D3. `payable_by_supplier` 返回

```json
{
  "rows": [
    {"supplier_code":"S015","supplier_name":"临安牧歌生态养牛场","supplier_type":"活牛养殖",
     "opening":8000,"current_due":18200,"current_paid":5376,"balance":20824,
     "overdue_amount":20824,"oldest_due":"2026-12-21","po_count":2}
  ],
  "totals": {"opening":14200,"current_due":72200,"current_paid":30000,"balance":56400,"overdue_amount":12300,"overdue_count":2}
}
```

- `current_due` = Σ 该供应商 PO 的 `_payable_of(po).due`（活牛款 + 运费 + 加工费）
- `current_paid` = Σ `_payable_of(po).paid`
- `balance = opening + current_due − current_paid`
- `overdue_amount`：该项目 PO 超期（`date + credit_days < today` 且仍有余额）的余额合计；期初视为不超期
- 供应商范围：所有存在 PO 的供应商 ∪ 所有有期初的供应商
- `po_count`：该供应商 PO 数

### D4. 首页应付表 + 维护期初

- `#ck-payable` 表格列：`供应商 | 类型 | 期初 | 本期应付 | 已付 | 余额 | 超期金额 | 最早期 | 操作`
- 底部合计行（totals）
- 右上角按钮「维护期初」→ 抽屉（复用 `.pe-drawer` 样式）：列出各供应商一行 `期初金额 input + 期初日期 input + 保存`（或一次保存全部）
- 保存调用 `opening_upsert`（逐行或批量），成功后刷新应付表与结论条

---

## E. 验收

### E1. 后端用例（隔离临时库，脚本用后删除）

1. `procurement_pipeline()` 返回 7 个节点，节点 key 顺序正确
2. 新建 PO → 管线 `po.done +1`；验收 → `receive.done +1`；送宰 → `slaughter.done +1`
3. 采购日录入（不传 po_no，匹配送宰单）→ 自动挂上 `po_no/slaughter_no`；`po_get` 的 `batches` 含该批次；`pipeline` 的 `cut.done +1`
4. `upsert_purchase` 传 `po_no` 时 `linked.auto = false`（按传入）
5. `opening_upsert(S015, 8000)` → `payable_by_supplier` 中 S015 `balance` 比无期初时多 8000，`totals.opening` 含 8000
6. `opening_upsert(S015, 0)` → 期初清零
7. `opening_upsert(S003, 100)`（蔬菜配送）→ 拒绝
8. `inventory_balance()`：`balance_kg = in_kg − out_kg`，`balance_kg >= 0`，有 `amount`
9. `procurement_cockpit()` 返回含 `hero`、`kpis`、`pipeline`、`payable`、`alerts`、`cost_mix`（见下 F）
10. 现有 P1 的 10 条用例仍全过

### E2. 前端

- `#/cockpit`：结论条、4 卡、7 节点管线（可点击）、应付表（含期初列与合计）、红灯、成本构成，全部渲染无 JS 报错
- 点「维护期初」→ 抽屉 → 改 S015 期初 9000 → 保存 → 应付表与结论条刷新
- `#/purchase-entry` 抽屉顶部显示关联 PO（自动/手动）
- 窄屏 1280 下管线不溢出

---

## F. `procurement_cockpit` 返回结构（改版后）

```json
{
  "hero": {"period":"2026-12","heads":42,"amount":298000,"per_head":7096,
           "payable":86400,"opening":14200,"current_due":72200,"current_paid":30000,
           "overdue_count":2,"overdue_amount":12300,"stock_kg":1240},
  "kpis": {"purchase_amount":298000,"heads":42,"per_head":7096,
           "payable_balance":86400,"payable_opening":14200,"payable_current_due":72200,"payable_paid":30000,
           "overdue_count":2,"overdue_amount":12300,
           "stock_kg":1240,"stock_amount":88000,
           "in_transit_heads":5,"waiting_slaughter_heads":2,"at_slaughter_heads":2},
  "pipeline": {"nodes":[...], "summary":{...}, "unlinked_batches": 12},
  "payable": {"rows":[...], "totals":{...}},
  "alerts": [...],
  "cost_mix": {...}
}
```

- 保留 `kpis.in_transit_heads / waiting_slaughter_heads / at_slaughter_heads / stock_kg / payable_total / overdue_count` 旧字段名做兼容（值同新字段）
- 不再返回 `todos`（上一版已删，继续保持）

---

## G. 约束回顾

- 不改现有 49 个工具的 name / action；新增工具追加到 `config.json`
- 不加依赖；前端原生 JS；继续「列表优先 + 抽屉」与 Esc 关闭
- 不做审批/权限；只做汇总与派生
- 每次编辑后 `node --check ui/app.js`、`py_compile`、`json.load config.json`
- 改完更新 `README.md` / `SPEC.md` / `skills/finance_copilot/SKILL.md`
- 不要 push
