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
from valve_gui import ValvePanel, ValveUSBCheck
from valve_control import FIRMWARE, OLD_FIRMWARE


class Board:
    """Serial double that answers like firmware_tools/valve_only/valve_only.ino."""
    NoError, TimeoutError = 0, 12

    def __init__(self, *, acknowledge=True, silent_until_dtr=False, kind=FIRMWARE, stray=False):
        self.kind = kind
        self.stray = stray      # a garbage byte reached the board when the port opened
        self.acknowledge = acknowledge
        self.silent = silent_until_dtr
        self.lines = queue.Queue()
        self.sent = []
        self.closed = False
        self.dtr = []
        self.partial = b""
        self.unplugged = False
        self.valve = {1: 0, 2: 0, 3: 0, 4: 0}
        self._next_v = 0
        if kind == FIRMWARE and not self.silent:
            self.lines.put(b"Ready ValveOnly 1\r\n")

    def _tick(self):
        if self.unplugged or self.silent:
            return
        now = time.monotonic()
        if now >= self._next_v:
            self._next_v = now + .05
            if self.kind == FIRMWARE:
                bits = "".join(str(self.valve[c]) for c in (1, 2, 3, 4))
                self.lines.put(f"V {bits}\r\n".encode())
            elif self.kind == OLD_FIRMWARE:
                self.lines.put(b"P 0, 0, 0, 0, \r\n")

    def canReadLine(self):
        self._tick()
        return not self.lines.empty()

    def readLine(self):
        return self.lines.get_nowait()

    def waitForReadyRead(self, ms):
        time.sleep(ms / 1000)
        return self.canReadLine()

    def bytesAvailable(self):
        return len(self.partial)

    def peek(self, size):
        return self.partial[:size]

    def readAll(self):
        data, self.partial = self.partial, b""
        return data

    def setDataTerminalReady(self, enabled):
        self.dtr.append(enabled)
        if enabled and self.silent:
            self.silent = False
            self.valve = {1: 0, 2: 0, 3: 0, 4: 0}
            self.lines.put(b"Ready ValveOnly 1\r\n")
        return True

    def error(self):
        return 9 if self.unplugged else self.TimeoutError

    def errorString(self):
        return "USB disconnected"

    def bytesToWrite(self):
        return 0

    def write(self, data):
        self.sent.append(data)
        if self.unplugged:
            return -1
        if self.kind != FIRMWARE:
            return len(data)
        for command in data.decode().split("\n")[:-1] if data.endswith(b"\n") else data.decode().splitlines():
            if self.stray:
                self.stray = False
                self.lines.put(b"ERR \xf0" + command.encode() + b"\r\n")
                continue
            if command == "A0":
                self.valve = {1: 0, 2: 0, 3: 0, 4: 0}
                if self.acknowledge:
                    for ch in (1, 2, 3, 4):
                        self.lines.put(f"S{ch}0\r\n".encode())
            elif command.startswith("S"):
                ch, on = int(command[1]), int(command[2])
                self.valve[ch] = on
                if self.acknowledge or on:
                    self.lines.put(f"S{ch}{on}\r\n".encode())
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
        stack.enter_context(patch("valve_gui.port_descriptions", return_value={"COM7": "USB-SERIAL CH340"}))
        self.open = stack.enter_context(patch("valve_control._open_port"))

    def until(self, condition, timeout=3):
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
            self.assertFalse(p.buttons[1].isEnabled())
            self.assertEqual(board.valve[2], 0)
            self.assertEqual(board.valve[4], 0)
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

    def test_missing_module_and_busy_port_stay_local(self):
        self.panel = p = ValvePanel()
        self.scan.side_effect = ImportError("QtSerialPort")
        p.scan.click()
        self.assertIn("QtSerialPort", p.status.text())
        self.scan.side_effect = None
        self.open.side_effect = OSError("busy")
        p.scan.click()
        p.ports.setCurrentIndex(0)
        p.connect_btn.click()
        self.until(lambda: p.worker is None)
        self.assertIn("busy", p.status.text())
        self.assertFalse(p.buttons[3].isEnabled())

    def test_on_off_latching_for_valve1_and_valve3(self):
        board = Board()
        p = self.connect(board)
        self.assertEqual(sorted(p.buttons), [1, 3])
        self.assertIn("VALVE1 · CH2", p.buttons[1].text())
        for valve, ch in ((1, 2), (3, 4)):
            p.buttons[valve].click()
            self.until(lambda: board.valve[ch] == 1 and p.buttons[valve].isChecked())
            self.assertIn("ON", p.buttons[valve].text())
            time.sleep(.3)  # stays ON (no pulse)
            self.app.processEvents()
            self.assertEqual(board.valve[ch], 1)
        self.assertEqual(board.valve[1] + board.valve[3], 0)
        p.buttons[1].click()
        self.until(lambda: board.valve[2] == 0 and not p.buttons[1].isChecked())
        p.off_btn.click()
        self.until(lambda: board.valve[4] == 0)
        p.connect_btn.click()
        self.until(lambda: p.worker is None)
        self.assertTrue(board.closed)
        self.assertEqual(board.sent[-1], b"A0\n")

    def test_disconnect_turns_valves_off(self):
        board = Board()
        p = self.connect(board)
        p.buttons[3].click()
        self.until(lambda: board.valve[4] == 1)
        p.connect_btn.click()
        self.until(lambda: p.worker is None)
        self.assertEqual((board.valve[2], board.valve[4]), (0, 0))
        self.assertIn("연결 해제", p.status.text())

    def test_silent_board_gets_dtr_reset_and_connects(self):
        with patch("valve_control.SILENT_RETRY_SECONDS", .1):
            board = Board(silent_until_dtr=True)
            self.connect(board)
            self.assertEqual(board.dtr, [True])

    def test_old_toggle_firmware_is_never_commanded(self):
        with patch("valve_control.IDENTIFY_SECONDS", .5):
            board = Board(kind=OLD_FIRMWARE)
            p = self.connect(board, ready=False)
            self.until(lambda: p.worker is None)
            self.assertEqual(board.sent, [])
            self.assertIn("Upload_ValveOnly", p.status.text())

    def test_stray_byte_on_open_does_not_break_connection(self):
        board = Board(stray=True)
        p = self.connect(board)
        p.buttons[1].click()
        self.until(lambda: board.valve[2] == 1)

    def test_heartbeat_is_sent_while_connected(self):
        board = Board()
        self.connect(board)
        self.until(lambda: b"H\n" in board.sent)

    def test_missing_off_ack_reports_and_never_arms(self):
        board = Board(acknowledge=False)
        p = self.connect(board, ready=False)
        self.until(lambda: p.worker is None)
        self.assertFalse(p.arm.isEnabled())
        self.assertIn("OFF 미확인", p.status.text())

    def test_unplug_reports_unconfirmed_off(self):
        board = Board()
        p = self.connect(board)
        board.unplugged = True
        self.until(lambda: p.worker is None, timeout=6)
        self.assertIn("OFF 미확인", p.status.text())

    def diagnose(self, board, *, standalone=False):
        self.panel = p = ValveUSBCheck() if standalone else ValvePanel()
        self.addCleanup(p.shutdown)
        self.open.return_value = board
        p.scan.click()
        p.ports.setCurrentIndex(0)
        p.diagnose.click()
        self.until(lambda: p.worker is None, timeout=4)
        self.open.assert_called_with("COM7", listen_only=True)
        self.assertEqual(board.sent, [])
        self.assertTrue(board.closed)
        return p.status.text()

    def test_receive_only_identifies_without_sending(self):
        text = self.diagnose(Board(), standalone=True)
        self.assertIn(FIRMWARE, text)
        self.assertIn("RX >", text)
        self.assertTrue(self.panel.connect_btn.isHidden())

    @patch("valve_control.IDENTIFY_SECONDS", .1)
    def test_timeout_messages(self):
        for data, expected in ((b"", "수신 0 B"), (b"other sketch", "응답 형식 불일치")):
            board = Board(kind=None)
            if data:
                board.lines.put(data + b"\r\n")
            self.assertIn(expected, self.diagnose(board))

    def test_emergency_and_close_stop_active_board(self):
        for cls in (gui.MainWindow, FPGAMainWindow):
            window = cls()
            try:
                for close in (False, True):
                    board = Board()
                    p = self.connect(board, window)
                    p.buttons[3].click()
                    self.until(lambda: board.valve[4] == 1)
                    if close:
                        self.assertTrue(window.close())
                    else:
                        window.emergency_stop()
                    self.until(lambda: p.worker is None)
                    self.assertTrue(board.closed)
                    self.assertEqual(board.valve[4], 0)
            finally:
                window.close()


    # ---- 5 s automatic close after Ping-Pong stop / regulator 0 V ----
    def window_with_valve_on(self, cls):
        window = cls()
        self.addCleanup(window.close)
        board = Board()
        p = self.connect(board, window)
        p.buttons[3].click()
        self.until(lambda: board.valve[4] == 1)
        return window, board, p

    @patch("valve_gui.AUTO_OFF_SECONDS", .3)
    def test_regulator_zero_closes_valves_after_delay(self):
        for cls in (gui.MainWindow, FPGAMainWindow):
            window, board, p = self.window_with_valve_on(cls)
            started = time.monotonic()
            self.assertTrue(window._write_pressure_pair(0.0, 0.0))
            self.assertTrue(p.auto_off_pending())
            self.assertEqual(board.valve[4], 1)          # not immediately
            self.until(lambda: board.valve[4] == 0)
            self.assertGreaterEqual(time.monotonic() - started, .25)
            self.until(lambda: "자동 OFF 완료" in p.status.text())
            self.assertIn("에어레귤레이터 0 V", p.status.text())
            self.assertIsNotNone(p.worker)               # still connected

    @patch("valve_gui.AUTO_OFF_SECONDS", .3)
    def test_zero_button_path_also_closes_valves(self):
        window, board, p = self.window_with_valve_on(gui.MainWindow)
        window.zero_daq_channels()
        self.until(lambda: board.valve[4] == 0)

    @patch("valve_gui.AUTO_OFF_SECONDS", .3)
    def test_new_pressure_within_delay_cancels_close(self):
        window, board, p = self.window_with_valve_on(gui.MainWindow)
        window._write_pressure_pair(0.0, 0.0)
        self.assertTrue(window._write_pressure_pair(1.0, 0.5))
        self.assertFalse(p.auto_off_pending())
        self.assertIn("취소", p.status.text())
        deadline = time.monotonic() + .6
        while time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(.01)
        self.assertEqual(board.valve[4], 1)

    @patch("valve_gui.AUTO_OFF_SECONDS", .3)
    def test_pingpong_stop_closes_valves_after_delay(self):
        for cls in (gui.MainWindow, FPGAMainWindow):
            window, board, p = self.window_with_valve_on(cls)
            window.start_pingpong()
            self.assertTrue(window.pingpong_active)
            window._disarm_pingpong()                    # e.g. Plotter/PLL stop, idle timeout
            self.assertTrue(p.auto_off_pending())
            self.until(lambda: board.valve[4] == 0)
            self.assertIn("Ping-Pong 정지됨", p.status.text())

    @patch("valve_gui.AUTO_OFF_SECONDS", .3)
    def test_pingpong_start_cancels_pending_close(self):
        window, board, p = self.window_with_valve_on(gui.MainWindow)
        window._write_pressure_pair(0.0, 0.0)
        window.start_pingpong()
        self.assertFalse(p.auto_off_pending())
        window._disarm_pingpong()
        self.until(lambda: board.valve[4] == 0)

    def test_auto_close_without_valve_board_is_silent(self):
        for cls in (gui.MainWindow, FPGAMainWindow):
            window = cls()
            self.addCleanup(window.close)
            self.assertTrue(window._write_pressure_pair(0.0, 0.0))
            window.start_pingpong()
            window.stop_pingpong()
            self.assertFalse(window.valves.auto_off_pending())
            self.assertIsNone(window.valves.worker)
        self.open.assert_not_called()


if __name__ == "__main__":
    unittest.main()
