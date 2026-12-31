const $ = (id) => document.getElementById(id);
let token = "";
let draft = [];
let lastReportId = "";
let trendSeries = {};
let trendKey = "";
let interpretFilter = "全部";

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, c => ({ "&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;" }[c]));
}
function toast(msg) {
  const el = $("toast");
  el.textContent = msg;
  el.classList.remove("hidden");
  clearTimeout(toast._t);
  toast._t = setTimeout(() => el.classList.add("hidden"), 3500);
}
async function api(path, body) {
  const opt = body === undefined ? {} : { method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(body) };
  let r;
  try { r = await fetch(path, opt); }
  catch (e) { throw new Error("无法连接服务，请确认 uvicorn 已启动：http://127.0.0.1:8000"); }
  let data;
  try { data = await r.json(); }
  catch (e) { throw new Error("服务返回了非 JSON 内容（HTTP " + r.status + "），请查看后端窗口日志"); }
  if (!r.ok) throw new Error(data.detail || data.error || ("请求失败 HTTP " + r.status));
  return data;
}
function wrap(fn, boxId) {
  return async (...args) => {
    try { await fn(...args); }
    catch (e) {
      toast(e.message);
      if (boxId) $(boxId).innerHTML = `<div class="error-box">${esc(e.message)}</div>`;
    }
  };
}
function badge(level) {
  const cls = level === "危急值" ? "badge-critical" : level === "正常" ? "badge-normal" : "badge-warn";
  return `<span class="badge ${cls}">${esc(level)}</span>`;
}

// 导航
document.querySelectorAll(".nav").forEach(b => b.onclick = () => {
  document.querySelectorAll(".nav").forEach(x => x.classList.remove("active"));
  document.querySelectorAll(".panel").forEach(x => x.classList.remove("active"));
  b.classList.add("active");
  $("tab-" + b.dataset.tab).classList.add("active");
  window.scrollTo({ top: 0, behavior: "smooth" });
  if (b.dataset.tab === "history") wrap(loadTrends, "favList")();
  if (b.dataset.tab === "interpret" || b.dataset.tab === "advice") wrap(refreshSelects)();
});

// 1 登录与档案
$("btnAuth").onclick = wrap(async () => {
  const res = await api("/api/frontend/auth", { action:"register", name:$("authName").value, phone:$("authPhone").value });
  token = res.token;
  $("userBadge").textContent = "已登录：" + res.user.name;
  $("profileBox").innerHTML = `<div class="summary-grid">
    <div class="summary-item"><div class="k">姓名</div><div class="v">${esc(res.user.name)}</div></div>
    <div class="summary-item"><div class="k">脱敏手机号</div><div class="v">${esc(res.user.phone_masked)}</div></div>
    <div class="summary-item"><div class="k">家庭成员</div><div class="v">${res.user.family.length ? res.user.family.map(f => esc(f.name + "（" + f.relation + "）")).join("、") : "暂无"}</div></div>
  </div>`;
  toast("登录成功，手机号已脱敏保存");
}, "profileBox");
$("btnFamily").onclick = wrap(async () => {
  if (!token) throw new Error("请先登录");
  const res = await api("/api/frontend/family", { token, name:$("famName").value, relation:$("famRelation").value, age:$("famAge").value ? Number($("famAge").value) : null });
  $("btnAuth").click();
  toast("已添加家庭成员：" + res.family[res.family.length - 1].name);
}, "profileBox");

