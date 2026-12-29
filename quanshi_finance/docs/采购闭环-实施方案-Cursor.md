# 采购闭环 · 实施方案（Cursor 施工图）

> 配套 PRD：`docs/PRD-采购模块.md`（v3.0）
> 适用仓库：`D:\DesktopAgent\extensions\user\_github_extension\quanshi_finance`（= 运行时 `D:\DesktopAgent\extensions\user\quanshi_finance`，同一目录）
> 本文是**可实现、可验收**的施工说明：表结构 DDL、工具签名、页面 id、校验规则、验收用例。
> 目标读者：Cursor（Agent 模式）。按 Sprint 顺序做，每个 Sprint 单独提交、单独验收。

---

## 0. 硬约束（不可违反）

1. **只改 `quanshi_finance/` 目录内文件**：`schema.sql` · `seed_mock.py` · `supply_seed.py` · `actions.py` · `config.json` · `ui/index.html` · `ui/app.js` · `ui/styles.css` · `README.md` · `SPEC.md` · `skills/finance_copilot/SKILL.md`。
2. **不改现有 40 个工具的 name / action 映射**；新功能一律「新增工具 + 新增可选参数」。
3. **不加任何依赖**（无 pip 包、无 npm / 构建工具）；Python 3.12 + 标准库 + SQLite；前端保持原生 JS（无框架）。
4. **所有新表 `CREATE TABLE IF NOT EXISTS`，前缀 `ext_qsfin_`**；新列在 `seed_mock._migrate()` 里用 `PRAGMA table_info` 判存在后 `ALTER TABLE`，**幂等**、可重复执行。
5. **不调数值重算逻辑**（`compute.py` 的口径不动）；只新增单据与汇总查询。
6. **代码风格**：沿用现有写法（`actions.py` 统一返回 `_ok(summary, data)` / `_err(message, code)`；`rows(conn, sql, args)` 取行；`ui/app.js` 用 `$("id")`、`esc()`、`money()`、`num()`、`pct()`、`callTool(tool, params)`、`setStatus()`）。
7. **数据库路径**：不要 hardcode；统一 `storage.db_path()` / `write_connection()`。
8. **验收前必跑**：见 §6。
9. **UI 范式**：列表优先 + 抽屉（参照「采购日录入」现有实现）。不要「上方录入 + 下方列表 + 载入回填」。
10. **中文界面**；数字口径与 PRD 一致。

---

## 1. 现状盘点（改之前先读）

| 文件 | 关键点 |
|---|---|
| `schema.sql` | 22 张 `ext_qsfin_*` 表；采购相关：`ext_qsfin_sc_purchases`（含 `supplier_code / processing_rate / processing_fee`）、`ext_qsfin_sc_cut_output`、`ext_qsfin_suppliers` |
| `actions.py` | 所有工具函数；`_ok/_err`；`_ensure_seed`；`upsert_purchase` / `sc_batches` / `sc_overview` / `list_suppliers` / `upsert_supplier` |
| `config.json` | `mcp_tools` 数组（40 项）：`{"name":"quanshi_finance__xxx","description":"...","permission":"action","action":"xxx","params":[...],"max_rows":1}` → 新增工具要在这里加一行，`action` 必须与 `actions.py` 函数名一致 |
| `ui/index.html` | `<section data-group="purchase">` 下有 3 个 `.subtab[data-subpage]` + 3 个 `.subpage[data-subpage-panel]` |
| `ui/app.js` | 顶部 `GROUPS` 定义 `subs`；`loaders` 对象映射 `sub -> 函数`；`loadPurchaseEntry` 是「列表优先 + 抽屉」范式参考实现 |
| `seed_mock.py` | `_migrate()` 增量迁移；`seed_all(reset=...)` |
| `supply_seed.py` | `seed_suppliers(conn)` 供应商演示数据；`seed_supply(...)` 采购/出成/配送演示数据 |

---

## 2. Sprint 1（P1）· 闭环前半段 + 驾驶舱骨架

### 2.1 Schema 变更

追加到 `schema.sql` 末尾：

