// Risk Inbox: triage queue for the viewed day (list + preview). Selection lives in the URL (#/inbox/<insight>).
import { $, $$, html, mount, raw } from "../ui/dom.js";
import { icon } from "../ui/icons.js";
import { byPriority, score, statusMeta, STATUS } from "../ui/format.js";
import { contributions, emptyState, errorState, meter, panel, reviewBadge, skeletonRows, statusBadge, chip } from "../ui/components.js";
import { loadHistory } from "../store.js";
import { asOf, entityIndex, entityName, notStarted, pluralize } from "./common.js";

const filters = { status: "raised", review: "all", q: "" };
let view = null; // { day, generation-like key }

const STATUS_FILTERS = [
  ["raised", "Raised"], ["emerging", "Emerging"], ["ambiguous", "Ambiguous"], ["unknown_pattern", "Novel"], ["none", "Not raised"], ["all", "All"],
];

function matches(i) {
  if (filters.status === "raised" && i.status === "none") return false;
  if (!["raised", "all"].includes(filters.status) && i.status !== filters.status) return false;
  const pending = !i.review_status || i.review_status === "pending";
  if (filters.review === "pending" && !pending) return false;
  if (filters.review === "reviewed" && pending) return false;
  if (filters.q) {
    const q = filters.q.toLowerCase();
    const hay = [i.risk, i.id, i.hypothesis_id, i.cluster_id, ...(i.entities || [])].join(" ").toLowerCase();
    if (!hay.includes(q)) return false;
  }
  return true;
}

function countFor(list, key) {
  if (key === "all") return list.length;
  if (key === "raised") return list.filter((i) => i.status !== "none").length;
  return list.filter((i) => i.status === key).length;
}

function item(i, ctx, selected) {
  const m = statusMeta(i.status);
  return html`<li><a class="inbox-item${selected ? " is-selected" : ""}" href="${ctx.href("inbox", i.id)}" data-id="${i.id}" ${selected ? raw('aria-current="true"') : ""}>
    <span class="inbox-item__rail hyp-row__rail--${m.tone}"></span>
    <span class="inbox-item__top">${statusBadge(i.status)}<span class="inbox-item__score t-num">${score(i.confidence)}</span></span>
    <span class="inbox-item__title">${i.risk}</span>
    <span class="inbox-item__meta"><span class="t-mono">${i.hypothesis_id || i.cluster_id}</span><span>${pluralize(i.evidence_count, "signal")}</span></span>
    <span class="inbox-item__foot">${reviewBadge(i.review_status, { retrospective: i.review_retrospective, basis: i.review_basis })}${i.novelty ? chip("Novel structure") : ""}${i.citation_verified ? "" : chip("Citations unverified")}</span>
  </a></li>`;
}

function renderList(root, ctx) {
  const all = [...(ctx.payload.insights || [])].sort(byPriority);
  const list = all.filter(matches);
  mount($("#inbox-list", root), list.length
    ? html`<ul class="inbox-items" role="list">${list.map((i) => item(i, ctx, i.id === view.selected))}</ul>`
    : emptyState({ title: "Nothing matches these filters", body: all.length ? `${all.length} hypotheses on this day — adjust the filters.` : "No hypotheses were assessed on this day.", iconName: "filter" }));
  $$("#inbox-status button", root).forEach((b) => {
    b.setAttribute("aria-pressed", String(b.dataset.status === filters.status));
    b.querySelector(".count").textContent = countFor(all, b.dataset.status);
  });
  $("#inbox-count", root).textContent = `${list.length} of ${all.length}`;
  return list;
}

