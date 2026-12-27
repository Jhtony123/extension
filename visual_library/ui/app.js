const PLUGIN = "visual_library";
const PAGES = [
  { id: "home", title: "素材图鉴", hash: "#/home", default: true },
  { id: "mix", title: "混搭工作台", hash: "#/mix" },
  { id: "guide", title: "使用说明", hash: "#/guide" },
];
const CATEGORIES = ["视频类型", "带货视频", "风格", "运镜", "光照", "动效", "转场", "配色", "构图", "字体", "节奏", "其他"];
const LIBRARIES = ["风格库", "动效库", "白模库"];
let libraryFilter = "";
const $ = (id) => document.getElementById(id);

/* ---------- 路由 ---------- */
function defaultPage() { return PAGES.find((p) => p.default) || PAGES[0]; }
function showPage(id, { fallback } = {}) {
  document.querySelectorAll("section[data-page]").forEach((el) => {
    el.hidden = el.getAttribute("data-page") !== id;
  });
  document.querySelectorAll("[data-nav-page]").forEach((a) => {
    a.classList.toggle("is-active", a.getAttribute("data-nav-page") === id);
  });
  console.info(JSON.stringify({ type: "page_show", plugin: PLUGIN, page_id: id, hash: location.hash, fallback: !!fallback }));
  if (id === "mix") void loadMixPage();
}
function applyHash() {
  const hit = PAGES.find((p) => p.hash === location.hash);
  if (!hit) {
    try { history.replaceState(null, "", defaultPage().hash); } catch { /* sandboxed iframe */ }
    showPage(defaultPage().id, { fallback: true });
    return;
  }
  showPage(hit.id);
}
window.addEventListener("hashchange", applyHash);

// 页内导航：直接切页 + 同步 hash（replaceState 不产生历史条目，
// 避免桌面沙箱 iframe 中 history.back() 失效导致"回不了首页"）。
function navigate(id) {
  const page = PAGES.find((p) => p.id === id) || defaultPage();
  try { history.replaceState(null, "", page.hash); } catch { /* ignore */ }
  showPage(page.id);
}
document.querySelectorAll("[data-nav-page]").forEach((a) => {
  a.addEventListener("click", (ev) => {
    ev.preventDefault();
    navigate(a.getAttribute("data-nav-page"));
  });
});

/* ---------- API：全部走与 Agent 相同的 mcp-tools/execute ---------- */
async function callTool(tool, params) {
  const res = await fetch(`/agent/extensions/${PLUGIN}/mcp-tools/execute`, {
    method: "POST",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ tool_name: `visual_library__${tool}`, params: params || {} }),
  });
  const out = await res.json().catch(() => ({}));
  if (!res.ok || out.ok === false) {
    throw new Error(out.summary || out.error?.message || out.detail || `请求失败 (${res.status})`);
  }
  return out;
}
function rowsOf(out) {
  // action 工具行在 data.rows；read_only 工具行在顶层 rows
  return (out.data && out.data.rows) || out.rows || [];
}
function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
function setStatus(id, text, tone) {
  const el = $(id);
  if (!el) return;
  el.textContent = text || "";
  el.className = "status" + (id.endsWith("status") && el.classList.contains("status--inline") ? " status--inline" : "") + (tone ? ` status--${tone}` : "");
}

/* ---------- 素材图鉴页 ---------- */
let allCards = [];
let editingId = null;
let pageNum = 1;
let pageSize = 20;

async function loadStats() {
  try {
    const out = await callTool("library_stats", {});
    const d = out.data || {};
    const row = $("stats-row");
    const libs = d.by_library || [];
    row.innerHTML =
      `<div class="stat"><div class="stat__num">${d.total_cards ?? 0}</div><div class="stat__label">素材卡</div></div>` +
      libs.map((l) => `<div class="stat"><div class="stat__num">${l.n}</div><div class="stat__label">${esc(l.library)}</div></div>`).join("") +
      `<div class="stat"><div class="stat__num">${d.total_mixes ?? 0}</div><div class="stat__label">混搭方案</div></div>`;
  } catch (err) { console.warn("stats", err); }
}

