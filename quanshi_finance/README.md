# 泉市财务管理（quanshi_finance）

鲜切牛肉火锅「供应链 + 多门店」财务经营驾驶舱。本地 SQLite 落库，人与 AI 共用同一套数据；管理页为 5 入口 + 子页（`ui.mode=custom`，纯静态 HTML/JS，无需构建）。

- id：`quanshi_finance`
- 激活：会话输入 `/ext:quanshi_finance`
- 独立页：`http://127.0.0.1:8765/extensions/quanshi_finance/ui/`
- 工具：56 个 MCP 工具（`config.json` → `mcp_tools`，v0.14.0）
- 数据：`data/extensions/quanshi_finance/plugin.db`（表前缀 `ext_qsfin_`，含采购闭环 P1/P2 表）

## 功能范围

| 入口 | 子页 | 内容 |
|------|------|------|
| 总览 | `#/overview` | 年 / 月 / 日营业额、客流、客单价、整牛采购与出成、供应链毛利、多门店对比 |
| 采购 | `#/purchase` | 采购驾驶舱（`#/cockpit`，4 板块 tab：总览〔结论条 + 4 卡 + 红灯 + 成本构成〕/ 采购管线〔7 节点〕/ 出肉差异〔分部位·牛源供应商·渠道类型·屠宰场 四维 + 四级灯 + 批次明细〕/ 应付与账龄〔含期初、账龄分档〕）· 采购订单（`#/po`）· 采购日录入（自动挂 PO/送宰单）· 付款台账 · 供应商管理 · 供应链总览 |
| 门店 | `#/store` | 多门店列表 · 门店日录入 · 日清对账（资金日清 / 牛肉食材日清 / 券核销台账 + 红黄绿灯看板）· 渠道穿透（堂食 / 团购 / 外卖折扣·佣金·投流）· BEP 模型（会计 / 现金流 / 渠道穿透三种 BEP + 敏感性矩阵）· 梯队与穿透（A-D 部位毛利梯队、双层 BOM 差异穿透） |
| 基础数据 | `#/base` | 门店档案（每店一套：门店信息 + 独立经营参数）· 菜单与 BOM · 部位参数图谱（`#/atlas`）· 整牛分割分摊 · 集团参数 · 数据对接与尽调（20 项入职清单） |
| 口径说明 | `#/guide` | 口径红线、公式与参数来源 |

全局日期：顶栏 `#period-bar` 统一选年 / 月 / 日，总览 / 采购 / 门店（含日清）共享同一期间。

## 经营参数两层（v0.6/v0.7）

- **集团参数**：`ext_qsfin_params` 的 `supply` / `wholecow` / `threshold`（14 项），改 `set_param`。
- **门店参数**：`ext_qsfin_store_params` 每店一套 21 项（`base` / `fixed` / `variable` / `cashflow`），改 `set_store_param(store_code, key, value)`。
- 两层互不覆盖：门店就门店的参数，集团就集团的参数；`rent/labor/other_fixed` 与门店信息表双向同步。
- 集团模型 = 各门店模型加总（营收 / 固定费用相加，边际贡献率按营收加权）。

## 目录

```
quanshi_finance/
├─ config.json          # 插件配置（56 个 mcp_tools、5 个页面入口、UI 路由）
├─ run.py               # 作业入口：seed_mock 初始化演示数据（幂等，reset=true 才重建）
├─ actions.py           # 56 个 action 实现（查询 / 改参数 / 日维录入 / 采购闭环 / CSV 导入）
├─ compute.py           # BEP / 渠道穿透 / 整牛分摊 / 双层 BOM 桥 / 集团模型加总
├─ storage.py           # SQLite 连接与表白名单
├─ schema.sql           # ext_qsfin_* 表（含采购闭环与应付期初）
├─ seed_mock.py         # 主演示数据生成（75 天：日清 / 券核销 / 门店日报 / 尽调…）
├─ supply_seed.py       # 供应链演示数据（整牛批次 / 分割出成 / 三配 / 14 家供应商 / 门店差异参数）
├─ mock/
│  └─ quanshi_mock.sql  # 演示库 SQL 快照（14,055 行，可直接恢复到 plugin.db）
├─ skills/finance_copilot/SKILL.md   # 给 AI 的说明书（工具用法 + 口径红线）
├─ SPEC.md              # 数据模型、计算口径、页面信息架构
└─ ui/                  # index.html + app.js + styles.css + atlas-svg.js（牛体部位矢量图）
```

## 演示数据（mock）

`seed_mock.py` + `supply_seed.py` 生成 75 天（默认 2026-10-01 起）的四店演示数据：

- 4 家门店：LA01 / YQ01 / XS01 / BJ01（各有独立门店参数）
- 16 家供应商：活牛养殖 / 活牛批发、屠宰分割、牛肉批发、蔬菜、酒水、包材、冷链、设备、物业、系统服务等全类型
- 采购闭环演示：最近约 10 天 PO / 验收 / 送宰 / 付款（含待验收、待送宰、超期未付）
- 整牛采购 172 批、分割出成 1,720 行、每日三配 9,900 行、门店日报 300 行
- 资金日清 676 行、鲜切牛肉日清 825 行、券核销 225 行、入职尽调 20 项

