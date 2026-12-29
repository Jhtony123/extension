const PLUGIN = "talk_studio";
const PAGES = [
  { id: "workbench", hash: "#/workbench", default: true },
  { id: "assets", hash: "#/assets" },
  { id: "tasks", hash: "#/tasks" },
  { id: "settings", hash: "#/settings" },
];

const $ = (id) => document.getElementById(id);

const SB_STATE_LABEL = { pending: "待生成", queued: "排队中", running: "生成中", done: "已完成", failed: "已失败" };
const SB_ROLE_LABEL  = { first_frame: "开场/场景", ref: "参考主体", empty_shot: "空镜", detail: "细节", proof: "证据" };
const SB_QUALITY_LABEL = { good: "好", fair: "一般", poor: "差" };
const SB_SPEAKERS = ["画外音旁白", "博主出镜口播", "无人声"];

function sbFileUrl(name) {
  return name ? `/agent/extensions/${PLUGIN}/files/downloads/${encodeURIComponent(name)}` : "";
}

/* 自动剪辑 BGM 下拉：只列项目素材里的音频（value = m:<素材id>），选中项随项目保存 */
function renderBgmOptions() {
  const sel = $("auto-bgm-select");
  if (!sel) return;
  const prev = sel.value;
  const mats = (state.project && state.project.materials) || [];
  const audios = mats.filter((m) => m.kind === "audio");
  sel.innerHTML = '<option value="">不加 BGM</option>';
  for (const m of audios) {
    const opt = document.createElement("option");
    opt.value = "m:" + m.id;
    opt.textContent = (m.name || m.file_name) + "（项目素材）";
    sel.appendChild(opt);
  }
  const saved = state.project && state.project.bgm_material_id ? "m:" + state.project.bgm_material_id : "";
  const want = saved || prev;
  if (want && Array.from(sel.options).some((o) => o.value === want)) sel.value = want;
}

/* 上传 BGM 文件 → 加入项目素材（audio）→ 选为 BGM → 写回项目 bgm_material_id。返回素材 id。 */
async function uploadBgmAndSelect(file) {
  if (!state.project) throw new Error("请先打开一个项目");
  setStatus("status-bgm", `上传 BGM：${file.name}…`, "warn");
  const up = await uploadPluginFile(file, 0);
  const out = await call("add_material", { id: state.project.id, file: up.filename, kind: "audio", name: file.name });
  const mid = out.data && out.data.id;
  if (!mid) throw new Error("BGM 上传后没有拿到素材 id");
  await openProject(state.project.id);
  const sel = $("auto-bgm-select");
  if (sel) sel.value = "m:" + mid;
  // 写回项目：下次打开页面 / 一键出片（没传 bgm 时）都记得这条 BGM
  await call("update_project", { id: state.project.id, bgm_material_id: String(mid) }).catch(() => {});
  if (state.project) state.project.bgm_material_id = String(mid);
  setStatus("status-bgm", `已上传并选为 BGM：${file.name}`, "ok");
  toast("BGM 已加入项目并选为 BGM", "ok");
  return mid;
}

const state = {
  projects: [],
  project: null,
  voices: [],
  avatars: [],
  settings: {},
  videoTimer: null,
  sbTimer: null,
  view: "home",
  env: {},
  sbStage: 1,
  sbPollFails: 0,
  sbPollDelay: 1500,
  sbPollStartedAt: 0,
  sbCastOpen: false,
};

/* ------------------------------------------------------------------ 基础 */

function showPage(id) {
  document.querySelectorAll("section[data-page]").forEach((el) => {
    el.hidden = el.getAttribute("data-page") !== id;
  });
  document.querySelectorAll("[data-nav-page]").forEach((a) => {
    a.classList.toggle("is-active", a.getAttribute("data-nav-page") === id);
  });
  if (id === "assets") { void loadVoices(); void loadAvatars(); }
  if (id === "tasks") void loadTasks();
  if (id === "settings") void loadSettings();
  syncPrimaryButtons();
}

function applyHash() {
  const hit = PAGES.find((p) => p.hash === location.hash);
  const page = hit || PAGES.find((p) => p.default) || PAGES[0];
  if (!hit) history.replaceState(null, "", page.hash);
  showPage(page.id);
}

window.addEventListener("hashchange", applyHash);

async function postJson(path, body) {
  const res = await fetch(path, {
    method: "POST",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body ?? {}),
  });
  const text = await res.text();
  let data;
  try { data = JSON.parse(text); } catch { data = null; }
  if (!res.ok) {
    const detail = (data && (data.detail || data.message)) || text;
    throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
  }
  return data;
}

async function postForm(path, form) {
  const res = await fetch(path, { method: "POST", credentials: "same-origin", body: form });
  const text = await res.text();
  let data;
  try { data = JSON.parse(text); } catch { data = null; }
  if (!res.ok) {
    const detail = (data && (data.detail || data.message)) || text;
    throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
  }
  return data;
}

/* 大图压缩：长边超过 maxSide 时用 canvas 缩到 maxSide 以内（JPEG 0.92） */
function shrinkImage(file, maxSide = 1600) {
  return new Promise((resolve) => {
    if (!file || !/^image\//.test(file.type || "")) { resolve(file); return; }
    const url = URL.createObjectURL(file);
    const img = new Image();
    img.onload = () => {
      URL.revokeObjectURL(url);
      const w = img.naturalWidth, h = img.naturalHeight;
      const s = Math.min(1, maxSide / Math.max(w, h));
      if (s >= 0.999) { resolve(file); return; }
      const cv = document.createElement("canvas");
      cv.width = Math.round(w * s);
      cv.height = Math.round(h * s);
      cv.getContext("2d").drawImage(img, 0, 0, cv.width, cv.height);
      cv.toBlob((blob) => {
        if (!blob) { resolve(file); return; }
        const base = (file.name || "image").replace(/\.[^.]+$/, "");
        resolve(new File([blob], base + ".jpg", { type: "image/jpeg" }));
      }, "image/jpeg", 0.92);
    };
    img.onerror = () => { URL.revokeObjectURL(url); resolve(file); };
    img.src = url;
  });
}

async function uploadPluginFile(file, maxSide = 1600) {
  const shrunk = await shrinkImage(file, maxSide);
  const form = new FormData();
  form.append("file", shrunk);
  return postForm(`/agent/extensions/${PLUGIN}/uploads`, form);
}

async function getJson(path) {
  const res = await fetch(path, { credentials: "same-origin" });
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}

async function call(tool, params = {}) {
  const out = await postJson(`/agent/extensions/${PLUGIN}/mcp-tools/execute`, {
    tool_name: `talk_studio__${tool}`,
    params,
  });
  if (out && out.ok === false) {
    const msg = (out.error && out.error.message) || out.summary || "操作失败";
    throw new Error(msg);
  }
  return out;
}

let toastTimer = null;
function toast(msg, kind) {
  const el = $("toast");
  el.textContent = msg;
  el.className = "toast" + (kind ? ` is-${kind}` : "");
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.hidden = true; }, 3200);
}

function setStatus(id, msg, kind) {
  const el = $(id);
  if (!el) return;
  el.textContent = msg || "";
  el.className = "status" + (kind ? ` is-${kind}` : "");
}

function setDot(id, kind) {
  const el = $(id);
  if (!el) return;
  const k = String(kind || "").replace(/^is-/, "");
  el.className = "dot" + (k ? ` is-${k}` : "");
}

async function withBusy(btnId, fn) {
  const btn = $(btnId);
  if (btn) btn.disabled = true;
  try { await fn(); }
  catch (err) { toast(String(err.message || err), "bad"); }
  finally { if (btn) btn.disabled = false; }
}

/* 覆盖式产物（配音/剪辑成片/自动剪辑…）文件名固定，媒体 URL 加时间戳防止浏览器用旧缓存 */
function bust(url) {
  if (!url) return url;
  return url + (url.includes("?") ? "&" : "?") + "t=" + Date.now();
}

/* ------------------------------------------------------------------ 环境状态 */

async function refreshEnv() {
  try {
    const out = await call("check_env");
    const d = out.data || {};
    state.env = d;
    if ($("ws-side-balance")) {
      $("ws-side-balance").textContent = d.rh_ok ? `余额 ¥${d.rh_balance}` : "余额 —";
    }
    if ($("env-vision")) {
      $("env-vision").className = "pill " + (d.vision_key ? "is-ok" : "is-bad");
      $("env-vision").title = d.vision_key ? "百炼 Vision Key 已配置（看素材图用）" : "缺少百炼 Vision Key（看素材图用）";
    }
    $("env-llm").className = "pill " + (d.deepseek_key ? "is-ok" : "is-bad");
    $("env-rh").className = "pill " + (d.rh_ok ? "is-ok" : "is-bad");
    $("env-rh").title = d.rh_ok ? `RunningHub 可用，余额 ${d.rh_balance} 元` : ("RunningHub 不可用：" + (d.rh_message || ""));
  } catch {
    /* 忽略 */
  }
}

/* ------------------------------------------------------------------ 项目 */

function showWorkbenchView(view) {
  state.view = view;
  const home = $("home-view");
  const ed = $("editor-view");
  if (home) home.hidden = view !== "home";
  if (ed) ed.hidden = view !== "editor";
  syncPrimaryButtons();
}

function renderProjectCards() {
  const box = $("project-cards");
  if (!box) return;
  box.innerHTML = "";
  $("projects-empty").hidden = state.projects.length > 0;
  $("status-projects").textContent = state.projects.length ? `共 ${state.projects.length} 个项目` : "";
  for (const p of state.projects) {
    const card = document.createElement("article");
    card.className = "proj-card";
    card.setAttribute("data-open", String(p.id));
    const media = p.final_url
      ? `<video src="${escapeAttr(bust(p.final_url))}" controls preload="metadata" playsinline></video>`
      : `<div class="ph">${p.video_file ? "成片已生成，点开查看" : "还没有成片"}</div>`;
    const badge = p.final_url ? `<span class="badge">${escapeHtml(p.final_label || "最终成品")}</span>` : "";
    card.innerHTML = `
      <div class="proj-card__media">${media}</div>
      <div class="proj-card__body">
        <div class="proj-card__title"><span>${escapeHtml(p.title || "未命名")}</span>${badge}</div>
        <div class="card__meta">${p.mode === "storyboard" ? "实拍分镜" : "口播"} · #${p.id} · 文案 ${p.copy_chars || 0} 字 · 素材 ${p.materials_count || 0} · 成片 ${p.outputs_count || 0}</div>
        <div class="card__meta">更新于 ${escapeHtml(p.updated_at || "")}</div>
        <div class="proj-card__actions">
          <button type="button" class="btn btn--sm" data-open="${p.id}">进入编辑</button>
          <button type="button" class="btn btn--sm btn--ghost" data-del="${p.id}">删除</button>
        </div>
      </div>`;
    box.appendChild(card);
  }
}

async function loadProjects(selectId) {
  const out = await call("list_projects", { limit: 100 });
  state.projects = (out.data && out.data.items) || [];
  const sel = $("project-select");
  sel.innerHTML = "";
  if (!state.projects.length) {
    const opt = document.createElement("option");
    opt.value = "";
    opt.textContent = "（还没有项目）";
    sel.appendChild(opt);
    renderProjectCards();
    state.project = null;
    showWorkbenchView("home");
    return;
  }
  for (const p of state.projects) {
    const opt = document.createElement("option");
    opt.value = String(p.id);
    opt.textContent = `#${p.id} ${p.title || "未命名"}`;
    sel.appendChild(opt);
  }
  renderProjectCards();
  if (!selectId) {
    showWorkbenchView("home");
    return;
  }
  const want = String(selectId);
  const exists = state.projects.some((p) => String(p.id) === want);
  const pick = exists ? want : String(state.projects[0].id);
  sel.value = pick;
  await openProject(Number(pick));
}

async function openProject(id) {
  stopVideoPolling();
  stopSbPolling();
  const out = await call("get_project", { id });
  state.project = out.data.project;
  if (state.project && state.project.mode === "storyboard") {
    try { await loadVoices(); } catch { /* 音色列表拿不到不影响渲染 */ }
  }
  showWorkbenchView("editor");
  if (state.project && state.project.mode === "storyboard") {
    state.sbStage = computeStage(state.project);
    state.sbCastOpen = false;
  }
  renderProject();
  renderMaterials(state.project.materials || []);
  renderBgmOptions();
  if ($("out-export-dir") && !$("out-export-dir").value.trim() && state.settings && state.settings.export_dir) {
    $("out-export-dir").value = state.settings.export_dir;
  }
  renderOutputs(state.project.outputs || []);
  if (state.project && state.project.video_status === "running" && state.project.video_task_id) {
    startVideoPolling();
  }
  if (state.project && state.project.mode === "storyboard" && (state.project.shots || []).some((s) => s.state === "queued" || s.state === "running")) {
    startSbPolling();
  }
}

const OUT_KIND_LABEL = { avatar: "数字人原片", edit: "剪辑成片", jianying: "剪映成片", upload: "外部成片" };

function renderMaterials(items) {
  const box = $("material-list");
  if (!box) return;
  $("materials-count").textContent = items.length ? `${items.length} 个素材` : "";
  box.innerHTML = "";
  if (!items.length) {
    box.innerHTML = '<div class="empty" style="grid-column:1/-1">还没有素材，可以上传图片 / 视频 / 音频</div>';
    return;
  }
  for (const m of items) {
    const el = document.createElement("div");
    el.className = "mat-item";
    let media = '<div class="ico" aria-hidden="true">视</div>';
    if (m.kind === "image") media = `<img src="${escapeAttr(m.url)}" alt="" loading="lazy" />`;
    else if (m.kind === "video") media = `<video src="${escapeAttr(m.url)}" controls preload="metadata" playsinline></video>`;
    else if (m.kind === "audio") media = '<div class="ico" aria-hidden="true">音</div>';
    const kb = Math.max(1, Math.round((m.size || 0) / 1024));
    el.innerHTML = `
      <div class="mat-item__media">${media}</div>
      <div class="mat-item__body">
        <div class="mat-item__name" title="${escapeAttr(m.name || m.file_name)}">${escapeHtml(m.name || m.file_name)}</div>
        <div class="mat-item__name">${escapeHtml(m.kind)} · ${kb} KB</div>
        <button type="button" class="btn btn--sm btn--ghost" data-mat-del="${m.id}">删除</button>
      </div>`;
    box.appendChild(el);
  }
}

function renderOutputs(items) {
  const box = $("output-list");
  if (!box) return;
  $("outputs-count").textContent = items.length ? `${items.length} 个版本` : "";
  box.innerHTML = "";
  if (!items.length) {
    box.innerHTML = '<div class="empty" style="grid-column:1/-1">还没有成片版本：生成数字人视频 / Remotion 精剪 / 自动剪辑 / 同步外部成片后会出现在这里</div>';
    return;
  }
  for (const o of items) {
    const el = document.createElement("div");
    el.className = "out-item" + (o.is_final ? " is-final" : "");
    const dur = o.duration ? ` · ${Number(o.duration).toFixed(1)} 秒` : "";
    const size = o.width && o.height ? ` · ${o.width}×${o.height}` : "";
    el.innerHTML = `
      <div class="out-item__media"><video src="${escapeAttr(bust(o.url))}" controls preload="metadata" playsinline></video></div>
      <div class="out-item__body">
        <div class="out-item__title">${escapeHtml(o.label || OUT_KIND_LABEL[o.kind] || o.kind)} ${o.is_final ? '<span class="badge">最终成品</span>' : ""}</div>
        <div class="out-item__meta">#${o.id} · ${escapeHtml(OUT_KIND_LABEL[o.kind] || o.kind)} · ${escapeHtml(o.created_at || "")}${dur}${size}</div>
        <div class="out-item__actions">
          ${o.is_final ? "" : `<button type="button" class="btn btn--sm" data-out-final="${o.id}">设为最终成品</button>`}
          <button type="button" class="btn btn--sm" data-out-export="${o.id}" title="另存到上面的文件夹">另存为</button>
          <button type="button" class="btn btn--sm" data-out-open="${o.id}" title="在资源管理器中打开所在目录">打开目录</button>
          <button type="button" class="btn btn--sm btn--ghost" data-out-del="${o.id}">删除</button>
        </div>
      </div>`;
    box.appendChild(el);
  }
}

function sbStateBadge(st) {
  const key = st || "pending";
  const label = SB_STATE_LABEL[key] || key;
  const mark = { pending: "○", queued: "◔", running: "◐", done: "✓", failed: "✕" }[key] || "○";
  return `<span class="state-badge" data-state="${escapeAttr(key)}">${mark} ${escapeHtml(label)}</span>`;
}