async function loadCards() {
  const q = $("search-input").value.trim();
  // 两个「整套配方」页签：__type__=视频类型，__sales__=带货视频（都是 category 维度，不按 library 过滤）
  const typeMode = libraryFilter === "__type__" || libraryFilter === "__sales__";
  const cat = libraryFilter === "__type__" ? "视频类型" : libraryFilter === "__sales__" ? "带货视频" : $("category-filter").value;
  try {
    const out = await callTool("search_cards", { query: q, category: cat, library: typeMode ? "" : libraryFilter, limit: 500 });
    allCards = rowsOf(out);
    pageNum = 1;
    renderCards();
    setStatus("home-status", allCards.length ? `共 ${allCards.length} 张素材卡` : "", "");
  } catch (err) {
    setStatus("home-status", String(err.message || err), "err");
  }
}

const VIDEO_RE = /\.(mp4|webm|mov|m4v|mkv|avi)$/i;
const IMAGE_RE = /\.(png|jpe?g|webp|gif|bmp|svg)$/i;

/* 卡片主媒体：视频带控制条（可直接在卡片上播放 / 静音 / 拖进度） */
function mediaHtml(c) {
  if (c.preview_html) {
    return `<iframe src="${esc(c.preview_html)}" loading="lazy" scrolling="no" tabindex="-1" title="${esc(c.name)} 动效预览"></iframe>`;
  }
  const url = c.media_path || "";
  if (!url) return `<div class="vcard__ph">${esc((c.name_en || c.name || "?").slice(0, 2).toUpperCase())}</div>`;
  if (VIDEO_RE.test(url)) {
    return `<video src="${esc(url)}" controls muted loop playsinline autoplay preload="metadata" title="${esc(c.name)}（点画面播放/暂停，右下角开声音）"></video>`;
  }
  return `<img src="${esc(url)}" alt="${esc(c.name)}" loading="lazy" />`;
}

function shortName(name, max) {
  const s = String(name || "");
  const lim = max || 14;
  return s.length > lim ? s.slice(0, lim - 1) + "…" : s;
}

/* 关联文件：视频 → 点开播放器弹层；图片 → 缩略图点开放大；其它 → 新窗口链接 */
function fileChipHtml(f) {
  const url = f.url || "";
  const name = f.name || url.split("/").pop();
  if (f.kind === "video" || VIDEO_RE.test(name)) {
    return `<button type="button" class="att att--video" data-play="${esc(url)}" data-title="${esc(name)}" title="播放 ${esc(name)}">▶ ${esc(shortName(name))}</button>`;
  }
  if (f.kind === "image" || IMAGE_RE.test(name)) {
    return `<button type="button" class="att att--img" data-play="${esc(url)}" data-title="${esc(name)}" title="${esc(name)}"><img src="${esc(url)}" alt="${esc(name)}" loading="lazy" /></button>`;
  }
  return `<button type="button" class="att att--doc" data-reveal="${esc(url)}" title="在资源管理器中查看：${esc(name)}">📄 ${esc(shortName(name))}</button>`;
}

function renderPager() {
  const pages = Math.max(1, Math.ceil(allCards.length / pageSize));
  if (pageNum > pages) pageNum = pages;
  const pager = $("pager");
  pager.hidden = allCards.length === 0;
  $("pg-info").textContent = `第 ${pageNum} / ${pages} 页 · 每页 ${pageSize} 张`;
  $("pg-prev").disabled = pageNum <= 1;
  $("pg-next").disabled = pageNum >= pages;
}