// 2 上传与校对
function renderDraft() {
  $("draftList").innerHTML = "当前录入清单：" + (draft.length
    ? draft.map((d, i) => `${esc(d.name)} ${esc(d.value)} ${esc(d.unit)} <button class="btn btn-sm" data-i="${i}">移除</button>`).join(" ｜ ")
    : "空");
  $("draftList").querySelectorAll("button").forEach(b => b.onclick = () => { draft.splice(Number(b.dataset.i), 1); renderDraft(); });
}
$("btnAddInd").onclick = () => {
  if (!$("indName").value || !$("indValue").value) return toast("请填写指标名与数值");
  draft.push({ name:$("indName").value.trim(), value:Number($("indValue").value), unit:$("indUnit").value.trim() });
  $("indName").value = $("indValue").value = $("indUnit").value = "";
  renderDraft();
};
async function loadDemo() {
  const res = await api("/api/frontend/reports/demo", {});
  await refreshSelects();
  renderReports(res.reports);
  toast("已载入 " + res.reports.length + " 份演示报告");
}
$("btnLoadDemo").onclick = wrap(loadDemo);
$("btnInterpretDemo").onclick = wrap(loadDemo);
$("btnSaveReport").onclick = wrap(async () => {
  if (!draft.length) throw new Error("请先点「加入清单」录入至少一个指标，或点「一键载入演示报告」");
  const body = { name:$("reportName").value, age:$("reportAge").value ? Number($("reportAge").value) : null,
    gender:$("reportGender").value, indicators:draft, is_demo:true };
  const res = await api("/api/frontend/reports", body);
  draft = []; renderDraft();
  await refreshSelects();
  $("interpretSelect").value = res.report.id;
  $("adviceSelect").value = res.report.id;
  toast("已保存报告 " + res.report.id);
});
function renderReports(reports) {
  $("reportList").innerHTML = `<div class="card"><div class="card-head"><h3>结构化报告清单（${reports.length}）</h3></div>` +
    (reports.length ? reports.map(r =>
      `<div class="report-item"><div><b>${esc(r.name)}</b> <span class="badge badge-demo">演示数据</span>
        <div class="meta">ID：${esc(r.id)} ｜ 指标数：${(r.indicators || []).length} ｜ ${esc(r.created_at || "")}</div></div>
        <button class="btn btn-sm" data-rid="${esc(r.id)}">校对指标</button></div>`).join("")
      : '<div class="info-box">暂无报告，请点「一键载入演示报告」或手动录入</div>') + "</div>";
  $("reportList").querySelectorAll("button[data-rid]").forEach(b => b.onclick = () => {
    const r = reports.find(x => x.id === b.dataset.rid);
    draft = JSON.parse(JSON.stringify(r.indicators || []));
    $("reportName").value = r.name;
    $("reportAge").value = r.age || "";
    renderDraft();
    document.querySelector('[data-tab="upload"]').click();
    toast("已回填 " + r.id + " 的指标清单，可修改后保存");
  });
}
async function refreshSelects() {
  const res = await api("/api/frontend/reports");
  const opts = res.reports.map(r => `<option value="${esc(r.id)}">${esc(r.name)}（${esc(r.id)}，${(r.indicators || []).length} 项）</option>`).join("");
  const prev = $("interpretSelect").value;
  $("interpretSelect").innerHTML = opts;
  $("adviceSelect").innerHTML = opts;
  const criticalDemo = res.reports.find(r => r.id === "DEMO-2026-002");
  const choose = criticalDemo ? criticalDemo.id : (prev || res.reports[0]?.id || "");
  if (choose) { $("interpretSelect").value = choose; $("adviceSelect").value = choose; lastReportId = choose; }
  renderReports(res.reports);
}

