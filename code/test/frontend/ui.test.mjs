// Unit tests for pure UI modules. Run from code/: node --test "test/frontend/*.test.mjs"
import test from "node:test";
import assert from "node:assert/strict";

import { esc, html, raw } from "../../src/frontend/js/ui/dom.js";
import { byPriority, bytes, dayLabel, int, score, signed, statusMeta, STATUS } from "../../src/frontend/js/ui/format.js";
import { contrast, wcagGrade } from "../../src/frontend/js/ui/color.js";
import { contributions, meter, reviewBadge, statusBadge } from "../../src/frontend/js/ui/components.js";
import { columnOf, layeredPositions, presentColumns, toElements } from "../../src/frontend/js/graph/layout.js";
import { buildStylesheet, NODE_SHAPES } from "../../src/frontend/js/graph/style.js";
import { WORKFLOW, WORKSPACES, workspaceFor } from "../../src/frontend/js/ia.js";

test("html escapes interpolations, raw opts out, arrays compose", () => {
  const evil = '<img src=x onerror="alert(1)">';
  assert.equal(String(html`<p>${evil}</p>`), `<p>${esc(evil)}</p>`);
  assert.ok(!String(html`${evil}`).includes("<img"));
  assert.equal(String(html`<b>${raw("<i>x</i>")}</b>`), "<b><i>x</i></b>");
  assert.equal(String(html`${["a", "<", null, false]}`), "a&lt;");
});

test("components never inject unescaped API text", () => {
  assert.ok(!String(statusBadge('"><script>')).includes("<script>"));
  const out = String(contributions({ '<b>': 0.2 }, {}, 0.2));
  assert.ok(!out.includes("<b>") && out.includes("&lt;b&gt;"));
});

test("formatting is faithful to backend values", () => {
  assert.equal(score(0.8349), "0.83");
  assert.equal(score(undefined), "–");
  assert.equal(signed(0.012), "+0.01");
  assert.equal(signed(-0.5), "−0.50");
  assert.equal(int(57123), "57,123");
  assert.equal(bytes(5963253), "5.7 MB");
  assert.equal(dayLabel(0), "Pre-replay");
  assert.equal(dayLabel(47, "2026-02-16T00:00"), "Day 47 · 2026-02-16");
  assert.equal(dayLabel(47, "Day 47"), "Day 47");
});

test("status vocabulary covers every backend InsightStatus and sorts like the engine", () => {
  for (const s of ["emerging", "ambiguous", "unknown_pattern", "none"]) assert.ok(STATUS[s], s);
  assert.equal(statusMeta("weird").label, "weird");
  const list = [
    { status: "none", confidence: 0.9 }, { status: "ambiguous", confidence: 0.5 },
    { status: "emerging", confidence: 0.7 }, { status: "emerging", confidence: 0.8 },
  ].sort(byPriority);
  assert.deepEqual(list.map((i) => `${i.status}:${i.confidence}`), ["emerging:0.8", "emerging:0.7", "ambiguous:0.5", "none:0.9"]);
});

test("meter uses API thresholds only and labels can't collide", () => {
  const m = String(meter(0.83, { status: "emerging", thresholds: { emerging: 0.64, ambiguous: 0.4 } }));
  assert.match(m, /left:64\.0%/);
  assert.match(m, /left:40\.0%/);
  assert.match(m, /meter__tick--lo[^>]*left:40\.0%/);
  assert.match(m, /meter__tick--hi[^>]*left:64\.0%/);
  assert.ok(!String(meter(0.5, {})).includes("meter__tick"), "no thresholds → no invented ticks");
});

test("review badge distinguishes retrospective and carried-forward decisions", () => {
  assert.match(String(reviewBadge("pending")), /review--pending/);
  assert.match(String(reviewBadge("escalated", { retrospective: true })), /Retrospective/);
  assert.match(String(reviewBadge("monitoring", { basis: "carried_forward" })), /Carried forward/);
});

