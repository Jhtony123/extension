# 03-prd · 实拍分镜工作台 UI（v0.28.0）

> 角色：Desktop 主脑 = 产品经理；cursor = 开发。本文件是 PRD + 施工图，逐条照做。
> 本轮**只改前端**：`ui/index.html`、`ui/app.js`、`ui/styles.css`（极少量）+ `config.json`（只改 version）+ `README.md`（changelog）。
> **不改任何 .py 后端**（分镜 10 个工具后端都齐了，见 §7 契约）。不改 54 个 `mcp_tools` 的名字 / 参数。

## 1. 为什么要做

后端「实拍分镜」链路（`analyze_materials → gen_script → update_script → gen_script_tts → estimate_cost → gen_shot_video → shot_status → assemble_storyboard → qa_report`）v0.23–v0.27 已全部上线，**但 UI 里看不出来**：

- 新建项目只能建「口播」项目（`create_project` 的 `mode` 没在 UI 里）；
- 打开一个 `mode="storyboard"` 的项目，看到的还是口播六步：获取文案 / 文案改写 / 标题话题 / 配音 / 数字人视频 / 成片剪辑 —— 跟这个项目毫无关系；
- 用户找不到「导入实拍图」「素材分析」「分镜脚本（剧本创作）」「按镜配音」「逐镜生成」「拼接成片」这些入口。

用户原话：「目前整个逻辑还是按数字人方案来设计的，目前好像没有对应的图片导入，素材分析，剧本创作等可见的模块。」

## 2. 目标（本版范围）

1. **项目分类型**：新建项目时可选「口播 · 数字人」或「实拍分镜」；项目卡片 / 编辑器显示类型。
2. **分镜工作台**：`mode === "storyboard"` 的项目打开后，口播六步全部隐藏，换成**分镜六步**（全部要「看得见、点得到」）：
   - ① 导入素材（实拍照片，多选上传 → 缩略图网格）
   - ② 素材分析（AI 分析 → 素材卡：一句话看点 / 建议角色 / 描述 / 画面文字 / 质量）
   - ③ 分镜脚本（剧本创作：目标时长 + 补充要求 → 生成 → 镜头卡片 → 单镜编辑）
   - ④ 按镜配音（一键全部 / 单镜重配 → 试听 + 时长对比告警）
   - ⑤ 逐镜生成（算费用 → 预览提示词 → 提交生成(要二次确认) → 轮询 → 每镜视频预览 / 失败重做）
   - ⑥ 拼接成片（片头/收尾大字可选 → 拼接 → 成片预览 → 质检）
3. 分镜模式下「成片版本」`#step-outputs` 保留可见（分镜成片会登记在那里）。
4. 口播模式**一切照旧**，不许回归。

## 3. 术语 / 枚举（中文映射，JS 里定义常量）

```js
const SB_STATE_LABEL = { pending: "待生成", queued: "排队中", running: "生成中", done: "已完成", failed: "已失败" };
const SB_ROLE_LABEL  = { first_frame: "开场/场景", ref: "参考主体", empty_shot: "空镜", detail: "细节", proof: "证据" };
const SB_QUALITY_LABEL = { good: "好", fair: "一般", poor: "差" };
const SB_SPEAKERS = ["画外音旁白", "博主出镜口播", "无人声"];
```

- 媒体 URL：文件都在 downloads 目录 → `/agent/extensions/talk_studio/files/downloads/<文件名>`
  - 通用工具函数：`sbFileUrl(name)` → `name ? \`/agent/extensions/${PLUGIN}/files/downloads/${encodeURIComponent(name)}\` : ""`
  - 需要防缓存的（成片 / 每镜视频）拼 `?t=` + Date.now()（用现成的 `bust(url)`）。
- 素材引用写法 `m:<素材id>`（例 `m:29`），就是 `state.project.shots[i].ref_materials` 数组里的字符串。

## 4. 数据契约（`get_project` 返回的 `state.project` 已含，不要另行发明字段）

