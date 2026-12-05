// Session: sign-in / first-admin setup screen and sign-out. The session itself is an HttpOnly cookie set by
// the server, so no token is ever stored in JavaScript-accessible storage.
import { actions, endpoints } from "./api.js";
import { $, html, mount, raw } from "./ui/dom.js";
import { icon } from "./ui/icons.js";

export const session = { status: null };

export async function refreshStatus() {
  session.status = await endpoints.authStatus();
  return session.status;
}

export function needsSignIn() {
  const st = session.status;
  return Boolean(st && st.auth_enabled && !st.authenticated);
}

/** Full-screen sign-in. Resolves once the user is signed in. */
export function showSignIn(message = "") {
  return new Promise((resolve) => {
    const st = session.status || {};
    const setup = st.bootstrap_required;
    let mode = setup ? "register" : "login";
    document.getElementById("app").hidden = true;
    let host = document.getElementById("auth");
    if (!host) {
      host = document.createElement("div");
      host.id = "auth";
      host.className = "auth";
      document.body.appendChild(host);
    }
    const draw = (msg = message) => mount(host, html`<main class="auth__card panel" aria-labelledby="auth-title">
      <div class="panel__body stack gap-6">
        <div class="row gap-3">${raw(icon("eval"))}<div><h1 class="t-h1" id="auth-title">Trace</h1><p class="t-meta">Emerging risk intelligence</p></div></div>
        ${setup ? html`<div class="banner banner--info">${raw(icon("info"))}<span>No accounts exist yet. Create the first account — it becomes the administrator.</span></div>` : ""}
        ${msg ? html`<div class="banner banner--warn" role="alert">${raw(icon("alert"))}<span>${msg}</span></div>` : ""}
        <form id="auth-form" class="stack gap-5">
          <label class="field"><span class="field__label">Username</span><input class="input" name="username" autocomplete="username" required autofocus></label>
          <label class="field"><span class="field__label">Password${mode === "register" ? " (10+ characters)" : ""}</span><input class="input" type="password" name="password" autocomplete="${mode === "register" ? "new-password" : "current-password"}" ${mode === "register" ? raw('minlength="10"') : ""} required></label>
          <button class="btn btn--primary">${mode === "register" ? "Create account" : "Sign in"}</button>
        </form>
        ${!setup && st.registration_open ? html`<button class="btn btn--ghost btn--sm" id="auth-switch">${mode === "login" ? "Need an account? Register" : "Have an account? Sign in"}</button>` : ""}
        <p class="t-meta">Trace supports investigation; it does not make risk decisions. All activity is recorded in the audit trail.</p>
      </div>
    </main>`);
    draw();
    host.onclick = (e) => {
      if (e.target.closest("#auth-switch")) { mode = mode === "login" ? "register" : "login"; draw(""); }
    };
    host.onsubmit = async (e) => {
      e.preventDefault();
      const f = e.target;
      const btn = f.querySelector("button");
      btn.disabled = true;
      try {
        if (mode === "register") await actions.register(f.username.value.trim(), f.password.value);
        else await actions.login(f.username.value.trim(), f.password.value);
        await refreshStatus();
        host.remove();
        document.getElementById("app").hidden = false;
        resolve();
      } catch (err) {
        draw(err.message);
        const u = $("input[name=username]", host);
        if (u) u.value = f.username.value;
      }
    };
  });
}

export async function signOut() {
  try { await actions.logout(); } catch { /* already signed out */ }
  location.hash = "";
  location.reload();
}