function renderCards() {
  const grid = $("card-grid");
  $("home-empty").hidden = allCards.length > 0;
  renderPager();
  const start = (pageNum - 1) * pageSize;
  const pageCards = allCards.slice(start, start + pageSize);
  grid.innerHTML = pageCards.map((c) => {
    const tags = (c.tags || "").split(",").filter(Boolean).slice(0, 4);
    const files = Array.isArray(c.files) ? c.files : [];
    const nVideo = files.filter((f) => f.kind === "video" || VIDEO_RE.test(f.name || f.url || "")).length;
    const videoMedia = !c.preview_html && VIDEO_RE.test(c.media_path || "");
    return `<article class="vcard" data-card-id="${c.id}">
      <div class="vcard__media">${mediaHtml(c)}${videoMedia ? `<span class="vcard__hint">▶ 点画面播放</span>` : ""}</div>
      <div class="vcard__body">
        <span class="vcard__cat">${esc(c.library || "风格库")} · ${esc(c.category)}</span>
        <h3 class="vcard__name">${esc(c.name)}</h3>
        <p class="vcard__en">${esc(c.name_en || "")}</p>
        <p class="vcard__desc">${esc(c.description || c.prompt_snippet || "")}</p>
        <div class="vcard__tags">${tags.map((t) => `<span class="tag">${esc(t)}</span>`).join("")}</div>
        ${files.length ? `<div class="vcard__files">📎 ${files.length} 个关联文件${nVideo ? ` · ${nVideo} 个视频可点开播放` : ""}</div>
        <div class="vcard__att">${files.slice(0, 8).map(fileChipHtml).join("")}${files.length > 8 ? `<span class="att att--more">+${files.length - 8}</span>` : ""}</div>` : ""}
      </div>
      <div class="vcard__foot">
        <button type="button" class="btn btn--sm" data-act="mix" data-id="${c.id}">去混搭</button>
        <button type="button" class="btn btn--sm" data-act="chat" data-id="${c.id}">发AI</button>
        <span class="spacer"></span>
        <button type="button" class="btn btn--sm" data-act="edit" data-id="${c.id}">编辑</button>
        <button type="button" class="btn btn--sm btn--danger" data-act="del" data-id="${c.id}">删</button>
      </div>
    </article>`;
  }).join("");
}

$("card-grid").addEventListener("click", (ev) => {
  const btn = ev.target.closest("button[data-act]");
  if (!btn) return;
  const id = Number(btn.dataset.id);
  const card = allCards.find((c) => c.id === id);
  if (!card) return;
  const act = btn.dataset.act;
  if (act === "edit") openModal(card);
  else if (act === "del") void deleteCard(card);
  else if (act === "mix") {
    mixSelection.add(id);
    navigate("mix");
  } else if (act === "chat") {
    askAi([{ label: `素材卡·${card.name}`, body: cardBrief(card) }],
      "我想基于这张素材卡创作，请结合它的提示词片段给我方案。");
  }
});

/* ---------- 播放器弹层：卡片上的关联视频 / 图片点开即播（带控制条、有声音） ---------- */
function closePlayer() {
  const m = $("player-modal");
  if (!m) return;
  m.hidden = true;
  const body = $("player-body");
  if (body) body.innerHTML = "";   // 清掉 <video> 让声音立即停
}

function openPlayer(url, title) {
  const m = $("player-modal");
  if (!m || !url) return;
  $("player-title").textContent = title || String(url).split("/").pop();
  $("player-open-link").dataset.reveal = url;
  const body = $("player-body");
  if (VIDEO_RE.test(url)) {
    body.innerHTML = `<video src="${esc(url)}" controls autoplay playsinline preload="metadata"></video>`;
  } else {
    body.innerHTML = `<img src="${esc(url)}" alt="${esc(title || "")}" />`;
  }
  m.hidden = false;
}

/* ---------- 查看：在系统资源管理器里打开并选中文件（iframe 里 target=_blank 打不开，走 sidecar） ---------- */
let _toastTimer = null;
function toast(text, tone) {
  let el = document.getElementById("vl-toast");
  if (!el) {
    el = document.createElement("div");
    el.id = "vl-toast";
    document.body.appendChild(el);
  }
  el.textContent = text;
  el.className = "vl-toast" + (tone === "err" ? " vl-toast--err" : " vl-toast--ok");
  el.hidden = false;
  clearTimeout(_toastTimer);
  _toastTimer = setTimeout(() => { el.hidden = true; }, 2400);
}

