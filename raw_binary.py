"""Compact append-only binary format for long raw recordings (``.rgraw``).

Layout::

    8 B   magic  b"RGRAW\\x00\\x01\\n"
    4 B   uint32 little-endian header capacity in bytes
    N B   UTF-8 JSON header, padded with spaces to the capacity
    ...   fixed-size little-endian records (numpy structured dtype)
    ...   optional trailer: UTF-8 JSON metadata, present once finalized

The header describes the stored columns, the text-code tables and, after
``finalize``, how many data bytes precede the metadata trailer.  Records are
only ever appended, so a recording interrupted by a crash or power loss keeps
every complete record: the reader ignores a partial last record and the
missing trailer (metadata is then empty and ``recovered`` is reported).

Frequency and time stay float64.  Columns declared ``f4`` are float32, which
keeps about seven significant digits.  Text columns hold uint16 codes into a
per-column table in the header, so repeated strings cost two bytes per row.
Metadata values are stored exactly as the CSV export writes them (``str``),
so code that reads metadata from either format sees the same strings.
"""
from __future__ import annotations

import contextlib
import json
import os
import shutil
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd

MAGIC = b"RGRAW\x00\x01\n"
EXTENSION = ".rgraw"
FORMAT_VERSION = 1
HEADER_CAPACITY = 64 * 1024
_PREFIX = len(MAGIC) + 4
_STORAGE = {"f8": "<f8", "f4": "<f4", "i8": "<i8", "i4": "<i4", "u2": "<u2",
            "text": "<u2"}
_TEXT_LIMIT = 65535
RAW_SAVE_FILTERS = "Raw binary (*.rgraw);;CSV Files (*.csv)"
RAW_OPEN_FILTER = "Raw data (*.rgraw *.csv);;Raw binary (*.rgraw);;CSV Files (*.csv)"


def is_raw_binary(path) -> bool:
    try:
        with open(path, "rb") as handle:
            return handle.read(len(MAGIC)) == MAGIC
    except OSError:
        return False


def with_raw_extension(path, selected_filter=""):
    """Add the extension implied by the chosen save filter when it is missing."""
    lower = str(path).lower()
    if lower.endswith((EXTENSION, ".csv")):
        return str(path)
    return str(path) + (".csv" if "csv" in (selected_filter or "").lower() else EXTENSION)


def csv_text(value) -> str:
    """Return the text ``csv.writer`` would write for one cell."""
    return "" if value is None else str(value)


