"""Send fake wristband data to the backend to test and demo alerts. No hardware needed.
Stop the real gateway first, or the two will mix.

  python tools/simulate.py normal        # healthy resting values
  python tools/simulate.py tachy         # HR 170 -> critical after 10 s
  python tools/simulate.py brady         # HR 40  -> warning after 90 s
  python tools/simulate.py hypoxia       # SpO2 82 -> critical after 10 s
  python tools/simulate.py lowspo2       # SpO2 90 -> warning after 60 s
  python tools/simulate.py fever         # 38.4 C -> warning after 3 min
  python tools/simulate.py nocontact     # band off the skin -> warning after 30 s
  python tools/simulate.py fall          # normal, then a fall after 5 s
  python tools/simulate.py offline       # 5 s of data, then silence -> critical after 25 s
Options: --seconds N (default 120), --backend URL
"""
import argparse
import json
import random
import time
import urllib.request
from pathlib import Path

# The backend creates this secret on its first start; /api/ingest refuses data without it.
_TOKEN_FILE = Path(__file__).resolve().parent.parent / "backend" / "ingest_token.txt"
TOKEN = _TOKEN_FILE.read_text(encoding="utf-8").strip() if _TOKEN_FILE.exists() else ""

SCENARIOS = {
    "normal": {},
    "tachy": {"hr": 170},
    "brady": {"hr": 40},
    "hypoxia": {"spo2": 82},
    "lowspo2": {"spo2": 90},
    "fever": {"temp_c": 38.4},
    "nocontact": {"contact": False},
    "fall": {},
    "offline": {},
}


def post(url, msg):
    req = urllib.request.Request(url, data=json.dumps(msg).encode(),
                                 headers={"Content-Type": "application/json", "X-Wristband-Token": TOKEN})
    urllib.request.urlopen(req, timeout=3).read()


def vitals(seq, over):
    contact = over.get("contact", True)
    hr = over.get("hr", 72) + random.choice([-2, -1, 0, 1, 2])
    spo2 = min(100, over.get("spo2", 98) + random.choice([-1, 0, 0, 1]))
    return {
        "kind": "vitals", "seq": seq,
        "hr": hr if contact else None,
        "spo2": spo2 if contact else None,
        "temp_c": round(over.get("temp_c", 33.2) + random.uniform(-0.05, 0.05), 2) if contact else 25.0,
        "battery_pct": 80, "battery_mv": 3950,
        "ir": 110000 if contact else 900,
        "activity_mg": random.randint(2, 15),
        "contact": contact, "hr_ok": contact, "spo2_ok": contact, "temp_ok": True,
        "charging": False, "moving": False, "settling": False,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("scenario", choices=SCENARIOS)
    ap.add_argument("--seconds", type=int, default=120)
    ap.add_argument("--backend", default="http://127.0.0.1:8000")
    a = ap.parse_args()
    url = a.backend.rstrip("/") + "/api/ingest"
    over = SCENARIOS[a.scenario]

    print(f"Scenario '{a.scenario}' for {a.seconds} s. Ctrl+C to stop.")
    for seq in range(a.seconds):
        if a.scenario == "offline" and seq >= 5:
            print("Now silent. The dashboard should show OFFLINE after 25 s.")
            return
        if a.scenario == "fall" and seq == 5:
            post(url, {"kind": "event", "type": "fall", "seq": 0, "peak_g": 3.6, "uptime_ms": 0})
            print("Sent FALL event")
        post(url, vitals(seq, over))
        time.sleep(1)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