function computeStageDone(p) {
  const proj = p || {};
  const mats = Array.isArray(proj.materials) ? proj.materials : [];
  const analyzed = mats.some((m) => m && m.analysis && (m.kind === "image" || !m.kind));
  const shots = Array.isArray(proj.shots) ? proj.shots : [];
  const scriptOk = Boolean(proj.script) || shots.length > 0;
  const genOk = shots.length > 0 && shots.every((s) => s.state === "done");
  const finalOk = Boolean(proj.edit_file);
  return { 1: analyzed, 2: scriptOk, 3: genOk, 4: finalOk };
}

function computeStage(p) {
  const done = computeStageDone(p);
  if (!done[1]) return 1;
  if (!done[2]) return 2;
  if (!done[3]) return 3;
  return 4;
}

function stageGateHint(stage, p) {
  const done = computeStageDone(p);
  if (stage === 2 && !done[1]) return "还差素材卡：请先上传并分析至少 1 张场景图";
  if (stage === 3 && !done[2]) return "还没有分镜脚本：请先生成脚本";
  if (stage === 4 && !done[3]) return "还有镜头没生成完：请先完成生成";
  return "";
}

function applyStageVisibility() {
  const p = state.project || {};
  const sb = p.mode === "storyboard";
  const rail = $("ws-rail");
  const side = $("ws-side");
  const next = $("ws-next");
  if (rail) rail.hidden = !sb;
  if (side) {
    side.hidden = !sb;
    if (sb && window.innerWidth < 1360) side.classList.add("is-collapsed");
    else side.classList.remove("is-collapsed");
  }
  if (next) next.hidden = !sb;
  if (!sb) {
    document.querySelectorAll("[data-sb]").forEach((el) => { el.hidden = true; });
    return;
  }
  const stage = Number(state.sbStage) || computeStage(p);
  document.querySelectorAll("[data-sb]").forEach((el) => {
    if (el.id === "sb-step-cast") {
      el.hidden = !state.sbCastOpen;
      el.classList.toggle("is-drawer", Boolean(state.sbCastOpen));
      return;
    }
    const panelStage = Number(el.getAttribute("data-stage-panel") || 0);
    el.hidden = panelStage !== stage;
  });
  document.querySelectorAll(".ws-rail__item").forEach((btn) => {
    const n = Number(btn.getAttribute("data-stage"));
    btn.classList.toggle("is-active", n === stage);
    const hint = stageGateHint(n, p);
    btn.classList.toggle("is-locked", Boolean(hint) && n > 1);
    const dot = btn.querySelector("[data-rail-dot]");
    const done = computeStageDone(p);
    if (dot) dot.textContent = done[n] ? "✓" : (n === stage ? String(n) : "");
  });
  updateNextBar();
  syncPrimaryButtons();
}

function updateNextBar() {
  const btn = $("btn-ws-next");
  const hint = $("ws-next-hint");
  if (!btn) return;
  const p = state.project || {};
  const stage = Number(state.sbStage) || 1;
  const images = (p.materials || []).filter((m) => m.kind === "image");
  const analyzed = images.filter((m) => m.analysis).length;
  let label = "下一步";
  let disabled = false;
  let why = "";
  if (stage === 1) {
    if (!images.length) { label = "上传并加入项目"; why = "先选择场景照片"; disabled = true; }
    else if (!analyzed) { label = "分析素材"; }
    else { label = "下一个：写脚本"; }
  } else if (stage === 2) {
    label = (p.shots && p.shots.length) ? "重新生成脚本" : "生成脚本";
    if (!analyzed) { disabled = true; why = "还差素材卡没分析"; }
  } else if (stage === 3) {
    label = "开始生成";
    if (!(p.shots && p.shots.length)) { disabled = true; why = "还没有分镜脚本"; }
  } else {
    label = p.edit_file ? "质检" : "拼接成片";
    if (!(p.shots || []).length || !(p.shots || []).every((s) => s.state === "done")) {
      disabled = true; why = "全部镜头 done 后才能拼";
    }
  }
  btn.textContent = label;
  btn.disabled = disabled;
  btn.title = why;
  if (hint) hint.textContent = why;
}

function isShown(el) {
  let n = el;
  while (n && n !== document.body) {
    if (n.hidden) return false;
    n = n.parentElement;
  }
  return Boolean(el);
}

function syncPrimaryButtons() {
  const modalOpen = $("sb-confirm") && !$("sb-confirm").hidden;
  let keep = null;
  if (modalOpen) keep = $("btn-sb-confirm-ok");
  else if ($("editor-view") && !$("editor-view").hidden) {
    if (state.project && state.project.mode === "storyboard") keep = $("btn-ws-next");
    else keep = $("btn-extract");
  } else if ($("home-view") && !$("home-view").hidden) keep = $("btn-new-project");
  else if (document.querySelector('section[data-page="assets"]') && !document.querySelector('section[data-page="assets"]').hidden) keep = $("btn-enroll");
  else if (document.querySelector('section[data-page="settings"]') && !document.querySelector('section[data-page="settings"]').hidden) keep = $("btn-save-settings");
  document.querySelectorAll(".btn--primary").forEach((b) => {
    if (b !== keep) b.classList.remove("btn--primary");
  });
  if (keep) keep.classList.add("btn--primary");
}

function applyProjectMode(p) {
  const sb = (p.mode === "storyboard");
  ["step-1","step-2","step-3","step-5","step-6","step-materials"].forEach(id => { const el = $(id); if (el) el.hidden = sb; });
  if ($("step-4")) $("step-4").hidden = true;
  if ($("btn-run-to-voice")) $("btn-run-to-voice").hidden = true;
  const badge = $("project-mode-badge");
  if (badge) {
    badge.hidden = false;
    badge.textContent = sb ? "实拍分镜" : "口播";
  }
  applyStageVisibility();
}

function sbChannel(m) {
  const ch = String((m && m.channel) || "").trim().toLowerCase();
  if (ch) return ch;
  return (m && m.kind === "image") ? "scene" : "";
}

function sbMatsByChannel(ch) {
  const mats = (state.project && state.project.materials) || [];
  return mats.filter((m) => sbChannel(m) === ch);
}

function sbImageMaterials() {
  return sbMatsByChannel("scene").filter((m) => m.kind === "image");
}

function sbListText(v) {
  if (Array.isArray(v)) return v.filter((x) => x != null && String(x).trim()).map((x) => String(x)).join("、");
  return String(v || "").trim();
}

function renderSbMaterials() {
  const box = $("sb-material-grid");
  if (!box) return;
  const images = sbImageMaterials();
  if ($("sb-materials-count")) $("sb-materials-count").textContent = `共 ${images.length} 张`;
  box.innerHTML = "";
  if (!images.length) {
    box.innerHTML = '<div class="empty" style="grid-column:1/-1">还没有图片素材，先上传实拍照片</div>';
    return;
  }
  for (const m of images) {
    const el = document.createElement("div");
    el.className = "mat-item";
    const analyzed = m.analysis ? "已分析" : "未分析";
    el.innerHTML = `
      <div class="mat-item__media"><img src="${escapeAttr(m.url)}" alt="" loading="lazy" /></div>
      <div class="mat-item__body">
        <div class="mat-item__name" title="${escapeAttr(m.name || m.file_name)}">${escapeHtml(m.name || m.file_name)}</div>
        <div class="mat-item__name">m:${escapeHtml(m.id)} · <span class="badge">${analyzed}</span></div>
        <button type="button" class="btn btn--sm btn--ghost" data-sb-mat-del="${m.id}">删除</button>
      </div>`;
    box.appendChild(el);
  }
}

function renderSbCards() {
  const box = $("sb-card-list");
  if (!box) return;
  const images = sbImageMaterials();
  const cards = images.filter((m) => m.analysis);
  if ($("sb-analyzed-count")) $("sb-analyzed-count").textContent = `已分析 ${cards.length}/${images.length} 张`;
  box.innerHTML = "";
  if (!cards.length) {
    box.innerHTML = '<div class="empty" style="grid-column:1/-1">还没有素材卡：上传照片后点「AI 分析素材」</div>';
    return;
  }
  for (const m of cards) {
    const a = m.analysis || {};
    const role = SB_ROLE_LABEL[a.suggested_role] || "未定";
    const quality = SB_QUALITY_LABEL[a.quality] || a.quality || "";
    const usable = Array.isArray(a.usable_as)
      ? a.usable_as.map((r) => SB_ROLE_LABEL[r] || r).filter(Boolean).join(" · ")
      : "";
    const texts = sbListText(a.text_in_image);
    const subjects = sbListText(a.subjects);
    const scene = String(a.scene || "").trim();
    const light = String(a.light || "").trim();
    const el = document.createElement("article");
    el.className = "card sb-card";
    el.innerHTML = `
      <div class="card__title">
        ${m.url ? `<img src="${escapeAttr(m.url)}" alt="" style="height:56px;width:auto;border-radius:4px;object-fit:cover" />` : ""}
        <span>m:${escapeHtml(m.id)}</span>
        <span>${escapeHtml(m.name || m.file_name || "")}</span>
        <span class="badge">${escapeHtml(role)}</span>
        ${quality ? `<span class="badge">${escapeHtml(quality)}</span>` : ""}
      </div>
      <div><b>${escapeHtml(a.caption || "")}</b></div>
      <div class="card__meta">${escapeHtml(a.description || "")}</div>
      ${texts ? `<div class="card__meta">画面文字：${escapeHtml(texts)}</div>` : ""}
      ${subjects ? `<div class="card__meta">主体：${escapeHtml(subjects)}</div>` : ""}
      ${(scene || light) ? `<div class="card__meta">场景：${escapeHtml(scene)} · 光线：${escapeHtml(light)}</div>` : ""}
      ${usable ? `<div class="card__meta">可用作：${escapeHtml(usable)}</div>` : ""}`;
    box.appendChild(el);
  }
}

function renderSbCast() {
  const p = state.project || {};
  const voices = state.voices || [];
  const chars = sbMatsByChannel("character");
  const bgms = sbMatsByChannel("bgm");
  if ($("sb-cast-meta")) {
    $("sb-cast-meta").textContent = (chars.length || voices.length || bgms.length)
      ? `角色 ${chars.length} · 参考音频 ${voices.length} · BGM ${bgms.length}` : "";
  }
  const cbox = $("sb-char-list");
  if (cbox) {
    cbox.innerHTML = "";
    if (!chars.length) {
      cbox.innerHTML = '<div class="empty" style="grid-column:1/-1">还没有角色图：上传角色四视图 / 形象照（独立通道，不进场景素材）</div>';
    }
    for (const m of chars) {
      const el = document.createElement("div");
      el.className = "mat-item";
      const cur = String(m.voice_id || "");
      const voz = ['<option value="">（未绑定参考音频）</option>'].concat(voices.map((v) =>
        `<option value="${escapeAttr(v.voice_id)}"${v.voice_id === cur ? " selected" : ""}>${escapeHtml(v.name)}${v.is_default ? "（默认）" : ""}</option>`
      )).join("");
      el.innerHTML = `
        <div class="mat-item__media"><img src="${escapeAttr(m.url)}" alt="" loading="lazy" /></div>
        <div class="mat-item__body">
          <div class="mat-item__name" title="${escapeAttr(m.name || m.file_name)}">${escapeHtml(m.name || m.file_name)}</div>
          <div class="mat-item__name">m:${escapeHtml(m.id)} · <span class="badge">角色</span></div>
          <label class="field"><span>绑定参考音频</span><select data-sb-char-voice="${escapeAttr(m.id)}">${voz}</select></label>
          <button type="button" class="btn btn--sm btn--ghost" data-sb-mat-del="${escapeAttr(m.id)}">删除</button>
        </div>`;
      cbox.appendChild(el);
    }
  }
  const vbox = $("sb-voice-list");
  if (vbox) {
    vbox.innerHTML = "";
    if (!voices.length) {
      vbox.innerHTML = '<div class="empty">还没有参考音频：上传一段清晰人声（15~60 秒）→「上传参考音频」</div>';
    }
    for (const v of voices) {
      const card = document.createElement("div");
      card.className = "card" + (v.is_default ? " is-default" : "");
      card.innerHTML = `
        <div class="card__title">${escapeHtml(v.name)} ${v.is_default ? '<span class="badge">默认</span>' : ""}</div>
        <div class="card__meta">${escapeHtml(v.ref_audio || "")}</div>
        <audio controls preload="none" ${v.ref_audio_url ? `src="${escapeAttr(v.ref_audio_url)}"` : ""}></audio>`;
      vbox.appendChild(card);
    }
  }
  const bbox = $("sb-bgm-list");
  if (bbox) {
    bbox.innerHTML = "";
    const curBgm = String(p.bgm_material_id || "");
    if (!bgms.length) {
      bbox.innerHTML = '<div class="empty">还没有 BGM：上传一首（拼接成片时混入）</div>';
    }
    for (const m of bgms) {
      const el = document.createElement("div");
      el.className = "sb-tts__row";
      const isCur = String(m.id) === curBgm;
      el.innerHTML = `
        <span>m:${escapeHtml(m.id)} · ${escapeHtml(m.name || m.file_name)}</span>
        <audio controls preload="none" src="${escapeAttr(m.url)}"></audio>
        <button type="button" class="btn btn--sm" data-sb-bgm-use="${escapeAttr(m.id)}">${isCur ? "当前成片 BGM" : "设为成片 BGM"}</button>
        <button type="button" class="btn btn--sm btn--ghost" data-sb-mat-del="${escapeAttr(m.id)}">删除</button>`;
      bbox.appendChild(el);
    }
  }
}

function renderSbOpts() {
  const gs = (state.project && state.project.gen_settings) || {};
  const on = (v) => !(v === 0 || v === "0" || v === false || v === "false" || v === "off" || v === "no");
  if ($("sb-opt-ref-voice")) $("sb-opt-ref-voice").checked = on(gs.use_ref_voice);
  if ($("sb-opt-bgm")) $("sb-opt-bgm").checked = on(gs.gen_bgm);
  if ($("sb-opt-sfx")) $("sb-opt-sfx").checked = on(gs.gen_sfx);
}

function sbShots() {
  return (state.project && Array.isArray(state.project.shots)) ? state.project.shots : [];
}

function sbRefList(shot) {
  const v = shot && shot.ref_materials;
  if (Array.isArray(v)) return v.map((x) => String(x)).filter(Boolean);
  if (typeof v === "string" && v.trim()) {
    try {
      const a = JSON.parse(v);
      if (Array.isArray(a)) return a.map((x) => String(x)).filter(Boolean);
    } catch { /* 按逗号拆 */ }
    return v.split(/[,，\s]+/).filter(Boolean);
  }
  return [];
}