document.addEventListener("click", async (ev) => {
  const t = ev.target.closest("[data-reveal]");
  if (!t) return;
  ev.preventDefault();
  ev.stopPropagation();
  try {
    const out = await callTool("reveal_file", { url: t.dataset.reveal || "" });
    toast(out.summary || "已在资源管理器中打开", "ok");
  } catch (err) {
    toast(`打开失败：${err && err.message ? err.message : err}`, "err");
  }
});

/* 全局委托：[data-play] 的按钮/缩略图 → 打开播放器弹层（卡片附件、编辑弹窗附件列表都能用） */
document.addEventListener("click", (ev) => {
  const t = ev.target.closest("[data-play]");
  if (!t) return;
  ev.preventDefault();
  openPlayer(t.dataset.play || t.getAttribute("href") || "", t.dataset.title || "");
});

function cardBrief(c) {
  return [
    `素材卡：${c.name}${c.name_en ? " / " + c.name_en : ""}（${c.library || "风格库"}·${c.category}）`,
    c.tags ? `标签：${c.tags}` : "",
    c.description ? `要点：${c.description}` : "",
    c.prompt_snippet ? `提示词片段：${c.prompt_snippet}` : "",
    c.media_path ? `参考媒体：${c.media_path}` : "",
    c.preview_html ? `HTML 动效预览：${c.preview_html}` : "",
    `card_id=${c.id}`,
  ].filter(Boolean).join("\n");
}

async function deleteCard(card) {
  if (!confirm(`删除素材卡「${card.name}」？此操作不可恢复。`)) return;
  try {
    await callTool("delete_card", { card_id: card.id });
    setStatus("home-status", `已删除「${card.name}」`, "ok");
    await Promise.all([loadCards(), loadStats()]);
  } catch (err) { setStatus("home-status", String(err.message || err), "err"); }
}

/* ---------- 收录 / 编辑弹窗 ---------- */
function fillCategorySelects() {
  $("f-category").innerHTML = CATEGORIES.map((c) => `<option value="${c}">${c}</option>`).join("");
  $("category-filter").innerHTML = `<option value="">全部维度</option>` + CATEGORIES.map((c) => `<option value="${c}">${c}</option>`).join("");
  $("f-library").innerHTML = LIBRARIES.map((l) => `<option value="${l}">${l}</option>`).join("");
}

let pendingFiles = [];   // 待上传 File 对象（选文件/选文件夹累积）
let cardFiles = [];      // 已入库关联文件行
let editingCard = null;  // 当前编辑的卡（用于展示卡片可视化媒体）

function fmtSize(n) {
  if (n >= 1048576) return (n / 1048576).toFixed(1) + " MB";
  if (n >= 1024) return (n / 1024).toFixed(0) + " KB";
  return n + " B";
}

function fileKind(name) {
  const ext = String(name || "").split(".").pop().toLowerCase();
  if (["png", "jpg", "jpeg", "webp", "gif", "bmp", "svg", "heic"].includes(ext)) return "参考图";
  if (["mp4", "mov", "webm", "avi", "mkv"].includes(ext)) return "短视频";
  if (["html", "htm"].includes(ext)) return "HTML 动效";
  if (["mp3", "wav", "m4a", "flac", "ogg"].includes(ext)) return "音频";
  if (["md", "txt", "pdf", "doc", "docx", "ppt", "pptx", "xls", "xlsx", "csv"].includes(ext)) return "文档";
  if (["json", "yaml", "yml", "ts", "tsx", "js", "css", "py"].includes(ext)) return "代码/配置";
  if (["zip", "rar", "7z"].includes(ext)) return "压缩包";
  return "文件";
}

