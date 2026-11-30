"""Wristband gateway: receives packets from the wristband and forwards them to the backend.

  python gateway/gateway.py            # over Bluetooth (BLE)
  python gateway/gateway.py --serial   # over USB cable (PC without Bluetooth)
  add --backend http://127.0.0.1:8000  # to forward to the backend (default)
  add --no-backend                     # to only print
"""
import argparse
import asyncio
import json
import os
import re
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

from protocol import (BATTERY_UUID, EVENT_UUID, SERVICE_UUID, VITALS_UUID, decode_event,
                      decode_serial_line, decode_vitals)

DEVICE_NAME = "WristBand"
SILENCE_S = 15          # no vitals for this long = treat the BLE link as lost


TOKEN_FILE = Path(__file__).resolve().parent.parent / "backend" / "ingest_token.txt"


def ingest_token() -> str:
    """Shared secret the backend creates on its first start; /api/ingest refuses data without it."""
    try:
        return TOKEN_FILE.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


class Forwarder:
    """Posts decoded packets to the backend without blocking the receiver."""

    def __init__(self, url):
        self.url = url.rstrip("/") + "/api/ingest" if url else None
        self.warned = False

    def send(self, msg: dict):
        if not self.url:
            return
        threading.Thread(target=self._post, args=(msg,), daemon=True).start()

    def _post(self, msg):
        req = urllib.request.Request(self.url, data=json.dumps(msg).encode(),
                                     headers={"Content-Type": "application/json",
                                              "X-Wristband-Token": ingest_token()})
        try:
            urllib.request.urlopen(req, timeout=3).read()
            self.warned = False
        except Exception as e:
            if not self.warned:
                print(f"  (backend not reachable at {self.url}: {e})")
                self.warned = True


def show(msg: dict):
    ts = time.strftime("%H:%M:%S") + (f" [{msg['hw'][-5:]}]" if msg.get("hw") else "")
    if msg["kind"] == "vitals":
        t = f"{msg['temp_c']:.2f}" if msg["temp_c"] is not None else "--"
        print(f"{ts}  HR {msg['hr'] or '--':>3}  SpO2 {msg['spo2'] or '--':>3}  T {t}  "
              f"act {msg['activity_mg']:>4} mg  batt {msg['battery_pct']}%  "
              f"{'contact' if msg['contact'] else 'no contact'}"
              f"{' settling' if msg['settling'] else ''}{' moving' if msg['moving'] else ''}"
              f"{' SLEEP' if msg.get('sleep') else ''}")
    else:
        print(f"{ts}  *** EVENT {msg['type'].upper()}  peak {msg['peak_g']:.2f} g ***")


def handle(msg: dict, fwd: Forwarder, hw: str = None):
    """hw = the board's fixed hardware identity. The backend uses it to tell wristbands apart and registers a board
    it has never seen as a new wristband (WB-02, WB-03, ...)."""
    msg["received_at"] = time.time()
    if hw:
        msg["hw"] = hw
    show(msg)
    fwd.send(msg)


# ---------- several wristbands: each board is "claimed" by one worker process ----------
CLAIMS = Path(tempfile.gettempdir()) / "wristband_gateway_claims"
CLAIM_STALE_S = 10      # a claim not refreshed for this long belongs to a worker that died


def _claim_path(address):
    return CLAIMS / re.sub(r"[^A-Za-z0-9]", "-", address)


def claimed(address):
    p = _claim_path(address)
    return p.exists() and time.time() - p.stat().st_mtime < CLAIM_STALE_S