function renderSbShots() {
  const box = $("sb-shot-list");
  if (!box) return;
  const shots = sbShots();
  const script = state.project && state.project.script;
  if ($("sb-script-meta")) {
    $("sb-script-meta").textContent = script ? `${script.total_sec}s · ${shots.length} 镜` : "";
  }
  box.innerHTML = "";
  if (!shots.length) {
    box.innerHTML = '<div class="empty">还没有分镜脚本：先在 ② 分析素材，再点上面的「生成分镜脚本」</div>';
    return;
  }
  for (const s of shots) {
    const refs = sbRefList(s);
    const speaker = s.speaker || "";
    const dialogueLine = speaker === "无人声"
      ? "（无台词）"
      : `<b>${escapeHtml(speaker)}</b>：「${escapeHtml(s.dialogue || "")}」`;
    const stateLabel = SB_STATE_LABEL[s.state] || s.state || "";
    const speakerOpts = SB_SPEAKERS.map((sp) =>
      `<option value="${escapeAttr(sp)}"${sp === speaker ? " selected" : ""}>${escapeHtml(sp)}</option>`
    ).join("");
    const el = document.createElement("article");
    el.className = "sb-shot";
    el.setAttribute("data-idx", String(s.idx));
    el.setAttribute("data-shot-idx", String(s.idx));
    el.dataset.state = s.state || "pending";
    const firstRef = refs[0] ? String(refs[0]).replace(/^m:/, "") : "";
    const refMat = ((state.project && state.project.materials) || []).find((m) => String(m.id) === firstRef);
    const thumb = refMat && refMat.url
      ? `<img class="sb-shot__thumb" src="${escapeAttr(refMat.url)}" alt="" />`
      : `<div class="sb-shot__thumb"></div>`;
    el.innerHTML = `
      ${thumb}
      <div class="sb-shot__body">
      <div class="sb-shot__head">
        <span>镜头 ${escapeHtml(s.idx)}</span>
        <span>${escapeHtml(s.t0)}–${escapeHtml(s.t1)}s（${escapeHtml(s.dur)}s）</span>
        <span>景别 ${escapeHtml(s.shot_size || "")}</span>
        <span>${escapeHtml(s.camera || "")}</span>
        ${sbStateBadge(s.state)}
        <button type="button" class="btn btn--sm" data-sb-edit="${escapeAttr(s.idx)}">编辑</button>
      </div>
      <div class="card__meta">画面：${escapeHtml(s.action || "")}</div>
      <div class="card__meta">信息任务：${escapeHtml(s.evidence || "")}</div>
      <div class="card__meta">光线：${escapeHtml(s.light || "")}</div>
      <div class="card__meta">台词：${dialogueLine}</div>
      ${s.performance ? `<div class="card__meta">表演：${escapeHtml(s.performance)}</div>` : ""}
      ${s.sfx ? `<div class="card__meta">音效：${escapeHtml(s.sfx)}</div>` : ""}
      <div class="card__meta">参考图：${escapeHtml(refs.join(" "))}</div>
      <div class="sb-shot__edit" hidden>
        <label class="field"><span>台词</span><textarea data-f="dialogue" rows="2">${escapeHtml(s.dialogue || "")}</textarea></label>
        <label class="field"><span>画面/动作</span><textarea data-f="action" rows="2">${escapeHtml(s.action || "")}</textarea></label>
        <div class="row">
          <label class="field field--narrow"><span>景别</span><input data-f="shot_size" type="text" value="${escapeAttr(s.shot_size || "")}" /></label>
          <label class="field field--grow"><span>运镜</span><input data-f="camera" type="text" value="${escapeAttr(s.camera || "")}" /></label>
          <label class="field field--narrow"><span>时长</span><input data-f="dur" type="number" step="0.5" value="${escapeAttr(s.dur)}" /></label>
        </div>
        <div class="row">
          <label class="field field--grow"><span>说话人</span><select data-f="speaker">${speakerOpts}</select></label>
          <label class="field field--grow"><span>参考图</span><input data-f="ref_materials" type="text" value="${escapeAttr(refs.join(", "))}" /></label>
        </div>
        <div class="row">
          <button type="button" class="btn btn--sm" data-sb-save="${escapeAttr(s.idx)}">保存</button>
          <button type="button" class="btn btn--sm" data-sb-cancel="${escapeAttr(s.idx)}">取消</button>
        </div>
      </div>
      </div>`;
    box.appendChild(el);
  }
}

function sbResolution() {
  const sel = $("sb-resolution");
  if (sel && sel.value) return sel.value;
  return (state.settings && state.settings.happywan_resolution) || "480p";
}

function sbSegs() {
  const p = state.project || {};
  return Array.isArray(p.segs) ? p.segs : [];
}

function sbSegRange(seg) {
  const a = (seg && Array.isArray(seg.shot_idxs)) ? seg.shot_idxs : [];
  if (!a.length) return "";
  return a.length === 1 ? `镜头 ${a[0]}` : `镜头 ${a[0]}–${a[a.length - 1]}`;
}

function sbPendingCount(segs) {
  return (segs || []).filter((g) => g.state !== "done").length;
}

/* ---- 段提示词（v0.30.1）：每段卡片里展开查看 / 编辑 / LLM 优化 ---- */
let sbPromptOpen = new Set();
let sbPromptPid = null;

function sbPromptSourceLabel(src) {
  if (src === "llm") return "LLM 优化";
  if (src === "manual") return "手动改过";
  if (src === "template") return "模板";
  return "未生成";
}

function sbSegPromptDom(segno) {
  return document.querySelector(`#sb-video-list details.sb-seg__prompt[data-sb-prompt-details="${Number(segno)}"]`);
}

async function sbSegPromptAction(segno, mode) {
  if (!state.project) return null;
  const pid = state.project.id;
  const d = sbSegPromptDom(segno);
  const ta = d ? d.querySelector("[data-sb-prompt-text]") : null;
  const ins = d ? d.querySelector("[data-sb-prompt-ins]") : null;
  const stEl = d ? d.querySelector("[data-sb-prompt-status]") : null;
  const params = { id: pid, seg_no: Number(segno), mode };
  if (mode === "save" || mode === "optimize") params.prompt = ta ? ta.value : "";
  if (mode === "optimize" && ins) params.instruction = ins.value.trim();
  if (stEl) {
    stEl.textContent = mode === "optimize" ? "LLM 优化中…（约 10~30 秒）" : (mode === "build" ? "生成模板稿…" : "保存中…");
    stEl.className = "status is-warn";
  }
  try {
    const out = await call("seg_prompt", params);
    const dd = out.data || {};
    const seg = sbSegs().find((g) => Number(g.seg_no) === Number(segno));
    if (typeof dd.prompt === "string") {
      if (ta) {
        ta.value = dd.prompt;
        ta.rows = Math.min(40, Math.max(8, dd.prompt.split("\n").length + 1));   // 文本框跟着内容长高，展开就能看全
      }
      if (seg) { seg.prompt = dd.prompt; seg.prompt_source = dd.prompt_source || ""; }
      if (d) { const s = d.querySelector(".sb-seg__src"); if (s) s.textContent = sbPromptSourceLabel(dd.prompt_source); }
    }
    if (stEl) { stEl.textContent = out.summary || "好了"; stEl.className = "status is-ok"; }
    toast(out.summary || "好了", "ok");
    return out;
  } catch (err) {
    if (stEl) { stEl.textContent = String(err.message || err); stEl.className = "status is-bad"; }
    toast(String(err.message || err), "bad");
    return null;
  }
}

function renderSbVideo() {
  const box = $("sb-video-list");
  if (!box) return;
  const curPid = state.project && state.project.id;
  if (sbPromptPid !== curPid) { sbPromptPid = curPid; sbPromptOpen = new Set(); }
  const shots = sbShots();
  const segs = sbSegs();
  const done = shots.filter((s) => s.state === "done").length;
  const segDone = segs.filter((g) => g.state === "done").length;
  if ($("sb-video-meta")) {
    $("sb-video-meta").textContent = shots.length
      ? `${segs.length} 段 · 段完成 ${segDone} / ${segs.length} · 镜头 done ${done} / ${shots.length}`
      : "";
  }
  box.innerHTML = "";
  if (!shots.length) {
    box.innerHTML = '<div class="empty">还没有分镜脚本，先完成 ③ 分镜脚本</div>';
    return;
  }
  if (!segs.length) {
    box.innerHTML = '<div class="empty">还没有生成任务：点一下「刷新进度」重新对账</div>';
    return;
  }
  for (const sg of segs) {
    const st = sg.state || "pending";
    const el = document.createElement("div");
    el.className = "sb-seg";
    el.setAttribute("data-seg", String(sg.seg_no));
    el.setAttribute("data-seg-no", String(sg.seg_no));
    el.dataset.state = st;
    const segShots = Array.isArray(sg.shots) ? sg.shots : [];
    const refs = Array.isArray(sg.refs) ? sg.refs : [];
    const refsHtml = refs.length
      ? `<div class="sb-seg__refs">${refs.map((r) =>
          `<span class="sb-seg__ref" title="${escapeAttr(r.name || "")}"><img src="${escapeAttr(bust(r.url || sbFileUrl(r.file_name)))}" alt="" /><i>${escapeHtml(r.kind === "character" ? "角色" : "场景")} m:${escapeHtml(r.id)}</i></span>`
        ).join("")}</div>`
      : "";
    const pRows = Math.min(40, Math.max(8, String(sg.prompt || "").split("\n").length + 1));
    const promptHtml = `
      <details class="sb-seg__prompt" data-sb-prompt-details="${escapeAttr(sg.seg_no)}"${sbPromptOpen.has(Number(sg.seg_no)) ? " open" : ""}>
        <summary>提示词 prompt（<span class="sb-seg__src">${escapeHtml(sbPromptSourceLabel(sg.prompt_source))}</span>）· 展开可查看 / 修改 / LLM 优化</summary>
        <textarea class="sb-seg__prompt-edit" data-sb-prompt-text="${escapeAttr(sg.seg_no)}" rows="${pRows}" spellcheck="false" placeholder="还没有提示词：展开即自动生成模板稿；也可以直接点「LLM 优化」让 LLM 写一版">${escapeHtml(sg.prompt || "")}</textarea>
        <div class="row sb-seg__prompt-tools">
          <input type="text" class="sb-seg__prompt-ins" data-sb-prompt-ins="${escapeAttr(sg.seg_no)}" placeholder="优化要求（可选）：例如 镜头运动感更强 / 突出出杯瞬间 / 节奏更快" />
          <button type="button" class="btn btn--sm" data-sb-prompt-build="${escapeAttr(sg.seg_no)}">重建模板稿</button>
          <button type="button" class="btn btn--sm" data-sb-prompt-save="${escapeAttr(sg.seg_no)}">保存修改</button>
          <button type="button" class="btn btn--sm" data-sb-prompt-opt="${escapeAttr(sg.seg_no)}">LLM 优化</button>
          <span class="status" data-sb-prompt-status="${escapeAttr(sg.seg_no)}"></span>
        </div>
      </details>`;
    let body = "";
    if (st === "failed") {
      body = `<span class="status is-bad">${escapeHtml(sg.error || "生成失败")}</span>`;
    } else if (st === "queued" || st === "running") {
      body = `<span>生成中…（整段 ${escapeHtml(sg.duration_opt)} 秒，约 3~5 分钟）</span>`;
    } else if (st === "pending") {
      body = "<span>还没生成</span>";
    }
    const clips = segShots.filter((s) => s.state === "done" && s.file_name).map((s) =>
      `<figure class="sb-seg__clip" data-shot-idx="${escapeAttr(s.idx)}" data-state="${escapeAttr(s.state || "done")}"><video controls preload="metadata" playsinline src="${escapeAttr(bust(sbFileUrl(s.file_name)))}"></video><figcaption>镜头 ${escapeHtml(s.idx)} · ${escapeHtml(s.dur)}s</figcaption></figure>`
    ).join("");
    const shotMarks = segShots.map((s) =>
      `<span class="sb-seg__shot" data-shot-idx="${escapeAttr(s.idx)}" data-state="${escapeAttr(s.state || "pending")}">${sbStateBadge(s.state)}</span>`
    ).join("");
    const doneN = segShots.filter((s) => s.state === "done").length;
    const pct = segShots.length ? Math.round((doneN / segShots.length) * 100) : 0;
    const btnLabel = st === "pending" ? "只提交这一段" : ((st === "done" || st === "failed") ? "重做这一段" : "");
    const btn = btnLabel
      ? `<button type="button" class="btn btn--sm" data-sb-regen="${escapeAttr(sg.seg_no)}">${btnLabel}</button>`
      : "";
    el.innerHTML = `
      <div class="sb-seg__head">
        <b>段 ${escapeHtml(sg.seg_no)}</b>
        <span>${escapeHtml(sbSegRange(sg))}</span>
        <span>${escapeHtml(sg.dur)}s（提交 ${escapeHtml(sg.duration_opt)}s）</span>
        ${sbStateBadge(st)}
        ${btn}
      </div>
      <div class="seg-progress"><i style="width:${pct}%"></i></div>
      <div class="card__meta" data-seg-progress-text>${doneN}/${segShots.length} 镜完成</div>
      <div class="sb-seg__shots">${shotMarks}</div>
      ${refsHtml}
      ${body}
      ${clips ? `<div class="sb-seg__clips">${clips}</div>` : `<div class="sb-seg__clips"></div>`}
      ${promptHtml}`;
    box.appendChild(el);
  }
}

function sbQaText(report) {
  if (!report) return "";
  return `时长 ${report.duration}s · 响度 ${report.loudness_lufs} LUFS · 长停顿 ${report.long_gap_count} 处 · 字幕回读 CER ${report.subtitle_cer}`;
}

function fillSbQa(report) {
  const box = $("sb-qa-result");
  if (!box) return;
  if (!report) {
    box.textContent = "";
    return;
  }
  const text = sbQaText(report);
  if (report.contact_sheet) {
    box.innerHTML = `${escapeHtml(text)}<br /><img src="${escapeAttr(sbFileUrl(report.contact_sheet))}" style="max-width:100%" alt="" />`;
  } else {
    box.textContent = text;
  }
}

function renderSbFinal() {
  const box = $("sb-final");
  if (!box) return;
  const p = state.project || {};
  const shots = sbShots();
  const done = shots.filter((s) => s.state === "done").length;
  if ($("sb-assemble-meta")) {
    $("sb-assemble-meta").textContent = shots.length ? `done ${done} / ${shots.length} 镜` : "";
  }
  if (p.edit_file) {
    box.innerHTML = `<div>成片：${escapeHtml(p.final_label || "分镜成片")}</div><video controls src="${escapeAttr(bust(sbFileUrl(p.edit_file)))}" style="max-width:260px"></video>`;
  } else {
    box.textContent = "还没有分镜成片";
  }
  let report = null;
  try { report = p.qa_json ? JSON.parse(p.qa_json) : null; } catch { report = null; }
  fillSbQa(report);
}

function stopSbPolling() {
  if (state.sbTimer) { clearTimeout(state.sbTimer); state.sbTimer = null; }
}

function sbPollNextDelay(changed) {
  if (changed) return 2000;
  const steps = [1500, 2000, 3000, 5000, 8000, 10000];
  const cur = Number(state.sbPollDelay) || 1500;
  const idx = Math.max(0, steps.indexOf(cur));
  return steps[Math.min(steps.length - 1, idx + 1)];
}

function nodeBusy(node) {
  if (!node) return false;
  const ae = document.activeElement;
  if (ae && node.contains(ae) && /^(INPUT|TEXTAREA|SELECT)$/.test(ae.tagName)) return true;
  const vids = node.querySelectorAll ? node.querySelectorAll("video") : [];
  for (const v of vids) {
    if (!v.paused && !v.ended) return true;
  }
  return false;
}

function patchStateBadge(host, st) {
  if (!host) return;
  host.dataset.state = st || "pending";
  const badge = host.querySelector(".state-badge");
  if (!badge) return;
  const key = st || "pending";
  const label = SB_STATE_LABEL[key] || key;
  const mark = { pending: "○", queued: "◔", running: "◐", done: "✓", failed: "✕" }[key] || "○";
  badge.dataset.state = key;
  badge.textContent = `${mark} ${label}`;
}

function updateShotsInPlace(statusData) {
  const d = statusData || {};
  const shots = Array.isArray(d.shots) ? d.shots : [];
  const segs = Array.isArray(d.segs) ? d.segs : [];
  if (state.project) {
    if (shots.length) state.project.shots = shots;
    if (segs.length) state.project.segs = segs;
  }
  for (const s of shots) {
    const nodes = document.querySelectorAll(`[data-shot-idx="${Number(s.idx)}"]`);
    nodes.forEach((node) => {
      if (nodeBusy(node)) return;
      const prev = node.dataset.state || "";
      patchStateBadge(node, s.state);
      if (s.state === "done" && s.file_name && prev !== "done") {
        const clipHost = node.classList.contains("sb-seg__clip") ? node : null;
        if (clipHost) {
          let vid = clipHost.querySelector("video");
          if (!vid) {
            vid = document.createElement("video");
            vid.controls = true;
            vid.preload = "metadata";
            vid.playsInline = true;
            clipHost.insertBefore(vid, clipHost.firstChild);
          }
          if (!vid.getAttribute("src")) vid.src = bust(sbFileUrl(s.file_name));
        } else {
          const seg = node.closest("[data-seg-no]");
          const clips = seg && seg.querySelector(".sb-seg__clips");
          if (clips && !clips.querySelector(`[data-shot-idx="${Number(s.idx)}"]`)) {
            const fig = document.createElement("figure");
            fig.className = "sb-seg__clip";
            fig.setAttribute("data-shot-idx", String(s.idx));
            fig.dataset.state = "done";
            fig.innerHTML = `<video controls preload="metadata" playsinline src="${escapeAttr(bust(sbFileUrl(s.file_name)))}"></video><figcaption>镜头 ${escapeHtml(s.idx)} · ${escapeHtml(s.dur)}s</figcaption>`;
            clips.appendChild(fig);
          }
        }
      }
    });
  }
  for (const sg of segs) {
    const card = document.querySelector(`[data-seg-no="${Number(sg.seg_no)}"]`);
    if (!card || nodeBusy(card)) continue;
    patchStateBadge(card, sg.state);
    const segShots = Array.isArray(sg.shots) ? sg.shots : [];
    const doneN = segShots.filter((s) => s.state === "done").length;
    const pct = segShots.length ? Math.round((doneN / segShots.length) * 100) : 0;
    const bar = card.querySelector(".seg-progress > i");
    if (bar) bar.style.width = pct + "%";
    const txt = card.querySelector("[data-seg-progress-text]");
    if (txt) txt.textContent = `${doneN}/${segShots.length} 镜完成`;
  }
  updateGenCenter(d);
  updateTaskBadge(d);
}

