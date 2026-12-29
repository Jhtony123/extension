const PLUGIN = "quanshi_finance";
// 顶层四入口 + 口径说明；每个入口下有子页（subtabs，data-subpage）。
const GROUPS = [
  { id: "overview", title: "总览", hash: "#/overview", default: true, subs: ["overview"] },
  { id: "purchase", title: "采购驾驶舱", hash: "#/purchase", subs: ["cockpit", "po", "purchase-entry", "payments", "suppliers", "supply"] },
  { id: "store", title: "门店", hash: "#/store", subs: ["stores", "store-entry", "daily", "channels", "bep", "tier"] },
  { id: "base", title: "基础数据", hash: "#/base", subs: ["base-stores", "bom", "atlas", "wholecow", "params", "data"] },
  { id: "guide", title: "口径说明", hash: "#/guide", subs: ["guide"] },
];
const $ = (id) => document.getElementById(id);

/* ---------- 基础工具 ---------- */
function esc(s) { return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])); }
function money(x) { return "¥" + Math.round(Number(x) || 0).toLocaleString("zh-CN"); }
function num(x, d = 1) { return (Number(x) || 0).toLocaleString("zh-CN", { minimumFractionDigits: d, maximumFractionDigits: d }); }
function pct(x, d = 1) { return ((Number(x) || 0) * 100).toFixed(d) + "%"; }
function shortDate(s) { return String(s || "").slice(5); }
function lightTag(l) {
  const cls = l === "绿" ? "tag--ok" : l === "黄" ? "tag--warn" : l === "红" ? "tag--danger" : "tag--muted";
  return `<span class="tag ${cls}">${esc(l || "—")}</span>`;
}
function setStatus(id, text, tone) {
  const el = $(id); if (!el) return;
  el.textContent = text || "";
  el.className = "status" + (tone ? ` status--${tone}` : "");
}

async function callTool(tool, params) {
  const res = await fetch(`/agent/extensions/${PLUGIN}/mcp-tools/execute`, {
    method: "POST",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ tool_name: `${PLUGIN}__${tool}`, params: params || {} }),
  });
  const out = await res.json().catch(() => ({}));
  if (!res.ok || out.ok === false) throw new Error(out.summary || out.error?.message || `请求失败 (${res.status})`);
  return out.data || {};
}

/* ---------- 路由（分组 + 子页） ---------- */
let currentGroup = "overview";
let currentSub = "overview";
const groupSub = {};

