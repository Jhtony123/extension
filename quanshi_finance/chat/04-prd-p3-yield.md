# P3 需求 · 胴体出肉量差异预警 + 应付账龄（续 P2）

> 面向 Cursor 实施。定位不变：**汇总看板**，只做数据承载/派生/预警，不做审批与流程录入。
> 前置：P2 已上线（首页 hero/4卡/7节点管线/应付表/期初抽屉，54 工具，v0.3.0）。

## 0. 用户原话

> 需要继续。同时，对于本插件，在采购环节，有个重要的展示，对于牛胴体采购后，有理论的出肉量，进行屠宰后，会有实际出肉量，这里就会有老板关心的差异问题，不同的差异，在超出范围，会有不同的预警。这部分你可以设计一下

本文件即设计稿。两块交付：

| # | 交付物 | 一句话 |
|---|---|---|
| A | **胴体出肉量差异预警** | 每批胴体：理论出肉量 vs 实际分割出肉量 → 差异 kg / 差异率 / 金额影响 → 四级灯（正常/关注/预警/异常），超阈值自动进红灯清单 |
| B | **应付账龄分档**（续 P2） | `payable_by_supplier` 每行加 未到期 / 逾期1-30 / 31-60 / 60+ 四档，首页应付表用一列「账龄」展示 |

---

## A. 胴体出肉量差异预警

### A1. 口径（关键，先读）

- **理论出成率（标准综合出成率）** `std_rate = Σ(部位 cow_kg) ÷ cow_weight_kg`
  - `cow_kg` 取 `ext_qsfin_cuts.cow_kg`，**剔除「碎肉/边角料」**（边角料走 `offcut_kg/meatball_kg`，另一条线）
  - `cow_weight_kg` 取集团参数 `cow_weight_kg`（当前 65 kg/头）
  - 当前演示值：Σ=38.3 kg，std_rate = 38.3 / 65 = **58.92%**
- **单批理论出肉量** `theory_kg = carcass_kg × std_rate`（按该批实际胴体重等比折算，兼容胴体 63~68kg 波动）
  - 分部位理论：`theory_cut_kg = carcass_kg × (cut.cow_kg ÷ cow_weight_kg)`
- **单批实际出肉量** `actual_kg = Σ ext_qsfin_sc_cut_output.kg (该 batch_no)`（可分割部位合计，不含边角料）
  - 分部位实际：同表按 cut
- **差异** `var_kg = actual_kg − theory_kg`；`var_rate = var_kg ÷ theory_kg`
  - 负数 = 少出（不利，老板最关心）；正数 = 多出（有利，但若过大提示过磅/归类复核）
- **金额影响** `amount_impact = Σ_cut var_cut_kg × unit_cost_rel(cut)`
  - `unit_cost_rel` 取 `compute.whole_cow(pm, cuts, offcuts)["rows"][部位]["unit_cost_rel"]`（整牛分摊单位成本，元/kg）
  - 正 = 多出成有利；负 = 少出成不利
- **综合出成率** `actual_rate = actual_kg ÷ carcass_kg`；`rate_gap_pp = (actual_rate − std_rate) × 100`（百分点，保留 1 位小数）
- **边角料/制丸**（`offcut_kg`、`meatball_kg`）**不并入综合出成**，仅作参考：批次明细里给出「边角料/制丸 实际 kg vs 标准 4.2kg×carcass/65」一行，不参与等级判定。

### A2. 分级阈值（集团参数 `threshold` 组，可在「集团参数」页直接改）

新增 4 个参数（`seed_mock._migrate()` 的 INSERT OR IGNORE 列表里追加，老库自动补齐）：

| key | label | 默认 | unit | note |
|---|---|---|---|---|
| `yield_var_green` | 出肉差异_绿灯上限 | 0.015 | 差异率 | \|差异率\| ≤ 该值 → 绿灯 正常 |
| `yield_var_yellow` | 出肉差异_黄灯上限 | 0.03 | 差异率 | ≤ 该值 → 黄灯 关注 |
| `yield_var_red` | 出肉差异_红灯下限 | 0.05 | 差异率 | ≤ 该值 → 橙灯 预警；> 该值 → 红灯 异常 |
| `yield_var_min_kg` | 出肉差异_最小计量 | 0.5 | kg | \|差异 kg\| < 该值不看差异率，直接判绿（小量噪音） |

