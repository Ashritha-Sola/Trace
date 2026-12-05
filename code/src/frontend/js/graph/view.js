// Interactive knowledge graph with genuine semantic zoom.
//   Level 0 "Landscape" (zoomed out): entities collapse into their architectural layer; layer-to-layer relationships
//            are aggregated into weighted meta-edges with real counts.
//   Level 1 "Entities": entity map with provenance-coded relationships (default).
//   Level 2 "Evidence" (zoomed in): entities show their signal load; the records behind the day's hypotheses are
//            attached to the entities currently in view (lazily, viewport-bounded) and relationships are labelled.
import { buildStylesheet, readTokens } from "./style.js";
import { COLUMNS, columnOf, layeredPositions } from "./layout.js";
import { NODE_TYPES, statusMeta } from "../ui/format.js";
import { esc } from "../ui/dom.js";
import { hideTip, showTip } from "../ui/overlay.js";

export const LEVELS = [
  { id: 0, label: "Landscape", hint: "Layers and aggregated dependencies" },
  { id: 1, label: "Entities", hint: "Entities and typed relationships" },
  { id: 2, label: "Evidence", hint: "Signals attached to entities in view" },
];
export const LEVEL_ZOOM = { enter0: 0.5, enter2: 1.45 }; // zoom thresholds (graph units → screen px)
const REC_PER_ENTITY = 6;
const REC_MAX = 90;

export function levelForZoom(z) {
  return z < LEVEL_ZOOM.enter0 ? 0 : z >= LEVEL_ZOOM.enter2 ? 2 : 1;
}

/** Evidence index from the day's insights: entity id → [{ record, insight }] (most recent first). */
export function evidenceIndex(insights = []) {
  const byEntity = new Map();
  const seen = new Set();
  insights.forEach((ins) => (ins.timeline || []).forEach((t) => (t.entities || []).forEach((e) => {
    const k = `${e}|${t.record_id}`;
    if (seen.has(k)) return;
    seen.add(k);
    if (!byEntity.has(e)) byEntity.set(e, []);
    byEntity.get(e).push({ ...t, insight_id: ins.id, insight_status: ins.status, risk: ins.risk });
  })));
  byEntity.forEach((list) => list.sort((a, b) => b.day - a.day || (b.severity || 0) - (a.severity || 0)));
  return byEntity;
}

/** Aggregate entity edges into column→column meta-edges (counts by provenance). */
export function metaEdges(map) {
  const col = new Map((map.nodes || []).map((n) => [n.id, columnOf(n)]));
  const agg = new Map();
  (map.edges || []).forEach((e) => {
    const a = col.get(e.source);
    const b = col.get(e.target);
    if (!a || !b || a === b) return;
    const k = `${a}>${b}`;
    if (!agg.has(k)) agg.set(k, { source: `sum:${a}`, target: `sum:${b}`, count: 0, observed: 0 });
    const m = agg.get(k);
    m.count += 1;
    if (e.provenance === "observed" || e.provenance === "derived") m.observed += 1;
  });
  return [...agg.values()];
}

