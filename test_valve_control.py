from contextlib import ExitStack
import os
from pathlib import Path
import queue
import tempfile
import time
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt5.QtWidgets import QApplication

import resonance_gui as gui
from resonance_fpga_gui import FPGAMainWindow
from valve_gui import ValvePanel
from valve_control import LEGACY, TIMED


class Board:
    """Serial double with the LF replies printed by flow_firm and ValveOnly."""
    NoError, TimeoutError = 0, 12

    def __init__(self, kind, *, acknowledge=True, reply_on=True):
        self.kind = kind
        self.acknowledge = acknowledge
        self.reply_on = reply_on
        self.lines = queue.Queue()
        self.sent = []
        self.closed = False
        self.unplugged = False
        self.end = 0
        if kind == LEGACY:
            self.lines.put(b"Ready\r\n")
            for _ in range(3):
                self.lines.put(b"P 0, 0, 0, 0, \r\n")
        elif kind == TIMED:
            for _ in range(2):
                self.lines.put(b"VLV1 0000\r\n")
        else:
            self.lines.put(b"Ready\r\n")

    def canReadLine(self):
        return not self.lines.empty()

    def readLine(self):
        return self.lines.get_nowait()

    def waitForReadyRead(self, ms):
        time.sleep(ms / 1000)
        if self.end and time.monotonic() >= self.end:
            self.lines.put(b"VLV1 0000\r\n")
            self.end = 0
        return self.canReadLine()

    def bytesAvailable(self):
        return 0

    def error(self):
        return 9 if self.unplugged else self.TimeoutError

    def errorString(self):
        return "USB disconnected"

    def bytesToWrite(self):
        return 0

    def write(self, data):
        self.sent.append((data, time.monotonic()))
        if self.unplugged:
            return -1
        for command in data.decode().splitlines():
            ch = command[1]
            if self.kind == LEGACY:
                on = command.endswith("1")
                if (on and self.reply_on) or (not on and self.acknowledge):
                    state = "ON" if on else "OFF"
                    self.lines.put(f'main2.ch{ch}_sol.txt="{state}"\r\n'.encode())
            elif command.startswith("P"):
                self.end = time.monotonic() + int(command.split()[1]) / 1000
                self.lines.put(b"VLV1 0010\r\n" if ch == "3" else b"VLV1 0001\r\n")
            elif self.acknowledge:
                self.end = 0
                self.lines.put(b"VLV1 0000\r\n")
        return len(data)

    def close(self):
        self.closed = True


class ValveTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.object(gui, "STATE_DIR", Path(tmp.name)))
        stack.enter_context(patch.object(gui, "nidaqmx", None))
        stack.enter_context(patch.object(gui.MainWindow, "_connect_hardware"))
        stack.enter_context(patch.object(FPGAMainWindow, "_connect_hardware"))
        self.scan = stack.enter_context(patch("valve_gui.available_ports", return_value=["COM7"]))
        self.open = stack.enter_context(patch("valve_control._open_port"))

    def until(self, condition, timeout=2):
        deadline = time.monotonic() + timeout
        while not condition():
            self.app.processEvents()
            if time.monotonic() > deadline:
                self.fail(self.panel.status.text())
            time.sleep(.005)

    def connect(self, board, window=None, *, ready=True):
        self.panel = p = window.valves if window else ValvePanel()
        self.addCleanup(p.shutdown)
        self.open.return_value = board
        p.scan.click()
        self.assertFalse(p.connect_btn.isEnabled())
        p.ports.setCurrentIndex(0)
        p.connect_btn.click()
        if ready:
            self.until(p.arm.isEnabled)
            self.assertFalse(p.buttons[2].isEnabled())
            self.assertEqual([data for data, _ in board.sent], [b"S30\nS40\n"])
            p.arm.click()
        return p

    def test_unused_no_serial_on_start_restore_measurement_or_shutdown(self):
        for cls in (gui.MainWindow, FPGAMainWindow):
            window = cls()
            try:
                window._save_last_settings()
                window._restore_last_settings()
                window._lock_auto_controls(True)
                window._lock_auto_controls(False)
                window.emergency_stop()
                self.assertIsNone(window.valves.worker)
                self.assertFalse(window.valves.arm.isEnabled())
            finally:
                window.close()
        self.scan.assert_not_called()
        self.open.assert_not_called()

    def test_missing_module_empty_scan_and_busy_port_stay_local(self):
        self.panel = p = ValvePanel()
        self.scan.side_effect = ImportError("QtSerialPort")
        p.scan.click()
        self.assertIn("QtSerialPort", p.status.text())
        self.scan.side_effect = None
        self.scan.return_value = []
        p.scan.click()
        self.assertFalse(p.connect_btn.isEnabled())
        self.scan.return_value = ["COM7"]
        self.open.side_effect = OSError("busy")
        p.scan.click()
        p.ports.setCurrentIndex(0)
        p.connect_btn.click()
        self.until(lambda: p.worker is None)
        self.assertIn("busy", p.status.text())
        self.assertFalse(p.buttons[3].isEnabled())
        self.assertTrue(p.scan.isEnabled())

    def test_legacy_labels_and_cutoff_without_gui_event_processing(self):
        board = Board(LEGACY)
        p = self.connect(board)
        self.assertFalse(p.duration.isEnabled())
        self.assertFalse(p.worker.pulse(2, 5000))
        for valve, cmd in ((2, b"S31\n"), (3, b"S41\n")):
            before = len(board.sent)
            p.buttons[valve].click()
            self.assertFalse(any(b.isEnabled() for b in p.buttons.values()))
            self.assertFalse(p.worker.pulse(3, 200))
            deadline = time.monotonic() + 1
            while len(board.sent) < before + 2 and time.monotonic() < deadline:
                time.sleep(.01)
            (on, start), (off, end) = board.sent[-2:]
            self.assertEqual((on, off), (cmd, b"S30\nS40\n"))
            self.assertGreaterEqual(end - start, .19)
            self.assertLess(end - start, .4)
            self.until(p.arm.isEnabled)
        p.connect_btn.click()
        self.until(lambda: p.worker is None)
        self.assertTrue(board.closed)
        self.assertFalse(p.arm.isChecked())

    def test_valveonly_pulses_and_manual_cancel(self):
        board = Board(TIMED)
        p = self.connect(board)
        self.assertTrue(p.duration.isEnabled())
        for valve, ms in ((1, 200), (4, 200), (2, 19), (3, 5001)):
            self.assertFalse(p.worker.pulse(valve, ms))
        p.duration.setValue(50)
        p.buttons[2].click()
        self.until(p.arm.isEnabled)
        self.assertEqual(board.sent[1][0], b"P3 50\n")
        p.duration.setValue(5000)
        p.buttons[3].click()
        self.until(lambda: board.sent[-1][0] == b"P4 5000\n")
        p.off_btn.click()
        self.until(p.arm.isEnabled)
        self.assertEqual(board.sent[-1][0], b"S30\nS40\n")
        self.assertFalse(p.arm.isChecked())

    def test_unknown_device_receives_nothing(self):
        board = Board(None)
        p = self.connect(board, ready=False)
        self.until(lambda: board.lines.empty())
        p.connect_btn.click()
        self.until(lambda: p.worker is None)
        self.assertEqual(board.sent, [])
        self.assertTrue(board.closed)

    def test_missing_off_ack_never_enables_pulse(self):
        board = Board(LEGACY, acknowledge=False)
        p = self.connect(board, ready=False)
        self.until(lambda: p.worker is None)
        self.assertFalse(p.arm.isEnabled())
        self.assertIn("OFF 미확인", p.status.text())
        self.assertTrue(all(data == b"S30\nS40\n" for data, _ in board.sent))

    def test_missing_on_ack_still_requests_off(self):
        board = Board(LEGACY, reply_on=False)
        p = self.connect(board)
        p.buttons[2].click()
        self.until(lambda: p.worker is None)
        self.assertEqual(board.sent[-1][0], b"S30\nS40\n")
        self.assertFalse(p.arm.isChecked())

    def test_disconnect_during_pulse_does_not_reconnect(self):
        board = Board(TIMED)
        p = self.connect(board)
        p.duration.setValue(5000)
        p.buttons[2].click()
        self.until(lambda: board.end)
        board.unplugged = True
        self.until(lambda: p.worker is None)
        self.assertIn("OFF 미확인", p.status.text())
        self.assertFalse(p.arm.isChecked())
        self.open.assert_called_once_with("COM7")

    def test_emergency_and_close_stop_active_board(self):
        for cls in (gui.MainWindow, FPGAMainWindow):
            window = cls()
            try:
                for close in (False, True):
                    board = Board(TIMED)
                    p = self.connect(board, window)
                    p.duration.setValue(5000)
                    p.buttons[3].click()
                    self.until(lambda: board.end)
                    if close:
                        self.assertTrue(window.close())
                    else:
                        window._lock_auto_controls(True)
                        self.assertTrue(p.off_btn.isEnabled())
                        window.emergency_stop()
                        window._lock_auto_controls(False)
                    self.until(lambda: p.worker is None)
                    self.assertTrue(board.closed)
                    self.assertEqual(board.sent[-1][0], b"S30\nS40\n")
            finally:
                window.close()
