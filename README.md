# BLE Patient-Monitoring Wristband

Senior project. A wristband reads heart rate, SpO2, skin temperature and motion/falls and
sends it to a laptop. The laptop stores it, runs alert rules and shows a live dashboard.
Early-warning support tool, not a diagnostic device.

```
Wristband (XIAO nRF52840)  --BLE or USB-->  gateway.py  --HTTP-->  backend (FastAPI + SQLite)  -->  dashboard (browser)
```

## Setup (once)

On Windows, double-click `setup_laptop.bat`. It installs the Python packages, `arduino-cli`,
the "Seeed nRF52 Boards" core 1.1.13 and the sensor libraries. Moving to a new PC: see `HANDOFF.md`.

## Run

Double-click `start.bat` (wristband on USB), or `start_ble.bat` (Bluetooth, battery).
Or by hand, in two terminals:

```
python backend/app.py
python gateway/gateway.py --serial      # or without --serial for Bluetooth
```

Then open http://127.0.0.1:8000

## Patient record, care notes and AI review

The dashboard has a patient card (name, age, condition, status, allergies, medications, doctor),
a care notes log, and an **AI patient review** (`backend/ai.py`, model
`claude-sonnet-5-5`). The AI is off until an Anthropic API key is added:

1. Copy `backend/secrets.env.example` to `backend/secrets.env`.
2. Replace `PUT_YOUR_KEY_HERE` with the key, then restart the backend.

Never share or upload `secrets.env`. The patient's name and room are not sent to the AI.
"Show the data that is sent" on the dashboard shows the exact text. The review is a summary for
the care team, not a diagnosis.

## Demo alerts without a patient

Stop the gateway, then for example:

```
python tools/simulate.py hypoxia    # SpO2 82 -> critical after 10 s
python tools/simulate.py fall       # fall alert, stays until acknowledged
```

All scenarios are listed at the top of `tools/simulate.py`.

## Flash the firmware

```
arduino-cli compile -u -p COM5 --fqbn Seeeduino:nrf52:xiaonRF52840 firmware/wristband
```

The COM number changes. Find it with `arduino-cli board list`.

## Tests

```
python -m pytest backend -q
```

## Folders

| Folder | What |
|---|---|
| `firmware/wristband` | Main firmware |
| `firmware/test_*`, `diag_*` | One-sensor test sketches |
| `gateway` | Receives packets (BLE or USB), forwards to the backend. Packet format: `protocol.md` |
| `backend` | FastAPI server, SQLite database, alert rules (`alerts.py`) |
| `dashboard` | Web page served by the backend |
| `tools` | Serial reader, alert simulator |
| `docs` | Proposal, hardware catalog, soldering guide, build photo |

## Alert rules (from the proposal)

| Level | Condition | Must last |
|---|---|---|
| Warning | HR below 45 or above 130 | 90 s |
| Warning | SpO2 92 % or below | 60 s |
| Warning | Skin temp 38.0 C or above | 3 min |
| Warning | Battery below 20 %, not charging | 30 s |
| Warning | No skin contact | 30 s |
| Critical | HR below 35 or above 160 | 10 s |
| Critical | SpO2 below 85 % | 10 s |
| Critical | Fall detected | immediately, until acknowledged |
| Critical | No data from wristband | 25 s |
| Warning, then Critical | Skin contact and still, but no pulse found (added, not in the proposal) | 15 s, then 40 s |

HR and SpO2 rules only count readings with good signal: skin contact, past the 8 s settling
time, and not moving. A critical alert replaces the warning for the same vital.
