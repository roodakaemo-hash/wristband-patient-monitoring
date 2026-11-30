// Patient page (patient.html?device=ID): one wristband's patient record, live values, history,
// care notes, AI review and event log. Notifications of ALL wristbands stay on the right (common.js).

// ---------- state ----------
async function refreshState() {
  let s;
  try {
    s = await getJSON(q("/api/state"));
  } catch {
    $("#conn").className = "pill pill-off";
    $("#conn").textContent = "Backend not reachable";
    return;
  }

  const conn = $("#conn");
  if (!s.ever_seen) { conn.className = "pill pill-wait"; conn.textContent = "Waiting for wristband"; }
  else if (s.online && s.latest && s.latest.sleep) { conn.className = "pill pill-wait"; conn.textContent = "Wristband asleep (not worn)"; }
  else if (s.online) { conn.className = "pill pill-ok"; conn.textContent = "Wristband online"; }
  else { conn.className = "pill pill-off"; conn.textContent = `Offline, last data ${ago(s.last_seen_ago)}`; }

  const v = s.latest || {};
  const stale = !s.online;
  const groups = {};
  for (const a of s.alerts) groups[a.group] = groups[a.group] === "critical" ? "critical" : a.level;

  // Why a value is missing. "Poor signal" = on the skin, settled, but no reliable reading right now.
  const poor = v.contact && !v.settling && !v.moving && !v.sleep;
  const sigHint = v.sleep ? "Sleep mode: band not worn" : !v.contact ? "No skin contact" : v.settling ? "Settling..." : v.moving ? "Moving: HR/SpO2 paused"
    : groups.pulse ? "No pulse found" : "Poor signal";
  // When the current value is missing, say when the last valid one was (never shown as current).
  const lastTxt = (k, unit) => {
    const lv = (s.last_valid || {})[k];
    return lv ? ` · last ${lv.value}${unit} at ${fmtTime(lv.ts)}` : "";
  };
  const hrLevel = groups.hr === "critical" || groups.pulse === "critical" ? "critical" : groups.hr || groups.pulse;
  setTile("t-hr", v.hr ?? "--", v.hr == null ? sigHint + (v.contact ? lastTxt("hr", " bpm") : "") : "", hrLevel, stale);
  setTile("t-spo2", v.spo2 ?? "--", v.spo2 == null ? sigHint + (v.contact ? lastTxt("spo2", " %") : "") : "", groups.spo2, stale);
  setTile("t-temp", v.temp_c != null ? v.temp_c.toFixed(1) : "--", v.contact ? "" : "Not on skin, room temp", groups.temp, stale);
  setTile("t-motion", v.activity_mg ?? "--", v.moving ? "Moving" : v.activity_mg != null ? "Still" : "", groups.fall, stale);
  setTile("t-signal", v.contact == null ? "--" : v.sleep ? "Sleep" : !v.contact ? "None" : v.settling ? "Settling"
          : (poor && v.hr == null) ? "Poor" : "Good",
          v.ir != null ? `IR ${v.ir.toLocaleString()}` : "", groups.signal, stale);
  setTile("t-batt", v.battery_pct ?? "--", v.battery_mv ? `${(v.battery_mv / 1000).toFixed(2)} V${v.charging ? ", charging" : ""}` : "",
          groups.battery, stale);
}

