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
        self.rows = 0
        self.first_t = None
        self.last_t = None
        self.persisted = False
        self.saved_after_error = False
        self._error = None
        self._queue = queue.Queue()
        self._thread = threading.Thread(target=self._run, name="PlotterSpoolWriter", daemon=True)
        self._thread.start()

    def _run(self):
        while True:
            rows = self._queue.get()
            try:
                if rows is None:
                    return
                if self._error is None:
                    self.writer.append_rows(rows)
            except BaseException as exc:  # reported on the next append/export
                self._error = exc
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
        self.rows += len(rows)
        if self.first_t is None:
            self.first_t = float(rows[0][1])
        self.last_t = float(rows[-1][1])

    def sync(self):
        """Wait until every appended row is on disk."""
        if self._thread.is_alive():
            self._queue.join()
        self._raise_error()

    def export(self, path, metadata, final=False):
        """Save every row with ``metadata``.

        ``.csv`` targets get the legacy CSV layout.  Other targets get the
        binary file: renamed into place when ``final`` (recording stopped),
        otherwise copied as a snapshot while recording continues.
        """
        path = Path(path)
        if self._thread.is_alive():
            self._queue.join()
        if self._error is not None:
            return self._export_after_error(path, metadata)
        if path.suffix.lower() == ".csv":
            with raw_binary.replacing(path) as partial:
                raw_binary.write_csv(self.path, partial, metadata=metadata)
            return path
        if path.exists() and path.resolve() == self.path.resolve():
            if not (final or self.persisted):
                raise OSError("기록 중인 임시 파일 자체에는 저장할 수 없습니다. 다른 이름을 고르세요.")
            self.writer.finalize(metadata)
            self.persisted = True  # the user chose this file; never discard it
            return path
        if final and not self.persisted:
            self.writer.finalize(metadata)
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
            return path
        self._snapshot(path, metadata)
        return path

    def _snapshot(self, path, metadata):
        with raw_binary.replacing(path) as partial:
            if path.suffix.lower() == ".csv":
                raw_binary.write_csv(self.path, partial, metadata=metadata)
            else:
                header, _ = raw_binary.copy_snapshot(self.path, partial)
                raw_binary.finalize_copy(partial, header, metadata)

    def _export_after_error(self, path, metadata):
        """Save the complete rows already on disk after a write failure.

        The spool is left untouched (no rename) and is kept on discard until
        one such save succeeds, so the data can still be recovered from it.
        """
        if path.exists() and path.resolve() == self.path.resolve():
            raise OSError("기록 오류가 난 임시 파일 자체에는 저장할 수 없습니다. 다른 위치를 고르세요.")
        _, _, on_disk = raw_binary.read_header(self.path)
        metadata = dict(metadata)
        metadata["Recording_write_error"] = str(self._error)
        metadata["Rows_saved_before_write_error"] = on_disk
        self._snapshot(path, metadata)
        self.saved_after_error = True
        return path

    def _stop_thread(self):
        if self._thread.is_alive():
            self._queue.put(None)
            self._thread.join(10)

    def close(self):
        self._stop_thread()
        self.writer.close()

    @property
    def write_error(self):
        return self._error

    def discard(self):
        self.close()
        # After a write failure keep the spool until its rows were saved.
        if not self.persisted and (self._error is None or self.saved_after_error):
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
