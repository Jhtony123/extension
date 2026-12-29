# Desktop → Agent CLI · INDEX（T006 · write）

## Workspace
- ABS: D:\DesktopAgent\extensions\user\talk_studio
- Instruction library: D:\DesktopAgent\extensions\user\talk_studio\chat
- Index: D:\DesktopAgent\extensions\user\talk_studio\chat\README.md

## Read order (mandatory)
1. chat/README.md
2. chat/07-prd-ui-redesign.md
3. chat/08-todo-ui-redesign.md

## This turn
- Goal: 按 07/08 落地 talk_studio UI 二次设计 P0（轮询节点 patch 消除整页刷新、三栏布局 + 4 阶段 Stepper、唯一主按钮 + 统一状态徽章、响应式断点与卡片自适应、生成中进度与任务徽标、提交前确认弹窗）
- Mode: write
- Write scope（只允许改这些）:
  - ui/index.html
  - ui/styles.css
  - ui/app.js
  - 可新增 ui/ 下新文件（原生 JS/CSS，不引 npm/打包）
- 不做: 不改 actions.py / storyboard.py / config.json / happywan.py；不删任何现有元素 id；不改 API action 名与参数；不复活 TTS；不引外链资源（CSP 限制）。

## Acceptance（完成前逐条自证）
1. `node --check ui/app.js` 通过（在 D:\DesktopAgent\extensions\user\talk_studio\ui 下）
2. app.js 中 `startSbPolling` 不再调用 `openProject`；轮询走 `shot_status` 并只做 DOM 节点 patch（按 data-shot-idx / data-seg-no）
3. 三栏布局 .ws / .ws-rail / .ws-main / .ws-side 存在；4 阶段 Rail（素材/脚本/生成/成片）可切换，切阶段只切换 hidden，不整页重建
4. 同屏 `.btn--primary` ≤1
5. styles.css 含 ≥3 个 @media 断点；卡片栅格使用 min(100%, var(--card-min))
6. 顶部导航有任务徽标（运行中段数）
7. 交付回报：改了哪些文件 + 每项验收证据（grep/命令输出）

## Constraints
- Follow chat/ documents; do not invent conflicting requirements
- Do not open IDE/GUI
- When fully done, final line ONLY: 本轮结束
