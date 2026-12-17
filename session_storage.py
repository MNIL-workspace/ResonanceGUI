"""Disk-backed Plotter rows and small persistent GUI state."""
import json
import os
import queue
import tempfile
import threading
from pathlib import Path

import numpy as np

import raw_binary


RAW_COLUMNS = [
    "SessionID", "Time_s", "Frequency_Hz", "Amplitude_R_V", "Phase_deg", "X_V", "Y_V",
    "PLL_TargetPhase_deg", "PLL_PhaseError_deg", "PLL_FrequencyCommand_Hz",
    "PLL_Correction_Hz", "PLL_LockStatus", "PLLStatusAge_s",
    "PressureCommand_A_V", "PressureCommand_B_V", "FlowDirection", "SwitchState", "SwitchEvent",
    "MeasuredPressure_A_kPa", "MeasuredPressure_B_kPa", "MeasuredDifferentialPressure_kPa",
    "Temperature_C", "DemodReadLatency_s", "PLLReadLatency_s",
    "PressureControlMode", "PressureTargetDifferential_kPa", "PressureControlState",
    "PressureSampleAge_s", "PressureSampleID", "PressureControlLog",
]


# Storage type of each raw column.  Time and frequency stay float64; the
# other measured values keep ~7 significant digits as float32.
RAW_KINDS = {
    "SessionID": "text", "Time_s": "f8", "Frequency_Hz": "f8", "Amplitude_R_V": "f4",
    "Phase_deg": "f4", "X_V": "f4", "Y_V": "f4", "PLL_TargetPhase_deg": "f4",
    "PLL_PhaseError_deg": "f4", "PLL_FrequencyCommand_Hz": "f8", "PLL_Correction_Hz": "f4",
    "PLL_LockStatus": "f4", "PLLStatusAge_s": "f4", "PressureCommand_A_V": "f4",
    "PressureCommand_B_V": "f4", "FlowDirection": "text", "SwitchState": "text",
    "SwitchEvent": "f4", "MeasuredPressure_A_kPa": "f4", "MeasuredPressure_B_kPa": "f4",
    "MeasuredDifferentialPressure_kPa": "f4", "Temperature_C": "f4",
    "DemodReadLatency_s": "f4", "PLLReadLatency_s": "f4", "PressureControlMode": "text",
    "PressureTargetDifferential_kPa": "f4", "PressureControlState": "text",
    "PressureSampleAge_s": "f4", "PressureSampleID": "f8", "PressureControlLog": "text",
}
RAW_FIELDS = [(name, RAW_KINDS[name]) for name in RAW_COLUMNS]
UNSAVED_PREFIX = "resonance_plotter_unsaved_"


