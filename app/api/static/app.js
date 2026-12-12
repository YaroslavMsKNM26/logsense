// Клієнтська частина веб-інтерфейсу LogSense
const $ = (s) => document.querySelector(s);
const state = { run: null, detectors: {}, charts: {}, recOffset: 0 };
const LVL_COLORS = { FATAL: "#7a1f18", ERROR: "#c8372d", WARN: "#d98a00", INFO: "#2f7d4f", DEBUG: "#8a93a6", TRACE: "#b5bccb", UNKNOWN: "#ccd" };
const MCOLORS = { rules: "#8a93a6", pca: "#d98a00", iforest: "#2f5fd0", markov: "#2f7d4f" };

const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const lvl = (l) => `<span class="lvl lvl-${esc(l)}">${esc(l)}</span>`;
const fmt = (n) => Number(n).toLocaleString("uk-UA");

async function api(url, opts) {
  const r = await fetch(url, opts);
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
  return r.json();
}
function setStatus(msg) { $("#status").innerHTML = msg; }
function chart(id, cfg) {
  if (state.charts[id]) state.charts[id].destroy();
  cfg.options = { maintainAspectRatio: false, ...(cfg.options || {}) };
  state.charts[id] = new Chart(document.getElementById(id), cfg);
}

// ---- запуски -------------------------------------------------------------
async function loadRuns(selectId) {
  const runs = await api("/api/runs");
  $("#runs").innerHTML = runs.map((r) =>
    `<li data-id="${r.id}" class="${state.run === r.id ? "active" : ""}">
       <span>#${r.id} ${esc(r.name)}<br><small>${fmt(r.n_lines)} рядків · ${r.parser} · ${r.mode === "baseline" ? "з еталоном" : "без еталону"}</small></span>
       <span class="del" title="Видалити" data-del="${r.id}">✕</span></li>`).join("") || `<li class="muted">Немає запусків</li>`;
  if (selectId) openRun(selectId);
}
$("#runs").addEventListener("click", async (e) => {
  const del = e.target.dataset.del;
  if (del) { await api(`/api/runs/${del}`, { method: "DELETE" }); if (state.run == del) state.run = null; return loadRuns(); }
  const li = e.target.closest("li[data-id]");
  if (li) openRun(+li.dataset.id);
});

async function openRun(id) {
  state.run = id;
  document.querySelectorAll("#runs li").forEach((li) => li.classList.toggle("active", +li.dataset.id === id));
  const s = await api(`/api/runs/${id}`);
  state.detectors = s.detectors;
  state.summary = s;
  const r = s.run;
  setStatus(`Запуск <b>#${r.id}</b> — ${esc(r.name)} · формат: <b>${esc(r.log_format)}</b> · парсер: <b>${r.parser}</b> · режим: <b>${r.mode === "baseline" ? "навчання на еталонному журналі" : "навчання без еталону"}</b> · ${esc(r.created)}`);
  $("#method").innerHTML = Object.entries(s.detectors).map(([k, t]) => `<option value="${k}">${t}</option>`).join("");
  $("#method").value = r.mode === "baseline" ? "markov" : "iforest";
  renderOverview(s);
  state.recOffset = 0;
  const active = document.querySelector(".tabs button.active").dataset.tab;
  showTab(active);
}

// ---- огляд ---------------------------------------------------------------
function renderOverview(s) {
  const r = s.run, L = s.levels;
  const errors = (L.ERROR || 0) + (L.FATAL || 0);
  const best = s.anomalies[$("#method").value] ?? 0;
  const k = [["Рядків", fmt(r.n_lines)], ["Шаблонів", fmt(r.n_templates)], ["Груп (сесій/вікон)", fmt(r.n_groups)],
    ["ERROR/FATAL", fmt(errors)], ["WARN", fmt(L.WARN || 0)], [`Аномалій (${$("#method").value})`, fmt(best)]];
  $("#kpis").innerHTML = k.map(([a, b]) => `<div class="kpi"><b>${b}</b><span>${a}</span></div>`).join("");

  chart("chLevels", { type: "doughnut", data: { labels: Object.keys(L), datasets: [{ data: Object.values(L), backgroundColor: Object.keys(L).map((x) => LVL_COLORS[x]) }] },
    options: { plugins: { legend: { position: "right" } } } });
  const m = Object.keys(s.detectors);
  chart("chAnom", { type: "bar", data: { labels: m.map((x) => s.detectors[x]), datasets: [{ label: "аномальних груп", data: m.map((x) => s.anomalies[x] || 0), backgroundColor: m.map((x) => MCOLORS[x]) }] },
    options: { plugins: { legend: { display: false } }, scales: { y: { beginAtZero: true } } } });
  const t = s.timeline;
  chart("chTimeline", { type: "line", data: { labels: t.map((x) => x.minute.slice(11)), datasets: [
    { label: "усього", data: t.map((x) => x.total), borderColor: "#2f5fd0", pointRadius: 0, tension: .2 },
    { label: "WARN", data: t.map((x) => x.warns), borderColor: "#d98a00", pointRadius: 0, tension: .2 },
    { label: "ERROR", data: t.map((x) => x.errors), borderColor: "#c8372d", pointRadius: 0, tension: .2 }] },
    options: { interaction: { mode: "index", intersect: false }, scales: { y: { beginAtZero: true } } } });
  const max = Math.max(...s.top_templates.map((x) => x.count), 1);
  $("#topTpl").innerHTML = `<table>${s.top_templates.map((x) => `<tr><td class="mono">${x.template_id}</td><td>${lvl(x.level)}</td>
     <td class="mono">${esc(x.template)}<div class="bar" style="width:${(100 * x.count) / max}%"></div></td><td>${fmt(x.count)}</td></tr>`).join("")}</table>`;
  $("#timings").innerHTML = `<table>${Object.entries(r.timings).map(([k, v]) => `<tr><td>${k.replace("_ms", "")}</td><td style="text-align:right">${v.toFixed(1)}</td></tr>`).join("")}
     <tr><td><b>швидкість парсингу</b></td><td style="text-align:right"><b>${fmt(Math.round(r.n_lines / (r.timings.parse_ms / 1000)))} рядків/с</b></td></tr></table>`;
}