class RawBinaryWriter:
    """Append rows to a ``.rgraw`` file.

    ``fields`` lists ``(name, kind)`` for the stored columns, in the order of
    the rows passed to :meth:`append_rows`.  ``derived`` lists columns that are
    rebuilt on reading instead of stored (see :func:`_derive`).  ``columns``
    is the column order a reader and the CSV export present.
    """

    def __init__(self, path, fields, *, columns=None, derived=(), metadata=None,
                 exclusive=False):
        self.path = Path(path)
        self.fields = [(str(name), str(kind)) for name, kind in fields]
        for _, kind in self.fields:
            if kind not in _STORAGE:
                raise ValueError(f"unknown column kind: {kind}")
        self.dtype = np.dtype([(name, _STORAGE[kind]) for name, kind in self.fields])
        self.derived = [dict(item) for item in derived]
        names = [name for name, _ in self.fields] + [item["name"] for item in self.derived]
        self.columns = list(columns) if columns is not None else names
        if sorted(self.columns) != sorted(names):
            raise ValueError("columns must list every stored and derived column once")
        self.text_tables = {name: [""] for name, kind in self.fields if kind == "text"}
        self._text_codes = {name: {"": 0} for name in self.text_tables}
        self.initial_metadata = {str(k): csv_text(v) for k, v in (metadata or {}).items()}
        self.conversion_failures = {}
        self.rows = 0
        self.finalized_bytes = None
        self.data_offset = _PREFIX + HEADER_CAPACITY
        self.handle = open(self.path, "x+b" if exclusive else "w+b")
        try:
            self.handle.write(MAGIC + HEADER_CAPACITY.to_bytes(4, "little"))
            self._write_header()
            self.handle.seek(self.data_offset)
            self.handle.flush()
        except BaseException:
            self.handle.close()
            raise

    # -- header -----------------------------------------------------------
    def _header(self):
        return dict(format="ResonanceGUI raw binary", version=FORMAT_VERSION,
                    fields=[dict(name=n, kind=k) for n, k in self.fields],
                    derived=self.derived, columns=self.columns,
                    record_bytes=self.dtype.itemsize, data_offset=self.data_offset,
                    text_tables=self.text_tables,
                    conversion_failures=self.conversion_failures,
                    initial_metadata=self.initial_metadata,
                    finalized_data_bytes=self.finalized_bytes)

    def _write_header(self):
        encoded = json.dumps(self._header(), ensure_ascii=False, allow_nan=False).encode("utf-8")
        if len(encoded) > HEADER_CAPACITY:
            raise OSError("binary header is full (too many distinct text values)")
        position = self.handle.tell()
        self.handle.seek(_PREFIX)
        self.handle.write(encoded + b" " * (HEADER_CAPACITY - len(encoded)))
        self.handle.seek(position)

    # -- appending --------------------------------------------------------
    def _reopen_for_append(self):
        if self.finalized_bytes is None:
            return
        self.handle.truncate(self.data_offset + self.finalized_bytes)
        self.finalized_bytes = None
        self.handle.seek(0, os.SEEK_END)
        self._write_header()
        self.handle.flush()

    def _text_codes_for(self, name, values):
        codes = self._text_codes[name]
        table = self.text_tables[name]
        out = np.empty(len(values), dtype="<u2")
        changed = False
        for index, value in enumerate(values):
            text = csv_text(value)
            code = codes.get(text)
            if code is None:
                if len(table) >= _TEXT_LIMIT:
                    raise OSError(f"too many distinct values in text column {name}")
                code = codes[text] = len(table)
                table.append(text)
                changed = True
            out[index] = code
        return out, changed

    def to_numeric(self, name, values, dtype):
        try:
            return np.asarray(values, dtype=np.float64).astype(dtype)
        except (TypeError, ValueError):
            out = np.empty(len(values), dtype=np.float64)
            failures = 0
            for index, value in enumerate(values):
                if value is None or value == "":
                    out[index] = np.nan
                    continue
                try:
                    out[index] = float(value)
                except (TypeError, ValueError):
                    out[index] = np.nan
                    failures += 1
            if failures:
                self.conversion_failures[name] = self.conversion_failures.get(name, 0) + failures
            return out.astype(dtype)

    def append_rows(self, rows):
        """Append Python rows whose cells follow ``fields`` order."""
        if not rows:
            return
        columns = list(zip(*rows))
        if len(columns) != len(self.fields):
            raise ValueError(f"expected {len(self.fields)} values per row, got {len(columns)}")
        records = np.empty(len(rows), dtype=self.dtype)
        header_changed = False
        for (name, kind), values in zip(self.fields, columns):
            if kind == "text":
                records[name], changed = self._text_codes_for(name, values)
                header_changed |= changed
            else:
                records[name] = self.to_numeric(name, values, _STORAGE[kind])
        self._write_records(records, header_changed or bool(self.conversion_failures))

    def append_arrays(self, arrays, count):
        """Append column arrays (text columns may hold strings or codes)."""
        if count <= 0:
            return
        records = np.empty(count, dtype=self.dtype)
        header_changed = False
        for name, kind in self.fields:
            values = arrays[name]
            if kind == "text":
                if np.isscalar(values) or isinstance(values, str):
                    values = [values] * count
                records[name], changed = self._text_codes_for(name, values)
                header_changed |= changed
            else:
                records[name] = values
        self._write_records(records, header_changed)

    def _write_records(self, records, header_changed):
        self._reopen_for_append()
        if header_changed:
            self._write_header()
        self.handle.write(records.tobytes())
        self.handle.flush()
        self.rows += len(records)

    # -- finishing --------------------------------------------------------
    def finalize(self, metadata):
        """Write metadata after the records; appending later is still allowed.

        The record boundary reaches the header (and disk) before any trailer
        byte, so an interruption can never make metadata look like records.
        Re-finalizing a saved file restores its previous metadata if the new
        metadata cannot be written (e.g. disk full).
        """
        trailer = json.dumps({str(k): csv_text(v) for k, v in metadata.items()},
                             ensure_ascii=False).encode("utf-8")
        previous = None
        if self.finalized_bytes is not None:
            # Already saved: same records, only the metadata changes.  Every
            # step that could lose the old metadata is inside the try below.
            data_bytes = self.finalized_bytes
            self.handle.seek(self.data_offset + data_bytes)
            previous = self.handle.read()
        else:
            self.handle.seek(0, os.SEEK_END)
            data_bytes = self.handle.tell() - self.data_offset
        try:
            self._write_trailer(data_bytes, trailer)
        except BaseException:
            if previous is not None:
                try:
                    self._write_trailer(data_bytes, previous)
                except BaseException:
                    pass
            raise

    def _write_trailer(self, data_bytes, trailer):
        self.handle.truncate(self.data_offset + data_bytes)
        self.finalized_bytes = data_bytes
        self._write_header()
        self.handle.flush()
        os.fsync(self.handle.fileno())
        self.handle.seek(self.data_offset + data_bytes)
        self.handle.write(trailer)
        self.handle.flush()
        os.fsync(self.handle.fileno())

    def close(self):
        if not self.handle.closed:
            self.handle.close()

    def reopen(self, path):
        """Continue writing the same recording after it was moved to ``path``."""
        self.close()
        self.path = Path(path)
        self.handle = open(self.path, "r+b")
        self.handle.seek(0, os.SEEK_END)