```sql
-- ================= 采购闭环（P1） =================
CREATE TABLE IF NOT EXISTS ext_qsfin_po (
  po_no TEXT PRIMARY KEY,
  date TEXT NOT NULL,
  supplier_code TEXT NOT NULL DEFAULT '',
  supplier TEXT NOT NULL DEFAULT '',
  head_count INTEGER NOT NULL DEFAULT 0,
  est_weight_kg REAL NOT NULL DEFAULT 0,
  pricing_mode TEXT NOT NULL DEFAULT 'per_kg_live',   -- per_kg_live | per_head
  price REAL NOT NULL DEFAULT 0,                       -- 元/kg 活重 或 元/头
  amount REAL NOT NULL DEFAULT 0,                      -- 应付金额（验收后回写实收）
  slaughter_house_code TEXT NOT NULL DEFAULT '',
  agreed_proc_rate REAL NOT NULL DEFAULT 0,           -- 约定加工费 元/kg 胴体
  freight_bearer TEXT NOT NULL DEFAULT '我方',         -- 我方 | 供方 | 各半
  deposit_ratio REAL NOT NULL DEFAULT 0.3,            -- 定金比例
  credit_days INTEGER NOT NULL DEFAULT 7,
  status TEXT NOT NULL DEFAULT 'ORDERED',             -- 推导值，见 2.3
  operator TEXT NOT NULL DEFAULT '',
  source_no TEXT NOT NULL DEFAULT '',
  note TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_qsfin_po_date ON ext_qsfin_po(date);

CREATE TABLE IF NOT EXISTS ext_qsfin_po_receive (
  recv_no TEXT PRIMARY KEY,
  po_no TEXT NOT NULL,
  date TEXT NOT NULL,
  head_count INTEGER NOT NULL DEFAULT 0,
  live_weight_kg REAL NOT NULL DEFAULT 0,
  price REAL NOT NULL DEFAULT 0,
  amount REAL NOT NULL DEFAULT 0,
  quarantine_no TEXT NOT NULL DEFAULT '',
  weight_diff_rate REAL NOT NULL DEFAULT 0,
  note TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_qsfin_recv_po ON ext_qsfin_po_receive(po_no);

CREATE TABLE IF NOT EXISTS ext_qsfin_slaughter_order (
  slaughter_no TEXT PRIMARY KEY,
  date TEXT NOT NULL,
  po_no TEXT NOT NULL DEFAULT '',
  head_count INTEGER NOT NULL DEFAULT 0,
  slaughter_house_code TEXT NOT NULL DEFAULT '',
  carrier TEXT NOT NULL DEFAULT '',
  freight REAL NOT NULL DEFAULT 0,
  eta_time TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT '已送宰',
  note TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_qsfin_sl_order_po ON ext_qsfin_slaughter_order(po_no);

CREATE TABLE IF NOT EXISTS ext_qsfin_payment (
  pay_no TEXT PRIMARY KEY,
  date TEXT NOT NULL,
  payee_type TEXT NOT NULL DEFAULT 'supplier',         -- supplier | slaughter | logistics
  payee_code TEXT NOT NULL DEFAULT '',
  payee_name TEXT NOT NULL DEFAULT '',
  kind TEXT NOT NULL DEFAULT 'DEPOSIT',                -- DEPOSIT | BALANCE | PROC | FREIGHT | OTHER
  doc_no TEXT NOT NULL DEFAULT '',                     -- PO 号 / 送宰单号 / 加工费结算单号
  amount REAL NOT NULL DEFAULT 0,
  method TEXT NOT NULL DEFAULT '银行转账',
  bank_ref TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT '已付',                 -- 已付 | 已冲销
  operator TEXT NOT NULL DEFAULT '',                   -- 登记人
  note TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_qsfin_pay_doc ON ext_qsfin_payment(doc_no);
CREATE INDEX IF NOT EXISTS idx_qsfin_pay_date ON ext_qsfin_payment(date);
```

`seed_mock._migrate()` 追加（放在 `supplier_code` 迁移之后）：

```python
    # P1 采购闭环：sc_purchases 挂 PO / 送宰单 / 验收活重
    for col, ddl in (("po_no", "TEXT NOT NULL DEFAULT ''"),
                     ("slaughter_no", "TEXT NOT NULL DEFAULT ''"),
                     ("live_weight_kg", "REAL NOT NULL DEFAULT 0")):
        if scols and col not in scols:
            conn.execute(f"ALTER TABLE ext_qsfin_sc_purchases ADD COLUMN {col} {ddl}")
```

`seed_suppliers` 增加两家活牛供应链（类型 `活牛养殖` / `活牛批发`，状态 `合作中`）：
- `S015`「临安牧歌生态养牛场」`活牛养殖`
- `S016`「杭州牛源活牛批发行」`活牛批发`

### 2.2 新增工具（`actions.py` + `config.json` 各加一行）

