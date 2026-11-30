"""Discharge log: when a patient is done with a wristband, everything recorded for them is saved on the laptop as a
PDF (for reading and printing) and a CSV (for Excel), in backend/exports/<CPR>/. The data also stays in the database
under the patient's National ID (CPR), so it shows again if the same patient is given a wristband later."""
import csv
import os
import re
import statistics
import time
from pathlib import Path

EXPORT_DIR = Path(os.environ.get("WRISTBAND_EXPORTS", Path(__file__).resolve().parent / "exports"))

RECORD_LABELS = (("name", "Name"), ("national_id", "National ID (CPR)"), ("birth_date", "Birth date"),
                 ("age", "Age"), ("sex", "Sex"), ("room", "Room"), ("condition", "Condition / diagnosis"),
                 ("status", "Status"), ("allergies", "Allergies"), ("medications", "Medications"),
                 ("doctor", "Doctor"), ("notes", "General notes"))


def fmt(ts):
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts)) if ts else ""


def _stats(values):
    v = [x for x in values if x is not None]
    if not v:
        return ("0", "-", "-", "-")
    return (str(len(v)), f"{min(v):g}", f"{statistics.median(v):g}", f"{max(v):g}")


def write_csv(path, info, vitals, events, notes, reviews):
    """One row per reading, alert, care note and AI review, in time order (UTF-8 with BOM so Excel shows Arabic)."""
    cols = ["time", "type", "national_id", "wristband", "hr_bpm", "spo2_pct", "temp_c", "activity_mg",
            "battery_pct", "skin_contact", "moving", "level", "action", "text", "by"]
    rows = []
    for v in vitals:
        rows.append((v["ts"], {"type": "reading", "wristband": v["device"], "hr_bpm": v["hr"], "spo2_pct": v["spo2"],
                               "temp_c": v["temp_c"], "activity_mg": v["activity_mg"],
                               "battery_pct": v["battery_pct"], "skin_contact": v["contact"], "moving": v["moving"]}))
    for e in events:
        rows.append((e["ts"], {"type": "alert" if e["level"] in ("warning", "critical") else "event",
                               "wristband": e["device"], "level": e["level"], "action": e["action"],
                               "text": e["message"], "by": e["note"]}))
    for n in notes:
        rows.append((n["ts"], {"type": "care note", "wristband": n["device"], "text": n["text"], "by": n["author"]}))
    for r in reviews:
        rows.append((r["ts"], {"type": "AI review", "wristband": r["device"], "text": r["text"], "by": r["model"]}))
    rows.sort(key=lambda x: x[0])
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, cols)
        w.writeheader()
        for ts, row in rows:
            w.writerow({"time": fmt(ts), "national_id": info["record"]["national_id"], **row})


def write_pdf(path, info, vitals, events, notes, reviews):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    from xml.sax.saxutils import escape

    ss = getSampleStyleSheet()
    body, small = ss["BodyText"], ss["BodyText"].clone("small", fontSize=8, leading=10)
    h1, h2 = ss["Title"], ss["Heading2"]

    def P(text, style=small):
        return Paragraph(escape(str(text if text is not None else "")).replace("\n", "<br/>"), style)

    def table(rows, widths, header=True):
        t = Table([[P(c) for c in r] for r in rows], colWidths=widths, repeatRows=1 if header else 0)
        style = [("GRID", (0, 0), (-1, -1), 0.3, colors.grey), ("VALIGN", (0, 0), (-1, -1), "TOP")]
        if header:
            style.append(("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#DCE4F2")))
        t.setStyle(TableStyle(style))
        return t

    rec = info["record"]
    story = [P("Patient discharge log", h1),
             P(f"Wristband {info['device']}. Admitted {fmt(info['admitted']) or 'not recorded'}, discharged "
               f"{fmt(info['discharged'])} by {info['by']}. Early-warning support data, not a diagnosis.", body),
             Spacer(1, 4 * mm), P("Patient record", h2),
             table([[label, rec.get(key)] for key, label in RECORD_LABELS], [45 * mm, 125 * mm], header=False)]

    story += [P("Summary of readings", h2),
              P(f"{len(vitals)} readings; {sum(1 for v in vitals if v['contact'])} with skin contact.", body),
              table([["Measurement", "Valid readings", "Minimum", "Median", "Maximum"],
                     ["Heart rate (bpm)", *_stats(v["hr"] for v in vitals)],
                     ["SpO2 (%)", *_stats(v["spo2"] for v in vitals)],
                     ["Skin temperature (C)", *_stats(v["temp_c"] for v in vitals)]],
                    [50 * mm, 30 * mm, 30 * mm, 30 * mm, 30 * mm])]

    hourly = {}
    for v in vitals:
        hourly.setdefault(int(v["ts"] // 3600), []).append(v)
    if hourly:
        def avg(rows, k):
            x = [r[k] for r in rows if r[k] is not None]
            return f"{sum(x) / len(x):.1f}" if x else "-"
        story += [P("Hourly averages", h2),
                  table([["Hour", "Readings", "HR (bpm)", "SpO2 (%)", "Temp (C)"]] +
                        [[fmt(h * 3600)[:16], str(len(r)), avg(r, "hr"), avg(r, "spo2"), avg(r, "temp_c")]
                         for h, r in sorted(hourly.items())],
                        [45 * mm, 25 * mm, 30 * mm, 30 * mm, 30 * mm])]

    story += [P("Alerts and events", h2)]
    story += [table([["Time", "Level", "Action", "Message", "Note"]] +
                    [[fmt(e["ts"]), e["level"], e["action"], e["message"], e["note"]] for e in events],
                    [32 * mm, 18 * mm, 20 * mm, 70 * mm, 30 * mm])] if events else [P("None recorded.", body)]
    story += [P("Care notes", h2)]
    story += [table([["Time", "Author", "Note"]] + [[fmt(n["ts"]), n["author"], n["text"]] for n in notes],
                    [32 * mm, 30 * mm, 108 * mm])] if notes else [P("None recorded.", body)]
    story += [P("AI reviews", h2)]
    if reviews:
        for r in reviews:
            story += [P(f"{fmt(r['ts'])} ({r['model']}, last {r['hours']:g} h). Not a diagnosis.", body), P(r["text"]),
                      Spacer(1, 3 * mm)]
    else:
        story += [P("None requested.", body)]

    def footer(canvas, doc):
        canvas.setFont("Helvetica", 8)
        canvas.drawString(20 * mm, 10 * mm, f"Discharge log, CPR {rec['national_id']}")
        canvas.drawRightString(190 * mm, 10 * mm, f"Page {doc.page}")

    SimpleDocTemplate(str(path), pagesize=A4, leftMargin=20 * mm, rightMargin=20 * mm, topMargin=18 * mm,
                      bottomMargin=18 * mm, title=f"Discharge log {rec['national_id']}").build(
        story, onFirstPage=footer, onLaterPages=footer)


def export(info, vitals, events, notes, reviews):
    """Write the PDF and CSV; returns their paths. The folder and file names use only the 9-digit CPR."""
    cpr = info["record"]["national_id"]
    assert re.fullmatch(r"\d{9}", cpr or "")
    folder = EXPORT_DIR / cpr
    folder.mkdir(parents=True, exist_ok=True)
    stem = f"{cpr}_{time.strftime('%Y%m%d-%H%M%S', time.localtime(info['discharged']))}"
    pdf, csv_path = folder / f"{stem}.pdf", folder / f"{stem}.csv"
    write_csv(csv_path, info, vitals, events, notes, reviews)
    write_pdf(pdf, info, vitals, events, notes, reviews)
    return pdf, csv_path
