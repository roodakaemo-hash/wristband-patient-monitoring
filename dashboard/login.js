// Sign-in page. Closed system: no sign-up here; accounts are issued by the administrator.
const $ = (s) => document.querySelector(s);

(async () => {
  // Already signed in? Go straight to the dashboard.
  const me = await fetch("/api/auth/me").catch(() => null);
  if (me && me.ok) location.replace("/");
})();

$("#login-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = e.currentTarget, btn = f.querySelector("button");
  $("#login-err").textContent = "";
  btn.disabled = true;
  try {
    const r = await fetch("/api/auth/login", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username: f.username.value.trim(), password: f.password.value }) });
    const data = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(typeof data.detail === "string" ? data.detail.slice(0, 200) : "Sign-in failed.");
    location.replace("/");
  } catch (err) {
    $("#login-err").textContent = err.message === "Failed to fetch" ? "Backend not reachable." : err.message;
    f.password.value = "";
    f.password.focus();
  } finally { btn.disabled = false; }
});
