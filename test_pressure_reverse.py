from contextlib import ExitStack
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt5.QtWidgets import QApplication

import resonance_gui as gui
from resonance_fpga_gui import FPGAMainWindow


class PressureReverseTests(unittest.TestCase):
    """One-click differential-pressure reversal (8. 에어레귤레이터)."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.object(gui, "STATE_DIR", Path(tmp.name)))
        stack.enter_context(patch.object(gui, "nidaqmx", None))   # commands only, no DAQ
        stack.enter_context(patch.object(gui.MainWindow, "_connect_hardware"))
        stack.enter_context(patch.object(FPGAMainWindow, "_connect_hardware"))

    def window(self, cls=gui.MainWindow):
        w = cls()
        self.addCleanup(w.close)
        return w

    def outputs(self, w):
        return tuple(round(w.pressure_commands[ch], 6) for ch in gui.DAQ_CHANNELS.values())

    def apply(self, w, base, delta, direction):
        w.pp_base_v_spin.setValue(base)
        w.pp_delta_v_spin.setValue(delta)
        w.pressure_direction_combo.setCurrentIndex(direction)
        w.pressure_apply_btn.click()

    def test_button_swaps_outputs_and_direction_in_both_windows(self):
        for cls in (gui.MainWindow, FPGAMainWindow):
            w = self.window(cls)
            self.apply(w, 0.5, 0.2, 0)
            self.assertEqual(self.outputs(w), (0.6, 0.4))
            w.pressure_reverse_btn.click()
            self.assertEqual(self.outputs(w), (0.4, 0.6))
            self.assertEqual(w.pressure_direction_combo.currentIndex(), 1)
            self.assertIn("AO0 0.400 V / AO1 0.600 V", w.pressure_applied_label.text())
            w.pressure_reverse_btn.click()
            self.assertEqual(self.outputs(w), (0.6, 0.4))
            self.assertEqual(w.pressure_direction_combo.currentIndex(), 0)

    def test_reverse_keeps_applied_values_not_unapplied_settings(self):
        w = self.window()
        self.apply(w, 0.5, 0.2, 0)
        w.pp_delta_v_spin.setValue(1.0)          # edited but not applied
        w.pressure_reverse_btn.click()
        self.assertEqual(self.outputs(w), (0.4, 0.6))

    def test_no_differential_only_flips_selector(self):
        w = self.window()
        self.assertEqual(self.outputs(w), (0.0, 0.0))
        w.pressure_direction_combo.setCurrentIndex(0)
        self.assertFalse(w.reverse_pressure_direction())
        self.assertEqual(self.outputs(w), (0.0, 0.0))
        self.assertEqual(w.pressure_direction_combo.currentIndex(), 1)
        self.assertIn("방향 선택만", w.pressure_applied_label.text())

    def test_failed_write_leaves_direction_unchanged(self):
        w = self.window()
        self.apply(w, 0.5, 0.2, 0)
        with patch.object(w, "_write_pressure_pair", return_value=False):
            self.assertFalse(w.reverse_pressure_direction())
        self.assertEqual(self.outputs(w), (0.6, 0.4))
        self.assertEqual(w.pressure_direction_combo.currentIndex(), 0)

    def test_locked_while_differential_hold_runs(self):
        w = self.window()
        w._lock_pressure_feedback_controls(True)
        self.assertFalse(w.pressure_reverse_btn.isEnabled())
        w._lock_pressure_feedback_controls(False)
        self.assertTrue(w.pressure_reverse_btn.isEnabled())

    def test_reverse_during_pingpong_is_a_manual_pressure_change(self):
        w = self.window()
        self.apply(w, 0.5, 0.2, 0)
        w.start_pingpong()
        self.assertTrue(w.pingpong_active)
        self.assertTrue(w.reverse_pressure_direction())
        self.assertEqual(self.outputs(w), (0.4, 0.6))
        self.assertTrue(w.pingpong_active)
        self.assertEqual(w.pp_status_label.text(), "상태: 입자 통과 대기")


if __name__ == "__main__":
    unittest.main()
