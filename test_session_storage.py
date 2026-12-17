import csv
import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

import raw_binary

from session_storage import PlotterSpool, RAW_COLUMNS, atomic_json, atomic_sweep


def raw_row(index):
    return ["s", index / 1800, 1.2e6 + index * 1e-4, 1e-3 + index * 1e-9, 12.5, 1e-3, -2e-6,
            0.0, 0.01 * (index % 7), 1.2e6 + index * 1e-4, 0.25, 1, 0.05, 1.5, 1.2, "A_to_B",
            "Manual", 0, 12.0, 10.0, 2.0, 25.0, 1e-3, 2e-3, "manual_voltage", "", "OFF",
            None, index // 10, ""]


class SessionStorageTests(unittest.TestCase):
    def test_spool_exports_every_row_then_discards_temporary_file(self):
        with tempfile.TemporaryDirectory() as directory:
            spool = PlotterSpool()
            temp_path = spool.path
            rows = [["session", index / 100, 5000 + index] + [""] * (len(RAW_COLUMNS) - 3)
                    for index in range(5000)]
            for offset in range(0, len(rows), 500):
                spool.append(rows[offset:offset + 500])
            output = Path(directory) / "raw.csv"
            spool.export(output, {"SessionID": "session", "Logged_row_count": spool.rows})
            with output.open(encoding="utf-8-sig", newline="") as handle:
                exported = list(csv.reader(handle))
            self.assertEqual(exported[0], ["# Metadata", "SessionID", "session"])
            self.assertEqual(exported[2], RAW_COLUMNS)
            self.assertEqual(len(exported) - 3, len(rows))
            for written, row in zip(exported[3:], rows):
                self.assertEqual(written[0], "session")
                self.assertEqual(float(written[1]), row[1])
                self.assertEqual(float(written[2]), row[2])
                self.assertEqual(written[3:], [""] * (len(RAW_COLUMNS) - 3))
            spool.discard()
            self.assertFalse(temp_path.exists())
            self.assertTrue(output.exists())

    def test_final_binary_save_renames_spool_and_keeps_it_after_discard(self):
        with tempfile.TemporaryDirectory() as directory:
            spool = PlotterSpool(directory)
            temp_path = spool.path
            self.assertEqual(temp_path.parent, Path(directory))
            spool.append([raw_row(i) for i in range(1000)])
            snapshot = Path(directory) / "snapshot.rgraw"
            spool.export(snapshot, {"SessionID": "s", "Logged_row_count": 1000}, final=False)
            self.assertTrue(temp_path.exists())
            output = Path(directory) / "raw.rgraw"
            spool.export(output, {"SessionID": "s", "Logged_row_count": 1000}, final=True)
            self.assertFalse(temp_path.exists())
            spool.discard()
            self.assertTrue(output.exists())
            for path in (snapshot, output):
                metadata, columns, frame = raw_binary.read_frame(path)
                self.assertEqual(metadata, {"SessionID": "s", "Logged_row_count": "1000"})
                self.assertEqual(columns, RAW_COLUMNS)
                np.testing.assert_array_equal(frame.Time_s, [i / 1800 for i in range(1000)])
                np.testing.assert_array_equal(frame.Frequency_Hz, [1.2e6 + i * 1e-4 for i in range(1000)])
                self.assertEqual(frame.FlowDirection.iloc[0], "A_to_B")
                self.assertTrue(pd.isna(frame.PressureControlLog.iloc[0]))

    def test_binary_matches_csv_for_every_raw_reader(self):
        from baseline_analysis import load_plotter_csv
        from baseline_offline import load_noise_csv
        from particle_review_core import load_raw
        from particle_review_io import load_review_csv
        import pingpong_review
        with tempfile.TemporaryDirectory() as directory:
            spool = PlotterSpool(directory)
            spool.append([raw_row(i) for i in range(3000)])
            metadata = {"SessionID": "s", "Measurement_start_timestamp_local": "2026-12-17T15:00:00",
                        "Nested": {"a": [1, 2]}}
            csv_path, bin_path = Path(directory) / "raw.csv", Path(directory) / "raw.rgraw"
            spool.export(csv_path, metadata)
            spool.export(bin_path, metadata, final=True)
            spool.discard()
            a, b = load_plotter_csv(csv_path), load_plotter_csv(bin_path)
            self.assertEqual(a["metadata"], b["metadata"])
            self.assertEqual(a["header"], b["header"])
            # Time and frequency are exact; other columns are float32 on disk.
            for key in ("time_s", "frequency_hz"):
                np.testing.assert_array_equal(a[key], b[key])
            for key in ("amplitude_v", "phase_deg", "phase_error_deg"):
                np.testing.assert_allclose(a[key], b[key], rtol=1e-6)
            self.assertEqual(a["rows"][5]["FlowDirection"], b["rows"][5]["FlowDirection"])
            self.assertEqual(float(a["rows"][5]["Time_s"]), float(b["rows"][5]["Time_s"]))
            a, b = load_noise_csv(csv_path), load_noise_csv(bin_path)
            for key in a["columns"]:
                np.testing.assert_allclose(a["columns"][key], b["columns"][key], rtol=1e-6)
            (fa, ma), (fb, mb) = load_raw(csv_path), load_raw(bin_path)
            self.assertEqual(ma, mb)
            self.assertEqual(list(fa.columns), list(fb.columns))
            for name in fa.columns:
                if pd.api.types.is_numeric_dtype(fa[name]):
                    np.testing.assert_allclose(fa[name].to_numpy(float), fb[name].to_numpy(float),
                                               rtol=1e-6, err_msg=name)
                else:
                    self.assertEqual(fa[name].fillna("").astype(str).tolist(),
                                     fb[name].fillna("").astype(str).tolist(), name)
            (ra, _), (rb, _) = load_review_csv(csv_path, use_cache=False), load_review_csv(bin_path)
            np.testing.assert_array_equal(ra.Frequency_Hz, rb.Frequency_Hz)
            self.assertEqual(rb.FlowDirection.astype(str).iloc[0], "A_to_B")
            self.assertEqual(pingpong_review.read_metadata(csv_path), pingpong_review.read_metadata(bin_path))
            for (ba, la), (bb, lb) in zip(pingpong_review.blocks(csv_path), pingpong_review.blocks(bin_path)):
                np.testing.assert_allclose(ba, bb, rtol=1e-6)
                np.testing.assert_array_equal(la, lb)

    def test_unfinalized_recording_keeps_complete_rows(self):
        with tempfile.TemporaryDirectory() as directory:
            spool = PlotterSpool(directory)
            spool.append([raw_row(i) for i in range(100)])
            spool.sync()
            path = spool.path
            spool.writer.close()  # simulated crash: no metadata trailer
            with path.open("ab") as handle:
                handle.write(b"partial")
            metadata, _, frame = raw_binary.read_frame(path)
            self.assertEqual(len(frame), 100)
            self.assertEqual(metadata["Recovered_unfinalized_recording"], "True")
            spool.discard()

    def test_converter_round_trips_binary_and_csv(self):
        import raw_convert
        with tempfile.TemporaryDirectory() as directory:
            spool = PlotterSpool(directory)
            spool.append([raw_row(i) for i in range(2500)])
            source = Path(directory) / "first.csv"
            spool.export(source, {"SessionID": "s"})
            spool.discard()
            self.assertEqual(raw_convert.main(["--to-binary", str(source)]), 0)
            binary = source.with_suffix(".rgraw")
            self.assertLess(binary.stat().st_size, source.stat().st_size)
            back = Path(directory) / "back" / "first.csv"
            back.parent.mkdir()
            binary.rename(back.with_suffix(".rgraw"))
            self.assertEqual(raw_convert.main([str(back.parent)]), 0)
            self.assertEqual(source.read_text(encoding="utf-8-sig"), back.read_text(encoding="utf-8-sig"))


    def test_interrupted_metadata_write_never_adds_fake_rows(self):
        with tempfile.TemporaryDirectory() as directory:
            spool = PlotterSpool(directory)
            spool.append([raw_row(i) for i in range(100)])
            output = Path(directory) / "raw.rgraw"
            long_metadata = {"SessionID": "s", "History": "x" * 5000}
            spool.export(output, long_metadata, final=True)
            spool.discard()
            header, _, _ = raw_binary.read_header(output)
            boundary = header["data_offset"] + header["finalized_data_bytes"]
            for cut in (boundary, boundary + 7):  # crash before / during the trailer
                with output.open("r+b") as handle:
                    handle.truncate(cut)
                metadata, _, frame = raw_binary.read_frame(output)
                self.assertEqual(len(frame), 100)
                np.testing.assert_array_equal(frame.Time_s, [i / 1800 for i in range(100)])
                self.assertNotIn("History", metadata)

    def test_failed_move_keeps_spool_usable_for_another_path(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as directory:
            spool = PlotterSpool(directory)
            spool.append([raw_row(i) for i in range(50)])
            with patch.object(raw_binary, "move_file", side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    spool.export(Path(directory) / "first.rgraw", {"SessionID": "s"}, final=True)
            self.assertTrue(spool.path.exists())
            spool.append([raw_row(i) for i in range(50, 60)])
            second = Path(directory) / "second.rgraw"
            spool.export(second, {"SessionID": "s"}, final=True)
            spool.discard()
            _, _, frame = raw_binary.read_frame(second)
            self.assertEqual(len(frame), 60)

    def test_saving_onto_the_spool_file_itself(self):
        with tempfile.TemporaryDirectory() as directory:
            spool = PlotterSpool(directory)
            spool.append([raw_row(i) for i in range(20)])
            with self.assertRaises(OSError):
                spool.export(spool.path, {"SessionID": "s"}, final=False)
            spool.export(spool.path, {"SessionID": "s"}, final=True)
            path = spool.path
            spool.discard()
            self.assertTrue(path.exists())
            self.assertEqual(len(raw_binary.read_frame(path)[2]), 20)

    def test_converter_refuses_to_overwrite_its_own_input(self):
        import raw_convert
        with tempfile.TemporaryDirectory() as directory:
            spool = PlotterSpool(directory)
            spool.append([raw_row(i) for i in range(20)])
            csv_path, bin_path = Path(directory) / "run.csv", Path(directory) / "run.rgraw"
            spool.export(csv_path, {"SessionID": "s"})
            spool.export(bin_path, {"SessionID": "s"}, final=True)
            spool.discard()
            before = csv_path.read_bytes(), bin_path.read_bytes()
            self.assertEqual(raw_convert.main(["--overwrite", str(csv_path)]), 1)
            self.assertEqual(raw_convert.main(["--to-binary", "--overwrite", str(bin_path)]), 1)
            self.assertEqual((csv_path.read_bytes(), bin_path.read_bytes()), before)
            # A failed conversion keeps an existing target and leaves no partial file.
            broken = Path(directory) / "broken.rgraw"
            broken.write_bytes(raw_binary.MAGIC + b"garbage")
            target = broken.with_suffix(".csv")
            target.write_text("keep", encoding="utf-8")
            self.assertEqual(raw_convert.main(["--overwrite", str(broken)]), 1)
            self.assertEqual(target.read_text(encoding="utf-8"), "keep")
            self.assertEqual(sorted(p.name for p in Path(directory).glob("*.partial")), [])

    def test_failed_copy_to_other_drive_keeps_existing_target(self):
        from unittest.mock import patch
        import os, shutil
        with tempfile.TemporaryDirectory() as directory:
            spool = PlotterSpool(directory)
            spool.append([raw_row(i) for i in range(30)])
            target = Path(directory) / "raw.rgraw"
            spool.export(target, {"SessionID": "snapshot"}, final=False)
            before = target.read_bytes()
            spool.append([raw_row(i) for i in range(30, 40)])
            with patch.object(os, "replace", side_effect=[OSError("cross-device")]), \
                    patch.object(shutil, "copyfile", side_effect=OSError("No space left on device")):
                with self.assertRaises(OSError):
                    spool.export(target, {"SessionID": "final"}, final=True)
            self.assertEqual(target.read_bytes(), before)
            self.assertEqual(list(Path(directory).glob("*.partial")), [])
            spool.export(target, {"SessionID": "final"}, final=True)
            spool.discard()
            metadata, _, frame = raw_binary.read_frame(target)
            self.assertEqual((metadata["SessionID"], len(frame)), ("final", 40))

    def test_rows_before_a_write_error_can_still_be_saved(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as directory:
            spool = PlotterSpool(directory)
            spool.append([raw_row(i) for i in range(30)])
            spool.sync()
            with patch.object(spool.writer, "append_rows", side_effect=OSError("No space left on device")):
                spool.append([raw_row(i) for i in range(30, 40)])
                spool._queue.join()
            self.assertIsNotNone(spool.write_error)
            with self.assertRaises(OSError):
                spool.append([raw_row(40)])
            spool_path = spool.path
            spool.discard()  # not saved yet: the spool must survive
            self.assertTrue(spool_path.exists())

            spool = PlotterSpool(directory)
            spool.append([raw_row(i) for i in range(30)])
            spool.sync()
            with patch.object(spool.writer, "append_rows", side_effect=OSError("No space left on device")):
                spool.append([raw_row(i) for i in range(30, 40)])
                spool._queue.join()
            other = Path(directory) / "other"
            other.mkdir()
            for target in (other / "saved.rgraw", other / "saved.csv"):
                spool.export(target, {"SessionID": "s"}, final=True)
                metadata, _, frame = raw_binary.read_frame(target) if target.suffix == ".rgraw" \
                    else (None, None, pd.read_csv(target, comment="#"))
                self.assertEqual(len(frame), 30)
            metadata, _, _ = raw_binary.read_frame(other / "saved.rgraw")
            self.assertIn("No space", metadata["Recording_write_error"])
            self.assertEqual(metadata["Logged_row_count"], "30")
            self.assertEqual(metadata["Rows_not_recorded"], "10")
            self.assertEqual((spool.rows, spool.last_saved_rows), (30, 30))
            spool_path = spool.path
            spool.discard()  # saved now: the spool can go
            self.assertFalse(spool_path.exists())

    def test_empty_metadata_trailer_is_reported_as_recovered(self):
        with tempfile.TemporaryDirectory() as directory:
            spool = PlotterSpool(directory)
            spool.append([raw_row(i) for i in range(10)])
            output = Path(directory) / "raw.rgraw"
            spool.export(output, {}, final=True)
            spool.discard()
            header, metadata, rows = raw_binary.read_header(output)
            self.assertEqual((header["recovered"], metadata, rows), (False, {"Logged_row_count": "10"}, 10))
            with output.open("r+b") as handle:
                handle.truncate(header["data_offset"] + header["finalized_data_bytes"])
            header, metadata, rows = raw_binary.read_header(output)
            self.assertTrue(header["recovered"])
            self.assertEqual(metadata["Metadata_trailer_incomplete"], "True")
            self.assertEqual(rows, 10)

    def test_saved_row_count_comes_from_the_file(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as directory:
            spool = PlotterSpool(directory)
            spool.append([raw_row(i) for i in range(30)])
            spool.sync()
            with patch.object(spool.writer, "append_rows", side_effect=OSError("No space left on device")):
                spool.append([raw_row(i) for i in range(30, 40)])
                spool._queue.join()
            self.assertEqual((spool.accepted, spool.rows), (40, 30))
            target = Path(directory) / "saved.rgraw"
            # The GUI's own count (40) must not survive into the saved file.
            spool.export(target, {"SessionID": "s", "Logged_row_count": 40}, final=True)
            metadata, _, frame = raw_binary.read_frame(target)
            self.assertEqual((len(frame), metadata["Logged_row_count"], spool.last_saved_rows),
                             (30, "30", 30))
            spool.discard()

    def test_metadata_failure_on_full_spool_drive_still_saves_elsewhere(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as directory:
            spool = PlotterSpool(directory)
            spool.append([raw_row(i) for i in range(25)])
            spool_path = spool.path
            other = Path(directory) / "other"
            other.mkdir()
            full = OSError("No space left on device")
            with patch.object(spool.writer, "finalize", side_effect=full), \
                    patch.object(raw_binary, "finalize_copy", side_effect=full):
                with self.assertRaises(OSError):
                    spool.export(other / "a.rgraw", {"SessionID": "s"}, final=True)
            self.assertEqual(list(other.iterdir()), [])
            with patch.object(spool.writer, "finalize", side_effect=full):
                spool.export(other / "b.rgraw", {"SessionID": "s"}, final=True)
            metadata, _, frame = raw_binary.read_frame(other / "b.rgraw")
            self.assertEqual((len(frame), metadata["SessionID"]), (25, "s"))
            self.assertFalse(spool.persisted)
            spool.discard()  # saved elsewhere: the spool can go
            self.assertFalse(spool_path.exists())

    def test_failed_save_keeps_spool_on_discard(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as directory:
            spool = PlotterSpool(directory)
            spool.append([raw_row(i) for i in range(5)])
            with patch.object(raw_binary, "move_file", side_effect=OSError("No space left on device")):
                with self.assertRaises(OSError):
                    spool.export(Path(directory) / "a.rgraw", {}, final=True)
            spool.discard()
            self.assertTrue(spool.path.exists())

    def test_conversion_leaves_unrelated_partial_files_alone(self):
        import raw_convert
        with tempfile.TemporaryDirectory() as directory:
            spool = PlotterSpool(directory)
            spool.append([raw_row(i) for i in range(20)])
            source = Path(directory) / "run.rgraw"
            spool.export(source, {"SessionID": "s"}, final=True)
            spool.discard()
            other = Path(directory) / "run.csv.partial"
            other.write_text("someone else's file", encoding="utf-8")
            self.assertEqual(raw_convert.main([str(source)]), 0)
            self.assertEqual(other.read_text(encoding="utf-8"), "someone else's file")
            self.assertEqual(sorted(p.name for p in Path(directory).iterdir()),
                             ["run.csv", "run.csv.partial", "run.rgraw"])

    def test_missing_rows_count_includes_rows_refused_after_an_error(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as directory:
            spool = PlotterSpool(directory)
            spool.append([raw_row(i) for i in range(30)])
            spool.sync()
            with patch.object(spool.writer, "append_rows", side_effect=OSError("No space left on device")):
                spool.append([raw_row(i) for i in range(30, 40)])
                self.assertEqual(spool.rows_on_disk(), 30)  # waits for the queue
            with self.assertRaises(OSError):
                spool.append([raw_row(i) for i in range(40, 50)])  # refused, never counted
            target = Path(directory) / "saved.rgraw"
            spool.export(target, {"Received_sample_count": 50}, final=True)
            metadata, _, _ = raw_binary.read_frame(target)
            self.assertEqual((metadata["Logged_row_count"], metadata["Rows_not_recorded"]), ("30", "20"))
            spool.discard()

    def test_failed_resave_keeps_previous_metadata(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as directory:
            spool = PlotterSpool(directory)
            spool.append([raw_row(i) for i in range(20)])
            target = Path(directory) / "saved.rgraw"
            spool.export(target, {"SessionID": "first"}, final=True)
            original = spool.writer._write_trailer
            def disk_full(data_bytes, trailer):
                if b"second" in trailer:
                    original(data_bytes, trailer[:5])  # partly written, then full
                    raise OSError("No space left on device")
                return original(data_bytes, trailer)
            with patch.object(spool.writer, "_write_trailer", side_effect=disk_full):
                with self.assertRaises(OSError):
                    spool.export(target, {"SessionID": "second"}, final=True)
            metadata, _, frame = raw_binary.read_frame(target)
            self.assertEqual((metadata["SessionID"], len(frame)), ("first", 20))
            spool.discard()

    def test_converter_types_columns_from_the_whole_file(self):
        import raw_convert
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "other.csv"
            lines = ["Time_s,Frequency_Hz,Note"] + [f"{i},{1000 + i}," for i in range(60)]
            lines[55] = "54,1054,valve opened"
            source.write_text("\n".join(lines) + "\n", encoding="utf-8")
            target = Path(directory) / "other.rgraw"
            raw_convert.csv_to_binary(source, target, chunk_rows=10)
            _, _, frame = raw_binary.read_frame(target)
            self.assertEqual(frame.Note.iloc[54], "valve opened")
            self.assertEqual(len(frame), 60)

    def test_converter_refuses_lossy_conversion_unless_asked(self):
        import raw_convert
        with tempfile.TemporaryDirectory() as directory:
            spool = PlotterSpool(directory)
            spool.append([raw_row(i) for i in range(5)])
            source = Path(directory) / "raw.csv"
            spool.export(source, {"SessionID": "s"})
            spool.discard()
            text = source.read_text(encoding="utf-8-sig").replace(",12.5,", ",oops,", 1)
            source.write_text(text, encoding="utf-8-sig")
            self.assertEqual(raw_convert.main(["--to-binary", str(source)]), 1)
            self.assertFalse(source.with_suffix(".rgraw").exists())
            self.assertEqual(raw_convert.main(["--to-binary", "--lossy", str(source)]), 0)
            self.assertTrue(source.with_suffix(".rgraw").exists())

    def test_resave_restores_metadata_when_header_write_fails(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as directory:
            spool = PlotterSpool(directory)
            spool.append([raw_row(i) for i in range(20)])
            target = Path(directory) / "saved.rgraw"
            spool.export(target, {"SessionID": "first"}, final=True)
            original, calls = spool.writer._write_header, []
            def failing_once():
                calls.append(1)
                if len(calls) == 1:
                    raise OSError("No space left on device")
                return original()
            with patch.object(spool.writer, "_write_header", side_effect=failing_once):
                with self.assertRaises(OSError):
                    spool.export(target, {"SessionID": "second"}, final=True)
            metadata, _, frame = raw_binary.read_frame(target)
            self.assertEqual((metadata["SessionID"], len(frame)), ("first", 20))
            spool.discard()

    def test_partially_written_first_batch_is_still_recoverable(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as directory:
            spool = PlotterSpool(directory)
            original = spool.writer.append_rows
            def partial(rows):
                original(rows[:60])
                raise OSError("No space left on device")
            with patch.object(spool.writer, "append_rows", side_effect=partial):
                spool.append([raw_row(i) for i in range(100)])
                spool._queue.join()
            self.assertEqual(spool.rows, 60)
            target = Path(directory) / "other.rgraw"
            spool.export(target, {"Received_sample_count": 100}, final=True)
            metadata, _, frame = raw_binary.read_frame(target)
            self.assertEqual((len(frame), metadata["Rows_not_recorded"]), (60, "40"))
            spool.discard()

    def test_spool_saved_in_place_can_be_saved_again(self):
        with tempfile.TemporaryDirectory() as directory:
            spool = PlotterSpool(directory)
            spool.append([raw_row(i) for i in range(20)])
            spool.export(spool.path, {"SessionID": "first"}, final=True)
            spool.export(spool.path, {"SessionID": "second"}, final=True)
            metadata, _, frame = raw_binary.read_frame(spool.path)
            self.assertEqual((metadata["SessionID"], len(frame)), ("second", 20))
            spool.discard()

    def test_last_settings_and_sweep_are_replaced_atomically(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = Path(directory) / "last_settings.json"
            sweep = Path(directory) / "last_sweep.npz"
            atomic_json(settings, {"values": {"pll_center_spin": 12345.0}})
            atomic_json(settings, {"values": {"pll_center_spin": 23456.0}})
            self.assertEqual(json.loads(settings.read_text())["values"]["pll_center_spin"], 23456.0)
            atomic_sweep(sweep, {"freqs": np.array([1., 2.]), "R": np.array([.1, .2])})
            atomic_sweep(sweep, {"freqs": np.array([3., 4.]), "R": np.array([.3, .4])})
            with np.load(sweep, allow_pickle=False) as result:
                np.testing.assert_array_equal(result["freqs"], [3., 4.])


if __name__ == "__main__":
    unittest.main()