function renderFileList() {
  const list = $("f-file-list");
  const media = editingCard?.media_path ? `
    <div class="file-item">
      <span class="tag">卡片可视化</span>
      <span class="file-item__name" title="卡片封面媒体（收录时设置，随卡展示）">${esc(fileKind(editingCard.media_path))} · ${esc(decodeURIComponent(editingCard.media_path.split("/").pop()))}</span>
      ${VIDEO_RE.test(editingCard.media_path) ? `<button type="button" class="btn btn--sm" data-play="${esc(editingCard.media_path)}" data-title="${esc(decodeURIComponent(editingCard.media_path.split("/").pop()))}">▶ 播放</button>` : ""}
      <button type="button" class="linkbtn" data-reveal="${esc(editingCard.media_path)}" title="在资源管理器中打开并选中该文件">查看</button>
    </div>` : "";
  const saved = cardFiles.map((f) => {
    const canPlay = VIDEO_RE.test(f.name || "");
    const canZoom = IMAGE_RE.test(f.name || "");
    const playBtn = canPlay || canZoom
      ? `<button type="button" class="btn btn--sm" data-play="${esc(f.url)}" data-title="${esc(f.name)}">${canPlay ? "▶ 播放" : "放大"}</button>`
      : "";
    return `
    <div class="file-item" data-file-id="${f.id}">
      <span class="tag">${esc(fileKind(f.name))}</span>
      <span class="file-item__name" title="${esc(f.source || "")}">${esc(f.name)}</span>
      <span class="file-item__size">${fmtSize(f.size)}</span>
      ${playBtn}
      <button type="button" class="linkbtn" data-reveal="${esc(f.url)}" title="在资源管理器中打开并选中该文件">查看</button>
      <button type="button" class="btn btn--sm btn--danger" data-file-del="${f.id}">移除</button>
    </div>`;}).join("");
  const pending = pendingFiles.map((f, i) => `
    <div class="file-item">
      <span class="tag">${esc(fileKind(f.name))}</span>
      <span class="file-item__name">${esc(f.webkitRelativePath || f.name)}</span>
      <span class="file-item__size">${fmtSize(f.size)} · 待保存</span>
      <button type="button" class="btn btn--sm" data-pending-del="${i}">取消</button>
    </div>`).join("");
  list.innerHTML = media + saved + pending;
  $("f-files-pending").textContent = pendingFiles.length ? `${pendingFiles.length} 个文件待保存` : "";
}

async function loadCardFiles(cardId) {
  cardFiles = [];
  if (cardId) {
    try {
      const out = await callTool("list_files", { card_id: cardId });
      cardFiles = rowsOf(out);
    } catch (err) { console.warn("list_files", err); }
  }
  renderFileList();
}

function openModal(card) {
  editingId = card ? card.id : null;
  editingCard = card || null;
  pendingFiles = [];
  $("f-files").value = "";
  $("f-folder").value = "";
  void loadCardFiles(card?.id);
  $("modal-title").textContent = card ? `编辑「${card.name}」` : "收录素材";
  $("f-name").value = card?.name || "";
  $("f-name-en").value = card?.name_en || "";
  const typeMode = libraryFilter === "__type__" || libraryFilter === "__sales__";
  $("f-library").value = card?.library || (typeMode ? "风格库" : (libraryFilter || "风格库"));
  $("f-category").value = card?.category || (libraryFilter === "__type__" ? "视频类型" : libraryFilter === "__sales__" ? "带货视频" : "风格");
  $("f-tags").value = card?.tags || "";
  $("f-desc").value = card?.description || "";
  $("f-prompt").value = card?.prompt_snippet || "";
  $("f-source").value = card?.source || "";
  $("f-preview").value = "";
  $("f-preview-current").textContent = card?.preview_html ? "已有 HTML 动效预览（重新选择文件可替换）" : "";
  setStatus("modal-status", "");
  $("card-modal").hidden = false;
}
function closeModal() { $("card-modal").hidden = true; editingId = null; }

