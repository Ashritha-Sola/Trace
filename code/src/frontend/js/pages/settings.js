// Settings: account (password, sign out), user management (admin) and the AI assistant configuration.
// The API key is never entered here: it is read from the server environment (LLM_API_KEY) only.
import { actions, endpoints } from "../api.js";
import { $, html, mount, raw } from "../ui/dom.js";
import { icon } from "../ui/icons.js";
import { errorState, panel, skeletonRows } from "../ui/components.js";
import { confirmDialog, toast } from "../ui/overlay.js";
import { pageHeader } from "./common.js";
import { signOut } from "../session.js";

const FIELDS = [
  ["enabled", "Use an AI model", "bool", "When off, Trace answers deterministically from the evidence store."],
  ["base_url", "Endpoint (OpenAI-compatible)", "text", "e.g. https://generativelanguage.googleapis.com/v1beta/openai or http://localhost:11434/v1 for a local Ollama."],
  ["model", "Model", "text", "Model name served by the endpoint."],
  ["api_key_required", "Endpoint needs an API key", "bool", "Turn off for keyless local endpoints (Ollama, LM Studio, vLLM)."],
  ["temperature", "Temperature", "number:0:2:0.05", "Lower is more literal. 0–0.3 recommended for evidence work."],
  ["max_tokens", "Max reply tokens", "number:16:8192:1", ""],
  ["timeout_s", "Timeout (seconds)", "number:1:120:1", "After this the deterministic answer is shown instead."],
  ["history_turns", "Conversation memory (turns)", "number:0:50:1", "Previous question/answer pairs sent with each new question."],
  ["citation_mode", "Citation Guard", "select:lenient|strict", "strict: every sentence must cite evidence. lenient: connective sentences allowed; unknown ids are always removed."],
  ["system_prompt", "Chat system prompt", "textarea", ""],
  ["narrator_prompt", "Narration prompt", "textarea", "Used to narrate each hypothesis."],
];

function field([key, label, kind, help], cfg, overridden, editable) {
  const v = cfg[key];
  const dis = editable ? "" : raw("disabled");
  const badge = overridden.includes(key) ? html`<span class="chip chip--active" title="Saved override (differs from file/env default)">custom</span>` : "";
  let control;
  if (kind === "bool") control = html`<label class="row gap-3"><input type="checkbox" name="${key}" ${v ? raw("checked") : ""} ${dis}><span class="t-dense">${v ? "On" : "Off"}</span></label>`;
  else if (kind === "textarea") control = html`<textarea class="input textarea" name="${key}" rows="6" maxlength="8000" ${dis}>${v ?? ""}</textarea>`;
  else if (kind.startsWith("select:")) control = html`<select class="select" name="${key}" ${dis}>${kind.slice(7).split("|").map((o) => html`<option value="${o}" ${o === v ? raw("selected") : ""}>${o}</option>`)}</select>`;
  else if (kind.startsWith("number:")) { const [, min, max, step] = kind.split(":"); control = html`<input class="input" type="number" name="${key}" min="${min}" max="${max}" step="${step}" value="${v ?? ""}" ${dis}>`; }
  else control = html`<input class="input" type="text" name="${key}" value="${v ?? ""}" autocomplete="off" spellcheck="false" ${dis}>`;
  return html`<label class="field"><span class="field__label row gap-3">${label}${badge}</span>${control}${help ? html`<span class="t-meta">${help}</span>` : ""}</label>`;
}

function readForm(form, cfg) {
  const patch = {};
  FIELDS.forEach(([key, , kind]) => {
    const el = form.elements[key];
    if (!el) return;
    let v;
    if (kind === "bool") v = el.checked;
    else if (kind.startsWith("number:")) v = Number(el.value);
    else v = el.value;
    if (v !== cfg[key]) patch[key] = v;
  });
  return patch;
}

function assistantPanel(view, editable) {
  const c = view.config;
  const status = view.mode === "llm"
    ? html`<span class="verify">${raw(icon("check"))}AI model active · ${c.model}</span>`
    : html`<span class="verify verify--bad">${raw(icon("info"))}Deterministic mode${!view.api_key_configured && c.api_key_required && c.enabled ? " — no LLM_API_KEY set on the server" : ""}</span>`;
  return panel({
    title: "AI assistant",
    subtitle: "Applies to the Assistant chat, the Ask tabs and hypothesis narration.",
    actions: editable ? html`<button class="btn btn--secondary btn--sm" id="asst-test">${raw(icon("play"))}Test connection</button>` : "",
    body: html`<div class="stack gap-5">
      <div class="row gap-5 wrap">${status}<span class="t-meta">API key: ${view.api_key_configured ? "configured in the server environment" : "not configured"}</span></div>
      ${view.last_error ? html`<div class="banner banner--warn">${raw(icon("alert"))}<span>Last model error: ${view.last_error}</span></div>` : ""}
      ${editable ? "" : html`<div class="banner banner--info">${raw(icon("info"))}<span>Only administrators can change these settings.</span></div>`}
      <form id="asst-form" class="form-grid">${FIELDS.map((f) => field(f, c, view.overridden, editable))}
        ${editable ? html`<div class="row gap-3 form-grid__full"><button class="btn btn--primary">${raw(icon("check"))}Save</button><button type="button" class="btn btn--ghost" id="asst-reset" ${view.overridden.length ? "" : raw("disabled")}>Reset to defaults</button><span class="t-meta ml-auto" id="asst-test-out"></span></div>` : ""}
      </form>
    </div>`,
  });
}

