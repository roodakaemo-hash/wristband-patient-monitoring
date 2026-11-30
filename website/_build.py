"""Builds the NabdBand website pages (shared header and footer). Run: python website/_build.py
Change EMAIL / LINKEDIN below, run again, and push."""
from pathlib import Path

HERE = Path(__file__).parent
BRAND = "NabdBand"
EMAIL = "nabdbandbh@gmail.com"
GITHUB = "https://github.com/roodakaemo-hash/wristband-patient-monitoring"
TEAM = [("Bandar Anas Albi", "BA", "https://www.linkedin.com/in/bandar-albi-947190453"),
        ("Osama Farooq", "OF", "https://www.linkedin.com/in/osama-farooq-b4494a40b"),
        ("Husain Ali Anan", "HA", "https://www.linkedin.com/in/hussain-anan-868744407")]
YEAR = 2026

LOGO = ('<svg viewBox="0 0 32 32" aria-hidden="true"><rect x="2" y="6" width="28" height="20" rx="10" fill="var(--brand)"/>'
        '<path d="M6 16h5l2-5 4 10 2-5h7" fill="none" stroke="var(--brand-ink)" stroke-width="2.4" '
        'stroke-linecap="round" stroke-linejoin="round"/></svg>')

ICONS = {
    "pulse": '<path d="M3 12h4l2-6 4 12 2-6h6"/>',
    "bell": '<path d="M6 16V11a6 6 0 1 1 12 0v5l2 2H4zM10 20a2 2 0 0 0 4 0"/>',
    "fall": '<circle cx="14" cy="4" r="2"/><path d="M12 8l-4 5 4 2-2 6M12 8l5 3 3-2M4 21h16"/>',
    "ward": '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 9h18M8 4v16"/>',
    "file": '<path d="M7 3h7l5 5v13H7zM14 3v5h5M10 13h6M10 17h6"/>',
    "shield": '<path d="M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z"/><path d="M9 12l2 2 4-4"/>',
    "spark": '<path d="M12 3v4M12 17v4M3 12h4M17 12h4M6 6l2.5 2.5M15.5 15.5L18 18M6 18l2.5-2.5M15.5 8.5L18 6"/>',
    "bt": '<path d="M7 7l10 10-5 4V3l5 4L7 17"/>',
    "temp": '<path d="M10 14V5a2 2 0 1 1 4 0v9a4 4 0 1 1-4 0z"/>',
    "battery": '<rect x="3" y="7" width="16" height="10" rx="2"/><path d="M21 11v2M6 10v4M9 10v4"/>',
    "plug": '<path d="M9 2v6M15 2v6M6 8h12v4a6 6 0 0 1-12 0zM12 18v4"/>',
    "users": '<circle cx="9" cy="8" r="3"/><path d="M3 20a6 6 0 0 1 12 0M16 4a3 3 0 0 1 0 6M21 20a6 6 0 0 0-4-5.6"/>',
}


def icon(name):
    return (f'<div class="icon"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" '
            f'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{ICONS[name]}</svg></div>')


def card(ic, title, text):
    return f'<div class="card">{icon(ic)}<h3>{title}</h3><p>{text}</p></div>'


PAGES = [("index.html", "Home"), ("about.html", "About Us"), ("services.html", "Services"),
         ("features.html", "Product Features"), ("demo.html", "Demo"), ("contact.html", "Contact Us")]


def page(file, title, description, body):
    nav = "".join(f'<li><a href="{f}"{" aria-current=\"page\"" if f == file else ""}>{t}</a></li>' for f, t in PAGES)
    full_title = f"{BRAND} | Smart patient-monitoring wristband" if file == "index.html" else f"{title} | {BRAND}"
    html = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{full_title}</title>
<meta name="description" content="{description}">
<link rel="icon" href="data:image/svg+xml,{LOGO.replace('var(--brand)', '%230f766e').replace('var(--brand-ink)', 'white').replace('"', "'").replace('#', '%23')}">
<link rel="stylesheet" href="style.css">
</head>
<body>
<header class="site-head">
  <div class="wrap">
    <a class="logo" href="index.html">{LOGO}{BRAND}</a>
    <nav aria-label="Main"><ul>{nav}</ul></nav>
  </div>
</header>
<main>
{body}
</main>
<footer class="site-foot">
  <div class="wrap">
    <span>&copy; {YEAR} {BRAND}. Early-warning support tool, not a diagnostic medical device.</span>
    <span><a href="mailto:{EMAIL}">{EMAIL}</a> &middot; <a href="{GITHUB}">GitHub</a></span>
  </div>