// ---- аномалії -----------------------------------------------------------
async function renderAnomalies() {
  const m = $("#method").value;
  const rows = await api(`/api/runs/${state.run}/anomalies?method=${m}&only=${$("#onlyAnom").checked}&limit=500`);
  $("#anomCount").textContent = `${rows.length} груп`;
  const hasLab = rows.some((r) => r.label !== null);
  $("#anomTable").innerHTML = `<tr><th>Група</th><th>Оцінка</th><th>Подій</th><th>Пояснення</th>${hasLab ? "<th>Еталон</th>" : ""}</tr>` +
    rows.map((r) => `<tr class="click" data-g="${esc(r.group_id)}"><td class="mono">${esc(r.group_id)}</td><td>${r.score.toFixed(3)}</td><td>${r.n_events}</td>
      <td>${esc(r.reason)}</td>${hasLab ? `<td><span class="tag ${r.label ? "bad" : "ok"}">${esc(r.kind)}</span></td>` : ""}</tr>`).join("");
}
$("#anomTable").addEventListener("click", async (e) => {
  const tr = e.target.closest("tr[data-g]");
  if (!tr) return;
  document.querySelectorAll("#anomTable tr").forEach((x) => x.classList.remove("sel"));
  tr.classList.add("sel");
  const g = tr.dataset.g;
  const rows = await api(`/api/runs/${state.run}/groups/${encodeURIComponent(g)}`);
  $("#groupTitle").textContent = `Події групи ${g}`;
  $("#groupView").innerHTML = `<table><tr><th>Час</th><th>Рівень</th><th>Шаблон</th><th>Повідомлення</th></tr>${rows.map((r) =>
    `<tr><td class="mono">${esc((r.ts || "").slice(11))}</td><td>${lvl(r.level)}</td><td class="mono">${r.template_id}</td><td class="mono">${esc(r.message)}</td></tr>`).join("")}</table>`;
});
$("#method").addEventListener("change", () => { renderAnomalies(); if (state.summary) renderOverview(state.summary); });
$("#onlyAnom").addEventListener("change", renderAnomalies);

// ---- шаблони ------------------------------------------------------------
async function renderTemplates() {
  const rows = await api(`/api/runs/${state.run}/templates?q=${encodeURIComponent($("#tplFilter").value)}`);
  $("#tplCount").textContent = `${rows.length} шаблонів`;
  $("#tplTable").innerHTML = `<tr><th>ID</th><th>Рівень</th><th>Шаблон</th><th>Кількість</th></tr>` +
    rows.map((r) => `<tr class="click" data-t="${r.template_id}"><td class="mono">${r.template_id}</td><td>${lvl(r.level)}</td><td class="mono">${esc(r.template)}</td><td>${fmt(r.count)}</td></tr>`).join("");
}
$("#tplFilter").addEventListener("input", renderTemplates);
$("#tplTable").addEventListener("click", (e) => {
  const tr = e.target.closest("tr[data-t]");
  if (!tr) return;
  $("#fTpl").value = tr.dataset.t; state.recOffset = 0; showTab("records");
});

// ---- пошук --------------------------------------------------------------
$("#searchForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const q = $("#q").value.trim();
  if (!q || !state.run) return;
  const t0 = performance.now();
  const rows = await api(`/api/runs/${state.run}/search?q=${encodeURIComponent(q)}&k=50`);
  $("#searchInfo").textContent = `${rows.length} результатів за ${(performance.now() - t0).toFixed(0)} мс`;
  const terms = q.toLowerCase().split(/\s+/).filter(Boolean);
  const hl = (s) => esc(s).replace(new RegExp(`(${terms.map((t) => t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|")})`, "gi"), "<mark>$1</mark>");
  $("#searchTable").innerHTML = `<tr><th>BM25</th><th>Рядок</th><th>Час</th><th>Рівень</th><th>Компонент</th><th>Повідомлення</th></tr>` +
    rows.map((r) => `<tr><td>${r.score}</td><td>${r.line_no}</td><td class="mono">${esc(r.ts || "")}</td><td>${lvl(r.level)}</td><td>${esc(r.component)}</td><td class="mono">${hl(r.message)}</td></tr>`).join("");
});

