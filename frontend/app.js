/* Risk Radar — Payment Intelligence & 90K-Scale UI */

const state = {
  page: "overview",
  day: 0,
  maxDay: 0,
  playing: false,
  playTimer: null,
  filter: "all",
  datasetName: "No Dataset",
  abstractMap: { nodes: [], edges: [] },
  insights: [],
  timeline: [],
  diff: null,
  nodeBoxes: [],
  fullNodeBoxes: [],
  selectedEntityId: null,
  recordsPage: { offset: 0, limit: 50, entityId: null, search: "", type: "all", total: 0 },
};

async function api(url, opts = {}) {
  const res = await fetch(url, opts);
  if (!res.ok) throw new Error((await res.text()) || `HTTP ${res.status}`);
  return res.json();
}

function escapeHtml(s) {
  return String(s ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function switchPage(pageName) {
  state.page = pageName;
  document.querySelectorAll(".nav-item").forEach((b) => b.classList.toggle("active", b.dataset.page === pageName));
  document.querySelectorAll(".page").forEach((p) => p.classList.toggle("active", p.id === `page-${pageName}`));
  const titles = {
    overview: "Overview",
    inbox: "Hypothesis inbox",
    map: "Relationship map",
    records: "Source records",
    assurance: "Data assurance",
    journal: "Review journal",
  };
  document.getElementById("breadcrumbPage").textContent = titles[pageName] || pageName;
  if (pageName === "map") drawEntityMap("fullGraphCanvas", state.abstractMap, true);
  if (pageName === "records") loadRecordsPage();
  if (pageName === "assurance") loadAuditLog();
  if (pageName === "journal") loadReviewJournal();
}

async function refreshHealth() {
  const h = await api("/api/health");
  const label = h.semantic_backend.includes("sentence-transformers")
    ? "all-MiniLM-L6-v2 ready"
    : "Offline engine available";
  document.getElementById("semanticBackendLabel").textContent = label;
}

function applyDayState(payload) {
  state.day = payload.day || 0;
  state.maxDay = payload.max_day || 0;
  state.datasetName = payload.dataset_name || "No Dataset";
  state.abstractMap = payload.abstract_map || { nodes: [], edges: [] };
  state.insights = payload.insights || [];
  state.timeline = payload.timeline || [];
  state.diff = payload.diff || null;

  document.getElementById("datasetNamePill").textContent = state.datasetName;
  document.getElementById("emptyStateBanner").classList.toggle("hidden", (payload.total_records || 0) > 0);

  const slider = document.getElementById("daySlider");
  slider.max = String(state.maxDay);
  slider.value = String(state.day);
  document.getElementById("clockDateDisplay").textContent =
    state.maxDay > 0 ? `${payload.ts_label || `Day ${state.day}`} (D${state.day}/${state.maxDay})` : "0 / 0";

  const emCount = state.insights.filter((i) => i.status === "emerging").length;
  const ambCount = state.insights.filter((i) => i.status === "ambiguous" || i.status === "unknown_pattern").length;
  const objCount = (payload.objectives_exposed || []).length;

  document.getElementById("kpiEmerging").textContent = String(emCount);
  document.getElementById("kpiAmbiguous").textContent = String(ambCount);
  document.getElementById("kpiObjectives").textContent = String(objCount);
  document.getElementById("kpiRecordsToday").textContent = String(payload.records_received_today || 0);
  document.getElementById("kpiTotalRecords").textContent = `today (${(payload.total_records || 0).toLocaleString()} total)`;
  document.getElementById("windowLabel").textContent = `Last ${state.timeline.length} days`;

  const actionCount = emCount + ambCount;
  const badge = document.getElementById("inboxCountBadge");
  badge.textContent = String(actionCount);
  badge.classList.toggle("hidden", actionCount === 0);

  renderPriorityList();
  renderWhatChanged();
  renderInbox();
  renderTimelineChart();
  drawEntityMap("overviewGraphCanvas", state.abstractMap, false);
  if (state.page === "map") drawEntityMap("fullGraphCanvas", state.abstractMap, true);
}

async function loadState() {
  const payload = await api("/api/state");
  applyDayState(payload);
  await refreshHealth();
}

function drawEntityMap(canvasId, mapData, isFull) {
  const canvas = document.getElementById(canvasId);
  if (!canvas) return;
  const rect = canvas.parentElement.getBoundingClientRect();
  canvas.width = Math.max(320, Math.floor(rect.width));
  canvas.height = Math.max(190, Math.floor(rect.height));

  const ctx = canvas.getContext("2d");
  const w = canvas.width;
  const h = canvas.height;
  ctx.clearRect(0, 0, w, h);

  const nodes = mapData.nodes || [];
  const edges = mapData.edges || [];
  if (!nodes.length) {
    ctx.fillStyle = "#6c8c7e";
    ctx.font = "13px sans-serif";
    ctx.textAlign = "center";
    ctx.fillText("Seed a dataset to generate the segregated entity dependency map.", w / 2, h / 2);
    return;
  }

  // Filter search in full map
  const q = isFull ? (document.getElementById("mapSearchInput").value || "").trim().toLowerCase() : "";

  // Group into 3 clean horizontal tiers: source -> process -> objective
  const tiers = { source: [], process: [], objective: [] };
  nodes.forEach((n) => {
    const layer = tiers[n.layer] ? n.layer : "source";
    tiers[layer].push(n);
  });

  // Cap nodes in overview to keep diagram super clean like the reference screenshot
  const activeTiers = isFull
    ? tiers
    : {
        source: tiers.source.slice(0, 6),
        process: tiers.process.slice(0, 5),
        objective: tiers.objective.slice(0, 4),
      };

  const posMap = new Map();
  const cols = [
    { key: "source", x: w * 0.22 },
    { key: "process", x: w * 0.54 },
    { key: "objective", x: w * 0.83 },
  ];

  // If a dataset has only 1 or 2 populated columns, spread cleanly
  const populatedCols = cols.filter((c) => activeTiers[c.key].length > 0);
  populatedCols.forEach((col, cIdx) => {
    const x = populatedCols.length === 1 ? w * 0.5 : w * (0.20 + (cIdx / Math.max(1, populatedCols.length - 1)) * 0.60);
    const list = activeTiers[col.key];
    const boxW = isFull ? 168 : 150;
    const boxH = 38;
    const gap = Math.min(54, (h - 32) / Math.max(1, list.length));
    const startY = (h - list.length * gap) / 2 + gap / 2;
    list.forEach((n, idx) => {
      posMap.set(n.id, { x: x - boxW / 2, y: startY + idx * gap - boxH / 2, w: boxW, h: boxH, node: n });
    });
  });

  // Draw curved dependency links
  edges.forEach((e) => {
    const a = posMap.get(e.source);
    const b = posMap.get(e.target);
    if (!a || !b) return;
    const x1 = a.x + a.w;
    const y1 = a.y + a.h / 2;
    const x2 = b.x;
    const y2 = b.y + b.h / 2;
    const cx = (x1 + x2) / 2;
    ctx.beginPath();
    ctx.moveTo(x1, y1);
    ctx.bezierCurveTo(cx, y1, cx, y2, x2, y2);
    ctx.strokeStyle = "rgba(154, 199, 180, 0.35)";
    ctx.lineWidth = 1.4;
    ctx.stroke();
  });

  // Draw sleek rounded pill nodes
  const boxes = [];
  posMap.forEach((box) => {
    const n = box.node;
    const isMatch = !q || n.label.toLowerCase().includes(q) || n.id.toLowerCase().includes(q);
    ctx.save();
    if (!isMatch) ctx.globalAlpha = 0.28;

    const r = 8;
    ctx.beginPath();
    ctx.roundRect(box.x, box.y, box.w, box.h, r);
    ctx.fillStyle = n.alert_status === "emerging" ? "rgba(127, 29, 29, 0.45)" : "rgba(17, 45, 35, 0.9)";
    ctx.fill();
    ctx.lineWidth = n.alert_status === "emerging" ? 1.5 : 1;
    ctx.strokeStyle =
      n.alert_status === "emerging"
        ? "#ef4444"
        : n.alert_status === "ambiguous" || n.alert_status === "unknown_pattern"
          ? "#f59e0b"
          : "rgba(92, 148, 125, 0.55)";
    ctx.stroke();

    // Status dot
    const dotCol =
      n.layer === "source" ? "#38bdf8" : n.layer === "process" ? "#fbbf24" : "#34d399";
    ctx.beginPath();
    ctx.arc(box.x + 14, box.y + box.h / 2, 3.5, 0, Math.PI * 2);
    ctx.fillStyle = dotCol;
    ctx.fill();

    // Label
    ctx.fillStyle = "#e8f3ee";
    ctx.font = "12px Inter, sans-serif";
    ctx.textAlign = "left";
    ctx.textBaseline = "middle";
    const text = n.label.length > 18 ? n.label.slice(0, 17) + "…" : n.label;
    ctx.fillText(text, box.x + 24, box.y + box.h / 2);

    // Segregated error badge on top-right corner of entity
    if (n.error_count > 0) {
      const badgeTxt = `${n.error_count}`;
      const bw = Math.max(20, badgeTxt.length * 7 + 10);
      ctx.beginPath();
      ctx.roundRect(box.x + box.w - bw - 4, box.y - 7, bw, 15, 7);
      ctx.fillStyle = n.max_severity >= 4 ? "#dc2626" : "#d97706";
      ctx.fill();
      ctx.fillStyle = "#fff";
      ctx.font = "bold 9.5px sans-serif";
      ctx.textAlign = "center";
      ctx.fillText(badgeTxt, box.x + box.w - bw / 2 - 4, box.y + 0.5);
    }

    ctx.restore();
    boxes.push(box);
  });

  if (isFull) state.fullNodeBoxes = boxes;
  else state.nodeBoxes = boxes;
}

function handleCanvasClick(canvasId, boxes, event) {
  const canvas = document.getElementById(canvasId);
  const rect = canvas.getBoundingClientRect();
  const mx = event.clientX - rect.left;
  const my = event.clientY - rect.top;
  const hit = boxes.find((b) => mx >= b.x && mx <= b.x + b.w && my >= b.y && my <= b.y + b.h);
  if (hit) openEntityModal(hit.node.id);
}

async function openEntityModal(entityId) {
  state.selectedEntityId = entityId;
  const d = await api(`/api/entities/${encodeURIComponent(entityId)}?day=${state.day}`);
  document.getElementById("modalEntityTitle").textContent = d.name || d.id;
  document.getElementById("mPropId").textContent = d.id;
  document.getElementById("mPropType").textContent = d.type;
  document.getElementById("mPropName").textContent = d.name;
  document.getElementById("mPropCrit").textContent = d.criticality;
  document.getElementById("mReachText").textContent =
    `${d.potential_reach_count} related entities within two catalogue links. Verify impact with direct evidence.`;

  const pathsHtml = (d.inspect_paths || []).length
    ? d.inspect_paths.map((p) => `<div>${escapeHtml(p.join(" → "))}</div>`).join("")
    : "<div>No multi-hop paths detected yet.</div>";
  document.getElementById("mPathsList").innerHTML = pathsHtml;

  const connHtml = (d.connected_entities || []).length
    ? d.connected_entities
        .map(
          (c) => `
        <div class="conn-row">
          <div>${escapeHtml(c.source_name)} → ${escapeHtml(c.target_name)}</div>
          <div class="conn-rel">${escapeHtml(c.relation)}</div>
        </div>`
        )
        .join("")
    : `<div class="muted">No connected entities.</div>`;
  document.getElementById("mConnectedList").innerHTML = connHtml;

  document.getElementById("mErrCount").textContent = String(d.error_count || 0);
  const chips = Object.entries(d.errors_by_type || {})
    .map(([t, cnt]) => `<span class="err-chip">${escapeHtml(t)}: ${cnt}</span>`)
    .join("");
  document.getElementById("mErrSummary").innerHTML = chips || `<span class="muted">0 segregated errors</span>`;

  document.getElementById("entityModalBackdrop").classList.remove("hidden");
}

function renderPriorityList() {
  const el = document.getElementById("priorityList");
  const items = state.insights.filter((i) => i.status !== "none").slice(0, 4);
  if (!items.length) {
    el.innerHTML = `<div class="empty-center">No adverse signal clusters to investigate.</div>`;
    return;
  }
  el.innerHTML = items
    .map(
      (i) => `
    <div class="prio-item status-${i.status}" data-ins-id="${escapeHtml(i.id)}">
      <div class="prio-top">
        <span class="badge badge-${i.status}">${escapeHtml(i.status.replace("_", " "))}</span>
        <strong>${Math.round(i.confidence * 100)}% conf</strong>
      </div>
      <div style="font-weight:600;margin-bottom:2px;">${escapeHtml(i.risk)}</div>
      <div class="muted" style="font-size:11.5px;">${escapeHtml(i.entities.join(", "))} · ${i.evidence_count || i.evidence.length} signals</div>
    </div>`
    )
    .join("");
  el.querySelectorAll(".prio-item").forEach((item) => {
    item.onclick = () => switchPage("inbox");
  });
}

function renderWhatChanged() {
  const el = document.getElementById("whatChangedBody");
  if (!state.diff || (!state.diff.added_nodes.length && !Object.keys(state.diff.cluster_growth || {}).length)) {
    el.innerHTML = `<div class="empty-center">No hypothesis changed at this date.</div>`;
    return;
  }
  const d = state.diff;
  const growths = Object.entries(d.cluster_growth || {})
    .map(([k, v]) => `<li><code>${escapeHtml(k)}</code>: ${v > 0 ? `+${v}` : v} linked record(s)</li>`)
    .join("");
  el.innerHTML = `
    <div style="font-size:12.5px;">
      <div><strong>Day ${d.day} Diff:</strong> +${d.added_nodes.length} nodes, +${d.added_edges.length} edges (Total: ${d.total_nodes} nodes)</div>
      ${growths ? `<ul style="margin:8px 0 0 16px;padding:0;color:#b8ccc2;">${growths}</ul>` : `<div class="muted" style="margin-top:6px;">No cluster growth delta on Day ${d.day}.</div>`}
    </div>`;
}

function renderInbox() {
  const el = document.getElementById("inboxList");
  const list = state.insights.filter((i) => state.filter === "all" || i.status === state.filter);
  if (!list.length) {
    el.innerHTML = `<div class="card empty-center">No insights matching this filter for Day ${state.day}.</div>`;
    return;
  }
  el.innerHTML = "";
  for (const ins of list) {
    const card = document.createElement("div");
    card.className = `inbox-card status-${ins.status}`;
    const bd = ins.confidence_breakdown || {};
    const bars = [
      ["Volume", bd.volume || 0],
      ["Diversity", bd.source_diversity || 0],
      ["Sev Trend", bd.severity_trend || 0],
      ["Persistence", bd.persistence || 0],
      ["Graph", bd.graph_connectedness || 0],
      ["Accel", bd.acceleration || 0],
    ]
      .map(
        ([k, v]) => `
        <div class="bd-cell">
          <div>${k}: <strong>${Number(v).toFixed(2)}</strong></div>
          <div class="bd-bar"><div class="bd-fill" style="width:${Math.round(v * 100)}%"></div></div>
        </div>`
      )
      .join("");

    const qs = (ins.open_questions || [])
      .map((q) => `<div class="callout callout-warn"><strong>Human Check:</strong> ${escapeHtml(q)}</div>`)
      .join("");
    const wn = ins.why_not
      ? `<div class="callout callout-info"><strong>Why NOT raised:</strong> ${escapeHtml(ins.why_not)}</div>`
      : "";

    card.innerHTML = `
      <div class="prio-top">
        <div>
          <span class="badge badge-${ins.status}">${escapeHtml(ins.status.replace("_", " "))}</span>
          <span class="muted mono" style="margin-left:8px;font-size:11.5px;">${escapeHtml(ins.id)}</span>
        </div>
        <div style="display:flex;align-items:center;gap:8px;">
          <button class="btn-bot-pill btn-ask-ins">✦ AI Guide</button>
          <strong>${Math.round(ins.confidence * 100)}%</strong>
        </div>
      </div>
      <h3 style="margin:6px 0 4px;font-size:15px;">${escapeHtml(ins.risk)}</h3>
      <p style="margin:4px 0 8px;color:#c7d4cd;font-size:12.5px;">${escapeHtml(ins.narrative)}</p>
      <div class="muted" style="font-size:12px;">
        Entities: <code>${escapeHtml(ins.entities.join(", ") || "none")}</code> ·
        Evidence (${ins.evidence_count || ins.evidence.length}): <code>${escapeHtml(ins.evidence.slice(0, 8).join(", "))}</code>
      </div>
      <div class="bd-grid">${bars}</div>
      ${qs}${wn}
      <div class="triage-bar">
        <span class="muted" style="font-size:12px;">Status: <strong>${escapeHtml(ins.review_status)}</strong></span>
        <input class="triage-input" type="text" placeholder="Verification rationale..." />
        <button class="btn-triage btn-mon" data-dec="monitoring">Monitoring</button>
        <button class="btn-triage btn-res" data-dec="resolved">Resolved</button>
        <button class="btn-triage btn-nf" data-dec="not_faulty">Not really faulty</button>
        <button class="btn-triage btn-esc" data-dec="escalated">Escalate</button>
      </div>`;

    card.querySelector(".btn-ask-ins").onclick = () => askBot({ insight_id: ins.id });
    card.querySelectorAll(".triage-bar button").forEach((btn) => {
      btn.onclick = async () => {
        const rationale = card.querySelector(".triage-input").value.trim();
        await api(`/api/insights/${encodeURIComponent(ins.id)}/review`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            decision: btn.dataset.dec,
            reviewer: "risk_analyst",
            rationale: rationale || `Triaged as ${btn.dataset.dec}`,
          }),
        });
        await loadState();
      };
    });
    el.appendChild(card);
  }
}