- `project.mode`：`"monologue"` | `"storyboard"`
- `project.shots[]`（`shots` 表一行 = 一个镜头）：`idx, t0, t1, dur, scene_no, scene_name, shot_size, camera, action, evidence, light, ref_materials（["m:29"]）, ref_voice, speaker, dialogue, performance, sfx, prompt, state, task_id, audio_file, audio_dur, file_name, video_dur, error, engine`
- `project.materials[]`：`id, kind('image'|'video'|'audio'|'other'), name, file_name, size, role, width, height, duration, url, analysis`
  - `analysis` 为 `null`（未分析）或对象：`caption, description, subjects[], scene, light, text_in_image[], usable_as[], suggested_role, quality`
- `project.script`：`{title, total_sec, aspect, structure?, shots?:[…]}` 或 `null`
- `project.qa_json`：字符串（可 `JSON.parse`，空 = ""）
- `state.settings`：`sb_duration`（默认 "15"）、`happywan_resolution`（"480p"）、`happywan_price_480p` / `_720p` / `_1080p`

## 5. 界面结构（`ui/index.html`）

### 5.1 新建项目面板（`#new-project-panel`）

在「项目名称」`label.field` **之前**插入：

```html
<label class="field" style="margin-top:8px">
  <span>项目类型</span>
  <select id="new-project-mode">
    <option value="monologue">口播 · 数字人（一篇文案 → 改写 → 配音 → 数字人成片）</option>
    <option value="storyboard">实拍分镜（实拍照片 → 素材分析 → 分镜脚本 → 逐镜参考生视频 → 拼接成片）</option>
  </select>
</label>
```

- `btn-create-project` 的 `call("create_project", …)` 里加 `mode: $("new-project-mode").value`。
- 新建成功后把 `new-project-mode` 重置回 `monologue`（和清空其它输入一样）。
- 说明文字 `#new-project-panel` 那句 hint 可顺手补一句「选『实拍分镜』会进入分镜工作台（图片导入 → 素材分析 → 分镜脚本 → 逐镜生成 → 拼成片）」。

### 5.2 项目卡片 / 编辑器顶部

- `renderProjectCards()`：`card__meta` 第一行里加类型前缀：`${p.mode === "storyboard" ? "实拍分镜" : "口播"} · #${p.id} · …`
- `#editor-view` 的 toolbar：在 `#project-select` 的 label 后面加 `<span class="badge" id="project-mode-badge" hidden></span>`。
  - `renderProject()` 里：`const sb = p.mode === "storyboard";` → badge `hidden = false`，文字 `sb ? "实拍分镜" : "口播"`。

### 5.3 分镜工作台六步（`#sb-step-1` … `#sb-step-6`）

**位置**：`<div class="steps">` 里、`#step-1` **之前**，六个 `<section class="panel step" data-sb="1" id="sb-step-N" hidden>` 直接作为 `.steps` 的子元素（**不要**再套一层容器 div —— `.steps` 是 `flex-direction:column`，多套一层会丢间距）。

**切换逻辑**（放 `renderProject()` 开头，函数 `applyProjectMode(p)`）：

```js
const sb = (p.mode === "storyboard");
document.querySelectorAll("[data-sb]").forEach(el => { el.hidden = !sb; });
["step-1","step-2","step-3","step-4","step-5","step-6","step-materials"].forEach(id => { const el = $(id); if (el) el.hidden = sb; });
if ($("btn-run-to-voice")) $("btn-run-to-voice").hidden = sb;
// #step-outputs 两种模式都显示
// #project-mode-badge 见 5.2
```

（口播模式：`[data-sb]` 全 hidden，其它照旧；`#step-outputs`、`#step-materials` 原样。）

### 5.4 ① 导入素材 `#sb-step-1`

```html
<section class="panel step" data-sb="1" id="sb-step-1" hidden>
  <div class="step__head"><span class="step__no">1</span><h2>导入素材</h2><span class="status" id="sb-materials-count"></span></div>
  <p class="hint">实拍照片（门头 / 店内 / 产品 / 人物…），一次可多选（建议 3~12 张）。每张图会被 AI 分析成「素材卡」，分镜脚本拿它们当参考图。</p>
  <div class="row">
    <label class="field field--grow"><span>选择实拍照片（可多选）</span>
      <input id="sb-files" type="file" multiple accept="image/*" />
    </label>
    <button type="button" id="btn-sb-upload" class="btn btn--primary">上传并加入项目</button>
    <span class="status" id="status-sb-upload"></span>
  </div>
  <div id="sb-material-grid" class="mat-grid"></div>
</section>
```

