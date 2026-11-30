"""Decode wristband packets. Format is documented in protocol.md."""
import struct

SERVICE_UUID = "a3c80000-5d2b-4c8e-9f1a-1b2c3d4e5f60"
VITALS_UUID = "a3c80001-5d2b-4c8e-9f1a-1b2c3d4e5f60"
EVENT_UUID = "a3c80002-5d2b-4c8e-9f1a-1b2c3d4e5f60"
BATTERY_UUID = "00002a19-0000-1000-8000-00805f9b34fb"

VITALS_FMT = "<BBHBBhBHIH"   # 17 bytes
EVENT_FMT = "<BHHI"          # 9 bytes
EVENT_TYPES = {1: "fall"}

FLAGS = {
    "contact": 0x01,
    "hr_ok": 0x02,
    "spo2_ok": 0x04,
    "charging": 0x08,
    "moving": 0x10,
    "settling": 0x20,
    "temp_ok": 0x40,
    "sleep": 0x80,      # band not worn for 2 min: MAX30102 off, packets every 5 s
}


def decode_vitals(data: bytes) -> dict:
    (ver, flags, seq, hr, spo2, t100, bpct, bmv, ir, act) = struct.unpack(VITALS_FMT, bytes(data))
    if ver != 1:
        raise ValueError(f"unknown vitals version {ver}")
    f = {name: bool(flags & bit) for name, bit in FLAGS.items()}
    return {
        "kind": "vitals",
        "seq": seq,
        "hr": hr if f["hr_ok"] else None,
        "spo2": spo2 if f["spo2_ok"] else None,
        "temp_c": t100 / 100 if f["temp_ok"] else None,
        "battery_pct": bpct,
        "battery_mv": bmv,
        "ir": ir,
        "activity_mg": act,
        **f,
    }


def decode_event(data: bytes) -> dict:
    etype, seq, peak_mg, uptime = struct.unpack(EVENT_FMT, bytes(data))
    return {
        "kind": "event",
        "type": EVENT_TYPES.get(etype, f"unknown_{etype}"),
        "seq": seq,
        "peak_g": peak_mg / 1000,
        "uptime_ms": uptime,
    }


def decode_serial_line(line: str):
    """Decode a 'PKT V <hex>' / 'PKT E <hex>' line. Returns None for other lines."""
    parts = line.strip().split()
    if len(parts) != 3 or parts[0] != "PKT":
        return None
    data = bytes.fromhex(parts[2])
    if parts[1] == "V":
        return decode_vitals(data)
    if parts[1] == "E":
        return decode_event(data)
    return None