function renderTimelineChart() {
  const canvas = document.getElementById("timelineChart");
  if (!canvas) return;
  const rect = canvas.parentElement.getBoundingClientRect();
  canvas.width = Math.max(260, Math.floor(rect.width - 32));
  const ctx = canvas.getContext("2d");
  const w = canvas.width;
  const h = canvas.height;
  ctx.clearRect(0, 0, w, h);

  const tl = state.timeline;
  const padL = 32, padR = 14, padT = 14, padB = 24;
  const plotW = w - padL - padR;
  const plotH = h - padT - padB;
  const yFor = (v) => padT + plotH * (1 - v);

  // Horizontal reference lines (100, 50, threshold)
  [
    [1.0, "rgba(255,255,255,0.1)", "100"],
    [0.65, "#f59e0b", "65"],
    [0.5, "rgba(255,255,255,0.1)", "50"],
  ].forEach(([val, col, lbl]) => {
    const y = yFor(val);
    ctx.save();
    if (val === 0.65) ctx.setLineDash([4, 4]);
    ctx.strokeStyle = col;
    ctx.beginPath();
    ctx.moveTo(padL, y);
    ctx.lineTo(w - padR, y);
    ctx.stroke();
    ctx.fillStyle = "#7e9188";
    ctx.font = "10px sans-serif";
    ctx.fillText(lbl, 4, y + 3);
    ctx.restore();
  });

  if (!tl.length) return;
  const maxStep = Math.max(1, tl.length - 1);

  ctx.beginPath();
  tl.forEach((pt, idx) => {
    const x = padL + (tl.length === 1 ? plotW / 2 : (idx / maxStep) * plotW);
    const y = yFor(pt.peak_confidence || 0);
    if (idx === 0) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
  });
  ctx.strokeStyle = "#34d399";
  ctx.lineWidth = 2;
  ctx.stroke();

  tl.forEach((pt, idx) => {
    const x = padL + (tl.length === 1 ? plotW / 2 : (idx / maxStep) * plotW);
    const y = yFor(pt.peak_confidence || 0);
    ctx.beginPath();
    ctx.arc(x, y, 3.5, 0, Math.PI * 2);
    ctx.fillStyle = pt.emerging_count > 0 ? "#ef4444" : pt.ambiguous_count > 0 ? "#f59e0b" : "#34d399";
    ctx.fill();
    ctx.fillStyle = "#7e9188";
    ctx.font = "10px sans-serif";
    ctx.textAlign = "center";
    ctx.fillText(`D${pt.day}`, x, h - 6);
  });
}