function extraStyles(t) {
  const font = t("--font-sans") || "sans-serif";
  return [
    { selector: "node.column", style: {
      shape: "round-rectangle", "background-color": t("--surface-2"), "background-opacity": 0.55, "border-width": 1,
      "border-color": t("--border"), "border-opacity": 0.8, padding: 26, label: "data(label)", "text-valign": "top", "text-halign": "center",
      "font-family": font, "font-size": 10.5, "font-weight": 600, color: t("--text-3"), "text-margin-y": -6, "text-transform": "uppercase",
      "text-background-opacity": 0, "underlay-opacity": 0, events: "no", "min-zoomed-font-size": 0,
    } },
    { selector: "node.summary", style: {
      shape: "round-rectangle", width: 600, height: 400, "background-color": t("--surface"), "border-width": 3, "border-color": t("--border-strong"),
      label: "data(summary)", "text-wrap": "wrap", "text-max-width": 540, "text-valign": "center", "text-halign": "center", "font-family": font,
      "font-size": 52, "font-weight": 500, color: t("--text"), "line-height": 1.35, "text-background-opacity": 0, "underlay-opacity": 0, "min-zoomed-font-size": 0,
    } },
    { selector: "node.summary.alerting", style: { "border-color": t("--risk-emerging"), "underlay-color": t("--risk-emerging"), "underlay-opacity": 0.1, "underlay-padding": 24, "underlay-shape": "round-rectangle" } },
    { selector: ".lvl-off", style: { display: "none" } },
    { selector: "edge.meta", style: {
      "curve-style": "straight", width: "mapData(count, 1, 40, 6, 30)", "arrow-scale": 1.6, "line-color": t("--edge-observed"), opacity: 0.55,
      "target-arrow-shape": "triangle", "target-arrow-color": t("--edge-observed"), label: "data(count)",
      "font-family": font, "font-size": 44, "font-weight": 600, color: t("--text"), "text-background-color": t("--graph-canvas"), "text-background-opacity": 1, "text-background-padding": 6, "text-background-shape": "round-rectangle", "min-zoomed-font-size": 0, "text-margin-y": -34,
    } },
    { selector: "node.entity.lvl2", style: { label: "data(detail)", "text-wrap": "wrap", "text-max-width": 150, "font-size": 10 } },
    { selector: "edge.rel.lvl2", style: { label: "data(relLabel)", "font-size": 8, "font-family": font, color: t("--text-3"), "text-rotation": "autorotate", "text-background-color": t("--graph-canvas"), "text-background-opacity": 0.9, "text-background-padding": 1 } },
    { selector: "node.record", style: {
      shape: "round-rectangle", width: 12, height: 9, "background-color": t("--surface-sunken"), "border-width": 1, "border-color": t("--text-3"),
      label: "data(label)", "font-family": t("--font-mono") || "monospace", "font-size": 6.5, color: t("--text-2"), "text-valign": "center", "text-halign": "right", "text-margin-x": 4,
      "text-background-opacity": 0, "underlay-opacity": 0,
    } },
    { selector: "node.record[status = 'emerging']", style: { "border-color": t("--risk-emerging"), "background-color": t("--risk-emerging-bg") } },
    { selector: "node.record[status = 'ambiguous'], node.record[status = 'unknown_pattern']", style: { "border-color": t("--risk-ambiguous"), "background-color": t("--risk-ambiguous-bg") } },
    { selector: "edge.evidence", style: { width: 0.8, "line-style": "dotted", "line-color": t("--text-3"), "target-arrow-shape": "none", opacity: 0.7, "curve-style": "straight" } },
    { selector: "node.is-new", style: { "outline-width": 2, "outline-color": t("--accent"), "outline-offset": 3, "outline-opacity": 0.9 } },
    { selector: "edge.is-new", style: { "line-color": t("--accent"), "target-arrow-color": t("--accent"), opacity: 1 } },
    { selector: ".hidden", style: { display: "none" } },
    { selector: ".dim", style: { opacity: 0.12, "text-opacity": 0 } },
    { selector: "node.focus", style: { "border-color": t("--graph-selection"), "border-width": 3, "font-weight": 600 } },
    { selector: "node.reach", style: { "background-color": t("--accent-soft") } },
    { selector: "edge.path", style: { width: 2.6, "line-color": t("--graph-selection"), "target-arrow-color": t("--graph-selection"), opacity: 1, "z-index": 9 } },
  ];
}

