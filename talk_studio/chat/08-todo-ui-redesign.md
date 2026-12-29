# Cursor 落地任务书 · talk_studio UI 二次设计（P0）

配套 PRD：`PRD_UI_二次设计_v1.md`（先读它 §3–§7 + §9 P0）。
插件目录：`D:\DesktopAgent\extensions\user\talk_studio\ui\`（`index.html` / `styles.css` / `app.js`，无构建链，原生 JS）。

## 硬约束

1. **不改后端**：不动 `actions.py` / `storyboard.py` / `config.json`；只改 `ui/` 三个文件（必要时可加 `ui/` 下新文件，但不引入 npm/打包）。
2. **不动现有 action 调用名与参数**：`call("shot_status", {id})`、`call("get_project", {id})` 等保持原样；不删任何现有按钮的 `id`（后端/测试可能依赖 `sb-step-1`、`sb-shot-list`、`status-sb-video` 等 240 个 id 里已有的）。
3. `node --check ui/app.js` 必须通过；`index.html` 不得有内联 `<script>` 之外的 CSP 违规（沿用现有 CSP：无外链资源、无 eval）。
4. 文案简体中文；不删功能（TTS 已下线，不要复活）。

## 任务 1（最高优先）：消除「生成中整页刷新」

**问题**：`app.js` 的 `startSbPolling()` 每 4s 调一次 `await openProject(state.project.id)`，`openProject` → `renderProject()` 全量 `innerHTML` 重建 → 滚动位置、视频播放、输入焦点全部丢失。

**改法**：
1. 新增 `updateShotsInPlace(statusData)`：按 `data-shot-idx` / `data-seg-no` 找到 DOM 节点，只更新 `dataset.state`、徽章文本、进度条 `style.width`、`<img>/<video>` 的 src（仅首次出现时）；**不重建子树**。
2. 渲染时给每张镜头卡加 `data-shot-idx="${idx}"`，每段卡加 `data-seg-no="${seg_no}"`，段卡内加进度条节点 `<div class="seg-progress"><i style="width:..%"></i></div>`。
3. `startSbPolling()` 重写：去掉 `openProject` 调用，改为 `shot_status` → `updateShotsInPlace`；全部 done 时只更新成片区（`renderSbFinal()`）并 `toast("全部镜头已生成")`，**不整页重渲染**。
4. 轮询节奏：首次 1500ms，之后 2000 → 3000 → 5000 → 8000（上限 10000）；状态有变化时重置回 2000。
5. 可见性：`document.hidden` 时跳过 tick；`document.addEventListener("visibilitychange", ...)` 回到前台立即 tick 一次。
6. 连续 3 次失败：暂停轮询，在 `status-sb-video` 写「网络波动，已暂停刷新 · 点击重试」，并让该状态文本可点击恢复。
7. `stopSbPolling()` 清理新定时器；`openProject` 里原有 `startSbPolling()` 触发逻辑保留。

**验收**：生成 30s 视频期间用 DevTools 观察：滚动位置不变、输入框焦点不丢、正在播放的 `<video>` 不重置；镜头卡只变化 class / 文本；网络请求只有 `shot_status`。

## 任务 2：三栏布局 + 4 阶段 Stepper

1. `index.html` 的 `#editor-view` 内改成：
   ```html
   <div class="ws">
     <nav class="ws-rail" id="ws-rail">…4 个阶段 + 演员卡…</nav>
     <div class="ws-main" id="ws-main">…现有 sb-step-1 / sb-step-2 / sb-step-cast / sb-step-3 / sb-step-5 / sb-step-6 面板…</div>
     <aside class="ws-side" id="ws-side">…生成中心（余额 / 段进度 / 历史）…</aside>
   </div>
   ```
2. Rail 4 项：`① 素材` `② 脚本` `③ 生成` `④ 成片`，带 `data-stage="1..4"`；每项右侧一个完成度 dot（✓ 完成 / 数字 当前 / 灰 未到）。
3. **切阶段不重载**：每次只显示当前阶段的 `sb-step-*` 面板（其余 `hidden`）；把「角色·参考音频·BGM」(`sb-step-cast`) 收进 Rail 底部「演员」按钮，点开以抽屉/弹层显示（不改其内 DOM id）。
4. 阶段判定函数 `computeStage(project)`：
   - S1 完成：至少 1 张素材有 `analysis_json`；
   - S2 完成：`script_json` 非空；
   - S3 完成：所有段 `done`（`shots.every(s=>s.state==='done')`）；
   - S4 完成：`edit_file` 非空。
   当前阶段 = 第一个未完成的阶段。
5. 当前阶段面板底部追加一个「下一步」条：主按钮显示下一阶段动作名（如「分析素材」「生成脚本」「开始生成」「拼接成片」），条件不满足时 `disabled` + tooltip 说明缺什么。

## 任务 3：主按钮唯一化 + 状态徽章

1. 同屏只允许一个 `.btn--primary`：在阶段切换时用 JS 给当前阶段主按钮加 `is-primary`/`btn--primary`，其余降级为 `btn`（描边）。
2. 新增统一状态组件类：`.state-badge[data-state="pending|queued|running|done|failed"]`，替换现有 `.badge` 里散落的 `SB_STATE_LABEL` 文本渲染（文本保留）。
3. running 徽章加脉冲动画（CSS `@keyframes`），done 绿点，failed 红点并可点重试。

## 任务 4：卡片自适应 + 响应式断点

1. `styles.css` 增加断点（≥1360 / 1100–1359 / 768–1099 / <768，见 PRD §4.1），`--card-min` 变量随之变化。
2. 所有 `repeat(auto-fill, minmax(...))` 改成 `repeat(auto-fill, minmax(min(100%, var(--card-min)), 1fr))`。
3. 素材卡：`aspect-ratio: 3/4; img{width:100%;height:100%;object-fit:cover}`；标题两行截断 `-webkit-line-clamp:2`。
4. 镜头卡：左缩略图固定 `64×114`（9:16），右侧文本 `min-width:0`。
5. 删掉 `.ico` 的 emoji 图标（🎬🎵），换 inline SVG 或纯色块 + 首字。
6. 1440/1280/1024/768/480 五档验证：无横向滚动条、卡片不挤。

## 任务 5：生成中的进度可见（P0 内）

1. 右栏 `#ws-side` 生成中心：余额（读 `state.settings` 或 `check_env` 结果，若前端拿不到就先留占位）、当前段进度条 + 「8/13 镜 · 已用 02:14 · 预计还需 ~2 分钟」。
2. 顶部导航加任务徽标：`任务 ●N`（N = 运行中的段数），点击滚动/展开右栏。
3. ETA 公式：首镜未完成 → 「预计 5–10 分钟」；之后 `剩余镜数 / (已完成镜数 / 已用秒)`。

## 任务 6：提交前确认弹窗（如时间允许）

`gen_shot_video` 提交前弹一个 confirm 面板：`480p · 30s · 1 段 · 13 镜 · 预计 ¥11.4 · 约 5–10 分钟 · 余额 ¥xx`，确认后才提交（可复用现有 `sb-quote` 的报价数据）。

## 交付自检

- [ ] `node --check ui/app.js` 通过
- [ ] 打开项目 62（潮汕牛肉火锅）走一遍：切阶段、点生成、观察 4 分钟生成期页面不闪
- [ ] 1440 / 1280 / 1024 / 768 / 480 五档截图无破版
- [ ] 现有 240 个元素 id 一个不少
