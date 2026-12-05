// Deterministic columnar layout so the map is stable day to day: the same entity keeps the same position as
// the replay advances, which makes change visible. Columns follow the dependency direction of the real edges
// (control → system → process/theme → objective) to minimise crossings.

export const COLUMNS = [
  { id: "controls", label: "Controls", types: ["control"] },
  { id: "systems", label: "Systems", types: ["application", "business_unit"] },
  { id: "processes", label: "Processes · failure modes · themes", types: ["process", "failure_mode", "risk_theme"] },
  { id: "objectives", label: "Objectives", types: ["objective"] },
];

const LAYER_FALLBACK = { source: "systems", process: "processes", objective: "objectives" };

export function columnOf(node) {
  const byType = COLUMNS.find((c) => c.types.includes(node.node_type));
  return byType ? byType.id : LAYER_FALLBACK[node.layer] || "systems";
}

export function layeredPositions(nodes, { width = 900, height = 600, padX = 80, padY = 40 } = {}) {
  const cols = COLUMNS.map((c) => nodes.filter((n) => columnOf(n) === c.id));
  const used = cols.filter((c) => c.length);
  const positions = {};
  used.forEach((col, ci) => {
    col.sort((a, b) => {
      const ta = COLUMNS.flatMap((c) => c.types).indexOf(a.node_type);
      const tb = COLUMNS.flatMap((c) => c.types).indexOf(b.node_type);
      const la = (a.label || a.id).toLowerCase();
      const lb = (b.label || b.id).toLowerCase();
      return ta - tb || (la < lb ? -1 : la > lb ? 1 : 0);
    });
    const x = used.length === 1 ? width / 2 : padX + (ci * (width - 2 * padX)) / (used.length - 1);
    const step = col.length > 1 ? (height - 2 * padY) / (col.length - 1) : 0;
    col.forEach((n, i) => {
      positions[n.id] = { x, y: col.length > 1 ? padY + i * step : height / 2 };
    });
  });
  return positions;
}

/** Column headers actually present in the data, in display order. */
export function presentColumns(nodes) {
  return COLUMNS.filter((c) => nodes.some((n) => columnOf(n) === c.id));
}

export function toElements(abstractMap) {
  const nodes = abstractMap?.nodes || [];
  const ids = new Set(nodes.map((n) => n.id));
  const edges = (abstractMap?.edges || []).filter((e) => ids.has(e.source) && ids.has(e.target));
  return [
    ...nodes.map((n) => ({ group: "nodes", data: { ...n } })),
    ...edges.map((e, i) => ({ group: "edges", data: { id: `e${i}-${e.source}-${e.target}`, ...e } })),
  ];
}
