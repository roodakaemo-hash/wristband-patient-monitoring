# BLE Patient-Monitoring Wristband

Senior project (University of Bahrain). A wristband measures heart rate, SpO2, skin temperature and
motion, detects falls, and sends the data over Bluetooth Low Energy to a laptop. The laptop stores it,
runs the alert rules and shows a nursing dashboard with live values, notifications and history.

It is an early-warning support tool, **not a diagnostic device**.

```
Wristband (XIAO nRF52840)  --BLE or USB-->  gateway.py  --HTTP + token-->  backend (FastAPI + SQLite + alert rules)  -->  dashboard (browser)
```

## Features

- **Wristband firmware:** heart rate by autocorrelation (with a quality score), SpO2, skin temperature,
  activity, fall detection (impact over 2.5 g followed by stillness), battery level, one packet per second,
  sleep mode when the band is not worn, hardware watchdog.
- **Gateway:** Bluetooth (several wristbands at once) or USB cable, automatic reconnection after a lost link.
- **Backend:** validates and stores every packet, rule-based alerts with hold times and escalation,
  offline detection, event log.
- **Dashboard:** sign-in with nurse and administrator roles, list of all wristbands with a notifications
  panel, a separate page per patient (record, live tiles, history charts, care notes, event log), alert
  sound and acknowledgement.
- **Several wristbands:** a new board registers itself as WB-02, WB-03 ... and a nurse adds the patient.
- **Demo simulation:** four fictional patients with random details, started from the dashboard.
- **Optional AI patient review:** a written summary of the stored data for the care team.
- **Security:** login, roles, audit log, input checks on every field, ingest token for the gateway,
  security headers. The server only listens on the local computer (127.0.0.1).

## Hardware

| Part | Use |
|---|---|
| Seeed Studio XIAO nRF52840 | Microcontroller, Bluetooth LE, LiPo charger |
| MAX30102 | Heart rate and SpO2 (I2C 0x57) |
| TMP117 | Skin temperature (I2C 0x48) |
| BMI270 | Motion and falls (I2C 0x69) |
| LiPo 3.7 V 300 mAh | Battery |
| Magnetic pogo connector | Charging |

All sensors share 3.3 V, GND, SDA (D4) and SCL (D5). Sensors must be powered from 3.3 V only.

## Setup (once, Windows)

Double-click `setup_laptop.bat`. It installs the Python packages (`requirements.txt`), `arduino-cli`,
the "Seeed nRF52 Boards" core and the sensor libraries.

Then create the first administrator account on the laptop (there is no sign-up on the website):

```
python tools/manage_users.py create-admin
```

The administrator adds nurse accounts on the dashboard's Admin page.

## Run

Double-click `start_ble.bat` (Bluetooth, battery) or `start.bat` (wristband on the USB cable).
They start the backend and the gateway and open the dashboard. Or by hand, in two terminals:

```
python backend/app.py
python gateway/gateway.py            # Bluetooth; add --serial for the USB cable
```

Then open http://127.0.0.1:8000 and sign in.

On its first start the backend creates `backend/ingest_token.txt`. The gateway and the simulator read it;
data without it is refused.

## Accounts

```
python tools/manage_users.py list
python tools/manage_users.py reset-password USERNAME
python tools/manage_users.py disable USERNAME
python tools/manage_users.py enable USERNAME
```

Administrator accounts are managed only with this tool. Nurse passwords are reset by an administrator
on the Admin page. Nobody changes their own password on the website.

## Patient record

Each wristband has its own patient record: name, CPR number (9 digits, the first 4 are the birth year
and month), birth date from a calendar (the age is calculated), sex, room and status are required;
condition, allergies, medications, doctor and notes are optional. Every field is checked on the page
and again on the server.

Every reading, alert, care note and AI review is stored with the patient's CPR, so two patients on the
same wristband never mix. A wristband without a patient raises no alerts.

## Discharge

When a patient is done with the wristband, press **Discharge** on the patient page. The system:

1. saves the patient's log as a **PDF** (record, summary, hourly averages, alerts, care notes, AI reviews)
   and a **CSV** (every reading, alert, note and review, for Excel) in `backend/exports/<CPR>/`,
2. keeps all the data in the database under the CPR,
3. clears the patient from the wristband, so it is free for the next patient.

The **Discharge logs** card on the main page lists every log (search by CPR) with links to the files.
If the same patient (same CPR) gets a wristband again, their earlier history shows again.
The `exports` folder holds patient data: never upload it.

## AI patient review (optional)

The review is off until an Anthropic API key is added:

1. Copy `backend/secrets.env.example` to `backend/secrets.env`.
2. Replace `PUT_YOUR_KEY_HERE` with the key, then restart the backend.

The name, room, CPR number and birth date are not sent; free-text notes are sent as written.
"Show the data that is sent" on the patient page shows the exact text. The review is a summary for the
care team, not a diagnosis, and it never raises or clears alerts. Never share or upload `secrets.env`.

## Demo without hardware

- **On the dashboard:** press **Run simulation**. Four fictional patients appear with their own alerts
  (low SpO2, fever and fast heart rate, low battery and falls). Press **Stop simulation** to end it.
- **From the command line** (stop the gateway first):

```
python tools/simulate.py hypoxia    # SpO2 82 -> critical after 10 s
python tools/simulate.py fall       # fall alert, stays until acknowledged
```

Scenarios: `normal`, `tachy`, `brady`, `hypoxia`, `lowspo2`, `fever`, `nocontact`, `fall`, `offline`.

## Flash the firmware

```
arduino-cli compile -u -p COM5 --fqbn Seeeduino:nrf52:xiaonRF52840 firmware/wristband
```

The COM number changes after each upload. Find it with `arduino-cli board list`. Stop the USB gateway
first, because it holds the port. If no port shows, double-tap the reset button.

## Tests

```
python -m pytest backend -q
```

162 automated tests: alert rules, input checks, login and roles, patient records, discharge, several wristbands,
the simulator and the AI review (with a fake API, so no key is needed).

## Folders

| Folder | What |
|---|---|
| `firmware/wristband` | Main firmware |
| `firmware/test_*`, `diag_*`, `i2c_scan` | One-sensor test sketches |
| `gateway` | Receives packets (BLE or USB) and forwards them. Packet format: `protocol.md` |
| `backend` | FastAPI server, SQLite database, alert rules (`alerts.py`), login (`auth.py`), checks, discharge logs (`discharge.py`), simulator, AI review |
| `dashboard` | Web pages served by the backend (sign-in, list, patient page, admin page) |
| `tools` | Account tool, alert simulator, serial reader |
| `cad` | 3D model of the board and the proposed case (scripts, STL files, previews) |

## Alert rules

| Level | Condition | Must last |
|---|---|---|
| Warning | HR below 45 or above 130 bpm | 90 s |
| Warning | SpO2 92 % or below | 60 s |
| Warning | Skin temperature 38.0 C or above | 3 min |
| Warning | Battery below 20 %, not charging | 30 s |
| Warning | No skin contact | 30 s |
| Critical | HR below 35 or above 160 bpm | 10 s |
| Critical | SpO2 below 85 % | 10 s |
| Critical | Fall detected | immediately, until acknowledged |
| Critical | No data from the wristband | 25 s |
| Warning, then critical | Skin contact and still, but no pulse found (added, not in the proposal) | 15 s, then 40 s |

HR and SpO2 rules only count readings with a good signal: skin contact, past the 8 s settling time,
and not moving. A critical alert replaces the warning for the same vital sign. The thresholds are
project settings, not clinically approved values.