async function loadRecordsPage() {
  const p = state.recordsPage;
  const params = new URLSearchParams({
    offset: String(p.offset),
    limit: String(p.limit),
    artifact_type: p.type,
  });
  if (p.entityId) params.set("entity_id", p.entityId);
  if (p.search) params.set("search", p.search);
  const data = await api(`/api/records?${params.toString()}`);
  p.total = data.total;

  document.getElementById("clearEntityFilterBtn").classList.toggle("hidden", !p.entityId);
  document.getElementById("recordsCountLabel").textContent =
    `${data.total.toLocaleString()} record(s)` + (p.entityId ? ` for entity ${p.entityId}` : "");
  document.getElementById("pageLabel").textContent =
    `Page ${Math.floor(p.offset / p.limit) + 1} / ${Math.max(1, Math.ceil(data.total / p.limit))}`;

  if (!data.records.length) {
    document.getElementById("recordsTableWrap").innerHTML = `<div class="empty-center">No matching records found.</div>`;
    return;
  }
  const rows = data.records
    .map(
      (r) => `<tr>
      <td class="mono">${escapeHtml(r.id)}</td>
      <td>${escapeHtml(r.type)}</td>
      <td>Day ${r.day}</td>
      <td>${r.severity}</td>
      <td>${escapeHtml(r.app || "-")}</td>
      <td>${escapeHtml(r.control || "-")}</td>
      <td>${escapeHtml(r.text)}</td>
    </tr>`
    )
    .join("");
  document.getElementById("recordsTableWrap").innerHTML = `
    <table>
      <thead><tr><th>ID</th><th>Type</th><th>Day</th><th>Sev</th><th>App</th><th>Control</th><th>Observation</th></tr></thead>
      <tbody>${rows}</tbody>
    </table>`;
}