# -- reading ----------------------------------------------------------------
def read_header(path):
    """Return ``(header, metadata, record_count)``."""
    path = Path(path)
    with path.open("rb") as handle:
        if handle.read(len(MAGIC)) != MAGIC:
            raise ValueError(f"not a ResonanceGUI raw binary file: {path}")
        capacity = int.from_bytes(handle.read(4), "little")
        header = json.loads(handle.read(capacity).decode("utf-8"))
        if header.get("version") != FORMAT_VERSION:
            raise ValueError(f"unsupported raw binary version: {header.get('version')}")
        size = os.fstat(handle.fileno()).st_size
        offset = int(header["data_offset"])
        record = int(header["record_bytes"])
        finalized = header.get("finalized_data_bytes")
        metadata = dict(header.get("initial_metadata") or {})
        if finalized is not None and offset + int(finalized) <= size:
            data_bytes = int(finalized)
            handle.seek(offset + data_bytes)
            header["recovered"] = False
            try:
                trailer = handle.read()
                if not trailer:  # stopped right after the boundary was written
                    raise ValueError("empty metadata trailer")
                metadata.update(json.loads(trailer.decode("utf-8")))
            except (UnicodeDecodeError, ValueError):
                # Interrupted while writing metadata: the records are intact.
                header["recovered"] = True
                metadata["Metadata_trailer_incomplete"] = "True"
        else:
            data_bytes = max(0, size - offset)
            header["recovered"] = True
            metadata.setdefault("Recovered_unfinalized_recording", "True")
    return header, metadata, data_bytes // record


def _dtype(header):
    return np.dtype([(field["name"], _STORAGE[field["kind"]]) for field in header["fields"]])


def _records(path, header, count, start=0, stop=None):
    """Read records ``start:stop`` (plain read, so no file stays mapped)."""
    dtype = _dtype(header)
    stop = count if stop is None else min(stop, count)
    if stop <= start:
        return np.zeros(0, dtype=dtype)
    with open(path, "rb") as handle:
        handle.seek(int(header["data_offset"]) + start * dtype.itemsize)
        return np.fromfile(handle, dtype=dtype, count=stop - start)


def _text_values(table, codes, text):
    table = list(table)
    if text == "category":
        categories = [value for value in table if value != ""]
        index_of = {value: index for index, value in enumerate(categories)}
        lookup = np.asarray([index_of.get(value, -1) for value in table], dtype=np.int64)
        return pd.Categorical.from_codes(lookup[np.asarray(codes, dtype=np.int64)],
                                         categories=pd.Index(categories, dtype=object))
    objects = np.asarray([np.nan if value == "" else value for value in table], dtype=object)
    return objects[np.asarray(codes, dtype=np.int64)]


def _derive(item, data, metadata, start):
    kind = item["kind"]
    n = len(next(iter(data.values()))) if data else 0
    if kind == "row_index":
        return np.arange(start, start + n, dtype=np.int64)
    if kind == "metadata":
        try:
            value = float(metadata.get(item["key"], "nan"))
        except ValueError:
            value = np.nan
        return np.full(n, value)
    if kind == "hypot":
        a, b = (np.asarray(data[name], dtype=np.float64) for name in item["args"])
        return np.hypot(a, b)
    if kind == "phase_deg":
        a, b = (np.asarray(data[name], dtype=np.float64) for name in item["args"])
        phase = np.degrees(np.arctan2(b, a))
        phase[np.hypot(a, b) == 0] = np.nan
        return phase
    raise ValueError(f"unknown derived column kind: {kind}")