- `renderSbMaterials()`（由 `renderProject()` 在 sb 模式调用）：
  - 取 `state.project.materials.filter(m => m.kind === "image")`
  - `#sb-materials-count`：`共 N 张`
  - `#sb-material-grid`：每张一个 `.mat-item`：
    - `<img src=m.url>` 缩略图；名称；`m:{id}`（必须显示，用户要靠它知道 ref_materials 用哪个）；`已分析` / `未分析` 徽标（`m.analysis` 非空 → 已分析）；`删除` 按钮 `data-sb-mat-del="{id}"`
  - 空：`还没有图片素材，先上传实拍照片`
- 上传：`#btn-sb-upload` click（`withBusy("btn-sb-upload", …)`）：
  - 逐个文件 `uploadPluginFile(file, 2560)` → `call("add_material", { id, file: up.filename, kind: "image", name: file.name })`，进度写 `#status-sb-upload`：`上传素材 i/N：文件名…`
  - 全部完成 → `await openProject(id)` → `setStatus("status-sb-upload", "已加入 N 张照片", "ok")`
- 删除：`#sb-material-grid` 事件委托 `data-sb-mat-del` → `confirm("删除这张素材？已生成的分镜脚本若引用它，需要改参考图")` → `call("delete_material", { id: pid, material_id: Number(del) })` → `openProject(pid)`。

### 5.5 ② 素材分析 `#sb-step-2`

```html
<section class="panel step" data-sb="1" id="sb-step-2" hidden>
  <div class="step__head"><span class="step__no">2</span><h2>素材分析</h2><span class="status" id="sb-analyzed-count"></span></div>
  <p class="hint">AI 逐张看图 → 素材卡（一句话看点 / 建议角色 / 画面描述 / 画面文字 / 质量）。分镜脚本只会引用有素材卡的图。</p>
  <div class="row">
    <button type="button" id="btn-sb-analyze" class="btn btn--primary">AI 分析素材</button>
    <button type="button" id="btn-sb-analyze-all" class="btn">重新分析全部</button>
    <span class="status" id="status-sb-analyze"></span>
  </div>
  <div id="sb-card-list" class="sb-cards"></div>
</section>
```

- `#btn-sb-analyze` → `call("analyze_materials", { id: pid })`（只分析未分析的，已有缓存跳过）；`#btn-sb-analyze-all` → `call("analyze_materials", { id: pid, force: 1 })`。
  - 用 `withBusy`；调用前 `setStatus("status-sb-analyze", "AI 正在逐张分析素材…（每张约 4~10 秒）", "warn")`；完成后 `setStatus(..., out.summary, "ok")` + `toast(out.summary, "ok")` → `await openProject(pid)`。
  - 返回 `data:{analyzed, cached, failed, errors[], cards[]}`（只用来做状态提示，渲染以 `openProject` 后的 `materials[].analysis` 为准）。
- `renderSbCards()`：`#sb-card-list` 每张**有 `analysis` 的**图片素材一张卡（`article.card.sb-card`，没有现成样式就写内联 style / 加少量 CSS）：
  - 头部：缩略图（小，可 `height:56px`）+ `m:{id}` + 名称 + 角色徽章（`SB_ROLE_LABEL[analysis.suggested_role]`，没有就显示「未定」）+ 质量（`SB_QUALITY_LABEL[analysis.quality]`）
  - `caption`（加粗，占一行）
  - `description`
  - 有 `text_in_image` → `画面文字：…、…`；有 `subjects` → `主体：…`；`scene` / `light` → `场景：… · 光线：…`
  - `usable_as` → 「可用作：开场/场景 · 细节」（用中文映射）
  - `#sb-analyzed-count`：`已分析 3/5 张`
  - 没有任何已分析卡片 → `<div class="empty">还没有素材卡：上传照片后点「AI 分析素材」</div>`

### 5.6 ③ 分镜脚本（剧本创作）`#sb-step-3`

