// Minimal 20px stroke icon set (1.6px stroke, round joins) drawn for this product.

const P = {
  overview: '<rect x="3" y="3" width="6" height="8" rx="1"/><rect x="11" y="3" width="6" height="5" rx="1"/><rect x="11" y="10" width="6" height="7" rx="1"/><rect x="3" y="13" width="6" height="4" rx="1"/>',
  inbox: '<path d="M3 11.5 5.2 4.6A1.5 1.5 0 0 1 6.6 3.5h6.8a1.5 1.5 0 0 1 1.4 1.1L17 11.5V15a1.5 1.5 0 0 1-1.5 1.5h-11A1.5 1.5 0 0 1 3 15z"/><path d="M3 11.5h4l1 2h4l1-2h4"/>',
  investigate: '<path d="M5 2.5h6l4 4V9"/><path d="M11 2.5v4h4"/><path d="M5 2.5v15h4"/><circle cx="13.5" cy="13.5" r="3"/><path d="m15.7 15.7 2 2"/>',
  graph: '<circle cx="5" cy="5" r="2"/><circle cx="15" cy="7" r="2"/><circle cx="7" cy="15" r="2"/><circle cx="15" cy="15" r="1.6"/><path d="m6.8 5.6 6.3 1M5.6 6.9l1 6.2M8.9 14.6l4.6.4M14.6 9l.3 4.4"/>',
  temporal: '<path d="M2.5 15.5h15"/><path d="M3.5 12.5 7 9l3 2.5 3.5-5 3 2"/><path d="M3.5 3v12.5"/>',
  data: '<ellipse cx="10" cy="4.5" rx="6.5" ry="2"/><path d="M3.5 4.5v11c0 1.1 2.9 2 6.5 2s6.5-.9 6.5-2v-11"/><path d="M3.5 10c0 1.1 2.9 2 6.5 2s6.5-.9 6.5-2"/>',
  audit: '<path d="M10 2.5 4 5v4.6c0 3.7 2.5 6.6 6 7.9 3.5-1.3 6-4.2 6-7.9V5z"/><path d="m7.4 10 1.8 1.8 3.6-3.6"/>',
  eval: '<circle cx="10" cy="10" r="7"/><circle cx="10" cy="10" r="4"/><circle cx="10" cy="10" r="1"/>',
  settings: '<circle cx="10" cy="10" r="2.6"/><path d="M10 2.5v2M10 15.5v2M2.5 10h2M15.5 10h2M4.7 4.7l1.4 1.4M13.9 13.9l1.4 1.4M4.7 15.3l1.4-1.4M13.9 6.1l1.4-1.4"/>',
  user: '<circle cx="10" cy="7" r="3.2"/><path d="M3.8 17c.9-3 3.3-4.6 6.2-4.6s5.3 1.6 6.2 4.6"/>',
  logout: '<path d="M8 3.5H5a1.5 1.5 0 0 0-1.5 1.5v10A1.5 1.5 0 0 0 5 16.5h3"/><path d="M12.5 6.5 16 10l-3.5 3.5M16 10H8"/>',
  chat: '<path d="M3.5 5a1.5 1.5 0 0 1 1.5-1.5h10A1.5 1.5 0 0 1 16.5 5v7a1.5 1.5 0 0 1-1.5 1.5H9l-3.5 3v-3H5A1.5 1.5 0 0 1 3.5 12z"/><path d="M7 7.5h6M7 10h4"/>',
  ask: '<path d="M4 4.5h12a1 1 0 0 1 1 1V13a1 1 0 0 1-1 1H9l-4 3v-3H4a1 1 0 0 1-1-1V5.5a1 1 0 0 1 1-1z"/><path d="M8.3 7.9a1.8 1.8 0 1 1 2.5 1.6c-.5.2-.8.6-.8 1.1"/><path d="M10 12.3v.1"/>',
  play: '<path d="M6 4.2v11.6a.6.6 0 0 0 .9.5l9-5.8a.6.6 0 0 0 0-1L6.9 3.7a.6.6 0 0 0-.9.5z"/>',
  pause: '<path d="M7 4v12M13 4v12"/>',
  prev: '<path d="m12.5 4.5-5.5 5.5 5.5 5.5"/>',
  next: '<path d="m7.5 4.5 5.5 5.5-5.5 5.5"/>',
  chevron: '<path d="m7.5 4.5 5.5 5.5-5.5 5.5"/>',
  search: '<circle cx="9" cy="9" r="5.5"/><path d="m13 13 4 4"/>',
  filter: '<path d="M3 4.5h14l-5.5 6.5v5l-3-1.5V11z"/>',
  close: '<path d="m5 5 10 10M15 5 5 15"/>',
  check: '<path d="m4.5 10.5 3.5 3.5 7.5-8"/>',
  alert: '<path d="M10 3.2 2.8 16h14.4z"/><path d="M10 8v3.6"/><path d="M10 13.8v.1"/>',
  info: '<circle cx="10" cy="10" r="7"/><path d="M10 9v4.5"/><path d="M10 6.5v.1"/>',
  clock: '<circle cx="10" cy="10" r="7"/><path d="M10 6v4l2.5 2"/>',
  dataset: '<path d="M3.5 5.5a2 2 0 0 1 2-2h3l2 2h4a2 2 0 0 1 2 2v7a2 2 0 0 1-2 2h-9a2 2 0 0 1-2-2z"/>',
  link: '<path d="M8.5 11.5a3 3 0 0 0 4.2 0l2.6-2.6a3 3 0 0 0-4.2-4.2l-.8.8"/><path d="M11.5 8.5a3 3 0 0 0-4.2 0l-2.6 2.6a3 3 0 0 0 4.2 4.2l.8-.8"/>',
  layers: '<path d="m10 3 7 4-7 4-7-4z"/><path d="m3 10.5 7 4 7-4"/><path d="m3 14 7 4 7-4"/>',
  panel: '<rect x="3" y="3.5" width="14" height="13" rx="1.5"/><path d="M8 3.5v13"/>',
};

/** Status glyphs (filled shapes, 10px) so risk states are distinguishable without colour. */
const G = {
  triangle: '<path d="M5 .8 9.6 9.2H.4z" fill="currentColor"/>',
  diamond: '<path d="M5 .4 9.6 5 5 9.6.4 5z" fill="currentColor"/>',
  hexagon: '<path d="M5 .5 9 2.8v4.4L5 9.5 1 7.2V2.8z" fill="currentColor"/>',
  circle: '<circle cx="5" cy="5" r="4.2" fill="currentColor"/>',
  "circle-open": '<circle cx="5" cy="5" r="3.6" fill="none" stroke="currentColor" stroke-width="1.6"/>',
};

export function icon(name, label = "") {
  const body = P[name] || P.info;
  const a11y = label ? `role="img" aria-label="${label}"` : 'aria-hidden="true"';
  return `<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" ${a11y}>${body}</svg>`;
}

export function glyph(name) {
  return `<svg class="status__glyph" viewBox="0 0 10 10" aria-hidden="true">${G[name] || G.circle}</svg>`;
}

export const ICON_NAMES = Object.keys(P);