function defaultGroup() { return GROUPS.find((g) => g.default) || GROUPS[0]; }
function groupOfSub(sub) {
  const g = GROUPS.find((x) => (x.subs || []).includes(sub));
  return g ? g.id : "";
}
function showGroup(id, sub) {
  const g = GROUPS.find((x) => x.id === id) || defaultGroup();
  currentGroup = g.id;
  document.querySelectorAll("section[data-group]").forEach((el) => { el.hidden = el.getAttribute("data-group") !== g.id; });
  document.querySelectorAll("[data-nav-page]").forEach((a) => a.classList.toggle("is-active", a.getAttribute("data-nav-page") === g.id));
  const target = sub || groupSub[g.id] || (g.subs && g.subs[0]) || g.id;
  activateSub(g.id, target);
}
function activateSub(groupId, sub) {
  const sec = document.querySelector(`section[data-group="${groupId}"]`);
  if (!sec) return;
  const valid = sec.querySelector(`[data-subpage-panel="${sub}"]`);
  const use = valid ? sub : (sec.querySelector("[data-subpage-panel]")?.getAttribute("data-subpage-panel") || sub);
  groupSub[groupId] = use;
  currentSub = use;
  sec.querySelectorAll("[data-subpage-panel]").forEach((p) => { p.hidden = p.getAttribute("data-subpage-panel") !== use; });
  // 驾驶舱统一标签条：同一 subpage 下用 data-ck 区分 驾驶舱总览 / 出肉差异 / 应付与账龄
  if (use === "cockpit") syncCkPane();
  sec.querySelectorAll(".subtab[data-subpage]").forEach((b) => {
    const same = b.getAttribute("data-subpage") === use;
    const ck = b.getAttribute("data-ck");
    b.classList.toggle("is-on", same && (!ck || ck === ckTab));
  });
  void loadPage(use);
}
function syncCkPane() {
  document.querySelectorAll("[data-ck-pane]").forEach((p) => { p.hidden = p.getAttribute("data-ck-pane") !== ckTab; });
  document.querySelectorAll('.subtab[data-subpage="cockpit"]').forEach((b) => {
    const on = b.getAttribute("data-ck") === ckTab;
    b.classList.toggle("is-on", on);
  });
  document.querySelectorAll('.subtab[data-subpage]:not([data-ck])').forEach((b) => b.classList.remove("is-on"));
}
function applyHash() {
  const h = location.hash;
  const g = GROUPS.find((x) => x.hash === h);
  if (g) { showGroup(g.id); return; }
  const sub = h.replace(/^#\//, "");
  const gid = groupOfSub(sub);
  if (gid) { showGroup(gid, sub); return; }
  try { history.replaceState(null, "", defaultGroup().hash); } catch { /* ignore */ }
  showGroup(defaultGroup().id);
}
window.addEventListener("hashchange", applyHash);
document.querySelectorAll("[data-nav-page]").forEach((a) => {
  a.addEventListener("click", (ev) => {
    ev.preventDefault();
    const g = GROUPS.find((x) => x.id === a.getAttribute("data-nav-page")) || defaultGroup();
    const first = groupSub[g.id] || (g.subs && g.subs[0]) || g.id;
    const hash = g.subs && g.subs.length > 1 && groupSub[g.id] ? `#/${first}` : g.hash;
    try { history.replaceState(null, "", hash); } catch { /* ignore */ }
    showGroup(g.id, first);
  });
});
document.querySelectorAll(".subtab[data-subpage]").forEach((b) => {
  b.addEventListener("click", () => {
    const sec = b.closest("section[data-group]");
    if (!sec) return;
    const gid = sec.getAttribute("data-group");
    const sub = b.getAttribute("data-subpage");
    if (b.getAttribute("data-ck")) ckTab = b.getAttribute("data-ck");
    try { history.replaceState(null, "", `#/${sub}`); } catch { /* ignore */ }
    activateSub(gid, sub);
  });
});
$("btn-refresh").addEventListener("click", () => void loadPage(currentSub, true));

const loaders = {
  overview: loadOverview,
  cockpit: loadCockpit,
  po: loadPo,
  supply: loadSupply,
  "purchase-entry": loadPurchaseEntry,
  payments: loadPayments,
  suppliers: loadSuppliers,
  stores: loadStores,
  "store-entry": loadStoreEntry,
  daily: loadDaily,
  channels: loadChannels,
  bep: loadBep,
  "base-stores": loadBaseStores,
  bom: loadBom,
  atlas: loadAtlas,
  wholecow: loadWholeCow,
  params: loadParams,
  data: loadData,
  tier: loadTier,
  guide: async () => {},
};
async function loadPage(id, force) {
  try { await loaders[id](force); } catch (err) { console.warn("loadPage", id, err); }
}

/* ================= 经营总览 ================= */
async function loadDashboard() {
  const d = await callTool("overview", {});
  const k = d.kpis || {};
  const meta = d.meta || {};
  $("dash-meta").textContent = `${meta.store_name || "门店"} · 期间 ${meta.period || "—"} · 日清区间 ${d.range?.start || "—"} ~ ${d.range?.end || "—"}（${d.range?.days || 0} 天）· ${meta.version || ""}`;
  $("mock-flag").textContent = (meta.version || "").includes("mock") ? "演示数据" : "已接入真实数据";

  const cards = [
    { l: "预估月营收", v: money(k.monthly_revenue), h: `日均客流 ${num(k.daily_guests, 0)} 人次`, cls: "stat--acid" },
    { l: "边际贡献率", v: pct(k.cm_rate), h: "1 − 变动成本率" },
    { l: "月固定费用", v: money(k.fixed_total), h: "含折旧摊销" },
    { l: "会计 BEP 月营收", v: money(k.bep_accounting), h: "固定费用 ÷ 边际贡献率" },
    { l: "现金流 BEP 月营收", v: money(k.bep_cash), h: "含本息/分期/补缴" },
    { l: "渠道穿透 BEP", v: money(k.bep_channel), h: "渠道加权边际贡献" },
    { l: "预估月利润", v: money(k.profit), h: "营收×边际贡献 − 固定费用", cls: k.profit >= 0 ? "stat--ok" : "stat--danger" },
    { l: "安全边际率", v: pct(k.safety_margin), h: "（营收 − BEP）÷ 营收", cls: k.safety_margin >= 0.2 ? "stat--ok" : "stat--warn" },
  ];
  $("dash-kpis").innerHTML = cards.map((c) => `<div class="stat ${c.cls || ""}"><div class="stat__label">${esc(c.l)}</div><div class="stat__num">${c.v}</div><div class="stat__hint">${esc(c.h)}</div></div>`).join("");

  const rows = d.channel_rows || [];
  $("dash-channels").innerHTML = rows.map((r) => {
    const w = Math.max(0, Math.min(100, r.cm * 100 / 0.6));
    return `<div class="bar-row"><span>${esc(r.name)}<span class="muted"> ${pct(r.share, 0)}</span></span><div class="bar-track"><div class="bar-fill ${r.cm < 0.4 ? "bar-fill--dim" : ""}" style="width:${w.toFixed(1)}%"></div></div><span class="bar-val">${pct(r.cm)}</span></div>`;
  }).join("") + `<p class="muted" style="margin-top:8px">加权边际贡献 ${pct(d.channel_checks?.weighted_cm)}；占比合计 ${pct(d.channel_checks?.shares_sum, 1)} ${d.channel_checks?.shares_ok ? "✓" : "⚠"}；交叉校验偏差 ${num((d.channel_checks?.cross_gap_pp || 0) * 100, 1)}pt ${d.channel_checks?.cross_ok ? "✓" : "⚠"}</p>`;

  const cl = d.cash?.light || {}; const bl = d.beef?.light || {};
  $("dash-lights").innerHTML = `
    <div class="strip">
      <span class="chip">资金日清 绿<b>${cl["绿"] || 0}</b></span>
      <span class="chip chip--warn">黄<b>${cl["黄"] || 0}</b></span>
      <span class="chip chip--danger">红<b>${cl["红"] || 0}</b></span>
      <span class="chip">差异合计<b>${money(d.cash?.diff)}</b></span>
    </div>
    <div class="strip">
      <span class="chip">食材日清 绿<b>${bl["绿"] || 0}</b></span>
      <span class="chip chip--warn">黄<b>${bl["黄"] || 0}</b></span>
      <span class="chip chip--danger">红<b>${bl["红"] || 0}</b></span>
      <span class="chip">平均损耗率<b>${pct(d.beef?.avg_loss_rate)}</b></span>
      <span class="chip">平均出成偏差<b>${num((d.beef?.avg_yield_dev || 0) * 100, 1)}pt</b></span>
    </div>
    <p class="muted">团购券核销 ${d.vouchers?.qty || 0} 张 · 券面 ${money(d.vouchers?.face_amount)} → 净到账 ${money(d.vouchers?.net)}（服务费 ${money(d.vouchers?.service_fee)}，达人佣金 ${money(d.vouchers?.talent_fee)}）</p>`;

  const reds = d.reds || [];
  $("dash-reds").innerHTML = reds.length
    ? reds.map((r) => `<div class="red-item"><b>[${esc(r.kind || "资金")}] ${esc(r.date || "")} · ${esc(r.channel || "")}</b> — ${esc(r.reason || "")} ${r.diff !== null && r.diff !== undefined ? `（差异 ${money(r.diff)}）` : ""} <span class="muted">· ${esc(r.status || "")}</span></div>`).join("")
    : `<p class="muted">当前没有红灯事项。</p>`;

  const cal = d.calibration || {}; const dd = d.dd || {};
  $("dash-quality").innerHTML = `
    <div class="strip">
      <span class="chip chip--warn">待实测校准参数<b>${cal.pending || 0}/${cal.total || 0}</b></span>
      <span class="chip">尽调已填<b>${dd.done || 0}/${dd.total || 0}</b></span>
      <span class="chip">券到账差异<b>${money(d.vouchers?.bank_diff)}</b></span>
    </div>
    <p class="muted">下一步：① 在「尽调对接」导入门店真实数据（POS / 银行流水 / 屠宰过磅 / 平台账单）；② 在「门店档案」与「集团参数」把【待实测校准】逐项替换为实测值；③ 回本页复核三种 BEP 与安全边际。</p>`;
}

/* ================= 经营参数 ================= */
/* 参数分两层独立管理：门店参数（每店一套） / 集团参数（集团统一） */
const STORE_PARAM_GROUPS = [
  ["base", "一、基础经营参数（门店）"],
  ["fixed", "二、固定费用（元/月，含税前）"],
  ["variable", "三、变动成本率（占含税实收营收；填小数：33% 填 0.33）"],
  ["cashflow", "四、现金流调整项（元/月，非损益但需现金支出）"],
];
const GROUP_PARAM_GROUPS = [
  ["supply", "一、供应链参数"],
  ["wholecow", "二、整牛分割参数"],
  ["threshold", "三、日清阈值与渠道基数"],
];
const GROUP_PARAM_META = {
  supply: { title: "一、供应链参数", desc: "屠宰分割加工费 / 冷链配送 / 内部结算加价率 / 标准胴体采购单价，用于供应链成本与价差核算。所有门店共用。", tone: "acid" },
  wholecow: { title: "二、整牛分割参数", desc: "整牛采购总成本与胴体重，用于整牛分割分摊（相对售价法 ∥ 经验系数法）。所有门店共用。", tone: "cyan" },
  threshold: { title: "三、日清阈值与渠道基数", desc: "日清红黄绿灯判定阈值与渠道穿透食材率基数。比例类填小数（1.5% 填 0.015）。所有门店共用。", tone: "warn" },
};
const THRESHOLD_SUBGROUPS = [
  ["cash", "资金日清阈值"],
  ["beef", "牛肉食材日清阈值"],
  ["yield", "出成偏差阈值"],
  ["channel", "渠道穿透基数"],
];
const paramsFilter = { pending: false };
function thresholdGroupOf(key) {
  if (key.startsWith("cash_")) return "cash";
  if (key.startsWith("beef_")) return "beef";
  if (key.startsWith("yield_")) return "yield";
  if (key.startsWith("channel_")) return "channel";
  return "";
}
function paramStatusTag(status) {
  const s = String(status || "");
  if (!s) return "";
  if (s.includes("待实测校准")) return `<span class="tag tag--warn">待实测校准</span>`;
  if (s.includes("建议缺口")) return `<span class="tag tag--muted">建议缺口对齐</span>`;
  return `<span class="tag tag--muted">${esc(s)}</span>`;
}
function paramKpiCards(m) {
  const cards = [
    { l: "集团月营收", v: money(m.base.monthly_revenue), h: "各门店营收合计" },
    { l: "月固定费用", v: money(m.fixed_total), h: "含折旧摊销" },
    { l: "变动成本率", v: pct(m.variable_total), h: "占含税实收营收" },
    { l: "边际贡献率", v: pct(m.cm_rate), h: "1 − 变动成本率", cls: "stat--acid" },
    { l: "会计 BEP 月营收", v: money(m.bep_accounting.monthly_revenue), h: "固定费用 ÷ 边际贡献率" },
    { l: "现金流 BEP 月营收", v: money(m.bep_cash.monthly_revenue), h: "含本息 / 分期 / 补缴" },
    { l: "预估月利润", v: money(m.profit), h: "营收 × 边际贡献 − 固定费用", cls: m.profit >= 0 ? "stat--ok" : "stat--danger" },
    { l: "安全边际率", v: pct(m.safety_margin), h: "（营收 − BEP）÷ 营收", cls: m.safety_margin >= 0.2 ? "stat--ok" : "stat--warn" },
  ];
  return cards.map((c) => `<div class="stat ${c.cls || ""}"><div class="stat__label">${esc(c.l)}</div><div class="stat__num">${c.v}</div><div class="stat__hint">${esc(c.h)}</div></div>`).join("");
}
function renderGroupParamRow(p) {
  const step = Math.abs(p.value) < 10 && p.value !== 0 ? "0.01" : "1";
  return `<div class="param-row">
    <div><div>${esc(p.label)}</div></div>
    <div><input class="input input--num" type="number" step="${step}" value="${p.value}" data-key="${esc(p.key)}" /> <span class="muted">${esc(p.unit)}</span></div>
    <div class="note">${esc(p.note)} <span class="st">${paramStatusTag(p.status)}</span></div>
  </div>`;
}
function paramModelStrip(m) {
  return `<span class="chip">月营收<b>${money(m.base.monthly_revenue)}</b></span>
    <span class="chip">固定费用<b>${money(m.fixed_total)}</b></span>
    <span class="chip">变动成本率<b>${pct(m.variable_total)}</b></span>
    <span class="chip">边际贡献率<b>${pct(m.cm_rate)}</b></span>
    <span class="chip">会计 BEP<b>${money(m.bep_accounting.monthly_revenue)}</b></span>
    <span class="chip">现金流 BEP<b>${money(m.bep_cash.monthly_revenue)}</b></span>
    <span class="chip chip--ok">预估月利润<b>${money(m.profit)}</b></span>
    <span class="chip">安全边际率<b>${pct(m.safety_margin)}</b></span>`;
}
function renderThresholdGroup(list) {
  return THRESHOLD_SUBGROUPS.map(([sg, title]) => {
    const items = list.filter((p) => thresholdGroupOf(p.key) === sg);
    if (!items.length) return "";
    return `<div class="param-subgroup"><h4 class="param-sub">${esc(title)}</h4>${items.map(renderGroupParamRow).join("")}</div>`;
  }).join("") + list.filter((p) => !thresholdGroupOf(p.key)).map(renderGroupParamRow).join("");
}
function renderGroupStores(summary) {
  const box = $("params-stores");
  if (!summary || !summary.length) { box.innerHTML = ""; return; }
  box.innerHTML = `<div class="panel"><h3>各门店独立参数模型 <span class="muted">· 集团汇总依据</span></h3>
    <div class="table-wrap"><table><thead><tr><th class="text">门店</th><th>月营收</th><th>月固定费用</th><th>边际贡献率</th><th>会计 BEP</th><th>预估月利润</th><th class="text">操作</th></tr></thead>
    <tbody>${summary.map((x) => `<tr><td class="text">${esc(x.name)} <span class="muted">${esc(x.code || "")}</span></td><td>${money(x.monthly_revenue)}</td><td>${money(x.fixed_total)}</td><td>${pct(x.cm_rate)}</td><td>${money(x.bep_accounting)}</td><td>${money(x.profit)}</td><td class="text"><button type="button" class="btn btn--sm btn--ghost" data-open-store="${esc(x.code || "")}">门店档案</button></td></tr>`).join("")}</tbody></table></div>
    <p class="muted">点击「门店档案」进入该店，在同一页维护门店信息与独立经营参数；集团参数由本页统一维护。</p></div>`;
  box.querySelectorAll("[data-open-store]").forEach((b) => {
    b.addEventListener("click", () => {
      baseStoreState.code = b.getAttribute("data-open-store");
      try { history.replaceState(null, "", "#/base-stores"); } catch { /* ignore */ }
      showGroup("base", "base-stores");
    });
  });
}
async function loadParams() {
  const d = await callTool("get_params", {});
  const ps = d.params || [];
  $("params-kpis").innerHTML = paramKpiCards(d.model);

  const pendingN = ps.filter((p) => String(p.status || "").includes("待实测校准")).length;
  $("params-pending-note").textContent = `共 ${ps.length} 项 · 待实测校准 ${pendingN} 项 · 其余 ${ps.length - pendingN} 项`;
  document.querySelectorAll("[data-pfilter]").forEach((b) => {
    b.classList.toggle("is-on", (b.getAttribute("data-pfilter") === "pending") === paramsFilter.pending);
    if (!b.dataset.bound) {
      b.dataset.bound = "1";
      b.addEventListener("click", () => {
        paramsFilter.pending = b.getAttribute("data-pfilter") === "pending";
        void loadParams();
      });
    }
  });

  const by = {};
  ps.forEach((p) => { (by[p.group_name] = by[p.group_name] || []).push(p); });
  $("params-root").innerHTML = GROUP_PARAM_GROUPS.map(([g]) => {
    const meta = GROUP_PARAM_META[g] || { title: g, desc: "" };
    let list = by[g] || [];
    if (paramsFilter.pending) list = list.filter((p) => String(p.status || "").includes("待实测校准"));
    if (!list.length) return "";
    const body = g === "threshold" ? renderThresholdGroup(list) : list.map(renderGroupParamRow).join("");
    return `<div class="panel param-panel param-panel--${meta.tone || "acid"}">
      <h3>${esc(meta.title)} <span class="muted">· ${list.length} 项</span></h3>
      <p class="muted">${esc(meta.desc)}</p>
      ${body}
    </div>`;
  }).join("") || '<p class="muted">当前筛选条件下没有参数。</p>';

  renderGroupStores(d.stores_summary);

  $("params-root").querySelectorAll("input[data-key]").forEach((inp) => {
    inp.addEventListener("change", async () => {
      try {
        const r = await callTool("set_param", { key: inp.getAttribute("data-key"), value: inp.value });
        inp.style.borderColor = "#34d399";
        setTimeout(() => { inp.style.borderColor = ""; }, 900);
        setStatus("params-note", r.summary || "已保存并重算集团模型", "ok");
        await loadParams();
      } catch (err) { alert(String(err.message || err)); }
    });
  });
}

/* ================= 标准成本 ================= */
async function loadBom() {
  const d = await callTool("get_bom", {});
  $("bom-cards").innerHTML = `<table><thead><tr>
    <th>编码</th><th class="text">菜品</th><th class="text">部位</th><th>摆盘g</th><th>净料率</th><th>毛料g</th><th>进价元/kg</th><th>单份成本</th><th>堂食售价</th><th>堂食毛利</th><th>毛利率</th><th>上限成本</th><th>上限毛利率</th><th>外卖到手</th><th>外卖毛利</th><th>外卖毛利率</th>
    </tr></thead><tbody>${(d.bom || []).map((r) => `<tr>
      <td>${esc(r.code)}</td><td class="text">${esc(r.name)}</td><td class="text">${esc(r.cut)}</td>
      <td>${num(r.plate_g, 0)}</td><td>${num(r.net_rate, 2)}</td><td>${num(r.gross_g, 1)}</td><td>${num(r.price_kg, 0)}</td>
      <td>${num(r.cost, 2)}</td><td>${num(r.sell_price, 0)}</td><td>${num(r.margin, 2)}</td><td>${pct(r.margin_rate)}</td>
      <td>${num(r.upper_cost, 2)}</td><td>${pct(r.upper_margin_rate)}</td><td>${num(r.takeout_take, 2)}</td><td>${num(r.takeout_margin, 2)}</td><td>${pct(r.takeout_margin_rate)}</td>
    </tr>`).join("")}</tbody></table>
    <p class="muted" style="margin-top:8px">平均食材成本率 ${pct(d.avg_cost_rate)}（堂食口径：单份成本 ÷ 售价）。外卖口径：标价=堂食价×1.15，平台佣金 12%，包材 1.5 元/份。</p>`;

  $("bom-cuts").innerHTML = `<table><thead><tr><th class="text">部位</th><th>进价(元/kg)</th><th>净料率</th><th>摆盘(g)</th><th>公差(±g)</th><th>售价(元)</th><th>经验系数</th><th>每头出成kg</th><th class="text">数据状态</th></tr></thead><tbody>${(d.cuts || []).map((c) => `<tr>
    <td class="text">${esc(c.name)}</td>
    <td><input class="input input--num" type="number" step="1" value="${c.price}" data-cut="${esc(c.name)}" data-f="price" /></td>
    <td><input class="input input--num" type="number" step="0.01" value="${c.net_rate}" data-cut="${esc(c.name)}" data-f="net_rate" /></td>
    <td><input class="input input--num" type="number" step="1" value="${c.plate_g}" data-cut="${esc(c.name)}" data-f="plate_g" /></td>
    <td>${num(c.tolerance_g, 0)}</td>
    <td><input class="input input--num" type="number" step="1" value="${c.price_menu}" data-cut="${esc(c.name)}" data-f="price_menu" /></td>
    <td>${num(c.exp_coef, 2)}</td><td>${num(c.cow_kg, 1)}</td><td class="text"><span class="tag tag--warn">${esc(c.status)}</span></td>
  </tr>`).join("")}</tbody></table>`;
  $("bom-cuts").querySelectorAll("input[data-cut]").forEach((inp) => {
    inp.addEventListener("change", async () => {
      try { await callTool("update_cut", { name: inp.getAttribute("data-cut"), [inp.getAttribute("data-f")]: inp.value }); await loadBom(); }
      catch (err) { alert(String(err.message || err)); }
    });
  });

  const rc = await callTool("get_recipes", {});
  $("bom-recipes").innerHTML = `<div class="rec-grid">${(rc.recipes || []).map((g) => `<div class="rec-card">
    <h4>${esc(g.code)} · ${esc(g.name)}</h4>
    ${g.items.map((i) => `<div class="row"><span>${esc(i.ingredient)} ${num(i.grams, 0)}g × ${num(i.price_per_kg, 1)}</span><b>${num(i.cost, 2)}</b></div>`).join("")}
    <div class="row" style="margin-top:6px;border-top:1px solid var(--line);padding-top:6px"><span>单份成本 / 售价</span><b>${num(g.cost, 2)} / ${num(g.sell_price, 0)}</b></div>
    <div class="row"><span>毛利率</span><b>${pct(g.margin_rate)}</b></div>
  </div>`).join("")}</div>`;
}

/* ================= 整牛分割 ================= */
async function loadWholeCow() {
  const d = await callTool("get_wholecow", {});
  $("wc-summary").innerHTML = `<span class="chip">整牛采购总成本<b>${money(d.total_cost)}</b></span>
    <span class="chip">胴体重<b>${num(d.carcass_weight, 1)} kg</b></span>
    <span class="chip">胴体单价<b>${money(d.carcass_unit_price)}/kg</b></span>
    <span class="chip chip--warn">边角料冲减<b>${money(d.offcut_total)}</b></span>
    <span class="chip chip--ok">待分摊净成本<b>${money(d.allocable)}</b></span>
    <span class="chip">部位出成合计<b>${num(d.parts_kg, 1)} kg</b></span>`;
  $("wc-table").innerHTML = `<table><thead><tr><th class="text">部位</th><th>每头出成kg</th><th>出成占比</th><th>售价</th><th>经验系数</th><th>相对售价法分摊额</th><th>相对售价法单位成本</th><th>系数法分摊额</th><th>系数法单位成本</th><th>参考进价</th><th>与参考差异</th></tr></thead>
    <tbody>${(d.rows || []).map((r) => `<tr><td class="text">${esc(r.name)}</td><td>${num(r.cow_kg, 1)}</td><td>${pct(r.kg_share)}</td><td>${num(r.price_menu, 0)}</td><td>${num(r.exp_coef, 2)}</td>
      <td>${money(r.alloc_rel)}</td><td>${num(r.unit_cost_rel, 2)}</td><td>${money(r.alloc_coef)}</td><td>${num(r.unit_cost_coef, 2)}</td><td>${num(r.ref_price, 0)}</td><td>${num(r.gap_vs_ref, 2)}</td></tr>`).join("")}</tbody>
    <tfoot><tr><td>合计</td><td>${num(d.parts_kg, 1)}</td><td>—</td><td>—</td><td>—</td><td>${money(d.allocable)}</td><td>—</td><td>${money(d.allocable)}</td><td>—</td><td>—</td><td>—</td></tr></tfoot></table>`;
  $("wc-offcuts").innerHTML = `<table><thead><tr><th class="text">边角料/副产品</th><th>产出kg</th><th class="text">去向</th><th>计价(元/kg)</th><th>冲减金额</th><th class="text">单据</th><th class="text">备注</th></tr></thead>
    <tbody>${(d.offcuts || []).map((o) => `<tr><td class="text">${esc(o.item)}</td><td>${num(o.kg, 1)}</td><td class="text">${esc(o.destination)}</td><td>${num(o.price, 0)}</td><td>${money(o.kg * o.price)}</td><td class="text">${esc(o.doc)}</td><td class="text muted">${esc(o.note)}</td></tr>`).join("")}</tbody>
    <tfoot><tr><td>合计</td><td>—</td><td>—</td><td>—</td><td>${money(d.offcut_total)}</td><td></td><td></td></tr></tfoot></table>`;
  const cs = d.case;
  if (cs) {
    $("wc-case").innerHTML = `<div class="strip">
        <span class="chip">案例采购总成本<b>${money(cs.total_cost)}/头</b></span>
        <span class="chip">可售净肉<b>${num(cs.net_jin, 0)} 斤 · ${num(cs.net_kg, 0)} kg</b></span>
        <span class="chip chip--warn">案例平均单位成本<b>${money(cs.avg_unit_cost)}/kg</b></span>
        <span class="chip">演示基线胴体单价<b>${money(cs.base_avg_unit_cost)}/kg</b></span>
        <span class="chip">副产品冲减<b>${money(cs.byproduct_per_cow)}/头</b></span>
      </div>
      <p class="muted">${esc(cs.assumption)}。<b>${(cs.negative_margin_dishes || []).length ? "该案例下毛利为负的菜品：" + cs.negative_margin_dishes.join("、") : "该案例下全部鲜切菜品单份毛利仍为正，但毛利率明显收窄。"}</b></p>
      <div class="table-wrap"><table><thead><tr><th class="text">部位</th><th>出成 kg</th><th>分摊额</th><th>案例单位成本</th><th>基线单位成本</th><th>菜品售价(元/份)</th><th>单份成本</th><th>单份毛利</th><th>毛利率</th></tr></thead>
        <tbody>${(cs.rows || []).map((r, i) => { const dd = (cs.dishes || [])[i] || {}; return `<tr><td class="text">${esc(r.name)}</td><td>${num(r.kg, 1)}</td><td>${money(r.alloc)}</td><td>${num(r.unit_cost, 2)}</td><td>${num(r.base_unit_cost, 2)}</td>
          <td>${num(dd.sell, 0)}</td><td>${num(dd.cost_plate, 2)}</td><td class="${dd.gross_plate <= 0 ? "stat--danger" : ""}">${num(dd.gross_plate, 2)}</td><td>${pct(dd.margin_rate)}</td></tr>`; }).join("")}</tbody></table></div>`;
  }
}

/* ================= 日清对账 ================= */
const dailyState = { sub: "cash", date: "", light: "", dim: "" };
function initDailyTabs() {
  $("daily-tabs").querySelectorAll(".subtab").forEach((b) => {
    b.addEventListener("click", () => {
      dailyState.sub = b.getAttribute("data-sub");
      dailyState.date = ""; dailyState.light = ""; dailyState.dim = "";
      $("daily-tabs").querySelectorAll(".subtab").forEach((x) => x.classList.toggle("is-on", x === b));
      void loadDaily();
    });
  });
}
async function loadDaily() {
  try { await renderLightBoard(); } catch (err) { console.warn("lightBoard", err); }
  if (dailyState.sub === "cash") return renderCash();
  if (dailyState.sub === "beef") return renderBeef();
  return renderVoucher();
}
/* 日清红黄绿灯看板：按日 × 资金 / 食材 / 券核销 */
function lightDot(c) {
  const cls = c.r ? "tag--danger" : c.y ? "tag--warn" : "tag--ok";
  const tx = c.r ? `红 ${c.r}` : c.y ? `黄 ${c.y}` : `绿 ${c.g}`;
  return `<span class="tag ${cls}">${tx}</span>`;
}
async function renderLightBoard() {
  const rg = gRange();
  const d = await callTool("light_board", rg);
  const days = d.days || [];
  const t = d.totals || { g: 0, y: 0, r: 0 };
  const cap = (x) => (x > 0 ? `<b>${x}</b>` : "—");
  $("light-board").innerHTML = `
    <div class="strip">
      <span class="chip">期间<b>${esc(gLabel())}</b></span>
      <span class="chip chip--ok">绿<b>${t.g}</b></span><span class="chip chip--warn">黄<b>${t.y}</b></span><span class="chip chip--danger">红<b>${t.r}</b></span>
      <span class="chip">有红灯天数<b>${days.filter((x) => x.worst === "红").length}</b></span>
    </div>
    <div class="table-wrap" style="max-height:260px;overflow:auto"><table>
      <thead><tr><th class="text">日期</th><th>资金·绿</th><th>资金·黄</th><th>资金·红</th><th>食材·绿</th><th>食材·黄</th><th>食材·红</th><th>券·绿</th><th>券·黄</th><th>券·红</th><th class="text">当日最差</th></tr></thead>
      <tbody>${days.slice().reverse().map((x) => `<tr>
        <td class="text">${esc(x.date)}</td>
        <td>${cap(x.cash.g)}</td><td>${cap(x.cash.y)}</td><td class="${x.cash.r ? "tag--danger" : ""}">${cap(x.cash.r)}</td>
        <td>${cap(x.beef.g)}</td><td>${cap(x.beef.y)}</td><td class="${x.beef.r ? "tag--danger" : ""}">${cap(x.beef.r)}</td>
        <td>${cap(x.voucher.g)}</td><td>${cap(x.voucher.y)}</td><td class="${x.voucher.r ? "tag--danger" : ""}">${cap(x.voucher.r)}</td>
        <td class="text">${lightTag(x.worst)}</td></tr>`).join("")}</tbody></table></div>
    <div style="margin-top:8px"><details><summary class="muted">红灯明细（${(d.reds || []).length} 条，按日期倒序）</summary>
      <div class="table-wrap" style="max-height:260px;overflow:auto;margin-top:6px"><table><thead><tr><th class="text">日期</th><th class="text">维度</th><th class="text">对象</th><th>数值</th><th class="text">原因 / 说明</th><th class="text">状态</th></tr></thead>
      <tbody>${(d.reds || []).map((r) => `<tr><td class="text">${esc(r.date)}</td><td class="text">${esc(r.kind)}</td><td class="text">${esc(r.dim)}</td><td>${num(r.amt, 2)}</td><td class="text muted">${esc(r.reason || "")}</td><td class="text">${esc(r.status || "")}</td></tr>`).join("")}</tbody></table></div></details></div>`;
}
function filterSelect(id, options, current) {
  return `<select id="${id}" class="input"><option value="">全部</option>${options.map((o) => `<option value="${esc(o.v)}" ${o.v === current ? "selected" : ""}>${esc(o.t)}</option>`).join("")}</select>`;
}
async function renderCash() {
  const rg = gRange();
  const d = await callTool("get_cash_daily", { date_from: rg.date_from, date_to: rg.date_to, channel: dailyState.dim, light: dailyState.light });
  const lmap = {}; (d.lights || []).forEach((x) => { lmap[x.light] = x.n; });
  $("daily-filters").innerHTML =
    `<span class="chip">期间（全局）<b>${esc(gLabel())}</b></span>` +
    filterSelect("f-dim", (d.channels || []).map((x) => ({ v: x, t: x })), dailyState.dim) +
    filterSelect("f-light", [{ v: "绿", t: "绿" }, { v: "黄", t: "黄" }, { v: "红", t: "红" }], dailyState.light);
  bindFilters();
  const totalDiff = (d.summary || []).reduce((a, r) => a + (r.diff || 0), 0);
  $("daily-body").innerHTML = `
    <div class="strip">
      <span class="chip">绿<b>${lmap["绿"] || 0}</b></span><span class="chip chip--warn">黄<b>${lmap["黄"] || 0}</b></span><span class="chip chip--danger">红<b>${lmap["红"] || 0}</b></span>
      <span class="chip">差异合计<b>${money(totalDiff)}</b></span><span class="chip">明细<b>${(d.rows || []).length} 条</b></span>
    </div>
    <div class="panel"><h3>通道汇总（本期）</h3><div class="table-wrap"><table><thead><tr><th class="text">收款通道</th><th>笔数</th><th>系统应收</th><th>实收</th><th>差异</th><th>绿</th><th>黄</th><th>红</th></tr></thead>
      <tbody>${(d.summary || []).map((r) => `<tr><td class="text">${esc(r.channel)}</td><td>${r.n}</td><td>${money(r.receivable)}</td><td>${money(r.received)}</td><td>${money(r.diff)}</td><td>${r.g}</td><td>${r.y}</td><td>${r.r}</td></tr>`).join("")}</tbody></table></div></div>
    <div class="panel"><h3>资金日清明细</h3><div class="table-wrap" style="max-height:520px;overflow:auto"><table><thead><tr><th class="text">日期</th><th class="text">班次</th><th class="text">收款通道</th><th>系统应收</th><th>实收</th><th>差异</th><th>差异率</th><th>灯号</th><th class="text">差异原因</th><th class="text">处理状态</th><th class="text">交班/复核</th><th class="text">备注</th></tr></thead>
      <tbody>${(d.rows || []).map((r) => `<tr><td class="text">${esc(r.date)}</td><td class="text">${esc(r.shift)}</td><td class="text">${esc(r.channel)}</td><td>${money(r.receivable)}</td><td>${money(r.received)}</td><td>${money(r.diff)}</td><td>${num((r.diff_rate || 0) * 100, 2)}%</td><td>${lightTag(r.light)}</td><td class="text">${esc(r.reason)}</td><td class="text">${esc(r.status)}</td><td class="text">${esc(r.cashier)}/${esc(r.reviewer)}</td><td class="text muted">${esc(r.memo)}</td></tr>`).join("")}</tbody></table></div></div>`;
}
async function renderBeef() {
  const rg = gRange();
  const d = await callTool("get_beef_daily", { date_from: rg.date_from, date_to: rg.date_to, cut: dailyState.dim, light: dailyState.light });
  const lmap = {}; (d.lights || []).forEach((x) => { lmap[x.light] = x.n; });
  $("daily-filters").innerHTML =
    `<span class="chip">期间（全局）<b>${esc(gLabel())}</b></span>` +
    filterSelect("f-dim", (d.cuts || []).map((x) => ({ v: x, t: x })), dailyState.dim) +
    filterSelect("f-light", [{ v: "绿", t: "绿" }, { v: "黄", t: "黄" }, { v: "红", t: "红" }], dailyState.light);
  bindFilters();
  $("daily-body").innerHTML = `
    <div class="strip">
      <span class="chip">绿<b>${lmap["绿"] || 0}</b></span><span class="chip chip--warn">黄<b>${lmap["黄"] || 0}</b></span><span class="chip chip--danger">红<b>${lmap["红"] || 0}</b></span>
      <span class="chip">明细<b>${(d.rows || []).length} 条</b></span>
    </div>
    <div class="panel"><h3>按部位汇总（本期）</h3><div class="table-wrap"><table><thead><tr><th class="text">部位</th><th>入库kg</th><th>标准净料kg</th><th>实际出成kg</th><th>损耗kg</th><th>平均损耗率</th><th>平均出成偏差</th><th>绿</th><th>黄</th><th>红</th></tr></thead>
      <tbody>${(d.summary || []).map((r) => `<tr><td class="text">${esc(r.cut)}</td><td>${num(r.in_kg, 1)}</td><td>${num(r.std_net_kg, 1)}</td><td>${num(r.actual_kg, 1)}</td><td>${num(r.loss_kg, 2)}</td><td>${pct(r.loss_rate)}</td><td>${num((r.yield_dev || 0) * 100, 2)}pt</td><td>${r.g}</td><td>${r.y}</td><td>${r.r}</td></tr>`).join("")}</tbody></table></div></div>
    <div class="panel"><h3>牛肉食材日清明细</h3><div class="table-wrap" style="max-height:520px;overflow:auto"><table><thead><tr><th class="text">日期</th><th class="text">部位</th><th>期初kg</th><th>入库kg</th><th class="text">单据</th><th>标准净料率</th><th>标准净料kg</th><th>实际出成kg</th><th>出成率</th><th>出成偏差pt</th><th>理论销量kg</th><th>期末kg</th><th>损耗kg</th><th>损耗率</th><th>灯号</th><th class="text">差异说明</th></tr></thead>
      <tbody>${(d.rows || []).map((r) => `<tr><td class="text">${esc(r.date)}</td><td class="text">${esc(r.cut)}</td><td>${num(r.open_kg, 2)}</td><td>${num(r.in_kg, 1)}</td><td class="text">${esc(r.doc_no)}</td><td>${num(r.std_rate, 2)}</td><td>${num(r.std_net_kg, 2)}</td><td>${num(r.actual_kg, 2)}</td><td>${pct(r.yield_rate)}</td><td>${num((r.yield_dev || 0) * 100, 2)}</td><td>${num(r.theory_kg, 2)}</td><td>${num(r.close_kg, 2)}</td><td>${num(r.loss_kg, 2)}</td><td>${pct(r.loss_rate)}</td><td>${lightTag(r.light)}</td><td class="text muted">${esc(r.note)}</td></tr>`).join("")}</tbody></table></div></div>`;
}
async function renderVoucher() {
  const rg = gRange();
  const d = await callTool("get_vouchers", { platform: dailyState.dim, date_from: rg.date_from, date_to: rg.date_to });
  $("daily-filters").innerHTML = `<span class="chip">期间（全局）<b>${esc(gLabel())}</b></span>` + filterSelect("f-dim", [{ v: "抖音", t: "抖音" }, { v: "美团", t: "美团" }], dailyState.dim);
  bindFilters();
  $("daily-body").innerHTML = `
    <div class="panel"><h3>按券种汇总</h3><div class="table-wrap"><table><thead><tr><th class="text">平台</th><th class="text">券种/套餐</th><th>核销张数</th><th>券面核销额</th><th>实收金额</th><th>平台服务费</th><th>达人佣金</th><th>净到账</th><th>到账差异</th></tr></thead>
      <tbody>${(d.summary || []).map((r) => `<tr><td class="text">${esc(r.platform)}</td><td class="text">${esc(r.coupon)}</td><td>${r.qty}</td><td>${money(r.face_amount)}</td><td>${money(r.paid_amount)}</td><td>${money(r.service_fee)}</td><td>${money(r.talent_fee)}</td><td>${money(r.net)}</td><td>${money(r.bank_diff)}</td></tr>`).join("")}</tbody></table></div></div>
    <div class="panel"><h3>代金券核销明细</h3><div class="table-wrap" style="max-height:520px;overflow:auto"><table><thead><tr><th class="text">日期</th><th class="text">平台</th><th class="text">券种/套餐</th><th>券面额</th><th>售价</th><th>折扣率</th><th>张数</th><th>券面核销额</th><th>实收</th><th>服务费</th><th>达人佣金</th><th>净到账</th><th>后台实到</th><th>到账差异</th><th>灯号</th></tr></thead>
      <tbody>${(d.rows || []).map((r) => `<tr><td class="text">${esc(r.date)}</td><td class="text">${esc(r.platform)}</td><td class="text">${esc(r.coupon)}</td><td>${num(r.face, 0)}</td><td>${num(r.paid, 0)}</td><td>${pct(r.discount)}</td><td>${r.qty}</td><td>${money(r.face_amount)}</td><td>${money(r.paid_amount)}</td><td>${money(r.service_fee)}</td><td>${money(r.talent_fee)}</td><td>${money(r.net)}</td><td>${money(r.bank_received)}</td><td>${money(r.bank_diff)}</td><td>${lightTag(r.light)}</td></tr>`).join("")}</tbody></table></div></div>`;
}
function bindFilters() {
  const fdim = $("f-dim"); if (fdim) fdim.addEventListener("change", () => { dailyState.dim = fdim.value; void loadDaily(); });
  const fl = $("f-light"); if (fl) fl.addEventListener("change", () => { dailyState.light = fl.value; void loadDaily(); });
}

/* ================= 渠道穿透 ================= */
async function loadChannels() {
  const d = await callTool("get_channels", {});
  const ck = d.checks || {};
  $("ch-checks").innerHTML = `<span class="chip ${ck.shares_ok ? "chip--ok" : "chip--danger"}">占比合计<b>${pct(ck.shares_sum, 1)} ${ck.shares_ok ? "✓" : "⚠"}</b></span>
    <span class="chip">加权边际贡献率<b>${pct(ck.weighted_cm)}</b></span>
    <span class="chip ${ck.cross_ok ? "chip--ok" : "chip--warn"}">与全店口径差<b>${num((ck.cross_gap_pp || 0) * 100, 1)}pt ${ck.cross_ok ? "✓" : "⚠"}</b></span>
    <span class="chip chip--acid">渠道穿透 BEP<b>${money(ck.bep_channel)}</b></span>`;
  const inp = (name, f, v) => `<input class="input input--num" type="number" step="0.005" value="${v}" data-ch="${esc(name)}" data-f="${f}" />`;
  $("ch-table").innerHTML = `<table><thead><tr><th class="text">渠道</th><th>实收占比</th><th>活动折扣率</th><th>平台佣金率</th><th>投流/达人率</th><th>标价食材率</th><th>包材率</th><th>税金率</th><th>折算食材率</th><th>变动成本率</th><th>边际贡献率</th><th>加权贡献</th></tr></thead>
    <tbody>${(d.channels || []).map((r) => `<tr>
      <td class="text">${esc(r.name)}</td>
      <td>${inp(r.name, "share", r.share)}</td><td>${inp(r.name, "discount", r.discount)}</td><td>${inp(r.name, "commission", r.commission)}</td>
      <td>${inp(r.name, "traffic", r.traffic)}</td><td>${inp(r.name, "food_rate", r.food_rate)}</td><td>${inp(r.name, "packaging", r.packaging)}</td><td>${inp(r.name, "tax", r.tax)}</td>
      <td>${pct(r.food_adj)}</td><td>${pct(r.vcr)}</td><td><b>${pct(r.cm)}</b></td><td>${pct(r.weighted_cm, 2)}</td></tr>`).join("")}</tbody></table>
    <p class="muted" style="margin-top:8px">全部为 0–1 小数（21% 填 0.21）。改任意格即重算；占比合计需 = 100%，加权边际贡献与全店边际贡献率差 ≤ 2pt。</p>`;
  $("ch-table").querySelectorAll("input[data-ch]").forEach((el) => {
    el.addEventListener("change", async () => {
      try { await callTool("update_channel", { name: el.getAttribute("data-ch"), [el.getAttribute("data-f")]: el.value }); await loadChannels(); }
      catch (err) { alert(String(err.message || err)); }
    });
  });
  $("ch-notes").innerHTML = (d.channels || []).map((r) => `<div>· ${esc(r.name)}：折扣 ${pct(r.discount)} 把标价食材率 ${pct(r.food_rate)} 抬到 ${pct(r.food_adj)}，边际贡献 ${pct(r.cm)}（实收占比 ${pct(r.share, 0)}）</div>`).join("");
}

/* ================= BEP 模型 ================= */
function heatCell(v, fmt, isProfit) {
  const neg = Number(v) < 0;
  const cls = (isProfit ? (neg ? "neg" : "pos") : (neg ? "neg" : "pos"));
  return `<td class="${cls}">${fmt(v)}</td>`;
}
async function loadBep() {
  const d = await callTool("get_bep", {});
  const m = d.model; const s = d.sensitivity;
  $("bep-cards").innerHTML = `
    <div class="stat stat--acid"><div class="stat__label">会计 BEP 月营收</div><div class="stat__num">${money(m.bep_accounting.monthly_revenue)}</div><div class="stat__hint">日 ${money(m.bep_accounting.daily_revenue)} · ${num(m.bep_accounting.daily_guests, 0)} 人次 · 翻台 ${num(m.bep_accounting.turnover, 2)}</div></div>
    <div class="stat"><div class="stat__label">现金流 BEP 月营收</div><div class="stat__num">${money(m.bep_cash.monthly_revenue)}</div><div class="stat__hint">比会计口径高 ${money(m.bep_cash.gap_vs_accounting)}</div></div>
    <div class="stat"><div class="stat__label">渠道穿透 BEP 月营收</div><div class="stat__num">${money(m.channel_checks.bep_channel)}</div><div class="stat__hint">加权边际贡献 ${pct(m.channel_checks.weighted_cm)}</div></div>
    <div class="stat ${m.profit >= 0 ? "stat--ok" : "stat--danger"}"><div class="stat__label">预估月利润</div><div class="stat__num">${money(m.profit)}</div><div class="stat__hint">月营收 ${money(m.base.monthly_revenue)}</div></div>
    <div class="stat"><div class="stat__label">安全边际率</div><div class="stat__num">${pct(m.safety_margin)}</div><div class="stat__hint">月现金流盈余 ${money(m.cash_surplus)}</div></div>`;

  $("bep-acct").innerHTML = `<div class="strip"><span class="chip">月营收<b>${money(m.base.monthly_revenue)}</b></span><span class="chip">边际贡献率<b>${pct(m.cm_rate)}</b></span></div>
    <ul class="doc-list"><li>月固定费用 = ${money(m.fixed_total)}（房租/物业/人工/营销/折旧${""}）</li><li>变动成本率合计 = ${pct(m.variable_total)} → 边际贡献率 = ${pct(m.cm_rate)}</li><li>会计 BEP = ${money(m.fixed_total)} ÷ ${pct(m.cm_rate)} = <b>${money(m.bep_accounting.monthly_revenue)}</b></li><li>BEP 日均营收 ${money(m.bep_accounting.daily_revenue)} / 日均客流 ${num(m.bep_accounting.daily_guests, 0)} 人次 / 翻台 ${num(m.bep_accounting.turnover, 2)}</li><li>安全边际率 = (${money(m.base.monthly_revenue)} − ${money(m.bep_accounting.monthly_revenue)}) ÷ ${money(m.base.monthly_revenue)} = ${pct(m.safety_margin)}</li></ul>`;
  $("bep-cash").innerHTML = `<div class="strip"><span class="chip">付现固定成本<b>${money(m.cash_fixed)}</b></span><span class="chip">现金流调整项<b>${money(m.cashflow_total)}</b></span></div>
    <ul class="doc-list"><li>付现固定成本 = 固定费用 ${money(m.fixed_total)} − 折旧摊销 + 现金流调整 ${money(m.cashflow_total)} = ${money(m.cash_fixed)}</li><li>现金流 BEP = ${money(m.cash_fixed)} ÷ ${pct(m.cm_rate)} = <b>${money(m.bep_cash.monthly_revenue)}</b></li><li>月现金流盈余 = ${money(m.base.monthly_revenue)} × ${pct(m.cm_rate)} − ${money(m.cash_fixed)} = <b>${money(m.cash_surplus)}</b></li><li>提示：利息已在会计口径费用化时，本息项只计本金，避免重复。</li></ul>`;

  const yFmt = (v) => (Math.round(v / 100) / 10).toFixed(1);
  const sensTable = (title, rows, cols, matrix, fmt, curRow, curCol, isProfit) => `
    <h4 style="margin:14px 0 6px;color:var(--fg)">${title}</h4>
    <div class="table-wrap"><table class="heat"><thead><tr><th class="rowh">${title.includes("翻台") && !title.includes("×") ? "客单价↓ / 牛肉率→" : "翻台率↓ / 牛肉率→"}</th>${cols.map((c) => `<th>${Math.round(c * 100)}%</th>`).join("")}</tr></thead>
    <tbody>${rows.map((r, i) => `<tr><td class="rowh">${r}</td>${matrix[i].map((v, j) => `<td class="${(isProfit ? v < 0 : v < 0) ? "neg" : "pos"} ${i === curRow && j === curCol ? "cur" : ""}">${fmt(v)}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
  const curRow = s.turnovers.findIndex((t) => Math.abs(t - s.current.turnover) < 0.26);
  const curCol = s.beef_rates.findIndex((b) => Math.abs(b - s.current.beef_rate) < 0.0101);
  const curTicketRow = s.tickets.findIndex((t) => Math.abs(t - s.current.ticket) < 2.6);
  $("bep-sens").innerHTML =
    `<p class="muted">行=翻台率 / 客单价，列=牛肉食材成本率；绿色=盈利（或所需翻台安全），红色=亏损（缺口）。高亮格为当前参数最近基准。</p>` +
    sensTable("表 1 会计口径月度利润（元）", s.turnovers, s.beef_rates, s.profit, (v) => (v / 1000).toFixed(1) + "k", curRow, curCol, true) +
    sensTable("表 2 会计 BEP 所需翻台率（客单价 × 牛肉率）", s.tickets, s.beef_rates, s.bep_turnover, (v) => num(v, 2), curTicketRow, curCol, false) +
    sensTable("表 3 现金流月度盈余（元）", s.turnovers, s.beef_rates, s.cash, (v) => (v / 1000).toFixed(1) + "k", curRow, curCol, true);

  const sts = d.stores || [];
  $("bep-stores").innerHTML = `<table><thead><tr><th class="text">门店</th><th>边际贡献率</th><th>月固定费用</th><th>估算月营收</th><th>会计 BEP</th><th>现金流 BEP</th><th>渠道穿透 BEP</th><th>安全边际(会计)</th><th>安全边际(现金流)</th><th>渠道净贡献合计</th><th>堂食</th><th>团购</th><th>外卖</th><th>月现金流盈余</th></tr></thead>
    <tbody>${sts.map((r) => `<tr><td class="text"><b>${esc(r.name)}</b><div class="muted" style="font-size:11px">${esc(r.revenue_basis)}</div></td>
      <td>${pct(r.cm_rate)}</td><td>${money(r.fixed_total)}</td>
      <td>${money(r.monthly_revenue)}</td><td>${money(r.bep_acct)}</td><td>${money(r.bep_cash)}</td><td>${money(r.bep_channel)}</td>
      <td>${pct(r.safety_acct)}</td><td>${pct(r.safety_cash)}</td><td><b>${money(r.channel_net_total)}</b></td>
      <td>${money(r.channel_dinein)}</td><td>${money(r.channel_groupon)}</td><td>${money(r.channel_takeout)}</td>
      <td class="${r.cash_surplus >= 0 ? "stat--ok" : "stat--danger"}">${money(r.cash_surplus)}</td></tr>`).join("")}</tbody></table>
    <p class="muted" style="margin-top:8px">固定费用：会计口径含折旧摊销；现金流口径 = 会计固定费用 − 折旧摊销 + 到期本息 / 分期 / 补缴 / 资本支出（取门店档案 · 现金流调整项）。渠道穿透 BEP 按渠道加权边际贡献率（与上方集团模型同一组渠道权重，可在「渠道穿透」调整后重算）。</p>`;
}

/* ================= 尽调与数据对接 ================= */
async function loadData() {
  const s = await callTool("get_sources", {});
  $("src-table").innerHTML = `<table><thead><tr><th class="text">数据源</th><th class="text">对接方式</th><th class="text">对应模块</th><th class="text">数据集</th><th class="text">最近导入</th><th>行数</th><th class="text">状态</th><th class="text">说明</th></tr></thead>
    <tbody>${(s.sources || []).map((r) => `<tr><td class="text">${esc(r.name)}</td><td class="text">${esc(r.kind)}</td><td class="text">${esc(r.target)}</td><td class="text">${esc(r.dataset)}</td><td class="text">${esc(r.last_import || "—")}</td><td>${r.rows || 0}</td><td class="text"><span class="tag ${r.status === "已导入" ? "tag--ok" : "tag--warn"}">${esc(r.status)}</span></td><td class="text muted">${esc(r.note)}</td></tr>`).join("")}</tbody></table>`;

  const d = await callTool("get_dd", {});
  const bs = d.by_status || {}; const br = d.by_risk || {};
  $("dd-stats").innerHTML = Object.keys(bs).map((k) => `<span class="chip">${esc(k)}<b>${bs[k]}</b></span>`).join("") + Object.keys(br).map((k) => `<span class="chip">风险 ${esc(k)}<b>${br[k]}</b></span>`).join("");
  const stOpts = ["待填", "进行中", "已确认", "已整改"];
  const rkOpts = ["待评", "高", "中", "低"];
  $("dd-table").innerHTML = `<table><thead><tr><th>#</th><th class="text">一级维度</th><th class="text">尽调事项</th><th class="text">优先级</th><th class="text">状态</th><th class="text">风险等级</th><th class="text">尽调发现/结论</th><th class="text">整改建议</th><th class="text">责任人</th><th class="text">截止日</th></tr></thead>
    <tbody>${(d.rows || []).map((r) => `<tr><td>${r.seq}</td><td class="text">${esc(r.dimension)}</td><td class="text" title="${esc(r.risk)}&#10;${esc(r.docs)}">${esc(r.item)}</td><td class="text">${esc(r.priority)}</td>
      <td><select class="input" data-dd="${r.id}" data-f="status">${stOpts.map((o) => `<option ${o === r.status ? "selected" : ""}>${o}</option>`).join("")}</select></td>
      <td><select class="input" data-dd="${r.id}" data-f="risk_level">${rkOpts.map((o) => `<option ${o === r.risk_level ? "selected" : ""}>${o}</option>`).join("")}</select></td>
      <td><input class="input" style="width:210px" data-dd="${r.id}" data-f="finding" value="${esc(r.finding)}" placeholder="填尽调发现" /></td>
      <td><input class="input" style="width:180px" data-dd="${r.id}" data-f="action" value="${esc(r.action)}" placeholder="整改建议" /></td>
      <td><input class="input" style="width:78px" data-dd="${r.id}" data-f="owner" value="${esc(r.owner)}" /></td>
      <td><input class="input" style="width:104px" type="date" data-dd="${r.id}" data-f="due_date" value="${esc(r.due_date)}" /></td></tr>`).join("")}</tbody></table>`;
  $("dd-table").querySelectorAll("[data-dd]").forEach((el) => {
    el.addEventListener("change", async () => {
      try { await callTool("update_dd", { item_id: Number(el.getAttribute("data-dd")), [el.getAttribute("data-f")]: el.value }); }
      catch (err) { alert(String(err.message || err)); }
    });
  });

  $("btn-import").onclick = async () => {
    try {
      setStatus("imp-status", "导入中…", "");
      const r = await callTool("import_csv", { dataset: $("imp-dataset").value, csv_text: $("imp-text").value, mode: $("imp-mode").value });
      setStatus("imp-status", r.summary || "已导入", "ok");
      await loadData();
    } catch (err) { setStatus("imp-status", String(err.message || err), "err"); }
  };
  $("btn-reset").onclick = async () => {
    if (!confirm("确认清空当前业务数据并重置为演示数据（mock）？")) return;
    try {
      const r = await callTool("reset_mock", { days: 14 });
      setStatus("imp-status", r.summary || "已重置", "ok");
      await loadData();
    } catch (err) { setStatus("imp-status", String(err.message || err), "err"); }
  };
}

/* ================= 部位图谱 ================= */
const atlasState = { sel: "吊龙", data: null };

// 潮汕牛肉常规分割里常见、但资料包 v0.2（11 个核算部位）未收录的参考分区：
// 仅作图谱补全展示（虚线描边），补录后才进入参数 / 整牛分摊 / BOM。
const ATLAS_REF = {
  "脖仁": { price: 120, net_rate: 0.85, plate_g: 120, price_menu: 45, cow_kg: 3.0, note: "颈背雪花（肩颈上方），潮汕火锅常称脖仁/雪花；前肩上方、吊龙之前。" },
  "三花趾": { price: 105, net_rate: 0.85, plate_g: 120, price_menu: 42, cow_kg: 2.5, note: "前腿下段（三花腱/牛前腱），与后腿的五花趾对应。" },
  "牛尾": { price: 40, net_rate: 0.60, plate_g: 0, price_menu: 0, cow_kg: 2.0, note: "尾根至尾尖；门店多用于熬汤/卤味，不作鲜切菜品。" },
  "牛骨": { price: 6, net_rate: 1.0, plate_g: 0, price_menu: 0, cow_kg: 4.0, note: "牛骨清汤锅底原料（02 配方 BOM 牛骨 6 元/kg），不是鲜切部位。" },
  "牛油": { price: 18, net_rate: 1.0, plate_g: 0, price_menu: 0, cow_kg: 2.4, note: "牛油/牛膘边，用于熬汤或牛油锅底；与「边角料冲减」台账对应。" },
};

function atlasApply(cuts) {
  const box = $("atlas-svg");
  const by = {};
  cuts.forEach((c) => { by[c.name] = c; });
  box.innerHTML = window.ATLAS_SVG || "";
  const svg = box.querySelector("svg");
  if (!svg) return;
  const prices = cuts.map((c) => c.price);
  const minP = Math.min(...prices), maxP = Math.max(...prices);
  svg.querySelectorAll(".cut-zone").forEach((el) => {
    const name = el.getAttribute("data-cut");
    const c = by[name];
    const sel = atlasState.sel === name;
    el.classList.toggle("is-ref", !c);
    el.classList.toggle("is-sel", sel);
    if (c) {
      const t = maxP > minP ? (c.price - minP) / (maxP - minP) : 0.5;
      el.style.setProperty("--zone-fill", `rgba(232, 255, 74, ${(0.07 + t * 0.22).toFixed(2)})`);
    }
    const pick = () => { atlasState.sel = name; renderAtlas(); };
    el.addEventListener("click", pick);
    el.addEventListener("keydown", (ev) => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); pick(); } });
  });
  svg.querySelectorAll("text[data-cut]").forEach((t) => {
    const name = t.getAttribute("data-cut");
    const c = by[name];
    t.classList.toggle("is-ref", !c);
    t.classList.toggle("is-sel-label", atlasState.sel === name);
    if (t.classList.contains("cut-price")) {
      t.textContent = c ? `¥${num(c.price, 0)}/kg · ${pct(c.net_rate, 0)}` : "未收录";
    }
  });
}

function atlasRefDetail(name) {
  const r = ATLAS_REF[name] || {};
  return `
    <div class="atlas-head"><h3>${esc(name)}</h3><span class="tag tag--muted">资料包未收录</span></div>
    <p class="muted" style="margin:6px 0 10px">该分区属于潮汕牛肉常规分割，但不在资料包 v0.2 的 11 个核算部位内：目前没有进价 / 净料率 / 摆盘 / BOM 参数，未进入标准成本与整牛分摊。</p>
    <div class="strip">
      <span class="chip">参考进价<b>¥${num(r.price || 0, 0)}/kg</b></span>
      <span class="chip">参考净料率<b>${pct(r.net_rate || 0, 0)}</b></span>
      <span class="chip">参考摆盘<b>${r.plate_g ? num(r.plate_g, 0) + "g" : "不适用"}</b></span>
      <span class="chip">参考售价<b>${r.price_menu ? "¥" + num(r.price_menu, 0) : "不适用"}</b></span>
      <span class="chip">每头参考出成<b>${num(r.cow_kg || 0, 1)}kg</b></span>
    </div>
    <p class="muted" style="margin:0 0 10px">${esc(r.note || "")}</p>
    <button type="button" class="btn btn--primary" id="atlas-add-ref">补录到经营参数（按参考值初始化，可再改）</button>
    <p class="muted" style="margin-top:8px">补录后该部位获得进价 / 净料率等参数，可在详情里改数并进入整牛分割；如需菜品，请到「标准成本」补充 BOM。</p>
  `;
}

function atlasDetailHtml(c) {
  if (!c) return "";
  const card = c.card || null;
  const w = c.whole || null;
  const inp = (label, f, v, step) =>
    `<label>${label}<input class="input" type="number" step="${step}" value="${v}" data-acut="${esc(c.name)}" data-af="${f}" /></label>`;
  return `
    <div class="atlas-head"><h3>${esc(c.name)}</h3><span class="tag tag--warn">${esc(c.status || "")}</span></div>
    <div class="strip">
      <span class="chip">参考进价<b>¥${num(c.price, 0)}/kg</b></span>
      <span class="chip">净料率<b>${pct(c.net_rate, 0)}</b></span>
      <span class="chip">摆盘标准<b>${num(c.plate_g, 0)}g ±${num(c.tolerance_g, 0)}</b></span>
      <span class="chip">每头出成<b>${num(c.cow_kg, 1)}kg</b></span>
    </div>
    ${card ? `<div class="strip">
      <span class="chip">毛料克重<b>${num(card.gross_g, 1)}g</b></span>
      <span class="chip">单份成本<b>¥${num(card.cost, 2)}</b></span>
      <span class="chip">堂食售价<b>¥${num(card.sell_price, 0)}</b></span>
      <span class="chip chip--ok">堂食毛利率<b>${pct(card.margin_rate)}</b></span>
      <span class="chip">外卖毛利率<b>${pct(card.takeout_margin_rate)}</b></span>
      <span class="chip">摆盘上限成本<b>¥${num(card.upper_cost, 2)}</b></span>
    </div>` : ""}
    ${w ? `<p class="muted" style="margin:4px 0 0">整牛分摊：相对售价法 <b>¥${num(w.unit_cost_rel, 2)}/kg</b> · 系数法 <b>¥${num(w.unit_cost_coef, 2)}/kg</b> · 出成占比 ${pct(w.kg_share)} · 与参考进价差 ${num(w.gap_vs_ref, 2)}</p>` : ""}
    <div class="atlas-edit">
      <p class="atlas-edit__title">改数联动（改完自动保存并重算）</p>
      ${inp("进价(元/kg)", "price", c.price, "1")}
      ${inp("净料率(0-1)", "net_rate", c.net_rate, "0.01")}
      ${inp("摆盘标准(g)", "plate_g", c.plate_g, "1")}
      ${inp("堂食售价(元)", "price_menu", c.price_menu, "1")}
      ${inp("摆盘公差(±g)", "tolerance_g", c.tolerance_g, "1")}
      ${inp("经验系数", "exp_coef", c.exp_coef, "0.05")}
      ${inp("每头出成(kg)", "cow_kg", c.cow_kg, "0.1")}
    </div>
    ${c.dishes && c.dishes.length ? `<div class="table-wrap"><table>
      <thead><tr><th class="text">编码</th><th class="text">菜品</th><th>摆盘g</th><th>毛料g</th><th>成本</th><th>售价</th><th>毛利</th><th>毛利率</th><th>外卖毛利率</th></tr></thead>
      <tbody>${c.dishes.map((d) => `<tr><td>${esc(d.code)}</td><td class="text">${esc(d.name)}</td><td>${num(d.plate_g, 0)}</td><td>${num(d.gross_g, 1)}</td><td>¥${num(d.cost, 2)}</td><td>¥${num(d.sell_price, 0)}</td><td>¥${num(d.margin, 2)}</td><td>${pct(d.margin_rate)}</td><td>${pct(d.takeout_margin_rate)}</td></tr>`).join("")}</tbody>
    </table></div>` : `<p class="muted">该部位暂无鲜切菜品 BOM（内脏 / 边角料用于锅底、丸滑或副产品冲减）。</p>`}
  `;
}

function bindAtlasInputs() {
  $("atlas-detail").querySelectorAll("input[data-acut]").forEach((el) => {
    el.addEventListener("change", async () => {
      try {
        await callTool("update_cut", { name: el.getAttribute("data-acut"), [el.getAttribute("data-af")]: el.value });
        await loadAtlas();
      } catch (err) { alert(String(err.message || err)); }
    });
  });
}

function bindAtlasRef() {
  const btn = $("atlas-add-ref");
  if (!btn) return;
  btn.addEventListener("click", async () => {
    const name = atlasState.sel;
    const r = ATLAS_REF[name];
    if (!r) return;
    btn.disabled = true;
    try {
      await callTool("add_cut", { name, price: r.price, net_rate: r.net_rate, plate_g: r.plate_g, price_menu: r.price_menu, cow_kg: r.cow_kg });
      await loadAtlas();
    } catch (err) { btn.disabled = false; alert(String(err.message || err)); }
  });
}

function renderAtlas() {
  const d = atlasState.data || {};
  const cuts = d.cuts || [];
  const detail = $("atlas-detail");
  if (!cuts.length) { $("atlas-svg").innerHTML = '<p class="muted">暂无部位数据</p>'; detail.innerHTML = ""; return; }
  const names = cuts.map((c) => c.name).concat(Object.keys(ATLAS_REF));
  if (!atlasState.sel || names.indexOf(atlasState.sel) < 0) atlasState.sel = cuts[0].name;
  atlasApply(cuts);
  const cur = cuts.find((c) => c.name === atlasState.sel);
  if (cur) { detail.innerHTML = atlasDetailHtml(cur); bindAtlasInputs(); }
  else { detail.innerHTML = atlasRefDetail(atlasState.sel); bindAtlasRef(); }
}

async function loadAtlas() {
  atlasState.data = await callTool("cut_atlas", {});
  renderAtlas();
}

/* ================= 供应链视角 ================= */
const scState = { store: "", slot: "" };

async function loadSupply() {
  const rg = gRange();
  const d = await callTool("sc_overview", rg);
  const p = d.purchases || {}, o = d.outputs || {}, pnl = d.pnl || {}, dl = d.delivery || {};
  $("sc-kpis").innerHTML = `<div class="stat"><div class="stat__label">期间（全局）</div><div class="stat__num">${esc(gLabel())}</div><div class="stat__hint">采购批次 ${p.batches || 0} · 配送 ${dl.trips || 0} 趟</div></div>` + `
    <div class="stat stat--acid"><div class="stat__label">整牛采购（${p.batches || 0} 头）</div><div class="stat__num">${money(p.cost)}</div><div class="stat__hint">胴体 ${num(p.carcass_kg, 1)} kg · 均价 ¥${num(p.avg_unit_price, 1)}/kg</div></div>
    <div class="stat"><div class="stat__label">分割出成</div><div class="stat__num">${num(o.parts_kg, 1)} kg</div><div class="stat__hint">出成率 ${pct(o.yield_rate)}（按胴体）</div></div>
    <div class="stat"><div class="stat__label">边角料制丸</div><div class="stat__num">${num(o.meatball_kg, 1)} kg</div><div class="stat__hint">内部结算 ${money(o.meatball_rev)}</div></div>
    <div class="stat"><div class="stat__label">内部结算收入</div><div class="stat__num">${money(pnl.revenue)}</div><div class="stat__hint">+ 副产品 ${money(pnl.byproduct_rev)}</div></div>
    <div class="stat ${pnl.gross >= 0 ? "stat--ok" : "stat--danger"}"><div class="stat__label">供应链毛利</div><div class="stat__num">${money(pnl.gross)}</div><div class="stat__hint">毛利率 ${pct(pnl.margin_rate)} · 单头 ${money(pnl.per_cow_gross)}</div></div>
    <div class="stat"><div class="stat__label">门店 / 配送</div><div class="stat__num">${dl.stores || 0} 家</div><div class="stat__hint">每日三配 · 本期 ${dl.trips || 0} 趟</div></div>`;

  $("sc-pnl").innerHTML = `<ul class="doc-list">
    <li>内部结算收入 = ${money(pnl.revenue)}（部位 + 手打牛肉丸，按整牛分摊单位成本 ×(1+${pct(pnl.markup, 0)}) 计）</li>
    <li>+ 副产品收入（牛骨 / 牛油 / 筋腱）= ${money(pnl.byproduct_rev)}</li>
    <li>− 整牛采购成本 = ${money(pnl.purchase_cost)}</li>
    <li>− 屠宰分割加工费（${money(d.params?.sc_processing_rate)}/kg × 胴体）= ${money(pnl.processing)}</li>
    <li>− 冷链配送（${money(d.params?.sc_logistics_trip)}/趟 × ${dl.trips || 0} 趟）= ${money(pnl.logistics)}</li>
    <li><b>= 供应链毛利 ${money(pnl.gross)}（${pct(pnl.margin_rate)}）</b></li>
  </ul>
  <p class="muted">口径提示：供应链是内部结算中心，利润主要来自「整牛采购价 vs 分摊单位成本」的差额与出成率，加价率在「集团参数 · 供应链参数」调整。</p>`;

  const slots = dl.slots || [];
  const maxKg = Math.max(1, ...slots.map((s) => s.kg));
  $("sc-slots").innerHTML = slots.map((s) => `<div class="bar-row"><span>${esc(s.slot)}</span><div class="bar-track"><div class="bar-fill" style="width:${(s.kg / maxKg * 100).toFixed(1)}%"></div></div><span class="bar-val">${num(s.kg, 1)} kg</span></div>`).join("")
    + `<p class="muted">按门店：${(dl.by_store || []).map((s) => `${esc(s.name)} ${num(s.kg, 1)}kg`).join(" · ")}</p>`;

  const outs = o.cuts || [];
  const maxO = Math.max(1, ...outs.map((c) => c.kg));
  $("sc-outputs").innerHTML = outs.map((c) => `<div class="bar-row"><span>${esc(c.cut)}</span><div class="bar-track"><div class="bar-fill" style="width:${(c.kg / maxO * 100).toFixed(1)}%"></div></div><span class="bar-val">${num(c.kg, 1)} kg</span></div>`).join("");

  const bs = await callTool("sc_batches", { date_from: rg.date_from, date_to: rg.date_to, limit: 30 });
  $("sc-batches").innerHTML = `<table><thead><tr><th class="text">批次</th><th class="text">日期</th><th class="text">供应商</th><th>胴体kg</th><th>单价</th><th>采购成本</th><th>边角料kg</th><th>出肉kg</th><th>出成率</th><th class="text">分割部位（kg）</th></tr></thead>
    <tbody>${(bs.batches || []).map((b) => `<tr><td>${esc(b.batch_no)}</td><td class="text">${esc(b.date)}</td><td class="text">${esc(b.supplier)}</td><td>${num(b.carcass_kg, 1)}</td><td>${num(b.unit_price, 1)}</td><td>${money(b.total_cost)}</td><td>${num(b.offcut_kg, 1)}</td><td>${num(b.parts_kg, 1)}</td><td>${pct(b.yield_rate)}</td><td class="text muted">${(b.outputs || []).map((x) => esc(x.cut) + " " + num(x.kg, 1)).join(" / ")}</td></tr>`).join("")}</tbody></table>`;

  $("sc-filters").innerHTML = `<select id="sc-store" class="input"><option value="">全部门店</option>${(dl.by_store || []).map((s) => `<option value="${esc(s.code)}">${esc(s.name)}</option>`).join("")}</select>
    <select id="sc-slot" class="input"><option value="">全部时段</option><option>早</option><option>午</option><option>晚</option></select>`;
  $("sc-store").value = scState.store; $("sc-slot").value = scState.slot;
  $("sc-store").addEventListener("change", (e) => { scState.store = e.target.value; void loadSupply(); });
  $("sc-slot").addEventListener("change", (e) => { scState.slot = e.target.value; void loadSupply(); });

  const dv = await callTool("sc_deliveries", { date_from: rg.date_from, date_to: rg.date_to, store_code: scState.store, slot: scState.slot, limit: 400 });
  const nameOf = {}; (dv.stores || []).forEach((s) => { nameOf[s.code] = s.name; });
  $("sc-deliveries").innerHTML = `<div class="strip"><span class="chip">期间（全局）<b>${esc(gLabel())}</b></span><span class="chip">明细<b>${dv.rows ? dv.rows.length : 0} 条（最多 400）</b></span></div>
    <div class="table-wrap" style="max-height:420px;overflow:auto"><table><thead><tr><th class="text">日期</th><th class="text">时段</th><th class="text">门店</th><th class="text">部位/品项</th><th>kg</th><th>内部结算单价</th><th>金额</th><th class="text">状态</th></tr></thead>
    <tbody>${(dv.rows || []).map((r) => `<tr><td class="text">${esc(r.date)}</td><td class="text">${esc(r.slot)}</td><td class="text">${esc(nameOf[r.store_code] || r.store_code)}</td><td class="text">${esc(r.cut)}</td><td>${num(r.kg, 2)}</td><td>¥${num(r.unit_price, 2)}</td><td>${money(r.amount)}</td><td class="text">${esc(r.status)}</td></tr>`).join("")}</tbody></table></div>`;
}

/* ================= 多门店视角 ================= */
let storeSel = "";
async function loadStores() {
  const rg = gRange();
  const d = await callTool("list_stores", rg);
  const stores = d.stores || [];
  if (!storeSel && stores.length) storeSel = stores[0].code;
  $("stores-table").innerHTML = `<div class="strip"><span class="chip">期间（全局）<b>${esc(gLabel())}</b></span><span class="chip">天数<b>${d.days || 0}</b></span></div><table><thead><tr><th class="text">门店</th><th class="text">区域</th><th>餐位</th><th class="text">状态</th><th>本期接货kg</th><th>日均kg</th><th>月内部结算额</th><th>估算月营收</th><th>固定费用</th><th>门店 BEP</th><th>安全边际</th><th>牛肉成本率</th></tr></thead>
    <tbody>${stores.map((s) => `<tr data-code="${esc(s.code)}" style="cursor:pointer" class="${s.code === storeSel ? "is-sel-row" : ""}">
      <td class="text"><b>${esc(s.name)}</b></td><td class="text">${esc(s.area)}</td><td>${s.seats}</td><td class="text">${esc(s.status)}</td>
      <td>${num(s.kg, 1)}</td><td>${num(s.daily_kg, 1)}</td><td>${money(s.monthly_settlement)}</td><td>${money(s.monthly_revenue)}</td><td>${money(s.fixed_total)}</td><td>${money(s.bep)}</td>
      <td>${pct(s.safety_margin)}</td><td>${pct(s.food_cost_ratio)}</td></tr>`).join("")}</tbody></table>
    <p class="muted" style="margin-top:8px">月内部结算额 = 日均接货额 × 30；估算月营收 = 餐位 × 翻台率(${num(2.5,1)}) × 客单价 × 30；门店 BEP = 本店固定费用 ÷ 边际贡献率(${pct(d.cm_rate)})；牛肉成本率 = 月内部结算额 ÷ 估算月营收。点击某一行查看该店接货结构。</p>`;
  $("stores-table").querySelectorAll("tr[data-code]").forEach((tr) => {
    tr.addEventListener("click", () => { storeSel = tr.getAttribute("data-code"); void loadStores(); });
  });
  const det = await callTool("store_detail", { store_code: storeSel, date_from: rg.date_from, date_to: rg.date_to });
  const st = det.store || {}, sm = det.summary || {};
  const cuts = det.by_cut || [], slots = det.by_slot || [], trend = det.trend || [];
  const maxAmt = Math.max(1, ...trend.map((t) => t.amount));
  $("store-detail").innerHTML = `
    <div class="panel">
      <h3>${esc(st.name)}（${esc(st.code)} · ${esc(st.area)} · ${esc(st.status)} · 店长 ${esc(st.manager || "—")}）</h3>
      <div class="stat-grid">
        <div class="stat stat--acid"><div class="stat__label">本期接货</div><div class="stat__num">${num(sm.kg, 1)} kg</div><div class="stat__hint">${sm.days || 0} 天 · 日均 ${num(sm.kg / (sm.days || 1), 1)} kg</div></div>
        <div class="stat"><div class="stat__label">日均内部结算额</div><div class="stat__num">${money(sm.daily_amount)}</div><div class="stat__hint">月估 ${money(sm.monthly_settlement)}</div></div>
        <div class="stat"><div class="stat__label">估算月营收</div><div class="stat__num">${money(sm.monthly_revenue)}</div><div class="stat__hint">餐位 ${st.seats}</div></div>
        <div class="stat"><div class="stat__label">牛肉成本率</div><div class="stat__num">${pct(sm.food_cost_ratio)}</div><div class="stat__hint">内部结算额 ÷ 月营收</div></div>
        <div class="stat"><div class="stat__label">本店固定费用</div><div class="stat__num">${money(sm.fixed_total)}</div><div class="stat__hint">房租 ${money(st.rent)} · 人工 ${money(st.labor)} · 其他 ${money(st.other_fixed)}</div></div>
      </div>
      <div class="grid-2">
        <div><h4 style="margin:6px 0;color:var(--fg)">按部位接货金额（TOP）</h4>${cuts.slice(0, 8).map((c) => {
          const m = Math.max(1, ...cuts.map((x) => x.amount));
          return `<div class="bar-row"><span>${esc(c.cut)}</span><div class="bar-track"><div class="bar-fill" style="width:${(c.amount / m * 100).toFixed(1)}%"></div></div><span class="bar-val">${money(c.amount)}</span></div>`;
        }).join("")}</div>
        <div><h4 style="margin:6px 0;color:var(--fg)">每日三配时段占比</h4>${slots.map((s) => `<div class="bar-row"><span>${esc(s.slot)}配</span><div class="bar-track"><div class="bar-fill bar-fill--dim" style="width:${(s.amount / Math.max(1, ...slots.map((x) => x.amount)) * 100).toFixed(1)}%"></div></div><span class="bar-val">${money(s.amount)}</span></div>`).join("")}
        <h4 style="margin:14px 0 6px;color:var(--fg)">日趋势（内部结算额）</h4>${trend.map((t) => `<div class="bar-row"><span>${shortDate(t.date)}</span><div class="bar-track"><div class="bar-fill" style="width:${(t.amount / maxAmt * 100).toFixed(1)}%"></div></div><span class="bar-val">${money(t.amount)}</span></div>`).join("")}</div>
      </div>
    </div>`;
}

/* ================= 全局日期筛选（顶栏） ================= */
const gPeriod = { years: [], months: [], days: [], year: "", month: "", day: "", ready: false };

function gPeriodStr() { return gPeriod.day || gPeriod.month || gPeriod.year; }
function gRange() {
  if (gPeriod.day) return { date_from: gPeriod.day, date_to: gPeriod.day };
  if (gPeriod.month) return { date_from: gPeriod.month + "-01", date_to: gPeriod.month + "-31" };
  if (gPeriod.year) return { date_from: gPeriod.year + "-01-01", date_to: gPeriod.year + "-12-31" };
  return { date_from: "", date_to: "" };
}
function gLabel() {
  if (gPeriod.day) return gPeriod.day;
  if (gPeriod.month) return `${gPeriod.year}年${gPeriod.month.slice(5)}月`;
  if (gPeriod.year) return `${gPeriod.year}年`;
  return "全部";
}
function gDefaultDate() { return gPeriod.day || gPeriod.month + "-01"; }

function renderGlobalPeriod() {
  const ySel = $("g-year"), mSel = $("g-month"), dSel = $("g-day");
  ySel.innerHTML = gPeriod.years.map((y) => `<option value="${y}" ${y === gPeriod.year ? "selected" : ""}>${y} 年</option>`).join("");
  const yMonths = gPeriod.months.filter((m) => m.startsWith(gPeriod.year));
  mSel.innerHTML = `<option value="">全年</option>` + yMonths.map((m) => `<option value="${m}" ${m === gPeriod.month ? "selected" : ""}>${m.slice(5)} 月</option>`).join("");
  const mDays = gPeriod.month ? gPeriod.days.filter((d) => d.startsWith(gPeriod.month)) : [];
  dSel.innerHTML = `<option value="">${gPeriod.month ? "全月" : "全年"}</option>` + mDays.map((d) => `<option value="${d}" ${d === gPeriod.day ? "selected" : ""}>${d.slice(8)} 日</option>`).join("");
  $("g-label").textContent = gLabel();
}

async function initGlobalPeriod() {
  const pl = await callTool("period_list", {});
  gPeriod.years = pl.years || [];
  gPeriod.months = pl.months || [];
  gPeriod.days = pl.days || [];
  const def = (pl.default || (gPeriod.months[gPeriod.months.length - 1] || "")).slice(0, 7);
  gPeriod.year = def.slice(0, 4);
  gPeriod.month = def;
  gPeriod.day = "";
  renderGlobalPeriod();
  const ySel = $("g-year"), mSel = $("g-month"), dSel = $("g-day");
  ySel.addEventListener("change", () => {
    gPeriod.year = ySel.value;
    const ms = gPeriod.months.filter((m) => m.startsWith(gPeriod.year));
    gPeriod.month = ms.includes(gPeriod.month) ? gPeriod.month : (ms[ms.length - 1] || "");
    gPeriod.day = "";
    renderGlobalPeriod();
    void reloadCurrent();
  });
  mSel.addEventListener("change", () => {
    gPeriod.month = mSel.value;
    gPeriod.day = "";
    renderGlobalPeriod();
    void reloadCurrent();
  });
  dSel.addEventListener("change", () => {
    gPeriod.day = dSel.value;
    renderGlobalPeriod();
    void reloadCurrent();
  });
  $("g-reset").addEventListener("click", () => {
    const def2 = (gPeriod.months[gPeriod.months.length - 1] || "").slice(0, 7);
    gPeriod.year = def2.slice(0, 4);
    gPeriod.month = def2;
    gPeriod.day = "";
    renderGlobalPeriod();
    void reloadCurrent();
  });
  gPeriod.ready = true;
}
function reloadCurrent() {
  return loadPage(currentSub, true);
}

/* ================= 总览（年 / 月 / 日 维度，跟随全局日期） ================= */
async function loadOverview() {
  const period = gPeriodStr();
  const d = await callTool("period_overview", { period });
  const k = d.kpi || {};
  $("ov-label").textContent = d.label || period;
  $("ov-range").textContent = d.range ? `${d.range.start} ~ ${d.range.end} · ${d.range.days} 天` : "—";

  $("ov-kpis").innerHTML = `
    <div class="stat stat--acid"><div class="stat__label">集团营业额</div><div class="stat__num">${money(k.revenue)}</div><div class="stat__hint">日均 ${money(k.daily_revenue)} · ${d.range?.days || 0} 天</div></div>
    <div class="stat"><div class="stat__label">客流</div><div class="stat__num">${num(k.guests, 0)}</div><div class="stat__hint">客单价 ¥${num(k.avg_ticket, 2)}</div></div>
    <div class="stat"><div class="stat__label">整牛采购</div><div class="stat__num">${money(k.purchase_cost)}</div><div class="stat__hint">${k.cows || 0} 头 · 胴体 ${num(k.carcass_kg, 1)} kg</div></div>
    <div class="stat"><div class="stat__label">分割出成</div><div class="stat__num">${num(k.cut_kg, 1)} kg</div><div class="stat__hint">边角料制丸 ${num(k.offcut_kg, 1)} kg</div></div>
    <div class="stat"><div class="stat__label">内部结算额</div><div class="stat__num">${money(k.settlement)}</div><div class="stat__hint">占营业额 ${pct(k.settlement_ratio)}</div></div>
    <div class="stat ${k.supply_gross >= 0 ? "stat--ok" : "stat--danger"}"><div class="stat__label">供应链毛利</div><div class="stat__num">${money(k.supply_gross)}</div><div class="stat__hint">${k.settlement || k.delivery_kg ? "毛利率 " + pct(k.supply_margin_rate) : "该期间仅有采购录入，配送/结算待录入"}</div></div>
    <div class="stat"><div class="stat__label">配送量</div><div class="stat__num">${num(k.delivery_kg, 1)} kg</div><div class="stat__hint">每日三配 · ${k.store_count || 0} 家门店</div></div>
    <div class="stat"><div class="stat__label">门店月固定费用</div><div class="stat__num">${money(k.store_fixed_month)}</div><div class="stat__hint">房租+人工+其他+折旧</div></div>`;

  const trend = d.trend || [];
  const maxRev = Math.max(1, ...trend.map((t) => t.revenue));
  $("ov-trend").innerHTML = trend.map((t) => `<div class="bar-row"><span>${esc(t.key.slice(5))}</span><div class="bar-track"><div class="bar-fill" style="width:${(t.revenue / maxRev * 100).toFixed(1)}%"></div></div><span class="bar-val">${money(t.revenue)}</span></div>`).join("") || '<p class="muted">该期间暂无营业数据</p>';

  $("ov-supply").innerHTML = `<ul class="doc-list">
    <li>整牛采购成本 <b>${money(k.purchase_cost)}</b>（${k.cows || 0} 头 / 胴体 ${num(k.carcass_kg, 1)} kg）</li>
    <li>分割出成 <b>${num(k.cut_kg, 1)} kg</b> · 边角料制丸 <b>${num(k.offcut_kg, 1)} kg</b></li>
    <li>门店内部结算额 <b>${money(k.settlement)}</b> · 配送 ${num(k.delivery_kg, 1)} kg</li>
    <li>供应链毛利 <b>${money(k.supply_gross)}</b>（${pct(k.supply_margin_rate)}）</li>
    <li>集团营业额 ${money(k.revenue)}，内部结算占营业额 <b>${pct(k.settlement_ratio)}</b></li>
  </ul>`;

  const st = d.stores || [];
  $("ov-stores").innerHTML = `<table><thead><tr><th class="text">门店</th><th class="text">状态</th><th>餐位</th><th>面积㎡</th><th>营业额</th><th>客流</th><th>客单价</th><th>日均营收</th><th>接货kg</th><th>内部结算额</th><th>牛肉成本率</th><th>月固定费用</th><th>门店BEP</th><th>安全边际</th></tr></thead>
    <tbody>${st.map((s) => `<tr><td class="text"><b>${esc(s.name)}</b></td><td class="text">${esc(s.status)}</td><td>${s.seats}</td><td>${num(s.area_m2, 0)}</td><td>${money(s.revenue)}</td><td>${num(s.guests, 0)}</td><td>¥${num(s.avg_ticket, 2)}</td><td>${money(s.daily_revenue)}</td><td>${num(s.kg, 1)}</td><td>${money(s.settlement)}</td><td>${pct(s.beef_cost_ratio)}</td><td>${money(s.fixed)}</td><td>${money(s.bep)}</td><td>${pct(s.safety_margin)}</td></tr>`).join("")}</tbody></table>`;
}

/* ================= 采购日录入（列表优先 + 抽屉式单据编辑） ================= */
/* 现代业务系统范式：台账为主视图（筛选/汇总/行点击）；新增与编辑都在右侧抽屉完成，不再使用「上方录入 + 载入回填」 */
const PE_OFFCUT = "碎肉/边角料";
const PE_SUPPLIER_TYPES = ["屠宰分割"];
let peBatches = [];
let peEditing = null;      // null = 新增；对象 = 编辑该批次
let peDefaultRate = 0;

function peCollectOutputs() {
  const outputs = {};
  $("pe-cuts").querySelectorAll("input[data-pe-cut]").forEach((el) => {
    const v = Number(el.value || 0);
    if (v > 0) outputs[el.getAttribute("data-pe-cut")] = v;
  });
  return outputs;
}

function peRecalc() {
  const ck = Number($("pe-carcass").value || 0);
  const up = Number($("pe-price").value || 0);
  const rate = Number($("pe-proc").value || 0);
  const outputs = peCollectOutputs();
  let parts = 0, offcut = 0;
  Object.keys(outputs).forEach((k) => { if (k === PE_OFFCUT) offcut = outputs[k]; else parts += outputs[k]; });
  const all = parts + offcut;
  const buy = ck * up, fee = ck * rate, total = buy + fee;
  const yld = ck > 0 ? parts / ck : 0;
  const over = ck > 0 && all > ck + 0.001;
  $("pe-total").textContent = ck > 0 && up > 0 ? money(total) : "—";
  $("pe-calc").innerHTML =
    `<span class="chip">采购价<b>${ck > 0 && up > 0 ? money(buy) : "—"}</b></span>` +
    `<span class="chip">+ 加工费<b>${ck > 0 && rate > 0 ? money(fee) : "—"}</b>${ck > 0 ? `（${num(ck, 1)}kg × ¥${num(rate, 2)}）` : ""}</span>` +
    `<span class="chip">= 批次成本<b>${ck > 0 && up > 0 ? money(total) : "—"}</b></span>` +
    `<span class="chip">部位出成<b>${num(parts, 2)} kg</b></span>` +
    `<span class="chip">边角料<b>${num(offcut, 2)} kg</b></span>` +
    `<span class="chip${over ? " chip--danger" : ""}">出成率<b>${ck > 0 ? pct(yld) : "—"}${over ? " ⚠ 出成合计 " + num(all, 2) + "kg 超胴体" : ""}</b></span>`;
  return { ck, up, rate, outputs, parts, offcut, all, buy, fee, total, yld, over };
}

async function peInitForm() {
  const box = $("pe-cuts");
  if (box.dataset.ready) return;
  const ata = await callTool("cut_atlas", {});
  const cuts = ata.cuts || [];
  box.innerHTML = cuts.map((c) => `<label>${esc(c.name)}<input class="input" type="number" step="0.1" min="0" data-pe-cut="${esc(c.name)}" /></label>`).join("");
  box.querySelectorAll("input").forEach((el) => el.addEventListener("input", peRecalc));
  ["pe-carcass", "pe-price", "pe-proc"].forEach((id) => $(id).addEventListener("input", peRecalc));
  $("btn-pe-save").addEventListener("click", savePurchaseEntry);
  $("btn-pe-cancel").addEventListener("click", closePurchaseDrawer);
  $("btn-pe-close").addEventListener("click", closePurchaseDrawer);
  $("pe-drawer-mask").addEventListener("click", closePurchaseDrawer);
  $("btn-pe-clear").addEventListener("click", () => { box.querySelectorAll("input").forEach((el) => { el.value = ""; }); peRecalc(); });
  $("btn-pe-new").addEventListener("click", () => openPurchaseDrawer(null));
  if ($("pe-po")) $("pe-po").addEventListener("change", () => {
    const hint = $("pe-po-hint");
    if (!hint) return;
    hint.textContent = $("pe-po").value ? `关联采购订单：${$("pe-po").value}（手动）` : "未关联（保存时按送宰单自动匹配）";
  });
  $("pe-filter-supplier").addEventListener("change", () => loadPurchaseList());
  $("pe-filter-q").addEventListener("input", () => loadPurchaseList());
  try {
    const gp = await callTool("get_params", {});
    const row = (gp.params || []).find((x) => x.key === "sc_processing_rate");
    peDefaultRate = row ? Number(row.value) || 0 : 0;
  } catch { peDefaultRate = 0; }
  box.dataset.ready = "1";
}

async function loadPurchaseEntry() {
  await peInitForm();
  await loadPurchaseSupplierOptions();
  await loadPurchaseList();
}

/* 供应商下拉：只列「屠宰分割」类（整牛采购口径统一） */
async function loadPurchaseSupplierOptions() {
  const sel = $("pe-supplier");
  const fsel = $("pe-filter-supplier");
  if (!sel) return;
  try {
    const d = await callTool("list_suppliers", {});
    const opts = (d.suppliers || []).filter((x) => PE_SUPPLIER_TYPES.includes(x.supplier_type) && x.status !== "淘汰" && x.status !== "暂停");
    opts.sort((a, b) => (a.status === "合作中" ? 0 : 1) - (b.status === "合作中" ? 0 : 1) || String(a.code).localeCompare(String(b.code)));
    const cur = sel.value || (opts[0] ? opts[0].code : "");
    sel.innerHTML = opts.map((x) => `<option value="${esc(x.code)}" ${x.code === cur ? "selected" : ""}>${esc(x.name)}（${esc(x.status)}）</option>`).join("");
    if (cur && !opts.some((x) => x.code === cur) && opts.length) sel.value = opts[0].code;
    if (fsel) {
      const fcur = fsel.value;
      fsel.innerHTML = `<option value="">全部供应商</option>` + opts.map((x) => `<option value="${esc(x.code)}">${esc(x.name)}</option>`).join("");
      if (fcur && opts.some((x) => x.code === fcur)) fsel.value = fcur;
    }
    sel.dataset.ready = "1";
  } catch (err) { console.warn("loadPurchaseSupplierOptions", err); }
}

async function fillPurchasePoOptions(selected) {
  const sel = $("pe-po");
  if (!sel) return;
  try {
    const d = await callTool("po_list", {});
    const pos = (d.pos || []).filter((p) => p.status !== "CLOSED");
    sel.innerHTML = `<option value="">自动匹配 / 不关联</option>` + pos.map((p) => `<option value="${esc(p.po_no)}" ${p.po_no === selected ? "selected" : ""}>${esc(p.po_no)} · ${esc(p.supplier)} · ${esc(p.status_label || p.status)}</option>`).join("");
    if (selected && [...sel.options].some((o) => o.value === selected)) sel.value = selected;
  } catch (err) { console.warn("fillPurchasePoOptions", err); }
  const hint = $("pe-po-hint");
  if (hint) {
    hint.textContent = sel.value ? `关联采购订单：${sel.value}（手动）` : "未关联（保存时按送宰单自动匹配）";
  }
}

async function openPurchaseDrawer(b) {
  peEditing = b || null;
  const box = $("pe-cuts");
  await fillPurchasePoOptions(b && b.po_no ? b.po_no : "");
  if (b) {
    $("pe-drawer-title").textContent = `编辑采购批次 · ${b.batch_no}`;
    $("pe-drawer-sub").textContent = `${b.date} · ${b.supplier}${b.po_no ? " · " + b.po_no : ""}`;
    $("pe-date").value = b.date || "";
    $("pe-batch").value = b.batch_no || "";
    const sel = $("pe-supplier");
    if (sel && b.supplier_code && [...sel.options].some((o) => o.value === b.supplier_code)) sel.value = b.supplier_code;
    $("pe-carcass").value = b.carcass_kg ?? "";
    $("pe-price").value = b.unit_price ?? "";
    $("pe-proc").value = b.processing_rate ?? peDefaultRate;
    $("pe-note").value = b.note || "";
    const map = {};
    (b.outputs || []).forEach((o) => { map[o.cut] = o.kg; });
    if (Number(b.offcut_kg) > 0 && map[PE_OFFCUT] === undefined) map[PE_OFFCUT] = b.offcut_kg;
    box.querySelectorAll("input[data-pe-cut]").forEach((el) => {
      const v = map[el.getAttribute("data-pe-cut")];
      el.value = v !== undefined ? v : "";
    });
  } else {
    $("pe-drawer-title").textContent = "新增采购批次";
    $("pe-drawer-sub").textContent = `默认加工费 ¥${num(peDefaultRate, 2)}/kg（集团参数「屠宰分割加工费」，本批次可改）`;
    $("pe-date").value = gDefaultDate();
    $("pe-batch").value = "";
    const sel = $("pe-supplier");
    if (sel && sel.options.length) sel.selectedIndex = 0;
    $("pe-carcass").value = "";
    $("pe-price").value = "";
    $("pe-proc").value = peDefaultRate;
    $("pe-note").value = "";
    box.querySelectorAll("input[data-pe-cut]").forEach((el) => { el.value = ""; });
  }
  setStatus("pe-status", "", "");
  $("pe-drawer-mask").hidden = false;
  $("pe-drawer").hidden = false;
  peRecalc();
  setTimeout(() => { try { $("pe-carcass").focus(); } catch { /* ignore */ } }, 50);
}

function closePurchaseDrawer() {
  $("pe-drawer").hidden = true;
  $("pe-drawer-mask").hidden = true;
  peEditing = null;
  setStatus("pe-status", "", "");
}

async function savePurchaseEntry() {
  const r = peRecalc();
  if (!(r.ck > 0)) return setStatus("pe-status", "请填写胴体重（kg）", "err");
  if (!(r.up > 0)) return setStatus("pe-status", "请填写采购单价（元/kg）", "err");
  if (r.rate < 0) return setStatus("pe-status", "加工费不能为负数", "err");
  if (!(r.all > 0)) return setStatus("pe-status", "请至少填写一个部位的出成 kg", "err");
  if (r.over) return setStatus("pe-status", `出成合计 ${num(r.all, 2)} kg 超过胴体重 ${num(r.ck, 1)} kg，请核对`, "err");
  const payload = {
    batch_no: $("pe-batch").value.trim(),
    date: $("pe-date").value,
    supplier_code: $("pe-supplier").value || "",
    carcass_kg: $("pe-carcass").value,
    unit_price: $("pe-price").value,
    processing_rate: $("pe-proc").value,
    outputs: JSON.stringify(r.outputs),
    note: $("pe-note").value.trim(),
    po_no: ($("pe-po") && $("pe-po").value) || "",
  };
  try {
    setStatus("pe-status", "保存中…", "");
    const out = await callTool("upsert_purchase", payload);
    closePurchaseDrawer();
    await loadPurchaseList();
    setStatus("pe-summary-status", out.summary || "已保存", "ok");
  } catch (err) { setStatus("pe-status", String(err.message || err), "err"); }
}

async function loadPurchaseList() {
  const rg = gRange();
  const d = await callTool("sc_batches", { date_from: rg.date_from, date_to: rg.date_to, limit: 200 });
  let bs = d.batches || [];
  const sc = $("pe-filter-supplier").value || "";
  const q = ($("pe-filter-q").value || "").trim().toLowerCase();
  if (sc) bs = bs.filter((b) => b.supplier_code === sc);
  if (q) bs = bs.filter((b) => `${b.batch_no} ${b.note} ${b.supplier}`.toLowerCase().includes(q));
  peBatches = {};
  bs.forEach((b) => { peBatches[b.batch_no] = b; });

  const sum = bs.reduce((a, b) => {
    a.cost += Number(b.total_cost) || 0;
    a.fee += Number(b.processing_fee) || 0;
    a.kg += Number(b.carcass_kg) || 0;
    a.offcut += Number(b.offcut_kg) || 0;
    a.parts += Number(b.parts_kg) || 0;
    return a;
  }, { cost: 0, fee: 0, kg: 0, offcut: 0, parts: 0 });
  $("pe-summary-strip").innerHTML =
    `<span class="chip">期间（全局）<b>${esc(gLabel())}</b></span>` +
    `<span class="chip">批次<b>${bs.length} 头</b></span>` +
    `<span class="chip">胴体<b>${num(sum.kg, 1)} kg</b></span>` +
    `<span class="chip">出成率<b>${sum.kg ? pct(sum.parts / sum.kg) : "—"}</b></span>` +
    `<span class="chip">采购价<b>${money(sum.cost)}</b></span>` +
    `<span class="chip">加工费<b>${money(sum.fee)}</b></span>` +
    `<span class="chip chip--ok">批次成本合计<b>${money(sum.cost + sum.fee)}</b></span>`;
  $("pe-count").textContent = `共 ${bs.length} 条`;
  setStatus("pe-summary-status", "", "");

  $("pe-list").innerHTML = bs.length ? `<table class="pe-table"><thead><tr>
      <th class="text">日期</th><th class="text">供应商</th><th class="text">批次号</th><th>胴体kg</th><th>单价</th><th>加工费</th>
      <th>采购价</th><th>批次成本</th><th>出成率</th><th class="text">备注</th>
    </tr></thead><tbody>${bs.map((b) => {
      const fee = Number(b.processing_fee) || 0;
      const total = (Number(b.total_cost) || 0) + fee;
      return `<tr class="pe-row" data-pe-open="${esc(b.batch_no)}" title="点击编辑">
        <td class="text">${esc(b.date)}</td><td class="text">${esc(b.supplier)}</td><td class="text">${esc(b.batch_no)}</td>
        <td>${num(b.carcass_kg, 1)}</td><td>${num(b.unit_price, 1)}</td>
        <td>${num(b.processing_rate, 2)}/kg<br><span class="muted">${money(fee)}</span></td>
        <td>${money(b.total_cost)}</td><td><b>${money(total)}</b></td><td>${pct(b.yield_rate)}</td>
        <td class="text muted">${esc(b.note)}</td></tr>`;
    }).join("")}</tbody></table>`
    : '<p class="muted">该期间暂无采购批次，点右上「＋ 新增采购批次」开始录入</p>';
  $("pe-list").querySelectorAll("[data-pe-open]").forEach((tr) => {
    tr.addEventListener("click", () => {
      const b = peBatches[tr.getAttribute("data-pe-open")];
      if (b) void openPurchaseDrawer(b);
    });
  });
}

/* ================= 门店日录入 ================= */
async function loadStoreEntry() {
  const sel = $("se-store");
  if (!sel.dataset.ready) {
    const d = await callTool("list_stores", {});
    sel.innerHTML = (d.stores || []).map((s) => `<option value="${esc(s.code)}">${esc(s.name)}</option>`).join("");
    $("se-date").value = gDefaultDate();
    $("btn-se-save").addEventListener("click", saveStoreEntry);
    sel.addEventListener("change", () => void loadStoreDailyList());
    sel.dataset.ready = "1";
  } else {
    $("se-date").value = gDefaultDate();
  }
  await loadStoreDailyList();
}

async function saveStoreEntry() {
  const payload = {
    store_code: $("se-store").value,
    date: $("se-date").value,
    revenue: $("se-revenue").value,
    guests: $("se-guests").value,
    note: $("se-note").value,
  };
  try {
    setStatus("se-status", "保存中…", "");
    const out = await callTool("upsert_store_daily", payload);
    setStatus("se-status", out.summary || "已保存", "ok");
    await loadStoreDailyList();
  } catch (err) { setStatus("se-status", String(err.message || err), "err"); }
}

async function loadStoreDailyList() {
  const rg = gRange();
  const d = await callTool("get_store_daily", { date_from: rg.date_from, date_to: rg.date_to, store_code: $("se-store").value || "", limit: 60 });
  const rs = d.rows || [];
  $("se-list").innerHTML = `<div class="strip"><span class="chip">期间（全局）<b>${esc(gLabel())}</b></span><span class="chip">日报<b>${rs.length}</b></span></div>` + (rs.length ? `<table><thead><tr><th class="text">日期</th><th class="text">门店</th><th>营业额</th><th>客流</th><th>客单价</th><th class="text">备注</th></tr></thead>
    <tbody>${rs.map((r) => `<tr><td class="text">${esc(r.date)}</td><td class="text">${esc(r.store_name || r.store_code)}</td><td>${money(r.revenue)}</td><td>${num(r.guests, 0)}</td><td>¥${num(r.guests ? r.revenue / r.guests : 0, 2)}</td><td class="text muted">${esc(r.note)}</td></tr>`).join("")}</tbody></table>`
    : '<p class="muted">该期间暂无门店日报</p>');
}

/* ================= 门店档案（一家门店 = 一套完整资料：门店信息 + 经营参数） ================= */
const baseStoreState = { code: "" };
const BS_INFO_GROUPS = [
  ["基本资料", [
    ["name", "门店名称", "text", ""],
    ["region", "区域", "text", ""],
    ["address", "地址", "text", ""],
    ["manager", "店长", "text", ""],
    ["status", "状态", "text", ""],
    ["open_date", "开业日", "text", "YYYY-MM-DD"],
  ]],
  ["规模与资产", [
    ["area_m2", "面积（㎡）", "number", ""],
    ["seats", "餐位", "number", ""],
    ["tables", "桌数", "number", ""],
    ["decoration", "装修投入（元）", "number", ""],
    ["deposit", "押金（元）", "number", ""],
  ]],
];
async function loadBaseStores() {
  const ld = await callTool("list_stores", {});
  const stores = ld.stores || [];
  if (!stores.length) {
    $("bs-store-cards").innerHTML = '<p class="muted">暂无门店</p>';
    $("bs-summary").innerHTML = "";
    $("bs-form").innerHTML = "";
    $("bs-params").innerHTML = "";
    return;
  }
  if (!baseStoreState.code || !stores.some((s) => s.code === baseStoreState.code)) {
    baseStoreState.code = stores[0].code;
  }
  const cur = stores.find((s) => s.code === baseStoreState.code) || stores[0];
  $("bs-store-cards").innerHTML = stores.map((s) => `
    <button type="button" class="store-card ${s.code === baseStoreState.code ? "is-on" : ""}" data-bs-code="${esc(s.code)}">
      <b>${esc(s.name)}</b>
      <span class="muted">${esc(s.code)} · ${esc(s.area || "—")} · ${esc(s.status || "—")}</span>
    </button>`).join("");
  $("bs-store-cards").querySelectorAll("[data-bs-code]").forEach((b) => {
    b.addEventListener("click", () => {
      baseStoreState.code = b.getAttribute("data-bs-code");
      setStatus("bs-status", "", "");
      void loadBaseStores();
    });
  });

  const d = await callTool("get_params", { store_code: baseStoreState.code });
  const st = d.store || {};
  $("bs-info-title").textContent = `· ${st.name || ""}（${st.code || ""}）`;

  // ① 门店信息（不含租金/人工/其他固定：这三项在固定费用参数中维护）
  $("bs-form").innerHTML = BS_INFO_GROUPS.map(([title, fields]) => `
    <div class="form-section">
      <h4>${esc(title)}</h4>
      ${fields.map(([f, label, type, ph]) => {
        const raw = f === "region" ? (st.area ?? "") : (st[f] ?? "");
        const step = type === "number" ? ' step="any"' : "";
        const phAttr = ph ? ` placeholder="${esc(ph)}"` : "";
        return `<label class="form-row"><span>${esc(label)}</span>
          <input class="input" type="${type}"${step}${phAttr} value="${esc(raw)}" data-bs="${esc(st.code || "")}" data-bf="${f}" /></label>`;
      }).join("")}
    </div>`).join("");
  $("bs-form").querySelectorAll("[data-bs]").forEach((el) => {
    el.addEventListener("change", async () => {
      try {
        const out = await callTool("update_store", { code: el.getAttribute("data-bs"), [el.getAttribute("data-bf")]: el.value });
        setStatus("bs-status", out.summary || "已保存", "ok");
        await loadBaseStores();
      } catch (err) { setStatus("bs-status", String(err.message || err), "err"); }
    });
  });

  // ② 门店模型摘要 + 经营参数（该店独立一套）
  $("bs-summary").innerHTML = `<span class="chip chip--ok">当前门店<b>${esc(st.name || st.code)}</b></span>` + paramModelStrip(d.store_model || {});

  const by = {};
  (d.params || []).forEach((p) => { (by[p.group_name] = by[p.group_name] || []).push(p); });
  $("bs-params").innerHTML = `<div class="panel">
    <h3>经营参数 <span class="muted">· ${esc(st.name || st.code)} 独立一套（改完自动保存）</span></h3>
    <p class="muted">仅影响本门店，与集团参数和其他门店互不影响；租金 / 人工 / 其他固定与上方门店信息表同步。带【待实测校准】的数值未替换前只能做结构演示，不能对外报数。</p>
    ${STORE_PARAM_GROUPS.map(([g, title]) => {
      const list = by[g] || []; if (!list.length) return "";
      return `<div class="param-group"><h3>${title}</h3>${list.map((p) => {
        const step = Math.abs(p.value) < 10 && p.value !== 0 ? "0.01" : "1";
        const src = p.from_store_table ? ` <span class="tag tag--muted">门店信息表</span>` : "";
        return `<div class="param-row">
          <div><div>${esc(p.label)}${src}</div></div>
          <div><input class="input input--num" type="number" step="${step}" value="${p.value}" data-pkey="${esc(p.key)}" /> <span class="muted">${esc(p.unit)}</span></div>
          <div class="note">${esc(p.note)} <span class="st">${esc(p.status)}</span></div>
        </div>`;
      }).join("")}</div>`;
    }).join("")}
  </div>`;
  $("bs-params").querySelectorAll("input[data-pkey]").forEach((inp) => {
    inp.addEventListener("change", async () => {
      try {
        const r = await callTool("set_store_param", { store_code: baseStoreState.code, key: inp.getAttribute("data-pkey"), value: inp.value });
        inp.style.borderColor = "#34d399";
        setTimeout(() => { inp.style.borderColor = ""; }, 900);
        setStatus("bs-status", "已保存并重算本店模型", "ok");
        $("bs-summary").innerHTML = `<span class="chip chip--ok">当前门店<b>${esc(st.name || st.code)}</b></span>` + paramModelStrip(r.model || {});
        await loadBaseStores();
      } catch (err) { setStatus("bs-status", String(err.message || err), "err"); }
    });
  });
}


/* ================= 梯队与穿透（双层 BOM 差异 + A-D 梯队） ================= */
function signedMoney(x) {
  const v = Number(x) || 0;
  const cls = v >= 0 ? "stat--ok" : "stat--danger";
  return `<span class="${cls}">${v >= 0 ? "+" : "−"}${money(Math.abs(v))}</span>`;
}
async function loadTier() {
  const rg = gRange();
  const [br, tu] = await Promise.all([callTool("bom_bridge", rg), callTool("tier_matrix", {})]);
  const sup = br.supply || {}, sto = br.store || {};
  $("tier-bridge-strip").innerHTML =
    `<span class="chip">期间（全局）<b>${esc(gLabel())}</b></span>` +
    `<span class="chip">供应链层净影响<b>${signedMoney(sup.total_impact)}</b></span>` +
    `<span class="chip">门店层净影响<b>${signedMoney(sto.total_impact)}</b></span>` +
    `<span class="chip">待归因异常损耗<b>${num(sto.pending_kg_total, 2)} kg · ${signedMoney(sto.pending_impact_total)}</b></span>`;

  // ① 供应链层
  $("br-supply-strip").innerHTML =
    `<span class="chip">整牛批次<b>${sup.cows || 0} 头</b></span>` +
    `<span class="chip">胴体<b>${num(sup.carcass_kg, 1)} kg</b></span>` +
    `<span class="chip">实际均价<b>${money(sup.avg_unit_price)}/kg</b></span>` +
    `<span class="chip">标准价<b>${money(sup.std_unit_price)}/kg</b></span>` +
    `<span class="chip">采购价差<b>${signedMoney(sup.price_var_impact)}</b></span>` +
    `<span class="chip">分割出成量差<b>${signedMoney(sup.cut_var_impact)}</b></span>` +
    `<span class="chip">副产品/边角料冲减<b>${money(sup.byproduct_offset)}</b></span>`;
  $("br-supply").innerHTML = `<table><thead><tr><th class="text">部位</th><th>标准出成kg</th><th>实际出成kg</th><th>量差kg</th><th>量差率</th><th>单位成本(元/kg)</th><th>金额影响</th></tr></thead>
    <tbody>${(sup.rows || []).map((r) => `<tr><td class="text">${esc(r.cut)}</td><td>${num(r.std_kg, 1)}</td><td>${num(r.actual_kg, 1)}</td>
      <td class="${r.var_kg < 0 ? "stat--danger" : ""}">${num(r.var_kg, 2)}</td><td>${pct(r.var_rate)}</td><td>${num(r.unit_cost, 2)}</td><td>${signedMoney(r.impact)}</td></tr>`).join("")}</tbody>
    <tfoot><tr><td>合计</td><td>—</td><td>—</td><td>—</td><td>—</td><td>—</td><td>${signedMoney(sup.cut_var_impact)}</td></tr></tfoot></table>`;

  // ② 门店层
  $("br-store-strip").innerHTML =
    `<span class="chip">切配出成量差<b>${signedMoney(sto.yield_impact_total)}</b></span>` +
    `<span class="chip chip--warn">异常损耗<b>${num(sto.abnormal_kg_total, 2)} kg · ${signedMoney(sto.abnormal_impact_total)}</b></span>` +
    `<span class="chip chip--danger">待归因<b>${num(sto.pending_kg_total, 2)} kg · ${signedMoney(sto.pending_impact_total)}</b></span>` +
    `<span class="chip">绿灯损耗阈值<b>${pct(sto.green_rate)}</b></span>`;
  $("br-store").innerHTML = `<table><thead><tr><th class="text">部位</th><th>内部结算价</th><th>标准净料kg</th><th>实际出成kg</th><th>出成量差kg</th><th>出成量差金额</th><th>损耗kg</th><th>其中正常</th><th>其中异常</th><th>异常金额</th><th>已登记非销售</th><th>待归因kg</th><th>待归因金额</th></tr></thead>
    <tbody>${(sto.rows || []).map((r) => `<tr><td class="text">${esc(r.cut)}</td><td>${money(r.price)}</td><td>${num(r.std_net, 1)}</td><td>${num(r.actual, 1)}</td>
      <td class="${r.yield_var_kg < 0 ? "stat--danger" : ""}">${num(r.yield_var_kg, 2)}</td><td>${signedMoney(r.yield_impact)}</td>
      <td>${num(r.loss_kg, 2)}</td><td>${num(r.normal_loss_kg, 2)}</td><td class="${r.abnormal_loss_kg > 0 ? "stat--warn" : ""}">${num(r.abnormal_loss_kg, 2)}</td><td>${signedMoney(r.abnormal_impact)}</td>
      <td>${num(r.non_sales_kg, 2)}</td><td class="${r.pending_kg > 0 ? "stat--danger" : ""}">${num(r.pending_kg, 2)}</td><td>${signedMoney(r.pending_impact)}</td></tr>`).join("")}</tbody>
    <tfoot><tr><td>合计</td><td>—</td><td>—</td><td>—</td><td>—</td><td>${signedMoney(sto.yield_impact_total)}</td><td>—</td><td>—</td><td>${num(sto.abnormal_kg_total, 2)}</td><td>${signedMoney(sto.abnormal_impact_total)}</td><td>—</td><td>${num(sto.pending_kg_total, 2)}</td><td>${signedMoney(sto.pending_impact_total)}</td></tr></tfoot></table>`;
  $("br-notes").innerHTML = (br.notes || []).map((n) => `· ${esc(n)}`).join("<br>");

  // ③ 非销售耗用
  const cutOpts = (sto.rows || []).map((r) => `<option>${esc(r.cut)}</option>`).join("");
  const nsSel = $("ns-cut");
  if (nsSel && nsSel.dataset.ready !== cutOpts) { nsSel.innerHTML = cutOpts; nsSel.dataset.ready = cutOpts; }
  const nsDate = $("ns-date");
  if (nsDate && !nsDate.value) nsDate.value = gDefaultDate();
  const ns = br.non_sales || [];
  $("ns-list").innerHTML = ns.length
    ? `<table><thead><tr><th class="text">日期</th><th class="text">部位</th><th class="text">类别</th><th>kg</th><th class="text">备注</th><th></th></tr></thead>
       <tbody>${ns.map((r) => `<tr><td class="text">${esc(r.date)}</td><td class="text">${esc(r.cut)}</td><td class="text">${esc(r.kind)}</td><td>${num(r.kg, 2)}</td><td class="text muted">${esc(r.note)}</td>
         <td><button type="button" class="btn btn--sm btn--ghost" data-ns-del="${r.id}">删除</button></td></tr>`).join("")}</tbody></table>`
    : '<p class="muted">该期间尚未登记非销售耗用（全部异常损耗列为待归因）</p>';
  $("ns-list").querySelectorAll("[data-ns-del]").forEach((b) => {
    b.addEventListener("click", async () => {
      try { await callTool("delete_non_sales", { id: Number(b.getAttribute("data-ns-del")) }); await loadTier(); }
      catch (err) { setStatus("ns-status", String(err.message || err), "err"); }
    });
  });
  $("btn-ns-add").onclick = async () => {
    try {
      setStatus("ns-status", "保存中…", "");
      const out = await callTool("add_non_sales", { date: $("ns-date").value, cut: $("ns-cut").value, kind: $("ns-kind").value, kg: $("ns-kg").value, note: $("ns-note").value });
      setStatus("ns-status", out.summary || "已登记", "ok");
      $("ns-kg").value = ""; $("ns-note").value = "";
      await loadTier();
    } catch (err) { setStatus("ns-status", String(err.message || err), "err"); }
  };

  // ④ A-D 梯队
  $("tier-basis").textContent = tu.basis || "";
  $("tier-cards").innerHTML = (tu.summary || []).map((x) => `<div class="stat"><div class="stat__label">${x.tier} 梯队（${x.n} 个部位）</div><div class="stat__num">${money(x.gross_per_cow)}</div><div class="stat__hint">每头贡献占比 ${pct(x.share)} · ${esc((x.cuts || []).join("、") || "—")}</div></div>`).join("");
  const tierCls = { A: "tag--ok", B: "tag--warn", C: "tag--muted", D: "tag--danger" };
  $("tier-table").innerHTML = `<table><thead><tr><th class="text">梯队</th><th class="text">部位</th><th class="text">BOM 菜品</th><th>每头出成kg</th><th>净料率</th><th>摆盘g</th><th>售价</th><th>单位成本</th><th>单份成本</th><th>单份毛利</th><th>毛利率</th><th>每头份数</th><th>每头贡献毛利</th><th>贡献占比</th><th>累计占比</th><th class="text">分档依据</th></tr></thead>
    <tbody>${(tu.rows || []).map((r) => `<tr><td class="text"><span class="tag ${tierCls[r.tier] || "tag--muted"}">${esc(r.tier)}</span></td><td class="text">${esc(r.cut)}</td><td class="text">${esc(r.dish)}</td>
      <td>${num(r.cow_kg, 1)}</td><td>${num(r.net_rate, 2)}</td><td>${num(r.plate_g, 0)}</td><td>${num(r.sell, 0)}</td><td>${num(r.unit_cost, 2)}</td><td>${num(r.cost_plate, 2)}</td><td>${num(r.gross_plate, 2)}</td><td>${pct(r.margin_rate)}</td>
      <td>${num(r.plates_per_cow, 1)}</td><td><b>${money(r.gross_per_cow)}</b></td><td>${pct(r.contrib_share)}</td><td>${pct(r.cum_share)}</td><td class="text muted">${esc(r.tier_reason)}</td></tr>`).join("")}</tbody>
    <tfoot><tr><td>合计</td><td>—</td><td>—</td><td>—</td><td>—</td><td>—</td><td>—</td><td>—</td><td>—</td><td>—</td><td>—</td><td>—</td><td>${money(tu.total_gross_per_cow)}</td><td>100%</td><td>—</td><td></td></tr></tfoot></table>`;
}


/* ================= 供应商管理（主数据） ================= */
const supState = { type: "", status: "", q: "", detail: false, optsInit: false };
function supInput(code, f, v, w) {
  return `<input class="input" style="width:${w}px" data-sup="${esc(code)}" data-sf="${f}" value="${esc(v ?? "")}" />`;
}
function supNum(code, f, v, w, step) {
  return `<input class="input input--num" style="width:${w}px" type="number" step="${step || 1}" data-sup="${esc(code)}" data-sf="${f}" value="${v ?? 0}" />`;
}
function supSelect(code, f, v, opts) {
  return `<select class="input" data-sup="${esc(code)}" data-sf="${f}">${opts.map((o) => `<option ${o === v ? "selected" : ""}>${esc(o)}</option>`).join("")}</select>`;
}
async function loadSuppliers() {
  const d = await callTool("list_suppliers", { supplier_type: supState.type, status: supState.status, q: supState.q });
  const types = d.type_options || [];
  const statuses = d.status_options || [];
  const settles = d.settlement_options || [];

  if (!supState.optsInit) {
    $("sup-filter-type").innerHTML = `<option value="">全部类型</option>` + types.map((t) => `<option value="${esc(t)}">${esc(t)}</option>`).join("");
    $("sup-filter-status").innerHTML = `<option value="">全部状态</option>` + statuses.map((t) => `<option value="${esc(t)}">${esc(t)}</option>`).join("");
    $("sup-new-type").innerHTML = types.map((t) => `<option>${esc(t)}</option>`).join("");
    $("sup-new-settle").innerHTML = settles.map((t) => `<option ${t === "月结" ? "selected" : ""}>${esc(t)}</option>`).join("");
    $("sup-filter-type").addEventListener("change", (e) => { supState.type = e.target.value; void loadSuppliers(); });
    $("sup-detail-toggle").addEventListener("change", (e) => { supState.detail = e.target.checked; void loadSuppliers(); });
    $("sup-filter-status").addEventListener("change", (e) => { supState.status = e.target.value; void loadSuppliers(); });
    let tmr = null;
    $("sup-filter-q").addEventListener("input", (e) => {
      clearTimeout(tmr);
      tmr = setTimeout(() => { supState.q = e.target.value.trim(); void loadSuppliers(); }, 260);
    });
    $("btn-sup-add").addEventListener("click", async () => {
      const name = $("sup-new-name").value.trim();
      if (!name) { setStatus("sup-new-status", "请填写供应商名称", "err"); return; }
      try {
        setStatus("sup-new-status", "保存中…", "");
        const out = await callTool("upsert_supplier", {
          name, supplier_type: $("sup-new-type").value, contact: $("sup-new-contact").value.trim(),
          phone: $("sup-new-phone").value.trim(), settlement: $("sup-new-settle").value,
          credit_days: $("sup-new-days").value, main_items: $("sup-new-items").value.trim(),
        });
        setStatus("sup-new-status", out.summary || "已新增", "ok");
        $("sup-new-name").value = ""; $("sup-new-contact").value = ""; $("sup-new-phone").value = "";
        $("sup-new-days").value = ""; $("sup-new-items").value = "";
        await loadSuppliers();
      } catch (err) { setStatus("sup-new-status", String(err.message || err), "err"); }
    });
    supState.optsInit = true;
  }
  $("sup-filter-type").value = supState.type;
  $("sup-filter-status").value = supState.status;

  const tot = d.totals || {};
  $("sup-strip").innerHTML =
    `<span class="chip">供应商<b>${tot.n || 0}</b></span>` +
    `<span class="chip chip--ok">合作中<b>${tot.active || 0}</b></span>` +
    (d.by_type || []).slice(0, 8).map((x) => `<span class="chip">${esc(x.name)}<b>${x.n}</b></span>`).join("") +
    `<span class="chip">整牛采购累计<b>${money(tot.spend || 0)}</b></span>`;

  const rows = d.suppliers || [];
  const rkOpts = ["A", "B", "C"];
  const full = supState.detail;
  const cols = [
    { h: "编码", c: (r) => `<td class="text">${esc(r.code)}</td>` },
    { h: "名称", c: (r) => `<td>${supInput(r.code, "name", r.name, 180)}</td>` },
    { h: "类型", c: (r) => `<td>${supSelect(r.code, "supplier_type", r.supplier_type, types.includes(r.supplier_type) ? types : [r.supplier_type, ...types])}</td>` },
    { h: "主营品项", c: (r) => `<td>${supInput(r.code, "main_items", r.main_items, 200)}</td>` },
    { h: "联系人", c: (r) => `<td>${supInput(r.code, "contact", r.contact, 74)}</td>` },
    { h: "电话", c: (r) => `<td>${supInput(r.code, "phone", r.phone, 112)}</td>` },
    { h: "结算", c: (r) => `<td>${supSelect(r.code, "settlement", r.settlement, settles)}</td>` },
    { h: "账期天", c: (r) => `<td>${supNum(r.code, "credit_days", r.credit_days, 54, 1)}</td>` },
    { h: "状态", c: (r) => `<td>${supSelect(r.code, "status", r.status, statuses)}</td>` },
    { h: "评级", c: (r) => `<td>${supSelect(r.code, "rating", r.rating, rkOpts)}</td>` },
    { h: "对接人", c: (r) => `<td>${supInput(r.code, "owner", r.owner, 92)}</td>` },
  ];
  if (full) cols.push(
    { h: "地址", c: (r) => `<td>${supInput(r.code, "address", r.address, 210)}</td>` },
    { h: "发票类型", c: (r) => `<td>${supInput(r.code, "invoice_type", r.invoice_type, 124)}</td>` },
    { h: "税率", c: (r) => `<td>${supNum(r.code, "tax_rate", r.tax_rate, 54, 0.01)}</td>` },
    { h: "纳税人识别号", c: (r) => `<td>${supInput(r.code, "tax_no", r.tax_no, 164)}</td>` },
    { h: "开户行/账号", c: (r) => `<td>${supInput(r.code, "bank_account", r.bank_account, 180)}</td>` },
    { h: "合同号", c: (r) => `<td>${supInput(r.code, "contract_no", r.contract_no, 124)}</td>` },
    { h: "合同起", c: (r) => `<td>${supInput(r.code, "contract_start", r.contract_start, 92)}</td>` },
    { h: "合同止", c: (r) => `<td>${supInput(r.code, "contract_end", r.contract_end, 92)}</td>` },
    { h: "首次合作", c: (r) => `<td>${supInput(r.code, "first_deal_date", r.first_deal_date, 92)}</td>` },
    { h: "备注", c: (r) => `<td>${supInput(r.code, "note", r.note, 210)}</td>` },
  );
  cols.push(
    { h: "采购批次", c: (r) => `<td>${r.batches || "—"}</td>` },
    { h: "采购金额", c: (r) => `<td>${r.amount ? money(r.amount) : "—"}</td>` },
    { h: "", c: (r) => `<td><button type="button" class="btn btn--sm btn--ghost" data-sup-del="${esc(r.code)}">删除</button></td>` },
  );
  $("sup-table").innerHTML = rows.length ? `<table><thead><tr>${cols.map((c) => `<th class="text">${c.h}</th>`).join("")}</tr></thead>
    <tbody>${rows.map((r) => `<tr>${cols.map((c) => c.c(r)).join("")}</tr>`).join("")}</tbody></table>
    <p class="muted" style="margin-top:8px">改任何一格都会立即保存到本地 SQLite（ext_qsfin_suppliers）。税率填小数（9% 填 0.09）；勾选上方「显示完整字段」可看/改地址、发票、银行账号、合同期等。采购批次 / 采购金额来自整牛采购台账（按 supplier_code 汇总），其他类型供应商接入采购台账后自动填充。</p>`
    : '<p class="muted">没有匹配的供应商</p>';

  $("sup-table").querySelectorAll("[data-sup]").forEach((el) => {
    el.addEventListener("change", async () => {
      try {
        const out = await callTool("upsert_supplier", { code: el.getAttribute("data-sup"), [el.getAttribute("data-sf")]: el.value });
        setStatus("sup-status", out.summary || "已保存", "ok");
      } catch (err) { setStatus("sup-status", String(err.message || err), "err"); }
    });
  });
  $("sup-table").querySelectorAll("[data-sup-del]").forEach((b) => {
    b.addEventListener("click", async () => {
      try {
        const out = await callTool("delete_supplier", { code: b.getAttribute("data-sup-del") });
        setStatus("sup-status", out.summary || "已删除", "ok");
        await loadSuppliers();
      } catch (err) { setStatus("sup-status", String(err.message || err), "err"); }
    });
  });
}

/* ================= 采购驾驶舱 ================= */
const PO_STATUS_LABEL = {
  ORDERED: "已下单", RECEIVED: "已验收", AT_SLAUGHTER: "在屠", CUT_DONE: "已分割",
  FEE_CONFIRMED: "费用已确认", IN_STOCK: "已入库", SETTLED: "已结算", CLOSED: "已关闭",
};
const PAY_KIND_LABEL = { DEPOSIT: "定金", BALANCE: "尾款", PROC: "加工费", FREIGHT: "运费", OTHER: "其他" };
const PAYEE_LABEL = { supplier: "供应商", slaughter: "屠宰场", logistics: "物流" };
const LIVE_SUPPLIER_TYPES = ["活牛养殖", "活牛批发", "牛肉批发"];

function goPurchaseSub(sub) {
  try { history.replaceState(null, "", `#/${sub}`); } catch { /* ignore */ }
  activateSub("purchase", sub);
}

let opReady = false;

function closeOpeningDrawer() {
  if ($("op-drawer")) $("op-drawer").hidden = true;
  if ($("op-drawer-mask")) $("op-drawer-mask").hidden = true;
  setStatus("op-status", "", "");
}

async function openOpeningDrawer() {
  const d = await callTool("opening_list", {});
  const rows = d.rows || [];
  $("op-drawer-body").innerHTML = rows.length ? `<table class="pe-table"><thead><tr>
      <th class="text">供应商</th><th class="text">类型</th><th>期初金额</th><th class="text">期初日期</th>
    </tr></thead><tbody>${rows.map((r) => `<tr>
      <td class="text">${esc(r.supplier_name)} <span class="muted">${esc(r.supplier_code)}</span></td>
      <td class="text">${esc(r.supplier_type)}</td>
      <td><input class="input input--num" data-op-amt="${esc(r.supplier_code)}" type="number" step="0.01" value="${esc(r.opening_amount || 0)}" /></td>
      <td class="text"><input class="input" data-op-date="${esc(r.supplier_code)}" type="date" value="${esc(r.opening_date || "")}" /></td>
    </tr>`).join("")}</tbody></table>` : '<p class="muted">没有可维护期初的供应商</p>';
  setStatus("op-status", "", "");
  $("op-drawer-mask").hidden = false;
  $("op-drawer").hidden = false;
}

async function saveOpeningDrawer() {
  const amts = [...$("op-drawer-body").querySelectorAll("[data-op-amt]")];
  try {
    setStatus("op-status", "保存中…", "");
    for (const el of amts) {
      const code = el.getAttribute("data-op-amt");
      const dateEl = $("op-drawer-body").querySelector(`[data-op-date="${code}"]`);
      await callTool("opening_upsert", {
        supplier_code: code,
        opening_amount: el.value,
        opening_date: dateEl ? dateEl.value : "",
      });
    }
    closeOpeningDrawer();
    await loadCockpit();
  } catch (err) { setStatus("op-status", String(err.message || err), "err"); }
}

let ckTab = "overview";
let lastAlertGroups = [];
let lastAlertSummary = {};
let lastAlertsFlat = [];
const altClosed = new Set();   // 已折叠的类目
const altMoreOn = new Set();   // 已展开全部的类目
const ALT_PREVIEW = 4;

function alertSevLabel(a) { return a.level === "danger" ? "严重" : "关注"; }

function alertRowHtml(a) {
  const lv = a.level === "danger" ? "danger" : "warn";
  const doc = esc(a.doc_no || "");
  const kind = a.kind || "";
  let meta = "";
  let right = "";
  if (kind === "出肉异常") {
    meta = `${esc(a.party || "—")}${a.sub ? " · " + esc(a.sub) : ""}${a.date ? " · " + esc(a.date) : ""}`;
    right = `<span class="alt-delta ${Number(a.rate) < 0 ? "is-neg" : ""}">${pct(a.rate)}</span><span class="alt-amt">${money(a.amount)}</span>`;
  } else if (kind === "应付超期") {
    meta = `${esc(a.party || "—")} · 账期至 ${esc(a.due_date || "—")}`;
    right = `<span class="alt-amt is-hot">${money(a.amount)}</span>`;
  } else {
    meta = esc(a.party || a.message || "");
    right = a.rate !== undefined && a.rate !== null ? `<span class="alt-delta">${pct(Math.abs(Number(a.rate)))}</span>` : "";
  }
  const pipeAttr = kind === "管线挂起" ? ` data-alt-pipe="${esc(a.pipe_key || "")}" style="cursor:pointer"` : "";
  const tip = esc(a.message || "") + (kind === "出肉异常" ? " · 点击查看该批分部位" : (kind === "管线挂起" ? " · 点击查看明细" : ""));
  return `<div class="alt-row is-${lv}"${kind === "出肉异常" ? ` data-alt-batch="${doc}" style="cursor:pointer"` : ""}${pipeAttr} title="${tip}">
    <span class="alt-sev">${alertSevLabel(a)}</span>
    <div class="alt-main">
      <div class="alt-line1"><b class="alt-doc">${doc}</b><span class="alt-right">${right}</span></div>
      <span class="alt-meta">${meta}</span>
    </div>
  </div>`;
}

function alertGroupHtml(g) {
  const kind = g.kind || "";
  const items = g.items || [];
  const lv = g.danger > 0 ? "danger" : "warn";
  const closed = altClosed.has(kind);
  const more = altMoreOn.has(kind);
  const shown = more ? items : items.slice(0, ALT_PREVIEW);
  const hiddenN = items.length - shown.length;
  const badges =
    (g.danger ? `<em class="alt-b is-danger">严重 ${g.danger}</em>` : "") +
    (g.warn ? `<em class="alt-b is-warn">关注 ${g.warn}</em>` : "");
  const amt = g.amount ? `<span class="alt-head-amt">涉及 ${money(g.amount)}</span>` : "";
  return `<section class="alt-card is-${lv} ${closed ? "is-closed" : ""}" data-alt-kind="${esc(kind)}">
    <button type="button" class="alt-head" data-alt-toggle="${esc(kind)}" aria-expanded="${closed ? "false" : "true"}">
      <span class="alt-dot"></span>
      <span class="alt-kind">${esc(kind)}</span>
      <span class="alt-count">${items.length}</span>
      <span class="alt-badges">${badges}</span>
      ${amt}
      <span class="alt-caret">${closed ? "▸" : "▾"}</span>
    </button>
    ${closed ? "" : `<div class="alt-body">
      ${shown.map(alertRowHtml).join("")}
      ${hiddenN > 0 ? `<button type="button" class="alt-more" data-alt-more="${esc(kind)}">展开其余 ${hiddenN} 条 ▾</button>` : ""}
      ${more && items.length > ALT_PREVIEW ? `<button type="button" class="alt-more" data-alt-less="${esc(kind)}">收起 ▴</button>` : ""}
      ${kind === "出肉异常" ? `<button type="button" class="alt-more" data-alt-go="yield">到「出肉差异」板块看全量分析 →</button>` : ""}
    </div>`}
  </section>`;
}

function renderAlerts() {
  const el = $("ck-alerts");
  if (!el) return;
  const flat = lastAlertsFlat || [];
  if (!flat.length) {
    el.innerHTML = '<p class="muted">当前没有红灯事项</p>';
    return;
  }
  const s = lastAlertSummary || {};
  const bar = `<div class="alt-bar">
    <span class="chip chip--danger">严重<b>${num(s.danger, 0)}</b></span>
    <span class="chip chip--warn">关注<b>${num(s.warn, 0)}</b></span>
    <span class="chip">共<b>${num(s.total, 0)}</b>条 · ${num(s.kinds, 0)} 类</span>
    <span class="alt-bar-hint">按严重程度与涉及金额排序；点类目可折叠</span>
  </div>`;
  const cards = (lastAlertGroups || []).map(alertGroupHtml).join("");
  el.innerHTML = bar + `<div class="alt-grid">${cards}</div>`;
  el.querySelectorAll("[data-alt-toggle]").forEach((b) => b.addEventListener("click", () => {
    const k = b.getAttribute("data-alt-toggle");
    if (altClosed.has(k)) altClosed.delete(k); else altClosed.add(k);
    renderAlerts();
  }));
  el.querySelectorAll("[data-alt-more]").forEach((b) => b.addEventListener("click", () => {
    altMoreOn.add(b.getAttribute("data-alt-more"));
    renderAlerts();
  }));
  el.querySelectorAll("[data-alt-less]").forEach((b) => b.addEventListener("click", () => {
    altMoreOn.delete(b.getAttribute("data-alt-less"));
    renderAlerts();
  }));
  el.querySelectorAll("[data-alt-go]").forEach((b) => b.addEventListener("click", () => {
    switchCkTab(b.getAttribute("data-alt-go"));
  }));
  el.querySelectorAll("[data-alt-pipe]").forEach((row) => row.addEventListener("click", () => {
    openPipeDrawer(row.getAttribute("data-alt-pipe"));
  }));
  el.querySelectorAll("[data-alt-batch]").forEach((row) => row.addEventListener("click", () => {
    switchCkTab("yield");
    openYieldDetail(row.getAttribute("data-alt-batch"));
  }));
}
let lastPipeNodes = [];
function pipePoTable(items, emptyText) {
  if (!items || !items.length) return `<p class="muted">${emptyText}</p>`;
  return `<table class="pe-table"><thead><tr>
      <th class="text">采购订单</th><th class="text">日期</th><th class="text">供应商</th><th>头数</th><th>金额</th><th class="text">状态</th>
    </tr></thead><tbody>${items.map((r) => `<tr>
      <td class="text"><b>${esc(r.po_no)}</b></td><td class="text">${esc(r.date || "—")}</td>
      <td class="text">${esc(r.supplier || "—")}</td>
      <td>${num(r.heads, 0)}</td><td>${money(r.amount)}</td>
      <td class="text">${esc(r.status || "—")}</td>
    </tr>`).join("")}</tbody></table>`;
}

function openPipeDrawer(key) {
  const n = (lastPipeNodes || []).find((x) => x.key === key);
  if (!n) return;
  yvDrawerToken++;
  const stuck = n.items_stuck || [];
  const done = n.items_done || [];
  $("yv-drawer-title").textContent = `采购进度 · ${n.label}`;
  $("yv-drawer-sub").textContent = `${num(n.done, 0)} 批已进入 · ${money(n.amount)} · 共 ${num(n.heads_done, 0)} 头` +
    (stuck.length ? ` · 卡 ${num(n.stuck, 0)} 批 / ${num(n.heads_stuck, 0)} 头（${n.stuck_hint || n.hint || ""}）` : " · 无挂起");
  $("yv-drawer-body").innerHTML =
    `<div class="strip"><span class="chip">已进入<b>${num(n.done, 0)} 批</b></span>` +
    `<span class="chip">金额<b>${money(n.amount)}</b></span>` +
    `<span class="chip">头数<b>${num(n.heads_done, 0)} 头</b></span>` +
    `<span class="chip ${stuck.length ? "chip--warn" : ""}">卡住<b>${num(n.stuck, 0)} 批</b></span></div>` +
    (stuck.length ? `<h4 style="margin:14px 0 6px">卡在这一步（${stuck.length}）<span class="muted" style="font-weight:400"> · ${esc(n.stuck_hint || "")}</span></h4>${pipePoTable(stuck, "")}` : "") +
    `<h4 style="margin:14px 0 6px">已进入该步骤（${done.length}）</h4>${pipePoTable(done, "该步骤暂无订单")}`;
  $("yv-drawer-foot").innerHTML =
    `<button type="button" class="btn btn--ghost" id="btn-yv-cancel">关闭</button>` +
    `<button type="button" class="btn btn--primary" id="btn-pipe-go">去对应页面处理 →</button>`;
  $("btn-yv-cancel").addEventListener("click", closeYieldDrawer);
  $("btn-pipe-go").addEventListener("click", () => { closeYieldDrawer(); goPurchaseSub(n.go || "po"); });
  setStatus("yv-status", "", "");
  $("yv-drawer-mask").hidden = false;
  $("yv-drawer").hidden = false;
}

let yvDim = "cut";
let yvFilter = null;   // {kind:'level'|'cut'|'source'|'channel'|'slaughter', key, label}
let lastYield = null;
let ckTabsReady = false;

function switchCkTab(name) {
  ckTab = name || "overview";
  if (currentSub !== "cockpit") {
    try { history.replaceState(null, "", "#/cockpit"); } catch { /* ignore */ }
    groupSub.purchase = "cockpit";
    currentSub = "cockpit";
    document.querySelectorAll('[data-group="purchase"] [data-subpage-panel]').forEach((p) => { p.hidden = p.getAttribute("data-subpage-panel") !== "cockpit"; });
  }
  syncCkPane();
}

function bindCkTabs() {
  if (ckTabsReady) return;
  const dims = $("ck-yield-dims");
  if (dims) {
    dims.querySelectorAll("[data-yv-dim]").forEach((b) => {
      b.addEventListener("click", () => {
        yvDim = b.getAttribute("data-yv-dim") || "cut";
        dims.querySelectorAll("[data-yv-dim]").forEach((x) => x.classList.toggle("is-on", x === b));
        renderYieldPanel(lastYield || {});
      });
    });
  }
  ckTabsReady = true;
}

async function loadCockpit() {
  bindCkTabs();
  switchCkTab(ckTab);
  const rg = gRange();
  const d = await callTool("procurement_cockpit", { date_from: rg.date_from, date_to: rg.date_to });
  const h = d.hero || {};
  const k = d.kpis || {};
  if ($("ck-range")) {
    $("ck-range").innerHTML = `<span class="chip">期间（全局）<b>${esc(gLabel())}</b></span>`;
  }
  if ($("ck-hero")) {
    $("ck-hero").innerHTML =
      `${esc(h.period || gLabel())} 采购 <b>${num(h.heads, 0)}</b> 头 · <b>${money(h.amount)}</b> · 单头均采购额 <b>${money(h.per_head)}</b>` +
      ` · 应付余额 <b>${money(h.payable)}</b>（期初 ${money(h.opening)} + 本期 ${money(h.current_due)} − 已付 ${money(h.current_paid)}）` +
      ` · 超期 <b>${num(h.overdue_count, 0)}</b> 笔 ${money(h.overdue_amount)} · 在途 <b>${num(k.in_transit_heads, 0)}</b> 头`;
  }
  const cards = [
    { l: "本期采购", v: money(k.purchase_amount), h: `${num(k.heads, 0)} 头 · 单头均采购额 ${money(k.per_head)}` },
    { l: "应付余额", v: money(k.payable_balance), h: `期初 ${money(k.payable_opening)} + 本期 ${money(k.payable_current_due)} − 已付 ${money(k.payable_paid)}`, cls: (k.payable_balance || 0) > 0 ? "stat--warn" : "stat--ok" },
    { l: "超期", v: `${num(k.overdue_count, 0)} 笔 / ${money(k.overdue_amount)}`, h: "过账期仍有余额", cls: (k.overdue_count || 0) > 0 ? "stat--danger" : "stat--ok" },
    { l: "牛只位置", v: `在途 ${num(k.in_transit_heads, 0)} 头`, h: `待宰 ${num(k.waiting_slaughter_heads, 0)} 头 · 在屠 ${num(k.at_slaughter_heads, 0)} 头 · 在库 ${num(k.stock_kg, 1)} kg · 点开看牛只台账 ›`, go: "animals" },
  ];
  $("ck-kpis").innerHTML = cards.map((c) => `<div class="stat ${c.cls || ""}${c.go ? " stat--go" : ""}" ${c.go ? `data-ck-go="${c.go}" role="button" tabindex="0"` : ""}><div class="stat__label">${esc(c.l)}</div><div class="stat__num">${c.v}</div><div class="stat__hint">${esc(c.h)}</div></div>`).join("");
  const anCard = $("ck-kpis").querySelector('[data-ck-go="animals"]');
  if (anCard) {
    anCard.addEventListener("click", () => openAnimalDrawer(""));
    anCard.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); openAnimalDrawer(""); } });
  }

  const pipe = d.pipeline || {};
  const nodes = pipe.nodes || [];
  lastPipeNodes = nodes;
  $("ck-pipeline").innerHTML = nodes.map((n, i) => {
    const stuck = Number(n.stuck) || 0;
    return `<button type="button" class="pipe-card ${stuck > 0 ? "has-stuck" : ""}" data-pipe-node="${esc(n.key)}" title="点击查看该节点明细">
      <div class="pipe-card__head"><span class="n">${i + 1}</span><span class="lbl">${esc(n.label)}</span></div>
      <div class="pipe-card__num">${num(n.done, 0)}<span> 批</span></div>
      <div class="pipe-card__amt">${money(n.amount)}</div>
      <div class="pipe-card__foot">${stuck > 0 ? `<span class="stuck">卡 ${stuck} 批</span><span class="meta">${esc(n.hint || "")}</span>` : '<span class="meta">无挂起</span>'}</div>
    </button>`;
  }).join("") || '<p class="muted">暂无管线数据</p>';
  $("ck-pipeline").querySelectorAll("[data-pipe-node]").forEach((el) => {
    el.addEventListener("click", () => openPipeDrawer(el.getAttribute("data-pipe-node")));
  });
  if ($("ck-pipeline-note")) {
    const u = pipe.unlinked_batches || 0;
    $("ck-pipeline-note").textContent = u ? `另有 ${u} 批历史屠宰批次未挂 PO` : "";
  }
  // 管线卡住项 → 并入红灯清单（只看例外）
  const pipeStuck = nodes.filter((n) => (Number(n.stuck) || 0) > 0);
  const pipeGroup = pipeStuck.length ? {
    kind: "管线挂起",
    count: pipeStuck.length,
    danger: 0,
    warn: pipeStuck.length,
    amount: 0,
    items: pipeStuck.map((n) => ({
      level: "warn", kind: "管线挂起", doc_no: n.label, party: n.hint || "",
      message: n.hint || "", go: n.go || "po", rate: null, pipe_key: n.key,
    })),
  } : null;

  lastYield = d.yield || {};
  yvFilter = null;   // 期间/数据刷新后清空联动筛选，避免筛选条件与统计口径不一致
  renderYieldPanel(lastYield);

  const pay = d.payable || {};
  const prs = pay.rows || [];
  const tot = pay.totals || {};
  $("ck-payable").innerHTML = prs.length ? `<table class="pe-table"><thead><tr>
      <th class="text">供应商</th><th class="text">类型</th><th>期初</th><th>本期应付</th><th>已付</th><th>余额</th><th>超期金额</th><th class="text">账龄</th>
    </tr></thead><tbody>${prs.map((r) => `<tr>
      <td class="text">${esc(r.supplier_name)}</td><td class="text">${esc(r.supplier_type)}</td>
      <td>${money(r.opening)}</td><td>${money(r.current_due)}</td><td>${money(r.current_paid)}</td>
      <td><b>${money(r.balance)}</b></td><td>${money(r.overdue_amount)}</td><td class="text" title="${esc(r.oldest_due || "")}">${fmtAging(r.aging)}</td>
    </tr>`).join("")}</tbody>
    <tfoot><tr><td class="text" colspan="2">合计</td><td>${money(tot.opening)}</td><td>${money(tot.current_due)}</td><td>${money(tot.current_paid)}</td>
      <td>${money(tot.balance)}</td><td>${money(tot.overdue_amount)}</td><td class="text">${fmtAging(tot.aging)}</td></tr></tfoot></table>`
    : '<p class="muted">暂无应付</p>';

  lastAlertGroups = (d.alert_groups || []).slice();
  lastAlertSummary = d.alert_summary || {};
  lastAlertsFlat = d.alerts || [];
  if (pipeGroup) {
    lastAlertGroups.push(pipeGroup);
    lastAlertSummary = {
      ...lastAlertSummary,
      warn: (Number(lastAlertSummary.warn) || 0) + pipeGroup.warn,
      total: (Number(lastAlertSummary.total) || 0) + pipeGroup.warn,
      kinds: (Number(lastAlertSummary.kinds) || 0) + 1,
    };
    if (!lastAlertsFlat.length) lastAlertsFlat = pipeGroup.items.slice();
  }
  renderAlerts();

  const mix = d.cost_mix || {};
  const parts = [
    ["活牛款", mix.live], ["运输", mix.freight], ["加工费", mix.proc], ["其他", mix.other],
  ];
  const mixSum = parts.reduce((a, p) => a + (Number(p[1]) || 0), 0);
  $("ck-mix").innerHTML =
    `<div class="mix-grid">` + parts.map(([name, val]) => {
      const v = Number(val) || 0;
      const share = mixSum ? (v / mixSum * 100).toFixed(1) : "0.0";
      return `<div class="mix-card">
        <div class="mix-card__l">${esc(name)}</div>
        <div class="mix-card__v">${money(v)}</div>
        <div class="mix-card__p">占 ${share}%</div>
        <div class="mix-track"><div class="mix-fill" style="width:${share}%"></div></div>
      </div>`;
    }).join("") + `</div>` +
    `<p class="muted mix-foot">近 30 天合计 <b>${money(mixSum)}</b> · 单头平均成本 <b>${money(mix.per_head_avg)}</b></p>`;

  if (!opReady && $("btn-op-open")) {
    $("btn-op-open").addEventListener("click", () => openOpeningDrawer());
    $("btn-op-close").addEventListener("click", closeOpeningDrawer);
    $("btn-op-cancel").addEventListener("click", closeOpeningDrawer);
    $("op-drawer-mask").addEventListener("click", closeOpeningDrawer);
    $("btn-op-save").addEventListener("click", saveOpeningDrawer);
    opReady = true;
  }
  if (!yvReady && $("btn-yv-open")) {
    $("btn-yv-open").addEventListener("click", () => openYieldThresholdDrawer());
    if ($("btn-yv-list")) $("btn-yv-list").addEventListener("click", () => goPurchaseSub("purchase-entry"));
    $("btn-yv-close").addEventListener("click", closeYieldDrawer);
    $("yv-drawer-mask").addEventListener("click", closeYieldDrawer);
    yvReady = true;
  }
}

