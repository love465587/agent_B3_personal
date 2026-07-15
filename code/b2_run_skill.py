from __future__ import annotations

import argparse
import importlib
import inspect
import sys
from pathlib import Path
from time import perf_counter

from common.io_utils import append_jsonl, read_json, write_json
from common.logging_utils import now_iso
from common.path_utils import DEFAULT_DATA_ROOT, bootstrap_project_root, resolve_cli_path
from common.schemas import make_skill_result

import json
old_load = json.load
def new_load(fp, **kwargs):
    data = old_load(fp,** kwargs)
    def wipe_undef(o):
        if hasattr(o,"__class__") and o.__class__.__name__=="Undefined":
            return None
        if isinstance(o,dict):
            return {k:wipe_undef(v) for k,v in o.items()}
        if isinstance(o,list):
            return [wipe_undef(i) for i in o]
        return o
    return wipe_undef(data)
json.load = new_load


bootstrap_project_root()

# errors 包位于 agent/ 根目录下，必须在 bootstrap_project_root() 之后导入
from errors.skill_exceptions import SkillError
from errors.error_codes import ErrorCode


SKILL_MODULES = {
    "calculator": "skills.calculator",
    "file_reader": "skills.file_reader",
    "local_file_search": "skills.local_file_search",
    "table_analyzer": "skills.table_analyzer",
    "format_converter": "skills.format_converter",
    # 进阶要求2：代码执行沙箱
    "code_executor": "skills.code_executor",
    # 进阶要求3：复合 Skill
    "file_reader_and_converter": "skills.composite_skills",
    "search_and_summarize": "skills.composite_skills",
}


def run_skill(skill_name: str, input_data: dict, data_root: str | None = None, output_dir: str | None = None) -> dict:
    if skill_name not in SKILL_MODULES:
        raise ValueError(f"unknown skill: {skill_name}")
    if not isinstance(input_data, dict):
        raise ValueError("skill input must be a JSON object")
    module = importlib.import_module(SKILL_MODULES[skill_name])
    function = getattr(module, skill_name)
    kwargs = dict(input_data)
    signature = inspect.signature(function)
    if "data_root" in signature.parameters:
        kwargs["data_root"] = data_root or str(DEFAULT_DATA_ROOT)
    if "output_dir" in signature.parameters:
        kwargs["output_dir"] = output_dir
    start = perf_counter()
    try:
        output = function(**kwargs)
        print("table工具返回值类型：", type(output), "内容：", output)

        status = "success"
        error = None
    except SkillError as exc:  # 结构化业务异常：携带 error_code / details
        output = None
        status = "error"
        error = exc.to_dict()
    except Exception as exc:  # 未预期的异常：用 SYSTEM_INTERNAL_ERROR 兜底
        output = None
        status = "error"
        error = {
            "error_code": ErrorCode.SYSTEM_INTERNAL_ERROR,
            "message": str(exc),
            "details": {},
            "cause": {"type": type(exc).__name__, "message": str(exc)},
        }
    latency_ms = round((perf_counter() - start) * 1000, 3)
    return make_skill_result(skill_name, status, input_data, output, error, latency_ms)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run one local Agent skill.")
    parser.add_argument("--skill", required=True, choices=sorted(SKILL_MODULES))
    parser.add_argument("--input", required=True)
    parser.add_argument("--outdir", required=True)
    parser.add_argument("--data_root", default=None)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        input_path = resolve_cli_path(args.input)
        outdir = resolve_cli_path(args.outdir)
        input_data = read_json(input_path)
        data_root = str(resolve_cli_path(args.data_root)) if args.data_root else None
        outdir.mkdir(parents=True, exist_ok=True)
        result = run_skill(args.skill, input_data, data_root, str(outdir))
        result_path = outdir / f"{args.skill}_result.json"
        write_json(result, result_path)
        append_jsonl(
            {
                "timestamp": now_iso(),
                "skill_name": args.skill,
                "status": result["status"],
                "result_path": str(result_path),
                "latency_ms": result["latency_ms"],
            },
            outdir / "skill_run_log.jsonl",
        )
        print(result_path)
        return 0
    except Exception as exc:
        print(f"fatal: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
