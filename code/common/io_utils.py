from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Iterable


def ensure_dir(path: str | Path) -> Path:
    directory = Path(path)
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def read_text(path: str | Path) -> str:
    return Path(path).read_text(encoding="utf-8")


def _atomic_write_text(path: str | Path, text: str) -> Path:
    target = Path(path)
    ensure_dir(target.parent)
    temporary = target.with_name(f".{target.name}.tmp")
    temporary.write_text(text, encoding="utf-8")
    os.replace(temporary, target)
    return target


def write_text(text: str, path: str | Path) -> Path:
    return _atomic_write_text(path, text)


def read_json(path: Path):
    import json
    with open(path, "r", encoding="utf-8") as f:
        raw_data = json.load(f)

    # 新增递归清洗函数
    def wipe_undefined(obj):
        # 识别Undefined实例，强制转为None
        if hasattr(obj, "__class__") and obj.__class__.__name__ == "Undefined":
            return None
        if isinstance(obj, dict):
            return {k: wipe_undefined(v) for k, v in obj.items()}
        if isinstance(obj, list):
            return [wipe_undefined(item) for item in obj]
        return obj

    return wipe_undefined(raw_data)


def write_json(obj, path):
    try:
        text = json.dumps(obj, ensure_ascii=False, indent=2) + "\n"
    except TypeError as e:
        print("write_json 序列化失败：", e)
        import pprint
        pprint.pprint(obj)
        raise

    return _atomic_write_text(path, text)

def read_yaml(path: str | Path) -> Any:
    try:
        import yaml
    except ImportError as exc:
        raise RuntimeError("PyYAML is required; install requirements.txt") from exc
    with Path(path).open("r", encoding="utf-8") as handle:
        return yaml.safe_load(handle)


def write_jsonl(records: Iterable[dict[str, Any]], path: str | Path) -> Path:
    text = "".join(json.dumps(record, ensure_ascii=False) + "\n" for record in records)
    return _atomic_write_text(path, text)


def append_jsonl(record: dict[str, Any], path: str | Path) -> Path:
    target = Path(path)
    ensure_dir(target.parent)

    with target.open("a", encoding="utf-8", newline="\n") as handle:
        try:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        except TypeError as e:
            print("append_jsonl 序列化失败：", e)
            import pprint
            pprint.pprint(record)
            raise

    return target