class PlotterSpool:
    """Disk-backed raw rows written by a background thread in binary form.

    Rows go to ``directory`` (the system temporary folder when empty).  Saving
    to ``.rgraw`` after recording has stopped renames this file instead of
    copying it, so a save does not need twice the disk space.  A file that is
    never saved is deleted by :meth:`discard`, as before.
    """

    def __init__(self, directory=None):
        directory = Path(directory) if directory else None
        if directory is not None and not directory.is_dir():
            directory = None
        fd, name = tempfile.mkstemp(prefix=UNSAVED_PREFIX, suffix=raw_binary.EXTENSION,
                                    dir=str(directory) if directory else None)
        os.close(fd)
        self.path = Path(name)
        self.writer = raw_binary.RawBinaryWriter(self.path, RAW_FIELDS)
        self.accepted = 0   # rows handed to append()
        self.dropped = 0    # rows the writer could not store after an error
        self._processed = 0  # rows taken from the queue by the writer thread
        self.first_t = None
        self.last_t = None
        self.persisted = False
        self.last_saved_rows = None
        self._failures = 0  # write errors and failed saves so far
        self._saved_after = 0  # value of _failures at the last successful save
        self._error = None
        self._queue = queue.Queue()
        self._thread = threading.Thread(target=self._run, name="PlotterSpoolWriter", daemon=True)
        self._thread.start()

    @property
    def rows(self):
        """Rows accepted and not lost to a write error."""
        return self.accepted - self.dropped

    def _run(self):
        while True:
            rows = self._queue.get()
            try:
                if rows is None:
                    return
                self._processed += len(rows)
                if self._error is None:
                    self.writer.append_rows(rows)
                else:
                    self.dropped += len(rows)
            except BaseException as exc:  # reported on the next append/export
                # Part of the failed batch may be on disk: count complete records.
                try:
                    self.dropped = self._processed - raw_binary.read_header(self.path)[2]
                except Exception:
                    self.dropped += len(rows)
                self._error = exc
                self._failures += 1
            finally:
                self._queue.task_done()

    def _raise_error(self):
        if self._error is not None:
            raise OSError(f"raw recording write failed: {self._error}") from self._error

    def append(self, rows):
        if not rows:
            return
        self._raise_error()
        self._queue.put(list(rows))
        self.accepted += len(rows)
        if self.first_t is None:
            self.first_t = float(rows[0][1])
        self.last_t = float(rows[-1][1])

    def _drain(self):
        if self._thread.is_alive():
            self._queue.join()

    def sync(self):
        """Wait until every appended row is on disk."""
        self._drain()
        self._raise_error()

    def rows_on_disk(self):
        """Wait for queued rows, then count the complete records in the file."""
        self._drain()
        return raw_binary.read_header(self.path)[2]

    @property
    def write_error(self):
        return self._error

    def export(self, path, metadata, final=False):
        """Save every complete row on disk with ``metadata``; return the path.

        ``.csv`` targets get the legacy CSV layout.  Other targets get the
        binary file: renamed into place when ``final`` (recording stopped),
        otherwise copied as a snapshot while recording continues.  The saved
        row count comes from the file itself (``last_saved_rows``) and is
        written as ``Logged_row_count``; rows that never reached the disk
        (against ``Received_sample_count`` when given) are reported as
        ``Rows_not_recorded``.
        """
        path = Path(path)
        self._drain()
        try:
            self.last_saved_rows = self._export(path, dict(metadata), final)
        except BaseException:
            self._failures += 1
            raise
        self._saved_after = self._failures
        return path

    def _export(self, path, metadata, final):
        _, _, on_disk = raw_binary.read_header(self.path)
        metadata["Logged_row_count"] = on_disk
        expected = self.accepted
        try:  # rows refused after a write error never reached append()
            expected = max(expected, int(metadata.get("Received_sample_count", 0)))
        except (TypeError, ValueError):
            pass
        if on_disk != expected:
            metadata["Rows_not_recorded"] = expected - on_disk
        if self._error is not None:
            metadata["Recording_write_error"] = str(self._error)
        same = path.exists() and path.resolve() == self.path.resolve()
        if self._error is not None:
            if same:
                raise OSError("기록 오류가 난 임시 파일 자체에는 저장할 수 없습니다. 다른 위치를 고르세요.")
            self._snapshot(path, metadata)
            return on_disk
        if path.suffix.lower() == ".csv":
            self._snapshot(path, metadata)
            return on_disk
        if same:
            if not (final or self.persisted):
                raise OSError("기록 중인 임시 파일 자체에는 저장할 수 없습니다. 다른 이름을 고르세요.")
            self.writer.finalize(metadata)
            self.persisted = True  # the user chose this file; never discard it
            return on_disk
        if final and not self.persisted:
            try:
                self.writer.finalize(metadata)
            except OSError:
                # e.g. the spool drive filled up while adding metadata: drop
                # the partial trailer and copy the records to the target.
                try:
                    self.writer._reopen_for_append()
                except OSError:
                    pass
                self._snapshot(path, metadata)
                return on_disk
            self.writer.close()
            try:
                raw_binary.move_file(self.path, path)
            except BaseException:
                # The spool is still in place: keep it writable for another try.
                self.writer.reopen(self.path)
                raise
            self.writer.reopen(path)
            self.path = path
            self.persisted = True
            return on_disk
        self._snapshot(path, metadata)
        return on_disk

    def _snapshot(self, path, metadata):
        with raw_binary.replacing(path) as partial:
            if path.suffix.lower() == ".csv":
                raw_binary.write_csv(self.path, partial, metadata=metadata)
            else:
                header, _ = raw_binary.copy_snapshot(self.path, partial)
                raw_binary.finalize_copy(partial, header, metadata)

    def _stop_thread(self):
        if self._thread.is_alive():
            self._queue.put(None)
            self._thread.join(10)

    def close(self):
        self._stop_thread()
        self.writer.close()

    def discard(self):
        self.close()
        # After a write error or a failed save, keep the spool until a later
        # save succeeds, so recorded rows can still be recovered from it.
        if not self.persisted and self._saved_after == self._failures:
            self.path.unlink(missing_ok=True)


def atomic_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=path.name, suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
        os.replace(temp_name, path)
    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)


def atomic_sweep(path, arrays):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=path.name, suffix=".npz", dir=path.parent)
    os.close(fd)
    try:
        np.savez_compressed(temp_name, **arrays)
        os.replace(temp_name, path)
    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)