</footer>
</body>
</html>
"""
    (HERE / file).write_text(html, encoding="utf-8")


# ---------------- Home ----------------
page("index.html", "Home", "NabdBand is a low-cost smart wristband and nursing dashboard that watches heart rate, "
     "oxygen, temperature and falls, and alerts nurses early.", f"""
<section class="hero">
  <div class="wrap">
    <div>
      <span class="eyebrow">Smart patient monitoring</span>
      <h1>Early warning on every wrist.</h1>
      <p class="lead">{BRAND} is a lightweight wristband and a nursing dashboard that continuously watch heart rate,
        blood oxygen, skin temperature and falls, and alert the care team the moment a patient needs attention.</p>
      <div class="btns">
        <a class="btn btn-primary" href="demo.html">Watch the demo</a>
        <a class="btn btn-outline" href="contact.html">Request a pilot</a>
      </div>
    </div>
    <div class="hero-visual">
      <img class="shot" src="assets/dashboard.jpg" alt="NabdBand nursing dashboard with the wristband list and live notifications" width="1600" height="721">
      <div class="badge-float"><strong>&#9679; Critical:</strong> Fall detected, Room 204-A</div>
    </div>
  </div>
</section>

<section class="alt">
  <div class="wrap">
    <div class="stats">
      <div class="stat"><b>1 s</b><span>live updates from every wristband</span></div>
      <div class="stat"><b>4</b><span>signals: heart rate, SpO2, temperature, motion</span></div>
      <div class="stat"><b>~BHD 15</b><span>component cost per wristband</span></div>
      <div class="stat"><b>162</b><span>automated software tests</span></div>
    </div>
  </div>
</section>

<section>
  <div class="wrap">
    <div class="section-head">
      <h2>The problem</h2>
      <p>On a busy ward, vital signs are often checked only every few hours. A patient can deteriorate, fall or lose
        oxygen between rounds, and the warning signs are missed. Bedside monitors are expensive and tie patients to the bed.</p>
    </div>
    <div class="grid g3">
      {card("pulse", "Continuous vital signs", "Heart rate, SpO2 and skin temperature measured every second, not every few hours.")}
      {card("bell", "Alerts that matter", "Warnings and critical alerts only when an abnormal value lasts, so nurses are not flooded by false alarms.")}
      {card("fall", "Fall detection", "An impact followed by stillness raises a critical alert at once, with the patient's name and room.")}
      {card("ward", "One view of the ward", "Every patient on one screen, with all notifications visible while a nurse looks at a single patient.")}
      {card("file", "Patient records and logs", "Care notes, history charts and a PDF and Excel log saved for every patient at discharge.")}
      {card("spark", "AI-assisted summaries", "Optional written review of a patient's recorded data for the care team. It never diagnoses or replaces alerts.")}
    </div>
  </div>
</section>

<section class="alt">
  <div class="wrap">
    <div class="section-head"><h2>How it works</h2><p>Three parts, working together.</p></div>
    <div class="grid g3 steps">
      <div class="card"><h3>Wear</h3><p>The patient wears the {BRAND} wristband. Its sensors read the pulse, oxygen, skin temperature and movement.</p></div>
      <div class="card"><h3>Connect</h3><p>Readings travel over Bluetooth Low Energy to a nearby gateway and into a secure local server.</p></div>
      <div class="card"><h3>Alert</h3><p>The server checks every reading against safety rules and shows live values and alerts on the nursing dashboard.</p></div>
    </div>
  </div>
</section>

<section class="cta">
  <div class="wrap">
    <h2>See {BRAND} in action</h2>
    <p class="lead" style="margin:0 auto">A two-minute video shows the dashboard with several patients and live alerts.</p>
    <div class="btns"><a class="btn btn-primary" href="demo.html">Open the demo</a><a class="btn btn-outline" href="features.html">Explore features</a></div>
    <p class="form-note" style="margin-top:24px">{BRAND} is an early-warning support tool at prototype stage. It is not a certified diagnostic medical device.</p>
  </div>