| tool（action） | params | 返回 data | 校验 |
|---|---|---|---|
| `procurement_cockpit` | 无 | `{kpis:{in_transit_heads, waiting_slaughter_heads, at_slaughter_heads, stock_kg, payable_total, overdue_count}, todos:[{type,label,doc_no,party,amount,due_date,action_hint}], alerts:[{level,kind,doc_no,message}], cost_mix:{live, freight, proc, other, per_head_avg}}` | 无 |
| `po_list` | `date_from, date_to, status, q`（全可选） | `{pos:[{...po, received_heads, live_weight_kg, actual_amount, paid_amount, payable_balance, stage:{...}}]}` | — |
| `po_get` | `po_no` | `{po, receives:[], slaughter_orders:[], payments:[], batches:[], payable:{due, paid, balance}}` | po_no 必填、存在 |
| `po_upsert` | `po_no?, date, supplier_code, head_count, est_weight_kg, pricing_mode?, price, slaughter_house_code, agreed_proc_rate, freight_bearer?, deposit_ratio?, credit_days?, operator?, source_no?, note?` | `{po_no, status}` + summary | 见下 |
| `po_delete` | `po_no` | `{deleted:true}` | 已有验收/送宰/付款时拒绝 |
| `receive_upsert` | `recv_no?, po_no, date, head_count, live_weight_kg, price?, quarantine_no?, note?` | `{recv_no, po_no, weight_diff_rate, amount}` | 见下 |
| `slaughter_upsert` | `slaughter_no?, date, po_no, head_count, slaughter_house_code, carrier?, freight?, eta_time?, note?` | `{slaughter_no}` | 见下 |
| `payment_list` | `date_from, date_to, payee_type, kind, status, doc_no`（全可选） | `{rows:[...], summary:{total, by_kind:{DEPOSIT,BALANCE,PROC,FREIGHT,OTHER}}}` | — |
| `payment_upsert` | `pay_no?, date, payee_type, payee_code?, payee_name?, kind, doc_no, amount, method?, bank_ref?, status?, operator?, note?` | `{pay_no, doc_no, payable_balance}` | 见下 |

**`po_upsert` 校验**

1. `date` 必填（YYYY-MM-DD）
2. `supplier_code` 必须存在，且 `supplier_type` ∈ `{活牛养殖, 活牛批发, 牛肉批发}`（活牛供应商）→ 否则 `_err("采购订单的供应商必须是「活牛养殖 / 活牛批发 / 牛肉批发」类")`
3. `head_count` > 0 整数；`est_weight_kg` > 0；`price` > 0
4. `slaughter_house_code` 若传必须存在且 `supplier_type == '屠宰分割'`
5. `amount` 计算：`pricing_mode == 'per_head'` → `head_count * price`；否则 `est_weight_kg * price`
6. `po_no` 留空生成 `PO-YYMMDD-NN`（当日已有编号 +1，两位补零）；同 `po_no` 覆盖（更新字段，不重置状态）
7. `deposit_ratio` ∈ [0,1]，默认 0.3；`credit_days` ≥ 0，默认 7

**`receive_upsert` 校验**

1. `po_no` 存在；累计验收头数 ≤ PO `head_count`（超额报错）
2. `live_weight_kg` > 0；`head_count` > 0
3. `price` 留空取 PO `price`
4. `weight_diff_rate = (live_weight_kg - po.est_weight_kg) / po.est_weight_kg`（PO 多个验收单时 `est_weight_kg` 按头数比例折算也可，简化：直接用 PO 总值对比累计验收总重）
5. `amount = head_count * price`（per_head 模式按 po 单价算）→ 回写 PO `amount = 累计验收金额`、`live_weight_kg = 累计验收活重`
6. 返回 `weight_diff_rate`；超出 ±3% 时 summary 里提示「⚠ 活重差异 X% 超阈值」

**`slaughter_upsert` 校验**

1. `po_no` 存在且已验收（有验收单）
2. 送宰头数（含本次）≤ 验收头数
3. `slaughter_house_code` 必须 `supplier_type == '屠宰分割'`
4. `slaughter_no` 留空生成 `SZ-YYMMDD-NN`

**`payment_upsert` 校验**