```html
<section class="panel step" data-sb="1" id="sb-step-3" hidden>
  <div class="step__head"><span class="step__no">3</span><h2>分镜脚本</h2><span class="status" id="sb-script-meta"></span></div>
  <p class="hint">AI 看素材卡写逐秒分镜脚本：景别 / 运镜 / 画面动作 / 信息任务 / 光线 / 台词 / 参考图。生成会覆盖旧脚本（旧配音 / 旧视频作废）。</p>
  <div class="row">
    <label class="field field--narrow"><span>目标时长（秒）</span><input id="sb-duration" type="number" min="3" max="120" step="1" value="15" /></label>
    <label class="field field--grow"><span>补充要求（可选）</span><input id="sb-script-extra" type="text" placeholder="例如：节奏更快 / 多拍产品特写 / 开场用门头" /></label>
    <button type="button" id="btn-sb-gen-script" class="btn btn--primary">生成分镜脚本</button>
    <span class="status" id="status-sb-script"></span>
  </div>
  <div id="sb-shot-list" class="sb-shots"></div>
</section>
```

- 默认时长：`renderProject` 里若 `$("sb-duration")` 为空（或从未填）→ 填 `state.settings.sb_duration || 15`。
- `#btn-sb-gen-script` → `withBusy` → `setStatus("status-sb-script", "AI 正在写分镜脚本…", "warn")` → `call("gen_script", { id: pid, duration: Number($("sb-duration").value) || 15, extra: $("sb-script-extra").value.trim() })` → 成功：`toast(out.summary,"ok")`、`setStatus("status-sb-script", out.summary, "ok")` → `await openProject(pid)`（失败：`setStatus(..., err.message, "bad")` toast 由 withBusy 已弹）。
  - 失败时也 `await openProject(pid)` 可选，不必。
- `renderSbShots()` → `#sb-shot-list`：
  - `#sb-script-meta`：`state.project.script ? \`${script.total_sec}s · ${shots.length} 镜\` : ""`
  - 没有 shots：`<div class="empty">还没有分镜脚本：先在 ② 分析素材，再点上面的「生成分镜脚本」</div>`
  - 每个镜头 `article.sb-shot`（`data-idx="{idx}"`）：
    - 头行：`镜头 {idx}` · `{t0}–{t1}s（{dur}s）` · 景别 `{shot_size}` · `{camera}` · 状态徽章（`SB_STATE_LABEL[state]`）
    - 画面：`action`；`信息任务：[B01] evidence` 类似（`evidence` 原样）；`光线：light`
    - 台词：`<b>{speaker}</b>：「{dialogue}」`（无人声时显示「（无台词）」）；`performance`；`sfx`
    - 参考图：`ref_materials.join(" ")`（如 `m:29 m:30`）
    - 按钮：`<button class="btn btn--sm" data-sb-edit="{idx}">编辑</button>`
    - **行内编辑区**（`<div class="sb-shot__edit" hidden>`，每个镜头一份）：
      - `textarea data-f="dialogue"` 台词（rows=2）
      - `textarea data-f="action"` 画面/动作（rows=2）
      - `input data-f="shot_size"` 景别；`input data-f="camera"` 运镜；`input data-f="dur"` 时长（number，step 0.5）
      - `select data-f="speaker"`（`SB_SPEAKERS`）
      - `input data-f="ref_materials"`（值 = `ref_materials.join(", ")`）
      - `button data-sb-save="{idx}"` 保存 / `button data-sb-cancel="{idx}"` 取消
  - 交互：`#sb-shot-list` 事件委托：
    - `data-sb-edit` → 切换该 `article.sb-shot` 的 `.sb-shot__edit` hidden（显示/隐藏）
    - `data-sb-cancel` → 隐藏
    - `data-sb-save` → 读取该编辑区各 `[data-f]` 的值，跟 `state.project.shots` 里该 idx 的原值比对 → 只把**变了的**字段放进 `patch`（`dur` 转 Number；`ref_materials` 传原字符串 `"m:29, m:30"` 即可，后端会解析；`dialogue` 为空的镜后端会自动把 speaker 改 无人声，不用管）→ 有变更：`call("update_script", { id: pid, shot_idx: idx, patch })` → `toast(out.summary, "ok")` → `await openProject(pid)`；无变更：`toast("没有改动")`。
    - 若 `call` 抛错：`toast(err.message, "bad")`（保留编辑区不收起）。
  - 编辑提示（hint 里加一句）：改 `dur` 会顺延后面镜头的时间轴；改台词会让该镜配音作废；任何改动该镜视频都要重生成。