test("WCAG contrast matches reference values", () => {
  assert.equal(contrast("#000", "#fff").toFixed(2), "21.00");
  assert.equal(contrast("#777777", "#ffffff").toFixed(2), "4.48");
  assert.equal(wcagGrade(4.48), "AA Large");
  assert.equal(wcagGrade(contrast("rgb(25, 32, 46)", "#f5f3ee")), "AAA");
  assert.equal(contrast("nope", "#fff"), null);
});

test("layout is deterministic, column-aligned and ignores dangling edges", () => {
  const nodes = [
    { id: "OBJ", node_type: "objective", label: "B" }, { id: "APP2", node_type: "application", label: "b" },
    { id: "APP1", node_type: "application", label: "a" }, { id: "CTL", node_type: "control", label: "c" },
    { id: "X", node_type: "mystery", layer: "process", label: "x" },
  ];
  const a = layeredPositions(nodes, { width: 800, height: 400 });
  const b = layeredPositions([...nodes].reverse(), { width: 800, height: 400 });
  assert.deepEqual(a, b);
  assert.ok(a.CTL.x < a.APP1.x && a.APP1.x < a.X.x && a.X.x < a.OBJ.x);
  assert.equal(a.APP1.x, a.APP2.x);
  assert.ok(a.APP1.y < a.APP2.y);
  assert.equal(columnOf(nodes[4]), "processes");
  assert.deepEqual(presentColumns(nodes).map((c) => c.id), ["controls", "systems", "processes", "objectives"]);
  const els = toElements({ nodes, edges: [{ source: "APP1", target: "OBJ", provenance: "reference" }, { source: "APP1", target: "GONE" }] });
  assert.equal(els.filter((e) => e.group === "edges").length, 1);
});

test("graph stylesheet encodes every entity type and provenance", () => {
  const sheet = buildStylesheet(() => "#123456");
  const sel = sheet.map((s) => s.selector);
  for (const p of ["reference", "observed", "derived", "inferred"]) assert.ok(sel.includes(`edge[provenance = "${p}"]`), p);
  for (const s of ["emerging", "ambiguous", "unknown_pattern"]) assert.ok(sel.includes(`node[alert_status = "${s}"]`), s);
  assert.equal(new Set(Object.values(NODE_SHAPES)).size, Object.keys(NODE_SHAPES).length, "shapes are unique per type");
});

test("IA covers the whole workflow and keeps evaluation out of runtime stages", () => {
  for (const stage of WORKFLOW) assert.ok(workspaceFor(stage).length, stage);
  const ev = WORKSPACES.find((w) => w.id === "evaluation");
  assert.deepEqual(ev.stages, []);
  assert.equal(new Set(WORKSPACES.map((w) => w.id)).size, WORKSPACES.length);
});

// ── Application modules ──
import { niceStep, ticks, sparkline, statusColor } from "../../src/frontend/js/ui/charts.js";
import { evidenceIndex, levelForZoom, LEVEL_ZOOM, metaEdges } from "../../src/frontend/js/graph/view.js";
import { pool } from "../../src/frontend/js/store.js";
import { exposure, entityIndex, entityName, pluralize, resolveInsight } from "../../src/frontend/js/pages/common.js";

test("chart ticks are nice, integer when asked, and cover the domain", () => {
  assert.equal(niceStep(100, 5), 20);
  assert.deepEqual(ticks(0, 1, 4), [0, 0.5, 1]);
  assert.deepEqual(ticks(0, 1, 5), [0, 0.2, 0.4, 0.6, 0.8, 1]);
  const days = ticks(1, 60, 6, true);
  assert.ok(days.every(Number.isInteger) && days[days.length - 1] <= 60 && days[0] >= 1);
  assert.match(sparkline([0.2, 0.5, 0.9]), /^<svg class="spark"/);
  assert.equal(sparkline([]), "");
  assert.equal(statusColor("emerging"), "var(--risk-emerging)");
  assert.equal(statusColor("weird"), "var(--risk-suppressed)");
});

test("semantic zoom levels switch at the documented thresholds", () => {
  assert.equal(levelForZoom(LEVEL_ZOOM.enter0 - 0.01), 0);
  assert.equal(levelForZoom(1), 1);
  assert.equal(levelForZoom(LEVEL_ZOOM.enter2), 2);
});