1. `kind` ∈ `{DEPOSIT, BALANCE, PROC, FREIGHT, OTHER}`
2. `doc_no` 必填且对应单据存在（`DEPOSIT / BALANCE` → PO；`PROC` → 加工费单或当批 `batch_no`（P1 可反查 `sc_purchases.batch_no`）；`FREIGHT` → 送宰单）
3. 金额 > 0，且 ≤ 对应应付余额（`应付 − 已付`）；超额 `_err("付款金额超过应付余额（余额 ¥xxx）")`
4. `pay_no` 留空生成 `FK-YYMMDD-NN`
5. `status` 默认 `已付`（本系统不做审批：没有待审批 / 已审批状态）；`operator` 可选填登记人

**应付余额口径（`_payable_of(conn, doc_no)`）**

```
活牛应付（PO）  = po.amount（累计验收金额；未验收时 = 预估 amount）
              − Σ payment(doc_no=po_no, kind in (DEPOSIT, BALANCE, OTHER)).amount
运费应付        = Σ slaughter_order.freight（po_no=po_no）− Σ payment(kind=FREIGHT, doc_no=po_no)
加工费应付（P1）= Σ sc_purchases.processing_fee（po_no=po_no）− Σ payment(kind=PROC, doc_no=po_no)
```

### 2.3 状态推导 `_po_status(conn, po) -> str`

状态常量表（放 `actions.py`）：

```python
PO_STATUS = ["ORDERED", "RECEIVED", "AT_SLAUGHTER", "CUT_DONE", "FEE_CONFIRMED", "IN_STOCK", "SETTLED", "CLOSED"]
PO_STATUS_LABEL = {"ORDERED": "已下单", "RECEIVED": "已验收", "AT_SLAUGHTER": "在屠",
                   "CUT_DONE": "已分割", "FEE_CONFIRMED": "费用已确认",
                   "IN_STOCK": "已入库", "SETTLED": "已结算", "CLOSED": "已关闭"}
```

推导规则（都从单据实时算，不信任存储值；存储值只做缓存回写）：

```python
def _po_status(conn, po) -> str:
    if po["status"] == "CLOSED":
        return "CLOSED"
    no = po["po_no"]
    has_recv = 1 if conn.execute("SELECT 1 FROM ext_qsfin_po_receive WHERE po_no=?", (no,)).fetchone() else 0
    has_sl = 1 if conn.execute("SELECT 1 FROM ext_qsfin_slaughter_order WHERE po_no=?", (no,)).fetchone() else 0
    has_cut = 1 if conn.execute("SELECT 1 FROM ext_qsfin_sc_purchases WHERE po_no=?", (no,)).fetchone() else 0
    has_fee = 1 if conn.execute("SELECT 1 FROM ext_qsfin_proc_fee WHERE po_no=?", (no,)).fetchone() else 0  # P2 才有表
    has_stock = 1 if conn.execute("SELECT 1 FROM ext_qsfin_inventory_move WHERE doc_type='IN_CUT' AND batch_no IN (SELECT batch_no FROM ext_qsfin_sc_purchases WHERE po_no=?)", (no,)).fetchone() else 0  # P2
    if has_stock: base = "IN_STOCK"
    elif has_fee: base = "FEE_CONFIRMED"
    elif has_cut: base = "CUT_DONE"
    elif has_sl: base = "AT_SLAUGHTER"
    elif has_recv: base = "RECEIVED"
    else: base = "ORDERED"
    # SETTLED：应付余额（活牛 + 运费 + 加工费）≤ 0 且已入库
    if base == "IN_STOCK" and _payable_of(conn, no)["total_balance"] <= 0.004:
        base = "SETTLED"
    conn.execute("UPDATE ext_qsfin_po SET status=? WHERE po_no=? AND status<>?", (base, no, base))
    return base
```

> P1 里 `ext_qsfin_proc_fee` / `ext_qsfin_inventory_move` 表还不存在 → 用 try/except 或直接先建空表（**推荐直接建空表**，避免分支）。见 2.1 附：P1 先把 P2/P3 的表也 `CREATE TABLE IF NOT EXISTS` 建好，只是不写数据。

**P1 也要建的空表（为 P2/P3 铺路，不写数据）**：`ext_qsfin_proc_fee`、`ext_qsfin_inventory_move`、`ext_qsfin_inventory_count`、`ext_qsfin_recon`（DDL 见 PRD §8.2，字段按 PRD 建即可）。

### 2.4 `procurement_cockpit` 返回规则