let yvReady = false;

function yvTag(level, label) {
  return `<span class="yv-tag is-${esc(level || "green")}">${esc(label || level || "")}</span>`;
}

function fmtAging(ag) { return agingText(ag); }

function agingText(ag) {
  const a = ag || {};
  const parts = [];
  if (Number(a.not_due) > 0.004) parts.push(`未到期 ${money(a.not_due)}`);
  if (Number(a.d1_30) > 0.004) parts.push(`1-30 ${money(a.d1_30)}`);
  if (Number(a.d31_60) > 0.004) parts.push(`31-60 ${money(a.d31_60)}`);
  if (Number(a.d60_plus) > 0.004) parts.push(`<span class="aging-hot">60+ ${money(a.d60_plus)}</span>`);
  return parts.length ? parts.join(" · ") : "—";
}

function renderYieldPanel(yv) {
  const s = yv.summary || {};
  const std = yv.std || {};
  const counts = s.counts || {};
  if (!$("ck-yield-chips")) return;
  if (!(s.batches > 0)) {
    $("ck-yield-chips").innerHTML = "";
    $("ck-yield-counts").innerHTML = "";
    $("ck-yield-cuts").innerHTML = '<p class="muted">暂无出肉数据</p>';
    $("ck-yield-rows").innerHTML = "";
    return;
  }
  $("ck-yield-chips").innerHTML =
    `<span class="chip">牛只数<b>${num(s.heads, 0)} 头</b></span>` +
    `<span class="chip">采购成本<b>${money(s.total_cost)}</b></span>` +
    `<span class="chip">单头成本<b>${money(s.cost_per_head)}</b></span>` +
    `<span class="chip">实际出成成本<b>${money(s.cost_per_kg_actual)}/kg</b></span>` +
    `<span class="chip" title="集团参数 cost_alloc_method：1 系数法 / 2 售价法 / 3 均摊法">成本口径<b>${esc((s.cost_method_label || "系数法").split("（")[0])}</b></span>` +
    `<span class="chip">理论出成率<b>${pct(std.std_rate, 1)}</b></span>` +
    `<span class="chip">实际出成率<b>${pct(s.actual_rate, 1)}</b>（${num(s.rate_gap_pp, 1)}pp）</span>` +
    `<span class="chip">差异<b class="${(s.var_kg || 0) < 0 ? "yv-neg" : ""}">${num(s.var_kg, 1)} kg（${pct(s.var_rate)}）</b></span>` +
    `<span class="chip">金额影响<b>${money(s.amount_impact)}</b></span>`;
  $("ck-yield-counts").innerHTML =
    yvLevelChip("green", "正常", counts.green, "chip") +
    yvLevelChip("yellow", "关注", counts.yellow, "chip chip--warn") +
    yvLevelChip("orange", "预警", counts.orange, "chip chip--warn") +
    yvLevelChip("red", "异常", counts.red, "chip chip--danger");
  $("ck-yield-counts").querySelectorAll("[data-yv-level]").forEach((el) => {
    el.addEventListener("click", () => {
      const lv = el.getAttribute("data-yv-level");
      if (yvFilter && yvFilter.kind === "level" && yvFilter.key === lv) yvFilter = null;
      else yvFilter = { kind: "level", key: lv, label: "等级 " + (el.getAttribute("data-yv-level-label") || lv) };
      renderYieldPanel(lastYield || {});
    });
  });
  const dims = $("ck-yield-dims");
  if (dims) dims.querySelectorAll("[data-yv-dim]").forEach((x) => x.classList.toggle("is-on", x.getAttribute("data-yv-dim") === yvDim));
  if (yvFilter && yvFilter.kind !== "level" && yvFilter.kind !== yvDim) yvFilter = null;
  if (yvDim === "source") {
    const segs = yv.by_source || [];
    $("ck-yield-cuts").innerHTML = segs.length ? `<table class="pe-table"><thead><tr>
        <th class="text">牛源供应商</th><th class="text">渠道</th><th>批次</th><th>头数</th><th>单头成本</th><th>实际成本/kg</th><th>出成率</th><th>理论kg</th><th>实际kg</th><th>差异kg</th><th>差异率</th><th class="text">等级</th><th>金额影响</th>
      </tr></thead><tbody>${segs.map((c) => `<tr class="pe-row yv-pick ${yvPickOn("source", c.key ?? c.name) ? "is-on" : ""}" data-yv-pick="source" data-yv-key="${esc(c.key ?? c.name)}" data-yv-label="${esc(c.name)}" title="点击筛选下方该牛源的批次">
        <td class="text">${esc(c.name)}</td><td class="text">${esc(c.channel || "—")}</td><td>${num(c.batches, 0)}</td><td>${num(c.heads, 0)}</td>
        <td>${money(c.cost_per_head)}</td><td>${money(c.cost_per_kg_actual)}</td>
        <td>${pct(c.carcass_kg ? c.actual_kg / c.carcass_kg : 0, 1)}</td>
        <td>${num(c.theory_kg, 1)}</td><td>${num(c.actual_kg, 1)}</td>
        <td class="${c.var_kg < 0 ? "yv-neg" : ""}">${num(c.var_kg, 1)}</td><td>${pct(c.var_rate)}</td>
        <td class="text">${yvTag(c.level, c.level_label)}</td><td>${money(c.amount_impact)}</td>
      </tr>`).join("")}</tbody></table>` : '<p class="muted">暂无该维度数据</p>';
  } else if (yvDim === "channel") {
    const segs = yv.by_channel || [];
    $("ck-yield-cuts").innerHTML = segs.length ? `<table class="pe-table"><thead><tr>
        <th class="text">渠道类型</th><th>批次</th><th>头数</th><th>单头成本</th><th>实际成本/kg</th><th>出成率</th><th>理论kg</th><th>实际kg</th><th>差异kg</th><th>差异率</th><th class="text">等级</th><th>金额影响</th>
      </tr></thead><tbody>${segs.map((c) => `<tr class="pe-row yv-pick ${yvPickOn("channel", c.key ?? c.name) ? "is-on" : ""}" data-yv-pick="channel" data-yv-key="${esc(c.key ?? c.name)}" data-yv-label="${esc(c.name)}" title="点击筛选下方该渠道的批次">
        <td class="text">${esc(c.name)}</td><td>${num(c.batches, 0)}</td><td>${num(c.heads, 0)}</td>
        <td>${money(c.cost_per_head)}</td><td>${money(c.cost_per_kg_actual)}</td>
        <td>${pct(c.carcass_kg ? c.actual_kg / c.carcass_kg : 0, 1)}</td>
        <td>${num(c.theory_kg, 1)}</td><td>${num(c.actual_kg, 1)}</td>
        <td class="${c.var_kg < 0 ? "yv-neg" : ""}">${num(c.var_kg, 1)}</td><td>${pct(c.var_rate)}</td>
        <td class="text">${yvTag(c.level, c.level_label)}</td><td>${money(c.amount_impact)}</td>
      </tr>`).join("")}</tbody></table>` : '<p class="muted">暂无该维度数据</p>';
  } else if (yvDim === "slaughter") {
    const segs = yv.by_slaughter || [];
    $("ck-yield-cuts").innerHTML = segs.length ? `<table class="pe-table"><thead><tr>
        <th class="text">屠宰场</th><th>批次</th><th>头数</th><th>单头成本</th><th>实际成本/kg</th><th>出成率</th><th>理论kg</th><th>实际kg</th><th>差异kg</th><th>差异率</th><th class="text">等级</th><th>金额影响</th>
      </tr></thead><tbody>${segs.map((c) => `<tr class="pe-row yv-pick ${yvPickOn("slaughter", c.key ?? c.name) ? "is-on" : ""}" data-yv-pick="slaughter" data-yv-key="${esc(c.key ?? c.name)}" data-yv-label="${esc(c.name)}" title="点击筛选下方该屠宰场的批次">
        <td class="text">${esc(c.name)}</td><td>${num(c.batches, 0)}</td><td>${num(c.heads, 0)}</td>
        <td>${money(c.cost_per_head)}</td><td>${money(c.cost_per_kg_actual)}</td>
        <td>${pct(c.carcass_kg ? c.actual_kg / c.carcass_kg : 0, 1)}</td>
        <td>${num(c.theory_kg, 1)}</td><td>${num(c.actual_kg, 1)}</td>
        <td class="${c.var_kg < 0 ? "yv-neg" : ""}">${num(c.var_kg, 1)}</td><td>${pct(c.var_rate)}</td>
        <td class="text">${yvTag(c.level, c.level_label)}</td><td>${money(c.amount_impact)}</td>
      </tr>`).join("")}</tbody></table>` : '<p class="muted">暂无该维度数据</p>';
  } else {
    const cuts = (yv.cut_summary || []);
    $("ck-yield-cuts").innerHTML = cuts.length ? `<table class="pe-table"><thead><tr>
        <th class="text">部位</th><th title="经验系数 exp_coef（可在「部位成本」维护）">系数</th><th>标准出肉率</th><th>实际出肉率</th><th>偏差</th><th>单位成本</th><th>理论kg</th><th>实际kg</th><th>差异kg</th><th>差异率</th><th class="text">等级</th><th>理论成本</th><th>实际成本</th><th>成本差异</th>
      </tr></thead><tbody>${cuts.map((c) => `<tr class="pe-row yv-pick ${yvPickOn("cut", c.cut) ? "is-on" : ""}" data-yv-pick="cut" data-yv-key="${esc(c.cut)}" data-yv-label="${esc(c.cut)}" title="点击筛选下方该部位非正常的批次">
        <td class="text">${esc(c.cut)}</td><td>${num(c.exp_coef, 2)}</td><td>${pct(c.theory_rate, 2)}</td><td>${pct(c.actual_rate, 2)}</td>
        <td class="${(c.rate_gap_pp || 0) < 0 ? "yv-neg" : ""}">${num(c.rate_gap_pp, 2)}pp</td>
        <td>${money(c.unit_cost)}</td>
        <td>${num(c.theory_kg, 1)}</td><td>${num(c.actual_kg, 1)}</td>
        <td class="${c.var_kg < 0 ? "yv-neg" : ""}">${num(c.var_kg, 1)}</td><td>${pct(c.var_rate)}</td>
        <td class="text">${yvTag(c.level, c.level_label)}</td>
        <td>${money(c.theory_cost)}</td><td>${money(c.actual_cost)}</td>
        <td class="${(c.amount_impact || 0) < 0 ? "yv-neg" : ""}">${money(c.amount_impact)}</td>
      </tr>`).join("")}</tbody></table>
      <p class="muted" style="margin:6px 0 0">成本口径：<b>${esc((yv.summary && yv.summary.cost_method_label) || "系数法")}</b> · 单位成本 = 可分摊成本 ÷ Σ(部位标准出成 × 系数) × 系数（元/kg 出成）；理论/实际成本 = 理论/实际 kg × 单位成本；成本差异 = 实际成本 − 理论成本（负数=少出肉造成的成本损失）。</p>` : '<p class="muted">暂无该维度数据</p>';
  }
  $("ck-yield-cuts").querySelectorAll("[data-yv-pick]").forEach((tr) => {
    tr.addEventListener("click", () => {
      const kind = tr.getAttribute("data-yv-pick");
      const key = tr.getAttribute("data-yv-key");
      if (yvFilter && yvFilter.kind === kind && yvFilter.key === key) yvFilter = null;
      else yvFilter = { kind, key, label: tr.getAttribute("data-yv-label") || key };
      renderYieldPanel(lastYield || {});
    });
  });
  const allRows = yv.rows || [];
  let rows = allRows;
  if (yvFilter) {
    if (yvFilter.kind === "level") rows = allRows.filter((r) => r.level === yvFilter.key);
    else if (yvFilter.kind === "cut") rows = allRows.filter((r) => (r.cuts_bad || []).includes(yvFilter.key));
    else if (yvFilter.kind === "source") rows = allRows.filter((r) => (r.source_code || r.source_name) === yvFilter.key || (r.source_name || "") === yvFilter.key);
    else if (yvFilter.kind === "channel") rows = allRows.filter((r) => (r.channel || "") === yvFilter.key);
    else if (yvFilter.kind === "slaughter") rows = allRows.filter((r) => (r.slaughter_house_code || r.slaughter_house_name) === yvFilter.key || (r.slaughter_house_name || "") === yvFilter.key);
  }
  const bar = yvFilter
    ? `<span>已筛选：<b>${esc(yvFilter.label)}</b></span> <span class="muted">${rows.length}/${allRows.length} 批</span> <button type="button" class="btn btn--sm btn--ghost" data-yv-clear>清除筛选</button>`
    : `<span class="muted">点上方等级或汇总行可筛选（${allRows.length} 批）</span>`;
  if ($("ck-yield-filter")) $("ck-yield-filter").innerHTML = bar;
  const shown = rows.slice(0, 15);
  $("ck-yield-rows").innerHTML = (shown.length ? `<table class="pe-table"><thead><tr>
      <th class="text">批次</th><th class="text">日期</th><th class="text">牛源</th><th class="text">屠宰场</th><th>头数</th><th>胴体kg</th><th>单头成本</th><th>实际成本/kg</th><th>出成率</th><th>理论kg</th><th>实际kg</th><th>差异kg</th><th>差异率</th><th class="text">等级</th><th>金额影响</th>
    </tr></thead><tbody>${shown.map((r) => `<tr class="pe-row" data-yv-batch="${esc(r.batch_no)}" title="点击查看分部位">
      <td class="text">${esc(r.batch_no)}</td><td class="text">${esc(r.date)}</td>
      <td class="text">${esc(r.source_name || "—")}</td><td class="text">${esc(r.slaughter_house_name || "—")}</td>
      <td>${num(r.heads, 0)}</td>
      <td>${num(r.carcass_kg, 1)}</td><td>${money(r.cost_per_head)}</td><td>${money(r.cost_per_kg_actual)}</td>
      <td>${pct(r.actual_rate, 1)}</td>
      <td>${num(r.theory_kg, 1)}</td><td>${num(r.actual_kg, 1)}</td>
      <td class="${r.var_kg < 0 ? "yv-neg" : ""}">${num(r.var_kg, 1)}</td><td>${pct(r.var_rate)}</td>
      <td class="text">${yvTag(r.level, r.level_label)}</td><td>${money(r.amount_impact)}</td>
    </tr>`).join("")}</tbody></table>` : '<p class="muted" style="margin:8px 0">该筛选条件下没有批次</p>');
  const clr = $("ck-yield-filter") ? $("ck-yield-filter").querySelector("[data-yv-clear]") : $("ck-yield-rows").querySelector("[data-yv-clear]");
  if (clr) clr.addEventListener("click", () => { yvFilter = null; renderYieldPanel(lastYield || {}); });
  $("ck-yield-rows").querySelectorAll("[data-yv-batch]").forEach((tr) => {
    tr.addEventListener("click", () => openYieldDetail(tr.getAttribute("data-yv-batch")));
  });
}

