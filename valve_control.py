"""Optional serial control of solenoid VALVE1 / VALVE3 (ValveOnly firmware).

Firmware: firmware_tools/valve_only/valve_only.ino on the flow_module Arduino Uno
(115200 baud, CRLF lines). Upload with firmware_tools/Upload_ValveOnly.bat.
  PC -> board : "S<ch><0|1>" explicit set, "A0" all OFF, "Q" query, "H" heartbeat
  board -> PC : "Ready ValveOnly 1" after reset, "V abcd" every 200 ms (CH1..CH4),
                "S<ch><state>" reply, "TIMEOUT" when the PC was silent > 3 s,
                "ERR ..." for an invalid line.
Wiring checked on site (2026-12-17): VALVE1 = CH2 = D9, VALVE3 = CH4 = D11.
CH3 (D10) did not drive the valve plugged into it; swapping the plug fixed it.
The board turns every valve OFF by itself if this PC stops talking for 3 s.
Only the worker thread owns the serial port.
"""
import re
from collections import deque
from threading import Lock
from time import monotonic

from PyQt5.QtCore import QIODevice, QThread, pyqtSignal


CHANNELS = {1: 2, 3: 4}            # valve label -> firmware channel
FIRMWARE = "ValveOnly"
OLD_FIRMWARE = "flow_firm"
BAUD = 115200
IDENTIFY_SECONDS = 8
SILENT_RETRY_SECONDS = 2.5          # no bytes by then -> DTR reset once
ACK_SECONDS = 1.0
REPORT_TIMEOUT = 1.5                # "V" every 200 ms; longer gap = board lost
HEARTBEAT_EVERY = 0.5               # board watchdog is 3 s
ALL_OFF = b"A0\n"
_READY = re.compile(rb"Ready ValveOnly \d+")
_V = re.compile(rb"V ([01]{4})")
_REPLY = re.compile(rb"S([1-4])([01])")
_OLD_P = re.compile(rb"P\s+(?:-?\d+,\s*){4}")
_OLD_SOL = re.compile(rb'main2?\.ch\d_sol\.txt=.*')


def available_ports():
    # Do not require QtSerialPort or probe devices during GUI startup.
    from PyQt5.QtSerialPort import QSerialPortInfo
    return sorted(info.portName() for info in QSerialPortInfo.availablePorts())


def port_descriptions():
    """{port: 'description (manufacturer)'} to help pick the Arduino port."""
    from PyQt5.QtSerialPort import QSerialPortInfo
    out = {}
    for info in QSerialPortInfo.availablePorts():
        out[info.portName()] = " ".join(t for t in (info.description(), info.manufacturer()) if t)
    return out


def _open_port(name, *, listen_only):
    from PyQt5.QtSerialPort import QSerialPort
    port = QSerialPort()
    port.setPortName(name)
    port.setReadBufferSize(4096)
    mode = QIODevice.ReadOnly if listen_only else QIODevice.ReadWrite
    if not port.open(mode) or not port.setBaudRate(BAUD):
        raise OSError(port.errorString())
    return port