async function uploadMedia(file) {
  const form = new FormData();
  form.append("file", file);
  const res = await fetch(`/agent/extensions/${PLUGIN}/uploads`, { method: "POST", credentials: "same-origin", body: form });
  const out = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(out.detail || "上传失败");
  const name = out.filename || out.name || file.name;
  return out.url || `/agent/extensions/${PLUGIN}/files/uploads/${encodeURIComponent(name)}`;
}

async function saveModal() {
  const name = $("f-name").value.trim();
  if (!name) { setStatus("modal-status", "名称不能为空", "warn"); return; }
  $("btn-modal-save").disabled = true;
  setStatus("modal-status", "保存中…");
  try {
    let previewUrl = "";
    const previewFile = $("f-preview").files?.[0];
    if (previewFile) previewUrl = await uploadMedia(previewFile);
    const params = {
      name,
      name_en: $("f-name-en").value.trim(),
      library: $("f-library").value,
      category: $("f-category").value,
      tags: $("f-tags").value.trim(),
      description: $("f-desc").value.trim(),
      prompt_snippet: $("f-prompt").value.trim(),
      source: $("f-source").value.trim(),
    };
    let cardId = editingId;
    if (editingId) {
      if (previewUrl) params.preview_html = previewUrl;
      await callTool("update_card", { card_id: editingId, ...params });
    } else {
      if (previewUrl) params.preview_html = previewUrl;
      const out = await callTool("add_card", params);
      cardId = out.data?.card?.id;
    }
    if (pendingFiles.length && cardId) {
      setStatus("modal-status", `上传关联文件 0/${pendingFiles.length}…`);
      const urls = [];
      for (let i = 0; i < pendingFiles.length; i++) {
        urls.push(await uploadMedia(pendingFiles[i]));
        setStatus("modal-status", `上传关联文件 ${i + 1}/${pendingFiles.length}…`);
      }
      await callTool("add_files", { card_id: cardId, paths: urls });
      pendingFiles = [];
    }
    closeModal();
    setStatus("home-status", `已保存「${name}」`, "ok");
    await Promise.all([loadCards(), loadStats()]);
  } catch (err) {
    setStatus("modal-status", String(err.message || err), "err");
  } finally {
    $("btn-modal-save").disabled = false;
  }
}

/* ---------- 混搭工作台 ---------- */
const mixSelection = new Set();
let currentBrief = "";

async function loadMixPage() {
  try {
    const out = await callTool("search_cards", { limit: 200 });
    allCards = rowsOf(out);
    renderPicker();
  } catch (err) { setStatus("mix-status", String(err.message || err), "err"); }
  try {
    const out = await callTool("list_mixes", { limit: 20 });
    const mixes = rowsOf(out);
    $("mix-empty").hidden = mixes.length > 0;
    $("mix-list").innerHTML = mixes.map((m) => `
      <div class="mix-item">
        <h3>${esc(m.title)}</h3>
        <div class="meta">${esc(m.created_at || "")} · 来源卡 ${esc(m.card_ids || "[]")}</div>
        ${m.result_prompt ? `<pre>${esc(m.result_prompt)}</pre>` : ""}
        <div class="row">
          <button type="button" class="btn btn--sm" data-mix-chat="${m.id}">交给 AI 继续创作</button>
        </div>
      </div>`).join("");
    $("mix-list").querySelectorAll("button[data-mix-chat]").forEach((b) => {
      b.addEventListener("click", () => {
        const m = mixes.find((x) => String(x.id) === b.dataset.mixChat);
        if (!m) return;
        askAi([{ label: `混搭方案·${m.title}`, body: `混搭方案：${m.title}\n\n${m.brief || ""}\n\n最终提示词：\n${m.result_prompt || "（尚未生成）"}` }],
          "基于这个存档的混搭方案继续帮我创作。");
      });
    });
  } catch (err) { console.warn("mixes", err); }
}