function yvLevelChip(level, label, n, cls) {
  const on = yvFilter && yvFilter.kind === "level" && yvFilter.key === level;
  return `<button type="button" class="${cls} chip--btn ${on ? "is-on" : ""}" data-yv-level="${level}" data-yv-level-label="${label}" title="点击只看「${label}」批次">${label}<b>${n || 0}</b></button>`;
}

function yvPickOn(kind, key) {
  return yvFilter && yvFilter.kind === kind && yvFilter.key === key;
}

let yvDrawerToken = 0;

function closeYieldDrawer() {
  yvDrawerToken++;
  if ($("yv-drawer")) $("yv-drawer").hidden = true;
  if ($("yv-drawer-mask")) $("yv-drawer-mask").hidden = true;
  setStatus("yv-status", "", "");
}

async function openYieldDetail(batchNo) {
  const tok = ++yvDrawerToken;
  try {
    const d = await callTool("yield_variance_detail", { batch_no: batchNo });
    if (tok !== yvDrawerToken) return;   // 请求返回前已被关闭/切换，丢弃这次结果
    const b = d.batch || {};
    $("yv-drawer-title").textContent = `出肉差异 · ${b.batch_no || batchNo}`;
    const attr = d.attribution || b;
    $("yv-drawer-sub").textContent = `${b.date || ""} · ${num(b.heads, 0)} 头 · 胴体 ${num(b.carcass_kg, 1)} kg（头均 ${num(b.carcass_per_head, 1)}） · 理论 ${num(b.theory_kg, 1)} / 实际 ${num(b.actual_kg, 1)} · 差异 ${num(b.var_kg, 2)} kg · 牛源：${attr.source_name || "—"}（${attr.channel || "—"}） · 屠宰场：${attr.slaughter_house_name || "—"}`;
    const cuts = d.cuts || [];
    const bp = d.byproduct || {};
    const std = d.std || {};
    $("yv-drawer-body").innerHTML =
      `<div class="strip"><span class="chip">牛只数<b>${num(b.heads, 0)} 头</b></span>` +
      `<span class="chip">胴体<b>${num(b.carcass_kg, 1)} kg</b></span>` +
      `<span class="chip">理论出肉率<b>${pct(b.theory_rate, 1)}</b></span>` +
      `<span class="chip">实际出肉率<b>${pct(b.actual_rate, 1)}</b>（${num(b.rate_gap_pp, 1)}pp）</span>` +
      `<span class="chip">等级<b>${yvTag(b.level, b.level_label)}</b></span>` +
      `<span class="chip">差异率<b>${pct(b.var_rate)}</b></span>` +
      `<span class="chip">金额影响<b>${money(b.amount_impact)}</b></span></div>` +
      `<div class="strip yv-cost-row">` +
      `<span class="chip">采购单价<b>${money(b.unit_price)}/kg 胴体</b></span>` +
      `<span class="chip">采购金额<b>${money(b.purchase_cost)}</b></span>` +
      `<span class="chip">加工费<b>${money(b.processing_fee)}</b></span>` +
      `<span class="chip">采购总成本<b>${money(b.total_cost)}</b></span>` +
      `<span class="chip chip--acid">单头成本<b>${money(b.cost_per_head)}</b></span>` +
      `<span class="chip">每 kg 胴体成本<b>${money(b.cost_per_kg_carcass)}</b></span>` +
      `<span class="chip">理论出成成本<b>${money(b.cost_per_kg_theory)}/kg</b></span>` +
      `<span class="chip ${(b.cost_gap_per_kg || 0) > 0 ? "chip--danger" : ""}">实际出成成本<b>${money(b.cost_per_kg_actual)}/kg</b>（${num(b.cost_gap_per_kg, 2)}）</span>` +
      `</div>` +
      `<table class="pe-table"><thead><tr><th class="text">部位</th><th>系数</th><th>标准出肉率</th><th>实际出肉率</th><th>偏差</th><th>单位成本</th><th>理论kg</th><th>实际kg</th><th>差异kg</th><th>差异率</th><th>理论成本</th><th>实际成本</th><th class="text">等级</th><th>金额影响</th></tr></thead><tbody>` +
      cuts.map((c) => `<tr><td class="text">${esc(c.cut)}</td>` +
        `<td>${num(c.exp_coef, 2)}</td>` +
        `<td>${pct(c.theory_rate, 2)}</td><td>${pct(c.actual_rate, 2)}</td>` +
        `<td class="${(c.rate_gap_pp || 0) < 0 ? "yv-neg" : ""}">${num(c.rate_gap_pp, 2)}pp</td>` +
        `<td>${money(c.unit_cost)}</td>` +
        `<td>${num(c.theory_kg, 2)}</td><td>${num(c.actual_kg, 2)}</td>` +
        `<td class="${c.var_kg < 0 ? "yv-neg" : ""}">${num(c.var_kg, 2)}</td><td>${pct(c.var_rate)}</td>` +
        `<td>${money(c.theory_cost)}</td><td>${money(c.actual_cost)}</td>` +
        `<td class="text">${yvTag(c.level, c.level_label)}</td><td>${money(c.amount_impact)}</td></tr>`).join("") +
      `</tbody></table>` +
      `<p class="muted" style="margin-top:8px"><b>口径</b>：标准出肉率 = 部位标准出成 ÷ 标准胴体重；理论kg = 本批胴体 × 标准出肉率；实际出肉率 = 本批该部位实际出成 ÷ 本批胴体；偏差（pp）= 实际出肉率 − 标准出肉率。</p>` +
      `<p class="muted" style="margin-top:4px"><b>成本口径（${esc((std && std.cost_method_label) || "系数法")}）</b>：可分摊成本 = 整牛采购成本 + 加工费 − 边角料冲减；部位单位成本 = 可分摊成本 ÷ Σ(部位标准出成 cow_kg × 经验系数 exp_coef) × exp_coef（系数法）；理论成本 = 理论kg × 单位成本；实际成本 = 实际kg × 单位成本；金额影响 = (实际kg − 理论kg) × 单位成本。</p>` +
      `<p class="muted" style="margin-top:10px">边角料/制丸（不参与等级）：标准 ${num(bp.std_kg, 2)} kg · 实际 ${num(bp.actual_kg, 2)} kg · 差异 ${num(bp.var_kg, 2)} kg</p>`;
    $("yv-drawer-foot").innerHTML = `<button type="button" class="btn btn--ghost" id="btn-yv-cancel">关闭</button>`;
    $("btn-yv-cancel").addEventListener("click", closeYieldDrawer);
    setStatus("yv-status", "", "");
    $("yv-drawer-mask").hidden = false;
    $("yv-drawer").hidden = false;
  } catch (err) { setStatus("yv-status", String(err.message || err), "err"); }
}