**判定函数** `_yield_level(var_kg, var_rate, th)`：
```
a = abs(var_kg); r = abs(var_rate)
if a < th.min_kg: "green"
elif r <= th.green: "green"
elif r <= th.yellow: "yellow"
elif r <= th.red: "orange"
else: "red"
```
等级中文：`green 正常 / yellow 关注 / orange 预警 / red 异常`；再给一个方向词：`var_kg < 0 → "少出"`；`>= 0 → "多出"`（绿灯时方向词给 `""`）。

**分部位等级**：同一函数，`var_kg = var_cut_kg`，`var_rate = var_cut_kg / theory_cut_kg`。部位明细里逐行打等级标记。

### A3. 后端工具（2 个新工具 → 总 56 个，`config.json` 追加，version 升 `0.4.0`）

#### 1) `yield_variance(date_from="", date_to="", level="", batch_no="") -> dict`

- 过滤：`ext_qsfin_sc_purchases.date` 在 [date_from, date_to]；`batch_no` 精确过滤；`level` 过滤（`green|yellow|orange|red`，传了只留该等级批次）
- 与 `procurement_cockpit` 的全局日期一致（date_from/date_to 来自全局期间）
- 返回（`_ok(summary_text, data)`）：

```json
{
  "thresholds": {"green":0.015,"yellow":0.03,"red":0.05,"min_kg":0.5},
  "std": {"cow_weight_kg":65,"std_cut_kg":38.3,"std_rate":0.5892},
  "summary": {
    "batches": 172, "carcass_kg": 11161.4, "theory_kg": 6576.0, "actual_kg": 6540.2,
    "var_kg": -35.8, "var_rate": -0.0054, "std_rate": 0.5892, "actual_rate": 0.5859,
    "rate_gap_pp": -0.33, "amount_impact": -2150.0,
    "counts": {"green": 120, "yellow": 38, "orange": 9, "red": 5},
    "worst": [ {"batch_no":"TZ-261214-2","date":"2026-12-14","var_kg":-2.4,"var_rate":-0.0627,"level":"red","amount_impact":-150.2}, ... ]   // 按 var_kg 升序（最不利在前）最多 5 条
  },
  "rows": [
    {"batch_no":"TZ-261214-2","date":"2026-12-14","supplier":"临安屠宰场","supplier_code":"S001",
     "po_no":"PO-261214-01","carcass_kg":65.0,"theory_kg":38.3,"actual_kg":35.9,
     "var_kg":-2.4,"var_rate":-0.0627,"level":"red","level_label":"异常","direction":"少出",
     "amount_impact":-150.2}
  ],
  "cut_summary": [
    {"cut":"吊龙","theory_kg":946.0,"actual_kg":880.0,"var_kg":-66.0,"var_rate":-0.0698,"level":"red","level_label":"异常","amount_impact":-…}
  ]
}
```

- `rows` 排序：**等级严重度降序（red→orange→yellow→green）→ |var_kg| 降序**；最多返回 300 行（`rows_total` 字段给出满足条件的总批次数）
- `cut_summary`：期间内各部位汇总（同 A1 分部位口径），按 `amount_impact` 升序（最不利在前）
- 批次 `po_no` 取自 `ext_qsfin_sc_purchases.po_no`（可为空）
- `summary` 文本例：`出肉量差异 · 172 批 · 差异 −35.8kg（−0.5%）· 红 5 / 橙 9 · 金额影响 −¥2,150`

#### 2) `yield_variance_detail(batch_no="") -> dict`

- 必须有 `batch_no`；不存在返回 `_err("未找到批次：…", "not_found")`
- 返回该批：`{batch: {…同 rows 行…}, cuts: [{cut, theory_kg, actual_kg, var_kg, var_rate, level, level_label, unit_cost, amount_impact}], byproduct: {std_kg, actual_kg, var_kg}, thresholds, std}`
  - `cuts` 含「碎肉/边角料」以外的全部 `cuts` 行（cow_kg>0 的）；按 `var_kg` 升序
- 摘要文本：`{batch_no} · 理论 {theory}kg / 实际 {actual}kg · 差异 {var:+.2f}kg（{rate:+.1%}）· {level_label}`

#### 3) `_yield_variance_data(conn, date_from, date_to, level)` 内部函数供 `procurement_cockpit` 复用

### A4. `procurement_cockpit` 返回追加（保留现有全部字段）