### 5.7 ④ 按镜配音 `#sb-step-4`

```html
<section class="panel step" data-sb="1" id="sb-step-4" hidden>
  <div class="step__head"><span class="step__no">4</span><h2>按镜配音</h2><span class="status" id="sb-tts-meta"></span></div>
  <p class="hint">每镜一条独立配音（用「素材库 → 我的音色」的默认音色 / 该项目上次音色）。有台词的镜头都要配完才能逐镜生成。</p>
  <div class="row">
    <button type="button" id="btn-sb-tts-all" class="btn btn--primary">全部按镜配音</button>
    <label class="field field--narrow"><span>配音后按实际时长重排时间轴</span>
      <input id="sb-tts-retime" type="checkbox" /></label>
    <span class="status" id="status-sb-tts"></span>
  </div>
  <div id="sb-tts-list" class="sb-tts"></div>
</section>
```

- `renderSbTts()` → `#sb-tts-list`，每镜一行（简单 div，可加 class `sb-tts__row`）：
  - `镜头 {idx}` · speaker · 台词前 20 字（`无人声` 就写「（无台词，不用配）」）
  - 配音状态：`audio_file` 有 → `已配 {audio_dur}s` + `<audio controls preload="none" src="{sbFileUrl(audio_file)}"></audio>`；没有 → `未配音`
  - 按钮：`<button class="btn btn--sm" data-sb-tts="{idx}">配音</button>`（有 audio_file 时按钮文字改「重配」，并传 `force: 1`）
  - `#sb-tts-meta`：`已配 N / M 镜`
- `#btn-sb-tts-all` → `withBusy` → `call("gen_script_tts", { id: pid, retime: $("sb-tts-retime").checked ? 1 : 0 })` → 成功：`setStatus("status-sb-tts", out.summary, "ok")`、`toast`；若 `out.data.warnings` 有内容 → 把前 2 条 `message` 拼进 `#status-sb-tts`（`"；" + w[0].message`）→ `openProject(pid)`。
- `data-sb-tts` 单镜：`call("gen_script_tts", { id: pid, shot_idx: idx, force: 1 })`（单镜重配一律 force=1）→ 同上 → `openProject(pid)`。
- 失败（如没有音色）：`setStatus("status-sb-tts", err.message, "bad")`。

### 5.8 ⑤ 逐镜生成 `#sb-step-5`

```html
<section class="panel step" data-sb="1" id="sb-step-5" hidden>
  <div class="step__head"><span class="step__no">5</span><h2>逐镜生成</h2><span class="status" id="sb-video-meta"></span></div>
  <p class="hint">每镜 = 参考图 1~2 张 + 该镜配音 + HappyWan 参考生视频（单镜 ≤30 秒）。提交前先算钱、可先看提示词；点「提交生成」会弹确认框。</p>
  <div class="row">
    <label class="field field--narrow"><span>分辨率</span>
      <select id="sb-resolution">
        <option value="480p">480p（≈0.38 元/秒）</option>
        <option value="720p">720p（≈0.75 元/秒）</option>
        <option value="1080p">1080p（≈1.5 元/秒）</option>
      </select>
    </label>
    <button type="button" id="btn-sb-quote" class="btn">算一下费用</button>
    <button type="button" id="btn-sb-preview" class="btn">预览提示词</button>
    <button type="button" id="btn-sb-generate" class="btn btn--primary">提交生成</button>
    <button type="button" id="btn-sb-refresh" class="btn">刷新进度</button>
    <span class="status" id="status-sb-video"></span>
  </div>
  <div id="sb-quote" class="status" style="margin-top:6px"></div>
  <div id="sb-prompt-box" class="sb-prompts"></div>
  <div id="sb-video-list" class="sb-videos"></div>
</section>
```

