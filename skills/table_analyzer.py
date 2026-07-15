from __future__ import annotations

import csv
import statistics
from typing import Any

from skills import resolve_data_path
from skills._guards import check_file_size
from errors.skill_exceptions import (
    FileNotFoundError,
    FileFormatError,
    FileReadError,
    ParamTypeError,
    ParamValueError,
)


_SUPPORTED_EXTENSIONS = [".csv", ".tsv"]
_MAX_FILE_BYTES = 10 * 1024 * 1024  # 10MB


def table_analyzer(
    path: str,
    max_rows_preview: int = 5,
    describe: bool = True,
    *,
    data_root: str | None = None,
) -> dict[str, Any]:
    if not isinstance(max_rows_preview, int) or isinstance(max_rows_preview, bool):
        raise ParamTypeError("max_rows_preview", "int", type(max_rows_preview).__name__)
    if max_rows_preview < 0:
        raise ParamValueError("max_rows_preview", "must be a non-negative integer", max_rows_preview)
    source, root = resolve_data_path(path, data_root)
    if source.suffix.lower() not in {".csv", ".tsv"}:
        raise FileFormatError(str(source), _SUPPORTED_EXTENSIONS)
    if not source.is_file():
        raise FileNotFoundError(path)
    check_file_size(source, _MAX_FILE_BYTES, "table_analyzer")
    delimiter = "\t" if source.suffix.lower() == ".tsv" else ","
    try:
        with source.open("r", encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle, delimiter=delimiter)
            if not reader.fieldnames:
                raise FileReadError(path, "table must contain a header row")
            rows = list(reader)
            columns = list(reader.fieldnames)
    except UnicodeDecodeError as exc:
        raise FileReadError(path, "file is not valid UTF-8 text", exc) from exc
    except OSError as exc:
        raise FileReadError(path, "I/O error while reading", exc) from exc

    stats: dict[str, dict[str, float]] = {}
    if describe:
        for column in columns:
            raw_values = [row.get(column, "").strip() for row in rows]
            if not raw_values or any(value == "" for value in raw_values):
                continue
            try:
                values = [float(value) for value in raw_values]
            except ValueError:
                continue
            stats[column] = {
                "count": len(values),
                "min": min(values),
                "max": max(values),
                "mean": statistics.fmean(values),
            }
    return {
        "path": source.relative_to(root).as_posix(),
        "num_rows": len(rows),
        "num_columns": len(columns),
        "columns": columns,
        "preview": rows[:max_rows_preview],
        "describe": stats,
    }
