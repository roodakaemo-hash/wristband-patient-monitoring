"""Scan 10 s for BLE devices. The wristband is marked with ***.
Windows often hides its name (it's in the scan response), so it is matched by service UUID."""
import asyncio
from bleak import BleakScanner

SERVICE_UUID = "a3c80000-5d2b-4c8e-9f1a-1b2c3d4e5f60"


async def main():
    print("Scanning 10 s...")
    devices = await BleakScanner.discover(timeout=10.0, return_adv=True)
    found = False
    for addr, (dev, adv) in devices.items():
        is_band = SERVICE_UUID in [u.lower() for u in adv.service_uuids] or adv.local_name == "WristBand"
        found |= is_band
        print(f"{'*** ' if is_band else '    '}{addr}  {adv.local_name}  RSSI {adv.rssi}")
    print("\nWristBand FOUND" if found else "\nWristBand NOT found")


asyncio.run(main())
