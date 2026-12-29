# Desktop → Agent CLI · INDEX (T006 · P2 采购首页重做 + 管线 + 自动串联 + 应付期初)

## Workspace
- ABS: D:\DesktopAgent\extensions\user\quanshi_finance   （独立 git 仓库，插件目录 = 仓库根）

## Read order (mandatory)
1. chat/README.md
2. chat/02-prd-p2-cockpit.md   ← 本轮需求全文（A 首页 / B 管线 / C 自动串联 / D 应付期初 / E 验收 / F 返回结构）
3. chat/03-todo-p2.md          ← 勾选顺序
4. actions.py 现有 `_payable_of` / `_po_status` / `procurement_cockpit` / `po_list` / `upsert_purchase`
5. ui/index.html / ui/app.js / ui/styles.css 的采购 section（cockpit / po / purchase-entry / payments）

## This turn
- Goal: 按 02-prd 完成第 1 块（数据层 + 5 个新后端工具 + cockpit 新返回）→ 第 2 块（前端首页结论条 / 4 卡 / 7 节点管线 / 应付表 / 期初抽屉）→ 第 3 块（文档 + 验收）
- Mode: write

## Constraints
- 不改现有 49 个工具的 name / action；新工具追加到 config.json，版本升 0.3.0
- 不做审批/权限；不加依赖；前端原生 JS，继续「列表优先 + 抽屉」+ Esc 关闭
- 库存/加工费为派生口径，不要另造手工录入单
- 每块做完 `node --check ui/app.js` + `py_compile` + `json.load config.json`；临时验收脚本跑完删除
- 不要 push；不要输出 turn_* 标记

## Completion signal (soft)
- 全部完成后最后一行只写：本轮结束