- 分辨率默认：`state.settings.happywan_resolution || "480p"`（openProject / renderProject 时设一次，若用户改过别覆盖 —— 简单做法：只在 `$("sb-resolution").dataset.init !== "1"` 时设并打标记）。
- `#btn-sb-quote` → `call("estimate_cost", { id: pid, resolution: res })` → `#sb-quote` 文本：`待生成 {n 镜} ≈ ¥{pending_cost} · 全部 {len(shots)} 镜 ≈ ¥{total_cost}（HappyWan {res}，{price_per_sec} 元/秒）`（`pending_cost` / `total_cost` / `price_per_sec` / `resolution` 来自 `data`；`n = shots.filter(s=>s.state!=='done').length`；拿 `data.shots` 里 `state!=='done'` 的条数）。
- `#btn-sb-preview` → `call("gen_shot_video", { id: pid, dry_run: 1, resolution: res })` → `data.prompts[]`（`shot_idx, dur, prompt_source, prompt`）→ `#sb-prompt-box` 每镜一个 `<details><summary>镜头 {shot_idx} · {dur}s · {prompt_source}</summary><pre style="white-space:pre-wrap">{prompt}</pre></details>`。`setStatus("status-sb-video", "已生成 N 镜提示词（预览，未提交）", "ok")`。
- `#btn-sb-generate` → `withBusy`：
  1. 先 `call("estimate_cost", { id: pid, resolution: res })` 拿 `pending_cost` 和未生成镜数 `n`；
  2. `if (!n) { toast("没有待生成的镜头（都已生成）；要重做请用每镜的「重做」按钮", "warn"); return; }`
  3. `if (!confirm(\`将提交 ${n} 镜 HappyWan 逐镜生成（${res}），预计约 ¥${pending_cost}。\n确认提交？\`)) return;`
  4. `call("gen_shot_video", { id: pid, confirm: 1, resolution: res })` → `setStatus("status-sb-video", out.summary, "ok")` → `toast` → `openProject(pid)` → `startSbPolling()`。
- `#btn-sb-refresh` → `call("shot_status", { id: pid })` → 用 `out.summary` 写 `#status-sb-video`；`out.data.all_done` → `openProject(pid)`；否则 `renderSbVideo()` 用返回的 `shots` 刷新（或直接 `openProject`）。简单起见：调完 `await openProject(pid)`。
- `renderSbVideo()` → `#sb-video-list`：每镜一行/卡（`div.sb-video`，`data-idx`）：
  - 头：`镜头 {idx}` · `{dur}s` · 状态徽章 `SB_STATE_LABEL[state]`
  - `state === "done"` 且 `file_name` → `<video controls preload="metadata" playsinline src="{bust(sbFileUrl(file_name))}" style="max-width:180px"></video>`；`video_dur` → `（成片 {video_dur}s）`
  - `failed` → 红字 `error`；`queued/running` → `生成中…`；`pending` → `还没生成`
  - 按钮：`data-sb-regen="{idx}"`（state 为 done/failed 都显示，文字 done →「重做」 failed →「重做这一镜」）→ 点击：`confirm(\`重做镜头 ${idx}？将按 ${res} 再提交 1 镜。\`)` → `call("gen_shot_video", { id: pid, shot_idx: idx, confirm: 1, force: 1, resolution: res })` → `toast(out.summary)` → `openProject(pid)` → `startSbPolling()`。
  - `#sb-video-meta`：`done {d} / {n} 镜`
- **轮询**：`state.sbTimer`：
  ```js
  function stopSbPolling(){ if (state.sbTimer) { clearInterval(state.sbTimer); state.sbTimer = null; } }
  function startSbPolling(){
    stopSbPolling();
    let busy = false;
    state.sbTimer = setInterval(async () => {
      if (busy) return; busy = true;
      try {
        const out = await call("shot_status", { id: state.project && state.project.id });
        const d = out.data || {};
        setStatus("status-sb-video", out.summary || "", "warn");
        if (d.all_done) { stopSbPolling(); await openProject(state.project.id); toast("全部镜头已生成", "ok"); return; }
        const pend = Object.entries(d.counts || {}).some(([k]) => k === "queued" || k === "running");
        if (!pend) stopSbPolling();
        await openProject(state.project.id);   // 刷新每镜状态/视频
      } catch { /* 轮询失败忽略 */ }
      finally { busy = false; }
    }, 4000);
  }
  ```
  - `openProject()` 开头调用 `stopSbPolling()`（与 `stopVideoPolling()` 并列）。
  - `openProject` 末尾：如果 `state.project.mode === "storyboard"` 且 shots 里有 `queued/running` → `startSbPolling()`。

