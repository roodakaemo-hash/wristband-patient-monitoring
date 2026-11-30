// Shared by both dashboard pages: sign-in check, helpers, alert sound, the notifications panel
// (active alerts of every wristband + notification log) and the wristband list from /api/devices.
// index.html shows the wristband table; patient.html?device=ID shows one patient's details.
const $ = (s) => document.querySelector(s);
let minutes = 30;
let me = null;
// The patient page carries the wristband id in its address (patient.html?device=SIM-02).
let device = new URLSearchParams(location.search).get("device");
// Every request about one patient carries the selected wristband's id.
const q = (url, dev = device) => url + (url.includes("?") ? "&" : "?") + "device=" + encodeURIComponent(dev);
let soundOn = false;           // browsers only allow sound after a click on the page
let seenCritical = new Set();
const BASE_TITLE = document.title;   // "Wristband Monitor", "Admin · Wristband Monitor", ...

// ---------- helpers ----------
const fmtTime = (ts) => new Date(ts * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
const ago = (s) => (s < 60 ? `${Math.round(s)} s ago` : `${Math.round(s / 60)} min ago`);
const cssVar = (n) => getComputedStyle(document.documentElement).getPropertyValue(n).trim();

// Server error text for the user. FastAPI sends either a string or a list of problems.
const errText = (data, fallback) => (typeof data.detail === "string" ? data.detail.slice(0, 300) : fallback);

// Session ended (logout elsewhere, password changed, 12 h limit, 2 h idle): back to the sign-in page.
const toLogin = () => location.replace("/login.html");
const patientUrl = (id) => "/patient.html?device=" + encodeURIComponent(id);
const openPatient = (id) => { location.href = patientUrl(id); };
const _fetch = window.fetch.bind(window);
window.fetch = async (...args) => {
  const r = await _fetch(...args);
  if (r.status === 401) { toLogin(); throw new Error("Please log in"); }
  return r;
};

async function getJSON(url, opts) {
  const r = await fetch(url, opts);
  if (!r.ok) throw new Error(`${url}: ${r.status}`);
  return r.json();
}

function setTile(id, value, hint, level, stale) {
  const t = document.getElementById(id);
  t.querySelector(".num").textContent = value;
  t.querySelector(".hint").textContent = hint || "";
  t.classList.remove("warning", "critical");
  if (level) t.classList.add(level);
  t.classList.toggle("stale", !!stale);
}

// ---------- sound ----------
let audio;
function beep() {
  if (!soundOn) return;
  audio = audio || new AudioContext();
  const o = audio.createOscillator(), g = audio.createGain();
  o.frequency.value = 880;
  g.gain.setValueAtTime(0.2, audio.currentTime);
  g.gain.exponentialRampToValueAtTime(0.001, audio.currentTime + 0.6);
  o.connect(g).connect(audio.destination);
  o.start(); o.stop(audio.currentTime + 0.6);
}
$("#sound").addEventListener("click", (e) => {
  soundOn = !soundOn;
  e.currentTarget.setAttribute("aria-pressed", soundOn);
  e.currentTarget.textContent = soundOn ? "Sound on" : "Sound off";
  try { sessionStorage.setItem("wb-sound", soundOn ? "1" : ""); } catch {}
  if (soundOn) beep();
});


// ---------- notifications (right side): active alerts of every wristband + the notification log ----------
const who = (d) => `${d.name || "No patient recorded"}${d.room ? " · Room " + d.room : ""}`;
function openBtn(devId, primary) {
  const b = document.createElement("button");
  b.type = "button"; b.className = primary ? "btn-primary btn-small" : "btn-ghost btn-small";
  b.textContent = "Open patient";
  b.addEventListener("click", () => openPatient(devId));
  return b;
}
// The lists below refresh every 1-3 s. To keep them usable with a keyboard and a screen reader they are
// only rebuilt when their content really changed, and the focused button or row is focused again after a
// rebuild (elements carry a data-fk key). Screen readers hear only NEW alerts, through one hidden live region.
function keepFocus(container, rebuild) {
  const fk = container.contains(document.activeElement) ? document.activeElement.dataset.fk : null;
  rebuild();
  if (fk) {
    const again = [...container.querySelectorAll("[data-fk]")].find((el) => el.dataset.fk === fk);
    if (again) again.focus();
  }
}
const live = {};
function announce(text, urgent) {
  const kind = urgent ? "assertive" : "polite";
  if (!live[kind]) {
    live[kind] = document.createElement("div");
    live[kind].className = "sr";
    live[kind].setAttribute("aria-live", kind);
    document.body.append(live[kind]);
  }
  live[kind].textContent = "";
  setTimeout(() => { live[kind].textContent = text; }, 50);       // a change is what screen readers announce
}
let alertSig = null, announced = null;
function renderAlerts(list, now) {
  // list = [{alert, dev}] for every wristband; several alerts can be active at the same time
  const box = $("#n-active");
  const sig = JSON.stringify(list.map(({ alert: a, dev }) =>
    [dev.id, dev.name, dev.room, a.key, a.level, a.acked, a.raised, a.message]));
  if (sig === alertSig) {                     // nothing new: only the "x s ago" times move on
    for (const w of box.querySelectorAll(".when")) w.textContent = `${fmtTime(+w.dataset.raised)} (${ago(now - w.dataset.raised)})`;
    return;
  }
  alertSig = sig;
  let newCritical = false;
  const fresh = [];
  for (const { alert: a, dev } of list) {
    const id = `${dev.id}:${a.key}@${a.raised}`;
    if (a.level === "critical" && !a.acked && !seenCritical.has(id)) { seenCritical.add(id); newCritical = true; }
    if (announced && !a.acked && !announced.has(id)) fresh.push({ a, dev });
  }
  announced = new Set(list.filter((x) => !x.alert.acked).map(({ alert: a, dev }) => `${dev.id}:${a.key}@${a.raised}`));
  for (const { a, dev } of fresh) announce(`${a.level} alert: ${who(dev)}. ${a.message}`, a.level === "critical");
  keepFocus(box, () => {
    box.replaceChildren();
    for (const { alert: a, dev } of list) {
      const el = document.createElement("div");
      el.className = `notif ${a.level}${a.acked ? " acked" : " fresh"}`;
      const top = document.createElement("div"); top.className = "notif-top";
      const lvl = document.createElement("span"); lvl.className = "lvl"; lvl.textContent = a.acked ? `${a.level} · acknowledged` : a.level;
      const when = document.createElement("span"); when.className = "when"; when.dataset.raised = a.raised;
      when.textContent = `${fmtTime(a.raised)} (${ago(now - a.raised)})`;
      top.append(lvl, when);
      const pt = document.createElement("div"); pt.className = "notif-who"; pt.textContent = `${who(dev)} · ${dev.id}`;
      const msg = document.createElement("div"); msg.className = "notif-msg"; msg.textContent = a.message;
      const acts = document.createElement("div"); acts.className = "notif-actions";
      const ob = openBtn(dev.id, a.level === "critical");
      ob.dataset.fk = `open:${dev.id}:${a.key}`;
      acts.append(ob);
      if (!a.acked) {
        const b = document.createElement("button");
        b.type = "button"; b.className = "btn-ghost btn-small";
        b.textContent = "Acknowledge";
        b.dataset.fk = `ack:${dev.id}:${a.key}`;
        b.onclick = async () => {
          await fetch(q(`/api/alerts/${encodeURIComponent(a.key)}/ack`, dev.id), { method: "POST" }).catch(() => {});
          refreshDevices(); refreshNotifLog(); if (window.onAck) window.onAck();
        };
        acts.append(b);
      }
      el.append(top, pt, msg, acts);
      box.append(el);
    }
  });
  const open = list.filter((x) => !x.alert.acked);
  const crit = open.filter((x) => x.alert.level === "critical").length;
  const cnt = $("#n-count");
  cnt.hidden = !open.length;
  cnt.textContent = crit ? `${open.length} active, ${crit} critical` : `${open.length} active`;
  cnt.className = "n-count" + (crit ? " crit" : "");
  $("#n-none").hidden = list.length > 0;
  if (newCritical) beep();
  document.title = crit ? `⚠ ${crit} CRITICAL · ${BASE_TITLE}` : BASE_TITLE;
}

const LOG_ACTION = { raised: "Raised", resolved: "Resolved", acked: "Acknowledged", info: "New wristband" };
async function refreshNotifLog() {
  let rows;
  try { rows = await getJSON("/api/notifications?limit=60"); } catch { return; }
  const ul = $("#n-log");
  const sig = JSON.stringify(rows.map((r) => [r.id, r.name, r.room]));
  if (sig === ul.dataset.sig) return;          // unchanged: keep the list (and the keyboard focus) as it is
  ul.dataset.sig = sig;
  keepFocus(ul, () => fillNotifLog(ul, rows));
}
function fillNotifLog(ul, rows) {
  ul.replaceChildren();
  if (!rows.length) {
    const li = document.createElement("li"); li.className = "empty"; li.textContent = "Nothing yet"; ul.append(li); return;
  }
  for (const r of rows) {
    const li = document.createElement("li");
    li.className = `lv-${r.level} act-${r.action}`;
    const head = document.createElement("div"); head.className = "n-head";
    head.textContent = `${new Date(r.ts * 1000).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit" })}`
      + ` · ${LOG_ACTION[r.action] || r.action}${r.note ? " (" + r.note + ")" : ""}`;
    const body = document.createElement("div"); body.className = "n-body";
    const tag = document.createElement("strong"); tag.textContent = `${r.name || r.device}${r.room ? ", " + r.room : ""}: `;
    body.append(tag, document.createTextNode(r.message));
    const b = document.createElement("button");
    b.type = "button"; b.className = "link-btn"; b.textContent = "Open";
    b.title = "Open this patient";
    b.dataset.fk = `log:${r.id}`;
    b.addEventListener("click", () => openPatient(r.device));
    li.append(head, body, b);
    ul.append(li);
  }
}

// ---------- wristband list (both pages use it for the notifications) ----------
let devs = [];
function worst(alerts) {
  return alerts.some((a) => a.level === "critical" && !a.acked) ? "critical"
    : alerts.some((a) => !a.acked) ? "warning" : "";
}
let onDevices = () => {};          // set by list.js / patient.js
async function refreshDevices() {
  let r;
  try { r = await getJSON("/api/devices"); } catch { return; }
  devs = r.devices;
  const all = [];
  for (const d of devs) for (const a of d.alerts) all.push({ alert: a, dev: d });
  all.sort((x, y) => (x.alert.level === y.alert.level ? 0 : x.alert.level === "critical" ? -1 : 1));
  renderAlerts(all, r.server_time);
  onDevices(r);
}

// ---------- account: who is signed in, log out ----------
// (No "change my password" here: an admin resets nurse passwords on the Admin page, and admin
// passwords are changed only on the host computer.)
$("#logout").addEventListener("click", async () => {
  await _fetch("/api/auth/logout", { method: "POST" }).catch(() => {});
  toLogin();
});

// ---------- start (only after the sign-in check); each page passes its own start function ----------
async function boot(startPage) {
  try { me = await getJSON("/api/auth/me"); } catch { return; }      // 401 already went to the sign-in page
  $("#who").textContent = `${me.display_name} (${me.role === "admin" ? "Admin" : "Nurse"})`;
  if ($("#admin-link")) $("#admin-link").hidden = me.role !== "admin";     // the admin page has no such link
  refreshDevices(); refreshNotifLog();
  setInterval(refreshDevices, 1000);
  setInterval(refreshNotifLog, 3000);
  startPage();
}

try {                                   // remember "Sound on" when moving between pages
  if (sessionStorage.getItem("wb-sound")) {
    soundOn = true; $("#sound").setAttribute("aria-pressed", "true"); $("#sound").textContent = "Sound on";
  }
} catch {}