</section>
""")

# ---------------- About ----------------
team = "".join(f"""<div class="card"><div class="avatar" aria-hidden="true">{ini}</div><h3>{name}</h3>
      <div class="role">Co-founder</div><a class="li" href="{li}" target="_blank" rel="noopener">LinkedIn profile &rarr;</a></div>"""
               for name, ini, li in TEAM)
page("about.html", "About Us", f"Meet the team behind {BRAND}, our mission, vision and objectives.", f"""
<section class="hero">
  <div class="wrap" style="display:block">
    <span class="eyebrow">About us</span>
    <h1>Built by engineers who want no warning sign missed.</h1>
    <p class="lead">{BRAND} started in Bahrain as a question: why should early warning of deterioration depend on how
      often a nurse can walk past a bed? We designed, built and tested our own wristband, firmware, gateway and
      dashboard to answer it, with a parts cost of about BHD 15 per wristband.</p>
  </div>
</section>

<section class="alt">
  <div class="wrap grid g2">
    <div class="card">{icon("spark")}<h3>Mission</h3><p>Give every ward affordable, continuous monitoring, so nurses
      notice deterioration and falls earlier and spend their time where it is needed most.</p></div>
    <div class="card">{icon("users")}<h3>Vision</h3><p>A hospital where every at-risk patient is watched around the
      clock by a comfortable wristband, and no alarm is lost in the noise.</p></div>
  </div>
</section>

<section>
  <div class="wrap">
    <div class="section-head"><h2>Our objectives</h2></div>
    <ul class="checks">
      <li>Measure heart rate, blood oxygen, skin temperature and motion continuously, with updates every second.</li>
      <li>Detect falls automatically and raise a critical alert immediately.</li>
      <li>Reduce false alarms with signal-quality checks, motion awareness and persistence timers.</li>
      <li>Show every patient and every alert on one secure, easy-to-use nursing dashboard.</li>
      <li>Keep patient data on the hospital's own computer and protect it with accounts, roles and an audit log.</li>
      <li>Keep the cost low enough for wide use on general wards.</li>
    </ul>
  </div>
</section>

<section class="alt team">
  <div class="wrap">
    <div class="section-head"><h2>The team</h2><p>Computer science students at the University of Bahrain.</p></div>
    <div class="grid g3">{team}</div>
  </div>
</section>
""")

# ---------------- Services ----------------
page("services.html", "Services", f"The services {BRAND} provides to hospitals and care homes.", f"""
<section class="hero">
  <div class="wrap" style="display:block">
    <span class="eyebrow">Services and solutions</span>
    <h1>Everything a ward needs for continuous monitoring.</h1>
    <p class="lead">From the wristband on the patient to the alert on the nurse's screen, {BRAND} delivers a complete,
      ready-to-run monitoring solution.</p>
  </div>
</section>
<section class="alt">
  <div class="wrap grid g3">
    {card("pulse", "Continuous vital-sign monitoring", "Heart rate, SpO2, skin temperature and activity from every patient, updated every second, with history charts from 5 minutes to 24 hours.")}
    {card("bell", "Smart alerting", "Warning and critical alerts with hold times and escalation, an alarm sound, and acknowledgement that records which nurse responded.")}
    {card("fall", "Fall detection", "Automatic detection of a fall from the wristband's motion sensor, shown at once as a critical alert until a nurse acknowledges it.")}
    {card("ward", "Multi-patient ward dashboard", "A table of every wristband with its patient, room and state, a notifications panel for the whole ward, and a page per patient.")}
    {card("file", "Patient records and discharge logs", "Patient details, care notes and, at discharge, a complete log saved as PDF and Excel under the patient's national ID.")}
    {card("spark", "AI-assisted patient review", "An optional written summary of a patient's recorded data, with identifiers removed, to support handover. Never a diagnosis.")}
    {card("shield", "Secure local deployment", "Runs on the hospital's own computer, with nurse and administrator accounts, roles, an audit log and checks on every input.")}
    {card("bt", "Easy wristband onboarding", "A new wristband registers itself when it connects. A nurse opens it and adds the patient in seconds, no technician needed.")}
    {card("users", "Pilot programmes and training", "We set up a pilot on your ward, train your nursing staff and adapt alert settings with your clinical team.")}
  </div>
</section>
<section class="cta">
  <div class="wrap">
    <h2>Interested in a pilot on your ward?</h2>
    <div class="btns"><a class="btn btn-primary" href="contact.html">Contact us</a></div>
  </div>
</section>
""")

# ---------------- Features ----------------
page("features.html", "Product Features", f"{BRAND} benefits, technical capabilities, target audience and competitive edge.", f"""
<section class="hero">
  <div class="wrap">
    <div>
      <span class="eyebrow">Product features</span>
      <h1>Small on the wrist. Big on safety.</h1>
      <p class="lead">A compact wristband with proven sensor chips, a robust Bluetooth link and a dashboard designed
        for busy nurses.</p>
    </div>
    <img class="shot" src="assets/model.jpg" alt="3D model of the NabdBand electronics board" width="1003" height="723">
  </div>