- `kpis.in_transit_heads` = Σ `po.head_count`（`status = ORDERED`）
- `kpis.waiting_slaughter_heads` = Σ 验收头数 − Σ 送宰头数（已验收未送宰）
- `kpis.at_slaughter_heads` = Σ `slaughter_order.head_count`（状态 `AT_SLAUGHTER`）
- `kpis.stock_kg` = Σ `sc_cut_output.kg`（P1 简化：= 已分割批次出成合计；P2 改 `inventory` 结存）
- `kpis.payable_total` = Σ 全部 PO 的 `total_balance`
- `kpis.overdue_count` = 存在未付余额且 `date + credit_days < today` 的 PO 笔数
- `todos`：待验收（ORDERED 的 PO）· 待送宰（RECEIVED 的 PO）· 待分割（AT_SLAUGHTER）· 待付款（有余额且已验收）
- `alerts`：
  - `活重差异`：`abs(weight_diff_rate) > 0.03` → level `warn`（>0.06 则 `danger`）
  - `屠宰率`：对 `CUT_DONE` 批次，`carcass_kg / live_weight_kg < 0.62` → `warn`
  - `应付超期`：overdue → `danger`
  - 提示：`alerts` 每类最多 10 条，按严重度排序
- `cost_mix`：近 30 天已验收 PO：活牛款（amount）· 运费（运费 payable）· 加工费（批次 `processing_fee`）· 其他（其它付款 kind=OTHER）→ 占比 + `per_head_avg`（总额 ÷ 头数）

### 2.5 前端（`ui/index.html` + `ui/app.js` + `ui/styles.css`）

**子页顺序（采购 group）**：

```
cockpit → po → purchase-entry → payments → suppliers → supply
```

`GROUPS` 里 `purchase.subs = ["cockpit","po","purchase-entry","payments","suppliers","supply"]`；`loaders` 加 `cockpit: loadCockpit, po: loadPo, payments: loadPayments`。

**① 驾驶舱 `data-subpage-panel="cockpit"`**

```html
<div class="subpage" data-subpage-panel="cockpit" hidden>
  <div class="stat-grid" id="ck-kpis"></div>
  <div class="grid-2">
    <div class="panel"><h3>今日待办</h3><div id="ck-todos"></div></div>
    <div class="panel"><h3>红灯清单</h3><div id="ck-alerts"></div></div>
  </div>
  <div class="panel"><h3>近 30 天单头成本构成</h3><div id="ck-mix"></div></div>
</div>
```

- `ck-kpis`：6 个 `.stat`（在途活牛 / 待宰 / 在屠 / 总仓在库 / 应付余额 / 超期）
- `ck-todos`：每行 `[标签] 单号 · 对方 · 金额/头数 → 按钮（按 type 跳对应子页并打开该单据抽屉）`；空态「今天没有待办」
- `ck-alerts`：`level` 决定 `.red-item`（danger）或 `.tag--warn` 样式；空态「没有红灯」
- `ck-mix`：4 条 `.bar-row`（活牛款 / 运输 / 加工费 / 其他）+ `单头平均成本 ¥xxx`

**② 采购订单 `data-subpage-panel="po"`** —— 列表优先 + 抽屉（照抄 `purchase-entry` 的结构）

- 顶部 `.strip` 汇总：PO 笔数 · 头数 · 预估金额 · 已付 · 未付
- 工具条：`[＋ 新建采购订单]` `[状态筛选 ▾]` `[搜索 PO 号 / 供应商 / 备注]`
- 列表列：`PO 号 | 日期 | 供应商 | 头数 | 预估活重 | 金额 | 已付 | 未付 | 阶段进度（6 个圆点：下单·验收·在屠·分割·入库·结算）| 状态`
- 行点击 → 右侧抽屉（复用 `.pe-drawer` 样式类，可改名为 `.drawer` 通用）：
  - 标题「采购订单 · PO-xxx」副标题「供应商 · 日期」
  - **单据时间线**：按顺序列出 验收 / 送宰 / 付款 / 屠宰批次（有则显示，无则灰点）
  - **可编辑字段**（订单本身）、**验收区**（按钮「录入验收」弹出内联小表单：头数 / 活重 / 检疫证号 / 日期 → `receive_upsert`）、**送宰区**（「登记送宰」：头数 / 屠宰场 / 承运 / 运费 → `slaughter_upsert`）、**付款区**（「登记付款」：类型 / 金额 / 方式 / 流水号 → `payment_upsert`）
