"""Optional serial control of the two labelled solenoid outputs.

The board labels are zero-based, but both serial protocols count from one.
Only the worker owns the serial port, including the legacy pulse deadline.
"""
import re
from threading import Event, Lock
from time import monotonic

from PyQt5.QtCore import QIODevice, QThread, pyqtSignal


CHANNELS = {2: 3, 3: 4}
LEGACY = "flow_firm"
TIMED = "ValveOnly"
LEGACY_MS = 200
OFF = b"S30\nS40\n"
_PRESSURE = re.compile(rb"P\s+(?:\d+,\s*){4}")
_BITS = re.compile(rb"VLV1 ([01]{4})")
_SOL = re.compile(rb'main2\.ch([34])_sol\.txt="(ON|OFF)"')


def available_ports():
    # Do not require QtSerialPort or probe devices during GUI startup.
    from PyQt5.QtSerialPort import QSerialPortInfo
    return sorted(info.portName() for info in QSerialPortInfo.availablePorts())


def _open_port(name):
    from PyQt5.QtSerialPort import QSerialPort
    port = QSerialPort()
    port.setPortName(name)
    port.setReadBufferSize(4096)
    if not port.setBaudRate(115200) or not port.open(QIODevice.ReadWrite):
        raise OSError(port.errorString())
    return port


class ValveWorker(QThread):
    ready = pyqtSignal()

    def __init__(self, name, parent=None):
        super().__init__(parent)
        self.name = name
        self.firmware = None
        self.error = ""
        self._cancel = Event()
        self._lock = Lock()
        self._available = False
        self._request = None

    def pulse(self, valve, ms):
        """Accept one request only after the board has acknowledged OFF."""
        if valve not in CHANNELS or type(ms) is not int or not 20 <= ms <= 5000:
            return False
        with self._lock:
            if not self._available or self._cancel.is_set() or self.isInterruptionRequested():
                return False
            if self.firmware == LEGACY and ms != LEGACY_MS:
                return False
            self._available = False
            self._request = CHANNELS[valve], ms
            return True

    def off(self):
        with self._lock:
            self._available = False
            self._request = None
            self._cancel.set()

    def disconnect_board(self):
        self.requestInterruption()
        self.off()

    def _write(self, data):
        if self._port.write(data) != len(data):
            raise OSError(self._port.errorString())
        deadline = monotonic() + .2
        while self._port.bytesToWrite():
            remaining = int(1000 * (deadline - monotonic()))
            if remaining <= 0 or not self._port.waitForBytesWritten(remaining):
                raise OSError(self._port.errorString())

    def _read(self):
        """Bound every wait so OFF and application shutdown can interrupt a pulse."""
        p = self._port
        if not p.canReadLine():
            if not p.waitForReadyRead(10) and p.error() not in (p.NoError, p.TimeoutError):
                raise OSError(p.errorString())
            if not p.canReadLine():
                if p.bytesAvailable() > 256:
                    raise ValueError("Invalid valve data")
                return b""
        return bytes(p.readLine()).strip()

    def _identify(self):
        # An Arduino may reset on open. Listen passively before sending anything.
        pressure = reports = 0
        deadline = monotonic() + 6
        while not self.isInterruptionRequested():
            if monotonic() >= deadline:
                raise TimeoutError("No flow_firm / ValveOnly data")
            line = self._read()
            if _PRESSURE.fullmatch(line):
                pressure += 1
                if pressure >= 3:
                    return LEGACY
            elif _BITS.fullmatch(line):
                reports += 1
                if reports >= 2:
                    return TIMED

    def _read_state(self):
        """Return a channel-state update, ignoring unrelated pressure telemetry."""
        line = self._read()
        if line in (b"ERR OFF", b"Ready"):
            raise ValueError("Board reset or rejected command")
        if self.firmware == TIMED:
            match = _BITS.fullmatch(line)
            if match:
                self._last_report = monotonic()
                bits = match[1]
                if bits[:2] != b"00":
                    raise ValueError("CH1/CH2 active")
                return {3: bits[2:3] == b"1", 4: bits[3:4] == b"1"}
        else:
            if _PRESSURE.fullmatch(line):
                self._last_report = monotonic()
            match = _SOL.fullmatch(line)
            if match:
                return {int(match[1]): match[2] == b"ON"}
        if monotonic() - self._last_report > 1.8:
            raise TimeoutError("Heartbeat lost")
        return {}

    def _confirm_off(self):
        # Target only CH3/CH4. ValveOnly also accepts these two legacy commands.
        self._write(OFF)
        deadline = monotonic() + 1.2
        states = {}
        reports = 0
        while monotonic() < deadline:
            update = self._read_state()
            if not update:
                continue
            states.update(update)
            reports = 0 if any(states.values()) else reports + 1
            if states == {3: False, 4: False} and (self.firmware == LEGACY or reports >= 2):
                return
        raise TimeoutError("No OFF acknowledgement")

    def _wait_request(self):
        with self._lock:
            if self._cancel.is_set() or self.isInterruptionRequested():
                return
            self._available = True
        self.ready.emit()
        while not self._cancel.is_set():
            if any(self._read_state().values()):
                raise ValueError("Unexpected ON")
            with self._lock:
                if self._request:
                    request, self._request = self._request, None
                    return request

    def _pulse(self, channel, ms):
        if self._cancel.is_set():
            return
        legacy = self.firmware == LEGACY
        cmd = f"S{channel}1\n" if legacy else f"P{channel} {ms}\n"
        deadline = monotonic() + ms / 1000
        self._write(cmd.encode("ascii"))
        seen = False
        # ValveOnly times the output on the MCU. Legacy requires a PC-side OFF
        # even if the ON response never arrives or the GUI thread is blocked.
        while not self._cancel.is_set() and monotonic() < deadline + (0 if legacy else .5):
            states = self._read_state()
            if any(on and ch != channel for ch, on in states.items()):
                raise ValueError("Unexpected ON")
            if states.get(channel):
                seen = True
            elif seen and channel in states:
                return
        if not self._cancel.is_set() and (not legacy or not seen):
            raise TimeoutError("Pulse not acknowledged")

    def run(self):
        try:
            self._port = _open_port(self.name)
            try:
                self.firmware = self._identify()
                if not self.firmware:
                    return
                self._last_report = monotonic()
                while True:
                    self._cancel.clear()
                    self._confirm_off()
                    if self.isInterruptionRequested():
                        break
                    request = self._wait_request()
                    if request:
                        self._pulse(*request)
            except Exception:
                if self.firmware:
                    try:
                        self._write(OFF)
                    except Exception:
                        pass  # Report an unconfirmed shutdown below.
                raise
            finally:
                self._port.close()
                self._port = None
        except Exception as exc:
            self.error = str(exc) or type(exc).__name__
        finally:
            self.off()