def try_claim(address):
    """True if this worker may connect to the board. Creating the file is atomic, so two workers that find the
    same board at the same moment can never both take it."""
    CLAIMS.mkdir(exist_ok=True)
    p = _claim_path(address)
    if p.exists() and not claimed(address):
        p.unlink(missing_ok=True)                    # left behind by a worker that died
    try:
        os.close(os.open(p, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
        return True
    except FileExistsError:
        return False


def refresh_claim(address):
    try:
        os.utime(_claim_path(address))
    except OSError:
        pass


def release_claim(address):
    _claim_path(address).unlink(missing_ok=True)


# ---------- BLE ----------
async def run_ble(fwd: Forwarder):
    from bleak import BleakClient, BleakScanner

    while True:
        # Match the service UUID or the name. The name is only in the scan response, which
        # Windows often doesn't deliver, so the UUID is the reliable match. Boards that another
        # worker already serves are skipped, so every worker ends up with a different wristband.
        found = await BleakScanner.discover(timeout=6.0, return_adv=True)
        dev = None
        for d, adv in found.values():
            if (SERVICE_UUID in [u.lower() for u in adv.service_uuids] or (adv.local_name or d.name) == DEVICE_NAME) \
                    and not claimed(d.address) and try_claim(d.address):
                dev = d
                break
        if dev is None:
            continue                                     # keep looking for a new wristband
        hw = "BLE:" + dev.address.upper()
        print(f"Found wristband {dev.address}")
        disconnected = asyncio.Event()
        last_rx = [time.time()]

        def on_vitals(_, d):
            last_rx[0] = time.time()
            handle(decode_vitals(d), fwd, hw)

        try:
            # use_cached_services=False: Windows' GATT cache can hide the custom service.
            async with BleakClient(dev, disconnected_callback=lambda _: disconnected.set(),
                                   winrt={"use_cached_services": False},
                                   timeout=30.0) as client:  # Windows connects can be slow
                print(f"Connected to {dev.address}")
                await client.start_notify(VITALS_UUID, on_vitals)
                await client.start_notify(EVENT_UUID, lambda _, d: handle(decode_event(d), fwd, hw))
                try:
                    await client.start_notify(BATTERY_UUID, lambda _, d: None)
                except Exception:
                    pass
                last_rx[0] = time.time()
                # Watchdog: the board sends vitals every 1 s. Windows doesn't always report a lost
                # link (seen 2026-11-26: data stopped, no disconnect event), so no data for
                # SILENCE_S also counts as a disconnect.
                while not disconnected.is_set():
                    refresh_claim(dev.address)           # tells the other workers this board is taken
                    try:
                        await asyncio.wait_for(disconnected.wait(), timeout=2.0)
                    except asyncio.TimeoutError:
                        if time.time() - last_rx[0] > SILENCE_S:
                            print(f"No data for {SILENCE_S} s.")
                            break
        except Exception as e:
            print(f"BLE error: {e!r}")
        finally:
            release_claim(dev.address)
        # On Windows the OS keeps the old BLE link open while this process lives, so the board
        # stays "connected" and stops advertising. A fresh process releases it (tested: the
        # board advertises again within seconds), so restart instead of retrying in-process.
        print("Disconnected. Restarting the gateway to release the Bluetooth link...")
        return "restart"


# ---------- Serial ----------
def run_serial(fwd: Forwarder):
    import serial
    import serial.tools.list_ports as lp

    while True:
        ports = [p for p in lp.comports() if p.vid == 0x2886]
        if not ports:
            print("No wristband on USB. Waiting...")
            time.sleep(2)
            continue
        port = ports[0]
        # the board's USB serial number comes from the chip, so it identifies this wristband
        sn = re.sub(r"[^A-Z0-9]", "", (port.serial_number or "").upper())[:36]
        hw = f"USB:{sn}" if len(sn) >= 4 else None
        print(f"Reading {port.device}")
        try:
            with serial.Serial(port.device, 115200, timeout=2) as s:
                s.dtr = True
                while True:
                    line = s.readline().decode(errors="replace")
                    try:
                        msg = decode_serial_line(line)
                    except ValueError as e:
                        print(f"  bad packet: {e}")
                        continue
                    if msg:
                        handle(msg, fwd, hw)
        except serial.SerialException as e:
            print(f"Serial error: {e}. Retrying...")
            time.sleep(2)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--serial", action="store_true", help="read over USB instead of BLE")
    ap.add_argument("--backend", default="http://127.0.0.1:8000")
    ap.add_argument("--no-backend", action="store_true")
    ap.add_argument("--bands", type=int, default=4, help="most wristbands served at once over BLE (default 4)")
    ap.add_argument("--ble-worker", action="store_true", help=argparse.SUPPRESS)
    args = ap.parse_args()
    fwd = Forwarder(None if args.no_backend else args.backend)
    try:
        if args.serial:
            run_serial(fwd)
        elif args.ble_worker:
            # One BLE session with one wristband. Exit code 3 = link dropped, the supervisor starts a new worker.
            return 3 if asyncio.run(run_ble(fwd)) == "restart" else 0
        else:
            # Supervisor: never touches Bluetooth itself, so when a worker exits, Windows frees
            # that worker's BLE link and the board advertises again for the next worker.
            # It keeps --bands workers running; each one serves a different wristband.
            import subprocess
            cmd = [sys.executable, "-u", str(Path(__file__).resolve()), "--ble-worker", *sys.argv[1:]]
            n = max(1, min(args.bands, 10))
            print(f"Gateway: serving up to {n} wristband(s)")
            workers = [None] * n
            try:
                while True:
                    for i, w in enumerate(workers):
                        if w is None or w.poll() is not None:
                            if w is not None and w.returncode not in (0, 3):
                                print(f"Worker {i + 1} stopped (code {w.returncode}); starting it again")
                            workers[i] = subprocess.Popen(cmd)
                            time.sleep(1.5)              # stagger the workers' first scans
                    time.sleep(2)
            finally:
                for w in workers:
                    if w is not None and w.poll() is None:
                        w.terminate()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    sys.exit(main())