async function loadAuditLog() {
  const data = await api("/api/audit?limit=100");
  document.getElementById("auditVerifyMsg").textContent = data.verification.message;
  const entries = (data.entries || []).slice().reverse();
  if (!entries.length) {
    document.getElementById("auditTableWrap").innerHTML = `<div class="muted">No audit entries yet.</div>`;
    return;
  }
  document.getElementById("auditTableWrap").innerHTML = `
    <table>
      <thead><tr><th>Seq</th><th>Day</th><th>Event</th><th>Actor</th><th>SHA-256</th></tr></thead>
      <tbody>${entries
        .map(
          (e) => `<tr><td>${e.seq}</td><td>${e.day ?? "-"}</td><td class="mono">${escapeHtml(e.event_type)}</td><td>${escapeHtml(e.actor)}</td><td class="mono">${escapeHtml(e.hash.slice(0, 14))}…</td></tr>`
        )
        .join("")}</tbody>
    </table>`;
}

async function loadReviewJournal() {
  const data = await api("/api/reviews");
  const rows = data.reviews || [];
  if (!rows.length) {
    document.getElementById("journalTableWrap").innerHTML = `<div class="empty-center">No human triage actions recorded yet.</div>`;
    return;
  }
  document.getElementById("journalTableWrap").innerHTML = `
    <table>
      <thead><tr><th>Insight</th><th>Risk</th><th>Day</th><th>Disposition</th><th>Reviewer</th><th>Rationale</th></tr></thead>
      <tbody>${rows
        .map(
          (r) => `<tr><td class="mono">${escapeHtml(r.insight_id)}</td><td>${escapeHtml(r.risk)}</td><td>Day ${r.day}</td><td><strong>${escapeHtml(r.decision)}</strong></td><td>${escapeHtml(r.reviewer)}</td><td>${escapeHtml(r.rationale)}</td></tr>`
        )
        .join("")}</tbody>
    </table>`;
}