async function renderPreview(root, ctx, insight) {
  const host = $("#inbox-preview", root);
  if (!insight) {
    mount(host, emptyState({ title: "Select a hypothesis", body: "Use ↑/↓ or J/K to move through the queue, Enter to open the full investigation.", iconName: "inbox" }));
    return;
  }
  const idx = entityIndex(ctx.payload);
  mount(host, html`<div class="preview">
    <header class="preview__head">
      <div class="row gap-4 wrap">${statusBadge(insight.status)}${reviewBadge(insight.review_status, { retrospective: insight.review_retrospective, basis: insight.review_basis })}<span class="chip chip--mono">${insight.hypothesis_id}</span></div>
      <h2 class="t-h2">${insight.risk}</h2>
      <p class="t-meta">${insight.detection_window}</p>
      <div class="row gap-4 mt-3">
        <a class="btn btn--primary" href="${ctx.href("investigate", insight.id)}" data-open>${raw(icon("investigate"))}Open investigation</a>
        <a class="btn btn--secondary" href="${ctx.href("graph", null, { focus: insight.id })}">${raw(icon("graph"))}Show in graph</a>
      </div>
    </header>
    <div class="preview__body">
      <section class="preview__score" id="pv-score">${skeletonRows(3)}</section>
      <section><h3 class="t-overline mb-3">Why it matters</h3><p class="t-body">${insight.why_it_matters}</p></section>
      ${insight.suggested_next_step ? html`<section class="callout"><h3 class="t-overline mb-2">Suggested next step</h3><p class="t-dense">${insight.suggested_next_step}</p></section>` : ""}
      ${(insight.counter_evidence || []).length || (insight.open_questions || []).length ? html`<section class="ws-cols-2">
        <div><h3 class="t-overline mb-3">Counter-evidence</h3>${(insight.counter_evidence || []).length ? html`<ul class="bullets">${insight.counter_evidence.map((c) => html`<li>${c}</li>`)}</ul>` : html`<p class="t-meta">None recorded.</p>`}</div>
        <div><h3 class="t-overline mb-3">Open questions</h3>${(insight.open_questions || []).length ? html`<ul class="bullets">${insight.open_questions.map((c) => html`<li>${c}</li>`)}</ul>` : html`<p class="t-meta">None recorded.</p>`}</div>
      </section>` : ""}
      <section><h3 class="t-overline mb-3">Entities involved</h3><div class="row wrap gap-3">${(insight.entities || []).map((e) => html`<a class="chip chip--interactive" href="${ctx.href("graph", e)}">${entityName(idx, e)}</a>`)}</div></section>
      <section><h3 class="t-overline mb-3">Most recent evidence</h3>
        <ul class="evlist">${[...(insight.timeline || [])].sort((a, b) => b.day - a.day).slice(0, 5).map((t) => html`<li class="evlist__item"><span class="t-num t-3">Day ${t.day}</span><span class="grow"><span class="t-mono t-3">${t.record_id}</span><span class="evlist__text">${t.summary}</span></span>${chip(t.type)}</li>`)}</ul>
      </section>
    </div>
  </div>`);
  try {
    const h = await loadHistory(insight.hypothesis_id || insight.cluster_id, ctx.viewed);
    const pt = h.points.find((x) => x.insight_id === insight.id) || h.points[h.points.length - 1];
    const el = $("#pv-score", root);
    if (!el || view.selected !== insight.id) return;
    mount(el, html`<div class="score-head"><span class="t-figure t-num">${score(insight.confidence)}</span><span class="t-meta">confidence · ${h.days_present} day${h.days_present === 1 ? "" : "s"} tracked${h.first_emerging_day ? ` · first emerging Day ${h.first_emerging_day}` : ""}</span></div>
      ${meter(insight.confidence, { status: insight.status, thresholds: h.thresholds })}
      <details class="disclosure"><summary>Why this score</summary>${contributions(pt.contributions, pt.penalties, pt.confidence)}</details>`);
  } catch (err) {
    const el = $("#pv-score", root);
    if (el) mount(el, errorState({ title: "Score history unavailable", body: err.message }));
  }
}

