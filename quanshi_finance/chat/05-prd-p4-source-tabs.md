# P4 需求 · 出肉差异按「渠道来源 / 屠宰场」分段 + 采购驾驶舱分板块

> 面向 Cursor 实施。定位不变：汇总看板（只做数据承载/派生/预警）。
> 前置：P3 已上线（`yield_variance` / `yield_variance_detail`，四级阈值，56 工具，v0.4.0）。

## 0. 用户原话

> 出肉量差异 · 理论 vs 实际，这个板块，我觉得应该有分渠道来源和屠宰场的 数据，同时，在采购驾驶舱的看板，内容太多了，建议分板块来展示。这里可以进行优化

## 0.1 两个交付

| # | 交付物 | 一句话 |
|---|---|---|
| A | **出肉差异按来源分段** | 每条批次归属「牛源供应商（source）/ 渠道类型（活牛养殖直采·活牛批发·牛肉批发）/ 屠宰场」；`yield_variance` 追加 `by_source / by_channel / by_slaughter` 三段汇总 |
| B | **驾驶舱分板块** | `#/cockpit` 拆成 4 个板块 tab：总览 / 采购管线 / 出肉差异 / 应付与账龄；出肉差异面板内再按「分部位 / 牛源供应商 / 渠道类型 / 屠宰场」切换汇总表 |

---

## A. 批次归属（数据模型）

### A1. `ext_qsfin_sc_purchases` 新增列（schema.sql + `seed_mock._migrate()` ALTER，老库自动补）

```sql
source_code TEXT NOT NULL DEFAULT '',          -- 牛源供应商 code（S015 牧歌 / S016 牛源 / S002 草原牛业）
source_name TEXT NOT NULL DEFAULT '',          -- 冗余名称（无 code 时展示）
slaughter_house_code TEXT NOT NULL DEFAULT ''  -- 屠宰场 code（S001 临安 / S013 衢州飞云）
```
- `schema.sql`：在 `CREATE TABLE ext_qsfin_sc_purchases` 里追加这 3 列
- `seed_mock._migrate()`：参照已有 `supplier_code / processing_rate` 的补列写法，`PRAGMA table_info` 缺列则 `ALTER TABLE ADD COLUMN`
- 旧库回填（`_migrate` 里，一次性，值为空时执行）：
  - `slaughter_house_code`：先按 `slaughter_no` 关联 `ext_qsfin_slaughter_order.slaughter_house_code`；再 `supplier_code` 的供应商类型 = `屠宰分割` 则取 `supplier_code`
  - `source_code/source_name`：按 `po_no` 关联 `ext_qsfin_po.supplier_code/supplier`

### A2. `upsert_purchase` 新增可选参数

`source_code=""`、`slaughter_house_code=""`（追加在参数表末尾，不改动已有参数名/顺序）
- 传了 `po_no` 且 `source_code` 为空 → 取该 PO 的 `supplier_code / supplier`
- `slaughter_house_code` 为空且 `supplier_code` 的供应商类型 = `屠宰分割` → 取 `supplier_code`
- `source_name` 由 `source_code` 查 `ext_qsfin_suppliers.name` 写入
- 写入 `INSERT ... ON CONFLICT(batch_no) DO UPDATE`，并在 `data.linked` 之外返回 `source_code / slaughter_house_code`（原字段不变）

### A3. 种子数据归属（`supply_seed.seed_supply`）

**批次循环内**（生成 `TZ-yymmdd-i` 处）：
- 屠宰场：`sh = "S013" if 该日为周六/周日 else "S001"`（周末走衢州飞云）；批次 `supplier_code / supplier` 改为该屠宰场（S001 临安屠宰场 / S013 衢州飞云屠宰场）
- 牛源：`src = ("S015", "S016", "S002")[(d.toordinal() + ci) % 3]`（按天+批次号轮转，3 家均匀）
- 插入时带 `source_code, source_name, slaughter_house_code`（名称从 `ext_qsfin_suppliers` 查表）