三种用法：

1. 首次 `/ext:quanshi_finance` 运行 `run.py` 自动播种（幂等，不覆盖已有修改）。
2. 工具 `quanshi_finance__reset_mock(days=75)` 重置为干净演示数据。
3. 直接恢复 SQL 快照：

```powershell
sqlite3 <DesktopAgent>\data\extensions\quanshi_finance\plugin.db ".read quanshi_finance/mock/quanshi_mock.sql"
```

> 演示数据全部为模拟值，带【待实测校准】/【调研推算】标记的参数只用于结构演示，不得对外报数。逐项换成真实参数用管理页或 `set_param` / `set_store_param` / `update_cut` / `update_channel` / `import_csv`。

## 变更记录

- 2026-12-29 · v0.14.0 · P14 采购进度改成 7 张独立卡片，点击开抽屉看该节点 PO 明细（卡住/已进入），Esc/关闭返回不跳页；procurement_pipeline 每节点增 items_done / items_stuck
- 2026-12-29 · v0.13.0 · P13 移除「采购管线」tab（v0.12.1 为左右表头对齐）：7 节点进度条拆入总览页「采购进度」紧凑 7 格（可点跳转），卡住节点拆入红灯清单「管线挂起」类
- 2026-12-29 · v0.12.0 · P11 部位成本系数分摊：新增集团参数 `cost_alloc_method`（1 系数法 exp_coef 默认 / 2 售价法 price_menu / 3 均摊法）；分部位表与明细抽屉增「系数 / 单位成本 / 理论成本 / 实际成本」列；阈值抽屉可选分摊方法
- 2026-12-29 · v0.11.0 · P10 出肉差异补「成本金额」：批次/分组/summary 加 purchase_cost / processing_fee / total_cost / cost_per_head / cost_per_kg_carcass / cost_per_kg_actual / cost_per_kg_theory / cost_gap_per_kg；明细抽屉与列表新增单头成本、实际出成成本列
- 2026-12-29 · v0.10.0 · P9 出肉差异补「牛只数 + 出肉率」：批次/分组/summary 加 heads、carcass_per_head；分部位加 标准出肉率 theory_rate、实际出肉率 actual_rate、偏差 rate_gap_pp；批次明细抽屉放宽到 900px 并加口径说明；明细表增加 头数/出成率列
- 2026-12-29 · v0.9.0 · P8 出肉差异点击联动：等级 chip / 维度汇总行 → 筛选批次明细（含筛选条与清除）；红灯「出肉异常」条目 → 跳到出肉差异并打开该批分部位抽屉；批次行新增 cuts_bad
- 2026-12-29 · v0.8.0 · P7 全屏信息密度优化：顶部 chrome 压紧（标题/期间条/导航）；≥1500px 页面标题+说明与子页 tab 合并同一行、驾驶舱期间 chip 与板块 tab 同行；指标数字 22→28/30px、表格 13px；出肉差异 chips 与等级计数同行
- 2026-12-29 · v0.7.0 · P6 宽屏自适应：取消页面 1180px 硬上限（上限 2200px、内边距随视口 clamp）；≥1400px 总览板块 结论条/4卡通栏 + 红灯清单与成本构成并排；≥1500px 出肉差异维度汇总与批次明细并排；窄屏保持单列
- 2026-12-29 · v0.6.0 · P5 红灯清单改版：按类目卡片分组（严重/关注色带、逐类计数与涉及金额、默认预览 4 条可展开/折叠）+ 告警带 单号/对方/金额/差异率 结构化字段
- 2026-12-29 · v0.5.0 · P4 驾驶舱分板块（总览 / 采购管线 / 出肉差异 / 应付与账龄）+ 出肉差异按牛源供应商 / 渠道类型 / 屠宰场分段（批次新增 source_code、slaughter_house_code）
- 2026-12-29 · v0.4.0 · P3 胴体出肉量差异预警（理论 vs 实际、四级灯、阈值可维护）+ 应付账龄分档
- 2026-12-29 · v0.3.0 · P2 采购首页：结论条 / 4 卡 / 7 节点管线 / 应付期初可维护；采购日录入自动挂 PO；库存与加工费派生
- 2026-12-29 · v0.2.0 · P1 采购闭环前半段：采购订单 / 活牛验收 / 送宰 / 付款台账 / 采购驾驶舱（不做审批与权限，单据录进来即生效）

## 关键口径

- 总账不设「材料成本差异」科目；价差（采购 / 供应链）与量差（门店切配 / 盘点 / 漏单）只在管理报表层拆解（`bom_bridge`）。
- 损耗量 = 期初 + 标准净料 − 期末盘点 − 理论销量；理论销量由标准净料反推。
- 现金流水收 = 实收 − 系统应收；私户 / 个人收款码一律红灯。
- 现金流 BEP 剔除折旧摊销，计入本息 / 分期 / 补缴 / 资本支出。
- 变动成本率与渠道穿透加权边际贡献率差异应 ≤ 2pt。