async function openAnimalDrawer(status) {
  const tok = ++yvDrawerToken;
  const d = await callTool("animal_list", { status: status || "" });
  if (tok !== yvDrawerToken) return;
  const rs = d.rows || [];
  const sts = d.statuses || [];
  const c = d.counts || {};
  $("yv-drawer-title").textContent = `牛只台账（逐头）· ${d.total} 头`;
  $("yv-drawer-sub").textContent = `在途 ${c.TRANSIT || 0} · 待宰 ${c.WAITING || 0} · 在屠 ${c.SLAUGHTER || 0} · 已分割 ${c.CUT || 0} · 已入库 ${c.STOCK || 0}（占位编号 PO 号-序号，耳标另记）`;
  const chips = [`<button type="button" class="chip chip--btn ${!status ? "is-on" : ""}" data-an-st="">全部 ${num(sts.reduce((a, x) => a + (x.count || 0), 0), 0)}</button>`]
    .concat(sts.map((s) => `<button type="button" class="chip chip--btn ${status === s.key ? "is-on" : ""}" data-an-st="${esc(s.key)}">${esc(s.label)} ${num(s.count, 0)}</button>`)).join("");
  $("yv-drawer-body").innerHTML =
    `<div class="an-chips">${chips}</div>` +
    (rs.length ? `<table class="pe-table"><thead><tr>
      <th class="text">编号 / 耳标</th><th class="text">来源 PO</th><th class="text">状态</th><th>活重 kg</th><th class="text">送宰单</th><th class="text">分割批次</th><th>胴体 kg</th><th>单头成本</th>
    </tr></thead><tbody>${rs.map((r) => `<tr>
      <td class="text"><b>${esc(r.ear_tag || r.animal_no)}</b>${r.ear_tag ? `<div class="muted">${esc(r.animal_no)}</div>` : ""}</td>
      <td class="text"><button type="button" class="link-btn" data-an-po="${esc(r.po_no)}">${esc(r.po_no)}</button><div class="muted">${esc(r.supplier || "")}</div></td>
      <td class="text"><span class="an-st an-st--${esc(r.status)}">${esc(r.status_label || r.status)}</span></td>
      <td>${num(r.live_weight_kg, 1)}</td>
      <td class="text">${esc(r.slaughter_no || "—")}</td>
      <td class="text">${esc(r.batch_no || "—")}</td>
      <td>${num(r.carcass_kg, 1)}</td>
      <td>${money(r.cost_est)}</td>
    </tr>`).join("")}</tbody></table>`
    : '<p class="muted">该状态下暂无牛只</p>') +
    '<p class="muted" style="margin-top:8px">口径：PO 下头数自动生成占位编号（PO-261214-01-01…）；验收可逐头登记耳标+活重（不填的平均分）；分割按批挂牛只（默认一批一头），出肉差异的「牛只数」由逐头台账驱动。单头成本 = 活重×单价（或按头单价）+ 胴体重×约定加工费率。</p>';
  $("yv-drawer-foot").innerHTML = `<button type="button" class="btn btn--ghost" id="btn-yv-cancel">关闭</button>`;
  $("btn-yv-cancel").addEventListener("click", closeYieldDrawer);
  $("yv-drawer-body").querySelectorAll("[data-an-st]").forEach((el) => {
    el.addEventListener("click", () => openAnimalDrawer(el.getAttribute("data-an-st")));
  });
  $("yv-drawer-body").querySelectorAll("[data-an-po]").forEach((el) => {
    el.addEventListener("click", () => { const p = el.getAttribute("data-an-po"); closeYieldDrawer(); openPoDrawer(p); });
  });
  $("yv-drawer-mask").hidden = false;
  $("yv-drawer").hidden = false;
}