**循环结束后新增 `inject_source_yield_gap(conn)`（在 `inject_yield_variance(conn)` 之前调用）**：
对 (日期, 部位) 维度，`部位 ∈ ("吊龙", "嫩肉")`：
- `f = 1.0`
- 当日属于 `slaughter_house_code = 'S013'`（即周末）→ `f -= 0.035`
- 当日牛源为 `S016`（杭州牛源活牛批发行）→ `f -= 0.02`
- `f < 1.0` 时：该日该部位的所有 `sc_cut_output.kg` 乘 `f`（保留 2 位），并同步把该日该部位的 `ext_qsfin_deliveries.kg` 等量下调（照抄 `inject_yield_variance` 末尾的 `day_delta` 扣减写法，避免派生结存为负）
- 目的：让「按屠宰场 / 按渠道 / 按供应商」的汇总能看出稳定的差异来源（S013 明显低、S016 偏低、S015 正常）
- 注：`inject_yield_variance`（最近 12 批 2 红/3 橙/4 黄）保持原样在其后执行；两个函数都对同一批缩放，可叠加

---

## B. 后端返回结构

### B1. 公共归属解析 `_yield_attr_maps(conn, batches)`

- `po_map`: `po_no → {supplier_code, supplier}`（`ext_qsfin_po`）
- `sl_map`: `slaughter_no → slaughter_house_code`（`ext_qsfin_slaughter_order`）
- `sup_map`: `code → {name, supplier_type}`（`ext_qsfin_suppliers`）

单条批次的归属（优先级从高到低）：
| 字段 | 优先级 |
|---|---|
| `source_code` | PO.supplier_code（有 po_no）→ 批次 `source_code` → `""` |
| `source_name` | sup_map[source_code].name → PO.supplier → 批次 `source_name` → `"未归属"` |
| `source_type` | sup_map[source_code].supplier_type → `"未归属"` |
| `slaughter_house_code` | sl_map[slaughter_no] → 批次 `slaughter_house_code` → 批次 supplier_code（类型=屠宰分割 时） → `""` |
| `slaughter_house_name` | sup_map[code].name → `"未指定"` |

**渠道类型** `channel`：由 `source_type` 归并 —— `活牛养殖 → 活牛养殖直采`；`活牛批发 → 活牛批发`；`牛肉批发 → 牛肉批发`；其余 → `未归属`。

### B2. `yield_variance` 返回追加（现有字段全部保留）

`rows[i]` 追加：`source_code, source_name, source_type, channel, slaughter_house_code, slaughter_house_name`

新增 3 个分段数组（同级字段）：

```json
"by_source": [
  {"key":"S016","name":"杭州牛源活牛批发行","type":"活牛批发","channel":"活牛批发",
   "batches":58,"carcass_kg":3760.0,"theory_kg":2215.4,"actual_kg":2160.0,
   "var_kg":-55.4,"var_rate":-0.025,"level":"orange","level_label":"预警",
   "amount_impact":-3600.0,"counts":{"green":10,"yellow":35,"orange":10,"red":3}}
],
"by_channel": [
  {"key":"牛源批发","name":"牛源批发", ...同上字段, "type":"","channel":"牛源批发"...}
]
"by_slaughter": [
  {"key":"S013","name":"衢州飞云屠宰场","type":"屠宰分割", ...同上...}
]
```

- 分段聚合算法：把 `rows` 全量（不受 `level` 过滤影响 —— 与 `summary` 同口径，用 `all_rows`）按 key 分组，求和 `carcass_kg / theory_kg / actual_kg`，`var_kg = actual − theory`，`var_rate = var_kg / theory`，`level` 用 `_yield_level(var_kg, var_rate, th)` 判定，`amount_impact` 求和，`counts` 统计该组内四色批次数量
- `by_channel` 的 key：`活牛养殖直采` / `活牛批发` / `牛肉批发` / `未归属`（`name` 同 key）
- 排序：三组都按 `amount_impact` 升序（最不利在前）；空组不返回
- `summary` 追加 `"by_source_worst": {"name": "...", "var_rate": -0.025, "level": "orange"}`（`amount_impact` 最小的一组，供 hero/结论引用；无数据时 `null`）

### B3. `yield_variance_detail` 返回追加

- `batch` 行追加同样的 6 个归属字段
- 顶层追加 `"attribution": {"source_code","source_name","source_type","channel","slaughter_house_code","slaughter_house_name"}`
- 详情摘要文本不改

---

## C. 前端 · 驾驶舱分板块

### C1. `ui/index.html`（`data-subpage-panel="cockpit"` 内重排）

在原 `#ck-range` 之后加入 tab 栏，然后把现有面板分别放进 4 个 pane：

