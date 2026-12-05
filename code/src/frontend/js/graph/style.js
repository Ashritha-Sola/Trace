// Cytoscape stylesheet built from the active theme's CSS tokens (call again after a theme change).
// Encodings: shape = entity type · border/halo = alert status · edge line = provenance · width = emphasis.

export const NODE_SHAPES = {
  application: "round-rectangle",
  process: "round-hexagon",
  control: "round-diamond",
  objective: "ellipse",
  risk_theme: "round-tag",
  failure_mode: "round-triangle",
  business_unit: "rectangle",
};

export const EDGE_STYLES = {
  reference: { style: "solid", width: 1, token: "--edge-reference" },
  observed: { style: "solid", width: 1.6, token: "--edge-observed" },
  derived: { style: "dashed", width: 1.4, token: "--edge-derived" },
  inferred: { style: "dotted", width: 1.4, token: "--edge-inferred" },
};

export const ALERT_TOKENS = {
  emerging: "--risk-emerging",
  ambiguous: "--risk-ambiguous",
  unknown_pattern: "--risk-novel",
};

export function readTokens(el = document.documentElement) {
  const cs = getComputedStyle(el);
  return (name) => cs.getPropertyValue(name).trim();
}

export function buildStylesheet(t) {
  const font = t("--font-sans") || "sans-serif";
  const sheet = [
    {
      selector: "node",
      style: {
        shape: (n) => NODE_SHAPES[n.data("node_type")] || "ellipse",
        width: (n) => (n.data("node_type") === "objective" ? 30 : 26),
        height: (n) => (n.data("node_type") === "objective" ? 30 : 26),
        "background-color": t("--graph-node"),
        "border-width": 1.5,
        "border-color": t("--graph-node-border"),
        label: "data(label)",
        "font-family": font,
        "font-size": 11,
        "font-weight": 500,
        color: t("--graph-node-text"),
        "text-valign": "bottom",
        "text-margin-y": 6,
        "text-wrap": "ellipsis",
        "text-max-width": 120,
        "text-background-color": t("--graph-canvas"),
        "text-background-opacity": 0.85,
        "text-background-padding": 2,
        "min-zoomed-font-size": 8, // semantic zoom: labels drop out when zoomed far out
        "overlay-opacity": 0,
        "transition-property": "opacity, border-width",
        "transition-duration": "120ms",
      },
    },
    { selector: 'node[criticality = "critical"]', style: { "border-width": 2.5 } },
    ...Object.entries(ALERT_TOKENS).map(([status, token]) => ({
      selector: `node[alert_status = "${status}"]`,
      style: {
        "border-color": t(token),
        "border-width": 3,
        "underlay-color": t(token),
        "underlay-opacity": 0.14,
        "underlay-padding": 7,
        "underlay-shape": "ellipse",
        "font-weight": 600,
      },
    })),
    {
      selector: "edge",
      style: {
        width: 1.2,
        "curve-style": "bezier",
        "line-color": t("--edge-reference"),
        "target-arrow-shape": "triangle",
        "target-arrow-color": t("--edge-reference"),
        "arrow-scale": 0.6,
        opacity: 0.9,
      },
    },
    ...Object.entries(EDGE_STYLES).map(([prov, s]) => ({
      selector: `edge[provenance = "${prov}"]`,
      style: { "line-style": s.style, width: s.width, "line-color": t(s.token), "target-arrow-color": t(s.token), "line-dash-pattern": prov === "derived" ? [5, 3] : [1, 3] },
    })),
    { selector: ".faded", style: { opacity: 0.18, "text-opacity": 0 } },
    { selector: "edge.highlight", style: { opacity: 1, width: 2.4, "z-index": 9 } },
    {
      selector: "node:selected",
      style: { "border-color": t("--graph-selection"), "border-width": 3.5, "underlay-color": t("--graph-selection"), "underlay-opacity": 0.18, "underlay-padding": 8 },
    },
  ];
  return sheet;
}
