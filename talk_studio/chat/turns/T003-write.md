# Desktop → Agent CLI · INDEX (WRITE · 第 1/3 轮：模式切换 + 素材 + 分析)

## Workspace
- ABS: D:\DesktopAgent\extensions\user\talk_studio
- Instruction library: D:\DesktopAgent\extensions\user\talk_studio\chat\
- Index: D:\DesktopAgent\extensions\user\talk_studio\chat\README.md

## Read order (mandatory)
1. chat/README.md
2. chat/03-prd-storyboard-ui.md   ← 本轮的唯一施工图（PRD）
3. chat/06-acceptance.md（仅看"非目标/硬门禁"口径）

## This turn（T003 = PRD §5.1 5.2 5.3 5.4 5.5 + §6 相关 CSS + §3 常量）
- Goal: 给 talk_studio 的 UI 加「项目类型（口播 / 实拍分镜）」+ 分镜模式切换 + 分镜工作台第 1 步「导入素材」、第 2 步「素材分析」。
- Mode: **write**（用户已授权）
- 本轮**只做 PRD 的 §3 / §5.1 / §5.2 / §5.3 / §5.4 / §5.5 + §6**。§5.6–§5.9（③④⑤⑥）**下一轮**做，本轮不要写（但 `renderProject` / `openProject` 里只加本轮的挂载点：`applyProjectMode` + `renderSbMaterials` + `renderSbCards`）。
- 文件：`ui/index.html`、`ui/app.js`、`ui/styles.css`（只加 §6 里需要的 class）

## Constraints
- 严格照 chat/03-prd-storyboard-ui.md 的 id / 文案 / 常量名照抄（Desktop 验收会对 id 对账）
- 不改任何 .py；不改 config.json（version 留到第 3 轮）；不动口播六步的逻辑
- 不重排全文件，只做局部插入/追加；不加依赖
- 不调用任何 talk_studio 工具（不发起网络请求）
- `node --check ui/app.js` 必须通过（node 在 PATH 里）
- 不打印 coding_cli: turn_* 标记

## Done 判据（本轮回复里打勾）
- [ ] `#new-project-mode` 已加到新建项目面板；`create_project` 带 `mode`
- [ ] `#project-mode-badge`、项目卡片类型前缀
- [ ] 6 个 `data-sb="1"` 的占位 section（只做了 sb-step-1 / sb-step-2 的内容，sb-step-3..6 留空占位也先放好，都 hidden）
- [ ] `applyProjectMode(p)` 切换逻辑（§5.3 的代码）
- [ ] `renderSbMaterials` / `renderSbCards` / 上传 / 删除 / 分析（btn-sb-analyze / btn-sb-analyze-all）事件
- [ ] `node --check ui/app.js` OK

## Completion signal (soft)
- When fully done, final line ONLY: 本轮结束