// ---------- charts ----------
function drawChart(canvas, points, field, color, opts) {
  const dpr = window.devicePixelRatio || 1;
  const w = canvas.clientWidth, h = canvas.clientHeight;
  canvas.width = w * dpr; canvas.height = h * dpr;
  const ctx = canvas.getContext("2d");
  ctx.scale(dpr, dpr);
  ctx.clearRect(0, 0, w, h);

  const pad = { l: 40, r: 8, t: 8, b: 20 };
  const now = Date.now() / 1000, t0 = now - minutes * 60;
  const vals = points.filter((p) => p[field] != null);
  let lo = opts.min, hi = opts.max;
  for (const p of vals) { lo = Math.min(lo, p[field]); hi = Math.max(hi, p[field]); }
  if (hi - lo < 1e-6) hi = lo + 1;
  const x = (t) => pad.l + ((t - t0) / (now - t0)) * (w - pad.l - pad.r);
  const y = (v) => pad.t + (1 - (v - lo) / (hi - lo)) * (h - pad.t - pad.b);

  // grid + labels
  ctx.strokeStyle = cssVar("--line"); ctx.fillStyle = cssVar("--muted");
  ctx.font = "11px system-ui, sans-serif"; ctx.lineWidth = 1;
  for (let i = 0; i <= 3; i++) {
    const v = lo + ((hi - lo) * i) / 3, yy = Math.round(y(v)) + 0.5;
    ctx.beginPath(); ctx.moveTo(pad.l, yy); ctx.lineTo(w - pad.r, yy); ctx.stroke();
    ctx.textAlign = "right"; ctx.textBaseline = "middle";
    ctx.fillText(v.toFixed(opts.dec ?? 0), pad.l - 6, yy);
  }
  ctx.textAlign = "left"; ctx.textBaseline = "alphabetic";
  ctx.fillText(fmtTime(t0).slice(0, 5), pad.l, h - 4);
  ctx.textAlign = "right"; ctx.fillText("now", w - pad.r, h - 4);

  // threshold lines
  ctx.setLineDash([4, 4]); ctx.strokeStyle = cssVar("--warn-line");
  for (const th of opts.thresholds || []) {
    if (th < lo || th > hi) continue;
    const yy = Math.round(y(th)) + 0.5;
    ctx.beginPath(); ctx.moveTo(pad.l, yy); ctx.lineTo(w - pad.r, yy); ctx.stroke();
  }
  ctx.setLineDash([]);

  if (!vals.length) {
    ctx.textAlign = "center"; ctx.fillText("No data in this range", w / 2, h / 2);
    return;
  }
  // line, broken at gaps
  const gap = Math.max(3, bucket * 3);
  ctx.strokeStyle = color; ctx.lineWidth = 2; ctx.lineJoin = "round";
  ctx.beginPath();
  let prev = null;
  for (const p of vals) {
    if (prev && p.t - prev.t > gap) ctx.moveTo(x(p.t), y(p[field]));
    else if (!prev) ctx.moveTo(x(p.t), y(p[field]));
    else ctx.lineTo(x(p.t), y(p[field]));
    prev = p;
  }
  ctx.stroke();
}

let bucket = 1, lastPoints = [];
async function refreshHistory() {
  try {
    const h = await getJSON(q(`/api/history?minutes=${minutes}`));
    bucket = h.bucket_s; lastPoints = h.points;
    drawAll();
  } catch { /* backend down: state shows it */ }
}
function drawAll() {
  drawChart($("#c-hr"), lastPoints, "hr", cssVar("--c-hr"), { min: 50, max: 110, thresholds: [45, 130] });
  drawChart($("#c-spo2"), lastPoints, "spo2", cssVar("--c-spo2"), { min: 90, max: 100, thresholds: [92, 85] });
  drawChart($("#c-temp"), lastPoints, "temp_c", cssVar("--c-temp"), { min: 30, max: 37, dec: 1, thresholds: [38] });
  drawChart($("#c-act"), lastPoints, "activity_mg", cssVar("--c-act"), { min: 0, max: 100 });
}
document.querySelectorAll(".seg button").forEach((b) =>
  b.addEventListener("click", () => {
    document.querySelectorAll(".seg button").forEach((x) => x.classList.toggle("on", x === b));
    minutes = Number(b.dataset.min);
    refreshHistory();
  }));
window.addEventListener("resize", drawAll);
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", drawAll);

// ---------- event log ----------
const ACTION = { raised: "Raised", resolved: "Resolved", acked: "Acknowledged", info: "" };
async function refreshLog() {
  let rows;
  try { rows = await getJSON(q("/api/events?limit=100")); } catch { return; }
  const body = $("#log tbody");
  body.replaceChildren();
  if (!rows.length) {
    const tr = document.createElement("tr"); const td = document.createElement("td");
    td.colSpan = 4; td.textContent = "No events yet"; td.style.color = "var(--muted)";
    tr.append(td); body.append(tr); return;
  }
  for (const r of rows) {
    const tr = document.createElement("tr");
    const cells = [
      new Date(r.ts * 1000).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit" }),
      r.level, r.message, (ACTION[r.action] ?? r.action) + (r.note ? ` (${r.note})` : ""),
    ];
    cells.forEach((c, i) => {
      const td = document.createElement("td"); td.textContent = c;
      if (i === 1) td.className = `lv-${r.level}`;
      tr.append(td);
    });
    body.append(tr);
  }
}

// ---------- patient ----------
const P_LABELS = [["national_id", "National ID (CPR)"], ["condition", "Condition"], ["doctor", "Doctor"], ["allergies", "Allergies"],
                  ["medications", "Medications"], ["notes", "General notes"]];
let patient = {};
const fmtDate = (ts) => new Date(ts * 1000).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });

async function refreshPatient() {
  try { patient = await getJSON(q("/api/patient")); } catch { return; }
  const has = Object.entries(patient).some(([k, v]) => k !== "updated" && v != null && v !== "");
  $("#p-name").textContent = patient.name || (has ? "Unnamed patient" : "No patient recorded");
  const born = patient.birth_date ? `born ${new Date(patient.birth_date + "T00:00").toLocaleDateString([], { day: "numeric", month: "short", year: "numeric" })}` : null;
  const meta = [patient.age != null ? `${patient.age} years` : null, born, patient.sex, patient.room ? `Room ${patient.room}` : null]
    .filter(Boolean).join(" · ");
  $("#p-meta").textContent = has ? (meta || "") : "Add the patient's details and condition.";
  const st = $("#p-status");
  st.hidden = !patient.status;
  st.textContent = patient.status || "";
  st.className = "badge " + ({ "Stable": "b-ok", "Under observation": "b-watch", "Serious": "b-warn", "Critical": "b-crit" }[patient.status] || "");
  $("#p-discharge").hidden = !patient.national_id;
  $("#p-edit").textContent = patient.national_id ? "Edit patient" : "Add patient";
  const grid = $("#p-grid");
  grid.replaceChildren();
  for (const [k, label] of P_LABELS) {
    if (!patient[k]) continue;
    const dt = document.createElement("dt"); dt.textContent = label;
    const dd = document.createElement("dd"); dd.textContent = patient[k];
    grid.append(dt, dd);
  }
}