</section>

<section class="alt">
  <div class="wrap">
    <div class="section-head"><h2>Benefits</h2></div>
    <div class="grid g3">
      <div class="card"><h3>For nurses</h3><p>See every patient at a glance, get alerted only when it matters, and open the
        right patient straight from an alert.</p></div>
      <div class="card"><h3>For hospitals</h3><p>Continuous monitoring on general wards at a fraction of the cost of bedside
        monitors, with records and audit trails.</p></div>
      <div class="card"><h3>For patients</h3><p>A light, comfortable wristband instead of cables, and faster help after a fall
        or a drop in oxygen.</p></div>
    </div>
  </div>
</section>

<section>
  <div class="wrap">
    <div class="section-head"><h2>Technical capabilities</h2></div>
    <div class="grid g3">
      {card("pulse", "Robust heart-rate engine", "Autocorrelation over an 8-second window with a quality score; unreliable readings are withheld instead of shown.")}
      {card("temp", "Four sensors", "Optical heart rate and SpO2, precision skin-temperature sensor and a 6-axis motion sensor.")}
      {card("bt", "Bluetooth Low Energy", "One packet per second, automatic reconnection after a lost link, and several wristbands per gateway.")}
      {card("battery", "Power aware", "Rechargeable battery with magnetic charging, battery level on the dashboard and a sleep mode when not worn.")}
      {card("shield", "Built-in safety", "Hardware watchdog, sensor recovery, signal-quality gating and alert rules that run on the server, not the wristband.")}
      {card("file", "Records and exports", "Every reading linked to the patient's national ID; PDF and Excel logs at discharge.")}
    </div>
  </div>
</section>

<section class="alt">
  <div class="wrap split">
    <div>
      <h2>Designed to be worn</h2>
      <p class="lead">The enclosure places the optical and temperature sensors against the skin through small windows,
        keeps the battery on the outer side, and attaches with a standard 20 mm strap.</p>
      <ul class="checks"><li>Skin-side windows for the optical and temperature sensors</li><li>USB-C and magnetic charging access</li><li>Standard 20 mm watch strap</li></ul>
    </div>
    <img class="shot" src="assets/exploded.jpg" alt="Exploded view of the NabdBand enclosure" width="1003" height="975">
  </div>
</section>

<section>
  <div class="wrap">
    <div class="section-head"><h2>Who it is for</h2></div>
    <div class="grid g4">
      <div class="card"><h3>General wards</h3><p>Patients who need closer watching than routine rounds allow.</p></div>
      <div class="card"><h3>Post-operative care</h3><p>Recovery patients at risk of oxygen drops or fever.</p></div>
      <div class="card"><h3>Elderly care homes</h3><p>Residents at risk of falls.</p></div>
      <div class="card"><h3>Step-down units</h3><p>Patients leaving intensive care who still need monitoring.</p></div>
    </div>
  </div>
</section>

<section class="alt">
  <div class="wrap">
    <div class="section-head"><h2>Our competitive edge</h2></div>
    <div class="table-wrap">
      <table class="compare">
        <thead><tr><th></th><th>{BRAND}</th><th>Manual spot checks</th><th>Bedside monitors</th></tr></thead>
        <tbody>
          <tr><th>Monitoring</th><td>Continuous, every second</td><td>Every few hours</td><td>Continuous</td></tr>
          <tr><th>Fall detection</th><td>Yes, automatic</td><td>No</td><td>No</td></tr>
          <tr><th>Patient mobility</th><td>Free to move</td><td>Free to move</td><td>Tied to the bed</td></tr>
          <tr><th>Whole-ward view</th><td>Yes, one dashboard</td><td>No</td><td>Usually per bed</td></tr>
          <tr><th>Cost per patient</th><td>Low (about BHD 15 in parts)</td><td>Staff time</td><td>High</td></tr>
          <tr><th>Data stays in the hospital</th><td>Yes, local server</td><td>Paper or EHR</td><td>Varies</td></tr>
        </tbody>
      </table>
    </div>
  </div>
</section>
""")

# ---------------- Demo ----------------
page("demo.html", "Demo", f"Watch the {BRAND} demo and explore the dashboard and source code.", f"""
<section class="hero">
  <div class="wrap" style="display:block">
    <span class="eyebrow">Demo</span>
    <h1>See {BRAND} in action.</h1>
    <p class="lead">The video shows the nursing dashboard with four simulated patients: sign-in, live values, several
      alerts at once, a fall alert, the patient page and acknowledgement. All patients in the video are fictional.</p>
  </div>