function accountPanel(st) {
  if (!st.auth_enabled) {
    return panel({ title: "Account", body: html`<div class="banner banner--info">${raw(icon("info"))}<span>Authentication is disabled on this server (TRACE_AUTH_ENABLED=false). Everyone acts as the local administrator.</span></div>` });
  }
  const u = st.user || {};
  return panel({
    title: "Account",
    actions: html`<button class="btn btn--secondary btn--sm" id="sign-out">${raw(icon("logout"))}Sign out</button>`,
    body: html`<div class="stack gap-6">
      <dl class="kv kv--compact"><dt>User</dt><dd>${u.username}</dd><dt>Role</dt><dd>${u.role}</dd><dt>Database</dt><dd>${st.database}</dd></dl>
      <form id="pw-form" class="stack gap-4" autocomplete="off">
        <div class="t-overline">Change password</div>
        <label class="field"><span class="field__label">Current password</span><input class="input" type="password" name="current" required autocomplete="current-password"></label>
        <label class="field"><span class="field__label">New password (10+ characters)</span><input class="input" type="password" name="next" minlength="10" required autocomplete="new-password"></label>
        <div><button class="btn btn--secondary btn--sm">Change password</button></div>
      </form>
    </div>`,
  });
}

function usersPanel(st) {
  if (!st.auth_enabled || st.user?.role !== "admin") return "";
  return panel({
    title: "Users",
    subtitle: "Create analyst accounts. Self sign-up is closed after the first (admin) account unless TRACE_ALLOW_REGISTRATION=true.",
    body: html`<form id="user-form" class="row gap-4 wrap" autocomplete="off">
      <label class="field grow"><span class="field__label">Username</span><input class="input" name="username" pattern="[A-Za-z0-9_.\\-]{3,64}" required></label>
      <label class="field grow"><span class="field__label">Initial password (10+ characters)</span><input class="input" type="password" name="password" minlength="10" required autocomplete="new-password"></label>
      <div class="field"><span class="field__label">&nbsp;</span><button class="btn btn--primary">${raw(icon("user"))}Create analyst</button></div>
    </form>`,
  });
}

export default {
  async render(root, ctx) {
    mount(root, html`<div class="page">${pageHeader({ title: "Settings", subtitle: "Account, users and the AI assistant." })}<div id="set-host">${skeletonRows(6)}</div></div>`);
    let st;
    let view;
    try {
      [st, view] = await Promise.all([endpoints.authStatus(), endpoints.assistantConfig()]);
    } catch (err) {
      mount($("#set-host", root), errorState({ title: "Could not load settings", body: err.message, retry: true }));
      return null;
    }
    const editable = !st.auth_enabled || st.user?.role === "admin";
    const draw = () => mount($("#set-host", root), html`<div class="stack gap-6">${accountPanel(st)}${usersPanel(st)}${assistantPanel(view, editable)}</div>`);
    draw();

    root.addEventListener("submit", async (e) => {
      e.preventDefault();
      const f = e.target;
      try {
        if (f.id === "asst-form") {
          const patch = readForm(f, view.config);
          if (!Object.keys(patch).length) return toast("Nothing changed.");
          view = await actions.updateAssistant(patch);
          toast("Assistant settings saved.", { tone: "success" });
          draw();
        } else if (f.id === "pw-form") {
          await actions.changePassword(f.current.value, f.next.value);
          f.reset();
          toast("Password changed. Other sessions were signed out.", { tone: "success" });
        } else if (f.id === "user-form") {
          const r = await actions.register(f.username.value.trim(), f.password.value);
          f.reset();
          toast(`Created ${r.user.role} account “${r.user.username}”.`, { tone: "success" });
        }
      } catch (err) {
        toast(err.message, { tone: "error", timeout: 7000 });
      }
    });
    root.addEventListener("click", async (e) => {
      if (e.target.closest("#sign-out")) return signOut();
      if (e.target.closest("#asst-reset")) {
        const ok = await confirmDialog({ title: "Reset assistant settings?", body: html`<p>Saved overrides are removed and the defaults from <span class="t-mono">config/assistant.yaml</span> and the environment apply again.</p>`, confirm: "Reset" });
        if (!ok) return;
        try { view = await actions.resetAssistant(); toast("Assistant settings reset.", { tone: "success" }); draw(); } catch (err) { toast(err.message, { tone: "error" }); }
      }
      const t = e.target.closest("#asst-test");
      if (t) {
        const out = $("#asst-test-out", root);
        t.disabled = true;
        if (out) out.textContent = "Testing…";
        try {
          const r = await actions.testAssistant();
          if (out) out.textContent = `${r.ok ? "✓" : "✗"} ${r.message}${r.latency_ms ? ` (${r.latency_ms} ms)` : ""}`;
        } catch (err) { if (out) out.textContent = `✗ ${err.message}`; }
        t.disabled = false;
      }
    });
    root.addEventListener("change", (e) => {
      if (e.target.type === "checkbox") e.target.nextElementSibling.textContent = e.target.checked ? "On" : "Off";
    });
    return null;
  },
};