// ----- patient form: same rules as backend/patient_rules.py, checked before anything is sent -----
const dlg = $("#p-dialog"), form = $("#p-form");
const L = "\\p{L}";
const NAME_RE = new RegExp(`^${L}+(?:(?:[.'\\-]| |\\. )${L}+)*\\.?$`, "u");
const ROOM_RE = /^[A-Za-z0-9]+(?:[ \/\-][A-Za-z0-9]+)*$/;
const letters = (t) => (t.match(/\p{L}/gu) || []).length;
const isoDay = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
function ageOn(birthIso, today = new Date()) {
  const [y, m, d] = birthIso.split("-").map(Number);
  return today.getFullYear() - y - ((today.getMonth() + 1 < m || (today.getMonth() + 1 === m && today.getDate() < d)) ? 1 : 0);
}
function checkPatient(b) {
  const one = (t) => t.replace(/\s+/g, " ").trim();
  for (const k of ["name", "room", "doctor", "condition", "allergies"]) b[k] = one(b[k] || "");
  for (const k of ["medications", "notes"]) b[k] = (b[k] || "").trim();
  if (!b.name) return ["name", "Name is required"];
  if (!NAME_RE.test(b.name) || letters(b.name) < 2) return ["name", "Name may contain only letters, spaces, dots, apostrophes and hyphens"];
  b.national_id = (b.national_id || "").replace(/\s+/g, "");
  if (!b.national_id) return ["national_id", "National ID (CPR) is required"];
  if (!/^\d{9}$/.test(b.national_id)) return ["national_id", "National ID (CPR) must be exactly 9 digits"];
  if (!b.birth_date) return ["birth_date", "Birth date is required"];
  const bd = new Date(b.birth_date + "T00:00");
  if (isNaN(bd)) return ["birth_date", "Birth date is not a real date"];
  if (b.birth_date > isoDay(new Date())) return ["birth_date", "Birth date cannot be in the future"];
  if (ageOn(b.birth_date) > 120) return ["birth_date", "Birth date gives an age over 120 years"];
  const yymm = b.birth_date.slice(2, 4) + b.birth_date.slice(5, 7);       // CPR starts with the birth YYMM
  if (b.national_id.slice(0, 4) !== yymm) return ["national_id", `National ID (CPR) must start with the birth year and month (${yymm})`];
  if (!b.sex) return ["sex", "Sex is required"];
  if (!b.room) return ["room", "Room is required"];
  if (!ROOM_RE.test(b.room)) return ["room", "Room may contain only letters and digits, joined by a space, - or / (e.g. 204-A)"];
  if (!b.status) return ["status", "Status is required"];
  if (b.doctor && (!NAME_RE.test(b.doctor) || letters(b.doctor) < 2)) return ["doctor", "Doctor may contain only letters, spaces, dots, apostrophes and hyphens"];
  for (const [k, label] of [["condition", "Condition"], ["allergies", "Allergies"], ["medications", "Medications"], ["notes", "General notes"]]) {
    if (b[k] && letters(b[k]) < 2) return [k, `${label} must be written in words`];
  }
  return null;
}
function showAge() {
  const v = form.birth_date.value;
  $("#p-age").textContent = v && v <= isoDay(new Date()) && ageOn(v) <= 120 ? `(age ${ageOn(v)})` : "";
}
form.birth_date.addEventListener("input", showAge);
$("#p-edit").addEventListener("click", () => {
  for (const el of form.elements) if (el.name) { el.value = patient[el.name] ?? ""; el.setCustomValidity(""); }
  const today = new Date(), oldest = new Date();
  oldest.setFullYear(today.getFullYear() - 120);
  form.birth_date.max = isoDay(today);          // the calendar cannot pick a future date ...
  form.birth_date.min = isoDay(oldest);         // ... or an age over 120 years
  showAge();
  $("#p-err").textContent = "";
  dlg.showModal();
});
form.addEventListener("input", (e) => { if (e.target.setCustomValidity) e.target.setCustomValidity(""); $("#p-err").textContent = ""; });
$("#p-cancel").addEventListener("click", () => dlg.close());
form.addEventListener("submit", async (e) => {
  e.preventDefault();
  const body = {};
  for (const el of form.elements) if (el.name) body[el.name] = el.value;
  const problem = checkPatient(body);
  if (problem) {
    const [field, text] = problem;
    $("#p-err").textContent = text;
    form.elements[field].setCustomValidity(text);
    form.elements[field].focus();
    return;
  }
  for (const k of Object.keys(body)) if (body[k] === "") body[k] = null;
  let r;
  try {
    r = await fetch(q("/api/patient"), { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  } catch { $("#p-err").textContent = "Backend not reachable."; return; }
  if (!r.ok) { $("#p-err").textContent = errText(await r.json().catch(() => ({})), "Could not save."); return; }
  dlg.close();
  $("#p-done").textContent = "";
  // the page shows the data of the patient's CPR, so a returning patient's earlier history appears again
  refreshPatient(); refreshDevices(); refreshHistory(); refreshLog(); refreshNotes(); refreshAI();
});

// ---------- discharge: save the log (PDF + CSV by CPR) and free the wristband ----------
const dcDlg = $("#dc-dialog");
$("#p-discharge").addEventListener("click", () => {
  $("#dc-text").textContent = `Discharge ${patient.name || "this patient"} (CPR ${patient.national_id}) from wristband ${device}?`;
  $("#dc-err").textContent = "";
  $("#dc-ok").disabled = false;
  dcDlg.showModal();
});
$("#dc-cancel").addEventListener("click", () => dcDlg.close());
$("#dc-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("#dc-ok").disabled = true;
  let r;
  try { r = await fetch(q("/api/patient/discharge"), { method: "POST" }); }
  catch { $("#dc-err").textContent = "Backend not reachable."; $("#dc-ok").disabled = false; return; }
  const out = await r.json().catch(() => ({}));
  if (!r.ok) { $("#dc-err").textContent = errText(out, "Could not discharge."); $("#dc-ok").disabled = false; return; }
  dcDlg.close();
  // links to the saved files (they are also in backend/exports/<CPR>/ on this computer)
  const done = $("#p-done");
  done.replaceChildren(`Discharged. Log saved (${out.readings} readings): `);
  for (const kind of ["pdf", "csv"]) {
    const a = document.createElement("a");
    a.href = `/api/discharges/${out.id}/${kind}`;
    a.textContent = out[kind];
    if (kind === "pdf") a.target = "_blank";
    done.append(a, kind === "pdf" ? " · " : "");
  }
  refreshPatient(); refreshState(); refreshHistory(); refreshLog(); refreshNotes(); refreshAI(); refreshDevices();
});

// ---------- care notes ----------
async function refreshNotes() {
  let rows;
  try { rows = await getJSON(q("/api/patient/notes?limit=50")); } catch { return; }
  const ul = $("#notes");
  ul.replaceChildren();
  if (!rows.length) {
    const li = document.createElement("li"); li.className = "empty"; li.textContent = "No notes yet";
    ul.append(li); return;
  }
  for (const n of rows) {
    const li = document.createElement("li");
    const head = document.createElement("div"); head.className = "n-head";
    head.textContent = `${fmtDate(n.ts)}${n.author ? " · " + n.author : ""}`;
    const txt = document.createElement("div"); txt.textContent = n.text;
    li.append(head, txt); ul.append(li);
  }
}
$("#n-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = e.currentTarget;
  $("#n-err").textContent = "";
  if (letters(f.text.value) < 2) { $("#n-err").textContent = "The note must be written in words."; return; }
  let r;
  try {
    r = await fetch(q("/api/patient/notes"), { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text: f.text.value }) });          // the author is the signed-in user
  } catch { $("#n-err").textContent = "Backend not reachable."; return; }
  if (r.ok) { f.text.value = ""; refreshNotes(); }
  else $("#n-err").textContent = errText(await r.json().catch(() => ({})), "Could not save the note.");
});