```html
<div class="ck-tabs" id="ck-tabs">
  <button type="button" class="ck-tab is-on" data-ck-tab="overview">总览</button>
  <button type="button" class="ck-tab" data-ck-tab="pipeline">采购管线</button>
  <button type="button" class="ck-tab" data-ck-tab="yield">出肉差异</button>
  <button type="button" class="ck-tab" data-ck-tab="payable">应付与账龄</button>
</div>

<div class="ck-pane" data-ck-pane="overview">
  #ck-hero（结论条）
  #ck-kpis（4 卡）
  红灯清单 panel（#ck-alerts）
  近 30 天单头成本构成 panel（#ck-mix）
</div>

<div class="ck-pane" data-ck-pane="pipeline" hidden>
  采购管线 panel（#ck-pipeline + #ck-pipeline-note）
</div>

<div class="ck-pane" data-ck-pane="yield" hidden>
  #ck-yield panel（标题 / 阈值 / 全部批次 / chips / counts / 分段切换 / 表格）
</div>

<div class="ck-pane" data-ck-pane="payable" hidden>
  应付（按供应商，含期初）panel（#ck-payable + 维护期初按钮）
</div>
```

- 抽屉（`op-drawer` / `yv-drawer` 及其遮罩）留在 pane 外、`cockpit` 内不变
- `#ck-yield` 面板内加分段切换条（放在 `#ck-yield-counts` 之后、`#ck-yield-cuts` 之前）：

```html
<div class="ck-subtabs" id="ck-yield-dims">
  <button type="button" class="ck-subtab is-on" data-yv-dim="cut">分部位</button>
  <button type="button" class="ck-subtab" data-yv-dim="source">牛源供应商</button>
  <button type="button" class="ck-subtab" data-yv-dim="channel">渠道类型</button>
  <button type="button" class="ck-subtab" data-yv-dim="slaughter">屠宰场</button>
</div>
```

### C2. `ui/app.js`

- `let ckTab = "overview"`, `let yvDim = "cut"`；`switchCkTab(name)`：给 `#ck-tabs .ck-tab` 切 `.is-on`，`[data-ck-pane]` 切 `hidden` 属性
- `#ck-tabs` 点击绑定（只绑一次，放 `showTab` 初始化或第一次 `loadCockpit` 时绑定，注意不要在每次 `loadCockpit` 重复 addEventListener）；tab 在 `loadCockpit()` 重新渲染后仍保持当前 `ckTab`
- `#ck-yield-dims` 点击：`yvDim = 值` → 重新调用 `renderYieldPanel(lastYield)`（把 `d.yield` 存进模块级 `let lastYield = null`）
- `renderYieldPanel(yv)` 中 `#ck-yield-cuts` 按 `yvDim` 渲染：
  - `cut`：维持现状（`yv.cut_summary`，列：部位 / 理论kg / 实际kg / 差异kg / 差异率 / 等级 / 金额影响）
  - `source`：`yv.by_source`，列：牛源供应商 / 渠道 / 批次 / 理论kg / 实际kg / 差异kg / 差异率 / 等级 / 金额影响
  - `channel`：`yv.by_channel`，列：渠道类型 / 批次 / 理论kg / 实际kg / 差异kg / 差异率 / 等级 / 金额影响
  - `slaughter`：`yv.by_slaughter`，列：屠宰场 / 批次 / 理论kg / 实际kg / 差异kg / 差异率 / 等级 / 金额影响
  - 每行都带 `yvTag(level, level_label)`；空数组显示 `<p class="muted">暂无该维度数据</p>`
- 批次明细表 `#ck-yield-rows` 增加两列「牛源」「屠宰场」（取 `r.source_name` / `r.slaughter_house_name`，无值显示 `—`）
- 明细抽屉：`yv-drawer-sub` 或 batch 头部追加一行归属：`牛源：{source_name}（{channel}） · 屠宰场：{slaughter_house_name}`
- 保持 `#btn-yv-open` / `#btn-yv-list` / Esc / 遮罩等已有行为不变

### C3. `ui/styles.css`