export function createGraphView(container, { map, insights = [], viewed = 0, onSelect = () => {}, onLevel = () => {}, minimal = false }) {
  const cytoscape = window.cytoscape;
  if (!cytoscape) throw new Error("Graph library failed to load.");
  const nodes = map?.nodes || [];
  const ids = new Set(nodes.map((n) => n.id));
  const edges = (map?.edges || []).filter((e) => ids.has(e.source) && ids.has(e.target));
  const evidence = evidenceIndex(insights);
  const maxCol = Math.max(1, ...COLUMNS.map((c) => nodes.filter((n) => columnOf(n) === c.id).length));
  const pos = layeredPositions(nodes, { width: 1240, height: Math.max(640, maxCol * 70), padX: 120, padY: 50 });

  const alertingByCol = {};
  nodes.forEach((n) => { if (n.alert_status && n.alert_status !== "none") alertingByCol[columnOf(n)] = (alertingByCol[columnOf(n)] || 0) + 1; });
  const cols = COLUMNS.filter((c) => nodes.some((n) => columnOf(n) === c.id));
  const statusCount = (colId) => {
    const out = {};
    nodes.filter((x) => columnOf(x) === colId && ["emerging", "ambiguous", "unknown_pattern"].includes(x.alert_status)).forEach((x) => { out[x.alert_status] = (out[x.alert_status] || 0) + 1; });
    return Object.entries(out).map(([k, v]) => `${v} ${statusMeta(k).label.toLowerCase()}`).join(" · ");
  };
  // Landscape cards live on their own wide grid (one card per layer) centred on the entity map.
  const centreX = 620;
  const colX = (id) => centreX + (cols.findIndex((c) => c.id === id) - (cols.length - 1) / 2) * 820;
  const midY = Math.max(640, maxCol * 70) / 2;
  const elements = [
    ...cols.map((c) => {
      const n = nodes.filter((x) => columnOf(x) === c.id).length;
      const sc = statusCount(c.id);
      return { group: "nodes", classes: `summary lvl-off${sc ? " alerting" : ""}`, data: { id: `sum:${c.id}`, column: c.id, summary: [c.label.split(" · ")[0], `${n} ${n === 1 ? "entity" : "entities"}`, sc || "no alerts"].join(String.fromCharCode(10)) }, position: { x: colX(c.id), y: midY }, selectable: false };
    }),
    ...cols.map((c) => {
      const n = nodes.filter((x) => columnOf(x) === c.id).length;
      const a = alertingByCol[c.id] || 0;
      return { group: "nodes", classes: `column${a ? " alerting" : ""}`, data: { id: `col:${c.id}`, label: c.label, summary: `${c.label}\n${n} entities${a ? ` · ${a} alerting` : ""}`, column: c.id, count: n, alerting: a }, selectable: false };
    }),
    ...nodes.map((n) => ({
      group: "nodes",
      classes: `entity${n.first_seen_day === viewed && viewed > 1 ? " is-new" : ""}`,
      data: { ...n, parent: `col:${columnOf(n)}`, label: n.label || n.name || n.id, detail: `${n.label || n.id}\n${n.error_count || 0} signals${n.max_severity ? ` · max sev ${Number(n.max_severity).toFixed(1)}` : ""}` },
      position: { ...pos[n.id] },
    })),
    ...edges.map((e, i) => ({ group: "edges", classes: `rel${e.first_seen_day === viewed && viewed > 1 ? " is-new" : ""}`, data: { id: `e${i}`, ...e, relLabel: String(e.relation || "").replace(/_/g, " ").toLowerCase() } })),
    ...metaEdges({ nodes, edges }).map((m, i) => ({ group: "edges", classes: "meta lvl-off", data: { id: `m${i}`, ...m } })),
  ];

  const t = readTokens();
  const cy = cytoscape({
    container,
    elements,
    layout: { name: "preset", fit: false },
    style: [...buildStylesheet(t), ...extraStyles(t)],
    minZoom: 0.15,
    maxZoom: 4,
    wheelSensitivity: 0.25,
    boxSelectionEnabled: false,
    autoungrabify: minimal,
    textureOnViewport: false,
    pixelRatio: "auto",
  });
  cy.fit(cy.nodes(".entity"), 40);
  // keep the map clear of the floating toolbar
  cy.zoom({ level: cy.zoom() * 0.92, renderedPosition: { x: cy.width() / 2, y: cy.height() / 2 } });
  cy.panBy({ x: 0, y: 24 });

  let level = -1;
  let focusSet = null;
  const setLevelClass = (lvl) => {
    if (lvl === level) return;
    level = lvl;
    const c = cy.container();
    c.classList.toggle("lvl0", lvl === 0);
    cy.batch(() => {
      cy.elements().removeClass("lvl0 lvl2");
      if (lvl === 0) cy.elements().addClass("lvl0");
      if (lvl === 2) cy.elements().addClass("lvl2");
      cy.elements(".entity, .column, .rel").toggleClass("lvl-off", lvl === 0);
      cy.elements(".summary, .meta").toggleClass("lvl-off", lvl !== 0);
      if (lvl !== 2) cy.remove(cy.elements(".record, .evidence"));
    });
    if (lvl === 2) syncEvidence();
    onLevel(lvl);
  };

  // Level 2: attach evidence records only for entities inside the viewport (bounded), so it scales.
  const syncEvidence = () => {
    if (level !== 2) return;
    const ext = cy.extent();
    const inView = cy.nodes(".entity").filter((n) => {
      if (n.hasClass("hidden") || n.hasClass("dim")) return false;
      const p = n.position();
      return p.x >= ext.x1 && p.x <= ext.x2 && p.y >= ext.y1 && p.y <= ext.y2;
    });
    const want = new Map();
    inView.forEach((n) => {
      (evidence.get(n.id()) || []).slice(0, REC_PER_ENTITY).forEach((r, i, arr) => {
        if (want.size >= REC_MAX) return;
        const id = `rec:${n.id()}:${r.record_id}`;
        const angle = -Math.PI / 2.6 + (i / Math.max(1, arr.length - 1)) * (Math.PI / 1.3);
        const p = n.position();
        want.set(id, { r, entity: n.id(), position: { x: p.x + 46 * Math.cos(angle) + 10, y: p.y + 46 * Math.sin(angle) } });
      });
    });
    cy.batch(() => {
      cy.nodes(".record").forEach((n) => { if (!want.has(n.id())) cy.remove(n); });
      const add = [];
      want.forEach((w, id) => {
        if (cy.getElementById(id).nonempty()) return;
        add.push({ group: "nodes", classes: "record lvl2", data: { id, record_id: w.r.record_id, label: w.r.record_id, status: w.r.insight_status, rec: w.r, entity: w.entity }, position: w.position });
        add.push({ group: "edges", classes: "evidence lvl2", data: { id: `ev:${id}`, source: id, target: w.entity } });
      });
      if (add.length) cy.add(add);
    });
  };

  let raf = 0;
  cy.on("viewport", () => {
    cancelAnimationFrame(raf);
    raf = requestAnimationFrame(() => { setLevelClass(levelForZoom(cy.zoom())); if (level === 2) syncEvidence(); });
  });

  const neighbourhood = (n) => n.closedNeighborhood().add(n.ancestors());
  cy.on("tap", "node.entity", (e) => {
    const n = e.target;
    if (level === 0) return;
    if (!focusSet) {
      cy.batch(() => {
        cy.elements().not(".column").addClass("dim");
        neighbourhood(n).removeClass("dim");
        n.connectedEdges().addClass("highlight");
        cy.nodes(".record").filter((r) => r.data("entity") === n.id()).closedNeighborhood().removeClass("dim");
      });
    }
    onSelect({ kind: "node", data: n.data() });
  });
  cy.on("tap", "node.summary", (e) => {
    cy.animate({ fit: { eles: cy.getElementById(`col:${e.target.data("column")}`).children(), padding: 60 }, duration: 320, easing: "ease-in-out-cubic" });
  });
  cy.on("tap", "node.record", (e) => onSelect({ kind: "record", data: e.target.data("rec") }));
  cy.on("tap", "edge.rel", (e) => onSelect({ kind: "edge", data: { ...e.target.data(), sourceLabel: e.target.source().data("label"), targetLabel: e.target.target().data("label") } }));
  cy.on("tap", (e) => {
    if (e.target !== cy) return;
    clearHighlight();
    onSelect(null);
  });
  cy.on("mouseover", "node.entity, node.record", (e) => {
    const d = e.target.data();
    const oe = e.originalEvent;
    const tip = e.target.hasClass("record")
      ? `<b>${esc(d.record_id)}</b><br>Day ${esc(d.rec.day)} · ${esc(d.rec.type)} · severity ${esc(d.rec.severity)}<br><span class="t-tip">${esc(d.rec.summary)}</span>`
      : `<b>${esc(d.label)}</b><br>${esc(NODE_TYPES[d.node_type]?.label || d.node_type)}${d.criticality ? ` · ${esc(d.criticality)}` : ""}<br><span class="t-tip">${d.alert_status && d.alert_status !== "none" ? `${esc(statusMeta(d.alert_status).label)} · ` : ""}${esc(d.error_count || 0)} signals · first seen Day ${esc(d.first_seen_day)}</span>`;
    if (oe) showTip(tip, oe.clientX, oe.clientY);
  });
  cy.on("mouseout", "node", hideTip);
  cy.on("viewport", hideTip);

  const clearHighlight = () => cy.batch(() => {
    cy.elements().removeClass("highlight path");
    if (!focusSet) cy.elements().removeClass("dim");
    else applyFocus();
  });

  const applyFocus = () => {
    cy.batch(() => {
      cy.elements().removeClass("dim focus reach");
      if (!focusSet) return;
      cy.elements().not(".column").addClass("dim");
      const core = cy.nodes(".entity").filter((n) => focusSet.core.has(n.id()));
      const reach = cy.nodes(".entity").filter((n) => focusSet.reach.has(n.id()));
      core.addClass("focus").removeClass("dim");
      reach.addClass("reach").removeClass("dim");
      core.union(reach).edgesWith(core.union(reach)).removeClass("dim");
    });
  };

  setLevelClass(levelForZoom(cy.zoom()));

  const onTheme = () => {
    const tk = readTokens();
    cy.style([...buildStylesheet(tk), ...extraStyles(tk)]);
  };
  window.addEventListener("trace:theme", onTheme);

  return {
    cy,
    get level() { return level; },
    /** Animate to the zoom band of a semantic level, centred on the current view. */
    toLevel(lvl) {
      const target = lvl === 0 ? LEVEL_ZOOM.enter0 * 0.75 : lvl === 2 ? LEVEL_ZOOM.enter2 * 1.25 : (LEVEL_ZOOM.enter0 + LEVEL_ZOOM.enter2) / 2.2;
      const mid = { x: cy.width() / 2, y: cy.height() / 2 };
      if (lvl === 0) {
        cy.animate({ fit: { eles: cy.nodes(".summary"), padding: 80 }, duration: 300, complete: () => { if (cy.zoom() >= LEVEL_ZOOM.enter0) cy.animate({ zoom: { level: target, renderedPosition: mid }, duration: 220 }); } });
        return;
      }
      const sel = cy.$("node.entity:selected");
      const center = sel.nonempty() ? sel.renderedPosition() : { x: cy.width() / 2, y: cy.height() / 2 };
      return cy.animate({ zoom: { level: target, renderedPosition: center }, duration: 360, easing: "ease-in-out-cubic" });
    },
    fit(eles) { cy.animate({ fit: { eles: eles || cy.nodes(".entity").not(".hidden"), padding: 48 }, duration: 300 }); },
    zoomBy(f) { cy.animate({ zoom: { level: cy.zoom() * f, renderedPosition: { x: cy.width() / 2, y: cy.height() / 2 } }, duration: 180 }); },
    /** Hide by entity type / provenance / alert / newness. Filtering never changes positions. */
    filter({ types, provenance, alertingOnly = false, newOnly = false }) {
      cy.batch(() => {
        cy.nodes(".entity").forEach((n) => {
          const d = n.data();
          const hide = (types && !types.has(d.node_type)) || (alertingOnly && (!d.alert_status || d.alert_status === "none")) || (newOnly && !n.hasClass("is-new"));
          n.toggleClass("hidden", !!hide);
        });
        cy.edges(".rel").forEach((e) => e.toggleClass("hidden", (provenance && !provenance.has(e.data("provenance"))) || e.source().hasClass("hidden") || e.target().hasClass("hidden")));
      });
      if (level === 2) syncEvidence();
    },
    focus(core, reach = []) {
      focusSet = core && core.length ? { core: new Set(core), reach: new Set(reach) } : null;
      applyFocus();
      if (focusSet) this.fit(cy.nodes(".entity").filter((n) => focusSet.core.has(n.id())));
    },
    highlightPaths(paths = []) {
      cy.batch(() => {
        cy.elements().removeClass("path");
        paths.forEach((p) => {
          for (let i = 0; i < p.length - 1; i += 1) {
            cy.edges(".rel").filter((e) => (e.data("source") === p[i] && e.data("target") === p[i + 1]) || (e.data("source") === p[i + 1] && e.data("target") === p[i])).addClass("path").removeClass("dim");
            cy.getElementById(p[i]).removeClass("dim");
            cy.getElementById(p[i + 1]).removeClass("dim");
          }
        });
      });
    },
    select(id) {
      const n = cy.getElementById(id);
      if (n.empty()) return false;
      cy.$(":selected").unselect();
      n.select();
      n.emit("tap");
      const z = Math.max(cy.zoom(), 1);
      const p = n.position();
      // centre in the area left of the floating inspector
      const free = cy.width() - (cy.width() > 900 ? 380 : 0);
      cy.animate({ zoom: z, pan: { x: free / 2 - p.x * z, y: cy.height() / 2 - p.y * z }, duration: 300 });
      return true;
    },
    stats() {
      return { nodes: cy.nodes(".entity").not(".hidden").length, edges: cy.edges(".rel").not(".hidden").length, records: cy.nodes(".record").length, zoom: cy.zoom() };
    },
    png() { return cy.png({ full: true, scale: 2, bg: readTokens()("--graph-canvas") }); },
    destroy() {
      window.removeEventListener("trace:theme", onTheme);
      cancelAnimationFrame(raf);
      hideTip();
      cy.destroy();
    },
  };
}

