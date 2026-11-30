"""Read the XIAO's serial output for N seconds. Usage: python tools/read_serial.py [seconds]"""
import sys, time
import serial, serial.tools.list_ports as lp

secs = float(sys.argv[1]) if len(sys.argv) > 1 else 8
for _ in range(20):  # wait for the board to come back after upload
    ports = [p.device for p in lp.comports() if p.vid == 0x2886]
    if ports:
        break
    time.sleep(0.5)
else:
    sys.exit("No XIAO serial port found. Check USB, or double-tap reset.")
s = serial.Serial(ports[0], 115200, timeout=1)
s.dtr = True
end = time.time() + secs
while time.time() < end:
    line = s.readline().decode(errors="replace").rstrip()
    if line:
        print(line, flush=True)