async function openYieldThresholdDrawer() {
  const gp = await callTool("get_params", {});
  const pm = {};
  (gp.params || []).forEach((x) => { pm[x.key] = x.value; });
  $("yv-drawer-title").textContent = "出肉差异阈值";
  $("yv-drawer-sub").textContent = "|差异率| ≤ 绿灯上限 正常；≤ 黄灯上限 关注；≤ 红灯下限 预警；否则 异常；差异 < 最小计量 kg 视为正常";
  $("yv-drawer-body").innerHTML = `
    <div class="pe-line">
      <label class="pe-f"><span>绿灯上限（差异率）</span><input id="yv-th-green" class="input input--num" type="number" step="0.001" value="${esc(pm.yield_var_green ?? 0.015)}" /></label>
      <label class="pe-f"><span>黄灯上限（差异率）</span><input id="yv-th-yellow" class="input input--num" type="number" step="0.001" value="${esc(pm.yield_var_yellow ?? 0.03)}" /></label>
    </div>
    <div class="pe-line">
      <label class="pe-f"><span>红灯下限（差异率）</span><input id="yv-th-red" class="input input--num" type="number" step="0.001" value="${esc(pm.yield_var_red ?? 0.05)}" /></label>
      <label class="pe-f"><span>最小计量 kg</span><input id="yv-th-min" class="input input--num" type="number" step="0.1" value="${esc(pm.yield_var_min_kg ?? 0.5)}" /></label>
    </div>
    <div class="pe-line">
      <label class="pe-f"><span>部位成本分摊方法（cost_alloc_method）</span>
        <select id="yv-cost-method" class="input">
          <option value="1"${Number(pm.cost_alloc_method || 1) === 1 ? " selected" : ""}>1 · 系数法（部位经验系数 exp_coef）</option>
          <option value="2"${Number(pm.cost_alloc_method || 1) === 2 ? " selected" : ""}>2 · 售价法（按部位售价 price_menu）</option>
          <option value="3"${Number(pm.cost_alloc_method || 1) === 3 ? " selected" : ""}>3 · 均摊法（按出成 kg 平均）</option>
        </select>
      </label>
    </div>
    <p class="muted">系数法：部位单位成本 =（整牛采购成本 + 加工费 − 边角料冲减）÷ Σ(部位标准出成 cow_kg × exp_coef) × exp_coef。exp_coef 在「标准成本 → 部位参数」按部位维护。</p>`;
  $("yv-drawer-foot").innerHTML = `<button type="button" class="btn btn--ghost" id="btn-yv-cancel">取消</button><button type="button" class="btn btn--primary" id="btn-yv-save">保存</button>`;
  $("btn-yv-cancel").addEventListener("click", closeYieldDrawer);
  $("btn-yv-save").addEventListener("click", saveYieldThresholds);
  setStatus("yv-status", "", "");
  $("yv-drawer-mask").hidden = false;
  $("yv-drawer").hidden = false;
}

