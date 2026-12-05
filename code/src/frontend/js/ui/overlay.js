// Overlays: tooltip, toasts, confirm dialog and side drawer. One instance of each, created lazily.
import { html, raw } from "./dom.js";
import { icon } from "./icons.js";

let tipEl;
export function showTip(content, x, y) {
  if (!tipEl) {
    tipEl = document.createElement("div");
    tipEl.className = "tooltip";
    tipEl.setAttribute("role", "tooltip");
    document.body.append(tipEl);
  }
  tipEl.innerHTML = String(content);
  tipEl.hidden = false;
  const r = tipEl.getBoundingClientRect();
  const left = Math.min(window.innerWidth - r.width - 8, x + 14);
  const top = y + r.height + 18 > window.innerHeight ? y - r.height - 12 : y + 14;
  tipEl.style.left = `${Math.max(8, left)}px`;
  tipEl.style.top = `${Math.max(8, top)}px`;
}
export function hideTip() { if (tipEl) tipEl.hidden = true; }

let toastHost;
export function toast(message, { tone = "info", timeout = 4200 } = {}) {
  if (!toastHost) {
    toastHost = document.createElement("div");
    toastHost.className = "toasts";
    toastHost.setAttribute("aria-live", "polite");
    document.body.append(toastHost);
  }
  const el = document.createElement("div");
  el.className = `toast toast--${tone}`;
  el.innerHTML = String(html`${raw(icon(tone === "error" ? "alert" : tone === "success" ? "check" : "info"))}<span>${message}</span>`);
  toastHost.append(el);
  setTimeout(() => { el.classList.add("toast--out"); setTimeout(() => el.remove(), 250); }, timeout);
}

/** Promise<boolean>. Used for every action that changes engine state. */
export function confirmDialog({ title, body = "", confirm = "Confirm", danger = false }) {
  return new Promise((resolve) => {
    const dlg = document.createElement("dialog");
    dlg.className = "dialog";
    dlg.innerHTML = String(html`<form method="dialog">
      <h2 class="dialog__title">${title}</h2>
      <div class="dialog__body">${body}</div>
      <div class="dialog__actions">
        <button class="btn btn--secondary" value="cancel">Cancel</button>
        <button class="btn ${danger ? "btn--danger" : "btn--primary"}" value="ok" autofocus>${confirm}</button>
      </div></form>`);
    document.body.append(dlg);
    dlg.addEventListener("close", () => { resolve(dlg.returnValue === "ok"); dlg.remove(); });
    dlg.showModal();
  });
}

let drawerEl;
export function openDrawer({ title, subtitle = "", body }) {
  if (!drawerEl) {
    drawerEl = document.createElement("aside");
    drawerEl.className = "drawer";
    drawerEl.setAttribute("aria-modal", "false");
    document.body.append(drawerEl);
    drawerEl.addEventListener("click", (e) => { if (e.target.closest("[data-drawer-close]")) closeDrawer(); });
    document.addEventListener("keydown", (e) => { if (e.key === "Escape" && drawerEl.classList.contains("drawer--open")) closeDrawer(); });
  }
  drawerEl.innerHTML = String(html`<header class="drawer__header"><div class="stack grow"><h2 class="t-h3 truncate">${title}</h2>${subtitle ? html`<span class="t-meta">${subtitle}</span>` : ""}</div>
    <button class="btn btn--ghost btn--icon" data-drawer-close aria-label="Close">${raw(icon("close"))}</button></header>
    <div class="drawer__body">${body}</div>`);
  drawerEl.classList.add("drawer--open");
  drawerEl.querySelector("[data-drawer-close]").focus();
  return drawerEl;
}
export function closeDrawer() { drawerEl?.classList.remove("drawer--open"); }
