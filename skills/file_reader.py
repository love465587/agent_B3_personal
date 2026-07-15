from __future__ import annotations

from skills import resolve_data_path
from skills._guards import check_file_size, run_with_timeout
from errors.skill_exceptions import (
    FileNotFoundError,
    FileFormatError,
    FileReadError,
    ParamTypeError,
    ParamValueError,
)


_SUPPORTED_EXTENSIONS = [".txt", ".md"]
_MAX_FILE_BYTES = 10 * 1024 * 1024  # 10MB
_READ_TIMEOUT_SECONDS = 10.0


def file_reader(path: str, max_chars: int = 2000, *, data_root: str | None = None) -> dict:
    if not isinstance(max_chars, int) or isinstance(max_chars, bool):
        raise ParamTypeError("max_chars", "int", type(max_chars).__name__)
    if max_chars <= 0:
        raise ParamValueError("max_chars", "must be a positive integer", max_chars)
    source, root = resolve_data_path(path, data_root)
    if source.suffix.lower() not in {".txt", ".md"}:
        raise FileFormatError(str(source), _SUPPORTED_EXTENSIONS)
    if not source.is_file():
        raise FileNotFoundError(path)
    check_file_size(source, _MAX_FILE_BYTES, "file_reader")
    try:
        original = run_with_timeout(
            source.read_text, kwargs={"encoding": "utf-8"},
            timeout_seconds=_READ_TIMEOUT_SECONDS, skill_name="file_reader",
        )
    except UnicodeDecodeError as exc:
        raise FileReadError(path, "file is not valid UTF-8 text", exc) from exc
    except OSError as exc:
        raise FileReadError(path, "I/O error while reading", exc) from exc
    content = original[:max_chars]
    return {
        "content": content,
        "num_chars": len(content),
        "source": source.relative_to(root).as_posix(),
        "truncated": len(original) > len(content),
    }