function formatElapsed(sec) {
  const n = Math.max(0, Math.floor(sec || 0));
  const m = Math.floor(n / 60);
  const s = n % 60;
  return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
}

function updateGenCenter(statusData) {
  const shots = (statusData && statusData.shots) || sbShots();
  const segs = (statusData && statusData.segs) || sbSegs();
  const done = shots.filter((s) => s.state === "done").length;
  const total = shots.length;
  const runningSegs = segs.filter((g) => g.state === "queued" || g.state === "running");
  const pct = total ? Math.round((done / total) * 100) : 0;
  if ($("ws-side-bar")) {
    const i = $("ws-side-bar").querySelector("i");
    if (i) i.style.width = pct + "%";
  }
  const elapsed = state.sbPollStartedAt ? (Date.now() - state.sbPollStartedAt) / 1000 : 0;
  let eta = "预计 5–10 分钟";
  if (done > 0 && total > done && elapsed > 0) {
    const remain = Math.round((elapsed / done) * (total - done));
    eta = `预计还需 ~${Math.max(1, Math.round(remain / 60))} 分钟`;
  } else if (total && done === total) {
    eta = "全部镜头已生成";
  }
  if ($("ws-side-progress")) {
    $("ws-side-progress").textContent = total
      ? `${runningSegs.length ? `段 ${runningSegs[0].seg_no} 生成中 · ` : ""}${done}/${total} 镜 · 已用 ${formatElapsed(elapsed)}`
      : "还没有生成任务";
  }
  if ($("ws-side-eta")) $("ws-side-eta").textContent = total ? eta : "";
  const box = $("ws-side-segs");
  if (box) {
    box.innerHTML = segs.map((g) =>
      `<div class="card__meta" data-seg-no="${escapeAttr(g.seg_no)}">${sbStateBadge(g.state)} 段 ${escapeHtml(g.seg_no)}</div>`
    ).join("");
  }
  if ($("sb-video-meta") && total) {
    const segDone = segs.filter((g) => g.state === "done").length;
    $("sb-video-meta").textContent = `${segs.length} 段 · 段完成 ${segDone} / ${segs.length} · 镜头 done ${done} / ${total}`;
  }
}

function updateTaskBadge(statusData) {
  const segs = (statusData && statusData.segs) || sbSegs();
  const n = segs.filter((g) => g.state === "queued" || g.state === "running").length;
  const badge = $("nav-task-badge");
  const num = $("task-badge-n");
  if (num) num.textContent = String(n);
  if (badge) badge.hidden = n <= 0;
}

function openSbConfirm(summary, balanceText) {
  return new Promise((resolve) => {
    const modal = $("sb-confirm");
    if (!modal) { resolve(window.confirm(summary)); return; }
    if ($("sb-confirm-summary")) $("sb-confirm-summary").textContent = summary || "";
    if ($("sb-confirm-balance")) $("sb-confirm-balance").textContent = balanceText || "";
    modal.hidden = false;
    syncPrimaryButtons();
    const done = (ok) => {
      modal.hidden = true;
      $("btn-sb-confirm-ok") && $("btn-sb-confirm-ok").removeEventListener("click", onOk);
      $("btn-sb-confirm-cancel") && $("btn-sb-confirm-cancel").removeEventListener("click", onCancel);
      syncPrimaryButtons();
      resolve(ok);
    };
    const onOk = () => done(true);
    const onCancel = () => done(false);
    if ($("btn-sb-confirm-ok")) $("btn-sb-confirm-ok").addEventListener("click", onOk);
    if ($("btn-sb-confirm-cancel")) $("btn-sb-confirm-cancel").addEventListener("click", onCancel);
  });
}

function startSbPolling() {
  stopSbPolling();
  state.sbPollFails = 0;
  state.sbPollDelay = 1500;
  if (!state.sbPollStartedAt) state.sbPollStartedAt = Date.now();
  let busy = false;
  const tick = async () => {
    if (!state.project) { stopSbPolling(); return; }
    if (document.hidden) {
      state.sbTimer = setTimeout(tick, state.sbPollDelay || 2000);
      return;
    }
    if (busy) return;
    busy = true;
    let changed = false;
    try {
      const before = JSON.stringify((state.project.shots || []).map((s) => [s.idx, s.state]));
      const out = await call("shot_status", { id: state.project.id });
      const d = out.data || {};
      state.sbPollFails = 0;
      setStatus("status-sb-video", out.summary || "", d.all_done ? "ok" : "warn");
      updateShotsInPlace(d);
      const after = JSON.stringify((d.shots || []).map((s) => [s.idx, s.state]));
      changed = before !== after;
      if (d.all_done) {
        stopSbPolling();
        renderSbFinal();
        applyStageVisibility();
        toast("全部镜头已生成", "ok");
        return;
      }
      const pend = Object.entries(d.counts || {}).some(([k]) => k === "queued" || k === "running")
        || (d.segs || []).some((g) => g.state === "queued" || g.state === "running");
      if (!pend) { stopSbPolling(); return; }
    } catch {
      state.sbPollFails = (state.sbPollFails || 0) + 1;
      if (state.sbPollFails >= 3) {
        stopSbPolling();
        setStatus("status-sb-video", "网络波动，已暂停刷新 · 点击重试", "bad");
        const el = $("status-sb-video");
        if (el) el.style.cursor = "pointer";
        return;
      }
    } finally {
      busy = false;
    }
    state.sbPollDelay = sbPollNextDelay(changed);
    state.sbTimer = setTimeout(tick, state.sbPollDelay);
  };
  state.sbTimer = setTimeout(tick, 1500);
}

function renderProject() {
  const p = state.project || {};
  applyProjectMode(p);
  if (p.mode === "storyboard") {
    renderSbMaterials();
    renderSbCards();
    renderSbCast();
    renderSbShots();
    renderSbVideo();
    renderSbOpts();
    renderSbFinal();
    const durEl = $("sb-duration");
    if (durEl && (!String(durEl.value || "").trim() || durEl.dataset.init !== "1")) {
      durEl.value = (state.settings && state.settings.sb_duration) || 15;
      durEl.dataset.init = "1";
    }
    const resEl = $("sb-resolution");
    if (resEl && resEl.dataset.init !== "1") {
      resEl.value = (state.settings && state.settings.happywan_resolution) || "480p";
      resEl.dataset.init = "1";
    }
    applyStageVisibility();
    updateGenCenter({ shots: p.shots || [], segs: p.segs || [] });
    updateTaskBadge({ segs: p.segs || [] });
  } else {
    applyStageVisibility();
  }
  $("source-text").value = p.source_text || "";
  $("source-link").value = p.source_url || "";
  $("source-meta").textContent = p.source_url ? "来源：已粘贴的分享链接" : "";
  $("copy-text").value = p.copy_text || p.source_text || "";
  updateStats(p);
  $("title-text").value = p.title_text || "";
  $("topics-text").value = p.topics || "";

  setDot("dot-copy", p.source_text ? "is-ok" : "");
  setDot("dot-rewrite", p.copy_text ? "is-ok" : "");
  setDot("dot-titles", p.title_text ? "is-ok" : "");
  setDot("dot-tts", p.audio_file ? "is-ok" : "");
  setDot("dot-video", p.video_file ? "is-ok" : p.video_status === "failed" ? "is-bad" : "");
  setDot("dot-edit", p.edit_file ? "is-ok" : p.subtitle_file ? "is-run" : "");

  const audio = $("audio-player");
  if (p.audio_url) {
    audio.hidden = false;
    audio.src = p.audio_url + "?t=" + Date.now();
  } else {
    audio.hidden = true;
    audio.removeAttribute("src");
  }
  const video = $("video-player");
  if (p.video_url) {
    video.hidden = false;
    video.src = p.video_url + "?t=" + Date.now();
  } else {
    video.hidden = true;
    video.removeAttribute("src");
  }
  if (p.audio_file && p.audio_duration) setStatus("status-tts", `已生成（${p.audio_duration} 秒）`, "ok");
  else setStatus("status-tts", "");

  if (p.video_file) {
    setStatus("status-video", "成片已生成", "ok");
    $("video-progress").style.width = "100%";
  } else if (p.video_status === "running") {
    setStatus("status-video", "视频生成中…", "warn");
  } else {
    setStatus("status-video", "");
    $("video-progress").style.width = "0%";
  }
  if (p.id) $("video-prompt").value = "";
  if ($("video-prompt-extra") && p.id) $("video-prompt-extra").value = p.video_prompt_extra || "";
  if (p.id) $("rewrite-style").value = state.settings.rewrite_style || "natural";
  // 音色下拉也回显该项目的配音音色（列表里存在才切，避免删过的音色把下拉清空）
  const vsel = $("voice-select");
  if (vsel && p.voice_id && Array.from(vsel.options).some((o) => o.value === p.voice_id)) vsel.value = p.voice_id;
  /* ---- 成片剪辑 ---- */
  const eplayer = $("edit-player");
  if (p.edit_url) {
    eplayer.hidden = false;
    eplayer.src = p.edit_url + "?t=" + Date.now();
  } else {
    eplayer.hidden = true;
    eplayer.removeAttribute("src");
  }
  let subCount = 0;
  try { subCount = (JSON.parse(p.subtitle_json || "[]") || []).length; } catch { subCount = 0; }
  if (p.edit_file) setStatus("status-edit", "剪辑成片已生成，可点上方 ▶ 预览", "ok");
  else setStatus("status-edit", "");
  if (subCount) setStatus("status-subtitle", `已生成 ${subCount} 条字幕`, "ok");
  else setStatus("status-subtitle", "");
  fillEditControls(p.edit_style);
  let jy = null;
  try { jy = p.jy_export ? JSON.parse(p.jy_export) : null; } catch { jy = null; }
  if (jy && jy.bundle) {
    setStatus("status-jy", "导入包已导出（手动导入剪映）", "ok");
    if (jy.guide) $("jy-hint").textContent = jy.guide;
  } else {
    setStatus("status-jy", "");
  }
  const remOut = (p.outputs || []).find((o) => o.source === "remotion");
  if (remOut) {
    setStatus("status-remotion-edit", `Remotion 精剪版已生成${remOut.is_final ? "（当前最终成品）" : ""} · ${Number(remOut.duration || 0).toFixed(1)} 秒 · 可在下方 ▶ 预览`, "ok");
  } else {
    setStatus("status-remotion-edit", "");
  }
  if (Array.isArray(p.materials)) renderMaterials(p.materials);
  renderBgmOptions();
  if (Array.isArray(p.outputs)) renderOutputs(p.outputs);
}

const EDIT_FIELDS = [
  ["sub_font", "sub-font"], ["sub_size", "sub-size"], ["sub_color", "sub-color"],
  ["sub_outline_color", "sub-outline-color"], ["sub_outline_w", "sub-outline-w"],
  ["sub_x", "sub-x"], ["sub_y", "sub-y"], ["max_chars", "sub-max-chars"],
  ["title_size", "title-size"], ["title_color", "title-color"],
  ["title_outline_color", "title-outline-color"], ["title_outline_w", "title-outline-w"],
  ["title_x", "title-x"], ["title_y", "title-y"],
];

function fillEditControls(styleStr) {
  let st = {};
  try { st = styleStr ? JSON.parse(styleStr) : {}; } catch { st = {}; }
  for (const [key, elId] of EDIT_FIELDS) {
    if (st[key] === undefined || st[key] === null) continue;
    const el = $(elId);
    if (el) el.value = String(st[key]);
  }
  if (st.sub_enabled !== undefined) $("sub-enabled").checked = !!st.sub_enabled;
  if (st.title_enabled !== undefined) $("title-enabled").checked = !!st.title_enabled;
}

function readEditControls() {
  const num = (id, d) => { const v = Number($(id).value); return Number.isFinite(v) ? v : d; };
  return {
    font: $("sub-font").value,
    sub_enabled: $("sub-enabled").checked,
    sub_size: num("sub-size", 58),
    sub_color: $("sub-color").value,
    sub_outline_color: $("sub-outline-color").value,
    sub_outline_w: num("sub-outline-w", 3),
    sub_x: num("sub-x", 50),
    sub_y: num("sub-y", 72),
    max_chars: num("sub-max-chars", 14),
    title_enabled: $("title-enabled").checked,
    title_text: $("edit-title-text").value || "",
    title_size: num("title-size", 70),
    title_color: $("title-color").value,
    title_outline_color: $("title-outline-color").value,
    title_outline_w: num("title-outline-w", 3),
    title_x: num("title-x", 50),
    title_y: num("title-y", 15),
  };
}

function updateStats(p) {
  const chars = Number(p.copy_chars || 0);
  const dur = Number(p.est_duration || 0);
  const cost = Number(p.est_cost || 0);
  const line = chars
    ? `当前文案 ${chars} 字 · 预计口播 ${dur} 秒 · 数字人视频约 ¥${cost.toFixed(2)}（约 ${Math.max(1, Math.round(dur * 0.55))} 分钟）`
    : "";
  $("copy-stats").textContent = line;
  $("tts-stats").textContent = line ? `按当前文案：预计 ${dur} 秒` : "";
  $("video-stats").textContent = line
    ? `按当前配音：${dur ? "约 " + dur + " 秒" : ""}，视频约 ¥${cost.toFixed(2)}，耗时约 ${Math.max(1, Math.round(dur * 0.55))} 分钟（每 10 秒约 5 分钟）`
    : "";
}

async function saveField(fields, okMsg) {
  if (!state.project) { toast("请先新建项目", "bad"); return; }
  const out = await call("update_project", { id: state.project.id, ...fields });
  state.project = out.data.project;
  renderProject();
  if (okMsg) toast(okMsg, "ok");
  await loadProjects(state.project.id);
}

/* ------------------------------------------------------------------ 问 AI（宿主 Composer 桥）
 * 把「功能点上下文 + 用户写的要求」用宿主 extension:ask-ai 消息送进对话输入框：
 * 宿主负责补 /ext:talk_studio 并画上下文芯片；用户回车发送后，对话里的 AI 拿到上下文，
 * 可以直接调本插件工具（改文案 / 起标题 / 改镜头提示词）精确介入。 */
function _askClip(s, n) {
  s = String(s == null ? "" : s).trim();
  if (!s) return "";
  return s.length > n ? s.slice(0, n) + "…" : s;
}

function _askTitle(p) {
  return "#" + p.id + " " + _askClip(p.title || "未命名项目", 16);
}

function askAi(wraps, text, statusId) {
  try {
    window.parent.postMessage({ type: "extension:ask-ai", plugin: PLUGIN, text: text || "", wraps }, "*");
  } catch (e) { /* ignore */ }
  if (statusId) setStatus(statusId, "已送进对话输入框 → 回车发送，AI 就会接手", "ok");
  toast("已送进对话输入框：补一句后回车发送，AI 就能精确介入", "ok");
}

/* 第2步 文案改写 / 去 AI 味 */
function askAiCopy() {
  const p = state.project;
  if (!p) { toast("请先打开一个项目", "bad"); return; }
  const req = ($("rewrite-extra").value || "").trim();
  const sel = $("rewrite-style");
  const styleV = sel.value || "natural";
  const styleTxt = sel.selectedOptions && sel.selectedOptions[0] ? sel.selectedOptions[0].textContent : styleV;
  const body = [
    "【口播工作台 · 文案改写上下文】",
    "项目: " + _askTitle(p),
    "改写风格: " + styleV + "（" + styleTxt + "）",
    "语气标记【】: " + ($("rewrite-markers").checked ? "开" : "关"),
    "",
    "原文案 source_text:",
    _askClip($("source-text").value || p.source_text || "（空）", 3000) || "（空）",
    "",
    "当前文案 copy_text（输入框里的最新内容）:",
    _askClip($("copy-text").value || p.copy_text || "（空）", 3000) || "（空）",
    "",
    "用户补充要求: " + (req || "（未填，按你的判断来）"),
  ].join("\n");
  askAi([{ label: "文案改写 · " + _askTitle(p), body }],
    req ? ("请按这个要求帮我改文案：" + req) : "请帮我把这个项目的文案再改好一点，改完直接保存",
    "status-ask-rewrite");
}