// ---------- AI review ----------
function showReview(rv) {
  const out = $("#ai-out");
  out.replaceChildren();
  if (!rv) return;
  const head = document.createElement("div"); head.className = "ai-head";
  head.textContent = `${fmtDate(rv.ts)} · last ${rv.hours} h · ${rv.model}`;
  const body = document.createElement("div"); body.className = "ai-text";
  renderSimpleMarkdown(body, rv.text);
  out.append(head, body);
}

// Shows the AI's **bold** and "- " bullets. Builds DOM nodes (no innerHTML), so text from the
// model can never inject HTML into the page.
function renderSimpleMarkdown(el, text) {
  for (const raw of text.split("\n")) {
    const line = raw.trimEnd();
    const bullet = /^\s*[-*]\s+/.test(line);
    const p = document.createElement(bullet ? "li" : "p");
    const content = bullet ? line.replace(/^\s*[-*]\s+/, "") : line;
    if (!content) continue;
    content.split(/(\*\*[^*]+\*\*)/).forEach((part) => {
      if (/^\*\*[^*]+\*\*$/.test(part)) {
        const b = document.createElement("strong"); b.textContent = part.slice(2, -2); p.append(b);
      } else if (part) p.append(document.createTextNode(part));
    });
    if (bullet) {
      let ul = el.lastElementChild;
      if (!ul || ul.tagName !== "UL") { ul = document.createElement("ul"); el.append(ul); }
      ul.append(p);
    } else el.append(p);
  }
}
async function refreshAI() {
  try {
    const s = await getJSON("/api/ai/status");
    $("#ai-run").disabled = !s.configured;
    $("#ai-status").textContent = s.configured ? "" :
      "AI is not set up yet. Add your Anthropic API key in backend/secrets.env (copy secrets.env.example), then restart the backend.";
    const last = await getJSON(q("/api/ai/reviews?limit=1"));
    showReview(last[0]);
  } catch { /* backend down */ }
}
$("#ai-run").addEventListener("click", async () => {
  const btn = $("#ai-run");
  btn.disabled = true; btn.textContent = "Writing review...";
  $("#ai-status").textContent = "This can take up to a minute.";
  try {
    const r = await fetch(q("/api/ai/review"), { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ hours: Number($("#ai-hours").value) }) });
    const data = await r.json().catch(() => ({}));
    if (!r.ok) { $("#ai-status").textContent = errText(data, `Failed (${r.status})`); return; }
    $("#ai-status").textContent = "";
    showReview(data);
  } catch {
    $("#ai-status").textContent = "Backend not reachable.";
  } finally {
    btn.textContent = "Generate review";
    refreshAI();
  }
});
$("#ai-show-ctx").addEventListener("click", async (e) => {
  e.preventDefault();
  const pre = $("#ai-ctx");
  if (!pre.hidden) { pre.hidden = true; return; }
  try { pre.textContent = (await getJSON(q(`/api/ai/context?hours=${$("#ai-hours").value}`))).text; pre.hidden = false; } catch {}
});

// ---------- this page's wristband ----------
let missing = false;
onDevices = () => {
  const d = devs.find((x) => x.id === device);
  if (!d) {                                    // e.g. a demo wristband after the simulation stopped
    if (!missing) {
      missing = true;
      $("#d-title").textContent = `${device}: this wristband is not in use`;
      $("#detail-body").hidden = true; $("#conn").hidden = true;
    }
    return;
  }
  if (missing) { missing = false; $("#detail-body").hidden = false; $("#conn").hidden = false; }
  const t = `${d.name || "No patient recorded"} · ${d.room ? "Room " + d.room + " · " : ""}${d.id}`;
  $("#d-title").textContent = t;
  document.title = document.title.startsWith("⚠") ? document.title : `${d.name || d.id} · Wristband Monitor`;
};
window.onAck = () => { refreshState(); refreshLog(); };

boot(() => {
  if (!device || !/^[A-Z0-9-]{2,16}$/.test(device)) { location.replace("/"); return; }
  $("#conn").hidden = false;
  refreshState(); refreshHistory(); refreshLog(); refreshPatient(); refreshNotes(); refreshAI();
  setInterval(refreshState, 1000);
  setInterval(refreshHistory, 5000);
  setInterval(refreshLog, 3000);
  setInterval(refreshNotes, 10000);
});