### 5.9 ⑥ 拼接成片 + 质检 `#sb-step-6`

```html
<section class="panel step" data-sb="1" id="sb-step-6" hidden>
  <div class="step__head"><span class="step__no">6</span><h2>拼接成片</h2><span class="status" id="sb-assemble-meta"></span></div>
  <p class="hint">按镜头顺序拼接（每镜裁到脚本时长）+ 逐镜字幕（烧进画面，字号按画幅自动缩放）。全部镜头 done 后才能拼。</p>
  <div class="row">
    <label class="field field--narrow"><span>片头标题（可选）</span><input id="sb-title-text" type="text" placeholder="例如：假日小院" /></label>
    <label class="field field--narrow"><span>收尾大字（可选）</span><input id="sb-ending-text" type="text" placeholder="例如：下次见" /></label>
    <button type="button" id="btn-sb-assemble" class="btn btn--primary">拼接成片</button>
    <button type="button" id="btn-sb-qa" class="btn">质检</button>
    <span class="status" id="status-sb-assemble"></span>
  </div>
  <div id="sb-final" class="sb-final"></div>
  <div id="sb-qa-result" class="status"></div>
</section>
```

- `#btn-sb-assemble` → `withBusy` → `call("assemble_storyboard", { id: pid, title_text: …, ending_text: … })` → `setStatus("status-sb-assemble", out.summary, "ok")` → `openProject(pid)`（成片会出现在 `#step-outputs` 的成片版本里，也会在 `#sb-final` 预览）。
- `renderSbFinal()` → `#sb-final`：若 `state.project.edit_file` → `<video controls src="{bust(sbFileUrl(p.edit_file))}" style="max-width:260px"></video>`，标题 `成片：{final_label || "分镜成片"}`；没有 → `还没有分镜成片`。
- `#btn-sb-qa` → `call("qa_report", { id: pid })` → `data.report`：`{output, duration, loudness_lufs, long_gap_count, subtitle_cer, contact_sheet, …}` → `#sb-qa-result` 文本：`时长 {duration}s · 响度 {loudness_lufs} LUFS · 长停顿 {long_gap_count} 处 · 字幕回读 CER {subtitle_cer}`；`contact_sheet` 有 → 显示 `<img src="{sbFileUrl(contact_sheet)}" style="max-width:100%">`（`contact_sheet` 是 downloads 下的文件名 `qa_p{id}.jpg`）。
  - `qa_report` 可能跑 1~2 分钟（whisper 首次加载），调用前 `setStatus("status-sb-assemble", "质检中…（可能要 1~2 分钟）", "warn")`，用 `withBusy("btn-sb-qa", …)`。
- 若 `state.project.qa_json` 可解析 → 打开项目时也可回填 `#sb-qa-result`（可选）。

### 5.10 `renderProject()` 的挂载点

`renderProject()` 里（现有 `updateStats(p);` 附近）加：

```js
applyProjectMode(p);
if (p.mode === "storyboard") { renderSbMaterials(); renderSbCards(); renderSbShots(); renderSbTts(); renderSbVideo(); renderSbFinal(); }
```

（`renderSbCards` 在 B 轮之前先 `typeof renderSbCards === "function"` 保护即可；按轮次逐步加，不要一次写全也在本轮范围外。）

### 5.11 `openProject()` 的挂载点

- 开头：`stopSbPolling();`（与 `stopVideoPolling();` 并列）
- 末尾：`if (state.project.mode === "storyboard" && (state.project.shots || []).some(s => s.state === "queued" || s.state === "running")) startSbPolling();`

## 6. 样式（`ui/styles.css`，自查少写）

只加少量：

