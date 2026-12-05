// Data Explorer: source records visible as of the viewed day, and dataset management.
import { actions, endpoints } from "../api.js";
import { $, html, mount, raw } from "../ui/dom.js";
import { icon } from "../ui/icons.js";
import { bytes, int, score } from "../ui/format.js";
import { chip, emptyState, errorState, severityBars, skeletonRows } from "../ui/components.js";
import { confirmDialog, toast } from "../ui/overlay.js";
import { debounce, entityIndex, pageHeader } from "./common.js";
import { openRecord } from "./shared.js";

const LIMIT = 50;
const LINKS = ["app", "process", "control", "objective", "bu", "failure_mode", "risk_theme"];
let facetCache = { key: "", types: [] };

function filtersFrom(params) {
  return { q: params.get("q") || "", entity: params.get("entity") || "", type: params.get("type") || "", page: Number(params.get("page") || 0) };
}

async function typeFacets(ctx) {
  const key = `${ctx.viewed}:${ctx.payload.total_records}:${ctx.horizon}`;
  if (facetCache.key !== key) {
    const res = await endpoints.records({ day: ctx.viewed, limit: 500 });
    const counts = {};
    res.records.forEach((r) => { counts[r.type] = (counts[r.type] || 0) + 1; });
    facetCache = { key, types: Object.entries(counts).sort((a, b) => b[1] - a[1]), sampled: res.total > res.records.length };
  }
  return facetCache;
}

function recordsView(ctx, f, idx) {
  const ents = [...idx.values()].sort((a, b) => (a.label || a.id).localeCompare(b.label || b.id));
  return html`<div class="panel">
    <div class="filterbar">
      <div class="input-group grow">${raw(icon("search"))}<input class="input" id="rec-q" type="search" placeholder="Search text, record ID or application" value="${f.q}" data-search aria-label="Search records"></div>
      <select class="select" id="rec-type" aria-label="Signal type"><option value="">All types</option></select>
      <select class="select" id="rec-entity" aria-label="Entity"><option value="">All entities</option>${ents.map((n) => html`<option value="${n.id}" ${n.id === f.entity ? raw("selected") : ""}>${n.label || n.id}</option>`)}</select>
      <button class="btn btn--ghost btn--sm" id="rec-clear" ${f.q || f.type || f.entity ? "" : raw("disabled")}>Clear</button>
    </div>
    <div id="rec-table">${skeletonRows(10)}</div>
  </div>`;
}

function recordsTable(ctx, res, f) {
  if (!res.records.length) return emptyState({ title: "No records match", body: `Searching records visible as of Day ${ctx.viewed}.`, iconName: "search" });
  const from = f.page * LIMIT;
  return html`<div class="table-wrap"><table class="table table--records">
    <thead><tr><th>Day</th><th>Record</th><th>Type</th><th>Severity</th><th>Linked entities</th><th>Observation</th><th>Quality</th></tr></thead>
    <tbody>${res.records.map((r) => html`<tr tabindex="0" data-record="${r.id}">
      <td class="t-num">${r.day}</td>
      <td class="t-mono nowrap">${r.id}</td>
      <td>${chip(r.type)}</td>
      <td><span class="row gap-3">${severityBars(r.severity)}<span class="t-num t-3">${score(r.severity)}</span></span></td>
      <td><div class="cell-ents">${LINKS.filter((k) => r[k]).map((k) => html`<span class="chip chip--mono">${r[k]}</span>`)}</div></td>
      <td class="cell-text">${r.text}</td>
      <td class="nowrap">${r.delayed ? html`<span class="flag" title="Observed later than it occurred">Delayed</span>` : ""}${r.completeness < 1 ? html`<span class="flag" title="Completeness ${score(r.completeness)}">Partial ${score(r.completeness)}</span>` : ""}${r.contradicts ? html`<span class="flag" title="Contradicts ${r.contradicts}">Contradicts</span>` : ""}</td>
    </tr>`)}</tbody></table></div>
    <div class="pager"><span class="t-meta t-num">${int(from + 1)}–${int(from + res.records.length)} of ${int(res.total)} records visible as of Day ${ctx.viewed}</span>
      <button class="btn btn--secondary btn--sm ml-auto" data-page="${f.page - 1}" ${f.page ? "" : raw("disabled")}>${raw(icon("prev"))}Previous</button>
      <button class="btn btn--secondary btn--sm" data-page="${f.page + 1}" ${from + res.records.length < res.total ? "" : raw("disabled")}>Next${raw(icon("next"))}</button></div>`;
}