- 新增 `"yield": {…与 yield_variance 相同的 data（阈值/汇总/前 50 行/分部位汇总）…}`
- `alerts` 追加 kind **`出肉异常`**：仅 `orange`/`red` 批次，`level` 映射 `orange→warn`, `red→danger`：
  - `message`: `{batch_no} 综合出成 {actual_rate:.1%}，理论 {std_rate:.1%}，差异 {var_kg:+.1f}kg（{var_rate:+.1%}）约 {amount_impact:+,.0f} 元`（简写即可）
  - 每类最多 10 条（沿用现有分组截断），排在最前（kind 顺序：`出肉异常` → `应付超期` → `活重差异` → `屠宰率`）
- `hero` 不动（保持 P2 结构）

### A5. 演示数据：注入可看的差异（确定性，`supply_seed.seed_supply` 末尾）

- 在批次生成循环结束后（全部 172 批插入完），对**最近若干批次**按日期倒序注入差异（`date DESC, batch_no DESC` 取前 12 批）：
  - 第 1~2 批：红灯 —— 把该批 `吊龙` 与 `嫩肉` 的 `sc_cut_output.kg` × 0.86（约 −7%）
  - 第 3~5 批：橙灯 —— 同样两部位 × 0.93（约 −3.6 ~ −4.6%）
  - 第 6~9 批：黄灯 —— 同样两部位 × 0.965（约 −2.0 ~ −2.5%）
  - 其余不动
- 只 UPDATE `ext_qsfin_sc_cut_output`，不动 `sc_purchases`（出成少了不影响采购额）
- 注入后不得破坏 P1/P2 的既有断言（如 `inventory_balance` 总额可能略变，但只要求 `balance_kg >= 0` 的关系仍成立；如验收脚本里对 cut_output 总量有硬编码断言请同步更新）

### A6. 前端（`ui/index.html` + `ui/app.js` + `ui/styles.css`）

**位置**：`#/cockpit`，插在「采购管线」面板之后、「应付」面板之前。

```
┌ 面板：出肉量差异 · 理论 vs 实际 ─────────────── [阈值] [看明细] ┐
│  chips:  理论出成率 58.9% → 实际 58.6%（−0.3pp）   差异 −35.8kg（−0.5%）  金额影响 −¥2,150 │
│  count chips:  正常 120 · 关注 38 · 预警 9 · 异常 5   （按等级着色）                        │
│  ┌ 分部位汇总（紧凑表，前 6 行，按影响最不利）───────────────────────────────┐            │
│  │ 部位 | 理论kg | 实际kg | 差异kg | 差异率 | 等级 | 金额影响 │               │            │
│  └────────────────────────────────────────────────────────────────────────┘            │
│  ┌ 批次明细表（前 15 行，红/橙优先，按 |差异| 降序）───────────────────────────┐            │
│  │ 批次 | 日期 | 胴体kg | 理论kg | 实际kg | 差异kg | 差异率 | 等级 | 金额影响 │  → 点击行打开抽屉 │
│  └────────────────────────────────────────────────────────────────────────┘            │
└──────────────────────────────────────────────────────────────────────────────┘
```

- 面板 `id="ck-yield"`，标题行右侧两个按钮：`#btn-yv-open`（阈值，文案「阈值」）与 `#btn-yv-list`（可选，文案「全部批次」→ 切换到 `#/purchase-entry`，可省略）
- 文案都用「理论 / 实际 / 差异」，等级徽标 `.yv-tag.is-green/.is-yellow/.is-orange/.is-red`（颜色参考现有 `--ok / --warn / --danger`，orange 用 `--warn` 偏橙或新增 `--orange`）
- **行点击 → 抽屉 `#yv-drawer`**：显示该批 `yield_variance_detail`：头部（批次 / 日期 / 胴体 / 理论 / 实际 / 差异 / 等级）+ 分部位表 + 边角料行
- **阈值按钮 → 同一抽屉的阈值模式**（标题「出肉差异阈值」）：4 个 number 输入（绿灯上限 / 黄灯上限 / 红灯下限 / 最小计量 kg，百分比输入用小数 0.015 形式或按 % 输入均可，只要保存前换算正确）+ 保存按钮 → 逐项 `set_param`（key 用上表）→ 关闭并 `loadCockpit()` 刷新
- 抽屉复用 `.pe-drawer / .pe-drawer-mask` 样式；Esc 关闭（`#yv-drawer` 加进现有全局 Esc 处理）；id 前缀 `yv-`
- 阈值提示：`\|差异率\| ≤ 绿灯上限 正常；≤ 黄灯上限 关注；≤ 红灯下限 预警；否则 异常；差异 < 最小计量 kg 视为正常`
- 空数据（无批次）：显示 `<p class="muted">暂无出肉数据</p>`
- 窄屏（<1100px）：KPI 行 wrap；分部位表与批次表出横向滚动（沿用 `.table-wrap`）