// 3 四段式解读
function matchLevel(lv, filter) {
  if (filter === "全部") return true;
  if (filter === "异常") return lv.includes("异常");
  return lv === filter;
}
function applyFilter() {
  const cards = $("interpretResult").querySelectorAll(".indicator-card");
  cards.forEach(c => c.classList.toggle("hidden", !matchLevel(c.dataset.level || "", interpretFilter)));
  $("interpretFilter").querySelectorAll("[data-lv]").forEach(b => {
    const on = b.dataset.lv === interpretFilter;
    b.classList.toggle("btn-primary", on);
    b.classList.toggle("active", on);
  });
}
function renderInterpret(d) {
  if (d.error) {
    $("interpretOverview").innerHTML = "";
    $("interpretFilter").innerHTML = "";
    $("interpretResult").innerHTML = `<div class="error-box">${esc(d.error)}</div>`;
    return;
  }
  const cards = d.cards || [];
  const crit = d.critical_alert ? `<div class="alert"><span class="alert-icon">!</span><span>${esc(d.critical_alert)}</span></div>` : "";
  const warn = d.warning ? `<div class="warning-box">${esc(d.warning)}</div>` : "";
  const nCrit = cards.filter(c => c.level === "危急值").length;
  const nNormal = cards.filter(c => c.level === "正常").length;
  const nAbn = cards.length - nCrit - nNormal;
  $("interpretOverview").innerHTML = cards.length ? `<div class="kpi-grid">
    <div class="kpi"><div class="k">评估指标</div><div class="v">${cards.length}</div></div>
    <div class="kpi kpi-normal"><div class="k">正常</div><div class="v">${nNormal}</div></div>
    <div class="kpi kpi-warn"><div class="k">异常</div><div class="v">${nAbn}</div></div>
    <div class="kpi kpi-critical"><div class="k">危急值</div><div class="v">${nCrit}</div></div>
  </div>` : "";
  $("interpretFilter").innerHTML = cards.length ? `<div class="filter-bar"><span class="label">按分级筛选</span>` +
    ["全部", "危急值", "异常", "正常"].map(lv => `<button class="btn btn-chip" data-lv="${lv}">${lv}</button>`).join("") + `</div>` : "";
  $("interpretFilter").querySelectorAll("[data-lv]").forEach(b => b.onclick = () => { interpretFilter = b.dataset.lv; applyFilter(); });
  interpretFilter = "全部";
  const cardHtml = cards.map(c => {
    const lvCls = c.level === "危急值" ? "level-critical" : c.level === "正常" ? "level-normal" : "level-warn";
    return `<div class="indicator-card ${lvCls}" data-level="${esc(c.level)}">
    <div class="indicator-head"><div class="indicator-name">${esc(c.name)}</div>
      <div class="indicator-value">${esc(c.value)} ${esc(c.unit)} ${badge(c.level)}</div></div>
    ${(c.segments || []).map(s => `<div class="segment"><b>${esc(s.title)}</b><span>${esc(s.text)}</span></div>`).join("")}
  </div>`;
  }).join("");
  const s = d.summary || {};
  const cites = (d.citations || []).length
    ? `<div class="cite-list">引用依据：${d.citations.map(x => `[${x.index}] ${esc(x.doc)} / ${esc(x.section)}（${x.score}）`).join("；")}</div>`
    : "";
  $("interpretResult").innerHTML = crit + warn + cardHtml +
    `<div class="card"><div class="card-head"><h3>多指标综合解读</h3></div>
      <div class="summary-grid">
        <div class="summary-item"><div class="k">建议科室</div><div class="v">${esc(s.department || "—")}</div></div>
        <div class="summary-item"><div class="k">紧急度</div><div class="v">${esc(s.urgency || "—")}</div></div>
      </div>
      <div>${esc(s.interpretation || "")}</div>${cites}</div>`;
  applyFilter();
}
$("btnInterpret").onclick = wrap(async () => {
  const id = $("interpretSelect").value;
  if (!id) throw new Error("请先点「载入演示报告」或保存一份报告");
  $("interpretOverview").innerHTML = "";
  $("interpretFilter").innerHTML = "";
  $("interpretResult").innerHTML = '<div class="info-box">正在生成解读…</div>';
  renderInterpret(await api("/api/frontend/reports/" + encodeURIComponent(id) + "/interpret"));
});

