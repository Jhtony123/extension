const PLUGIN = "talk_studio";
const PAGES = [
  { id: "workbench", hash: "#/workbench", default: true },
  { id: "assets", hash: "#/assets" },
  { id: "tasks", hash: "#/tasks" },
  { id: "settings", hash: "#/settings" },
];

const $ = (id) => document.getElementById(id);

/* 百炼 TTS 模型目录（与 services.TTS_MODEL_OPTIONS 保持一致；voice_id 与模型绑定） */
const TTS_MODELS = [
  ["cosyvoice-v3.5-plus", "CosyVoice v3.5 Plus（声音复刻 · 高保真）"],
  ["cosyvoice-v3.5-flash", "CosyVoice v3.5 Flash（声音复刻 · 快）"],
  ["cosyvoice-v3-plus", "CosyVoice v3 Plus"],
  ["cosyvoice-v3-flash", "CosyVoice v3 Flash"],
  ["cosyvoice-v2", "CosyVoice v2"],
  ["qwen-audio-3.1-tts-plus", "Qwen-Audio-TTS 3.1 Plus（百炼最新 · 声音复刻 · 高保真）"],
  ["qwen-audio-3.1-tts-flash", "Qwen-Audio-TTS 3.1 Flash（百炼最新 · 声音复刻 · 快）"],
  ["qwen-audio-3.0-tts-plus", "Qwen-Audio-TTS 3.0 Plus"],
  ["qwen-audio-3.0-tts-flash", "Qwen-Audio-TTS 3.0 Flash"],
];

function fillModelSelect(sel, cur) {
  if (!sel) return;
  const list = TTS_MODELS.slice();
  if (cur && !list.some(([v]) => v === cur)) list.unshift([cur, cur + "（当前值）"]);
  sel.innerHTML = "";
  for (const [v, label] of list) {
    const opt = document.createElement("option");
    opt.value = v;
    opt.textContent = label;
    sel.appendChild(opt);
  }
  if (cur) sel.value = cur;
}

/* 下拉框回填：当前值不在预设选项里时补一条「当前值」，避免保存把旧值改掉 */
function fillSelectWithValue(sel, cur) {
  if (!sel) return;
  if (cur && !Array.from(sel.options).some((o) => o.value === cur)) {
    const opt = document.createElement("option");
    opt.value = cur;
    opt.textContent = cur + "（当前值）";
    sel.appendChild(opt);
  }
  if (cur) sel.value = cur;
}