async function askBot(opts) {
  document.getElementById("botDrawer").classList.remove("hidden");
  const box = document.getElementById("botMessages");
  if (opts.question) {
    const u = document.createElement("div");
    u.className = "bot-msg user";
    u.textContent = opts.question;
    box.appendChild(u);
  }
  const res = await api("/api/bot/explain", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ...opts, day: state.day }),
  });
  const m = document.createElement("div");
  m.className = "bot-msg";
  const steps = (res.guidance_steps || []).map((s) => `<li>${escapeHtml(s)}</li>`).join("");
  m.innerHTML = `
    <div style="font-weight:700;margin-bottom:4px;color:#6ee7b7;">${escapeHtml(res.title)}</div>
    <div>${escapeHtml(res.summary)}</div>
    ${steps ? `<ul class="bot-steps">${steps}</ul>` : ""}
    <div class="muted" style="margin-top:6px;font-size:11px;">Suggested triage: <strong>${escapeHtml(res.recommended_triage)}</strong></div>`;
  box.appendChild(m);
  box.scrollTop = box.scrollHeight;
}

// Navigation & Events
document.querySelectorAll(".nav-item").forEach((b) => {
  b.onclick = () => switchPage(b.dataset.page);
});
document.getElementById("exploreMapBtn").onclick = () => switchPage("map");
document.getElementById("goInboxBtn").onclick = () => switchPage("inbox");

