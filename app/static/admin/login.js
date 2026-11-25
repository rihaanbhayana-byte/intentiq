// Sign-in form. The password goes only to the server over this origin; the session lives in an HttpOnly cookie
// the page can't read. The CSRF token is fetched again by the console from /admin/api/me.
const f = document.getElementById("f"), err = document.getElementById("err"), go = document.getElementById("go");
const next = (() => { const n = new URLSearchParams(location.search).get("next") || "/admin"; return /^\/admin(\/[a-z]+)?$/.test(n) ? n : "/admin"; })();
f.addEventListener("submit", async (e) => {
  e.preventDefault();
  err.textContent = "";
  const username = f.username.value.trim(), password = f.password.value;
  if (!username || !password) { err.textContent = "Enter your username and password."; return; }
  go.disabled = true; go.textContent = "Signing in…";
  try {
    const r = await fetch("/admin/api/login", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ username, password }), credentials: "same-origin" });
    const d = await r.json().catch(() => ({}));
    if (r.ok) { location.replace(next); return; }
    err.textContent = d.detail || `Sign-in failed (${r.status}).`;
    f.password.value = ""; f.password.focus();
  } catch { err.textContent = "Can't reach the server. Is it running?"; }
  go.disabled = false; go.textContent = "Sign in";
});