function select(root, ctx, id) {
  const list = [...(ctx.payload.insights || [])].sort(byPriority).filter(matches);
  const hyp = ctx.params.get("hyp");
  const sameHyp = !id && hyp ? (ctx.payload.insights || []).find((i) => i.hypothesis_id === hyp)?.id : null;
  view.selected = id && (ctx.payload.insights || []).some((i) => i.id === id) ? id : sameHyp || list[0]?.id || null;
  $$(".inbox-item", root).forEach((a) => { a.classList.toggle("is-selected", a.dataset.id === view.selected); a.toggleAttribute("aria-current", a.dataset.id === view.selected); });
  $(".inbox-item.is-selected", root)?.scrollIntoView({ block: "nearest" });
  renderPreview(root, ctx, (ctx.payload.insights || []).find((i) => i.id === view.selected));
}

export default {
  async render(root, ctx) {
    if (!ctx.horizon) return mount(root, notStarted(ctx)) && null;
    view = { day: ctx.viewed, payload: ctx.payload, selected: ctx.id, ctx };
    mount(root, html`<div class="ws-inbox">
      <aside class="ws-inbox__list" aria-label="Hypotheses">
        <div class="list-head">
          <div class="row"><h1 class="t-h3">Risk Inbox</h1><span class="t-meta ml-auto" id="inbox-count"></span></div>
          <span class="t-meta">Assessments as of ${asOf(ctx)}</span>
          <div class="input-group">${raw(icon("search"))}<input class="input" type="search" placeholder="Search risk, entity or ID" value="${filters.q}" data-search aria-label="Search hypotheses" id="inbox-q"><kbd class="input-kbd">/</kbd></div>
          <div class="filter-chips" id="inbox-status" role="group" aria-label="Status">${STATUS_FILTERS.map(([k, l]) => html`<button data-status="${k}" title="${STATUS[k]?.label || l}">${l}<span class="count"></span></button>`)}</div>
          <label class="row gap-3 t-meta">Review
            <select class="select select--sm" id="inbox-review"><option value="all">Any state</option><option value="pending">Awaiting review</option><option value="reviewed">Reviewed</option></select></label>
        </div>
        <div id="inbox-list" class="list-body"></div>
      </aside>
      <section class="ws-inbox__preview" id="inbox-preview" aria-live="polite"></section>
    </div>`);
    $("#inbox-review", root).value = filters.review;
    renderList(root, ctx);
    select(root, ctx, ctx.id);

    const onInput = (e) => {
      if (e.target.id === "inbox-q") { filters.q = e.target.value.trim(); renderList(root, view.ctx); }
      if (e.target.id === "inbox-review") { filters.review = e.target.value; renderList(root, view.ctx); }
    };
    const onClick = (e) => {
      const b = e.target.closest("#inbox-status button");
      if (b) { filters.status = b.dataset.status; renderList(root, view.ctx); }
    };
    const onKey = (e) => {
      if (e.target.closest("input, select, textarea") || e.metaKey || e.ctrlKey) return;
      const items = $$(".inbox-item", root);
      const i = items.findIndex((a) => a.dataset.id === view.selected);
      if (["ArrowDown", "j"].includes(e.key) && items[i + 1]) { e.preventDefault(); location.hash = items[i + 1].getAttribute("href"); }
      else if (["ArrowUp", "k"].includes(e.key) && i > 0) { e.preventDefault(); location.hash = items[i - 1].getAttribute("href"); }
      else if (e.key === "Enter" && view.selected) { location.hash = view.ctx.href("investigate", view.selected); }
    };
    root.addEventListener("input", onInput);
    root.addEventListener("change", onInput);
    root.addEventListener("click", onClick);
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  },

  /** Same workspace, new hash: only re-select unless the day/data changed. */
  async update(root, ctx) {
    if (!view || view.day !== ctx.viewed || view.payload !== ctx.payload || !root.querySelector(".ws-inbox")) return false;
    view.ctx = ctx;
    select(root, ctx, ctx.id);
    return true;
  },
};