test("evidence index attaches each record once per entity, newest first", () => {
  const idx = evidenceIndex([
    { id: "I1", status: "emerging", risk: "R", timeline: [{ record_id: "A", day: 3, entities: ["E1", "E2"] }, { record_id: "B", day: 5, entities: ["E1"] }] },
    { id: "I2", status: "ambiguous", risk: "S", timeline: [{ record_id: "A", day: 3, entities: ["E1"] }] },
  ]);
  assert.deepEqual(idx.get("E1").map((r) => r.record_id), ["B", "A"]);
  assert.equal(idx.get("E2").length, 1);
  assert.equal(idx.get("E1")[1].insight_status, "emerging");
});

test("landscape meta-edges aggregate real cross-layer relationships only", () => {
  const m = metaEdges({
    nodes: [{ id: "C", node_type: "control" }, { id: "A", node_type: "application" }, { id: "B", node_type: "application" }, { id: "O", node_type: "objective" }],
    edges: [{ source: "C", target: "A", provenance: "observed" }, { source: "C", target: "B", provenance: "reference" }, { source: "A", target: "B" }, { source: "A", target: "O" }, { source: "A", target: "GONE" }],
  });
  const ca = m.find((e) => e.source === "sum:controls" && e.target === "sum:systems");
  assert.equal(ca.count, 2);
  assert.equal(ca.observed, 1);
  assert.equal(m.length, 2, "same-layer and dangling edges are not aggregated");
});

test("bounded pool preserves order and respects the concurrency limit", async () => {
  let live = 0, peak = 0;
  const res = await pool([1, 2, 3, 4, 5, 6, 7], 3, async (x) => { live++; peak = Math.max(peak, live); await new Promise((r) => setTimeout(r, 5)); live--; return x * 2; });
  assert.deepEqual(res, [2, 4, 6, 8, 10, 12, 14]);
  assert.ok(peak <= 3);
});

test("objective exposure and entity naming come from the payload", () => {
  const ex = exposure([{ id: "I1", objectives_exposed: ["O1", "O2"] }, { id: "I2", objectives_exposed: ["O1"] }]);
  assert.equal(ex.get("O1").length, 2);
  const idx = entityIndex({ abstract_map: { nodes: [{ id: "O1", label: "Authorize payments" }] } });
  assert.equal(entityName(idx, "O1"), "Authorize payments");
  assert.equal(entityName(idx, "X"), "X");
  assert.equal(pluralize(1, "entity", "entities"), "1 entity");
  assert.equal(pluralize(3, "signal"), "3 signals");
});

test("investigation resolves assessment ids and shared hypothesis lineage ids (audit regression)", () => {
  const ins = [
    { id: "INS-D47-CLU-A", hypothesis_id: "HYP-D38-CLU-A", status: "emerging" },
    { id: "INS-D47-NOISE-1", hypothesis_id: "HYP-D47-NOISE-1", status: "none" },
  ];
  assert.equal(resolveInsight(ins, "INS-D47-CLU-A", null).id, "INS-D47-CLU-A");
  // A HYP-… id in the path (copied from the page chip) used to 404 against /api/insights
  assert.equal(resolveInsight(ins, "HYP-D38-CLU-A", null).id, "INS-D47-CLU-A");
  assert.equal(resolveInsight(ins, "INS-D99-MISSING", null), null);
  assert.equal(resolveInsight(ins, null, "HYP-D47-NOISE-1").id, "INS-D47-NOISE-1");
  assert.equal(resolveInsight(ins, null, null).id, "INS-D47-CLU-A");
  assert.equal(resolveInsight([], null, null), null);
});

test("audit event-type filter options are escaped (audit regression)", async () => {
  const types = ["REVIEWER_ACTION", '"><img src=x onerror=alert(1)>'];
  const out = String(html`${types.map((t) => html`<option value="${t}">${t.replace(/_/g, " ").toLowerCase()}</option>`)}`);
  assert.ok(!out.includes("<img"), out);
  assert.ok(out.includes('<option value="REVIEWER_ACTION">reviewer action</option>'));
});