function fillModelSelects(cur) {
  fillModelSelect($("set-tts-model"), cur || "cosyvoice-v3.5-plus");
  fillModelSelect($("voice-model"), cur || "cosyvoice-v3.5-plus");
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
  view: "home",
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
    $("env-tts").className = "pill " + (d.dashscope_key ? "is-ok" : "is-bad");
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
        <div class="card__meta">#${p.id} · 文案 ${p.copy_chars || 0} 字 · 素材 ${p.materials_count || 0} · 成片 ${p.outputs_count || 0}${p.audio_file ? " · 已有配音" : ""}</div>
        <div class="card__meta">更新于 ${escapeHtml(p.updated_at || "")}</div>
        <div class="proj-card__actions">
          <button type="button" class="btn btn--sm btn--primary" data-open="${p.id}">进入编辑</button>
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
  const out = await call("get_project", { id });
  state.project = out.data.project;
  showWorkbenchView("editor");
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
    let media = '<div class="ico">🎬</div>';
    if (m.kind === "image") media = `<img src="${escapeAttr(m.url)}" alt="" loading="lazy" />`;
    else if (m.kind === "video") media = `<video src="${escapeAttr(m.url)}" controls preload="metadata" playsinline></video>`;
    else if (m.kind === "audio") media = '<div class="ico">🎵</div>';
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
          ${o.is_final ? "" : `<button type="button" class="btn btn--sm btn--primary" data-out-final="${o.id}">设为最终成品</button>`}
          <button type="button" class="btn btn--sm" data-out-export="${o.id}" title="另存到上面的文件夹">另存为</button>
          <button type="button" class="btn btn--sm" data-out-open="${o.id}" title="在资源管理器中打开所在目录">打开目录</button>
          <button type="button" class="btn btn--sm btn--ghost" data-out-del="${o.id}">删除</button>
        </div>
      </div>`;
    box.appendChild(el);
  }
}

function renderProject() {
  const p = state.project || {};
  $("source-text").value = p.source_text || "";
  $("source-link").value = p.source_url || "";
  $("source-meta").textContent = p.source_url ? "来源：已粘贴的分享链接" : "";
  $("copy-text").value = p.copy_text || p.source_text || "";
  updateStats(p);
  $("title-text").value = p.title_text || "";
  $("topics-text").value = p.topics || "";
  // 语速/语气：优先用该项目上次配音时的值（tts 成功后写回项目），没有才回落到全局设置默认
  if (p.id) $("speech-rate").value = p.tts_rate || state.settings.speech_rate || "1.0";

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
  if (p.id) $("tts-tone").value = p.tts_tone || state.settings.tts_tone || "none";
  // 音色下拉也回显该项目的配音音色（列表里存在才切，避免删过的音色把下拉清空）
  const vsel = $("voice-select");
  if (vsel && p.voice_id && Array.from(vsel.options).some((o) => o.value === p.voice_id)) vsel.value = p.voice_id;
  fillTtsModelOptions();

  /* ---- 第6步 成片剪辑 ---- */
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

function ttsModelFamily(m) {
  const s = String(m || "").trim().toLowerCase();
  if (s.startsWith("qwen")) return "qwen";
  if (s.startsWith("cosyvoice")) return "cosyvoice";
  return s;
}

/* 第4步「模型」下拉：按当前音色的家族列出可切换的合成模型（同家族共用一个克隆音色） */
function fillTtsModelOptions(prefer) {
  const sel = $("tts-model-select");
  if (!sel) return;
  const vsel = $("voice-select");
  const vid = vsel ? vsel.value : "";
  const v = (state.voices || []).find((x) => x.voice_id === vid);
  const voiceModel = (v && v.model) || state.settings.tts_model || "cosyvoice-v3.5-plus";
  const fam = ttsModelFamily(voiceModel);
  let list = TTS_MODELS.filter(([m]) => ttsModelFamily(m) === fam);
  if (!list.length) list = [[voiceModel, voiceModel]];
  const p = state.project || {};
  const has = (m) => !!m && list.some(([x]) => x === m);
  const want = has(prefer) ? prefer : has(p.tts_model) ? p.tts_model : has(voiceModel) ? voiceModel : list[0][0];
  sel.innerHTML = "";
  for (const [m, label] of list) {
    const opt = document.createElement("option");
    opt.value = m;
    opt.textContent = label;
    sel.appendChild(opt);
  }
  sel.value = want;
  updateTtsHint();
}

function updateTtsHint() {
  const el = $("tts-hint");
  if (!el) return;
  const msel = $("tts-model-select");
  const vsel = $("voice-select");
  const v = (state.voices || []).find((x) => x.voice_id === (vsel ? vsel.value : ""));
  const model = (msel && msel.value) || (v && v.model) || "";
  const isQwen = ttsModelFamily(model) === "qwen";
  el.textContent = isQwen
    ? "当前是 Qwen-Audio-TTS：整段一次合成（保留模型自己的语调、停顿与呼吸）。【】语气标记只对 CosyVoice 音色生效，Qwen 下会被忽略；语气用上面的「语气」下拉，语速用「语速」。模型可切换对比：Flash 更快，Plus 更稳。"
    : "文案里可写语气标记，配音会照做：【笑】【叹气】【停顿】【停顿500】【轻声】…【/轻声】【重音】…【/重音】【快】…【/快】【慢】…【/慢】";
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
    ? `按当前配音：${dur ? "约 " + dur + " 秒" : ""}，RunningHub 约 ¥${cost.toFixed(2)}，耗时约 ${Math.max(1, Math.round(dur * 0.55))} 分钟（每 10 秒约 5 分钟）`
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
    opt.textContent = "（尚无音色，请到「素材库」创建）";
    sel.appendChild(opt);
  }
  for (const v of state.voices) {
    const opt = document.createElement("option");
    opt.value = v.voice_id;
    opt.textContent = v.name + (v.model ? " · " + v.model : "") + (v.is_default ? "（默认）" : "");
    sel.appendChild(opt);
  }
  const want = state.project && state.project.voice_id;
  if (want && Array.from(sel.options).some((o) => o.value === want)) sel.value = want;
  fillTtsModelOptions();
  renderVoiceCards();
}

function renderVoiceCards() {
  const box = $("voice-list");
  box.innerHTML = "";
  if (!state.voices.length) {
    box.innerHTML = '<div class="empty">还没有音色。上传一段自己的录音创建第一个音色。</div>';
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
    fillSelectWithValue($("set-rh-app-id"), s.rh_app_id || "");
    fillModelSelect($("set-tts-model"), s.tts_model || "cosyvoice-v3.5-plus");
    fillModelSelect($("voice-model"), s.tts_model || "cosyvoice-v3.5-plus");
    if ($("set-illustrate-provider")) $("set-illustrate-provider").value = s.illustrate_provider || "none";
    if ($("set-rh-t2i-app-id")) $("set-rh-t2i-app-id").value = s.rh_t2i_app_id || "";
    if ($("set-video-engine")) $("set-video-engine").value = s.video_engine || "runninghub";
    if ($("set-comfyui-url")) $("set-comfyui-url").value = s.comfyui_url || "http://127.0.0.1:8188";
    if ($("set-local-crop-x")) $("set-local-crop-x").value = s.local_dh_crop_x || "0.5";
    if ($("set-local-vram")) $("set-local-vram").value = s.local_dh_vram || "auto";
    if ($("set-local-chunk")) $("set-local-chunk").value = s.local_dh_chunk_sec || "10";
    if ($("set-happywan-app-id")) $("set-happywan-app-id").value = s.happywan_app_id || "2136051583078191106";
    if ($("set-happywan-resolution")) $("set-happywan-resolution").value = s.happywan_resolution || "720p";
    if ($("set-happywan-chunk")) $("set-happywan-chunk").value = s.happywan_chunk_sec || "10";
    if ($("set-happywan-scene")) $("set-happywan-scene").value = s.happywan_scene || "";
    $("set-max-duration").value = s.max_duration || "0";
    $("set-speech-rate").value = s.speech_rate || "";
    $("set-tts-tone").value = s.tts_tone || "none";
    $("set-tts-pause-ms").value = s.tts_pause_ms || "450";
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
  /* ---- 首页：项目卡片 / 新建项目 ---- */
  $("btn-new-project").addEventListener("click", () => {
    const panel = $("new-project-panel");
    panel.hidden = !panel.hidden;
    if (!panel.hidden) $("new-project-title").focus();
  });

  $("btn-cancel-new").addEventListener("click", () => { $("new-project-panel").hidden = true; });

  if ($("voice-select")) $("voice-select").addEventListener("change", () => fillTtsModelOptions($("tts-model-select").value));
  if ($("tts-model-select")) $("tts-model-select").addEventListener("change", updateTtsHint);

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
    const out = await call("create_project", { title, source_text: source, materials: names.map((n, i) => ({ file: n, name: files[i] ? files[i].name : n })) });
    $("new-project-title").value = "";
    $("new-project-source").value = "";
    $("new-project-files").value = "";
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

  $("btn-run-to-voice").addEventListener("click", () => withBusy("btn-run-to-voice", async () => {
    if (!state.project) { toast("请先新建项目", "bad"); return; }
    const pid = state.project.id;
    await call("update_project", { id: pid, source_text: $("source-text").value });
    setStatus("status-rewrite", "① 改写文案…", "warn");
    setDot("dot-rewrite", "is-run");
    let out = await call("rewrite_copy", { id: pid, style: $("rewrite-style").value || "natural", extra: $("rewrite-extra").value.trim() });
    state.project = out.data.project;
    renderProject();
    setStatus("status-rewrite", "① 改写完成，去 AI 味…", "warn");
    out = await call("humanize_copy", { id: pid, extra: $("rewrite-extra").value.trim() });
    state.project = out.data.project;
    renderProject();
    setStatus("status-rewrite", "① " + (out.summary || "去 AI 味完成"), "ok");
    setStatus("status-titles", "② 生成标题话题…", "warn");
    setDot("dot-titles", "is-run");
    out = await call("gen_titles", { id: pid, extra: $("titles-extra").value.trim() });
    state.project = out.data.project;
    renderProject();
    setStatus("status-titles", "② " + (out.summary || "已生成"), "ok");
    setStatus("status-tts", "③ 合成配音…", "warn");
    setDot("dot-tts", "is-run");
    out = await call("tts", {
      id: pid,
      voice_id: $("voice-select").value || "",
      speech_rate: $("speech-rate").value || "1.0",
      tone: $("tts-tone").value || "natural",
      model: $("tts-model-select").value || "",
    });
    state.project = out.data.project;
    renderProject();
    setStatus("status-tts", "③ " + (out.summary || "配音完成"), "ok");
    await loadProjects(pid);
    void loadTasks();
    toast("已一键生成到配音，可以点「生成视频」", "ok");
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

  $("btn-tts").addEventListener("click", () => withBusy("btn-tts", async () => {
    if (!state.project) { toast("请先新建项目", "bad"); return; }
    await call("update_project", { id: state.project.id, copy_text: $("copy-text").value });
    setStatus("status-tts", "配音合成中…", "warn");
    setDot("dot-tts", "is-run");
    try {
      const out = await call("tts", {
        id: state.project.id,
        voice_id: $("voice-select").value || "",
        speech_rate: $("speech-rate").value || "1.0",
        tone: $("tts-tone").value || "natural",
        model: $("tts-model-select").value || "",
      });
      state.project = out.data.project;
      renderProject();
      setStatus("status-tts", out.summary || "配音完成", "ok");
      await loadProjects(state.project.id);
      void loadTasks();
    } catch (err) {
      setDot("dot-tts", "is-bad");
      setStatus("status-tts", String(err.message || err), "bad");
      throw err;
    }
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
    setStatus("status-enroll", "正在克隆音色（约 5～20 秒）…", "warn");
    const out = await call("enroll_voice", {
      name: $("voice-name").value || "",
      audio_file: up.filename,
      ref_text: $("voice-ref-text").value || "",
      model: $("voice-model") ? $("voice-model").value || "" : "",
    });
    setStatus("status-enroll", out.summary || "音色已创建", "ok");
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
        if (out.data && out.data.kind === "sample") toast(out.summary || "已合成试听", "ok");
      } catch (err) {
        toast(String(err.message || err), "bad");
      }
    });
    if (defId) void withBusy(null, async () => { await call("set_default_voice", { id: Number(defId) }); await loadVoices(); toast("已设为默认音色", "ok"); });
    if (delId) void withBusy(null, async () => {
      if (!confirm("删除这个音色记录？（不会删除百炼账户里的音色）")) return;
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
      rh_app_id: $("set-rh-app-id").value,
      tts_model: $("set-tts-model").value,
      illustrate_provider: $("set-illustrate-provider") ? $("set-illustrate-provider").value : "",
      rh_t2i_app_id: $("set-rh-t2i-app-id") ? $("set-rh-t2i-app-id").value : "",
      video_engine: $("set-video-engine") ? $("set-video-engine").value : "",
      comfyui_url: $("set-comfyui-url") ? $("set-comfyui-url").value : "",
      local_dh_crop_x: $("set-local-crop-x") ? $("set-local-crop-x").value : "",
      local_dh_vram: $("set-local-vram") ? $("set-local-vram").value : "",
      local_dh_chunk_sec: $("set-local-chunk") ? $("set-local-chunk").value : "",
      happywan_app_id: $("set-happywan-app-id") ? $("set-happywan-app-id").value : "",
      happywan_resolution: $("set-happywan-resolution") ? $("set-happywan-resolution").value : "",
      happywan_chunk_sec: $("set-happywan-chunk") ? $("set-happywan-chunk").value : "",
      happywan_scene: $("set-happywan-scene") ? $("set-happywan-scene").value : "",
      max_duration: $("set-max-duration").value,
      speech_rate: $("set-speech-rate").value,
      tts_tone: $("set-tts-tone").value,
      tts_pause_ms: $("set-tts-pause-ms").value,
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
  fillModelSelects(state.settings.tts_model);
  await loadVoices();
  await loadAvatars();
  await loadProjects();
}

void boot();
