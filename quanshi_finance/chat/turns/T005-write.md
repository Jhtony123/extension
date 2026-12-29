# Desktop → Agent CLI · INDEX (T005 · 续 P1 收尾 · 接 T004 断点)

## Workspace
- ABS: D:\DesktopAgent\extensions\user\quanshi_finance

## Read order
1. chat/README.md
2. chat/01-todo-p1.md
3. docs/采购闭环-实施方案-Cursor.md（§2.5 前端 + §6 验收）

## State（T004 被空闲守护终止，已落盘的部分见 `git diff`）
- ✅ actions.py：9 个工具 + 辅助函数（T004 仅小修：给 procurement_cockpit 加可选 date_from/date_to 等）
- ✅ config.json：已注册 9 个工具，49 个工具，version 0.2.0
- ✅ ui/index.html：cockpit / po / payments 三个 subpage 的 DOM
- ✅ ui/styles.css：新增样式
- ⚠️ ui/app.js 只改了 `GROUPS.purchase.subs` 与 `loaders`（加了 cockpit: loadCockpit / po: loadPo / payments: loadPayments），**但 loadCockpit / loadPo / loadPayments 三个函数还没写** → 现在页面会 ReferenceError
- ⬜ README / SPEC / SKILL 同步
- ⬜ 后端 10 条用例自验

## This turn
- Goal: ① 在 ui/app.js 里补齐 `loadCockpit()` / `loadPo()` / `loadPayments()` 及所需抽屉与事件（严格照 index.html 里已写好的元素 id，先 Read index.html 对应 subpage 确认 id 与按钮）；② 同步 README / SPEC / SKILL；③ 跑自验（node --check、py_compile、json.load、后端 10 条用例）
- Mode: write

## Constraints
- 只改 quanshi_finance 内文件；不加依赖；不改现有 40 个工具名/action；不改 compute.py 口径
- 不做审批/权限；前端原生 JS，列表优先 + 抽屉
- 每次编辑后跑 `node --check ui/app.js`；不要 push；不要输出 turn_* 标记
- **每完成一个函数就落盘一次**，避免再次被空闲守护中断

## Completion signal (soft)
- 全部完成后最后一行只写：本轮结束
