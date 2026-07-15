from __future__ import annotations

from pathlib import Path

from errors.skill_exceptions import PathTraversalError


DEFAULT_DATA_ROOT = Path(__file__).resolve().parents[1] / "data"

"""解析用户传入的相对路径并做安全越界检查。"""
def resolve_data_path(path: str, data_root: str | None = None) -> tuple[Path, Path]:
    root = Path(data_root).resolve() if data_root else DEFAULT_DATA_ROOT.resolve()
    candidate = Path(path).expanduser()
    if not candidate.is_absolute():
        candidate = root / candidate
    candidate = candidate.resolve()
    try:
        candidate.relative_to(root)
    except ValueError as exc:
        raise PathTraversalError(path) from exc
    return candidate, root