function renderPicker() {
  $("mix-picker").innerHTML = allCards.map((c) => `
    <label class="pick ${mixSelection.has(c.id) ? "is-on" : ""}" data-pick="${c.id}">
      <input type="checkbox" ${mixSelection.has(c.id) ? "checked" : ""} />
      <span><span class="pick__cat">${esc(c.category)}</span> ${esc(c.name)}</span>
    </label>`).join("");
  $("mix-picker").querySelectorAll("[data-pick]").forEach((el) => {
    el.addEventListener("click", (ev) => {
      ev.preventDefault();
      const id = Number(el.dataset.pick);
      if (mixSelection.has(id)) mixSelection.delete(id);
      else mixSelection.add(id);
      renderPicker();
    });
  });
}

async function composeMix() {
  const ids = [...mixSelection];
  if (ids.length < 2) { setStatus("mix-status", "请至少选 2 张卡（推荐 3–5 张）", "warn"); return; }
  setStatus("mix-status", "组装中…");
  try {
    const out = await callTool("compose_mix", { card_ids: ids, goal: $("mix-goal").value.trim() });
    currentBrief = out.data?.brief || "";
    $("mix-brief").textContent = currentBrief;
    $("mix-brief-wrap").hidden = !currentBrief;
    setStatus("mix-status", out.summary || "已生成", "ok");
  } catch (err) { setStatus("mix-status", String(err.message || err), "err"); }
}

function sendBriefToAi() {
  if (!currentBrief) return;
  askAi([{ label: `混搭上下文·${mixSelection.size}张卡`, body: currentBrief }],
    "请按上下文要求裂变新风格方案，生成完整提示词，并用 save_mix 存档。");
}

/* ---------- 示例图鉴 ---------- */
async function seedLibrary() {
  $("btn-seed").disabled = true;
  setStatus("seed-status", "载入中…");
  try {
    const res = await fetch(`/agent/extensions/${PLUGIN}/jobs`, {
      method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json" }, body: "{}",
    });
    const out = await res.json();
    if (!res.ok) throw new Error(out.detail || "启动失败");
    const jobId = out.job?.job_id;
    for (let i = 0; i < 40; i++) {
      await new Promise((r) => setTimeout(r, 800));
      const st = await (await fetch(`/agent/extensions/${PLUGIN}/jobs/${jobId}`, { credentials: "same-origin" })).json();
      const job = st.job || {};
      if (["success", "failed", "skipped"].includes(job.status)) {
        if (job.status === "success") {
          setStatus("seed-status", job.message || "示例图鉴已就绪", "ok");
          await Promise.all([loadCards(), loadStats()]);
        } else {
          setStatus("seed-status", job.message || "载入失败", "err");
        }
        return;
      }
    }
    setStatus("seed-status", "仍在后台进行，稍后刷新即可", "warn");
  } catch (err) {
    setStatus("seed-status", String(err.message || err), "err");
  } finally {
    $("btn-seed").disabled = false;
  }
}

/* ---------- 宿主协同 ---------- */
function askAi(wraps, text) {
  window.parent.postMessage({ type: "extension:ask-ai", plugin: PLUGIN, text: text || "", wraps }, "*");
}
function useInChat() {
  window.parent.postMessage({ type: "extension:use-in-chat", plugin: PLUGIN }, "*");
}

/* ---------- 外链桥 ---------- */
function isBridgeExternal(href) {
  try {
    const u = new URL(href, location.href);
    if (u.protocol !== "http:" && u.protocol !== "https:") return false;
    const h = u.hostname.toLowerCase();
    return h !== "127.0.0.1" && h !== "localhost" && h !== "[::1]";
  } catch { return false; }
}
document.addEventListener("click", (ev) => {
  const a = ev.target && ev.target.closest && ev.target.closest("a[href]");
  if (!a) return;
  const href = a.getAttribute("href") || "";
  if (href.startsWith("#") || !isBridgeExternal(href)) return;
  ev.preventDefault();
  const abs = new URL(href, location.href).href;
  if (window.parent && window.parent !== window) {
    window.parent.postMessage({ type: "extension:open-external", url: abs, plugin: PLUGIN }, "*");
  } else {
    window.open(abs, "_blank", "noopener,noreferrer");
  }
});

