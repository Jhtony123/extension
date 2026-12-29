# Desktop → Agent CLI · INDEX (WRITE · 第 3/3 轮：逐镜生成 + 拼接成片 + 质检)

## Workspace
- ABS: D:\DesktopAgent\extensions\user\talk_studio
- Instruction library: D:\DesktopAgent\extensions\user\talk_studio\chat\
- Index: D:\DesktopAgent\extensions\user\talk_studio\chat\README.md

## Read order (mandatory)
1. chat/03-prd-storyboard-ui.md（§5.8 ⑤ 逐镜生成 / §5.9 ⑥ 拼接成片+质检 / §5.10 §5.11 挂载点 / §4 数据契约 / §8 边界 / §9 验收）
2. ui/app.js 里已有的 `renderSb*` / `applyProjectMode` / `openProject` / `startVideoPolling`（照它的轮询写法）

## This turn（T005 = PRD §5.8 §5.9 §5.11 + 收尾）
- Goal: 分镜工作台第 5 步「逐镜生成」（算费用 / 预览提示词 / 提交生成带 confirm / 轮询 shot_status / 每镜视频预览 + 失败重做）+ 第 6 步「拼接成片 + 质检」；把 sb 分支的 render 挂全；收尾 bump 版本。
- Mode: **write**

## 本轮收尾（PRD 之外的两件小活）
1. `config.json`：`version` → `0.28.0`（只改 version，不动 mcp_tools）。
2. `README.md` 文末加一条 `## v0.28.0 · 实拍分镜工作台 UI（可见的分镜六步）`：写清楚「新建项目可选 口播/实拍分镜；分镜项目进编辑器显示 ① 导入素材 ② 素材分析 ③ 分镜脚本 ④ 按镜配音 ⑤ 逐镜生成 ⑥ 拼接成片；只改前端 ui/index.html ui/app.js ui/styles.css + config version」。
3. `skills/page_assist` / `workbench_ops` 文档里若写死了"界面只有口播六步"之类的话 —— **不要改**（不在本轮范围）。

## Constraints
- id / 文案 / 常量名照 PRD 原样；轮询 4000ms；`openProject()` 开头 `stopSbPolling()`；`openProject` 末尾：storyboard 且有 queued/running → `startSbPolling()`
- `gen_shot_video` 只有用户点确认框确认后才带 `confirm: 1`
- 不改 .py、不动口播六步、不加依赖、不发起 tool 调用
- `node --check ui/app.js` 必须通过

## Done 判据
- [ ] `#sb-step-5` / `#sb-step-6` HTML 按 PRD
- [ ] `renderSbVideo` / `renderSbFinal` / `startSbPolling` / `stopSbPolling` / `sbFileUrl` / 常量
- [ ] `btn-sb-quote` / `btn-sb-preview` / `btn-sb-generate`（先 estimate_cost → confirm → confirm:1）/ `btn-sb-refresh` / `data-sb-regen` / `btn-sb-assemble` / `btn-sb-qa`
- [ ] `renderProject` 的 sb 分支挂全 6 个 render；`openProject` 的 stop/start 轮询
- [ ] config.json version 0.28.0；README v0.28.0 条目
- [ ] `node --check ui/app.js` OK

## Completion signal (soft)
- When fully done, final line ONLY: 本轮结束