async function saveYieldThresholds() {
  try {
    setStatus("yv-status", "保存中…", "");
    await callTool("set_param", { key: "yield_var_green", value: $("yv-th-green").value });
    await callTool("set_param", { key: "yield_var_yellow", value: $("yv-th-yellow").value });
    await callTool("set_param", { key: "yield_var_red", value: $("yv-th-red").value });
    await callTool("set_param", { key: "yield_var_min_kg", value: $("yv-th-min").value });
    if ($("yv-cost-method")) await callTool("set_param", { key: "cost_alloc_method", value: $("yv-cost-method").value });
    closeYieldDrawer();
    await loadCockpit();
  } catch (err) { setStatus("yv-status", String(err.message || err), "err"); }
}

/* ================= 采购订单（列表优先 + 抽屉） ================= */
let poReady = false;
let poCurrent = null;
let poSuppliers = [];

function stageDots(stage) {
  const keys = ["ordered", "received", "at_slaughter", "cut_done", "in_stock", "settled"];
  const labels = ["下单", "验收", "在屠", "分割", "入库", "结算"];
  const rank = Number(stage && stage.rank) || 0;
  return `<span class="stage-dots" title="${labels.join("·")}">${keys.map((_, i) => {
    const cls = i < rank ? "is-done" : i === rank ? "is-cur" : "";
    return `<i class="${cls}"></i>`;
  }).join("")}</span>`;
}

let poFormType = "LIVE";

function poItemRowHtml(it) {
  const it2 = it || {};
  const amt = (Number(it2.qty) || 0) * (Number(it2.unit_price) || 0);
  return `<tr data-pi-row>
    <td><input class="input pi-item" value="${esc(it2.item || "")}" placeholder="物料名称，如 沙茶酱" /></td>
    <td><input class="input pi-spec" value="${esc(it2.spec || "")}" placeholder="规格" /></td>
    <td><input class="input pi-unit" value="${esc(it2.unit || "kg")}" /></td>
    <td><input class="input input--num pi-qty" type="number" min="0" step="0.001" value="${esc(it2.qty ?? "")}" /></td>
    <td><input class="input input--num pi-price" type="number" min="0" step="0.01" value="${esc(it2.unit_price ?? "")}" /></td>
    <td class="text pi-amt">${amt > 0 ? money(amt) : "—"}</td>
    <td><button type="button" class="btn btn--sm btn--ghost pi-del" title="删除该行">删</button></td>
  </tr>`;
}

function poItemsHtml(items) {
  const rows = (items && items.length ? items : [{ item: "", spec: "", unit: "kg", qty: "", unit_price: "" }]);
  return `<table class="pe-table po-items"><thead><tr>
      <th class="text">物料</th><th class="text">规格</th><th class="text">单位</th><th>数量</th><th>单价</th><th>金额</th><th></th>
    </tr></thead><tbody>${rows.map(poItemRowHtml).join("")}</tbody></table>`;
}

function poItemsCollect() {
  const rows = [...$("po-drawer-body").querySelectorAll("[data-pi-row]")];
  return rows.map((tr) => ({
    item: tr.querySelector(".pi-item").value.trim(),
    spec: tr.querySelector(".pi-spec").value.trim(),
    unit: tr.querySelector(".pi-unit").value.trim() || "kg",
    qty: tr.querySelector(".pi-qty").value,
    unit_price: tr.querySelector(".pi-price").value,
  })).filter((r) => r.item || Number(r.qty) || Number(r.unit_price));
}

function poFormHtml(po, ptypeArg, items) {
  const p = po || {};
  const ptype = ptypeArg || p.po_type || poFormType || "LIVE";
  poFormType = ptype;
  const isMat = ptype === "MATERIAL";
  const supOpts = poSuppliers.filter((x) => x.status !== "淘汰" && x.status !== "暂停" &&
    (isMat ? !LIVE_SUPPLIER_TYPES.includes(x.supplier_type) : LIVE_SUPPLIER_TYPES.includes(x.supplier_type)));
  const houseOpts = poSuppliers.filter((x) => x.supplier_type === "屠宰分割" && x.status !== "淘汰" && x.status !== "暂停");
  const typeSel = p.po_no
    ? `<div class="pe-line"><span class="chip">订单类型<b>${isMat ? "物料采购" : "活牛采购"}</b></span></div>`
    : `<div class="pe-line">
        <label class="pe-f"><span>订单类型</span><select id="po-type" class="input">
          <option value="LIVE"${isMat ? "" : " selected"}>活牛采购（验收→送宰→分割→入库→结算）</option>
          <option value="MATERIAL"${isMat ? " selected" : ""}>物料采购（配菜 / 酱料 / 包材…）</option>
        </select></label>
      </div>`;
  const head = `
    <div class="pe-line">
      <label class="pe-f"><span>日期</span><input id="po-date" class="input" type="date" value="${esc(p.date || gDefaultDate())}" /></label>
      <label class="pe-f"><span>供应商${isMat ? "（非活牛类）" : ""}</span><select id="po-supplier" class="input">${supOpts.map((x) => `<option value="${esc(x.code)}" ${x.code === p.supplier_code ? "selected" : ""}>${esc(x.name)} · ${esc(x.supplier_type)}</option>`).join("")}</select></label>
      ${isMat ? "" : `<label class="pe-f"><span>头数</span><input id="po-heads" class="input input--num" type="number" min="1" step="1" value="${esc(p.head_count || "")}" /></label>`}
    </div>`;
  if (isMat) {
    return `${typeSel}${head}
      <div class="po-items-head"><span class="muted">物料明细（金额 = Σ 数量 × 单价）</span><button type="button" class="btn btn--sm" id="btn-po-item-add">＋ 加一行</button></div>
      <div id="po-items-box">${poItemsHtml(items)}</div>
      <div class="pe-line">
        <label class="pe-f"><span>账期（天）</span><input id="po-credit" class="input input--num" type="number" min="0" step="1" value="${esc(p.credit_days ?? 7)}" /></label>
        <label class="pe-f"><span>定金比例</span><input id="po-deposit" class="input input--num" type="number" min="0" max="1" step="0.05" value="${esc(p.deposit_ratio ?? 0.3)}" /></label>
      </div>
      <label class="pe-f pe-note"><span>备注</span><input id="po-note" class="input" value="${esc(p.note || "")}" /></label>
      <div class="pe-total-box"><span class="muted" id="po-amount-hint">订单金额 = Σ 明细金额</span><b id="po-amount">—</b></div>`;
  }
  return `${typeSel}
    ${head}
    <div class="pe-line">
      <label class="pe-f"><span>预估活重 kg</span><input id="po-est" class="input input--num" type="number" min="0" step="0.1" value="${esc(p.est_weight_kg || "")}" /></label>
      <label class="pe-f"><span>计价方式</span><select id="po-mode" class="input"><option value="per_kg_live" ${p.pricing_mode !== "per_head" ? "selected" : ""}>按活重</option><option value="per_head" ${p.pricing_mode === "per_head" ? "selected" : ""}>按头</option></select></label>
      <label class="pe-f"><span>单价</span><input id="po-price" class="input input--num" type="number" min="0" step="0.1" value="${esc(p.price || "")}" /></label>
    </div>
    <div class="pe-line">
      <label class="pe-f"><span>约定屠宰场</span><select id="po-house" class="input"><option value="">未指定</option>${houseOpts.map((x) => `<option value="${esc(x.code)}" ${x.code === p.slaughter_house_code ? "selected" : ""}>${esc(x.name)}</option>`).join("")}</select></label>
      <label class="pe-f"><span>约定加工费 元/kg</span><input id="po-rate" class="input input--num" type="number" min="0" step="0.1" value="${esc(p.agreed_proc_rate ?? 2.5)}" /></label>
      <label class="pe-f"><span>定金比例</span><input id="po-deposit" class="input input--num" type="number" min="0" max="1" step="0.05" value="${esc(p.deposit_ratio ?? 0.3)}" /></label>
    </div>
    <div class="pe-line">
      <label class="pe-f"><span>账期（天）</span><input id="po-credit" class="input input--num" type="number" min="0" step="1" value="${esc(p.credit_days ?? 7)}" /></label>
      <label class="pe-f"><span>运费承担</span><select id="po-freight" class="input"><option ${p.freight_bearer === "供方" ? "" : "selected"}>我方</option><option ${p.freight_bearer === "供方" ? "selected" : ""}>供方</option><option ${p.freight_bearer === "各半" ? "selected" : ""}>各半</option></select></label>
    </div>
    <label class="pe-f pe-note"><span>备注</span><input id="po-note" class="input" value="${esc(p.note || "")}" /></label>
    <div class="pe-total-box"><span class="muted" id="po-amount-hint">订单金额</span><b id="po-amount">—</b></div>`;
}

function poRecalcAmount() {
  if (poFormType === "MATERIAL") {
    let amt = 0;
    $("po-drawer-body").querySelectorAll("[data-pi-row]").forEach((tr) => {
      const q = Number(tr.querySelector(".pi-qty").value || 0);
      const u = Number(tr.querySelector(".pi-price").value || 0);
      const a = q * u;
      amt += a;
      const c = tr.querySelector(".pi-amt");
      if (c) c.textContent = a > 0 ? money(a) : "—";
    });
    if ($("po-amount")) $("po-amount").textContent = amt > 0 ? money(amt) : "—";
    if ($("po-amount-hint")) $("po-amount-hint").textContent = "订单金额 = Σ 明细金额";
    return amt;
  }
  const heads = Number(($("po-heads") && $("po-heads").value) || 0);
  const est = Number(($("po-est") && $("po-est").value) || 0);
  const price = Number(($("po-price") && $("po-price").value) || 0);
  const mode = ($("po-mode") && $("po-mode").value) || "per_kg_live";
  const amt = mode === "per_head" ? heads * price : est * price;
  if ($("po-amount")) $("po-amount").textContent = amt > 0 ? money(amt) : "—";
  if ($("po-amount-hint")) $("po-amount-hint").textContent = mode === "per_head" ? "订单金额 = 头数 × 单价" : "订单金额 = 预估活重 × 单价";
  return amt;
}

function bindPoForm() {
  ["po-heads", "po-est", "po-price", "po-mode"].forEach((id) => {
    const el = $(id);
    if (el) el.addEventListener("input", poRecalcAmount);
    if (el) el.addEventListener("change", poRecalcAmount);
  });
  const typeSel = $("po-type");
  if (typeSel) {
    typeSel.addEventListener("change", () => {
      poFormType = typeSel.value;
      const footnote = $("po-drawer-foot").innerHTML;
      $("po-drawer-body").innerHTML = poFormHtml(null, poFormType);
      $("po-drawer-sub").textContent = poFormType === "MATERIAL"
        ? "物料采购：配菜 / 酱料 / 包材 / 酒水等，按明细行计价，不进入活牛验收送宰链路"
        : "活牛采购：供应商限活牛养殖 / 活牛批发 / 牛肉批发，走验收→送宰→分割→入库→结算";
      $("po-drawer-foot").innerHTML = footnote;
      rebindPoFoot();
      bindPoForm();
    });
  }
  ["po-items-box", "po-drawer-body"].forEach(() => {
    const box = $("po-items-box");
    if (!box) return;
    box.querySelectorAll("[data-pi-row] input").forEach((el) => el.addEventListener("input", poRecalcAmount));
    box.querySelectorAll(".pi-del").forEach((b) => b.addEventListener("click", () => {
      const rows = box.querySelectorAll("[data-pi-row]");
      if (rows.length <= 1) return;
      b.closest("[data-pi-row]").remove();
      poRecalcAmount();
    }));
  });
  const add = $("btn-po-item-add");
  if (add) add.addEventListener("click", () => {
    $("po-items-box").querySelector("tbody").insertAdjacentHTML("beforeend",
      poItemRowHtml({ item: "", spec: "", unit: "kg", qty: "", unit_price: "" }));
    const last = $("po-items-box").querySelector("[data-pi-row]:last-child");
    last.querySelectorAll("input").forEach((el) => el.addEventListener("input", poRecalcAmount));
    last.querySelector(".pi-del").addEventListener("click", () => { last.remove(); poRecalcAmount(); });
  });
  poRecalcAmount();
}

function rebindPoFoot() {
  const cancel = $("btn-po-cancel"); if (cancel) cancel.addEventListener("click", closePoDrawer);
  const save = $("btn-po-save"); if (save) save.addEventListener("click", savePoForm);
  const del = $("btn-po-del"); if (del) del.addEventListener("click", deleteCurrentPo);
}

function closePoDrawer() {
  $("po-drawer").hidden = true;
  $("po-drawer-mask").hidden = true;
  poCurrent = null;
  setStatus("po-status", "", "");
}