/* ---------- 事件绑定 ---------- */
let searchTimer = null;
$("search-input").addEventListener("input", () => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => void loadCards(), 250);
});
$("category-filter").addEventListener("change", () => void loadCards());
$("page-size").addEventListener("change", () => {
  pageSize = Number($("page-size").value) || 20;
  pageNum = 1;
  renderCards();
});
$("pg-prev").addEventListener("click", () => { if (pageNum > 1) { pageNum--; renderCards(); window.scrollTo({ top: 0 }); } });
$("pg-next").addEventListener("click", () => {
  const pages = Math.max(1, Math.ceil(allCards.length / pageSize));
  if (pageNum < pages) { pageNum++; renderCards(); window.scrollTo({ top: 0 }); }
});
$("lib-tabs").addEventListener("click", (ev) => {
  const btn = ev.target.closest(".lib-tab");
  if (!btn) return;
  libraryFilter = btn.dataset.lib || "";
  document.querySelectorAll(".lib-tab").forEach((b) => b.classList.toggle("is-on", b === btn));
  void loadCards();
});
$("f-files").addEventListener("change", () => {
  pendingFiles = pendingFiles.concat(Array.from($("f-files").files || []));
  $("f-files").value = "";
  renderFileList();
});
$("f-folder").addEventListener("change", () => {
  const files = Array.from($("f-folder").files || []).filter((f) => !f.webkitRelativePath.split("/").some((p) => p.startsWith(".")));
  pendingFiles = pendingFiles.concat(files);
  $("f-folder").value = "";
  renderFileList();
});
$("f-file-list").addEventListener("click", async (ev) => {
  const pdel = ev.target.closest("[data-pending-del]");
  if (pdel) {
    pendingFiles.splice(Number(pdel.dataset.pendingDel), 1);
    renderFileList();
    return;
  }
  const fdel = ev.target.closest("[data-file-del]");
  if (fdel) {
    const id = Number(fdel.dataset.fileDel);
    const f = cardFiles.find((x) => x.id === id);
    if (!confirm(`移除关联文件「${f?.name || id}」？插件内副本将一并删除（不影响 PC 原文件）。`)) return;
    try {
      await callTool("delete_file", { file_id: id });
      cardFiles = cardFiles.filter((x) => x.id !== id);
      renderFileList();
      void loadCards();
    } catch (err) { setStatus("modal-status", String(err.message || err), "err"); }
  }
});
$("btn-add-card").addEventListener("click", () => openModal(null));
$("btn-modal-cancel").addEventListener("click", closeModal);
$("btn-modal-save").addEventListener("click", () => void saveModal());
$("card-modal").addEventListener("click", (ev) => { if (ev.target === $("card-modal")) closeModal(); });
$("player-modal").addEventListener("click", (ev) => { if (ev.target === $("player-modal")) closePlayer(); });
$("btn-player-close").addEventListener("click", closePlayer);
document.addEventListener("keydown", (ev) => { if (ev.key === "Escape" && $("player-modal") && !$("player-modal").hidden) closePlayer(); });
$("btn-back-home").addEventListener("click", () => navigate("home"));
$("btn-compose").addEventListener("click", () => void composeMix());
$("btn-send-ai").addEventListener("click", sendBriefToAi);
$("btn-copy-brief").addEventListener("click", () => {
  navigator.clipboard?.writeText(currentBrief).then(
    () => setStatus("mix-status", "已复制到剪贴板", "ok"),
    () => setStatus("mix-status", "复制失败，请手动选择文本", "warn"),
  );
});
$("btn-seed").addEventListener("click", () => void seedLibrary());
$("btn-use-in-chat").addEventListener("click", useInChat);
$("btn-refresh").addEventListener("click", () => {
  void loadCards(); void loadStats();
  if (!$("section") || !document.querySelector('section[data-page="mix"]').hidden) void loadMixPage();
});

/* ---------- 启动 ---------- */
fillCategorySelects();
applyHash();
void loadCards();
void loadStats();
