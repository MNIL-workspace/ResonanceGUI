"""Verify valve_only firmware on COM3: Ready, explicit S/Q replies, PC watchdog."""
import sys, time
from PyQt5.QtCore import QCoreApplication, QIODevice
from PyQt5.QtSerialPort import QSerialPort
CRLF = b"\r\n"
app = QCoreApplication(sys.argv)
p = QSerialPort(); p.setPortName("COM3")
if not p.open(QIODevice.ReadWrite): print("OPEN FAIL", p.errorString()); sys.exit(1)
p.setBaudRate(115200)
def listen(sec):
    buf = b""; t0 = time.monotonic()
    while time.monotonic() - t0 < sec:
        if p.waitForReadyRead(20): buf += bytes(p.readAll())
    return buf
def send(c, sec=.5):
    p.write(c); p.waitForBytesWritten(300)
    r = listen(sec).split(CRLF)
    lines = [l for l in r if l and not l.startswith(b"V ")]
    vs = [l for l in r if l.startswith(b"V ")][-1:]
    print(repr(c), "->", lines, " last V:", vs)
p.setDataTerminalReady(False); time.sleep(.1); p.setDataTerminalReady(True)
boot = listen(3); print("boot:", boot[:120])
for c in (b"Q\n", b"S31\n", b"S31\n", b"S30\n", b"S30\n", b"S41\n", b"A0\n", b"S32\n", b"X\n"):
    send(c)
send(b"S31\n")
tail = [l for l in listen(4).split(CRLF) if l and l != b"V 0010"]
print("silent 4 s for watchdog:", tail[:6])
send(b"A0\n")
p.close(); print("closed")
