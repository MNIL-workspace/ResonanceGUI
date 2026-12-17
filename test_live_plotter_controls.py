import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt5.QtWidgets import QApplication
import resonance_gui as gui


class LivePlotterControlTests(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        self.folder = tempfile.TemporaryDirectory()
        self.patches = [
            patch.object(gui, "STATE_DIR", Path(self.folder.name)),
            patch.object(gui.MainWindow, "_connect_hardware"),
            patch.object(gui, "nidaqmx", None),
        ]
        for item in self.patches:
            item.start()
        self.window = gui.MainWindow()
        self.window.plotter_actual_rate_hz = 12500.0
        self.window.plotter_worker = MagicMock()
        self.window.plotter_worker.isRunning.return_value = True
        self.window.measurement_metadata = {"SessionID": "test"}
        self.window._schedule_live_particle_analysis = MagicMock()
        self.window._refresh_plotter_ui = MagicMock()

    def tearDown(self):
        self.window.plotter_worker = None
        self.window.close()
        self.app.processEvents()
        for item in reversed(self.patches):
            item.stop()
        self.folder.cleanup()

    def sample(self, time_s):
        return (time_s, float("nan"), float("nan"), 39000.0,
                float("nan"), float("nan"), float("nan"))

    def test_no_disk_recording_still_updates_live_data(self):
        self.window.plotter_record_check.setChecked(False)
        self.window._reset_plotter_logs()
        self.assertIsNone(self.window.plotter_spool)
        self.window.on_plotter_batch([self.sample(0.1)])
        self.assertEqual(self.window.received_sample_count, 1)
        self.assertEqual(self.window.analysis_t, [0.1])
        self.assertEqual(self.window.plot_t, [0.1])

    def test_pause_skips_samples_and_preserves_detector_history(self):
        self.window._reset_plotter_logs()
        self.window.on_plotter_batch([self.sample(0.1)])
        self.window.live_particle_thresholds = [{"threshold_hz": .08}]
        self.window.live_particle_events = [{"time_s": .1, "family": "short"}]
        self.window.toggle_plotter_pause()
        self.assertTrue(self.window.plotter_paused)
        self.window.on_plotter_batch([self.sample(1.0)])
        self.assertEqual(self.window.plotter_spool.rows, 1)
        self.window.toggle_plotter_pause()
        self.assertFalse(self.window.plotter_paused)
        self.assertEqual(self.window.live_particle_events[0]["time_s"], .1)
        self.assertEqual(self.window.live_particle_thresholds[0]["threshold_hz"], .08)
        self.assertEqual(self.window.analysis_t, [])
        self.window.on_plotter_batch([self.sample(1.1 + i * .00008) for i in range(4)])
        self.assertEqual(self.window.plotter_spool.rows, 5)
        self.assertTrue(self.window.analysis_t)
        self.assertGreaterEqual(self.window.analysis_t[0], 1.1)


    def test_save_after_stop_renames_spool_into_place(self):
        import raw_binary
        self.window.plotter_spool_dir_edit.setText(self.folder.name)
        self.window._reset_plotter_logs()
        spool_path = self.window.plotter_spool.path
        self.assertEqual(spool_path.parent, Path(self.folder.name))
        self.window.on_plotter_batch([self.sample(0.1 + i * .00008) for i in range(50)])
        self.window.plotter_worker.isRunning.return_value = False
        target = Path(self.folder.name) / "saved"
        with patch.object(gui.QFileDialog, "getSaveFileName",
                          return_value=(str(target), "Raw binary (*.rgraw)")), \
                patch.object(gui.QMessageBox, "information"), \
                patch.object(gui.QMessageBox, "critical") as critical:
            self.window.export_plotter_csv()
        critical.assert_not_called()
        saved = target.with_suffix(".rgraw")
        self.assertFalse(spool_path.exists())
        metadata, _, frame = raw_binary.read_frame(saved)
        self.assertEqual(len(frame), 50)
        self.assertEqual(metadata["Logged_row_count"], "50")
        self.window._reset_plotter_logs()  # a new run must not delete the saved file
        self.assertTrue(saved.exists())

    def test_integration_check_waits_for_queued_rows_and_fails_on_write_error(self):
        self.window._reset_plotter_logs()
        self.window.on_plotter_batch([self.sample(0.1 + i * .00008) for i in range(10)])
        spool = self.window.plotter_spool
        spool.sync()
        with patch.object(spool.writer, "append_rows", side_effect=OSError("No space left on device")):
            self.window.on_plotter_batch([self.sample(0.2 + i * .00008) for i in range(5)])
            recording = self.window._integration_result()["raw_recording"]
        self.assertEqual(recording["temporary_file_rows"], 10)
        self.assertFalse(recording["pass"])

if __name__ == "__main__":
    unittest.main()