// 4 就医建议与分享
$("btnAdvice").onclick = wrap(async () => {
  const id = $("adviceSelect").value;
  if (!id) throw new Error("请先点「载入演示报告」或保存一份报告");
  lastReportId = id;
  $("adviceResult").innerHTML = '<div class="info-box">正在生成就医建议…</div>';
  const d = await api("/api/frontend/reports/" + encodeURIComponent(id) + "/interpret");
  if (d.error) { $("adviceResult").innerHTML = `<div class="error-box">${esc(d.error)}</div>`; return; }
  const warn = d.warning ? `<div class="warning-box">${esc(d.warning)}</div>` : "";
  const s = d.summary || {};
  $("adviceResult").innerHTML = (d.critical_alert ? `<div class="alert"><span class="alert-icon">!</span><span>${esc(d.critical_alert)}</span></div>` : "") + warn +
    `<div class="card"><div class="card-head"><h3>就医建议与复查计划</h3></div>
      <div class="summary-grid">
        <div class="summary-item"><div class="k">建议科室</div><div class="v">${esc(s.department || "—")}</div></div>
        <div class="summary-item"><div class="k">紧急度</div><div class="v">${esc(s.urgency || "—")}</div></div>
      </div>
      <ol class="followup-list">${(s.followup || []).map(x => `<li>${esc(x)}</li>`).join("")}</ol>
      <div class="meta">免责声明：AI 辅助解读，仅供参考，不能替代执业医师诊断。</div></div>`;
}, "adviceResult");
$("btnShare").onclick = wrap(async () => {
  if (!lastReportId) throw new Error("请先生成就医建议，再生成分享码");
  const res = await api("/api/frontend/share", { report_id:lastReportId, ttl_days:7 });
  $("shareCode").value = res.code;
  $("shareResult").innerHTML = `<div class="summary-grid">
    <div class="summary-item"><div class="k">分享码</div><div class="v">${esc(res.code)}</div></div>
    <div class="summary-item"><div class="k">有效期至</div><div class="v">${esc(res.expires_at)}</div></div></div>
    <div class="meta">已脱敏，仅含分级与建议；链接 ${esc(res.share_url)}</div>`;
}, "shareResult");
$("btnGetShare").onclick = wrap(async () => {
  const code = $("shareCode").value.trim();
  if (!code) throw new Error("请输入分享码");
  const res = await api("/api/frontend/share/" + encodeURIComponent(code));
  $("shareResult").innerHTML = res.valid
    ? `<h3>分享内容（脱敏）</h3><pre>${esc(JSON.stringify(res.payload, null, 2))}</pre><div class="meta">有效期至 ${esc(res.expires_at)}</div>`
    : `<div class="error-box">${esc(res.error)}</div>`;
}, "shareResult");

