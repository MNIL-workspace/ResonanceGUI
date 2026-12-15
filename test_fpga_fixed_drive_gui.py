import os
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt5.QtWidgets import QApplication, QPushButton

from fpga_fixed_drive import record_fixed_drive
from fpga_fixed_drive_gui import FixedDriveDialog
from resonance_fpga_gui import FPGAMainWindow
from test_fpga_fixed_drive import FakeBoard


class FixedDriveGuiTests(unittest.TestCase):
    def test_fpga_window_opens_fixed_capture_and_stops_it(self):
        app = QApplication.instance() or QApplication([])
        board = FakeBoard()

        def tester(dialog):
            self.assertIsInstance(dialog, FixedDriveDialog)
            self.assertEqual(board.calls, [])
            dialog.frequency.setValue(41000)
            dialog.drive.setValue(.002)
            dialog.start_button.click()
            deadline = time.monotonic() + 4
            while not dialog.history[0] and time.monotonic() < deadline:
                app.processEvents()
                time.sleep(.01)
            self.assertIn("fixed", board.calls)
            self.assertTrue(dialog.history[0])
            dialog.close()  # stops worker before the dialog may close
            deadline = time.monotonic() + 4
            while dialog.worker is not None and time.monotonic() < deadline:
                app.processEvents()
                time.sleep(.01)
            self.assertIsNone(dialog.worker)
            self.assertEqual(board.calls[-2:], ["off", "close"])
            self.assertEqual(board.last_parameters.mode.drive_output, "DAC_B")
            self.assertIn("FPGA_drive_output,DAC_B", path.read_text(encoding="utf-8-sig"))
            self.assertIn("41000.001,3,4", path.read_text(encoding="utf-8-sig"))

        def paced(*args, **kwargs):
            # Don't spin at synthetic clock speed while waiting for UI Stop.
            kwargs.update(settle_s=.1, now=lambda: board.clock, pause=time.sleep)
            old = board.drain_stream

            def paced_drain(n):
                time.sleep(.015)
                return old(n)
            board.drain_stream = paced_drain
            return record_fixed_drive(*args, **kwargs)

        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "fixed.csv"
            dialogs = []
            with patch("resonance_gui.STATE_DIR", Path(tmp)), \
                    patch.object(FPGAMainWindow, "_connect_hardware", lambda _: None), \
                    patch("fpga_fixed_drive_gui.FileDialog.getSaveFileName", return_value=(str(path), "")), \
                    patch("fpga_fixed_drive_gui.record_fixed_drive", side_effect=paced), \
                    patch.object(FixedDriveDialog, "exec_", lambda dialog: dialogs.append(dialog) or 0):
                window = FPGAMainWindow()
                window.fpga = board
                button = next(b for b in window.findChildren(QPushButton) if b.text() == "고정 주파수 구동 · I/Q")
                window.drive_output_combo.setCurrentText("DAC_B")
                button.click()
                self.assertEqual(len(dialogs), 1)
                # Keep the mocked modal dialog alive until the test exercises it.
                from PyQt5.QtCore import QCoreApplication, QEvent
                QCoreApplication.removePostedEvents(dialogs[0], QEvent.DeferredDelete)
                try:
                    tester(dialogs[0])
                finally:
                    window.fpga = None
                    window.close()