- 「＋ 新建采购订单」抽屉：日期 / 供应商（下拉只列活牛供应商）/ 头数 / 预估活重 / 计价方式（按活重·按头）/ 单价 / 约定屠宰场（下拉屠宰分割类）/ 约定加工费率 / 定金比例 / 账期 / 备注 → 底部实时显示「订单金额 = 头数 × 单价」
- 保存成功：关闭抽屉 → 刷新列表与汇总 → 顶部状态条 `setStatus("po-status", out.summary, "ok")`
- 抽屉里点「录入验收 / 登记送宰 / 登记付款」后：刷新该 PO 详情抽屉 + 列表

**③ 付款台账 `data-subpage-panel="payments"`**

- `.strip` 汇总：本期付款笔数 / 合计；按 kind 分：定金 / 尾款 / 加工费 / 运费 / 其他
- 工具条：`[＋ 登记付款]` `[类型 ▾][状态 ▾][收款方 ▾]` `[搜索单号/收款方]`
- 列表：`日期 | 收款方 | 类型 | 关联单号 | 金额 | 方式 | 流水号 | 状态 | 登记人`
- 新增抽屉：收款方类型（供应商 / 屠宰场 / 物流）/ 关联单据（PO 下拉）/ 类型 / 金额 / 日期 / 方式 / 流水号 / 备注
- 保存校验错误在抽屉底部 `#pay-status` 显示 `setStatus(..., "err")`

**样式**：复用 `.pe-table` / `.pe-drawer` 等（若改名，全局替换）。新增：`.stage-dots`（6 个小圆点，完成实心、当前高亮、未做灰）、`.timeline`。

**全局日期**：驾驶舱 / PO 列表 / 付款台账全部用 `gRange()`。

### 2.6 演示数据（`supply_seed.py`）

`seed_supply` 末尾追加：为最近 10 天生成 8–10 张 PO（4 家门店对应不同供应商）、对应验收单、送宰单、付款单；其中 2 张 PO 故意留在 `ORDERED`（待验收）、1 张 `RECEIVED`（待送宰）、1 张有超期未付；并把最近 8 天的 `sc_purchases` 回填 `po_no`（按日期匹配）。
要求：**可重复执行不重复插入**（用 `INSERT OR IGNORE` 或先查计数）。`seed_all(reset=True)` 时清空新表（加入 `reset` 的表清单）。

---

## 3. Sprint 2（P2）· 闭环后半段：加工费结算 / 入库 / 库存

| 工具 | 说明 |
|---|---|
| `proc_fee_upsert(fee_no?, date, slaughter_no?, batch_no, rate_per_kg?, per_head_fee?, extras?, tax?, note?)` | 金额 = 胴体 × 费率 + 按头费 + 附加；`deviation_rate = 实际 ÷ (胴体 × PO 约定费率) − 1`；同批次只能一张有效单（重复覆盖）→ 同步回写 `sc_purchases.processing_rate / processing_fee` |
| `proc_fee_list(date_from, date_to, status)` | 结算单列表 |
| `inbound_upsert(doc_no?, batch_no, date, warehouse='总仓')` | 按该批次出成逐部位写 `inventory_move`（`doc_type='IN_CUT'`, `direction=+1`）；`unit_cost = 批次总成本 ÷ Σ部位出成`；幂等：同 `batch_no` 已入库则拒绝/覆盖 |
| `inventory_moves(date_from, date_to, warehouse, store_code, item, doc_type)` | 流水列表 |
| `inventory_balance(warehouse?, store_code?)` | 按部位结存 = Σ(direction × qty_kg)；附结存金额（按最近单位成本） |
| `inventory_count_upsert(...)` | 盘点单 + 生成 `COUNT` 调整流水（差异 → `NON_SALES`/`ADJUST`） |
| `transfer_upsert(...)`（可选） | 三配从库存出库（总仓 −，门店 +），替换现 `ext_qsfin_deliveries` 的生成逻辑（P2 末） |

页面：新增 `inventory`（库存台账）子页，`data-subpage-panel="inventory"`；屠宰录入抽屉增加「选择来源送宰单 / PO」下拉与「录入加工费结算」入口。

---

## 4. Sprint 3（P3）· 对账中心 + ERP 数据同步

| 工具 | 说明 |
|---|---|
| `recon_list(period, party_type)` / `recon_upsert(recon_no?, period, party_type, party_code, party_amount, diff_reason?)` | 我方金额自动汇总（供应商=验收金额−付款；屠宰场=加工费结算合计），`diff = our − party` |
| `recon_close(recon_no)` | 差异 = 0 或已填原因即可 → `已核销`（不做审批） |
| `payable_aging()` | 应付账龄桶 0–30 / 30–60 / 60+ |
| `erp_export(dataset, date_from, date_to)` | 导出 ERP 模板 CSV（PO / 验收 / 加工费 / 付款 / 库存） |
| `erp_sync_log()` | 同步日志（`ext_qsfin_import_log` 复用） |

