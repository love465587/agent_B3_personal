from __future__ import annotations
import argparse
import importlib
import inspect
import json
import sys
import hashlib
from dataclasses import dataclass, field
from pathlib import Path
from time import perf_counter
from typing import Any, Optional
from collections import defaultdict
from common.io_utils import append_jsonl, read_json, read_yaml, write_json
from common.logging_utils import now_iso
from common.path_utils import bootstrap_project_root, resolve_cli_path, resolve_from_file
from common.schemas import make_skill_result, make_tool_message, normalize_tool_call
bootstrap_project_root()
# errors 包位于 agent/ 根目录下，必须在 bootstrap_project_root() 之后导入
from errors.skill_exceptions import SkillError
from errors.error_codes import ErrorCode

JSON_TYPES = {
    "string": str,
    "integer": int,
    "number": (int, float),
    "boolean": bool,
    "object": dict,
    "array": list,
}

TOOL_CACHE: dict[str, dict] = {}
CACHE_FILE_NAME = "tool_call_cache.jsonl"

def _get_cache_key(tool_name: str, args: dict) -> str:
    sorted_args = json.dumps(args, sort_keys=True, ensure_ascii=False)
    raw_key = f"{tool_name}||{sorted_args}"
    return hashlib.md5(raw_key.encode("utf-8")).hexdigest()

