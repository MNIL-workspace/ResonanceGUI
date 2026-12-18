"""Convert raw recordings between ``.rgraw`` binary and CSV.

Usage (PowerShell)::

    .\\.venv\\Scripts\\python.exe raw_convert.py raw_20261217.rgraw          # -> raw_20261217.csv
    .\\.venv\\Scripts\\python.exe raw_convert.py "D:\\Data\\2026-12-17"        # every .rgraw in the folder
    .\\.venv\\Scripts\\python.exe raw_convert.py --to-binary old_raw.csv     # -> old_raw.rgraw

The CSV written from a binary file has the same layout as the GUI's former
CSV export (``# Metadata`` rows, header, rows).  ``--to-binary`` shrinks an
existing CSV archive; time and frequency are kept exactly (float64), other
measured columns are stored as float32 (about 7 significant digits).
Existing output files are never overwritten unless ``--overwrite`` is given.
A recording left behind by a crash (``resonance_plotter_unsaved_*.rgraw``)
converts the same way; every complete row is kept.
"""
from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

import numpy as np
import pandas as pd

import raw_binary
from fpga_fixed_drive import FIXED_COLUMNS, FIXED_DERIVED, FIXED_FIELDS
from session_storage import RAW_COLUMNS, RAW_FIELDS


def _csv_layout(path):
    """Return ``(metadata, columns, physical_lines_before_data)``."""
    metadata, lines = {}, 0

    def counted(handle):
        nonlocal lines
        for line in handle:
            lines += 1
            yield line

    limit = csv.field_size_limit()
    csv.field_size_limit(min(Path(path).stat().st_size + 1, 2**31 - 1))
    try:
        with open(path, encoding="utf-8-sig", newline="") as handle:
            for row in csv.reader(counted(handle)):
                if not row:
                    continue
                if row[0].strip() == "# Metadata" and len(row) >= 3:
                    metadata[row[1]] = ",".join(row[2:])
                    continue
                if row[0].lstrip().startswith("#"):
                    continue
                return metadata, [name.strip() for name in row], lines
    finally:
        csv.field_size_limit(limit)
    raise ValueError(f"CSV header not found: {path}")


def _chunks(source, columns, skip, chunk_rows):
    return pd.read_csv(source, skiprows=skip, header=None, names=columns, dtype=str,
                       keep_default_na=False, chunksize=chunk_rows, encoding="utf-8-sig")


def _schema(source, columns, skip, chunk_rows):
    if columns == RAW_COLUMNS:
        return RAW_FIELDS, (), None
    if columns == FIXED_COLUMNS:
        return FIXED_FIELDS, FIXED_DERIVED, FIXED_COLUMNS
    # Unknown layout: a column is numeric only if every row of the file is.
    text = set()
    with _chunks(source, columns, skip, chunk_rows) as reader:
        for chunk in reader:
            for name in columns:
                if name in text:
                    continue
                values = chunk[name]
                numeric = pd.to_numeric(values.replace("", np.nan), errors="coerce")
                if (numeric.isna() & values.ne("")).any():
                    text.add(name)
    return [(name, "text" if name in text else "f8") for name in columns], (), None


def csv_to_binary(source, target, *, chunk_rows=200_000, exclusive=True):
    metadata, columns, skip = _csv_layout(source)
    fields, derived, order = _schema(source, columns, skip, chunk_rows)
    reader = _chunks(source, columns, skip, chunk_rows)
    writer = None
    rows = 0
    try:
        for chunk in reader:
            if writer is None:
                writer = raw_binary.RawBinaryWriter(target, fields, derived=derived,
                                                    columns=order, exclusive=exclusive)
            arrays = {}
            for name, kind in writer.fields:
                values = chunk[name]
                if kind == "text":
                    arrays[name] = values.tolist()
                else:
                    # Python float parsing is exact; pandas' fast parser is not.
                    arrays[name] = writer.to_numeric(name, values.tolist(), np.float64)
            writer.append_arrays(arrays, len(chunk))
            rows += len(chunk)
        if writer is None:
            writer = raw_binary.RawBinaryWriter(target, [(name, "f8") for name in columns],
                                                exclusive=exclusive)
        writer.finalize(metadata)
    finally:
        reader.close()
        if writer is not None:
            writer.close()
    _, _, stored = raw_binary.read_header(target)
    if stored != rows:
        raise RuntimeError(f"row count mismatch after conversion: {stored} != {rows}")
    return target, rows, dict(writer.conversion_failures)


def _targets(paths, suffix):
    for item in map(Path, paths):
        if item.is_dir():
            yield from sorted(item.glob(f"*{suffix}"))
        else:
            yield item


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("paths", nargs="+", help="files or folders")
    parser.add_argument("--to-binary", action="store_true", help="CSV -> .rgraw")
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--lossy", action="store_true",
                        help="accept non-numeric cells in numeric columns as NaN")
    args = parser.parse_args(argv)
    suffix = ".csv" if args.to_binary else raw_binary.EXTENSION
    failures = 0
    for source in _targets(args.paths, suffix):
        target = source.with_suffix(raw_binary.EXTENSION if args.to_binary else ".csv")
        if target.resolve() == source.resolve():
            failures += 1
            print(f"FAILED {source}: input and output are the same file "
                  f"(use --to-binary for CSV input)", file=sys.stderr)
            continue
        if target.exists() and not args.overwrite:
            print(f"skip (exists): {target}")
            continue
        try:
            if args.to_binary and raw_binary.is_raw_binary(source):
                raise ValueError("already a .rgraw file")
            if not args.to_binary and not raw_binary.is_raw_binary(source):
                raise ValueError("not a .rgraw file")
            # Convert into a unique side file; the target is replaced only after success.
            with raw_binary.replacing(target) as partial:
                if args.to_binary:
                    _, rows, bad = csv_to_binary(source, partial, exclusive=False)
                    if bad and not args.lossy:
                        raise ValueError(f"non-numeric cells in numeric columns {bad}; nothing "
                                         f"written (use --lossy to store them as NaN)")
                    note = f", non-numeric cells stored as NaN: {bad}" if bad else ""
                    ratio = partial.stat().st_size / max(source.stat().st_size, 1)
                    message = f"{source} -> {target} ({rows:,} rows, {ratio:.0%} of CSV size{note})"
                else:
                    header, _, rows = raw_binary.read_header(source)
                    raw_binary.write_csv(source, partial)
                    note = " (recovered: recording was not saved normally)" if header["recovered"] else ""
                    message = f"{source} -> {target} ({rows:,} rows){note}"
            print(message)
        except Exception as exc:
            failures += 1
            print(f"FAILED {source}: {exc}", file=sys.stderr)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