function datasetCard(d) {
  return html`<article class="ds-card${d.active ? " ds-card--active" : ""}${d.compatible ? "" : " ds-card--bad"}">
    <header class="row gap-3"><span class="ds-card__icon">${raw(icon(d.kind === "file" || d.kind === "zip" ? "data" : "dataset"))}</span>
      <div class="stack grow"><h3 class="t-title truncate">${d.name}</h3><span class="t-meta t-mono truncate">${d.path}</span></div>
      ${d.active ? html`<span class="chip chip--active">Active</span>` : ""}</header>
    <dl class="kv kv--compact">
      <dt>Format</dt><dd>${d.kind.replace(/_/g, " ")} · ${d.file_count} file${d.file_count === 1 ? "" : "s"}</dd>
      <dt>Size</dt><dd class="t-num">${bytes(d.size_bytes)}</dd>
      <dt>Modified</dt><dd class="t-num">${(d.modified || "").slice(0, 16).replace("T", " ")}</dd>
      ${d.last_loaded ? html`<dt>Last load</dt><dd class="t-num">${int(d.last_loaded.records_loaded)} records · ${int(d.last_loaded.entities_loaded)} entities · ${d.last_loaded.max_day} days</dd>` : ""}
      ${d.uploaded_by ? html`<dt>Uploaded by</dt><dd>${d.uploaded_by}</dd>` : ""}
      ${d.adapter ? html`<dt>Parsed as</dt><dd>${d.adapter === "challenge_folder" ? "Multi-feed challenge set (baselines learned from the data)" : "Flat records file"}</dd>` : ""}
      <dt>Labels</dt><dd>${d.evaluation_labels_available ? "Evaluation labels present (Evaluation Lab only)" : "None"}</dd>
    </dl>
    ${d.issues?.length ? html`<ul class="issues">${d.issues.map((i) => html`<li>${raw(icon("alert"))}${i}</li>`)}</ul>` : ""}
    <footer class="row gap-3">
      <button class="btn btn--secondary btn--sm" data-load="${d.id}" data-run="false" ${d.compatible ? "" : raw("disabled")}>Load</button>
      <button class="btn btn--primary btn--sm" data-load="${d.id}" data-run="true" ${d.compatible ? "" : raw("disabled")}>${raw(icon("play"))}Load &amp; replay all days</button>
      ${d.kind === "stored" ? html`<button class="btn btn--ghost btn--sm btn--icon ml-auto" data-delete="${d.id}" data-name="${d.name}" title="Delete from the dataset library" aria-label="Delete ${d.name}">${raw(icon("close"))}</button>` : ""}
    </footer>
  </article>`;
}

/** Runs generate_dataset_cli.py on the server; the new folder is then discovered like any other dataset. */
function generateCard() {
  return html`<article class="ds-card">
    <header class="row gap-3"><span class="ds-card__icon">${raw(icon("layers"))}</span>
      <div class="stack grow"><h3 class="t-title">Generate a synthetic dataset</h3><span class="t-meta">Runs <span class="t-mono">generate_dataset_cli.py</span>: a full 90-day challenge folder, quality-checked, with labels kept apart for the Evaluation Lab.</span></div></header>
    <div class="stack gap-3">
      <label class="t-meta" for="gen-seed">Seed (blank = new random seed; the same seed reproduces the same dataset)</label>
      <input id="gen-seed" class="input" type="number" min="0" step="1" placeholder="Random">
      <label class="t-meta" for="gen-scenario">Scenario</label>
      <select id="gen-scenario" class="select"><option value="random">Random (risk or no risk, drawn from the seed)</option><option value="risk">Emerging risk</option><option value="null">No emerging risk (baseline and decoys)</option></select>
    </div>
    <footer><button type="button" class="btn btn--primary" data-generate>${raw(icon("play"))}Generate dataset</button></footer>
  </article>`;
}