// 5 趋势（零外部依赖 SVG，移动端自适应）
function renderTrend() {
  const keys = Object.keys(trendSeries).filter(k => trendSeries[k].length >= 2);
  if (!keys.length) {
    $("trendChart").innerHTML = '<div class="info-box">暂无同一指标 ≥2 条历史记录，无法绘制趋势。可到「2 上传与校对」再保存一份报告后查看。</div>';
    return;
  }
  if (!trendKey || !keys.includes(trendKey)) trendKey = keys[0];
  const pts = trendSeries[trendKey];
  const vals = pts.map(p => Number(p.value));
  const min = Math.min(...vals), max = Math.max(...vals), span = max - min || 1;
  const W = 600, H = 260, left = 46, right = 24, top = 40, bottom = 40;
  const x = i => left + (i * (W - left - right)) / Math.max(1, pts.length - 1);
  const y = v => H - bottom - ((v - min) / span) * (H - top - bottom);
  const line = pts.map((p, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(p.value).toFixed(1)}`).join(" ");
  const chips = `<div class="quick">${keys.map(k => `<button class="btn btn-chip ${k === trendKey ? "btn-primary" : ""}" data-tk="${esc(k)}">${esc(k)}</button>`).join("")}</div>`;
  $("trendChart").innerHTML = chips + `<svg viewBox="0 0 ${W} ${H}" width="100%" height="${H - 20}" role="img" aria-label="${esc(trendKey)} 历史趋势">
    <line x1="${left}" y1="${top}" x2="${left}" y2="${H - bottom}" stroke="#dce3ee"/>
    <line x1="${left}" y1="${H - bottom}" x2="${W - right}" y2="${H - bottom}" stroke="#dce3ee"/>
    <text x="12" y="22" font-size="14" font-weight="700" fill="#0b3f76">${esc(trendKey)} 历史趋势</text>
    <text x="8" y="${top + 4}" font-size="11" fill="#64748b">${max}</text>
    <text x="8" y="${H - bottom}" font-size="11" fill="#64748b">${min}</text>
    <path d="${line}" fill="none" stroke="#0f5aa8" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/>
    ${pts.map((p, i) => `<circle cx="${x(i).toFixed(1)}" cy="${y(p.value).toFixed(1)}" r="5.5" fill="#c62828" stroke="#fff" stroke-width="2"/>
      <text x="${(x(i) - 22).toFixed(1)}" y="${(y(p.value) - 11).toFixed(1)}" font-size="12" fill="#1e2b3c">${esc(p.value)}</text>
      <text x="${(x(i) - 30).toFixed(1)}" y="${H - 14}" font-size="11" fill="#64748b">${esc(p.date)}</text>`).join("")}
  </svg>`;
  $("trendChart").querySelectorAll("[data-tk]").forEach(b => b.onclick = () => { trendKey = b.dataset.tk; renderTrend(); });
}
async function loadTrends() {
  const res = await api("/api/frontend/trends");
  trendSeries = res.series || {};
  renderTrend();
  const favs = await api("/api/frontend/favorites");
  $("favList").innerHTML = `<h3>科普收藏（${(favs.favorites || []).length}）</h3>` +
    ((favs.favorites || []).length ? favs.favorites.map(f => `<div class="report-item"><div><b>${esc(f.title)}</b><div class="meta">${esc(f.source)} ${esc(f.note)}</div></div></div>`).join("") : "暂无收藏");
}
$("btnFav").onclick = wrap(async () => {
  if (!$("favTitle").value) throw new Error("请填写科普标题");
  await api("/api/frontend/favorites", { title:$("favTitle").value, source:$("favSource").value });
  $("favTitle").value = $("favSource").value = "";
  await loadTrends();
  toast("已添加收藏");
}, "favList");

// 6 智能对话
async function sendChat(q) {
  const text = (q || $("chatInput").value).trim();
  if (!text) return;
  $("chatInput").value = "";
  $("btnChat").disabled = true;
  $("chatLog").innerHTML += `<div class="msg user"><span class="avatar">我</span><div class="msg-body"><div class="bubble">${esc(text)}</div></div></div>`;
  try {
    const d = await api("/api/frontend/chat", { message:text });
    const cite = (d.citations || []).length ? `<div class="meta">引用：${d.citations.map(c => `[${c.index}] ${esc(c.doc)} / ${esc(c.section)} (${c.score})`).join("；")}</div>` : "";
    const trace = `<div class="meta">意图：${esc(d.intent)} ｜ 护栏：${esc((d.guardrail_flags || []).join(",") || "无")} ｜ 输出护栏：${esc((d.guardrail_output_flags || []).join(",") || "无")} ｜ 工具：${esc((d.tool_calls || []).map(t => t.tool).join(" → ") || "无")} ｜ trace_id：${esc(d.trace_id)} ｜ ${d.latency_ms}ms</div>`;
    $("chatLog").innerHTML += `<div class="msg bot"><span class="avatar">AI</span><div class="msg-body"><div class="bubble">${esc(d.answer)}</div>
      <details class="trace-details"><summary>查看依据与链路</summary>${cite}${trace}</details></div></div>`;
  } catch (e) {
    $("chatLog").innerHTML += `<div class="msg bot"><span class="avatar">AI</span><div class="msg-body"><div class="error-box">${esc(e.message)}</div></div></div>`;
  }
  $("btnChat").disabled = false;
  $("chatLog").scrollTop = $("chatLog").scrollHeight;
}
$("btnChat").onclick = () => sendChat();
$("chatInput").onkeydown = e => { if (e.key === "Enter") sendChat(); };
document.querySelectorAll("[data-q]").forEach(b => b.onclick = () => sendChat(b.dataset.q));

// 护栏规则弹窗
$("btnGuardrails").onclick = wrap(async () => {
  const d = await api("/api/guardrails/rules");
  $("modalText").textContent = JSON.stringify(d, null, 2);
  $("modal").classList.remove("hidden");
});
$("btnCloseModal").onclick = () => $("modal").classList.add("hidden");

wrap(refreshSelects)();