```css
.ck-tabs { display: flex; gap: 6px; margin: 10px 0 4px; border-bottom: 1px solid var(--line); flex-wrap: wrap; }
.ck-tab { background: transparent; border: 1px solid transparent; border-bottom: none; color: var(--muted); padding: 8px 16px; font-size: 13px; cursor: pointer; border-radius: var(--radius-md) var(--radius-md) 0 0; }
.ck-tab:hover { color: var(--text, #e8e8e8); }
.ck-tab.is-on { color: var(--acid); border-color: var(--line); background: var(--s2, rgba(255,255,255,.03)); font-weight: 600; }
.ck-pane[hidden] { display: none; }
.ck-subtabs { display: flex; gap: 6px; margin: 10px 0; flex-wrap: wrap; }
.ck-subtab { padding: 4px 12px; font-size: 12.5px; border-radius: 999px; border: 1px solid var(--line); background: transparent; color: var(--muted); cursor: pointer; }
.ck-subtab.is-on { border-color: var(--acid); color: var(--acid); }
```
（颜色变量以文件内已有的为准，`--acid / --line / --muted / --s2` 若不存在就选现有同名风格变量，不要新造色值体系）

---

## D. 验收

### D1. 后端（隔离临时库，脚本放 `tests/temp/` 跑完删）

1. `reset_mock(days="75")` 后：
   - `sc_purchases` 172 批：`source_code` 只含 S015/S016/S002 三家且都 > 0 批；`slaughter_house_code` 含 S001 与 S013 且都 > 0 批
   - `yield_variance()`：`rows[0]` 有 `source_name / channel / slaughter_house_name` 且非空
   - `by_source` 恰 3 行；`by_channel` 恰 3 行（活牛养殖直采 / 活牛批发 / 牛肉批发）；`by_slaughter` 恰 2 行
   - 各分段 `actual_kg == 理论汇总 rows 中相同 key 的 actual 之和`（±0.1）；三组 `amount_impact` 之和 == `summary.amount_impact`（±1）
   - `by_slaughter` 中 S013（衢州飞云）的 `var_rate` < S001 的 `var_rate`（衢州更差）
   - `summary.by_source_worst` 非空且等于 `by_source` 第一条
2. `yield_variance(level="red")` 时 `by_source` 仍为 3 行（分段统计不受 level 过滤）
3. `yield_variance_detail(batch_no=<任一批>)`：`batch.slaughter_house_name` 非空，`attribution.channel` ∈ {活牛养殖直采, 活牛批发, 牛肉批发}
4. `upsert_purchase(date, supplier_code="S001", carcass_kg, unit_price, outputs, source_code="S015", slaughter_house_code="S001")` → 新批次 `source_name == "临安牧歌生态养牛场"`；不传 `source_code` 但传 `po_no=<已有PO>` → source 自动取该 PO 的 supplier
5. 派生库存仍非负：`inventory_balance()["data"]["totals"]["balance_kg"] >= -0.5`
6. P3 回归：阈值 0.015/0.03/0.05/0.5；红批 ≥ 2； cockpit `yield` 与 `出肉异常` 告警仍在
7. P2 回归：管线 7 节点、应付账龄四键、期初合计 14200

### D2. 前端（Playwright 实测）

- `#/cockpit` 打开默认「总览」：hero + 4 卡 + 红灯 + 成本构成可见；管线 / 出肉 / 应付 三个 pane 隐藏
- 点「采购管线」→ 7 个节点可见；点「出肉差异」→ 面板可见；点「应付与账龄」→ 应付表可见（有账龄列）
- 出肉差异内有 4 个分段按钮：点「牛源供应商」→ 表格出现 3 家供应商名与等级徽标；点「屠宰场」→ 2 家屠宰场（临安屠宰场 / 衢州飞云屠宰场）；点「渠道类型」→ 3 类渠道
- 批次明细表出现「牛源」「屠宰场」两列；点击批次行打开明细抽屉，显示归属行
- 每切换一次 tab / dim 后 `pageerror` 为空；重复切换 tab 不出现事件重复绑定（例如点击 2 次「出肉差异」仍正常）

---

## E. 配置 / 文档 / 约束

- `config.json`：工具数仍 56（不新增工具），`version` → `"0.5.0"`；`yield_variance` / `upsert_purchase` 的 description 补一句来源分段 / source_code、slaughter_house_code 参数
- `README.md` / `SPEC.md` / `skills/finance_copilot/SKILL.md`：补「出肉差异按牛源/渠道/屠宰场分段」「驾驶舱 4 板块 tab」
- 不改现有工具 name/action；`upsert_purchase` 只追加可选参数
- 每步 `node --check ui/app.js`、`python -m py_compile actions.py`、`json.load config.json`
- 验收脚本跑完删除；不要 push；最后一行只写 `本轮结束`