document.getElementById("nextDayBtn").onclick = async () => applyDayState(await api("/api/replay/step", { method: "POST" }));
document.getElementById("prevDayBtn").onclick = async () => {
  const prev = Math.max(0, state.day - 1);
  applyDayState(await api(`/api/replay/seek/${prev}`, { method: "POST" }));
};
document.getElementById("runAllBtn").onclick = async () => applyDayState(await api("/api/replay/run-all", { method: "POST" }));
document.getElementById("daySlider").oninput = async (e) => applyDayState(await api(`/api/replay/seek/${e.target.value}`, { method: "POST" }));

document.getElementById("playBtn").onclick = () => {
  if (state.playing) {
    state.playing = false;
    document.getElementById("playBtn").textContent = "▶ Replay";
    clearInterval(state.playTimer);
    return;
  }
  state.playing = true;
  document.getElementById("playBtn").textContent = "❚❚ Pause";
  state.playTimer = setInterval(async () => {
    if (state.day >= state.maxDay) {
      state.playing = false;
      document.getElementById("playBtn").textContent = "▶ Replay";
      clearInterval(state.playTimer);
      return;
    }
    applyDayState(await api("/api/replay/step", { method: "POST" }));
  }, 850);
};

document.getElementById("seedFileInput").onchange = async (e) => {
  const file = e.target.files[0];
  if (!file) return;
  const fd = new FormData();
  fd.append("file", file);
  await api("/api/seed/upload", { method: "POST", body: fd });
  await loadState();
  e.target.value = "";
};