页面：`recon`（对账中心）子页。

---

## 5. 关键实现片段（照抄即可）

### 5.1 单号生成

```python
def _next_no(conn, prefix: str, table: str, col: str) -> str:
    """PO-261229-01 形式；当日已有编号 +1"""
    day = datetime.now().strftime("%y%m%d")
    like = f"{prefix}-{day}-%"
    row = conn.execute(f"SELECT COUNT(*) FROM {table} WHERE {col} LIKE ?", (like,)).fetchone()
    return f"{prefix}-{day}-{int(row[0] or 0) + 1:02d}"
```

### 5.2 应付余额

```python
def _payable_of(conn, doc_no: str) -> dict:
    po = conn.execute("SELECT * FROM ext_qsfin_po WHERE po_no=?", (doc_no,)).fetchone()
    if not po:
        return {"live": 0, "freight": 0, "proc": 0, "total_due": 0, "paid": 0, "total_balance": 0}
    paid_live = conn.execute(
        "SELECT COALESCE(SUM(amount),0) FROM ext_qsfin_payment WHERE doc_no=? AND kind IN ('DEPOSIT','BALANCE','OTHER','FREIGHT')", (doc_no,)
    ).fetchone()[0]
    paid = conn.execute(
        "SELECT COALESCE(SUM(amount),0) FROM ext_qsfin_payment WHERE doc_no=?", (doc_no,)
    ).fetchone()[0]
    freight = conn.execute("SELECT COALESCE(SUM(freight),0) FROM ext_qsfin_slaughter_order WHERE po_no=?", (doc_no,)).fetchone()[0]
    proc = conn.execute("SELECT COALESCE(SUM(processing_fee),0) FROM ext_qsfin_sc_purchases WHERE po_no=?", (doc_no,)).fetchone()[0]
    due = float(po["amount"] or 0) + float(freight or 0) + float(proc or 0)
    return {"live": round(float(po["amount"] or 0), 2), "freight": round(float(freight or 0), 2),
            "proc": round(float(proc or 0), 2), "total_due": round(due, 2),
            "paid": round(float(paid or 0), 2), "total_balance": round(due - float(paid or 0), 2)}
```

> 说明：`payment.doc_no` 统一存 PO 号（P1 简化），`kind` 区分用途；这样 `_payable_of` 一条 SQL 就能算已付合计。`PROC` 类型在 P1 也挂 PO 号（`doc_no=po_no`）。

### 5.3 config.json 工具登记（照格式加）

```json
{"name": "quanshi_finance__procurement_cockpit", "description": "采购驾驶舱：在途/待宰/在屠/在库/应付/超期 KPI + 今日待办 + 红灯清单 + 近30天单头成本构成。", "permission": "action", "action": "procurement_cockpit", "params": [], "max_rows": 1},
{"name": "quanshi_finance__po_list", "description": "采购订单列表（买牛 PO）：含验收头数/实收活重/金额/已付/未付/阶段。", "permission": "action", "action": "po_list", "params": ["date_from", "date_to", "status", "q"], "max_rows": 200},
{"name": "quanshi_finance__po_get", "description": "采购订单详情：PO + 验收单 + 送宰单 + 付款 + 关联屠宰批次 + 应付余额。", "permission": "action", "action": "po_get", "params": ["po_no"], "max_rows": 1},
{"name": "quanshi_finance__po_upsert", "description": "新建/修改采购订单（买牛）。", "permission": "action", "action": "po_upsert", "params": ["po_no", "date", "supplier_code", "head_count", "est_weight_kg", "pricing_mode", "price", "slaughter_house_code", "agreed_proc_rate", "freight_bearer", "deposit_ratio", "credit_days", "operator", "source_no", "note"], "max_rows": 1},
{"name": "quanshi_finance__po_delete", "description": "删除采购订单（已有验收/送宰/付款时拒绝）。", "permission": "action", "action": "po_delete", "params": ["po_no"], "max_rows": 1},
{"name": "quanshi_finance__receive_upsert", "description": "活牛验收（过磅/检疫）：回写 PO 金额与实收活重，算活重差异率。", "permission": "action", "action": "receive_upsert", "params": ["recv_no", "po_no", "date", "head_count", "live_weight_kg", "price", "quarantine_no", "note"], "max_rows": 1},
{"name": "quanshi_finance__slaughter_upsert", "description": "送宰登记（委外加工单）。", "permission": "action", "action": "slaughter_upsert", "params": ["slaughter_no", "date", "po_no", "head_count", "slaughter_house_code", "carrier", "freight", "eta_time", "note"], "max_rows": 1},
{"name": "quanshi_finance__payment_list", "description": "付款台账列表（定金/尾款/加工费/运费）与按类型汇总。", "permission": "action", "action": "payment_list", "params": ["date_from", "date_to", "payee_type", "kind", "status", "doc_no"], "max_rows": 500},
{"name": "quanshi_finance__payment_upsert", "description": "登记付款（必须挂单据，金额不得超应付余额；不做审批，录即生效）。", "permission": "action", "action": "payment_upsert", "params": ["pay_no", "date", "payee_type", "payee_code", "payee_name", "kind", "doc_no", "amount", "method", "bank_ref", "status", "operator", "note"], "max_rows": 1}
```