class ValveWorker(QThread):
    ready = pyqtSignal()                 # board identified and all valves confirmed OFF
    state_changed = pyqtSignal(object)   # {2: bool, 3: bool} in valve labels
    notice = pyqtSignal(str)             # e.g. board watchdog fired

    def __init__(self, name, parent=None, *, listen_only=False, dtr=False):
        super().__init__(parent)
        self.name = name
        self.listen_only = listen_only
        self.dtr = dtr
        self.rx_bytes = self.report_frames = 0
        self.sample = b""
        self.ready_seen = False
        self.dtr_retried = False
        self.firmware = None
        self.error = ""
        self.bits = None                  # last "V abcd" as list of bools (CH1..CH4)
        self._lock = Lock()
        self._commands = deque()
        self._port = None
        self._last_report = self._last_tx = monotonic()

    # ---------- called from the GUI thread ----------
    def set_valve(self, valve, on):
        if valve not in CHANNELS or self.listen_only or self.isInterruptionRequested():
            return False
        with self._lock:
            self._commands.append((CHANNELS[valve], bool(on)))
        return True

    def off(self):
        if self.listen_only:
            return False
        with self._lock:
            self._commands.clear()
            self._commands.append(None)   # None = A0
        return True

    def disconnect_board(self):
        with self._lock:
            self._commands.clear()
        self.requestInterruption()

    def valve_states(self):
        bits = self.bits or [False] * 4
        return {v: bits[ch - 1] for v, ch in CHANNELS.items()}

    # ---------- serial helpers (worker thread only) ----------
    def _write(self, data):
        if self.listen_only:
            raise RuntimeError("USB diagnostic is read-only")
        if self._port.write(data) != len(data):
            raise OSError(self._port.errorString())
        deadline = monotonic() + .3
        while self._port.bytesToWrite():
            remaining = int(1000 * (deadline - monotonic()))
            if remaining <= 0 or not self._port.waitForBytesWritten(remaining):
                raise OSError(self._port.errorString())
        self._last_tx = monotonic()

    def _read(self):
        """Return one stripped line (or b'') within ~20 ms."""
        p = self._port
        if not p.canReadLine():
            if not p.waitForReadyRead(20) and p.error() not in (p.NoError, p.TimeoutError):
                raise OSError(p.errorString())
            if not p.canReadLine():
                if p.bytesAvailable() > 512:
                    self._capture_partial()
                    p.readAll()
                    raise ValueError("줄바꿈 없는 데이터 · 통신 속도(115200)와 펌웨어를 확인하세요.")
                return b""
        raw = bytes(p.readLine())
        self.rx_bytes += len(raw)
        line = raw.strip()
        if line:
            self.sample = line[:64]
        return line

    def _capture_partial(self):
        remaining = self._port.bytesAvailable()
        if remaining:
            self.rx_bytes += remaining
            self.sample = bytes(self._port.peek(64))

    def _handle(self, line):
        """Track reports. Return (channel, state) for an S reply, else None."""
        m = _V.fullmatch(line)
        if m:
            self._last_report = monotonic()
            bits = [c == ord("1") for c in m[1]]
            if bits != self.bits:
                old = self.valve_states() if self.bits else None
                self.bits = bits
                if self.valve_states() != old:
                    self.state_changed.emit(self.valve_states())
            return None
        m = _REPLY.fullmatch(line)
        if m:
            return int(m[1]), m[2] == b"1"
        if line == b"TIMEOUT":
            self.notice.emit("보드 워치독: PC 통신 3초 끊김 → 모든 밸브 OFF")
        elif _READY.fullmatch(line) and self.firmware:
            self.notice.emit("보드 재시작 감지 → 모든 밸브 OFF")
        elif line.startswith(b"ERR"):
            # e.g. a stray byte on port open. Fatal only while waiting for a reply.
            return "ERR", line
        return None

    # ---------- protocol ----------
    def _identify(self):
        start = monotonic()
        old = 0
        while not self.isInterruptionRequested():
            if monotonic() - start >= IDENTIFY_SECONDS:
                self._capture_partial()
                if old:
                    raise TimeoutError("구 flow_firm 펌웨어 감지 · firmware_tools\\Upload_ValveOnly.bat 로 "
                                       "ValveOnly 펌웨어를 올려주세요.")
                if not self.rx_bytes:
                    raise TimeoutError("수신 0 B · 포트와 ValveOnly 펌웨어 업로드 여부를 확인하세요.")
                raise TimeoutError("응답 형식 불일치 · ValveOnly 펌웨어가 아닙니다.")
            if (monotonic() - start >= SILENT_RETRY_SECONDS and not self.rx_bytes
                    and not self.dtr_retried and not self.listen_only):
                # Assert DTR once: resets the Uno (all outputs LOW) -> "Ready ValveOnly".
                self.dtr_retried = True
                self._port.setDataTerminalReady(True)
                start = monotonic()
                continue
            line = self._read()
            if not line:
                continue
            if _READY.fullmatch(line):
                self.ready_seen = True
            elif _V.fullmatch(line):
                self.report_frames += 1
                if self.report_frames >= 2:
                    self._handle(line)
                    return FIRMWARE
            elif _OLD_P.fullmatch(line) or _OLD_SOL.fullmatch(line):
                old += 1        # never send S commands to the toggle-only flow_firm
                if old >= 3:
                    start = monotonic() - IDENTIFY_SECONDS

    def _drain(self, seconds):
        end = monotonic() + seconds
        while monotonic() < end:
            self._handle(self._read())

    def _wait_reply(self, channel, on):
        deadline = monotonic() + ACK_SECONDS
        while monotonic() < deadline:
            reply = self._handle(self._read())
            if reply and reply[0] == "ERR":
                raise ValueError("보드가 명령을 거부함: " + repr(reply[1])[2:-1])
            if reply and reply[0] == channel:
                if reply[1] is on:
                    return
                raise ValueError(f"CH{channel} 응답 불일치")
        raise TimeoutError(f"CH{channel} {'ON' if on else 'OFF'} 응답 없음")

    def _command(self, channel, on):
        self._write(f"S{channel}{1 if on else 0}\n".encode("ascii"))
        self._wait_reply(channel, on)

    def _all_off(self):
        self._write(ALL_OFF)
        for ch in (1, 2, 3, 4):
            self._wait_reply(ch, False)
        if self.bits:
            self.bits = [False] * 4
            self.state_changed.emit(self.valve_states())

    def run(self):
        try:
            self._port = _open_port(self.name, listen_only=self.listen_only)
            try:
                if self.dtr and not self._port.setDataTerminalReady(True):
                    raise OSError("DTR · " + self._port.errorString())
                self.firmware = self._identify()
                if self.listen_only or not self.firmware:
                    return
                # Terminate any partial line the board may hold (stray byte on open);
                # the resulting ERR is ignored before the first real command.
                self._write(b"\n")
                self._drain(.15)
                self._all_off()
                self.ready.emit()
                while not self.isInterruptionRequested():
                    with self._lock:
                        has = bool(self._commands)
                        cmd = self._commands.popleft() if has else None
                    if has:
                        self._all_off() if cmd is None else self._command(*cmd)
                        continue
                    if monotonic() - self._last_tx >= HEARTBEAT_EVERY:
                        self._write(b"H\n")
                    self._handle(self._read())
                    if monotonic() - self._last_report > REPORT_TIMEOUT:
                        raise TimeoutError("보드 응답 끊김 (V 상태 보고 없음)")
                self._all_off()
            except Exception:
                if self.firmware and not self.listen_only:
                    try:
                        self._write(ALL_OFF)
                    except Exception:
                        pass  # board watchdog still turns valves OFF after 3 s
                raise
            finally:
                self._port.close()
                self._port = None
        except Exception as exc:
            self.error = str(exc) or type(exc).__name__