```css
.sb-shots { display: flex; flex-direction: column; gap: 8px; margin-top: 10px; }
.sb-shot { background: var(--s2); border: 1px solid var(--line); border-radius: var(--radius-md); padding: 10px 12px; }
.sb-shot__head { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.sb-shot__edit { margin-top: 8px; display: flex; flex-direction: column; gap: 6px; }
.sb-cards { display: grid; grid-template-columns: repeat(auto-fill, minmax(240px, 1fr)); gap: 10px; margin-top: 10px; }
.sb-card { background: var(--s2); border: 1px solid var(--line); border-radius: var(--radius-md); padding: 10px; }
.sb-tts__row, .sb-video { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; padding: 8px 10px; border: 1px solid var(--line); border-radius: var(--radius-md); margin-top: 6px; }
.sb-prompts details { margin-top: 6px; }
.sb-prompts pre { white-space: pre-wrap; font-size: 11px; background: var(--s2); padding: 8px; border-radius: 6px; }
```

（已有 `.badge` `.card` `.empty` `.mat-grid` 等可直接用。）

## 7. 工具后端契约（已经实现，直接 `call("xxx", {...})`，不要改后端）

| 工具 | 调参 | 返回 data 关键字段 |
|---|---|---|
| `add_material` | `{id, file, kind:"image", name}` | — |
| `delete_material` | `{id, material_id}` | — |
| `analyze_materials` | `{id, force?:1, material_ids?}` | `analyzed, cached, failed, cards[]` |
| `gen_script` | `{id, duration:Number, extra?:string}` | `script, shots[], warnings[], attempts` |
| `update_script` | `{id, shot_idx:Number, patch:{…}}` | `shot` 等 |
| `gen_script_tts` | `{id, shot_idx?:Number, retime?:0|1, force?:1}` | `shots[], warnings[{shot_idx, code:'over'|'under', message}], retimed` |
| `estimate_cost` | `{id, resolution}` | `shots[], total_cost, pending_cost, price_per_sec, resolution` |
| `gen_shot_video` | `{id, resolution, dry_run?:1}` / `{id, resolution, confirm:1}` / `{id, shot_idx, confirm:1, force:1, resolution}` | `prompts[{shot_idx,dur,prompt_source,prompt}]`（dry_run） / `submitted[], failed[], cost_est` |
| `shot_status` | `{id}` | `shots[], counts, all_done` |
| `assemble_storyboard` | `{id, title_text?, ending_text?}` | `file_name, plan, project` |
| `qa_report` | `{id}` | `report{…}` |

## 8. 禁止 / 边界

- 不改任何 `.py`；不改 `config.json` 的 `mcp_tools`（只改 version → `0.28.0`，在最后一轮改）。
- 不要调用真实付费接口（RunningHub / 百炼 / DeepSeek）；写码期间不用跑任何 action 调用。
- 不改口播六步的任何行为；`#step-1..6` 的自有 DOM / 逻辑一律保留。
- 不引入 npm / 构建工具 / 新依赖。前端仍是原生 JS（无框架）。
- 不重排全文件：只做局部插入 / 追加，diff 集中在新增代码块。
- 每个新函数命名以 `sb` 开头（`renderSbMaterials` / `renderSbCards` / `renderSbShots` / `renderSbTts` / `renderSbVideo` / `renderSbFinal` / `applyProjectMode` / `sbFileUrl` / `startSbPolling` / `stopSbPolling`），常量 `SB_STATE_LABEL` 等。
- `app.js` 里已有 `escapeHtml` / `escapeAttr` —— 所有用户/AI 文本要转义后再拼 `innerHTML`。

## 9. 验收（Desktop 会逐条查）

1. `node --check ui/app.js` 通过；`node --check` 对 `ui/app.js` 修改后必须仍是合法语法。
2. `index.html` 中所有 `id` 唯一；`app.js` 里 `$("…")` 引用的 id 都能在 `index.html` 或动态模板里找到（新增的 id 按 §5 原样拼写）。
3. 口播模式回归：`mode="monologue"` 项目 → `[data-sb]` 全 hidden、`#step-1..6` 可见、`#btn-run-to-voice` 可见。
4. 分镜模式：`mode="storyboard"` → 6 个 `[data-sb]` 可见、`#step-1..6` / `#step-materials` hidden、`#btn-run-to-voice` hidden、`#step-outputs` 可见。
5. 新建项目：`create_project` 收到 `mode`；选 storyboard 建出来的项目 `mode=storyboard`。
6. 不产生任何新的网络请求失败（写码期不跑）。