---

## 6. 验收（每个 Sprint 跑一遍）

### 6.1 静态检查

```powershell
node --check D:\DesktopAgent\extensions\user\quanshi_finance\ui\app.js
python -m py_compile D:\DesktopAgent\extensions\user\quanshi_finance\actions.py D:\DesktopAgent\extensions\user\quanshi_finance\seed_mock.py D:\DesktopAgent\extensions\user\quanshi_finance\supply_seed.py
python -c "import json;json.load(open(r'D:\DesktopAgent\extensions\user\quanshi_finance\config.json',encoding='utf-8'));print('config ok')"
```

### 6.2 后端冒烟（直接调 action 函数或 HTTP）

HTTP：`POST http://127.0.0.1:8765/agent/extensions/quanshi_finance/mcp-tools/execute`
Body：`{"tool_name":"quanshi_finance__po_upsert","params":{...}}`

| # | 用例 | 期望 |
|---|---|---|
| 1 | `po_upsert` 用 `S003`（蔬菜配送）建单 | `ok:false`，错误提示供应商类型 |
| 2 | `po_upsert` 用 `S015` 建 PO（10 头 × 65kg × 28 元/kg） | `ok:true`，`amount = 18200`，状态 `ORDERED`，编号 `PO-YYMMDD-01` |
| 3 | `receive_upsert` 验收 10 头 活重 640kg | `amount` 回写 17920，`weight_diff_rate ≈ -1.5%`，状态 `RECEIVED` |
| 4 | `receive_upsert` 再验 2 头（超过 PO 10 头） | `ok:false` 超额提示 |
| 5 | `slaughter_upsert` 送宰 10 头，屠宰场 `S001` | `ok:true`，状态 `AT_SLAUGHTER` |
| 6 | `slaughter_upsert` 屠宰场传 `S003` | `ok:false` 类型错误 |
| 7 | `payment_upsert` 定金 30% `doc_no=PO` | `ok:true`，`payable_balance` 减少 |
| 8 | `payment_upsert` 金额 999999 | `ok:false` 超余额 |
| 9 | `po_get` 该 PO | 返回 receives / slaughter_orders / payments / payable |
| 10 | `procurement_cockpit` | 6 个 kpi 有数；todos / alerts 是数组 |

### 6.3 前端冒烟（Playwright，可选但建议）

1. 打开 `http://127.0.0.1:8765/extensions/quanshi_finance/ui/#/cockpit` → 6 个 KPI 渲染、待办/红灯非空
2. `#/po` → 列表有行；点「＋ 新建采购订单」→ 抽屉出现 → 填表保存 → 列表出现新 PO
3. 点列表某行 → 抽屉出现，时间线显示；点「录入验收」→ 头数/活重 → 保存 → 行状态变「已验收」
4. `#/payments` → 汇总条 + 列表渲染；新增付款校验超额提示
5. 全局日期切换 → 三个页面跟着刷新

---

## 7. 提交与版本

- 每次 Sprint 完成后在 `README.md` 加一行变更记录，并 bump `config.json` `version`（当前 0.1.0 → P1 后 0.2.0）。
- 提交信息格式：`quanshi_finance P1: 采购闭环前半段（PO/验收/送宰/付款/驾驶舱）`
- 更新 `SPEC.md`（信息架构、新表、新工具）与 `skills/finance_copilot/SKILL.md`（新工具一句话说明）。
- 不要 push；交付时在回复中列出「改了什么、验收命令、结果」。
