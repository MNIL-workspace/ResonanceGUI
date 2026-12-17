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
import os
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


def _schema(columns, first_chunk):
    if columns == RAW_COLUMNS:
        return RAW_FIELDS, (), None
    if columns == FIXED_COLUMNS:
        return FIXED_FIELDS, FIXED_DERIVED, FIXED_COLUMNS
    fields = []
    for name in columns:
        values = first_chunk[name]
        numeric = pd.to_numeric(values.replace("", np.nan), errors="coerce")
        text_like = numeric.isna() & values.ne("")
        fields.append((name, "text" if text_like.any() else "f8"))
    return fields, (), None


def csv_to_binary(source, target, *, chunk_rows=200_000):
    metadata, columns, skip = _csv_layout(source)
    reader = pd.read_csv(source, skiprows=skip, header=None, names=columns, dtype=str,
                         keep_default_na=False, chunksize=chunk_rows, encoding="utf-8-sig")
    writer = None
    rows = 0
    try:
        for chunk in reader:
            if writer is None:
                fields, derived, order = _schema(columns, chunk)
                writer = raw_binary.RawBinaryWriter(target, fields, derived=derived,
                                                    columns=order, exclusive=True)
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
                                                exclusive=True)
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
        # Convert into a side file; the target is replaced only after success.
        partial = target.with_name(target.name + ".partial")
        try:
            partial.unlink(missing_ok=True)
            if args.to_binary:
                if raw_binary.is_raw_binary(source):
                    raise ValueError("already a .rgraw file")
                _, rows, bad = csv_to_binary(source, partial)
                note = f", non-numeric cells stored as NaN: {bad}" if bad else ""
                ratio = partial.stat().st_size / max(source.stat().st_size, 1)
                message = f"{source} -> {target} ({rows:,} rows, {ratio:.0%} of CSV size{note})"
            else:
                if not raw_binary.is_raw_binary(source):
                    raise ValueError("not a .rgraw file")
                header, _, rows = raw_binary.read_header(source)
                raw_binary.write_csv(source, partial)
                note = " (recovered: recording was not saved normally)" if header["recovered"] else ""
                message = f"{source} -> {target} ({rows:,} rows){note}"
            os.replace(partial, target)
            print(message)
        except Exception as exc:
            partial.unlink(missing_ok=True)
            failures += 1
            print(f"FAILED {source}: {exc}", file=sys.stderr)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