document.getElementById("injectNoiseBtn").onclick = async () => {
  const res = await api("/api/noise/inject", { method: "POST" });
  applyDayState(res.state);
};

document.querySelectorAll(".fpill").forEach((p) => {
  p.onclick = () => {
    document.querySelectorAll(".fpill").forEach((x) => x.classList.remove("active"));
    p.classList.add("active");
    state.filter = p.dataset.filter;
    renderInbox();
  };
});

document.getElementById("overviewGraphCanvas").onclick = (e) => handleCanvasClick("overviewGraphCanvas", state.nodeBoxes, e);
document.getElementById("fullGraphCanvas").onclick = (e) => handleCanvasClick("fullGraphCanvas", state.fullNodeBoxes, e);
document.getElementById("mapSearchInput").oninput = () => drawEntityMap("fullGraphCanvas", state.abstractMap, true);

document.getElementById("closeEntityModalBtn").onclick = () => document.getElementById("entityModalBackdrop").classList.add("hidden");
document.getElementById("entityModalBackdrop").onclick = (e) => {
  if (e.target.id === "entityModalBackdrop") document.getElementById("entityModalBackdrop").classList.add("hidden");
};
document.getElementById("modalViewObsBtn").onclick = () => {
  document.getElementById("entityModalBackdrop").classList.add("hidden");
  state.recordsPage.entityId = state.selectedEntityId;
  state.recordsPage.offset = 0;
  switchPage("records");
};
document.getElementById("modalAskBotBtn").onclick = () => {
  document.getElementById("entityModalBackdrop").classList.add("hidden");
  askBot({ entity_id: state.selectedEntityId });
};