/* 第3步 标题话题 */
function askAiTitles() {
  const p = state.project;
  if (!p) { toast("请先打开一个项目", "bad"); return; }
  const req = ($("titles-extra").value || "").trim();
  const body = [
    "【口播工作台 · 标题话题上下文】",
    "项目: " + _askTitle(p),
    "",
    "口播文案:",
    _askClip($("copy-text").value || p.copy_text || p.source_text || "（空）", 2000) || "（空）",
    "",
    "当前标题候选:",
    _askClip($("title-text").value || "（空）", 600) || "（空）",
    "当前话题:",
    _askClip($("topics-text").value || "（空）", 400) || "（空）",
    "",
    "用户补充要求: " + (req || "（未填，按你的判断来）"),
  ].join("\n");
  askAi([{ label: "标题话题 · " + _askTitle(p), body }],
    req ? ("请按这个要求帮我起标题和话题：" + req) : "请帮我给这个项目重新起标题和话题，改完直接保存",
    "status-ask-titles");
}

/* 第5步 镜头提示词 */
function askAiVideoPrompt() {
  const p = state.project;
  if (!p) { toast("请先打开一个项目", "bad"); return; }
  const req = ($("video-prompt-extra").value || "").trim();
  const avSel = $("avatar-select");
  const avTxt = avSel && avSel.selectedOptions && avSel.selectedOptions[0] ? avSel.selectedOptions[0].textContent : "";
  const s = state.settings || {};
  const body = [
    "【口播工作台 · 镜头提示词上下文】",
    "项目: " + _askTitle(p),
    "数字人形象: " + (avTxt || "（未选）"),
    "画面比例: " + (s.rh_aspect || "9:16"),
    "场景图: " + (s.scene_file ? s.scene_file : "无（背景用人物图自带环境）"),
    "",
    "口播文案（前 400 字）:",
    _askClip($("copy-text").value || p.copy_text || p.source_text || "（空）", 400) || "（空）",
    "",
    "当前镜头提示词（输入框里的内容）:",
    _askClip($("video-prompt").value || "（空，还没生成）", 1500) || "（空，还没生成）",
    "",
    "用户补充要求: " + (req || "（未填，按你的判断来）"),
  ].join("\n");
  askAi([{ label: "镜头提示词 · " + _askTitle(p), body }],
    req ? ("请按这个要求帮我改镜头提示词：" + req) : "请帮我优化这个项目的镜头提示词",
    "status-ask-prompt");
}

/* ------------------------------------------------------------------ 配音 / 形象下拉 */

async function loadVoices() {
  const out = await call("list_voices");
  state.voices = (out.data && out.data.items) || [];
  const sel = $("voice-select");
  sel.innerHTML = "";
  if (!state.voices.length) {
    const opt = document.createElement("option");
    opt.value = "";
    opt.textContent = "（尚无参考音频，请到「素材库」上传）";
    sel.appendChild(opt);
  }
  for (const v of state.voices) {
    const opt = document.createElement("option");
    opt.value = v.voice_id;
    opt.textContent = v.name + (v.is_default ? "（默认）" : "");
    sel.appendChild(opt);
  }
  const want = state.project && state.project.voice_id;
  if (want && Array.from(sel.options).some((o) => o.value === want)) sel.value = want;
  renderVoiceCards();
}

function renderVoiceCards() {
  const box = $("voice-list");
  box.innerHTML = "";
  if (!state.voices.length) {
    box.innerHTML = '<div class="empty">还没有参考音频。上传一段清晰人声（15~60 秒）登记为参考音频。</div>';
    return;
  }
  for (const v of state.voices) {
    const card = document.createElement("div");
    card.className = "card" + (v.is_default ? " is-default" : "");
    card.innerHTML = `
      <div class="card__title">${escapeHtml(v.name)} ${v.is_default ? '<span class="badge">默认</span>' : ""}</div>
      <div class="card__meta">${escapeHtml(v.voice_id)}</div>
      <div class="card__meta">模型 ${escapeHtml(v.model || "")}</div>
      <audio controls preload="none" ${v.ref_audio_url ? `src="${escapeAttr(v.ref_audio_url)}"` : ""}></audio>
      <div class="card__actions">
        <button class="btn btn--sm" data-voice-preview="${v.id}">试听</button>
        ${v.is_default ? "" : `<button class="btn btn--sm" data-voice-default="${v.id}">设为默认</button>`}
        <button class="btn btn--sm btn--ghost" data-voice-del="${v.id}">删除</button>
      </div>`;
    box.appendChild(card);
  }
}

async function loadAvatars() {
  const out = await call("list_avatars");
  state.avatars = (out.data && out.data.items) || [];
  const sel = $("avatar-select");
  sel.innerHTML = "";
  if (!state.avatars.length) {
    const opt = document.createElement("option");
    opt.value = "";
    opt.textContent = "（尚无形象，请到「素材库」添加）";
    sel.appendChild(opt);
  }
  for (const a of state.avatars) {
    const opt = document.createElement("option");
    opt.value = String(a.id);
    opt.textContent = a.name + (a.is_default ? "（默认）" : "") + ` ${a.width}×${a.height}`;
    sel.appendChild(opt);
  }
  if (state.project && state.project.avatar_id) sel.value = String(state.project.avatar_id);
  renderAvatarCards();
}

function renderAvatarCards() {
  const box = $("avatar-list");
  box.innerHTML = "";
  if (!state.avatars.length) {
    box.innerHTML = '<div class="empty">还没有数字人形象。上传一张正面人物图。</div>';
    return;
  }
  for (const a of state.avatars) {
    const card = document.createElement("div");
    card.className = "card" + (a.is_default ? " is-default" : "");
    card.innerHTML = `
      <div class="card__title">${escapeHtml(a.name)} ${a.is_default ? '<span class="badge">默认</span>' : ""}</div>
      ${a.image_url ? `<img class="card__img" src="${escapeAttr(a.image_url)}" alt="" />` : ""}
      <div class="card__meta">${a.width}×${a.height}</div>
      <div class="card__actions">
        ${a.is_default ? "" : `<button class="btn btn--sm" data-avatar-default="${a.id}">设为默认</button>`}
        <button class="btn btn--sm btn--ghost" data-avatar-del="${a.id}">删除</button>
      </div>`;
    box.appendChild(card);
  }
}