// ---- журнал -------------------------------------------------------------
async function renderRecords() {
  const p = new URLSearchParams({ level: $("#fLevel").value, component: $("#fComp").value, template_id: $("#fTpl").value, offset: state.recOffset, limit: 100 });
  const d = await api(`/api/runs/${state.run}/records?${p}`);
  $("#page").textContent = `${fmt(Math.min(state.recOffset + 1, d.total))}–${fmt(Math.min(state.recOffset + 100, d.total))} з ${fmt(d.total)}`;
  $("#recTable").innerHTML = `<tr><th>#</th><th>Час</th><th>Рівень</th><th>Компонент</th><th>Група</th><th>Шаблон</th><th>Повідомлення</th></tr>` +
    d.rows.map((r) => `<tr><td>${r.line_no}</td><td class="mono">${esc(r.ts || "")}</td><td>${lvl(r.level)}</td><td>${esc(r.component)}</td><td class="mono">${esc(r.group_id || "")}</td><td class="mono">${r.template_id}</td><td class="mono">${esc(r.message)}</td></tr>`).join("");
  state.recTotal = d.total;
}
$("#fApply").addEventListener("click", () => { state.recOffset = 0; renderRecords(); });
$("#prev").addEventListener("click", () => { state.recOffset = Math.max(0, state.recOffset - 100); renderRecords(); });
$("#next").addEventListener("click", () => { if (state.recOffset + 100 < state.recTotal) { state.recOffset += 100; renderRecords(); } });

// ---- оцінювання ---------------------------------------------------------
async function renderEvaluation() {
  const ev = await api(`/api/runs/${state.run}/evaluation`);
  const m = Object.keys(ev);
  if (!m.length) { $("#evalTable").innerHTML = `<tr><td class="muted">Для цього журналу немає еталонної розмітки.</td></tr>`; if (state.charts.chEval) state.charts.chEval.destroy(); return; }
  const pct = (x) => (100 * x).toFixed(1) + " %";
  $("#evalTable").innerHTML = `<tr><th>Метод</th><th>Precision</th><th>Recall</th><th>F1</th><th>TP</th><th>FP</th><th>FN</th><th>FPR</th></tr>` +
    m.map((k) => `<tr><td>${state.detectors[k]}</td><td>${pct(ev[k].precision)}</td><td>${pct(ev[k].recall)}</td><td><b>${pct(ev[k].f1)}</b></td><td>${ev[k].tp}</td><td>${ev[k].fp}</td><td>${ev[k].fn}</td><td>${pct(ev[k].fpr)}</td></tr>`).join("");
  chart("chEval", { type: "bar", data: { labels: m.map((k) => state.detectors[k]), datasets: [
    { label: "Precision", data: m.map((k) => ev[k].precision), backgroundColor: "#7aa2ff" },
    { label: "Recall", data: m.map((k) => ev[k].recall), backgroundColor: "#f2b84b" },
    { label: "F1", data: m.map((k) => ev[k].f1), backgroundColor: "#2f7d4f" }] }, options: { scales: { y: { min: 0, max: 1 } } } });
}

// ---- вкладки ------------------------------------------------------------
const renderers = { anomalies: renderAnomalies, templates: renderTemplates, records: renderRecords, evaluation: renderEvaluation };
function showTab(name) {
  document.querySelectorAll(".tabs button").forEach((b) => b.classList.toggle("active", b.dataset.tab === name));
  document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("active", t.id === `tab-${name}`));
  if (state.run && renderers[name]) renderers[name]().catch((e) => setStatus(`Помилка: ${esc(e.message)}`));
}
$("#tabs").addEventListener("click", (e) => { if (e.target.dataset.tab) showTab(e.target.dataset.tab); });

// ---- форми --------------------------------------------------------------
async function busy(form, fn) {
  const btn = form.querySelector("button");
  btn.disabled = true; setStatus("Обробка журналу…");
  try { await fn(); } catch (e) { setStatus(`Помилка: ${esc(e.message)}`); } finally { btn.disabled = false; }
}
$("#uploadForm").addEventListener("submit", (e) => {
  e.preventDefault();
  busy(e.target, async () => {
    const fd = new FormData(e.target);
    if (!fd.get("baseline")?.name) fd.delete("baseline");
    const s = await api("/api/runs/upload", { method: "POST", body: fd });
    await loadRuns(s.run.id);
  });
});
$("#demoForm").addEventListener("submit", (e) => {
  e.preventDefault();
  busy(e.target, async () => {
    const f = e.target;
    const body = { sessions: +f.sessions.value, anomaly_rate: +f.rate.value / 100, with_baseline: f.baseline.checked, parser: f.parser.value };
    const s = await api("/api/runs/demo", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    await loadRuns(s.run.id);
  });
});

loadRuns().then(async () => {
  const first = document.querySelector("#runs li[data-id]");
  if (first) openRun(+first.dataset.id);
});
