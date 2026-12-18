"""ValveOnly: turn CH1..CH4 ON one at a time (3 s each) so someone on site can see which valve moves."""
import sys, time
from pathlib import Path
from PyQt5.QtCore import QCoreApplication, QIODevice
from PyQt5.QtSerialPort import QSerialPort
sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
app = QCoreApplication(sys.argv)
log = open(Path(__file__).with_name("firmware_check") / "channel_scan_log.txt", "w", encoding="utf-8")
def w(s):
    line = time.strftime("%H:%M:%S ") + s
    print(line, flush=True); log.write(line + "\n"); log.flush()
p = QSerialPort(); p.setPortName("COM3")
if not p.open(QIODevice.ReadWrite):
    w("OPEN FAIL " + p.errorString() + "  (close ResonanceGUI valve connection first)"); sys.exit(1)
p.setBaudRate(115200)
buf = b""
def pump(sec):
    """Read for sec seconds, sending a heartbeat every 0.5 s. Return last V line."""
    global buf
    t0 = time.monotonic(); last_h = 0; last_v = None
    while time.monotonic() - t0 < sec:
        if time.monotonic() - last_h > .5:
            p.write(b"H\n"); p.waitForBytesWritten(200); last_h = time.monotonic()
        if p.waitForReadyRead(20):
            buf += bytes(p.readAll())
            *lines, buf = buf.split(b"\n")
            for l in lines:
                l = l.strip()
                if l.startswith(b"V "): last_v = l.decode()
                elif l: w("  board: " + l.decode(errors="replace"))
    return last_v
def send(c):
    p.write(c); p.waitForBytesWritten(200)
p.write(b"\n"); send(b"A0\n"); v = pump(1.5)
w(f"start, all OFF -> {v}")
try:
    for ch in (1, 2, 3, 4):
        send(f"S{ch}1\n".encode())
        v = pump(0.4)
        w(f">>> CH{ch} (D{ch + 7}) ON   status {v}   <- watch which valve clicks")
        pump(2.6)
        send(f"S{ch}0\n".encode())
        v = pump(0.4)
        w(f"    CH{ch} OFF  status {v}")
        pump(2.0)
finally:
    send(b"A0\n"); v = pump(1.0)
    w(f"end, all OFF -> {v}")
    p.close()
