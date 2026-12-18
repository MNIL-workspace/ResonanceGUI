"""Drive the real board through valve_control.ValveWorker (no GUI): connect, VALVE2/3 ON->OFF, disconnect."""
import sys, time
sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from PyQt5.QtCore import QCoreApplication
from valve_control import CHANNELS, ValveWorker
app = QCoreApplication(sys.argv)
w = ValveWorker("COM3")
events = []
w.ready.connect(lambda: events.append("ready"))
w.state_changed.connect(lambda s: events.append(f"state {s}"))
w.notice.connect(lambda t: events.append(f"notice {t}"))
def pump(sec, cond=lambda: False):
    t0 = time.monotonic()
    while time.monotonic() - t0 < sec and not cond():
        app.processEvents(); time.sleep(.01)
w.start()
pump(12, lambda: "ready" in events or w.isFinished())
print("firmware:", w.firmware, "error:", w.error)
if "ready" in events:
    for v in CHANNELS:
        w.set_valve(v, True); pump(1.0); print(f"VALVE{v} ON  ->", w.valve_states())
        w.set_valve(v, False); pump(1.0); print(f"VALVE{v} OFF ->", w.valve_states())
    pump(4); print("idle 4 s (heartbeat keeps link):", w.valve_states(), "error:", w.error or "-")
    w.disconnect_board()
w.wait(5000); pump(.3)
print("events:", events)
print("final error:", w.error or "-")
