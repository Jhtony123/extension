# Desktop → Agent CLI · INDEX (T008 · P4 出肉差异按来源/屠宰场分段 + 驾驶舱分板块)

## Workspace
- ABS: D:\DesktopAgent\extensions\user\quanshi_finance   （独立 git 仓库，插件根 = 仓库根）

## Read order (mandatory)
1. chat/README.md
2. chat/05-prd-p4-source-tabs.md   ← 本轮需求全文（A 归属数据模型 / B 后端分段 / C 前端 tabs / D 验收 / E 配置文档）
3. actions.py：`_yield_variance_data` / `_yield_batch_row` / `yield_variance_detail` / `upsert_purchase` / `_payable_by_supplier_data`
4. supply_seed.py：`seed_supply` 批次循环（约 228-270 行）与 `inject_yield_variance`（448 行）
5. seed_mock.py：`_migrate()`（补列写法）
6. ui/index.html（cockpit 85-143 行）、ui/app.js（loadCockpit 1607 / renderYieldPanel 1723 起）、ui/styles.css（.subtab 风格可参考）

## This turn
- Goal: 实现 P4 —— A 批次归属 source_code / source_name / slaughter_house_code + 种子归属与来源差异注入；B yield_variance 增加 by_source / by_channel / by_slaughter 与 rows 归属字段、detail attribution；C 驾驶舱 4 板块 tab + 出肉差异 4 维度切换；全部自验
- Mode: write

## Constraints
- 不新增工具（仍 56 个）；`upsert_purchase` 只在末尾追加可选参数 source_code / slaughter_house_code；version → 0.5.0
- 分段统计口径与 summary 相同（全量 all_rows，不受 level 过滤）；排序按 amount_impact 升序
- 种子：周末批走 S013 衢州飞云屠宰场，工作日 S001；牛源按 (d.toordinal()+ci)%3 轮转 S015/S016/S002；来源差异注入 inject_source_yield_gap 在 inject_yield_variance 之前调用，且同步下调当日配送防负结存
- 前端 tab 只切 hidden，数据一次 loadCockpit 全渲染；避免重复绑定事件
- 每步 node --check ui/app.js + py_compile + json.load config.json
- 验收脚本放 tests/temp/ 跑完删除；不要 push

## Completion signal (soft)
- 全部完成后最后一行只写：本轮结束