function generatedResult(r) {
  return html`<section class="panel mt-6"><header class="panel__header"><div class="stack"><h3 class="panel__title">Generated ${r.name}</h3><p class="panel__subtitle">Discovered as <span class="t-mono">${r.dataset_id}</span>. The scenario below is shown for the demo log only; the engine sees just the records.</p></div>
    <div class="panel__actions row gap-3">${Object.entries(r.downloads || {}).map(([k, url]) => html`<a class="btn btn--ghost btn--sm" href="${url}" download>${k === "zip" ? "Download ZIP" : "Download flat CSV"}</a>`)}
      <button class="btn btn--secondary btn--sm" data-load="${r.dataset_id}" data-run="false">Load</button><button class="btn btn--primary btn--sm" data-load="${r.dataset_id}" data-run="true">${raw(icon("play"))}Load &amp; replay</button></div></header>
    <div class="panel__body"><dl class="kv kv--compact">
      <dt>Seed</dt><dd class="t-mono">${r.seed}</dd>
      <dt>Scenario</dt><dd>${r.risk_present ? `Emerging risk on ${r.risk_service} from Day ${r.risk_start_day}, strength ${r.signal_strength}` : "No emerging risk"}</dd>
      <dt>Variation</dt><dd>${r.decoy_count} decoy bursts · ${r.drop_domains.length ? `missing source: ${r.drop_domains.join(", ")}` : "all sources present"}</dd>
      <dt>Volume</dt><dd>${int(r.raw_rows)} raw rows → ${int(r.signal_records)} signal records over ${r.days} days</dd>
      <dt>Quality checks</dt><dd>${r.qa_pass ? "All checks passed" : `Failed: ${r.qa_issues.join("; ")}`}</dd>
    </dl></div></section>`;
}

async function renderDatasets(root, ctx) {
  const host = $("#ds-host", root);
  try {
    const res = await endpoints.datasets();
    mount(host, html`<div class="banner banner--info mb-6">${raw(icon("info"))}<span>Loading a dataset replaces the active one: records, graph, assessments and reviewer decisions are reset and the replay restarts. Uploads are kept in the ${res.database === "postgresql" ? "PostgreSQL" : "local"} dataset library and every value is recomputed from their source files. Evaluation labels are kept apart and only used by the Evaluation Lab.</span></div>
      <div class="ds-grid">${res.datasets.map(datasetCard)}
        <label class="ds-card ds-card--upload" tabindex="0"><input type="file" id="ds-upload" accept=".csv,.json,.jsonl,.ndjson,.txt,.zip" multiple hidden>
          ${raw(icon("dataset"))}<span class="t-title">Upload a dataset</span><span class="t-meta">Select <b>all CSV files</b> of a dataset at once (services, relationships, service_telemetry, incidents, …), a ZIP of them, or a single records file (CSV, JSON, JSONL). Baselines, signals and scores are computed from what you upload.</span></label>
        ${generateCard()}
      </div>
      <div id="ds-generated"></div>`);
  } catch (err) {
    mount(host, errorState({ title: "Could not list datasets", body: err.message, retry: true }));
  }
}