---

## B. 应付账龄分档（续 P2）

### B1. `_payable_by_supplier_data` 每行新增

```json
"aging": {"not_due": 0, "d1_30": 23844.8, "d31_60": 0, "d60_plus": 0}
```
- 对每张 PO：`due_d = date + credit_days`；余额 `total_balance ≤ 0.004` 不计
  - `due_d >= today` → `not_due`
  - `1 ≤ (today − due_d).days ≤ 30` → `d1_30`
  - `31..60` → `d31_60`
  - `> 60` → `d60_plus`
- `totals.aging` 为各行相加
- 期初金额（`opening`）不进 aging（不参与超期判定，与现有口径一致）

### B2. 前端应付表

- `#ck-payable` 表头新增一列「账龄」，替换现在的「最早期」列（最早期信息保留在 title 里或删掉均可，以简洁为准）
- 单元格文本：`未到期 ¥x · 1-30 ¥y · 31-60 ¥z · 60+ ¥w`（0 的档位可省略显示，全 0 显示 `—`）；`d60_plus > 0` 用危险色加粗
- 合计行显示 `totals.aging` 同样格式

---

## C. 验收

### C1. 后端（隔离临时库；脚本放 `tests/temp/`，跑完删除）

1. `reset_mock(days="75")` 后 `yield_variance()`：
   - `std.std_rate ≈ 0.5892`（38.3/65，±0.001）
   - `summary.batches == 172`
   - `counts.red >= 2`、`counts.orange >= 3`、`counts.yellow >= 4`（演示注入的批次被识别）
   - `summary.var_kg ≈ actual_kg − theory_kg`，`var_rate ≈ var_kg / theory_kg`
   - `cut_summary` 非空，`rows` 第一条为 red 或 orange 且按等级/|差异| 排序
2. `yield_variance(level="red")` 只返回红批；`yield_variance(batch_no=…)` 只返回该批
3. `yield_variance_detail(batch_no=<红批>)`：`cuts` 长度 = 非边角料部位数（10），含 `吊龙` 且其 `var_kg < 0`、`level != green`；不存在批返回错误
4. 阈值联动：`set_param("yield_var_green", 0.001)` 后，同一批 `yield_variance_detail` 等级判定会变得更严格（green 数量减少 / 该批仍红）；还原 0.015
5. 手工构造一批：`usp` 新建 `carcass_kg=65` 的批次并只写一个部位 `吊龙=2kg`（远低于理论 5.5kg）→ `yield_variance_detail` → `level == "red"`、`var_kg < -10`
6. 不存在的批次 / 空参：`yield_variance_detail()` 返回 `ok=False`
7. `procurement_cockpit()["data"]` 含 `yield`，且 `alerts` 中有 kind `出肉异常` 的条目（red 批对应 `level == "danger"`）
8. 应付账龄：`payable_by_supplier()["data"]["rows"]` 每行有 `aging` 四键；`totals.aging` 四键合计 == `totals.overdue_amount + totals.aging.not_due`（±0.01）
9. P2 原有用例（管线 7 节点、自动挂 PO、期初增改清、库存、cockpit 键）回归通过

### C2. 前端（Playwright 实测）

- `#/cockpit`：`#ck-yield` 面板渲染，含 chips（理论/实际/差异/金额影响）、等级计数、分部位表、批次表；`console/pageerror` 无报错
- 点击某批次行 → `#yv-drawer` 打开显示该批分部位表；Esc 关闭
- 点「阈值」→ 抽屉阈值模式 → 改 `yield_var_red` 为 0.04 保存 → 页面刷新后红灯计数变化（恢复 0.05 后可复原）
- 应付表面板有「账龄」列

---

## D. 文档与配置

- `config.json`：追加 `yield_variance`、`yield_variance_detail` 两个工具（name `quanshi_finance__yield_variance` 等；description 中文；params 用对象数组？——**沿用本文件 config.json 现有 params 写法**）；`version: "0.4.0"`
- `README.md` / `SPEC.md` / `skills/finance_copilot/SKILL.md`：补 2 个工具、出肉量差异口径与四级阈值、应付账龄
- 不改任何现有工具签名/action 名；不动 `todos`（已删）；不做审批/权限
- 每步 `node --check ui/app.js`、`python -m py_compile actions.py`、`json.load config.json`
- 不要 push；最后一行只写 `本轮结束`