def _load_cache(out_dir: Optional[Path]) -> None:
    if not out_dir:
        return
    cache_path = out_dir / CACHE_FILE_NAME
    if not cache_path.exists():
        return
    with open(cache_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            item = json.loads(line)
            TOOL_CACHE[item["cache_key"]] = item["tool_message"]

def _save_cache(out_dir: Path, cache_key: str, tool_msg: dict) -> None:
    TOOL_CACHE[cache_key] = tool_msg
    cache_path = out_dir / CACHE_FILE_NAME
    append_jsonl(
        {"timestamp": now_iso(), "cache_key": cache_key, "tool_message": tool_msg},
        cache_path
    )

@dataclass
class SingleToolStat:
    total: int = 0
    success: int = 0
    failed: int = 0
    total_latency_ms: float = 0.0

    @property
    def fail_rate(self) -> float:
        if self.total == 0:
            return 0.0
        return round(self.failed / self.total * 100, 2)
    
    @property
    def avg_latency_ms(self) -> float:
        if self.total == 0:
            return 0.0
        return round(self.total_latency_ms / self.total, 3)

@dataclass
class ToolCallStats:
    global_total: int = 0
    global_success: int = 0
    global_failed: int = 0
    tool_detail: dict[str, SingleToolStat] = field(default_factory=lambda: defaultdict(SingleToolStat))

    def add_record(self, tool_name: str, status: str, latency_ms: float):
        self.global_total += 1
        stat = self.tool_detail[tool_name]
        stat.total += 1
        stat.total_latency_ms += latency_ms
        if status == "success":
            self.global_success += 1
        else:
            self.global_failed += 1
    
    def export_report(self) -> dict:
        detail = {}
        for name, s in self.tool_detail.items():
            detail[name] = {
                "total_calls": s.total,
                "success": s.success,
                "failed": s.failed,
                "fail_rate_pct": s.fail_rate,
                "avg_latency_ms": s.avg_latency_ms
            }
        return {
            "timestamp": now_iso(),
            "global_total_calls": self.global_total,
            "global_success": self.global_success,
            "global_failed": self.global_failed,
            "global_fail_rate_pct": round(self.global_failed / max(self.global_total,1)*100,2),
            "tool_detail": detail
        }

GLOBAL_TOOL_STATS = ToolCallStats()

MAX_RETRY_TIMES = 2
RETRY_EXCEPTIONS = (Exception,)

def _load_tools_config(tools_config: str | Path) -> tuple[Path, dict]:
    config_path = Path(tools_config).resolve()
    config = read_yaml(config_path)
    if not isinstance(config, dict):
        raise ValueError("tools.yaml must contain an object")
    if not isinstance(config.get("tools"), dict) or not isinstance(config.get("toolsets"), dict):
        raise ValueError("tools.yaml must define tools and toolsets")
    return config_path, config

def _resolve_toolset(config: dict, toolset: str | None) -> tuple[str, list[str]]:
    selected = toolset or config.get("default_toolset")
    if not isinstance(selected, str) or selected not in config["toolsets"]:
        raise ValueError(f"toolset does not exist: {selected}")
    names = config["toolsets"][selected]
    if not isinstance(names, list) or not all(isinstance(name, str) for name in names):
        raise ValueError(f"toolset {selected} must be a list of tool names")
    return selected, names

def _parameter_schema(tool: dict) -> dict:
    raw_parameters = tool.get("parameters", {})
    if not isinstance(raw_parameters, dict):
        raise ValueError("tool parameters must be an object")
    properties = {}
    for name, definition in raw_parameters.items():
        if not isinstance(definition, dict) or definition.get("type") not in JSON_TYPES:
            raise ValueError(f"invalid parameter schema for {name}")
        properties[name] = dict(definition)
    required = tool.get("required", [])
    if not isinstance(required, list) or not all(name in properties for name in required):
        raise ValueError("required parameters must reference declared properties")
    return {
        "type": "object",
        "properties": properties,
        "required": required,
        "additionalProperties": False,
    }

def _parse_skill_function_to_schema(skill_module_path: str, func_name: str) -> dict:
    module = importlib.import_module(skill_module_path)
    func = getattr(module, func_name)
    sig = inspect.signature(func)
    doc = inspect.getdoc(func) or f"{func_name} skill tool"
    params = {}
    required = []
    returns = {}

    for param in sig.parameters.values():
        anno = param.annotation
        param_type = "string"
        if anno is int:
            param_type = "integer"
        elif anno is float:
            param_type = "number"
        elif anno is bool:
            param_type = "boolean"
        elif anno is list:
            param_type = "array"
        elif anno is dict:
            param_type = "object"
        
        desc = f"Parameter {param.name}"
        if doc and f"{param.name}:" in doc:
            lines = doc.splitlines()
            for line in lines:
                if line.strip().startswith(f"{param.name}:"):
                    desc = line.strip().split(":",1)[1].strip()
                    break
        
        params[param.name] = {
            "type": param_type,
            "description": desc
        }
        if param.default is param.empty:
            required.append(param.name)
    
    ret_anno = sig.return_annotation
    ret_type = "string"
    if ret_anno is int:
        ret_type = "integer"
    elif ret_anno is float:
        ret_type = "number"
    elif ret_anno is bool:
        ret_type = "boolean"
    elif ret_anno is list:
        ret_type = "array"
    elif ret_anno is dict:
        ret_type = "object"
    returns["result"] = {"type": ret_type, "description": "Function execution result"}

    return {
        "module": skill_module_path,
        "function": func_name,
        "description": doc.strip(),
        "parameters": params,
        "required": required,
        "returns": returns
    }

def get_tools_schema(
    tools_config: str,
    toolset: str,
    outdir: str | None = None,
    auto_parse_skill: bool = True
) -> list[dict]:
    _, config = _load_tools_config(tools_config)
    selected, tool_names = _resolve_toolset(config, toolset)
    schema = []
    for name in tool_names:
        tool = config["tools"].get(name, None)
        if auto_parse_skill and tool is None:
            from b2_run_skill import SKILL_MODULES
            if name not in SKILL_MODULES:
                raise ValueError(f"auto parse skill failed: unknown skill {name}")
            tool = _parse_skill_function_to_schema(SKILL_MODULES[name], name)
        if not isinstance(tool, dict):
            raise ValueError(f"toolset references missing tool: {name}")
        for field in ("module", "function", "description", "returns"):
            if field not in tool:
                raise ValueError(f"tool {name} missing {field}")
        returns = tool["returns"]
        if not isinstance(returns, dict):
            raise ValueError(f"tool {name} returns must be an object")
        schema.append(
            {
                "type": "function",
                "function": {
                    "name": name,
                    "description": tool["description"],
                    "parameters": _parameter_schema(tool),
                    "x-returns": {"type": "object", "properties": returns},
                },
            }
        )
    if outdir:
        output_dir = Path(outdir)
        write_json(schema, output_dir / "tools_schema.json")
        write_json(
            {"status": "success", "toolset": selected, "tool_count": len(schema), "tools": tool_names},
            output_dir / "tool_schema_report.json",
        )
    return schema

def _validate_args(args: dict, definition: dict) -> None:
    parameter_schema = _parameter_schema(definition)
    properties = parameter_schema["properties"]
    missing = [name for name in parameter_schema["required"] if name not in args]
    if missing:
        raise ValueError(f"missing required parameters: {', '.join(missing)}")
    unknown = sorted(set(args) - set(properties))
    if unknown:
        raise ValueError(f"unknown parameters: {', '.join(unknown)}")
    for name, value in args.items():
        expected_name = properties[name]["type"]
        expected = JSON_TYPES[expected_name]
        if expected_name in {"integer", "number"} and isinstance(value, bool):
            valid = False
        else:
            valid = isinstance(value, expected)
        if not valid:
            raise ValueError(f"parameter {name} must be {expected_name}")
        if expected_name == "array" and "items" in properties[name]:
            item_type = properties[name]["items"].get("type")
            if item_type in JSON_TYPES and not all(isinstance(item, JSON_TYPES[item_type]) for item in value):
                raise ValueError(f"parameter {name} contains invalid items")

def _error_result(name: str, args: dict, exc: Exception, latency_ms: float = 0.0) -> dict:
    if isinstance(exc, SkillError):
        error = exc.to_dict()
    else:
        error = {
            "error_code": ErrorCode.SYSTEM_INTERNAL_ERROR,
            "message": str(exc),
            "details": {},
            "cause": {"type": type(exc).__name__, "message": str(exc)},
        }
    return make_skill_result(name, "error", args, None, error, latency_ms)

def execute_tool_calls(
    tool_calls: list[dict],
    tools_config: str,
    toolset: str | None = None,
    outdir: str | None = None,
    enable_cache: bool = True,
    enable_retry: bool = True
) -> list[dict]:
    config_path, config = _load_tools_config(tools_config)
    selected, allowed_tools = _resolve_toolset(config, toolset)
    if not isinstance(tool_calls, list):
        raise ValueError("tool_calls must be a list")
    data_root_setting = config.get("settings", {}).get("data_root", "../data")
    resolved_data_root = resolve_from_file(data_root_setting, config_path)
    tool_messages = []
    log_records = []
    output_dir = Path(outdir) if outdir else None
    if enable_cache and output_dir:
        _load_cache(output_dir)

    for index, raw_call in enumerate(tool_calls):
        start = perf_counter()
        call = None
        result = None
        try:
            call = normalize_tool_call(raw_call, index)
        except Exception as exc:
            call = {"id": f"call_{index + 1:03d}", "name": "unknown", "args": {}}
            result = _error_result(call["name"], call["args"], exc)
        else:
            name = call["name"]
            args = call["args"]
            cache_key = _get_cache_key(name, args)
            if enable_cache and cache_key in TOOL_CACHE:
                cached_msg = TOOL_CACHE[cache_key]
                tool_messages.append(cached_msg)
                log_records.append({
                    "timestamp": now_iso(),
                    "toolset": selected,
                    "tool_call_id": call["id"],
                    "name": name,
                    "status": "cache_hit",
                    "args": args,
                    "latency_ms": 0.01,
                    "cache_key": cache_key
                })
                GLOBAL_TOOL_STATS.add_record(name, "success", 0.01)
                continue
            if name not in allowed_tools or name not in config["tools"]:
                result = _error_result(name, args, ValueError(f"tool is not available in {selected}: {name}"))
            else:
                definition = config["tools"][name]
                retry_times = 0
                while True:
                    try:
                        _validate_args(args, definition)
                        module = importlib.import_module(definition["module"])
                        function = getattr(module, definition["function"])
                        kwargs = dict(args)
                        signature = inspect.signature(function)
                        if "data_root" in signature.parameters:
                            kwargs["data_root"] = str(resolved_data_root)
                        if "output_dir" in signature.parameters:
                            kwargs["output_dir"] = str(output_dir) if output_dir else None
                        output = function(**kwargs)
                        latency_ms = round((perf_counter() - start) * 1000, 3)
                        result = make_skill_result(name, "success", args, output, None, latency_ms)
                        break
                    except tuple(RETRY_EXCEPTIONS) as exc:
                        retry_times += 1
                        print(f"【工具重试】工具{name} 捕获IO可重试异常 {type(exc).__name__}，第{retry_times}次重试，最大允许{MAX_RETRY_TIMES}次")
                        if enable_retry and retry_times <= MAX_RETRY_TIMES:
                            continue
                        latency_ms = round((perf_counter() - start) * 1000, 3)
                        result = _error_result(name, args, exc, latency_ms)
                        break
                    except (ImportError, AttributeError) as exc:
                        raise RuntimeError(f"cannot load configured tool {name}: {exc}") from exc
                    except Exception as exc:
                        latency_ms = round((perf_counter() - start) * 1000, 3)
                        result = _error_result(name, args, exc, latency_ms)
                        break
        content = json.dumps(result, ensure_ascii=False, separators=(",", ":"))
        message = make_tool_message(call["id"], call["name"], content, result["status"])
        tool_messages.append(message)
        if enable_cache and output_dir and result["status"] == "success":
            _save_cache(output_dir, _get_cache_key(call["name"], call["args"]), message)
        GLOBAL_TOOL_STATS.add_record(call["name"], result["status"], result["latency_ms"])
        log_records.append(
            {
                "timestamp": now_iso(),
                "toolset": selected,
                "tool_call_id": call["id"],
                "name": call["name"],
                "status": result["status"],
                "args": call["args"],
                "skill_result": result,
                "latency_ms": result["latency_ms"],
            }
        )
    if outdir:
        write_json(tool_messages, output_dir / "tool_messages.json")
        for record in log_records:
            append_jsonl(record, output_dir / "tool_call_log.jsonl")
        stat_report = GLOBAL_TOOL_STATS.export_report()
        write_json(stat_report, output_dir / "tool_call_stats_report.json")
    return tool_messages

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Generate tool schema or execute tool calls.")
    parser.add_argument("--tools_config", required=True)
    parser.add_argument("--toolset", default=None)
    parser.add_argument("--tool_calls")
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--export_schema", action="store_true")
    action.add_argument("--execute", action="store_true")
    parser.add_argument("--outdir", required=True)
    parser.add_argument("--auto_parse_skill", action="store_true")
    parser.add_argument("--no_cache", action="store_true")
    parser.add_argument("--no_retry", action="store_true")
    return parser

def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        config_path = resolve_cli_path(args.tools_config)
        outdir = resolve_cli_path(args.outdir)
        if args.export_schema:
            if not args.toolset:
                _, config = _load_tools_config(config_path)
                args.toolset = config.get("default_toolset")
            get_tools_schema(
                str(config_path),
                args.toolset,
                str(outdir),
                auto_parse_skill=args.auto_parse_skill
            )
            print(outdir / "tools_schema.json")
        else:
            if not args.tool_calls:
                raise ValueError("--tool_calls is required with --execute")
            payload = read_json(resolve_cli_path(args.tool_calls))
            tool_calls = payload.get("tool_calls") if isinstance(payload, dict) else payload
            execute_tool_calls(
                tool_calls,
                str(config_path),
                args.toolset,
                str(outdir),
                enable_cache=not args.no_cache,
                enable_retry=not args.no_retry
            )
            print(outdir / "tool_messages.json")
            print(f"Tool stats report saved: {outdir / 'tool_call_stats_report.json'}")
        return 0
    except Exception as exc:
        print(f"fatal: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

if __name__ == "__main__":
    raise SystemExit(main())