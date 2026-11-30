# Wristband BLE protocol (version 1)

Source of truth: `firmware/wristband/wristband.ino`. Decoder: `gateway/protocol.py`.
All values are little-endian.

Device name: `WristBand`

## Services

| What | UUID |
|---|---|
| Custom service | `a3c80000-5d2b-4c8e-9f1a-1b2c3d4e5f60` |
| Vitals characteristic (read, notify, every 1 s) | `a3c80001-5d2b-4c8e-9f1a-1b2c3d4e5f60` |
| Event characteristic (read, notify, on event) | `a3c80002-5d2b-4c8e-9f1a-1b2c3d4e5f60` |
| Battery Service / Battery Level (standard) | `0x180F` / `0x2A19` |

## Vitals packet (17 bytes)

| Offset | Type | Field | Notes |
|---|---|---|---|
| 0 | u8 | version | 1 |
| 1 | u8 | flags | see below |
| 2 | u16 | seq | wraps at 65535 |
| 4 | u8 | hr | bpm, 0 = invalid |
| 5 | u8 | spo2 | %, 0 = invalid |
| 6 | i16 | temp_c100 | C x 100 |
| 8 | u8 | batt_pct | |
| 9 | u16 | batt_mv | |
| 11 | u32 | ir | raw IR level, signal strength |
| 15 | u16 | activity_mg | std dev of acceleration magnitude over last second, milli-g |

Flags: `0x01` skin contact, `0x02` HR valid, `0x04` SpO2 valid, `0x08` charging,
`0x10` moving, `0x20` settling (contact < 8 s, `SETTLE_MS`), `0x40` temp valid,
`0x80` sleep mode (no skin contact and no movement for 2 min; MAX30102 off, one packet every 5 s
instead of every 1 s; wakes on skin contact, checked every 2 s, or on movement).

## Event packet (9 bytes)

| Offset | Type | Field | Notes |
|---|---|---|---|
| 0 | u8 | type | 1 = fall |
| 1 | u16 | seq | |
| 3 | u16 | peak_mg | impact peak, milli-g |
| 5 | u32 | uptime_ms | device uptime |

## USB serial mirror

The firmware also prints each packet as hex on USB serial (115200):
`PKT V <34 hex chars>` and `PKT E <18 hex chars>`. Use `python gateway/gateway.py --serial`
on a PC without Bluetooth.

## Wristband identity (added by the gateway, 2026-11-29)
The packets carry no id. The gateway adds a field `hw` to every message it forwards to `/api/ingest`:
`BLE:<Bluetooth address>` (e.g. `BLE:FC:96:76:44:BB:C5`, fixed by the nRF52840 chip) or, in `--serial` mode,
`USB:<USB serial number>`. The backend maps `hw` to a wristband id: the first board takes `WB-01`, every new
board registers itself as `WB-02`, `WB-03`, ... (any nurse then adds the patient). Without `hw` the data goes to
`WB-01`. The same board over USB and over BLE has two different identities.