document.getElementById("toggleBotBtn").onclick = () => document.getElementById("botDrawer").classList.toggle("hidden");
document.getElementById("closeBotBtn").onclick = () => document.getElementById("botDrawer").classList.add("hidden");
document.getElementById("botForm").onsubmit = async (e) => {
  e.preventDefault();
  const q = document.getElementById("botInput").value.trim();
  if (!q) return;
  document.getElementById("botInput").value = "";
  await askBot({ question: q });
};

document.getElementById("recSearchInput").oninput = (e) => {
  state.recordsPage.search = e.target.value;
  state.recordsPage.offset = 0;
  loadRecordsPage();
};
document.getElementById("recTypeFilter").onchange = (e) => {
  state.recordsPage.type = e.target.value;
  state.recordsPage.offset = 0;
  loadRecordsPage();
};
document.getElementById("clearEntityFilterBtn").onclick = () => {
  state.recordsPage.entityId = null;
  state.recordsPage.offset = 0;
  loadRecordsPage();
};
document.getElementById("prevPageBtn").onclick = () => {
  state.recordsPage.offset = Math.max(0, state.recordsPage.offset - state.recordsPage.limit);
  loadRecordsPage();
};
document.getElementById("nextPageBtn").onclick = () => {
  if (state.recordsPage.offset + state.recordsPage.limit < state.recordsPage.total) {
    state.recordsPage.offset += state.recordsPage.limit;
    loadRecordsPage();
  }
};

document.getElementById("verifyAuditBtn").onclick = loadAuditLog;
document.getElementById("runEvalBtn").onclick = async () => {
  const rep = await api("/api/eval");
  if (!rep.results || !rep.results.length) {
    document.getElementById("evalSummaryMsg").textContent = rep.message || "No ground truth seeded.";
    return;
  }
  document.getElementById("evalSummaryMsg").textContent =
    `${rep.passed}/${rep.total_scenarios} PASSED (${(rep.pass_rate * 100).toFixed(0)}%) · False alerts: ${rep.false_alerts}`;
  document.getElementById("evalTableWrap").innerHTML = `
    <table>
      <thead><tr><th>Scenario</th><th>Expected</th><th>Window</th><th>Detected</th><th>Pass</th><th>Reason</th></tr></thead>
      <tbody>${rep.results
        .map(
          (r) => `<tr><td class="mono">${escapeHtml(r.scenario_id)}</td><td>${escapeHtml(r.expected_status)}</td><td>[${r.acceptable_window[0]},${r.acceptable_window[1]}]</td><td>${r.detected_day ?? "-"}</td><td>${r.pass ? "PASS" : "FAIL"}</td><td>${escapeHtml(r.reason)}</td></tr>`
        )
        .join("")}</tbody>
    </table>`;
};

window.addEventListener("resize", () => {
  drawEntityMap("overviewGraphCanvas", state.abstractMap, false);
  if (state.page === "map") drawEntityMap("fullGraphCanvas", state.abstractMap, true);
  renderTimelineChart();
});

loadState().catch((err) => console.error("Risk Radar init error:", err));