function escapeHtml(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
function escapeAttr(s) { return escapeHtml(s); }

/* ------------------------------------------------------------------ 视频轮询 */

function stopVideoPolling() {
  if (state.videoTimer) clearInterval(state.videoTimer);
  state.videoTimer = null;
}

function startVideoPolling() {
  stopVideoPolling();
  const tick = async () => {
    if (!state.project) { stopVideoPolling(); return; }
    try {
      const out = await call("video_status", { id: state.project.id });
      const d = out.data || {};
      const p = d.project || {};
      state.project = p;
      if (d.state === "done") {
        stopVideoPolling();
        renderProject();
        toast("成片已生成", "ok");
        await loadProjects(p.id);
        void loadTasks();
        return;
      }
      if (out.ok === false) {
        stopVideoPolling();
        setStatus("status-video", (out.error && out.error.message) || "视频生成失败", "bad");
        setDot("dot-video", "is-bad");
        renderProject();
        return;
      }
      const bar = $("video-progress");
      const pct = typeof d.pct === "number" ? d.pct : (parseFloat(bar.style.width) || 0);
      bar.style.width = Math.max(pct, Math.min(95, (parseFloat(bar.style.width) || 0))) + "%";
      setStatus("status-video", d.total && d.done !== undefined ? `视频生成中（${d.done}/${d.total} 段完成）` : "视频生成中（约 5 分钟）", "warn");
      setDot("dot-video", "is-run");
    } catch (err) {
      setStatus("status-video", "查询进度失败，稍后重试：" + String(err.message || err), "warn");
    }
  };
  void tick();
  state.videoTimer = setInterval(tick, 6000);
}

/* ------------------------------------------------------------------ 任务 / 设置 */

const STEP_LABEL = { extract: "提取文案", rewrite: "文案改写", titles: "标题话题", tts: "配音", video: "数字人视频", auto_edit: "自动剪辑", remotion: "Remotion 精剪", apply_edit: "剪辑成片", jianying: "剪映导入包", import_output: "同步外部成片", qa: "质检" };
const STATUS_LABEL = { success: "成功", failed: "失败", running: "进行中" };

async function loadTasks() {
  try {
    const out = await call("list_tasks", { limit: 60 });
    const rows = (out.data && out.data.items) || [];
    const tb = $("task-rows");
    tb.innerHTML = "";
    if (!rows.length) {
      tb.innerHTML = '<tr><td colspan="5">还没有任务记录</td></tr>';
      return;
    }
    for (const r of rows) {
      const tr = document.createElement("tr");
      const cls = r.status === "success" ? "st-ok" : r.status === "failed" ? "st-bad" : "st-run";
      tr.innerHTML = `<td>${escapeHtml(r.started_at)}</td><td>#${r.project_id ?? ""}</td>
        <td>${escapeHtml(STEP_LABEL[r.step] || r.step)}</td>
        <td class="${cls}">${escapeHtml(STATUS_LABEL[r.status] || r.status)}</td>
        <td>${escapeHtml(r.message || "")}</td>`;
      tb.appendChild(tr);
    }
  } catch (err) {
    toast(String(err.message || err), "bad");
  }
}

async function loadSettings() {
  try {
    const out = await call("get_settings");
    const s = (out.data && out.data.settings) || {};
    state.settings = s;
    if ($("set-illustrate-provider")) $("set-illustrate-provider").value = s.illustrate_provider || "none";
    if ($("set-rh-t2i-app-id")) $("set-rh-t2i-app-id").value = s.rh_t2i_app_id || "";
    if ($("set-video-engine")) $("set-video-engine").value = s.video_engine || "happywan";
    if ($("set-comfyui-url")) $("set-comfyui-url").value = s.comfyui_url || "http://127.0.0.1:8188";
    if ($("set-local-crop-x")) $("set-local-crop-x").value = s.local_dh_crop_x || "0.5";
    if ($("set-local-vram")) $("set-local-vram").value = s.local_dh_vram || "auto";
    if ($("set-local-chunk")) $("set-local-chunk").value = s.local_dh_chunk_sec || "10";
    if ($("set-happywan-resolution")) $("set-happywan-resolution").value = s.happywan_resolution || "480p";
    if ($("set-happywan-chunk")) $("set-happywan-chunk").value = s.happywan_chunk_sec || "30";
    if ($("set-happywan-scene")) $("set-happywan-scene").value = s.happywan_scene || "";
    if ($("set-happywan-bgm")) $("set-happywan-bgm").value = s.happywan_bgm || "";
    if ($("set-happywan-sfx")) $("set-happywan-sfx").value = s.happywan_sfx || "";
    $("set-max-duration").value = s.max_duration || "0";
    $("set-rh-aspect").value = s.rh_aspect || "9:16 (Portrait Widescreen)";
    $("set-rh-megapixels").value = s.rh_megapixels || "1";
    $("rewrite-style").value = s.rewrite_style || "natural";
    if ($("out-export-dir")) $("out-export-dir").value = s.export_dir || "";
    setStatus("status-scene", s.scene_file ? `当前场景图：${s.scene_file}` : "未设置（用人物图背景）");
  } catch (err) {
    toast(String(err.message || err), "bad");
  }
}

/* ------------------------------------------------------------------ 事件绑定 */

function bind() {
  document.addEventListener("visibilitychange", () => {
    if (document.hidden || !state.project) return;
    const running = (state.project.shots || []).some((s) => s.state === "queued" || s.state === "running")
      || (state.project.segs || []).some((g) => g.state === "queued" || g.state === "running");
    if (!running) return;
    void (async () => {
      try {
        const out = await call("shot_status", { id: state.project.id });
        updateShotsInPlace(out.data || {});
      } catch { /* 前台立刻拉一次失败则交给后续轮询 */ }
      startSbPolling();
    })();
  });
  if ($("status-sb-video")) $("status-sb-video").addEventListener("click", () => {
    if (($("status-sb-video").textContent || "").indexOf("点击重试") >= 0) startSbPolling();
  });
  if ($("nav-task-badge")) $("nav-task-badge").addEventListener("click", (ev) => {
    ev.preventDefault();
    ev.stopPropagation();
    const side = $("ws-side");
    if (side) {
      side.hidden = false;
      side.classList.remove("is-collapsed");
      side.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }
  });
  if ($("ws-rail")) $("ws-rail").addEventListener("click", (ev) => {
    const t = ev.target;
    if (!(t instanceof HTMLElement)) return;
    if (t.closest("#btn-ws-cast")) {
      state.sbCastOpen = !state.sbCastOpen;
      applyStageVisibility();
      return;
    }
    const item = t.closest("[data-stage]");
    if (!item || !state.project) return;
    const stage = Number(item.getAttribute("data-stage"));
    const hint = stageGateHint(stage, state.project);
    if (hint) { toast(hint, "warn"); return; }
    state.sbStage = stage;
    applyStageVisibility();
  });
  if ($("btn-ws-next")) $("btn-ws-next").addEventListener("click", () => {
    const stage = Number(state.sbStage) || 1;
    if (stage === 1) {
      const images = ((state.project && state.project.materials) || []).filter((m) => m.kind === "image");
      const analyzed = images.filter((m) => m.analysis).length;
      if (!images.length) { $("sb-files") && $("sb-files").click(); return; }
      if (!analyzed) { $("btn-sb-analyze") && $("btn-sb-analyze").click(); return; }
      state.sbStage = 2; applyStageVisibility(); return;
    }
    if (stage === 2) { $("btn-sb-gen-script") && $("btn-sb-gen-script").click(); return; }
    if (stage === 3) { $("btn-sb-generate") && $("btn-sb-generate").click(); return; }
    if (state.project && state.project.edit_file) { $("btn-sb-qa") && $("btn-sb-qa").click(); return; }
    $("btn-sb-assemble") && $("btn-sb-assemble").click();
  });
  document.addEventListener("keydown", (ev) => {
    if (ev.key === "Escape" && $("sb-confirm") && !$("sb-confirm").hidden) {
      $("btn-sb-confirm-cancel") && $("btn-sb-confirm-cancel").click();
    }
  });

  /* ---- 首页：项目卡片 / 新建项目 ---- */
  $("btn-new-project").addEventListener("click", () => {
    const panel = $("new-project-panel");
    panel.hidden = !panel.hidden;
    if (!panel.hidden) $("new-project-title").focus();
  });

  $("btn-cancel-new").addEventListener("click", () => { $("new-project-panel").hidden = true; });

  /* ---- 问 AI：把上下文 + 要求送进对话输入框（宿主 extension:ask-ai） ---- */
  if ($("btn-ask-rewrite")) $("btn-ask-rewrite").addEventListener("click", askAiCopy);
  if ($("btn-ask-titles")) $("btn-ask-titles").addEventListener("click", askAiTitles);
  if ($("btn-ask-prompt")) $("btn-ask-prompt").addEventListener("click", askAiVideoPrompt);

  /* ---- 在对话里让 AI 改过项目后，重新读取最新内容 ---- */
  $("btn-reload-project").addEventListener("click", () => withBusy("btn-reload-project", async () => {
    if (!state.project) { toast("请先打开一个项目", "bad"); return; }
    await openProject(state.project.id);
    toast("已重新读取项目最新内容", "ok");
  }));

  $("btn-refresh-projects").addEventListener("click", () => withBusy("btn-refresh-projects", async () => {
    await loadProjects();
    toast("项目列表已刷新", "ok");
  }));

  $("btn-back-home").addEventListener("click", () => withBusy("btn-back-home", async () => {
    stopVideoPolling();
    stopSbPolling();
    await loadProjects();
  }));

  $("btn-create-project").addEventListener("click", () => withBusy("btn-create-project", async () => {
    const title = $("new-project-title").value.trim();
    const source = $("new-project-source").value;
    const files = Array.from($("new-project-files").files || []);
    const names = [];
    for (let i = 0; i < files.length; i++) {
      setStatus("status-new-project", `上传素材 ${i + 1}/${files.length}：${files[i].name}…`, "warn");
      const up = await uploadPluginFile(files[i], 2560);
      names.push(up.filename);
    }
    setStatus("status-new-project", "创建项目中…", "warn");
    const mode = ($("new-project-mode") && $("new-project-mode").value) || "storyboard";
    const out = await call("create_project", { title, source_text: source, materials: names.map((n, i) => ({ file: n, name: files[i] ? files[i].name : n })), mode });
    $("new-project-title").value = "";
    $("new-project-source").value = "";
    $("new-project-files").value = "";
    if ($("new-project-mode")) $("new-project-mode").value = "storyboard";
    $("new-project-panel").hidden = true;
    setStatus("status-new-project", "");
    toast(`已创建项目「${(out.data.project && out.data.project.title) || ""}」`, "ok");
    await loadProjects(out.data.id);
  }));

  $("project-cards").addEventListener("click", (ev) => {
    const t = ev.target;
    if (!(t instanceof HTMLElement)) return;
    const del = t.getAttribute("data-del");
    if (del) {
      ev.stopPropagation();
      void withBusy(null, async () => {
        if (!confirm(`删除项目 #${del}？`)) return;
        await call("delete_project", { id: Number(del) });
        toast("已删除", "ok");
        await loadProjects();
      });
      return;
    }
    if (t.tagName === "VIDEO") return;
    const host = t.closest("[data-open]");
    const open = host && host.getAttribute("data-open");
    if (open) void withBusy(null, async () => { await loadProjects(Number(open)); });
  });

  /* ---- 项目素材 ---- */
  $("btn-add-material").addEventListener("click", () => withBusy("btn-add-material", async () => {
    if (!state.project) { toast("请先打开一个项目", "bad"); return; }
    const pid = state.project.id;
    const files = Array.from($("material-files").files || []);
    if (!files.length) { toast("请先选择要添加的素材", "bad"); return; }
    try {
      for (let i = 0; i < files.length; i++) {
        setStatus("status-material", `上传 ${i + 1}/${files.length}：${files[i].name}…`, "warn");
        const up = await uploadPluginFile(files[i], 2560);
        await call("add_material", { id: pid, file: up.filename, name: files[i].name });
      }
      $("material-files").value = "";
      setStatus("status-material", `已添加 ${files.length} 个素材`, "ok");
      toast("素材已加入项目", "ok");
      await openProject(pid);
    } catch (err) {
      setStatus("status-material", String(err.message || err), "bad");
      throw err;
    }
  }));

  $("material-list").addEventListener("click", (ev) => {
    const t = ev.target;
    if (!(t instanceof HTMLElement)) return;
    const mid = t.getAttribute("data-mat-del");
    if (!mid || !state.project) return;
    void withBusy(null, async () => {
      if (!confirm("删除这个素材记录？")) return;
      await call("delete_material", { id: state.project.id, material_id: Number(mid) });
      await openProject(state.project.id);
      toast("素材已删除", "ok");
    });
  });

  /* ---- 分镜：导入素材 / 素材分析 ---- */
  if ($("btn-sb-upload")) $("btn-sb-upload").addEventListener("click", () => withBusy("btn-sb-upload", async () => {
    if (!state.project) { toast("请先打开一个项目", "bad"); return; }
    const pid = state.project.id;
    const files = Array.from(($("sb-files") && $("sb-files").files) || []);
    if (!files.length) { toast("请先选择实拍照片", "bad"); return; }
    try {
      for (let i = 0; i < files.length; i++) {
        setStatus("status-sb-upload", `上传素材 ${i + 1}/${files.length}：${files[i].name}…`, "warn");
        const up = await uploadPluginFile(files[i], 2560);
        await call("add_material", { id: pid, file: up.filename, kind: "image", name: files[i].name });
      }
      if ($("sb-files")) $("sb-files").value = "";
      await openProject(pid);
      setStatus("status-sb-upload", `已加入 ${files.length} 张照片`, "ok");
    } catch (err) {
      setStatus("status-sb-upload", String(err.message || err), "bad");
      throw err;
    }
  }));

  if ($("sb-material-grid")) $("sb-material-grid").addEventListener("click", (ev) => {
    const t = ev.target;
    if (!(t instanceof HTMLElement)) return;
    const del = t.getAttribute("data-sb-mat-del");
    if (!del || !state.project) return;
    const pid = state.project.id;
    void withBusy(null, async () => {
      if (!confirm("删除这张素材？已生成的分镜脚本若引用它，需要改参考图")) return;
      await call("delete_material", { id: pid, material_id: Number(del) });
      await openProject(pid);
    });
  });

  /* ---- 分镜：角色 · 音色 · BGM（独立通道） ---- */
  if ($("btn-sb-char-upload")) $("btn-sb-char-upload").addEventListener("click", () => withBusy("btn-sb-char-upload", async () => {
    if (!state.project) { toast("请先打开一个项目", "bad"); return; }
    const pid = state.project.id;
    const files = Array.from(($("sb-char-files") && $("sb-char-files").files) || []);
    if (!files.length) { toast("请先选择角色图（四视图 / 形象照）", "bad"); return; }
    const cname = ($("sb-char-name") && $("sb-char-name").value.trim()) || "";
    try {
      for (let i = 0; i < files.length; i++) {
        setStatus("status-sb-char", `上传角色图 ${i + 1}/${files.length}：${files[i].name}…`, "warn");
        const up = await uploadPluginFile(files[i], 2560);
        const nm = cname || files[i].name.replace(/\.[^.]+$/, "");
        await call("add_material", { id: pid, file: up.filename, kind: "image", name: nm, channel: "character" });
      }
      if ($("sb-char-files")) $("sb-char-files").value = "";
      if ($("sb-char-name")) $("sb-char-name").value = "";
      await openProject(pid);
      setStatus("status-sb-char", `已上传 ${files.length} 张角色图`, "ok");
    } catch (err) {
      setStatus("status-sb-char", String(err.message || err), "bad");
      throw err;
    }
  }));

  if ($("btn-sb-voice-enroll")) $("btn-sb-voice-enroll").addEventListener("click", () => withBusy("btn-sb-voice-enroll", async () => {
    if (!state.project) { toast("请先打开一个项目", "bad"); return; }
    const f = (($("sb-voice-file") && $("sb-voice-file").files) || [])[0];
    if (!f) { toast("请先选择参考音频", "bad"); return; }
    const nm = ($("sb-voice-name") && $("sb-voice-name").value.trim()) || f.name.replace(/\.[^.]+$/, "");
    try {
      setStatus("status-sb-voice", `上传参考音频：${f.name}…`, "warn");
      const up = await uploadPluginFile(f, 0);
      setStatus("status-sb-voice", "正在登记参考音频…", "warn");
      const out = await call("enroll_voice", { name: nm, audio_file: up.filename });
      if ($("sb-voice-file")) $("sb-voice-file").value = "";
      if ($("sb-voice-name")) $("sb-voice-name").value = "";
      await loadVoices();
      await openProject(state.project.id);
      setStatus("status-sb-voice", out.summary || "参考音频已登记", "ok");
      toast(out.summary || "参考音频已登记", "ok");
    } catch (err) {
      setStatus("status-sb-voice", String(err.message || err), "bad");
      throw err;
    }
  }));

  if ($("btn-sb-bgm-upload")) $("btn-sb-bgm-upload").addEventListener("click", () => withBusy("btn-sb-bgm-upload", async () => {
    if (!state.project) { toast("请先打开一个项目", "bad"); return; }
    const pid = state.project.id;
    const f = (($("sb-bgm-file") && $("sb-bgm-file").files) || [])[0];
    if (!f) { toast("请先选择 BGM 音频", "bad"); return; }
    try {
      setStatus("status-sb-bgm", `上传 BGM：${f.name}…`, "warn");
      const up = await uploadPluginFile(f, 0);
      const out = await call("add_material", { id: pid, file: up.filename, kind: "audio", name: f.name, channel: "bgm" });
      const mid = out.data && out.data.id;
      if (mid) await call("set_storyboard_options", { id: pid, bgm_material_id: mid });
      if ($("sb-bgm-file")) $("sb-bgm-file").value = "";
      await openProject(pid);
      setStatus("status-sb-bgm", `已上传并设为成片 BGM：${f.name}`, "ok");
      toast("BGM 已上传并设为成片 BGM", "ok");
    } catch (err) {
      setStatus("status-sb-bgm", String(err.message || err), "bad");
      throw err;
    }
  }));

  if ($("sb-step-cast")) $("sb-step-cast").addEventListener("click", (ev) => {
    const t = ev.target;
    if (!(t instanceof HTMLElement) || !state.project) return;
    const pid = state.project.id;
    const del = t.getAttribute("data-sb-mat-del");
    if (del) {
      void withBusy(null, async () => {
        if (!confirm("删除这个素材？")) return;
        await call("delete_material", { id: pid, material_id: Number(del) });
        await openProject(pid);
      });
      return;
    }
    const use = t.getAttribute("data-sb-bgm-use");
    if (use) {
      void withBusy(null, async () => {
        await call("set_storyboard_options", { id: pid, bgm_material_id: Number(use) });
        await openProject(pid);
        toast("已设为成片 BGM", "ok");
      });
    }
  });

  if ($("sb-step-cast")) $("sb-step-cast").addEventListener("change", (ev) => {
    const t = ev.target;
    if (!(t instanceof HTMLElement) || !state.project) return;
    const mid = t.getAttribute("data-sb-char-voice");
    if (!mid) return;
    const pid = state.project.id;
    const vid = t.value || "";
    void (async () => {
      try {
        const out = await call("update_material", { id: pid, material_id: Number(mid), voice_id: vid });
        toast(out.summary || "已绑定参考音频", "ok");
        await openProject(pid);
      } catch (err) {
        toast(String(err.message || err), "bad");
      }
    })();
  });

  ["sb-opt-ref-voice", "sb-opt-bgm", "sb-opt-sfx"].forEach((oid) => {
    if (!$(oid)) return;
    $(oid).addEventListener("change", () => withBusy(null, async () => {
      if (!state.project) return;
      const pid = state.project.id;
      try {
        await call("set_storyboard_options", {
          id: pid,
          use_ref_voice: $("sb-opt-ref-voice").checked ? 1 : 0,
          gen_bgm: $("sb-opt-bgm").checked ? 1 : 0,
          gen_sfx: $("sb-opt-sfx").checked ? 1 : 0,
        });
        setStatus("status-sb-opts", "生成开关已保存（各段已存提示词已按新开关重建）", "ok");
        await openProject(pid);
      } catch (err) {
        setStatus("status-sb-opts", String(err.message || err), "bad");
      }
    }));
  });

  async function runSbAnalyze(force) {
    if (!state.project) { toast("请先打开一个项目", "bad"); return; }
    const pid = state.project.id;
    setStatus("status-sb-analyze", "AI 正在逐张分析素材…（每张约 4~10 秒）", "warn");
    try {
      const params = { id: pid };
      if (force) params.force = 1;
      const out = await call("analyze_materials", params);
      setStatus("status-sb-analyze", out.summary, "ok");
      toast(out.summary, "ok");
      await openProject(pid);
    } catch (err) {
      setStatus("status-sb-analyze", String(err.message || err), "bad");
      throw err;
    }
  }

  if ($("btn-sb-analyze")) $("btn-sb-analyze").addEventListener("click", () => withBusy("btn-sb-analyze", async () => {
    await runSbAnalyze(false);
  }));
  if ($("btn-sb-analyze-all")) $("btn-sb-analyze-all").addEventListener("click", () => withBusy("btn-sb-analyze-all", async () => {
    await runSbAnalyze(true);
  }));

  /* ---- 分镜：分镜脚本 / 按镜配音 ---- */
  if ($("btn-sb-gen-script")) $("btn-sb-gen-script").addEventListener("click", () => withBusy("btn-sb-gen-script", async () => {
    if (!state.project) { toast("请先打开一个项目", "bad"); return; }
    const pid = state.project.id;
    setStatus("status-sb-script", "AI 正在写分镜脚本…", "warn");
    try {
      const out = await call("gen_script", {
        id: pid,
        duration: Number($("sb-duration") && $("sb-duration").value) || 15,
        extra: ($("sb-script-extra") && $("sb-script-extra").value.trim()) || "",
        audience: ($("sb-audience") && $("sb-audience").value.trim()) || "",
        persona: ($("sb-persona") && $("sb-persona").value.trim()) || "",
        selling_point: ($("sb-selling") && $("sb-selling").value.trim()) || "",
      });
      toast(out.summary, "ok");
      setStatus("status-sb-script", out.summary, "ok");
      await openProject(pid);
    } catch (err) {
      setStatus("status-sb-script", String(err.message || err), "bad");
      throw err;
    }
  }));

  if ($("sb-shot-list")) $("sb-shot-list").addEventListener("click", (ev) => {
    const t = ev.target;
    if (!(t instanceof HTMLElement) || !state.project) return;
    const editBtn = t.closest("[data-sb-edit]");
    const cancelBtn = t.closest("[data-sb-cancel]");
    const saveBtn = t.closest("[data-sb-save]");
    const article = t.closest("article.sb-shot");
    if (editBtn && article) {
      const pane = article.querySelector(".sb-shot__edit");
      if (pane) pane.hidden = !pane.hidden;
      return;
    }
    if (cancelBtn && article) {
      const pane = article.querySelector(".sb-shot__edit");
      if (pane) pane.hidden = true;
      return;
    }
    if (!saveBtn || !article) return;
    const idx = Number(saveBtn.getAttribute("data-sb-save"));
    const shot = sbShots().find((s) => Number(s.idx) === idx);
    if (!shot) return;
    const pane = article.querySelector(".sb-shot__edit");
    if (!pane) return;
    const val = (name) => {
      const el = pane.querySelector(`[data-f="${name}"]`);
      return el ? String(el.value) : "";
    };
    const patch = {};
    const dialogue = val("dialogue");
    const action = val("action");
    const shotSize = val("shot_size");
    const camera = val("camera");
    const speaker = val("speaker");
    const dur = Number(val("dur"));
    const refs = val("ref_materials");
    if (dialogue !== String(shot.dialogue || "")) patch.dialogue = dialogue;
    if (action !== String(shot.action || "")) patch.action = action;
    if (shotSize !== String(shot.shot_size || "")) patch.shot_size = shotSize;
    if (camera !== String(shot.camera || "")) patch.camera = camera;
    if (speaker !== String(shot.speaker || "")) patch.speaker = speaker;
    if (dur !== Number(shot.dur)) patch.dur = dur;
    if (refs !== sbRefList(shot).join(", ")) patch.ref_materials = refs;
    if (!Object.keys(patch).length) { toast("没有改动"); return; }
    const pid = state.project.id;
    void (async () => {
      try {
        const out = await call("update_script", { id: pid, shot_idx: idx, patch });
        toast(out.summary, "ok");
        await openProject(pid);
      } catch (err) {
        toast(String(err.message || err), "bad");
      }
    })();
  });

  /* ---- 分镜：逐镜生成 / 拼接成片 / 质检 ---- */
  if ($("btn-sb-quote")) $("btn-sb-quote").addEventListener("click", () => withBusy("btn-sb-quote", async () => {
    if (!state.project) { toast("请先打开一个项目", "bad"); return; }
    const pid = state.project.id;
    const res = sbResolution();
    try {
      const out = await call("estimate_cost", { id: pid, resolution: res });
      const d = out.data || {};
      const segs = Array.isArray(d.segs) ? d.segs : sbSegs();
      const n = sbPendingCount(segs);
      const text = `待生成 ${n} 段 ≈ ¥${d.pending_cost} · 全部 ${segs.length} 段（共 ${d.total_sec} 秒）≈ ¥${d.total_cost}（HappyWan ${d.resolution || res}，${d.price_per_sec} 元/秒 · 每段 ≤30 秒）`;
      if ($("sb-quote")) $("sb-quote").textContent = text;
    } catch (err) {
      if ($("sb-quote")) $("sb-quote").textContent = String(err.message || err);
      throw err;
    }
  }));

  if ($("btn-sb-generate")) $("btn-sb-generate").addEventListener("click", () => withBusy("btn-sb-generate", async () => {
    if (!state.project) { toast("请先打开一个项目", "bad"); return; }
    const pid = state.project.id;
    const res = sbResolution();
    try {
      const quote = await call("estimate_cost", { id: pid, resolution: res });
      const d = quote.data || {};
      const segs = Array.isArray(d.segs) ? d.segs : sbSegs();
      const pend = segs.filter((g) => g.state !== "done");
      const n = pend.length;
      const secs = pend.reduce((a, g) => a + (Number(g.duration_opt) || 0), 0);
      if (!n) { toast("没有待生成的段（都已生成）；要重做请用段卡片上的「重做这一段」", "warn"); return; }
      const shotsN = (state.project.shots || []).length;
      const bal = state.env && state.env.rh_balance != null ? state.env.rh_balance : "—";
      const ok = await openSbConfirm(
        `${res} · ${d.total_sec || secs}s · ${n} 段 · ${shotsN} 镜 · 预计 ¥${d.pending_cost} · 约 5–10 分钟`,
        `余额 ¥${bal}`
      );
      if (!ok) return;
      setStatus("status-sb-video", `正在提交 ${n} 段…`, "warn");
      const out = await call("gen_shot_video", { id: pid, confirm: 1, resolution: res });
      setStatus("status-sb-video", out.summary, "ok");
      toast(out.summary, "ok");
      await openProject(pid);
      startSbPolling();
    } catch (err) {
      setStatus("status-sb-video", String(err.message || err), "bad");
      throw err;
    }
  }));

  if ($("btn-sb-refresh")) $("btn-sb-refresh").addEventListener("click", () => withBusy("btn-sb-refresh", async () => {
    if (!state.project) { toast("请先打开一个项目", "bad"); return; }
    const pid = state.project.id;
    try {
      const out = await call("shot_status", { id: pid });
      setStatus("status-sb-video", out.summary || "", (out.data && out.data.all_done) ? "ok" : "warn");
      updateShotsInPlace(out.data || {});
      if (out.data && out.data.all_done) renderSbFinal();
    } catch (err) {
      setStatus("status-sb-video", String(err.message || err), "bad");
      throw err;
    }
  }));

  if ($("sb-video-list")) $("sb-video-list").addEventListener("click", (ev) => {
    const t = ev.target;
    if (!(t instanceof HTMLElement) || !state.project) return;
    const pOpt = t.closest("[data-sb-prompt-opt]");
    if (pOpt) {
      const no = Number(pOpt.getAttribute("data-sb-prompt-opt"));
      void withBusy(null, async () => { await sbSegPromptAction(no, "optimize"); });
      return;
    }
    const pSave = t.closest("[data-sb-prompt-save]");
    if (pSave) {
      const no = Number(pSave.getAttribute("data-sb-prompt-save"));
      void withBusy(null, async () => { await sbSegPromptAction(no, "save"); });
      return;
    }
    const pBuild = t.closest("[data-sb-prompt-build]");
    if (pBuild) {
      const no = Number(pBuild.getAttribute("data-sb-prompt-build"));
      if (!confirm(`重建段 ${no} 的模板稿？会覆盖当前提示词。`)) return;
      void withBusy(null, async () => { await sbSegPromptAction(no, "build"); });
      return;
    }
    const btn = t.closest("[data-sb-regen]");
    if (!btn) return;
    const segno = Number(btn.getAttribute("data-sb-regen"));
    const pid = state.project.id;
    const res = sbResolution();
    const seg = sbSegs().find((g) => Number(g.seg_no) === segno);
    const secs = seg ? (Number(seg.duration_opt) || 0) : 0;
    void withBusy(null, async () => {
      let price = 0;
      try {
        const q = await call("estimate_cost", { id: pid, resolution: res });
        price = Number((q.data && q.data.price_per_sec) || 0);
      } catch { price = 0; }
      const est = price ? `≈ ¥${(secs * price).toFixed(2)}` : "";
      if (!confirm(`重做段 ${segno}（提交 ${secs} 秒，HappyWan ${res}）${est}？`)) return;
      const out = await call("gen_shot_video", { id: pid, seg_no: segno, confirm: 1, force: 1, resolution: res });
      toast(out.summary, "ok");
      const st = await call("shot_status", { id: pid });
      updateShotsInPlace(st.data || {});
      startSbPolling();
    });
  });

  if ($("sb-video-list")) $("sb-video-list").addEventListener("toggle", (ev) => {
    const d = ev.target;
    if (!(d instanceof HTMLElement) || !d.matches || !d.matches("details.sb-seg__prompt")) return;
    const no = Number(d.getAttribute("data-sb-prompt-details"));
    if (d.open) sbPromptOpen.add(no); else sbPromptOpen.delete(no);
    if (!d.open || !state.project) return;
    const ta = d.querySelector("[data-sb-prompt-text]");
    if (ta && !ta.value.trim()) void withBusy(null, async () => { await sbSegPromptAction(no, "build"); });
  }, true);

  if ($("btn-sb-assemble")) $("btn-sb-assemble").addEventListener("click", () => withBusy("btn-sb-assemble", async () => {
    if (!state.project) { toast("请先打开一个项目", "bad"); return; }
    const pid = state.project.id;
    try {
      const out = await call("assemble_storyboard", {
        id: pid,
        title_text: ($("sb-title-text") && $("sb-title-text").value.trim()) || "",
        ending_text: ($("sb-ending-text") && $("sb-ending-text").value.trim()) || "",
      });
      setStatus("status-sb-assemble", out.summary, "ok");
      toast(out.summary, "ok");
      await openProject(pid);
    } catch (err) {
      setStatus("status-sb-assemble", String(err.message || err), "bad");
      throw err;
    }
  }));

  if ($("btn-sb-qa")) $("btn-sb-qa").addEventListener("click", () => withBusy("btn-sb-qa", async () => {
    if (!state.project) { toast("请先打开一个项目", "bad"); return; }
    const pid = state.project.id;
    setStatus("status-sb-assemble", "质检中…（可能要 1~2 分钟）", "warn");
    try {
      const out = await call("qa_report", { id: pid });
      const report = (out.data && out.data.report) || {};
      fillSbQa(report);
      setStatus("status-sb-assemble", out.summary || sbQaText(report), "ok");
      toast(out.summary || "质检完成", "ok");
    } catch (err) {
      setStatus("status-sb-assemble", String(err.message || err), "bad");
      throw err;
    }
  }));

  /* ---- 成片版本 ---- */
  $("output-list").addEventListener("click", (ev) => {
    const t = ev.target;
    if (!(t instanceof HTMLElement) || !state.project) return;
    const fin = t.getAttribute("data-out-final");
    const del = t.getAttribute("data-out-del");
    const expId = t.getAttribute("data-out-export");
    const openId = t.getAttribute("data-out-open");
    if (expId) {
      void withBusy(null, async () => {
        setStatus("status-export", "另存中…", "warn");
        try {
          const out = await call("export_output", {
            id: state.project.id,
            output_id: Number(expId),
            dest: ($("out-export-dir") && $("out-export-dir").value.trim()) || "",
          });
          setStatus("status-export", out.summary || "已另存", "ok");
          toast(out.summary || "已另存", "ok");
        } catch (err) {
          setStatus("status-export", String(err.message || err), "bad");
        }
      });
      return;
    }
    if (openId) {
      void withBusy(null, async () => {
        try {
          const out = await call("open_output_dir", { id: state.project.id, output_id: Number(openId) });
          setStatus("status-export", out.summary || "已打开目录", "ok");
        } catch (err) {
          setStatus("status-export", String(err.message || err), "bad");
        }
      });
      return;
    }
    if (fin) {
      void withBusy(null, async () => {
        const out = await call("set_final_output", { id: state.project.id, output_id: Number(fin) });
        state.project = out.data.project;
        renderProject();
        renderOutputs(state.project.outputs || []);
        toast("已设为最终成品", "ok");
      });
    } else if (del) {
      void withBusy(null, async () => {
        if (!confirm("删除这个成片版本？")) return;
        const out = await call("delete_output", { id: state.project.id, output_id: Number(del) });
        state.project = out.data.project;
        renderProject();
        renderOutputs(state.project.outputs || []);
        toast("成片版本已删除", "ok");
      });
    }
  });

  $("btn-pick-export-dir").addEventListener("click", () => withBusy("btn-pick-export-dir", async () => {
    setStatus("status-export", "请在弹出的系统窗口里选择文件夹…", "warn");
    try {
      const out = await call("pick_folder", {
        title: "选择成片另存文件夹",
        initial: $("out-export-dir").value.trim() || "",
      });
      const path = (out.data && out.data.path) || "";
      if (path) {
        $("out-export-dir").value = path;
        setStatus("status-export", "已选择：" + path, "ok");
      } else {
        setStatus("status-export", "已取消", "");
      }
    } catch (err) {
      setStatus("status-export", String(err.message || err), "bad");
      throw err;
    }
  }));

  $("btn-export-final").addEventListener("click", () => withBusy("btn-export-final", async () => {
    if (!state.project) { toast("请先打开一个项目", "bad"); return; }
    setStatus("status-export", "另存中…", "warn");
    try {
      const out = await call("export_output", {
        id: state.project.id,
        dest: $("out-export-dir").value.trim(),
      });
      setStatus("status-export", out.summary || "已另存", "ok");
      toast(out.summary || "已另存", "ok");
    } catch (err) {
      setStatus("status-export", String(err.message || err), "bad");
      throw err;
    }
  }));

  $("btn-open-dir").addEventListener("click", () => withBusy("btn-open-dir", async () => {
    if (!state.project) { toast("请先打开一个项目", "bad"); return; }
    try {
      const out = await call("open_output_dir", { id: state.project.id });
      setStatus("status-export", out.summary || "已打开目录", "ok");
    } catch (err) {
      setStatus("status-export", String(err.message || err), "bad");
      throw err;
    }
  }));

  /* ---- 剪映成片同步回项目 ---- */
  $("btn-sync-jy-path").addEventListener("click", () => withBusy("btn-sync-jy-path", async () => {
    if (!state.project) { toast("请先打开一个项目", "bad"); return; }
    const path = $("jy-sync-path").value.trim();
    if (!path) { toast("请先粘贴外部成片的 mp4 路径", "bad"); return; }
    setStatus("status-sync", "正在同步成片…", "warn");
    try {
      const out = await call("import_output", { id: state.project.id, path, label: "剪映成片（手动）", kind: "jianying" });
      $("jy-sync-path").value = "";
      setStatus("status-sync", out.summary || "已同步", "ok");
      toast(out.summary || "已同步成片", "ok");
      await loadProjects(state.project.id);
    } catch (err) {
      setStatus("status-sync", String(err.message || err), "bad");
      throw err;
    }
  }));

  $("btn-sync-jy-file").addEventListener("click", () => withBusy("btn-sync-jy-file", async () => {
    if (!state.project) { toast("请先打开一个项目", "bad"); return; }
    const f = $("jy-sync-file").files;
    if (!f || !f.length) { toast("请先选择外部成片的视频文件", "bad"); return; }
    setStatus("status-sync", "上传视频…", "warn");
    try {
      const form = new FormData();
      form.append("file", f[0]);
      const up = await postForm(`/agent/extensions/${PLUGIN}/uploads`, form);
      setStatus("status-sync", "正在同步成片…", "warn");
      const out = await call("import_output", { id: state.project.id, path: up.filename, label: "剪映成片（手动）", kind: "jianying" });
      $("jy-sync-file").value = "";
      setStatus("status-sync", out.summary || "已同步", "ok");
      toast(out.summary || "已同步成片", "ok");
      await loadProjects(state.project.id);
    } catch (err) {
      setStatus("status-sync", String(err.message || err), "bad");
      throw err;
    }
  }));

  $("btn-delete-project").addEventListener("click", () => withBusy("btn-delete-project", async () => {
    if (!state.project) return;
    if (!confirm(`删除项目 #${state.project.id}？`)) return;
    await call("delete_project", { id: state.project.id });
    state.project = null;
    await loadProjects();
    toast("已删除", "ok");
  }));

  $("project-select").addEventListener("change", (ev) => {
    const v = ev.target.value;
    if (v) void openProject(Number(v));
  });

  $("btn-save-copy").addEventListener("click", () => withBusy("btn-save-copy", async () => {
    await saveField({ source_text: $("source-text").value }, "文案已保存");
    setStatus("status-copy", "已保存", "ok");
  }));

  $("btn-extract").addEventListener("click", () => withBusy("btn-extract", async () => {
    if (!state.project) { toast("请先新建项目", "bad"); return; }
    const link = $("source-link").value || "";
    if (!link.trim()) { toast("请先粘贴抖音分享链接或分享文案", "bad"); return; }
    setStatus("status-extract", "解析链接、下载视频并转写文案（约 10～40 秒）…", "warn");
    setDot("dot-copy", "is-run");
    try {
      const out = await call("extract_copy", { id: state.project.id, link });
      state.project = out.data.project;
      renderProject();
      setStatus("status-extract", out.summary || "已提取", "ok");
      await loadProjects(state.project.id);
      void loadTasks();
    } catch (err) {
      setDot("dot-copy", "is-bad");
      setStatus("status-extract", String(err.message || err), "bad");
      throw err;
    }
  }));

  $("btn-extract-file").addEventListener("click", () => withBusy("btn-extract-file", async () => {
    if (!state.project) { toast("请先新建项目", "bad"); return; }
    const f = $("source-file").files;
    if (!f || !f.length) { toast("请先选择本地视频或音频文件", "bad"); return; }
    setStatus("status-extract", "上传文件…", "warn");
    const form = new FormData();
    form.append("file", f[0]);
    const up = await postForm(`/agent/extensions/${PLUGIN}/uploads`, form);
    setStatus("status-extract", "转写文案（约 5～40 秒）…", "warn");
    setDot("dot-copy", "is-run");
    try {
      const out = await call("extract_copy_file", { id: state.project.id, file: up.filename });
      state.project = out.data.project;
      renderProject();
      setStatus("status-extract", out.summary || "已提取", "ok");
      $("source-file").value = "";
      await loadProjects(state.project.id);
      void loadTasks();
    } catch (err) {
      setDot("dot-copy", "is-bad");
      setStatus("status-extract", String(err.message || err), "bad");
      throw err;
    }
  }));

  $("btn-rewrite").addEventListener("click", () => withBusy("btn-rewrite", async () => {
    if (!state.project) { toast("请先新建项目", "bad"); return; }
    await call("update_project", { id: state.project.id, source_text: $("source-text").value });
    setStatus("status-rewrite", "大模型改写中…", "warn");
    setDot("dot-rewrite", "is-run");
    try {
      const out = await call("rewrite_copy", {
        id: state.project.id,
        style: $("rewrite-style").value || "natural",
        extra: $("rewrite-extra").value.trim(),
      });
      state.project = out.data.project;
      renderProject();
      setStatus("status-rewrite", out.summary || "已改写", "ok");
      await loadProjects(state.project.id);
      void loadTasks();
    } catch (err) {
      setDot("dot-rewrite", "is-bad");
      setStatus("status-rewrite", String(err.message || err), "bad");
      throw err;
    }
  }));

  $("btn-humanize").addEventListener("click", () => withBusy("btn-humanize", async () => {
    if (!state.project) { toast("请先新建项目", "bad"); return; }
    await call("update_project", { id: state.project.id, copy_text: $("copy-text").value });
    setStatus("status-rewrite", "去 AI 味润色中…", "warn");
    setDot("dot-rewrite", "is-run");
    try {
      const out = await call("humanize_copy", { id: state.project.id, extra: $("rewrite-extra").value.trim() });
      state.project = out.data.project;
      renderProject();
      setStatus("status-rewrite", out.summary || "去 AI 味完成", "ok");
      await loadProjects(state.project.id);
      void loadTasks();
    } catch (err) {
      setDot("dot-rewrite", "is-bad");
      setStatus("status-rewrite", String(err.message || err), "bad");
      throw err;
    }
  }));

  $("btn-save-rewrite").addEventListener("click", () => withBusy("btn-save-rewrite", async () => {
    await saveField({ copy_text: $("copy-text").value, status: "copy" }, "文案已保存");
    setStatus("status-rewrite", "已保存", "ok");
  }));

  $("btn-titles").addEventListener("click", () => withBusy("btn-titles", async () => {
    if (!state.project) { toast("请先新建项目", "bad"); return; }
    await call("update_project", { id: state.project.id, copy_text: $("copy-text").value });
    setStatus("status-titles", "生成中…", "warn");
    setDot("dot-titles", "is-run");
    try {
      const out = await call("gen_titles", { id: state.project.id, extra: $("titles-extra").value.trim() });
      state.project = out.data.project;
      renderProject();
      setStatus("status-titles", out.summary || "已生成", "ok");
      await loadProjects(state.project.id);
      void loadTasks();
    } catch (err) {
      setDot("dot-titles", "is-bad");
      setStatus("status-titles", String(err.message || err), "bad");
      throw err;
    }
  }));

  $("btn-save-titles").addEventListener("click", () => withBusy("btn-save-titles", async () => {
    await saveField({ title_text: $("title-text").value, topics: $("topics-text").value }, "标题话题已保存");
    setStatus("status-titles", "已保存", "ok");
  }));

  $("btn-gen-prompt").addEventListener("click", () => withBusy("btn-gen-prompt", async () => {
    if (!state.project) { toast("请先新建项目", "bad"); return; }
    const extra = $("video-prompt-extra").value.trim();
    setStatus("status-prompt", extra ? "LLM 正在按项目信息 + 你的补充要求生成镜头提示词…" : "LLM 正在按项目信息生成镜头提示词…", "warn");
    try {
      // 补充要求先存进项目（下次打开还在；生成视频自动出提示词时也会带上）
      if ((state.project.video_prompt_extra || "") !== extra) {
        await call("update_project", { id: state.project.id, video_prompt_extra: extra });
        state.project.video_prompt_extra = extra;
      }
      const out = await call("gen_video_prompt", { id: state.project.id, extra });
      const text = (out.data && out.data.prompt) || "";
      if (text) $("video-prompt").value = text;
      setStatus("status-prompt", "已生成，可以改完再生成视频（或清空让系统自动生成）", "ok");
    } catch (err) {
      setStatus("status-prompt", String(err.message || err), "bad");
      throw err;
    }
  }));

  $("btn-video").addEventListener("click", () => withBusy("btn-video", async () => {
    if (!state.project) { toast("请先新建项目", "bad"); return; }
    const avatarId = $("avatar-select").value;
    if (avatarId) await call("update_project", { id: state.project.id, avatar_id: Number(avatarId) });
    setStatus("status-video", "提交中…", "warn");
    try {
      // 手动点「生成视频」且没填镜头提示词：先用 LLM 按项目信息动态生成，填进输入框留档
      if (!$("video-prompt").value.trim()) {
        setStatus("status-video", "LLM 正在按项目信息生成镜头提示词…", "warn");
        try {
          const gp = await call("gen_video_prompt", { id: state.project.id, extra: $("video-prompt-extra").value.trim() });
          if (gp.data && gp.data.prompt) $("video-prompt").value = gp.data.prompt;
          setStatus("status-prompt", "已按项目信息自动生成镜头提示词", "ok");
        } catch { /* 生成失败就交给后端兜底 */ }
        setStatus("status-video", "提交中…", "warn");
      }
      const out = await call("gen_video", {
        id: state.project.id,
        prompt: $("video-prompt").value || "",
        prompt_extra: $("video-prompt-extra").value.trim(),
      });
      state.project = out.data.project;
      renderProject();
      setStatus("status-video", out.summary || "已提交", "warn");
      setDot("dot-video", "is-run");
      await loadProjects(state.project.id);
      startVideoPolling();
      void loadTasks();
    } catch (err) {
      setDot("dot-video", "is-bad");
      setStatus("status-video", String(err.message || err), "bad");
      throw err;
    }
  }));

  /* ---- 第6步 成片剪辑 ---- */
  $("btn-subtitle").addEventListener("click", () => withBusy("btn-subtitle", async () => {
    if (!state.project) { toast("请先新建项目", "bad"); return; }
    setStatus("status-subtitle", "正在对齐配音时间（约 5～20 秒）…", "warn");
    try {
      const out = await call("gen_subtitle", { id: state.project.id, max_chars: $("sub-max-chars").value });
      state.project = out.data.project;
      renderProject();
      toast(out.summary || "字幕已生成", "ok");
      await loadProjects(state.project.id);
    } catch (err) {
      setStatus("status-subtitle", String(err.message || err), "bad");
      throw err;
    }
  }));

  $("btn-apply-edit").addEventListener("click", () => withBusy("btn-apply-edit", async () => {
    if (!state.project) { toast("请先新建项目", "bad"); return; }
    if (!state.project.video_file) { toast("请先生成数字人视频", "bad"); return; }
    setStatus("status-edit", "正在烧制字幕和标题…", "warn");
    try {
      const out = await call("apply_edit", { id: state.project.id, ...readEditControls() });
      state.project = out.data.project;
      renderProject();
      setStatus("status-edit", out.summary || "剪辑成片已生成", "ok");
      toast(out.summary || "剪辑成片已生成", "ok");
      await loadProjects(state.project.id);
      const p = $("edit-player");
      if (!p.hidden) { try { p.currentTime = 0; void p.play(); } catch { /* ignore */ } }
      void loadTasks();
    } catch (err) {
      setStatus("status-edit", String(err.message || err), "bad");
      throw err;
    }
  }));

  $("btn-upload-bgm").addEventListener("click", () => withBusy("btn-upload-bgm", async () => {
    if (!state.project) { toast("请先打开一个项目", "bad"); return; }
    const f = $("auto-bgm-file").files;
    if (!f || !f.length) { toast("请先选择 BGM 音频文件", "bad"); return; }
    try {
      await uploadBgmAndSelect(f[0]);
      $("auto-bgm-file").value = "";
    } catch (err) {
      setStatus("status-bgm", String(err.message || err), "bad");
      throw err;
    }
  }));

  /* 选完 BGM 文件就自动上传 + 加进项目素材 + 选为 BGM（不用再点按钮） */
  $("auto-bgm-file").addEventListener("change", () => withBusy("btn-upload-bgm", async () => {
    if (!state.project) { toast("请先打开一个项目", "bad"); return; }
    const f = $("auto-bgm-file").files;
    if (!f || !f.length) return;
    try {
      await uploadBgmAndSelect(f[0]);
    } catch (err) {
      setStatus("status-bgm", String(err.message || err), "bad");
      throw err;
    } finally {
      $("auto-bgm-file").value = "";
    }
  }));

  /* 切换 BGM 下拉：写回项目 bgm_material_id，下次打开/一键出片都记得 */
  $("auto-bgm-select").addEventListener("change", () => {
    const p = state.project;
    if (!p) return;
    const v = $("auto-bgm-select").value || "";
    const mid = v.startsWith("m:") ? v.slice(2) : "";
    p.bgm_material_id = mid;
    const name = mid ? (Array.from($("auto-bgm-select").selectedOptions || []).map((o) => o.textContent.replace("（项目素材）", "")).join("") || ("素材 " + mid)) : "";
    setStatus("status-bgm", mid ? `BGM 已选：${name}` : "BGM：不加", "ok");
    call("update_project", { id: p.id, bgm_material_id: mid }).catch(() => {});
  });

  $("btn-auto-edit").addEventListener("click", () => withBusy("btn-auto-edit", async () => {
    if (!state.project) { toast("请先新建项目", "bad"); return; }
    if (!state.project.video_file) { toast("请先生成数字人视频", "bad"); return; }
    try {
      // 文件框里选了 BGM 但还没上传（或上传请求没发出去）：这里兜底先上传并选为 BGM
      const pend = $("auto-bgm-file").files;
      if (pend && pend.length) {
        await uploadBgmAndSelect(pend[0]);
        $("auto-bgm-file").value = "";
      }
    } catch (err) {
      setStatus("status-bgm", String(err.message || err), "bad");
      throw err;
    }
    const bgmVal = $("auto-bgm-select") ? $("auto-bgm-select").value || "" : "";
    setStatus("status-auto-edit", "自动剪辑中（收紧停顿 / 字幕对齐 / 合成，约 2-4 分钟）…", "warn");
    try {
      const c = readEditControls();
      const pauseMs = Number($("auto-pause-ms").value) || 320;
      const out = await call("auto_edit", {
        id: state.project.id,
        ending_text: $("auto-ending-text").value || "",
        title_text: c.title_text || "",
        pause_target: pauseMs / 1000,
        sub_font: c.font,
        sub_size: c.sub_size,
        sub_y: c.sub_y,
        title_size: c.title_size,
        bgm: bgmVal,
        label: "自动剪辑版",
        set_final: "1",
      });
      state.project = out.data.project;
      renderProject();
      const tl = (out.data && out.data.timeline) || {};
      const bgmNote = tl.bgm
        ? `；已混入 BGM：${tl.bgm}（音量 ${Math.round((Number(tl.bgm_vol) || 0) * 100)}%）`
        : "；未加 BGM（下拉选的是「不加 BGM」）";
      const okMsg = (out.summary || "自动剪辑完成") + bgmNote;
      setStatus("status-auto-edit", okMsg, "ok");
      toast(okMsg, "ok");
      await loadProjects(state.project.id);
      void loadTasks();
    } catch (err) {
      setStatus("status-auto-edit", String(err.message || err), "bad");
      throw err;
    }
  }));

  $("btn-remotion-edit").addEventListener("click", () => withBusy("btn-remotion-edit", async () => {
    if (!state.project) { toast("请先新建项目", "bad"); return; }
    if (!state.project.video_file) { toast("请先生成数字人视频", "bad"); return; }
    try {
      const pend = $("auto-bgm-file").files;
      if (pend && pend.length) {
        await uploadBgmAndSelect(pend[0]);
        $("auto-bgm-file").value = "";
      }
    } catch (err) {
      setStatus("status-bgm", String(err.message || err), "bad");
      throw err;
    }
    const bgmVal = $("auto-bgm-select") ? $("auto-bgm-select").value || "" : "";
    const c = readEditControls();
    setStatus("status-remotion-edit", "Remotion 精剪渲染中（逐帧渲染，53 秒片约 4 分钟，请别关页面）…", "warn");
    try {
      const out = await call("remotion_edit", {
        id: state.project.id,
        ending_text: $("auto-ending-text").value || "",
        title_text: c.title_text || "",
        bgm: bgmVal,
        label: "Remotion 精剪版",
        set_final: "1",
        ...c,
      });
      state.project = out.data.project;
      renderProject();
      const okMsg = out.summary || "Remotion 精剪完成";
      setStatus("status-remotion-edit", okMsg, "ok");
      toast(okMsg, "ok");
      await loadProjects(state.project.id);
      void loadTasks();
      const p = $("edit-player");
      if (!p.hidden) { try { p.currentTime = 0; void p.play(); } catch { /* ignore */ } }
    } catch (err) {
      setStatus("status-remotion-edit", String(err.message || err), "bad");
      throw err;
    }
  }));

  $("btn-export-jy").addEventListener("click", () => withBusy("btn-export-jy", async () => {
    if (!state.project) { toast("请先新建项目", "bad"); return; }
    if (!state.project.video_file) { toast("请先生成数字人视频", "bad"); return; }
    setStatus("status-jy", "正在导出剪映导入包…", "warn");
    try {
      const out = await call("export_to_jianying", { id: state.project.id });
      state.project = out.data.project;
      renderProject();
      setStatus("status-jy", "导入包已导出（手动导入剪映）", "ok");
      toast("已导出剪映导入包：点「打开导入包文件夹」，把素材拖进剪映自己剪", "ok");
      await loadProjects(state.project.id);
      void loadTasks();
    } catch (err) {
      setStatus("status-jy", String(err.message || err), "bad");
      throw err;
    }
  }));

  $("btn-open-jy-dir").addEventListener("click", () => withBusy("btn-open-jy-dir", async () => {
    if (!state.project) { toast("请先新建项目", "bad"); return; }
    let jy = null;
    try { jy = state.project.jy_export ? JSON.parse(state.project.jy_export) : null; } catch { jy = null; }
    if (!jy || !jy.bundle) { toast("请先点「导出到剪映」生成导入包", "bad"); return; }
    try {
      const out = await call("open_output_dir", { path: jy.bundle });
      setStatus("status-jy-copy", out.summary || "已打开导入包文件夹", "ok");
    } catch (err) {
      setStatus("status-jy-copy", String(err.message || err), "bad");
      throw err;
    }
  }));

  /* ---- 素材库 ---- */
  $("btn-enroll").addEventListener("click", () => withBusy("btn-enroll", async () => {
    const f = $("voice-file").files;
    if (!f || !f.length) { toast("请先选择参考音频", "bad"); return; }
    setStatus("status-enroll", "上传参考音频…", "warn");
    const up = await postForm(`/agent/extensions/${PLUGIN}/uploads`, (() => { const fm = new FormData(); fm.append("file", f[0]); return fm; })());
    setStatus("status-enroll", "正在登记参考音频…", "warn");
    const out = await call("enroll_voice", {
      name: $("voice-name").value || "",
      audio_file: up.filename,
      ref_text: $("voice-ref-text").value || "",
    });
    setStatus("status-enroll", out.summary || "参考音频已登记", "ok");
    $("voice-file").value = "";
    await loadVoices();
    await refreshEnv();
  }));

  $("btn-add-avatar").addEventListener("click", () => withBusy("btn-add-avatar", async () => {
    const f = $("avatar-file").files;
    if (!f || !f.length) { toast("请先选择人物图片", "bad"); return; }
    setStatus("status-avatar", "上传图片…", "warn");
    const up = await uploadPluginFile(f[0], 1600);
    const out = await call("add_avatar", {
      name: $("avatar-name").value || "",
      image_file: up.filename,
      width: $("avatar-width").value || 512,
      height: $("avatar-height").value || 768,
    });
    setStatus("status-avatar", out.summary || "已添加", "ok");
    $("avatar-file").value = "";
    await loadAvatars();
  }));

  $("voice-list").addEventListener("click", (ev) => {
    const t = ev.target;
    if (!(t instanceof HTMLElement)) return;
    const defId = t.getAttribute("data-voice-default");
    const delId = t.getAttribute("data-voice-del");
    const prevId = t.getAttribute("data-voice-preview");
    if (prevId) void withBusy(null, async () => {
      const card = t.closest(".card");
      const audio = card ? card.querySelector("audio") : null;
      try {
        const out = await call("voice_preview", { id: Number(prevId) });
        const url = (out.data && out.data.url) || "";
        if (!url || !audio) { toast("试听音频获取失败", "bad"); return; }
        audio.src = url + (url.includes("?") ? "&" : "?") + "t=" + Date.now();
        audio.hidden = false;
        try { await audio.play(); } catch { /* 自动播放被拦时用户可点播放条 */ }
      } catch (err) {
        toast(String(err.message || err), "bad");
      }
    });
    if (defId) void withBusy(null, async () => { await call("set_default_voice", { id: Number(defId) }); await loadVoices(); toast("已设为默认参考音频", "ok"); });
    if (delId) void withBusy(null, async () => {
      if (!confirm("删除这条参考音频记录？")) return;
      await call("delete_voice", { id: Number(delId) });
      await loadVoices();
    });
  });

  $("avatar-list").addEventListener("click", (ev) => {
    const t = ev.target;
    if (!(t instanceof HTMLElement)) return;
    const defId = t.getAttribute("data-avatar-default");
    const delId = t.getAttribute("data-avatar-del");
    if (defId) void withBusy(null, async () => { await call("set_default_avatar", { id: Number(defId) }); await loadAvatars(); toast("已设为默认形象", "ok"); });
    if (delId) void withBusy(null, async () => {
      if (!confirm("删除这个形象？")) return;
      await call("delete_avatar", { id: Number(delId) });
      await loadAvatars();
    });
  });

  $("btn-refresh-tasks").addEventListener("click", () => void loadTasks());

  $("btn-save-settings").addEventListener("click", () => withBusy("btn-save-settings", async () => {
    const out = await call("save_settings", {
      illustrate_provider: $("set-illustrate-provider") ? $("set-illustrate-provider").value : "",
      rh_t2i_app_id: $("set-rh-t2i-app-id") ? $("set-rh-t2i-app-id").value : "",
      video_engine: $("set-video-engine") ? $("set-video-engine").value : "",
      comfyui_url: $("set-comfyui-url") ? $("set-comfyui-url").value : "",
      local_dh_crop_x: $("set-local-crop-x") ? $("set-local-crop-x").value : "",
      local_dh_vram: $("set-local-vram") ? $("set-local-vram").value : "",
      local_dh_chunk_sec: $("set-local-chunk") ? $("set-local-chunk").value : "",
      happywan_resolution: $("set-happywan-resolution") ? $("set-happywan-resolution").value : "",
      happywan_chunk_sec: $("set-happywan-chunk") ? $("set-happywan-chunk").value : "",
      happywan_scene: $("set-happywan-scene") ? $("set-happywan-scene").value : "",
      happywan_bgm: $("set-happywan-bgm") ? $("set-happywan-bgm").value : "",
      happywan_sfx: $("set-happywan-sfx") ? $("set-happywan-sfx").value : "",
      max_duration: $("set-max-duration").value,
      rewrite_markers: $("rewrite-markers").checked ? "1" : "0",
      rewrite_style: $("rewrite-style").value,
      rh_aspect: $("set-rh-aspect").value,
      rh_megapixels: $("set-rh-megapixels").value,
    });
    state.settings = (out.data && out.data.settings) || {};
    setStatus("status-settings", "已保存", "ok");
    await refreshEnv();
  }));

  $("btn-upload-scene").addEventListener("click", () => withBusy("btn-upload-scene", async () => {
    const f = $("set-scene-file").files;
    if (!f || !f.length) { toast("请先选择场景图", "bad"); return; }
    setStatus("status-scene", "上传中…", "warn");
    const up = await uploadPluginFile(f[0], 1600);
    const out = await call("save_settings", { scene_file: up.filename });
    state.settings = (out.data && out.data.settings) || {};
    setStatus("status-scene", `当前场景图：${up.filename}`, "ok");
    toast("场景图已保存", "ok");
  }));

  $("btn-clear-scene").addEventListener("click", () => withBusy("btn-clear-scene", async () => {
    const out = await call("save_settings", { scene_file: "" });
    state.settings = (out.data && out.data.settings) || {};
    setStatus("status-scene", "未设置（用人物图背景）");
    toast("已清除场景图", "ok");
  }));
}

/* ------------------------------------------------------------------ 启动 */

async function boot() {
  bind();
  applyHash();
  await refreshEnv();
  try {
    const out = await call("get_settings");
    state.settings = (out.data && out.data.settings) || {};
  } catch { /* ignore */ }
  await loadVoices();
  await loadAvatars();
  await loadProjects();
}

void boot();
