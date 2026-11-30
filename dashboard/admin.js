// Admin page: user accounts and the audit log. All text is set with textContent (no HTML injection).
// Uses $, me and boot() from common.js.
const fmt = (ts) => (ts ? new Date(ts * 1000).toLocaleString([], { month: "short", day: "numeric",
  hour: "2-digit", minute: "2-digit" }) : "never");

async function api(url, opts = {}) {
  const r = await fetch(url, { ...opts, headers: opts.body ? { "Content-Type": "application/json" } : undefined });
  if (r.status === 401) { location.replace("/login.html"); throw new Error("Please log in"); }
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof data.detail === "string" ? data.detail.slice(0, 200) : `Failed (${r.status})`);
  return data;
}

function button(label, onClick) {
  const b = document.createElement("button");
  b.type = "button"; b.className = "btn-ghost btn-small"; b.textContent = label;
  b.addEventListener("click", onClick);
  return b;
}

async function change(user, changes) {
  $("#users-err").textContent = "";
  try { await api(`/api/admin/users/${encodeURIComponent(user.id)}`, { method: "PUT", body: JSON.stringify(changes) }); }
  catch (err) { $("#users-err").textContent = err.message; }
  refresh();
}

async function refreshUsers() {
  const users = await api("/api/admin/users");
  const body = $("#users");
  body.replaceChildren();
  for (const u of users) {
    const tr = document.createElement("tr");
    if (!u.active) tr.className = "inactive";
    for (const text of [u.display_name, u.username, u.role === "admin" ? "Admin" : "Nurse",
                        u.active ? "Active" : "Disabled", fmt(u.last_login)]) {
      const td = document.createElement("td"); td.textContent = text; tr.append(td);
    }
    const td = document.createElement("td"); td.className = "actions";
    if (u.role === "admin") {
      // Admin accounts (including their passwords) are managed only on the host computer.
      const s = document.createElement("span"); s.className = "sub"; s.textContent = "Managed on the host computer";
      td.append(s);
    } else {
      td.append(button(u.active ? "Disable" : "Enable", () => change(u, { active: !u.active })));
      td.append(button("Reset password", () => openReset(u)));
    }
    tr.append(td);
    body.append(tr);
  }
}

async function refreshAudit() {
  const rows = await api("/api/admin/audit?limit=200");
  const body = $("#audit");
  body.replaceChildren();
  for (const r of rows) {
    const tr = document.createElement("tr");
    for (const text of [fmt(r.ts), r.username, r.action, r.detail]) {
      const td = document.createElement("td"); td.textContent = text || ""; tr.append(td);
    }
    if (r.action === "login failed") tr.className = "lv-warning";
    body.append(tr);
  }
}

async function refresh() {
  try { await Promise.all([refreshUsers(), refreshAudit()]); }
  catch (err) { $("#users-err").textContent = err.message; }
}

$("#add-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = e.currentTarget;
  $("#add-err").textContent = "";
  try {
    await api("/api/admin/users", { method: "POST", body: JSON.stringify({
      display_name: f.display_name.value.trim(), username: f.username.value.trim(),
      password: f.password.value, role: "nurse" }) });
    f.reset();
    refresh();
  } catch (err) { $("#add-err").textContent = err.message; }
});

let resetUser = null;
function openReset(u) {
  resetUser = u;
  $("#pw-user").textContent = u.display_name;
  $("#pw-form").reset();
  $("#pw-err").textContent = "";
  $("#pw-dialog").showModal();
}
$("#pw-cancel").addEventListener("click", () => $("#pw-dialog").close());
$("#pw-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  try {
    await api(`/api/admin/users/${encodeURIComponent(resetUser.id)}`, { method: "PUT",
      body: JSON.stringify({ password: e.currentTarget.password.value }) });
    $("#pw-dialog").close();
    refresh();
  } catch (err) { $("#pw-err").textContent = err.message; }
});

// Sign-in check, log out, sound and the notifications panel (alerts of every wristband stay visible
// on this page too) come from common.js, which is loaded first.
boot(() => {
  if (me.role !== "admin") { location.replace("/"); return; }
  $("#who").textContent = `${me.display_name} (Admin)`;
  refresh();
  setInterval(refreshAudit, 10000);
});