def iter_frames(path, *, chunk_rows=500_000, usecols=None, text="object", upcast=True):
    """Yield ``(metadata, DataFrame)`` chunks; columns follow the CSV order."""
    path = Path(path)
    header, metadata, count = read_header(path)
    columns = header["columns"]
    wanted = [name for name in columns if usecols is None or name in usecols]
    stored = {field["name"]: field["kind"] for field in header["fields"]}
    derived = {item["name"]: item for item in header.get("derived", [])}
    tables = header.get("text_tables", {})
    for start in range(0, max(count, 1), chunk_rows):
        records = _records(path, header, count, start, start + chunk_rows)
        raw = {name: records[name] for name in stored}
        out = {}
        for name in wanted:
            if name in stored:
                if stored[name] == "text":
                    out[name] = _text_values(tables.get(name, [""]), raw[name], text)
                elif stored[name] == "f4" and upcast:
                    # Float32 on disk, float64 in memory like the CSV readers.
                    out[name] = raw[name].astype(np.float64)
                else:
                    out[name] = np.ascontiguousarray(raw[name])
            else:
                out[name] = _derive(derived[name], raw, metadata, start)
        yield metadata, pd.DataFrame(out, columns=wanted)
        if count == 0:
            break


def read_frame(path, *, usecols=None, text="object"):
    """Return ``(metadata, columns, DataFrame)`` for a whole recording."""
    header, metadata, count = read_header(path)
    frames = [frame for _, frame in iter_frames(path, chunk_rows=max(count, 1),
                                                usecols=usecols, text=text)]
    frame = frames[0] if frames else pd.DataFrame(columns=header["columns"])
    return metadata, list(header["columns"]), frame


def write_csv(source, target, *, metadata=None, chunk_rows=200_000):
    """Write the legacy CSV layout: ``# Metadata`` rows, header, data rows."""
    import csv
    header, stored_metadata, _ = read_header(source)
    metadata = stored_metadata if metadata is None else metadata
    target = Path(target)
    with target.open("w", newline="", encoding="utf-8-sig") as output:
        writer = csv.writer(output)
        for key, value in metadata.items():
            writer.writerow(["# Metadata", key, value])
        writer.writerow(header["columns"])
        for _, frame in iter_frames(source, chunk_rows=chunk_rows, upcast=False):
            for name, kind in ((f["name"], f["kind"]) for f in header["fields"]):
                if kind in ("i4", "i8", "u2"):
                    frame[name] = frame[name].astype(np.int64)
            frame.to_csv(output, header=False, index=False, lineterminator="\r\n")
    return target


def copy_snapshot(source, target):
    """Copy header and complete records of ``source`` (no trailer) to ``target``."""
    header, _, count = read_header(source)
    length = int(header["data_offset"]) + count * int(header["record_bytes"])
    with open(source, "rb") as src, open(target, "wb") as dst:
        remaining = length
        while remaining:
            block = src.read(min(remaining, 8 * 1024 * 1024))
            if not block:
                break
            dst.write(block)
            remaining -= len(block)
    return header, count


def finalize_copy(target, header, metadata):
    """Mark a snapshot made by :func:`copy_snapshot` finalized with ``metadata``."""
    with open(target, "r+b") as handle:
        handle.seek(0, os.SEEK_END)
        data_bytes = handle.tell() - int(header["data_offset"])
        header = dict(header, finalized_data_bytes=data_bytes)
        header.pop("recovered", None)
        encoded = json.dumps(header, ensure_ascii=False, allow_nan=False).encode("utf-8")
        capacity = int(header["data_offset"]) - _PREFIX
        if len(encoded) > capacity:
            raise OSError("binary header is full")
        # Boundary first, then metadata (same order as RawBinaryWriter.finalize).
        handle.seek(_PREFIX)
        handle.write(encoded + b" " * (capacity - len(encoded)))
        handle.flush()
        os.fsync(handle.fileno())
        handle.seek(int(header["data_offset"]) + data_bytes)
        handle.write(json.dumps({str(k): csv_text(v) for k, v in metadata.items()},
                                ensure_ascii=False).encode("utf-8"))
        handle.flush()
        os.fsync(handle.fileno())


def move_file(source, target):
    """Rename when possible (same drive, instant); otherwise copy then delete."""
    source, target = Path(source), Path(target)
    if source.resolve() == target.resolve():
        return target
    try:
        os.replace(source, target)
    except OSError:
        # Other drive: copy beside the target, then swap it in, so a failed
        # copy (e.g. disk full) leaves any existing target untouched.
        with replacing(target) as partial:
            shutil.copyfile(source, partial)
        source.unlink()
    return target


@contextlib.contextmanager
def replacing(target):
    """Yield a side path in the target's folder; it replaces ``target`` on success."""
    target = Path(target)
    # A unique name: never touches another file or a concurrent conversion.
    fd, name = tempfile.mkstemp(prefix=target.name + ".", suffix=".partial", dir=target.parent)
    os.close(fd)
    partial = Path(name)
    try:
        yield partial
        os.replace(partial, target)
    except BaseException:
        partial.unlink(missing_ok=True)
        raise

