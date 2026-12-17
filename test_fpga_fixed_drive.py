import csv
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

import numpy as np
from fpga_backend import StreamBatch
from fpga_fixed_drive import record_fixed_drive


class FakeBoard:
    connected = True
    channel = 0
    dropped_local_batches = 0

    def __init__(self, payload=(3, 4, -4, 3)):
        self.calls = []
        self.receiver = self.last_parameters = None
        self.payload = payload
        self.streaming = False
        self.clock = 0.
        self.fail_start = False

    def stop_output(self):
        self.calls.append("off")
        self.streaming = False

    def stop_stream(self):
        self.calls.append("close")
        self.receiver = None

    def start_stream(self, *, signal):
        self.calls.append(signal)
        self.receiver = SimpleNamespace(error=None)

    def apply_verified_sweep_preset(self, low, high, drive, *, drive_output):
        assert low == high and drive > 0
        self.calls.append(("preset", low, drive))
        self.last_parameters = SimpleNamespace(mode=SimpleNamespace(run=False, enable_agc=True, drive_output=drive_output))

    def set_fixed_frequency(self, frequency):
        self.calls.append(("set", frequency))
        return frequency + .001

    def start_fixed(self, *, stream):
        self.calls.append("fixed")
        assert stream
        if self.fail_start:
            raise OSError("mock failure")
        self.streaming = True

    def drain_stream(self, max_batches):
        self.clock += .2
        if not self.streaming or self.payload is None:
            return []
        return [StreamBatch(0, 0, 99, "gap", 2, self.clock, np.array(self.payload))]


class FixedDriveTests(unittest.TestCase):
    def setUp(self):
        self.folder = TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name) / "fixed.csv"

    def record(self, board, stopped, preview=lambda *args: None):
        return record_fixed_drive(board, self.path, 42000, .005, stopped=stopped,
                                  preview=preview, settle_s=.1, timeout_s=.3,
                                  now=lambda: board.clock, pause=lambda _: None)

    def test_fixed_iq_append_and_clean_stop(self):
        board = FakeBoard()
        updates = []
        n = self.record(board, lambda: bool(updates), lambda *args: updates.append(args))
        self.assertEqual(board.calls, ["off", "signed", ("preset", 42000, .005),
                                      ("set", 42000), "fixed", "off", "close"])
        self.assertEqual(board.last_parameters.mode.drive_output, "DAC_A")
        self.assertEqual(n, 2)
        with self.path.open(encoding="utf-8-sig") as file:
            rows = list(csv.DictReader(line for line in file if not line.startswith("#")))
        self.assertEqual([(r["I_counts"], r["Q_counts"]) for r in rows], [("3", "4"), ("-4", "3")])
        self.assertEqual([r["MissingPacketsBefore"] for r in rows], ["2", "0"])
        self.assertEqual([r["Magnitude_counts"] for r in rows], ["5.0", "5.0"])
        self.assertEqual(rows[0]["Drive_Hz"], "42000.001")
        self.assertEqual(rows[0]["HostPacketTime_s"], rows[1]["HostPacketTime_s"])
        self.assertAlmostEqual(float(rows[0]["Phase_deg"]), 53.13, places=2)

    def test_binary_recording_matches_csv_columns(self):
        import raw_binary
        csv_board, updates = FakeBoard(), []
        self.record(csv_board, lambda: len(updates) >= 3, lambda *args: updates.append(args))
        with self.path.open(encoding="utf-8-sig") as file:
            expected = list(csv.DictReader(line for line in file if not line.startswith("#")))
        self.path = self.path.with_suffix(".rgraw")
        board, updates = FakeBoard(), []
        n = self.record(board, lambda: len(updates) >= 3, lambda *args: updates.append(args))
        self.assertEqual(board.calls[-2:], ["off", "close"])
        self.assertTrue(raw_binary.is_raw_binary(self.path))
        metadata, columns, frame = raw_binary.read_frame(self.path)
        self.assertEqual(n, len(frame))
        self.assertEqual(columns, list(expected[0]))
        self.assertEqual(metadata["Programmed_drive_Hz"], "42000.001")
        self.assertEqual(len(frame), len(expected))
        for row, (_, got) in zip(expected, frame.iterrows()):
            for name in ("HostPacketTime_s", "Drive_Hz", "Magnitude_counts", "Phase_deg"):
                self.assertAlmostEqual(float(row[name]), float(got[name]), places=9)
            for name in ("ReceivedPairIndex", "I_counts", "Q_counts", "PacketIndex",
                         "PairInPacket", "MissingPacketsBefore"):
                self.assertEqual(int(row[name]), int(got[name]), name)
            self.assertEqual(row["SequenceClass"], got["SequenceClass"])
        converted = self.path.with_name("converted.csv")
        raw_binary.write_csv(self.path, converted)
        with converted.open(encoding="utf-8-sig") as file:
            rows = list(csv.DictReader(line for line in file if not line.startswith("#")))
        self.assertEqual([r["PairInPacket"] for r in rows], [r["PairInPacket"] for r in expected])

    def test_failure_during_start_closes_both_paths(self):
        board = FakeBoard()
        board.fail_start = True
        with self.assertRaisesRegex(OSError, "mock failure"):
            self.record(board, lambda: False)
        self.assertEqual(board.calls[-2:], ["off", "close"])

    def test_malformed_payload_and_timeout_clean_up(self):
        for payload, error in (((1,), RuntimeError), (None, TimeoutError)):
            with self.subTest(payload=payload):
                board = FakeBoard(payload)
                self.path.unlink(missing_ok=True)
                with self.assertRaises(error):
                    self.record(board, lambda: False)
                self.assertEqual(board.calls[-2:], ["off", "close"])

    def test_existing_file_is_not_overwritten_or_energized(self):
        self.path.write_text("existing")
        board = FakeBoard()
        with self.assertRaises(FileExistsError):
            self.record(board, lambda: False)
        self.assertEqual(self.path.read_text(), "existing")
        self.assertEqual(board.calls, [])
