# Desktop → Agent CLI · INDEX (T007 · P3 胴体出肉量差异预警 + 应付账龄)

## Workspace
- ABS: D:\DesktopAgent\extensions\user\quanshi_finance   （独立 git 仓库，插件目录 = 仓库根）

## Read order (mandatory)
1. chat/README.md
2. chat/04-prd-p3-yield.md   ← 本轮需求全文（A 出肉量差异预警 / B 应付账龄 / C 验收 / D 文档）
3. actions.py：`_payable_by_supplier_data`、`procurement_cockpit`、`_inventory_balance_data`、`_pipeline_data`、`set_param`
4. seed_mock.py `_migrate()`（参数 INSERT OR IGNORE 列表）、supply_seed.py `seed_supply` 批次生成循环末尾
5. ui/index.html + ui/app.js 采购 cockpit section（ck-hero / ck-pipeline / ck-payable / op-drawer 抽屉模式）

## This turn
- Goal: 实现 P3：A 出肉量差异（理论 vs 实际、四级灯、阈值参数、2 个新工具、 cockpit 面板 + 抽屉）、B 应付账龄分档，全部自验
- Mode: write

## Constraints
- 不改现有 54 个工具签名；新工具 2 个（yield_variance / yield_variance_detail）→ 总 56，version 0.4.0
- 理论出成率 = Σ(部位 cow_kg，剔除碎肉/边角料) / cow_weight_kg；理论 = 胴体 × 出成率；实际 = Σ cut_output
- 阈值走 threshold 组 4 个新参数：yield_var_green 0.015 / yield_var_yellow 0.03 / yield_var_red 0.05 / yield_var_min_kg 0.5（_migrate 里 INSERT OR IGNORE）
- 等级：green 正常 / yellow 关注 / orange 预警 / red 异常；|var_kg| < min_kg 直接 green
- 演示注入：最近 12 批按 2 红 / 3 橙 / 4 黄 缩放吊龙+嫩肉 kg（只 UPDATE sc_cut_output）
- 抽屉复用 .pe-drawer，id 前缀 yv-；Esc 关闭；面板插在管线之后、应付之前
- 每步 node --check ui/app.js + py_compile + json.load config.json
- 验收脚本放 tests/temp/ 跑完删除；不要 push

## Completion signal (soft)
- 全部完成后最后一行只写：本轮结束
