# Desktop → Agent CLI · INDEX (WRITE · 第 2/3 轮：分镜脚本 + 按镜配音)

## Workspace
- ABS: D:\DesktopAgent\extensions\user\talk_studio
- Instruction library: D:\DesktopAgent\extensions\user\talk_studio\chat\
- Index: D:\DesktopAgent\extensions\user\talk_studio\chat\README.md

## Read order (mandatory)
1. chat/03-prd-storyboard-ui.md（§5.6 ③ 分镜脚本 / §5.7 ④ 按镜配音 / §5.10 挂载点 / §3 常量 / §4 数据契约）
2. ui/app.js 现有的 renderSb* / applyProjectMode（上一轮写的，沿用同一套风格）

## This turn（T004 = PRD §5.6 §5.7 + 把 renderSbShots / renderSbTts 挂进 renderProject 的 sb 分支）
- Goal: 分镜工作台第 3 步「分镜脚本（剧本创作）」+ 第 4 步「按镜配音」。
- Mode: **write**
- 只做 §5.6 与 §5.7（`#sb-step-3` / `#sb-step-4` 的 HTML、`renderSbShots` / `renderSbTts`、`btn-sb-gen-script` / `btn-sb-tts-all` / `data-sb-edit` / `data-sb-save` / `data-sb-cancel` / `data-sb-tts` 事件）。
- §5.8 / §5.9（⑤⑥）**下一轮**做，本轮不要写。

## Constraints（同 T003）
- id / 文案 / 常量名照 PRD 原样
- 不改 .py、不改 config.json、不动口播六步
- 不重排全文件；不加依赖；不发起 tool 调用
- `node --check ui/app.js` 必须通过

## Done 判据
- [ ] `#sb-step-3` 控件（`#sb-duration` 默认值取 `state.settings.sb_duration || 15`、`#sb-script-extra`、`#btn-sb-gen-script`、`#sb-shot-list`）
- [ ] `renderSbShots`：镜头卡片（镜号/时间/景别/运镜/画面/信息任务/光线/台词/表演/sfx/参考图/状态徽章/编辑按钮/行内编辑区）
- [ ] 单镜编辑保存：只把变了的字段组成 patch → `update_script`（dur 转 Number；ref_materials 传原字符串）
- [ ] `#sb-step-4`：`renderSbTts`（每镜一行 + 配音状态 + audio 播放 + 配音/重配按钮）、`btn-sb-tts-all`（带 retime 勾选）、单镜 `data-sb-tts`、warnings 前 2 条 message 进 `#status-sb-tts`
- [ ] `node --check ui/app.js` OK

## Completion signal (soft)
- When fully done, final line ONLY: 本轮结束