export default {
  async render(root, ctx) {
    const tab = ctx.params.get("tab") === "datasets" || !ctx.maxDay ? "datasets" : "records";
    const f = filtersFrom(ctx.params);
    const idx = entityIndex(ctx.payload);
    mount(root, html`<div class="page">
      ${pageHeader({
        overline: tab === "records" ? `Visible as of Day ${ctx.viewed}` : `Active · ${ctx.payload.dataset_label || ctx.payload.dataset_name || "none"}`,
        title: "Data Explorer",
        subtitle: "Every source record behind the assessments, and the datasets the engine can replay.",
        actions: html`<label class="btn btn--primary" tabindex="0"><input type="file" id="ds-upload-header" accept=".csv,.json,.jsonl,.ndjson,.txt,.zip" multiple hidden>${raw(icon("dataset"))}Upload CSV / Dataset</label>`,
      })}
      <div class="tabs mb-6" role="tablist"><a role="tab" class="tab-link" href="${ctx.href("data")}" aria-selected="${String(tab === "records")}">Records</a><a role="tab" class="tab-link" href="${ctx.href("data", null, { tab: "datasets" })}" aria-selected="${String(tab === "datasets")}">Datasets</a></div>
      ${tab === "records" ? recordsView(ctx, f, idx) : html`<div id="ds-host">${skeletonRows(6)}</div>`}
    </div>`);

    const setParams = (patch) => {
      Object.assign(f, patch);
      const params = { q: f.q, entity: f.entity, type: f.type, page: f.page || undefined };
      history.replaceState(null, "", ctx.href("data", null, params));
      loadRecords();
    };

    let seq = 0;
    const loadRecords = async () => {
      const my = ++seq;
      const host = $("#rec-table", root);
      if (!host) return;
      host.setAttribute("aria-busy", "true");
      try {
        const res = await endpoints.records({ day: ctx.viewed, search: f.q || undefined, entity_id: f.entity || undefined, artifact_type: f.type || undefined, offset: f.page * LIMIT, limit: LIMIT });
        if (my === seq) mount(host, recordsTable(ctx, res, f));
      } catch (err) {
        if (my === seq) mount(host, errorState({ title: "Could not load records", body: err.message, retry: true }));
      }
      host.removeAttribute("aria-busy");
      $("#rec-clear", root)?.toggleAttribute("disabled", !(f.q || f.type || f.entity));
    };

    if (tab === "records") {
      loadRecords();
      typeFacets(ctx).then((fc) => {
        const sel = $("#rec-type", root);
        if (!sel) return;
        sel.insertAdjacentHTML("beforeend", String(html`${fc.types.map(([t, n]) => html`<option value="${t}" ${t === f.type ? raw("selected") : ""}>${t.replace(/_/g, " ")} (${fc.sampled ? "≥" : ""}${n})</option>`)}`));
      }).catch(() => {});
    } else renderDatasets(root, ctx);

    const search = debounce((v) => setParams({ q: v, page: 0 }), 250);
    root.addEventListener("input", (e) => { if (e.target.id === "rec-q") search(e.target.value.trim()); });
    root.addEventListener("change", async (e) => {
      if (e.target.id === "rec-type") setParams({ type: e.target.value, page: 0 });
      if (e.target.id === "rec-entity") setParams({ entity: e.target.value, page: 0 });
      if ((e.target.id === "ds-upload" || e.target.id === "ds-upload-header") && e.target.files.length) {
        const files = Array.from(e.target.files);
        const total = files.reduce((n, f) => n + f.size, 0);
        const label = files.length === 1 ? `“${files[0].name}”` : `${files.length} files`;
        const ok = await confirmDialog({ title: `Load ${label}?`, body: html`<p>The active dataset (<b>${ctx.payload.dataset_label || ctx.payload.dataset_name}</b>) is replaced and ${bytes(total)} of data are parsed and replayed. Reviewer decisions for the current dataset are cleared.</p>${files.length > 1 ? html`<ul class="t-meta t-mono">${files.map((f) => html`<li>${f.name}</li>`)}</ul>` : ""}`, confirm: "Upload and replay" });
        if (!ok) { e.target.value = ""; return; }
        toast(`Uploading ${label}…`);
        try {
          const r = await actions.upload(files, true);
          const ps = r.parse_summary || {};
          const types = Object.entries(ps.records_by_type || {}).map(([t, n]) => `${n} ${t.replace(/_/g, " ")}`).join(", ");
          toast(`${r.message} ${int(r.records_loaded)} evidence records over ${r.max_day} days${types ? ` (${types})` : ""}.`, { tone: "success", timeout: 9000 });
          await ctx.reload({ followHorizon: true });
        } catch (err) { toast(`Upload failed: ${err.message}`, { tone: "error", timeout: 10000 }); e.target.value = ""; }
      }
    });
    root.addEventListener("click", async (e) => {
      if (e.target.closest("#rec-clear")) { const q = $("#rec-q", root); q.value = ""; $("#rec-type", root).value = ""; $("#rec-entity", root).value = ""; return setParams({ q: "", type: "", entity: "", page: 0 }); }
      const pg = e.target.closest("[data-page]");
      if (pg) return setParams({ page: Number(pg.dataset.page) });
      const row = e.target.closest("tr[data-record]");
      if (row) return openRecord(row.dataset.record, ctx);
      const del = e.target.closest("[data-delete]");
      if (del) {
        const ok = await confirmDialog({ title: `Delete “${del.dataset.name}”?`, body: html`<p>The uploaded files and extracted records are removed from the dataset library. The dataset currently loaded in the engine is not affected.</p>`, confirm: "Delete", danger: true });
        if (!ok) return;
        try { const r = await actions.deleteDataset(del.dataset.delete); toast(r.message, { tone: "success" }); renderDatasets(root, ctx); }
        catch (err) { toast(`Could not delete: ${err.message}`, { tone: "error" }); }
        return;
      }
      const gen = e.target.closest("[data-generate]");
      if (gen) {
        const seedRaw = $("#gen-seed", root)?.value.trim();
        const body = { scenario: $("#gen-scenario", root)?.value || "random" };
        if (seedRaw) body.seed = Number(seedRaw);
        gen.disabled = true;
        gen.innerHTML = '<span class="spinner"></span>Generating…';
        try {
          const r = await actions.generateDataset(body);
          toast(`Generated ${r.name} (seed ${r.seed}): ${int(r.signal_records)} signal records.`, { tone: r.qa_pass ? "success" : "warning" });
          await renderDatasets(root, ctx);
          const out = $("#ds-generated", root);
          if (out) mount(out, generatedResult(r));
        } catch (err) {
          toast(`Could not generate: ${err.message}`, { tone: "error", timeout: 8000 });
          gen.disabled = false;
          gen.innerHTML = "Generate dataset";
        }
        return;
      }
      const ld = e.target.closest("[data-load]");
      if (ld) {
        const runAll = ld.dataset.run === "true";
        const ok = await confirmDialog({ title: `Load ${ld.dataset.load}?`, body: html`<p>This replaces <b>${ctx.payload.dataset_name || "the active dataset"}</b>. Records, graph, assessments and reviewer decisions are reset${runAll ? " and every day is replayed" : "; the replay clock starts at Day 0"}.</p>`, confirm: runAll ? "Load and replay" : "Load dataset" });
        if (!ok) return;
        root.querySelectorAll("[data-load]").forEach((b) => { b.disabled = true; });
        ld.innerHTML = '<span class="spinner"></span>Loading…';
        try {
          const r = await actions.selectDataset(ld.dataset.load, runAll);
          toast(`${r.message} ${int(r.records_loaded)} records · ${r.max_day} days.`, { tone: "success" });
          await ctx.reload({ followHorizon: true });
        } catch (err) {
          const issues = err.detail?.issues ? ` ${err.detail.issues.join("; ")}` : "";
          toast(`Could not load: ${err.message}${issues}`, { tone: "error", timeout: 8000 });
          renderDatasets(root, ctx);
        }
      }
    });
    root.addEventListener("keydown", (e) => { const row = e.target.closest("tr[data-record]"); if (row && e.key === "Enter") openRecord(row.dataset.record, ctx); });
    return null;
  },
};