</section>
<section class="alt">
  <div class="wrap">
    <div class="video-box">
      <video controls preload="metadata" poster="assets/demo-poster.jpg" width="1920" height="1080">
        <source src="assets/demo.mp4" type="video/mp4">
        Your browser cannot play this video. <a href="assets/demo.mp4">Download it here</a>.
      </video>
    </div>
  </div>
</section>
<section>
  <div class="wrap">
    <div class="section-head"><h2>Inside the product</h2></div>
    <div class="grid g2 gallery">
      <figure><img class="shot" src="assets/dashboard.jpg" alt="Main page: wristband table and notifications" loading="lazy" width="1600" height="721"><figcaption>Main page: every wristband on the left, notifications for the whole ward on the right.</figcaption></figure>
      <figure><img class="shot" src="assets/patient.jpg" alt="Patient page with live values and history charts" loading="lazy" width="1600" height="1127"><figcaption>Patient page: record, live values, history charts and care notes.</figcaption></figure>
      <figure><img class="shot" src="assets/form.jpg" alt="Patient details form" loading="lazy" width="1280" height="1557"><figcaption>Patient details with checks on every field, including the national ID.</figcaption></figure>
      <figure><img class="shot" src="assets/board.jpg" alt="The NabdBand prototype electronics" loading="lazy" width="900" height="1600"><figcaption>The working prototype: microcontroller, sensors and battery leads on one board.</figcaption></figure>
    </div>
  </div>
</section>
<section class="alt cta">
  <div class="wrap">
    <h2>Try it yourself</h2>
    <p class="lead" style="margin:0 auto">The full source code is on GitHub. Run it on a laptop and press <b>Run simulation</b>
      to see four demo patients, no hardware needed.</p>
    <div class="btns"><a class="btn btn-primary" href="{GITHUB}">View on GitHub</a><a class="btn btn-outline" href="contact.html">Book a live demo</a></div>
  </div>
</section>
""")

# ---------------- Contact ----------------
links = "".join(f'<li><a href="{li}" target="_blank" rel="noopener">{name} on LinkedIn</a></li>' for name, _, li in TEAM)
page("contact.html", "Contact Us", f"Contact the {BRAND} team.", f"""
<section class="hero">
  <div class="wrap" style="display:block">
    <span class="eyebrow">Contact us</span>
    <h1>Let's talk about your ward.</h1>
    <p class="lead">Questions, a pilot programme or a live demo: send us a message and we will reply within two working days.</p>
  </div>
</section>
<section class="alt">
  <div class="wrap split" style="align-items:start">
    <form class="contact card" id="contact-form">
      <label>Name <input name="name" required maxlength="80" autocomplete="name"></label>
      <label>Email <input name="email" type="email" required maxlength="120" autocomplete="email"></label>
      <label>Organisation <input name="org" maxlength="120" autocomplete="organization"></label>
      <label>Topic
        <select name="topic"><option>Pilot programme</option><option>Live demo</option><option>Partnership</option><option>Other</option></select>
      </label>
      <label>Message <textarea name="message" required maxlength="3000"></textarea></label>
      <button class="btn btn-primary" type="submit">Send message</button>
      <p class="form-note">Sending opens your email app with the message ready to send to {EMAIL}.</p>
    </form>
    <div>
      <div class="card">{icon("bell")}<h3>Email</h3><p><a href="mailto:{EMAIL}">{EMAIL}</a></p></div>
      <div class="card" style="margin-top:20px">{icon("users")}<h3>LinkedIn</h3><ul class="checks">{links}</ul></div>
      <div class="card" style="margin-top:20px">{icon("ward")}<h3>Location</h3><p>Kingdom of Bahrain</p></div>
    </div>
  </div>
</section>
<script>
document.getElementById("contact-form").addEventListener("submit", function (e) {{
  e.preventDefault();
  var f = e.target;
  var body = "Name: " + f.name.value + "\\nEmail: " + f.email.value + "\\nOrganisation: " + f.org.value + "\\n\\n" + f.message.value;
  location.href = "mailto:{EMAIL}?subject=" + encodeURIComponent("{BRAND}: " + f.topic.value) + "&body=" + encodeURIComponent(body);
}});
</script>
""")
print("built", [p for p, _ in PAGES])