async function ensurePoSuppliers() {
  if (poSuppliers.length) return;
  const d = await callTool("list_suppliers", {});
  poSuppliers = d.suppliers || [];
}

async function openPoDrawer(poNo) {
  await ensurePoSuppliers();
  $("po-drawer-mask").hidden = false;
  $("po-drawer").hidden = false;
  setStatus("po-status", "", "");
  if (!poNo) {
    poCurrent = null;
    poFormType = "LIVE";
    $("po-drawer-title").textContent = "新建采购订单";
    $("po-drawer-sub").textContent = "活牛采购：供应商限活牛养殖 / 活牛批发 / 牛肉批发；配菜/酱料/包材请切「物料采购」";
    $("po-drawer-body").innerHTML = poFormHtml(null, "LIVE");
    $("po-drawer-foot").innerHTML = `<button type="button" class="btn btn--ghost" id="btn-po-cancel">取消</button><button type="button" class="btn btn--primary" id="btn-po-save">保存</button>`;
    rebindPoFoot();
    bindPoForm();
    return;
  }
  const d = await callTool("po_get", { po_no: poNo });
  poCurrent = d;
  const po = d.po || {};
  poFormType = po.po_type || "LIVE";
  const isMat = poFormType === "MATERIAL";
  $("po-drawer-title").textContent = `采购订单 · ${po.po_no}`;
  $("po-drawer-sub").textContent = `${po.po_type_label || "活牛"} · ${po.supplier || ""} · ${po.date || ""} · ${po.status_text || po.status_label || ""}`;
  const recs = d.receives || [];
  const sls = d.slaughter_orders || [];
  const pays = d.payments || [];
  const bats = d.batches || [];
  const items = d.items || [];
  const houses = d.houses || [];
  const pay = d.payable || {};
  const payBlock = `
    <div class="po-mini">
      <h4>付款记录</h4>
      ${pays.length ? pays.map((p) => `<p class="muted">${esc(p.pay_no)} · ${esc(PAY_KIND_LABEL[p.kind] || p.kind)} · ${money(p.amount)} · ${esc(p.status)}</p>`).join("") : '<p class="muted">尚无付款</p>'}
      <button type="button" class="btn btn--sm" id="btn-po-pay">登记付款</button>
      <div id="po-pay-form" hidden>
        <div class="pe-line">
          <label class="pe-f"><span>类型</span><select id="po-pay-kind" class="input"><option value="DEPOSIT">定金</option><option value="BALANCE">尾款</option><option value="OTHER">其他</option><option value="PROC">加工费</option><option value="FREIGHT">运费</option></select></label>
          <label class="pe-f"><span>金额</span><input id="po-pay-amt" class="input input--num" type="number" min="0" step="0.01" /></label>
          <label class="pe-f"><span>方式</span><input id="po-pay-method" class="input" value="银行转账" /></label>
          <label class="pe-f"><span>流水号</span><input id="po-pay-bank" class="input" /></label>
        </div>
        <button type="button" class="btn btn--primary btn--sm" id="btn-po-pay-save">保存付款</button>
      </div>
    </div>`;
  if (isMat) {
    $("po-drawer-body").innerHTML = `
      <div class="strip">
        <span class="chip">类型<b>物料采购</b></span>
        <span class="chip">金额<b>${money(po.amount)}</b></span>
        <span class="chip">已付<b>${money(pay.paid)}</b></span>
        <span class="chip">未付<b>${money(pay.balance ?? pay.total_balance)}</b></span>
        <span class="chip">明细<b>${items.length} 行</b></span>
      </div>
      ${poFormHtml(po, "MATERIAL", items)}
      <div class="po-mini">
        <h4>物料明细</h4>
        ${items.length ? `<table class="pe-table"><thead><tr><th class="text">物料</th><th class="text">规格</th><th class="text">单位</th><th>数量</th><th>单价</th><th>金额</th></tr></thead><tbody>${items.map((it) => `<tr><td class="text">${esc(it.item)}</td><td class="text">${esc(it.spec || "—")}</td><td class="text">${esc(it.unit)}</td><td>${num(it.qty, 2)}</td><td>${money(it.unit_price)}</td><td>${money(it.amount)}</td></tr>`).join("")}</tbody></table>`
        : '<p class="muted">无明细</p>'}
        <p class="muted">物料采购订单只走「已下单 → 已结算（付清）」，不进入活牛验收 / 送宰 / 分割 / 入库 链路。</p>
      </div>
      ${payBlock}`;
    $("po-drawer-foot").innerHTML = `<button type="button" class="btn btn--ghost" id="btn-po-del">删除</button><button type="button" class="btn btn--ghost" id="btn-po-cancel">取消</button><button type="button" class="btn btn--primary" id="btn-po-save">保存订单</button>`;
    rebindPoFoot();
    $("btn-po-pay").addEventListener("click", () => { $("po-pay-form").hidden = false; });
    $("btn-po-pay-save").addEventListener("click", savePoPayment);
    bindPoForm();
    return;
  }
  const prog = po.progress || {};
  const pStages = prog.stages || [];
  const tl = [
    { ok: true, t: `下单 ${po.date || ""} · ${po.head_count || 0} 头` },
    { ok: recs.length > 0, t: recs.length ? `验收 ${recs.map((r) => `${r.recv_no} ${r.head_count}头/${num(r.live_weight_kg, 1)}kg`).join("；")}` : "验收（未做）" },
    { ok: sls.length > 0, t: sls.length ? `送宰 ${sls.map((s) => `${s.slaughter_no} ${s.head_count}头 → ${esc((houses.find((h) => h.code === s.slaughter_house_code) || {}).name || s.slaughter_house_code || "")}`).join("；")}` : "送宰（未做）" },
    { ok: bats.length > 0, t: bats.length ? `屠宰批次 ${bats.map((b) => b.batch_no).join("、")}` : "屠宰批次（未做）" },
    { ok: pays.length > 0, t: pays.length ? `付款 ${pays.map((p) => `${PAY_KIND_LABEL[p.kind] || p.kind} ${money(p.amount)}`).join("；")}` : "付款（未做）" },
  ];
  $("po-drawer-body").innerHTML = `
    <ol class="timeline">${tl.map((x, i) => `<li class="${x.ok ? "is-done" : ""} ${i === tl.findIndex((y) => !y.ok) ? "is-cur" : ""}">${esc(x.t)}</li>`).join("")}</ol>
    <div class="strip">
      <span class="chip">状态<b class="${prog.is_partial ? "po-partial" : ""}">${esc(po.status_text || po.status_label || "")}</b></span>
      <span class="chip">金额<b>${money(po.amount)}</b></span>
      <span class="chip">已付<b>${money(pay.paid)}</b></span>
      <span class="chip">未付<b>${money(pay.balance ?? pay.total_balance)}</b></span>
      <span class="chip">活重<b>${num(po.live_weight_kg, 1)} kg</b></span>
      <span class="chip">屠宰场<b>${houses.length} 家</b></span>
    </div>
    <div class="po-stages">${pStages.map((s) => `<span class="po-stage ${s.done ? "is-done" : s.partial ? "is-partial" : s.started ? "is-started" : ""}" title="${esc(s.label)}">${esc(s.label)}<b>${num(s.heads, 0)}${s.ordered ? "/" + num(s.ordered, 0) : ""}</b></span>`).join("<span class='po-stage__arrow'>→</span>")}</div>
    ${houses.length > 1 ? `<p class="muted" style="margin:2px 0 8px">分送屠宰场：${houses.map((h) => `${esc(h.name)} ${h.heads} 头（${h.orders} 单）`).join("；")}</p>` : ""}
    ${poFormHtml(po, "LIVE")}
    ${(() => {
      const ans = d.animals || [];
      if (!ans.length) return "";
      return `<div class="po-mini"><h4>牛只台账（${ans.length} 头，逐头）</h4>
        <table class="pe-table"><thead><tr><th class="text">编号 / 耳标</th><th class="text">状态</th><th>活重 kg</th><th class="text">验收单</th><th class="text">送宰单</th><th class="text">批次</th><th>胴体 kg</th></tr></thead><tbody>
        ${ans.map((a) => `<tr><td class="text"><b>${esc(a.ear_tag || a.animal_no)}</b>${a.ear_tag ? `<div class="muted">${esc(a.animal_no)}</div>` : ""}</td><td class="text"><span class="an-st an-st--${esc(a.status)}">${esc(a.status_label || a.status)}</span></td><td>${num(a.live_weight_kg, 1)}</td><td class="text">${esc(a.recv_no || "—")}</td><td class="text">${esc(a.slaughter_no || "—")}</td><td class="text">${esc(a.batch_no || "—")}</td><td>${num(a.carcass_kg, 1)}</td></tr>`).join("")}
        </tbody></table>
        <p class="muted">耳标可在验收时逐头登记；不填则用占位编号（PO 号-序号），活重按头数平均分。分割录入时按批挂牛只（默认一批 1 头），出肉差异的「牛只数」由这里驱动。</p>
      </div>`;
    })()}
    <div class="po-mini" id="po-recv-box">
      <h4>验收记录</h4>
      ${recs.length ? recs.map((r) => `<p class="muted">${esc(r.recv_no)} · ${esc(r.date)} · ${r.head_count} 头 · ${num(r.live_weight_kg, 1)} kg · ${money(r.amount)} · 差异 ${pct(r.weight_diff_rate)}</p>`).join("") : '<p class="muted">尚无验收单</p>'}
      <button type="button" class="btn btn--sm" id="btn-po-recv">录入验收</button>
      <div id="po-recv-form" hidden>
        <div class="pe-line">
          <label class="pe-f"><span>日期</span><input id="recv-date" class="input" type="date" value="${esc(gDefaultDate())}" /></label>
          <label class="pe-f"><span>头数</span><input id="recv-heads" class="input input--num" type="number" min="1" /></label>
          <label class="pe-f"><span>活重 kg</span><input id="recv-kg" class="input input--num" type="number" min="0" step="0.1" /></label>
          <label class="pe-f"><span>检疫证号</span><input id="recv-jy" class="input" /></label>
        </div>
        <label class="pe-f" style="display:block;margin:6px 0 2px"><span>逐头登记（可选）— 每行「耳标号 活重kg」；不填则自动占位编号 + 活重平均分</span>
          <textarea id="recv-animals" class="input" rows="3" placeholder="浙A001 505&#10;浙A002 506"></textarea></label>
        <button type="button" class="btn btn--primary btn--sm" id="btn-recv-save">保存验收</button>
      </div>
    </div>
    <div class="po-mini">
      <h4>送宰记录</h4>
      ${sls.length ? sls.map((s) => `<p class="muted">${esc(s.slaughter_no)} · ${esc(s.date)} · ${s.head_count} 头 · 运费 ${money(s.freight)}</p>`).join("") : '<p class="muted">尚无送宰单</p>'}
      <button type="button" class="btn btn--sm" id="btn-po-sl">登记送宰</button>
      <div id="po-sl-form" hidden>
        <div class="pe-line">
          <label class="pe-f"><span>日期</span><input id="sl-date" class="input" type="date" value="${esc(gDefaultDate())}" /></label>
          <label class="pe-f"><span>头数</span><input id="sl-heads" class="input input--num" type="number" min="1" /></label>
          <label class="pe-f"><span>屠宰场</span><select id="sl-house" class="input">${poSuppliers.filter((x) => x.supplier_type === "屠宰分割").map((x) => `<option value="${esc(x.code)}" ${x.code === (po.slaughter_house_code || "S001") ? "selected" : ""}>${esc(x.name)}</option>`).join("")}</select></label>
          <label class="pe-f"><span>承运</span><input id="sl-carrier" class="input" /></label>
          <label class="pe-f"><span>运费</span><input id="sl-freight" class="input input--num" type="number" min="0" step="1" value="0" /></label>
        </div>
        <button type="button" class="btn btn--primary btn--sm" id="btn-sl-save">保存送宰</button>
      </div>
    </div>
    <div class="po-mini">
      <h4>付款记录</h4>
      ${pays.length ? pays.map((p) => `<p class="muted">${esc(p.pay_no)} · ${esc(PAY_KIND_LABEL[p.kind] || p.kind)} · ${money(p.amount)} · ${esc(p.status)}</p>`).join("") : '<p class="muted">尚无付款</p>'}
      <button type="button" class="btn btn--sm" id="btn-po-pay">登记付款</button>
      <div id="po-pay-form" hidden>
        <div class="pe-line">
          <label class="pe-f"><span>类型</span><select id="po-pay-kind" class="input"><option value="DEPOSIT">定金</option><option value="BALANCE">尾款</option><option value="PROC">加工费</option><option value="FREIGHT">运费</option><option value="OTHER">其他</option></select></label>
          <label class="pe-f"><span>金额</span><input id="po-pay-amt" class="input input--num" type="number" min="0" step="0.01" /></label>
          <label class="pe-f"><span>方式</span><input id="po-pay-method" class="input" value="银行转账" /></label>
          <label class="pe-f"><span>流水号</span><input id="po-pay-bank" class="input" /></label>
        </div>
        <button type="button" class="btn btn--primary btn--sm" id="btn-po-pay-save">保存付款</button>
      </div>
    </div>`;
  $("po-drawer-foot").innerHTML = `<button type="button" class="btn btn--ghost" id="btn-po-del">删除</button><button type="button" class="btn btn--ghost" id="btn-po-cancel">取消</button><button type="button" class="btn btn--primary" id="btn-po-save">保存订单</button>`;
  rebindPoFoot();
  $("btn-po-recv").addEventListener("click", () => { $("po-recv-form").hidden = false; });
  $("btn-po-sl").addEventListener("click", () => { $("po-sl-form").hidden = false; });
  $("btn-po-pay").addEventListener("click", () => { $("po-pay-form").hidden = false; });
  $("btn-recv-save").addEventListener("click", savePoReceive);
  $("btn-sl-save").addEventListener("click", savePoSlaughter);
  $("btn-po-pay-save").addEventListener("click", savePoPayment);
  bindPoForm();
}

async function savePoForm() {
  const payload = {
    po_no: poCurrent && poCurrent.po ? poCurrent.po.po_no : "",
    po_type: poFormType,
    date: $("po-date").value,
    supplier_code: $("po-supplier").value,
    deposit_ratio: $("po-deposit") ? $("po-deposit").value : 0.3,
    credit_days: $("po-credit") ? $("po-credit").value : 7,
    note: $("po-note").value.trim(),
  };
  if (poFormType === "MATERIAL") {
    const items = poItemsCollect();
    if (!items.length) { setStatus("po-status", "请至少填 1 行物料明细", "err"); return; }
    payload.items = JSON.stringify(items);
  } else {
    Object.assign(payload, {
      head_count: $("po-heads").value,
      est_weight_kg: $("po-est").value,
      pricing_mode: $("po-mode").value,
      price: $("po-price").value,
      slaughter_house_code: $("po-house").value,
      agreed_proc_rate: $("po-rate").value,
      freight_bearer: $("po-freight").value,
    });
  }
  try {
    setStatus("po-status", "保存中…", "");
    await callTool("po_upsert", payload);
    closePoDrawer();
    await loadPoList();
    setStatus("po-summary-status", "已保存采购订单", "ok");
  } catch (err) { setStatus("po-status", String(err.message || err), "err"); }
}

async function deleteCurrentPo() {
  if (!poCurrent || !poCurrent.po) return;
  try {
    await callTool("po_delete", { po_no: poCurrent.po.po_no });
    closePoDrawer();
    await loadPoList();
    setStatus("po-summary-status", "已删除采购订单", "ok");
  } catch (err) { setStatus("po-status", String(err.message || err), "err"); }
}

async function savePoReceive() {
  if (!poCurrent || !poCurrent.po) return;
  try {
    const payload = {
      po_no: poCurrent.po.po_no,
      date: $("recv-date").value,
      head_count: $("recv-heads").value,
      live_weight_kg: $("recv-kg").value,
      quarantine_no: $("recv-jy").value.trim(),
    };
    const anTxt = ($("recv-animals") && $("recv-animals").value || "").trim();
    if (anTxt) payload.animals = anTxt;
    await callTool("receive_upsert", payload);
    await loadPoList();
    await openPoDrawer(poCurrent.po.po_no);
    setStatus("po-status", "已录入验收", "ok");
  } catch (err) { setStatus("po-status", String(err.message || err), "err"); }
}

async function savePoSlaughter() {
  if (!poCurrent || !poCurrent.po) return;
  try {
    await callTool("slaughter_upsert", {
      po_no: poCurrent.po.po_no,
      date: $("sl-date").value,
      head_count: $("sl-heads").value,
      slaughter_house_code: $("sl-house").value,
      carrier: $("sl-carrier").value.trim(),
      freight: $("sl-freight").value,
    });
    await loadPoList();
    await openPoDrawer(poCurrent.po.po_no);
    setStatus("po-status", "已登记送宰", "ok");
  } catch (err) { setStatus("po-status", String(err.message || err), "err"); }
}

async function savePoPayment() {
  if (!poCurrent || !poCurrent.po) return;
  const kind = $("po-pay-kind").value;
  try {
    await callTool("payment_upsert", {
      date: gDefaultDate(),
      payee_type: kind === "PROC" ? "slaughter" : kind === "FREIGHT" ? "logistics" : "supplier",
      kind,
      doc_no: poCurrent.po.po_no,
      amount: $("po-pay-amt").value,
      method: $("po-pay-method").value.trim() || "银行转账",
      bank_ref: $("po-pay-bank").value.trim(),
    });
    await loadPoList();
    await openPoDrawer(poCurrent.po.po_no);
    setStatus("po-status", "已登记付款", "ok");
  } catch (err) { setStatus("po-status", String(err.message || err), "err"); }
}

async function loadPoList() {
  const rg = gRange();
  const d = await callTool("po_list", {
    date_from: rg.date_from,
    date_to: rg.date_to,
    status: $("po-filter-status").value || "",
    q: ($("po-filter-q").value || "").trim(),
  });
  const pos = d.pos || [];
  const sum = d.summary || {};
  $("po-summary-strip").innerHTML =
    `<span class="chip">期间（全局）<b>${esc(gLabel())}</b></span>` +
    `<span class="chip">PO 笔数<b>${sum.n ?? pos.length}</b></span>` +
    `<span class="chip">头数<b>${num(sum.heads, 0)}</b></span>` +
    `<span class="chip">金额<b>${money(sum.amount)}</b></span>` +
    `<span class="chip">已付<b>${money(sum.paid)}</b></span>` +
    `<span class="chip chip--warn">未付<b>${money(sum.unpaid)}</b></span>`;
  $("po-count").textContent = `共 ${pos.length} 条`;
  $("po-list").innerHTML = pos.length ? `<table class="pe-table"><thead><tr>
      <th class="text">PO 号</th><th class="text">类型</th><th class="text">日期</th><th class="text">供应商</th><th>头数</th><th>预估活重</th>
      <th>金额</th><th>已付</th><th>未付</th><th class="text">阶段</th><th class="text">状态</th>
    </tr></thead><tbody>${pos.map((p) => {
      const isMat = p.po_type === "MATERIAL";
      const houseTxt = (p.houses || []).length > 1 ? ` · 分送 ${p.houses.length} 家屠宰场` : "";
      const stCls = p.is_partial ? "po-partial" : "";
      const stTxt = p.status_text || p.status_label || PO_STATUS_LABEL[p.status] || p.status;
      return `<tr class="pe-row" data-po-open="${esc(p.po_no)}" title="点击查看${houseTxt}">
      <td class="text">${esc(p.po_no)}</td>
      <td class="text"><span class="po-type po-type--${isMat ? "mat" : "live"}">${esc(p.po_type_label || (isMat ? "物料" : "活牛"))}</span></td>
      <td class="text">${esc(p.date)}</td><td class="text">${esc(p.supplier)}</td>
      <td>${isMat ? "—" : num(p.head_count, 0)}</td><td>${isMat ? "—" : num(p.est_weight_kg, 1)}</td>
      <td>${money(p.amount)}</td><td>${money(p.paid_amount)}</td><td>${money(p.payable_balance)}</td>
      <td class="text">${isMat ? '<span class="muted">下单 → 结算</span>' : stageDots(p.stage)}${houseTxt ? `<span class="muted po-house-hint">${esc(houseTxt)}</span>` : ""}</td>
      <td class="text"><span class="${stCls}">${esc(stTxt)}</span></td>
    </tr>`;
    }).join("")}</tbody></table>`
    : '<p class="muted">该期间暂无采购订单，点「＋ 新建采购订单」开始录入</p>';
  $("po-list").querySelectorAll("[data-po-open]").forEach((tr) => {
    tr.addEventListener("click", () => openPoDrawer(tr.getAttribute("data-po-open")));
  });
}

async function loadPo() {
  if (!poReady) {
    $("btn-po-new").addEventListener("click", () => openPoDrawer(null));
    $("btn-po-close").addEventListener("click", closePoDrawer);
    $("po-drawer-mask").addEventListener("click", closePoDrawer);
    $("po-filter-status").addEventListener("change", () => loadPoList());
    $("po-filter-q").addEventListener("input", () => loadPoList());
    poReady = true;
  }
  await ensurePoSuppliers();
  await loadPoList();
}

/* ================= 付款台账 ================= */
let payReady = false;
let payPoOptions = [];

function closePayDrawer() {
  $("pay-drawer").hidden = true;
  $("pay-drawer-mask").hidden = true;
  setStatus("pay-status", "", "");
}

async function fillPayPoOptions() {
  const d = await callTool("po_list", {});
  payPoOptions = d.pos || [];
  const sel = $("pay-doc");
  const cur = sel.value;
  sel.innerHTML = payPoOptions.map((p) => `<option value="${esc(p.po_no)}">${esc(p.po_no)} · ${esc(p.supplier)} · 未付 ${money(p.payable_balance)}</option>`).join("");
  if (cur && payPoOptions.some((p) => p.po_no === cur)) sel.value = cur;
  updatePayBalanceHint();
}

function updatePayBalanceHint() {
  const po = payPoOptions.find((p) => p.po_no === $("pay-doc").value);
  $("pay-balance-hint").innerHTML = po
    ? `<span class="chip">应付余额<b>${money(po.payable_balance)}</b></span><span class="chip">已付<b>${money(po.paid_amount)}</b></span>`
    : "";
}

async function openPayDrawer() {
  await fillPayPoOptions();
  $("pay-date").value = gDefaultDate();
  $("pay-amount").value = "";
  $("pay-bank").value = "";
  $("pay-note").value = "";
  $("pay-method").value = "银行转账";
  setStatus("pay-status", "", "");
  $("pay-drawer-mask").hidden = false;
  $("pay-drawer").hidden = false;
}

async function savePayForm() {
  const payload = {
    date: $("pay-date").value,
    payee_type: $("pay-payee-type").value,
    kind: $("pay-kind").value,
    doc_no: $("pay-doc").value,
    amount: $("pay-amount").value,
    method: $("pay-method").value.trim() || "银行转账",
    bank_ref: $("pay-bank").value.trim(),
    operator: $("pay-operator").value.trim(),
    note: $("pay-note").value.trim(),
  };
  try {
    setStatus("pay-status", "保存中…", "");
    await callTool("payment_upsert", payload);
    closePayDrawer();
    await loadPayList();
    setStatus("pay-summary-status", "已登记付款", "ok");
  } catch (err) { setStatus("pay-status", String(err.message || err), "err"); }
}

async function loadPayList() {
  const rg = gRange();
  const q = ($("pay-filter-q").value || "").trim();
  const d = await callTool("payment_list", {
    date_from: rg.date_from,
    date_to: rg.date_to,
    kind: $("pay-filter-kind").value || "",
    status: $("pay-filter-status").value || "",
    payee_type: $("pay-filter-payee").value || "",
    doc_no: q,
  });
  let rows = d.rows || [];
  if (q) {
    const qq = q.toLowerCase();
    rows = rows.filter((r) => `${r.pay_no} ${r.doc_no} ${r.payee_name} ${r.bank_ref}`.toLowerCase().includes(qq));
  }
  const sum = d.summary || {};
  const by = sum.by_kind || {};
  $("pay-summary-strip").innerHTML =
    `<span class="chip">期间（全局）<b>${esc(gLabel())}</b></span>` +
    `<span class="chip">本期笔数<b>${sum.n ?? rows.length}</b></span>` +
    `<span class="chip">合计<b>${money(sum.total)}</b></span>` +
    `<span class="chip">定金<b>${money(by.DEPOSIT)}</b></span>` +
    `<span class="chip">尾款<b>${money(by.BALANCE)}</b></span>` +
    `<span class="chip">加工费<b>${money(by.PROC)}</b></span>` +
    `<span class="chip">运费<b>${money(by.FREIGHT)}</b></span>` +
    `<span class="chip">其他<b>${money(by.OTHER)}</b></span>`;
  $("pay-count").textContent = `共 ${rows.length} 条`;
  $("pay-list").innerHTML = rows.length ? `<table class="pe-table"><thead><tr>
      <th class="text">日期</th><th class="text">收款方</th><th class="text">类型</th><th class="text">关联单号</th>
      <th>金额</th><th class="text">方式</th><th class="text">流水号</th><th class="text">状态</th><th class="text">登记人</th>
    </tr></thead><tbody>${rows.map((r) => `<tr>
      <td class="text">${esc(r.date)}</td><td class="text">${esc(r.payee_name || r.payee_code)}</td>
      <td class="text">${esc(PAY_KIND_LABEL[r.kind] || r.kind)}</td><td class="text">${esc(r.doc_no)}</td>
      <td>${money(r.amount)}</td><td class="text">${esc(r.method)}</td><td class="text">${esc(r.bank_ref)}</td>
      <td class="text">${esc(r.status)}</td><td class="text">${esc(r.operator)}</td>
    </tr>`).join("")}</tbody></table>`
    : '<p class="muted">该期间暂无付款记录</p>';
}

async function loadPayments() {
  if (!payReady) {
    $("btn-pay-new").addEventListener("click", () => openPayDrawer());
    $("btn-pay-close").addEventListener("click", closePayDrawer);
    $("btn-pay-cancel").addEventListener("click", closePayDrawer);
    $("pay-drawer-mask").addEventListener("click", closePayDrawer);
    $("btn-pay-save").addEventListener("click", savePayForm);
    $("pay-doc").addEventListener("change", updatePayBalanceHint);
    ["pay-filter-kind", "pay-filter-status", "pay-filter-payee"].forEach((id) => $(id).addEventListener("change", () => loadPayList()));
    $("pay-filter-q").addEventListener("input", () => loadPayList());
    payReady = true;
  }
  await loadPayList();
}

/* ---------- 启动 ---------- */
/* Esc 关闭任一打开的抽屉（采购订单 / 付款 / 采购日录入） */
document.addEventListener("keydown", (ev) => {
  if (ev.key !== "Escape") return;
  const poD = $("po-drawer"), payD = $("pay-drawer"), peD = $("pe-drawer"), opD = $("op-drawer"), yvD = $("yv-drawer");
  if (yvD && !yvD.hidden) { closeYieldDrawer(); return; }
  if (opD && !opD.hidden) { closeOpeningDrawer(); return; }
  if (poD && !poD.hidden) { closePoDrawer(); return; }
  if (payD && !payD.hidden) { closePayDrawer(); return; }
  if (peD && !peD.hidden) { closePurchaseDrawer(); return; }
});
initDailyTabs();
(async () => {
  try { await initGlobalPeriod(); } catch (err) { console.warn("global period init failed", err); }
  applyHash();
})();
