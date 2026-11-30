// List page: the wristband table and the demo simulation button. Choosing a row opens that
// patient's own page (patient.html?device=ID). Notifications come from common.js.
function renderDevices() {
  const body = $("#dev-rows");
  // rebuild only when something shown in the table changed, so a focused row keeps the keyboard focus
  const sig = JSON.stringify(devs.map((d) => [d.id, d.online, d.simulated, d.status, d.name, d.room,
    d.alerts.map((a) => [a.level, a.acked, a.message])]));
  if (sig === body.dataset.sig) return;
  body.dataset.sig = sig;
  keepFocus(body, () => fillDevices(body));
}
function fillDevices(body) {
  body.replaceChildren();
  if (!devs.length) {
    const tr = document.createElement("tr"); const td = document.createElement("td");
    td.colSpan = 4; td.textContent = "No wristbands"; tr.append(td); body.append(tr); return;
  }
  for (const d of devs) {
    const tr = document.createElement("tr");
    tr.className = [!d.online ? "offline" : "", worst(d.alerts)].filter(Boolean).join(" ");
    tr.tabIndex = 0;
    tr.dataset.fk = `row:${d.id}`;
    tr.setAttribute("role", "link");
    const open = d.alerts.filter((a) => !a.acked);
    tr.title = open.length ? open.map((a) => a.message).join("\n") : (d.online ? "Online" : "Offline");
    const idTd = document.createElement("td");
    const dot = document.createElement("span"); dot.className = `dev-dot${d.online ? " on" : ""}`;
    idTd.append(dot, document.createTextNode(d.id));
    if (d.simulated) { const t = document.createElement("span"); t.className = "demo-tag"; t.textContent = "Demo"; idTd.append(t); }
    // a real wristband that registered itself and has no patient yet: any nurse can open it and add the patient
    const isNew = !d.simulated && !d.name;
    if (isNew) { const t = document.createElement("span"); t.className = "demo-tag new-tag"; t.textContent = "New"; idTd.append(t); }
    tr.append(idTd);
    for (const c of [d.status || "Not set", d.name || (isNew ? "New wristband: open it to add the patient" : "No patient recorded"), d.room || "-"]) {
      const td = document.createElement("td"); td.textContent = c; tr.append(td);
    }
    tr.addEventListener("click", () => openPatient(d.id));
    tr.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); openPatient(d.id); } });
    body.append(tr);
  }
}
onDevices = (r) => {
  renderDevices();
  const sim = r.simulation;
  $("#sim-status").textContent = sim.running ? `Simulation running (${sim.devices.length} demo wristbands)` : "";
  const btn = $("#sim-run");
  btn.hidden = !me;
  btn.textContent = sim.running ? "Stop simulation" : "Run simulation";
  btn.dataset.running = sim.running ? "1" : "";
};
$("#sim-run").addEventListener("click", async (e) => {
  const btn = e.currentTarget;
  btn.disabled = true;
  try {
    const r = await fetch(btn.dataset.running ? "/api/sim/stop" : "/api/sim/start", { method: "POST" });
    if (!r.ok) $("#sim-status").textContent = errText(await r.json().catch(() => ({})), "Could not change the simulation.");
  } catch { $("#sim-status").textContent = "Backend not reachable."; }
  finally { btn.disabled = false; refreshDevices(); refreshNotifLog(); }
});

// ---------- discharge logs (PDF + CSV by CPR) ----------
let dcFilter = "";
async function refreshDischarges() {
  let rows;
  try { rows = await getJSON("/api/discharges?limit=50" + (dcFilter ? "&national_id=" + dcFilter : "")); }
  catch { $("#dc-err").textContent = "Could not load the discharge logs."; return; }
  $("#dc-err").textContent = "";
  const body = $("#dc-rows");
  const sig = JSON.stringify([dcFilter, rows.map((d) => d.id)]);
  if (sig === body.dataset.sig) return;            // unchanged: keep the table (and the keyboard focus)
  body.dataset.sig = sig;
  body.replaceChildren();
  if (!rows.length) {
    const tr = document.createElement("tr"); const td = document.createElement("td");
    td.colSpan = 4; td.textContent = dcFilter ? `No discharge logs for CPR ${dcFilter}` : "No patients discharged yet";
    tr.append(td); body.append(tr); return;
  }
  const day = (ts) => new Date(ts * 1000).toLocaleDateString([], { day: "numeric", month: "short", year: "numeric" });
  for (const d of rows) {
    const tr = document.createElement("tr");
    const stay = d.admitted ? `${day(d.admitted)} to ${day(d.ts)} · ${d.device}` : `until ${day(d.ts)} · ${d.device}`;
    for (const c of [d.national_id, d.name || "-", stay]) {
      const td = document.createElement("td"); td.textContent = c; tr.append(td);
    }
    const td = document.createElement("td");
    for (const kind of ["pdf", "csv"]) {
      const a = document.createElement("a");
      a.href = `/api/discharges/${d.id}/${kind}`;
      a.textContent = kind.toUpperCase();
      if (kind === "pdf") a.target = "_blank";
      td.append(a, kind === "pdf" ? " · " : "");
    }
    tr.append(td);
    body.append(tr);
  }
}
$("#dc-search").addEventListener("submit", (e) => {
  e.preventDefault();
  const v = e.currentTarget.cpr.value.replace(/\s+/g, "");
  if (v && !/^\d{9}$/.test(v)) { $("#dc-err").textContent = "National ID (CPR) must be exactly 9 digits"; return; }
  dcFilter = v;
  refreshDischarges();
});
$("#dc-all").addEventListener("click", () => { dcFilter = ""; $("#dc-search").cpr.value = ""; refreshDischarges(); });

boot(() => { refreshDischarges(); setInterval(refreshDischarges, 15000); });
