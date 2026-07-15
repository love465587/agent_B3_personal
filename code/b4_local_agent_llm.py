from __future__ import annotations

import argparse
import json
import re
import sys
import time
from copy import deepcopy
from pathlib import Path
from typing import Any, Optional
from dataclasses import dataclass, field

from common.io_utils import append_jsonl, read_json, read_yaml, write_json
from common.logging_utils import now_iso
from common.path_utils import resolve_cli_path, resolve_from_file
from common.schemas import make_ai_message, validate_ai_message, validate_messages


PARSE_ERROR_CONTENT = "模型输出解析失败，无法生成有效工具调用或最终回答。"
_MODEL_CACHE: dict[tuple[str, ...], tuple[Any, Any]] = {}
_MODEL_CONFIG_CACHE: dict[str, dict] = {}


@dataclass
class BenchmarkResult:
    method: str
    total_tests: int
    success_count: int
    success_rate: float
    avg_tool_calls: float
    avg_parse_time_ms: float
    avg_generation_time_ms: float
    total_time_ms: float
    errors: list[str] = field(default_factory=list)
    details: list[dict] = field(default_factory=list)


def _load_model_config(model_config: str | Path) -> tuple[Path, dict]:
    path = Path(model_config).resolve()
    if str(path) in _MODEL_CONFIG_CACHE:
        return path, _MODEL_CONFIG_CACHE[str(path)]
    
    config = read_yaml(path)
    if not isinstance(config, dict):
        raise ValueError("model.yaml must contain an object")
    
    _MODEL_CONFIG_CACHE[str(path)] = config
    return path, config


def _get_model_config(config: dict, model_name: Optional[str] = None) -> dict:
    if model_name is None:
        model_name = config.get("runtime", {}).get("default_model", "qwen_4b")
    
    if "models" in config:
        models = config.get("models", {})
        if model_name not in models:
            available = list(models.keys())
            raise ValueError(f"Model '{model_name}' not found. Available: {available}")
        
        model_config = models[model_name].copy()
        if "generation" in config:
            model_config["generation"] = config["generation"]
        return model_config
    else:
        return {
            "model_name_or_path": config.get("model", {}).get("model_name_or_path"),
            "tokenizer_name_or_path": config.get("model", {}).get("tokenizer_name_or_path"),
            "local_files_only": config.get("model", {}).get("local_files_only", True),
            "trust_remote_code": config.get("model", {}).get("trust_remote_code", False),
            "torch_dtype": config.get("model", {}).get("torch_dtype", "auto"),
            "device_map": config.get("model", {}).get("device_map", "auto"),
            "max_memory": config.get("model", {}).get("max_memory"),
            "generation": config.get("generation", {}),
            "backend": config.get("model", {}).get("backend", "transformers"),
        }


def _list_available_models(config: dict) -> list[dict]:
    if "models" in config:
        models = config.get("models", {})
        return [
            {
                "name": name,
                "description": model.get("description", ""),
                "family": model.get("family", "unknown"),
                "size": model.get("size", "unknown"),
                "capabilities": model.get("capabilities", []),
            }
            for name, model in models.items()
        ]
    else:
        model_config = config.get("model", {})
        return [
            {
                "name": "default",
                "description": "Default model from legacy config",
                "family": "unknown",
                "size": "unknown",
                "capabilities": ["general"],
            }
        ]


def _dtype_value(torch_module: Any, configured: str) -> Any:
    if configured == "auto":
        return "auto"
    mapping = {
        "bfloat16": torch_module.bfloat16,
        "float16": torch_module.float16,
        "float32": torch_module.float32,
    }
    if configured not in mapping:
        raise ValueError(f"unsupported torch_dtype: {configured}")
    return mapping[configured]


def _model_cache_key(
    model_path: Path,
    tokenizer_path: Path,
    local_only: bool,
    trust_remote_code: bool,
    dtype: Any,
    device_map: Any,
    max_memory: Any,
) -> tuple[str, ...]:
    try:
        device_map_key = json.dumps(device_map, sort_keys=True, separators=(",", ":"))
    except TypeError:
        device_map_key = repr(device_map)
    try:
        max_memory_key = json.dumps(max_memory, sort_keys=True, separators=(",", ":"))
    except TypeError:
        max_memory_key = repr(max_memory)
    return (
        str(model_path),
        str(tokenizer_path),
        str(local_only),
        str(trust_remote_code),
        str(dtype),
        device_map_key,
        max_memory_key,
    )


def _load_model_bundle(
    auto_model: Any,
    auto_tokenizer: Any,
    model_path: Path,
    tokenizer_path: Path,
    local_only: bool,
    trust_remote_code: bool,
    dtype: Any,
    device_map: Any,
    max_memory: Any,
) -> tuple[Any, Any]:
    cache_key = _model_cache_key(
        model_path,
        tokenizer_path,
        local_only,
        trust_remote_code,
        dtype,
        device_map,
        max_memory,
    )
    cached = _MODEL_CACHE.get(cache_key)
    if cached is not None:
        print("model_cache=hit", file=sys.stderr, flush=True)
        return cached

    print("model_cache=miss", file=sys.stderr, flush=True)
    tokenizer = auto_tokenizer.from_pretrained(
        str(tokenizer_path),
        local_files_only=local_only,
        trust_remote_code=trust_remote_code,
    )
    model = auto_model.from_pretrained(
        str(model_path),
        local_files_only=local_only,
        trust_remote_code=trust_remote_code,
        dtype=dtype,
        device_map=device_map,
        max_memory=max_memory,
    )
    _MODEL_CACHE[cache_key] = (tokenizer, model)
    return tokenizer, model


def _parse_model_output(raw_text: str) -> tuple[dict, dict]:
    try:
        candidate = json.loads(raw_text.strip())
        return _candidate_to_message(candidate)
    except json.JSONDecodeError:
        pass
    
    text = raw_text.strip()
    text = re.sub(r'^```json\s*', '', text)
    text = re.sub(r'^```\s*', '', text)
    text = re.sub(r'\s*```$', '', text)
    
    json_match = re.search(r'\{.*\}', text, re.DOTALL)
    if json_match:
        try:
            candidate = json.loads(json_match.group())
            return _candidate_to_message(candidate)
        except json.JSONDecodeError:
            pass
    
    try:
        tool_calls_match = re.search(r'"tool_calls"\s*:\s*(\[.*?\])', text, re.DOTALL)
        if tool_calls_match:
            tool_calls_text = tool_calls_match.group(1)
            tool_calls_text = re.sub(r',\s*}', '}', tool_calls_text)
            tool_calls_text = re.sub(r',\s*]', ']', tool_calls_text)
            tool_calls = json.loads(tool_calls_text)
            if isinstance(tool_calls, list) and tool_calls:
                candidate = {"content": "", "tool_calls": tool_calls}
                return _candidate_to_message(candidate)
    except (json.JSONDecodeError, ValueError):
        pass
    
    try:
        content_match = re.search(r'"content"\s*:\s*"([^"]*)"', text, re.DOTALL)
        if content_match:
            candidate = {"content": content_match.group(1), "tool_calls": []}
            return _candidate_to_message(candidate)
    except (json.JSONDecodeError, ValueError):
        pass
    
    candidate = {"content": raw_text.strip(), "tool_calls": []}
    return _candidate_to_message(candidate)


def _candidate_to_message(candidate: dict) -> tuple[dict, dict]:
    if not isinstance(candidate, dict):
        raise ValueError("model output JSON must be an object")
    
    tool_calls = candidate.get("tool_calls", [])
    if not isinstance(tool_calls, list):
        raise ValueError("tool_calls must be an array")
    
    normalized_calls = []
    for idx, call in enumerate(tool_calls):
        if not isinstance(call, dict):
            continue
        if "function" in call:
            function = call.get("function") or {}
            name = function.get("name")
            args = function.get("arguments", {})
        else:
            name = call.get("name")
            args = call.get("args", {})
        
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except json.JSONDecodeError:
                args = {}
        
        if name and isinstance(name, str):
            call_id = call.get("id") or f"call_{idx + 1:03d}"
            normalized_calls.append({
                "id": call_id,
                "name": name,
                "args": args
            })
    
    message = {
        "role": "assistant",
        "content": candidate.get("content", ""),
        "tool_calls": normalized_calls,
    }
    validate_ai_message(message)
    
    return candidate, message


def _mock_generate(messages: list[dict], tool_method: str = "prompt_injection") -> dict:
    tool_messages = [m for m in messages if m.get("role") == "tool"]
    
    if tool_method == "builtin_tools":
        if not tool_messages:
            return make_ai_message(
                "",
                [
                    {"id": "call_001", "name": "file_reader", "args": {"path": "docs/agent_intro.txt", "max_chars": 2000}},
                    {"id": "call_002", "name": "calculator", "args": {"expression": "23 * 17 + 9"}}
                ]
            )
        return make_ai_message("工具执行完成，已获得所有结果。", [])
    
    if not tool_messages:
        return make_ai_message(
            "",
            [
                {"id": "call_001", "name": "file_reader", "args": {"path": "docs/agent_intro.txt", "max_chars": 2000}}
            ]
        )
    return make_ai_message("根据工具结果，已获取所需信息。", [])


def _artifact_paths(artifact_dir: str | Path, stem: str | None) -> tuple[Path, Path, Path]:
    directory = Path(artifact_dir)
    prefix = f"{stem}_" if stem else ""
    return (
        directory / f"{prefix}raw_model_output.json",
        directory / f"{prefix}ai_message.json",
        directory / "llm_run_log.jsonl",
    )


def _build_plan_execute_system_prompt() -> str:
    return """
You are in PLAN-AND-EXECUTE mode. This is the most important rule:

STEP 1 - PLAN PHASE:
Analyze the user request and create a complete execution plan in ONE response.
You MUST include ALL tools needed in the tool_calls array.

CRITICAL RULES:
- If you need multiple tools, include ALL of them in tool_calls
- Each tool call must have unique id (call_001, call_002, ...)
- Plan ALL tools at once, do not wait for results

EXAMPLE 1 - Reading and calculating:
User: "Read docs/data.txt and calculate the sum"
Response:
{
  "content": "## Execution Plan\\n1. Read docs/data.txt\\n2. Calculate sum of numbers",
  "tool_calls": [
    {"id": "call_001", "name": "file_reader", "args": {"path": "docs/data.txt", "max_chars": 2000}},
    {"id": "call_002", "name": "calculator", "args": {"expression": "sum"}}
  ]
}

EXAMPLE 2 - Searching and reading:
User: "Search for files containing 'agent' and read the first result"
Response:
{
  "content": "## Execution Plan\\n1. Search for files with 'agent'\\n2. Read the first file",
  "tool_calls": [
    {"id": "call_001", "name": "local_file_search", "args": {"query": "agent", "top_k": 1}},
    {"id": "call_002", "name": "file_reader", "args": {"path": "result_path"}}
  ]
}

EXAMPLE 3 - Reading and converting:
User: "Read docs/notes.txt and convert to markdown"
Response:
{
  "content": "## Execution Plan\\n1. Read docs/notes.txt\\n2. Convert content to markdown",
  "tool_calls": [
    {"id": "call_001", "name": "file_reader", "args": {"path": "docs/notes.txt", "max_chars": 2000}},
    {"id": "call_002", "name": "format_converter", "args": {"text": "content", "target_format": "markdown"}}
  ]
}

STEP 2 - EXECUTE PHASE (AFTER getting tool results):
After tools execute, summarize ALL results together:
{
  "content": "## Results\\nFile contains: ...\\nCalculation: ...\\nFinal answer: ...",
  "tool_calls": []
}

RULES FOR EXECUTE PHASE:
- tool_calls MUST be empty
- Summarize ALL tool results in one response
- Do not call more tools

Remember: PLAN ALL TOOLS AT ONCE, then EXECUTE ALL, then SUMMARIZE.
"""


def _build_react_system_prompt() -> str:
    return """
You are a tool-using agent. Use tools when needed.

RULES:
1. Think step by step
2. Call one tool at a time if needed
3. Wait for tool results before deciding next action
4. Provide final answer when all information is collected

When calling a tool, output JSON format:
{"tool_calls": [{"name": "tool_name", "args": {...}}]}

When providing final answer:
{"content": "your answer", "tool_calls": []}
"""


def _build_format_instruction(agent_mode: str) -> str:
    if agent_mode == "plan_execute":
        return """
OUTPUT FORMAT - PLAN-AND-EXECUTE:

PLAN PHASE (when you need tools):
{
  "content": "## Execution Plan\\n1. Step one\\n2. Step two",
  "tool_calls": [
    {"id": "call_001", "name": "tool_name", "args": {"param": "value"}},
    {"id": "call_002", "name": "tool_name", "args": {"param": "value"}}
  ]
}

EXECUTE PHASE (after tools complete, when giving final answer):
{
  "content": "## Results\\nFinal answer here",
  "tool_calls": []
}

CRITICAL: tool_calls must be an array. Include ALL tools in ONE response.
"""

    return """
OUTPUT FORMAT:
{
  "content": "your answer",
  "tool_calls": []
}

When calling tools:
{
  "content": "",
  "tool_calls": [
    {"id": "call_001", "name": "tool_name", "args": {"param": "value"}}
  ]
}
"""


def _build_prompt_injection_messages(
    messages: list[dict],
    tools_schema: list[dict],
    agent_mode: str = "react"
) -> list[dict]:
    prompt_messages = deepcopy(messages)
    
    tools_description = json.dumps(tools_schema, ensure_ascii=False, indent=2)
    
    if agent_mode == "plan_execute":
        system_instruction = _build_plan_execute_system_prompt()
    else:
        system_instruction = _build_react_system_prompt()
    
    format_instruction = _build_format_instruction(agent_mode)
    
    full_instruction = (
        system_instruction
        + "\n\nAvailable tools JSON schema:\n"
        + tools_description
        + "\n"
        + format_instruction
    )
    
    if prompt_messages and prompt_messages[0].get("role") == "system":
        prompt_messages[0]["content"] += full_instruction
    else:
        prompt_messages.insert(0, {"role": "system", "content": full_instruction.strip()})
    
    return prompt_messages


def _build_builtin_tools_messages(
    messages: list[dict],
    tools_schema: list[dict],
    agent_mode: str = "react"
) -> list[dict]:
    prompt_messages = deepcopy(messages)
    
    if agent_mode == "plan_execute":
        instruction = "Plan-and-Execute mode: Plan all tools at once, then execute."
    else:
        instruction = "Call tools when needed. One tool at a time."
    
    if prompt_messages and prompt_messages[0].get("role") == "system":
        prompt_messages[0]["content"] += "\n\n" + instruction
    else:
        prompt_messages.insert(0, {"role": "system", "content": instruction})
    
    return prompt_messages


def _prompt_json_generate(
    config_path: Path,
    config: dict,
    messages: list[dict],
    tools_schema: list[dict],
    model_name: str,
    tool_method: str,
    agent_mode: str
) -> tuple[str, str]:
    try:
        import torch
        from transformers import AutoModelForCausalLM, AutoTokenizer
    except ImportError as exc:
        raise RuntimeError("prompt_json mode requires requirements-llm.txt") from exc
    
    model_config = _get_model_config(config, model_name)
    generation_config = model_config.get("generation", {})
    model_setting = model_config.get("model_name_or_path")
    tokenizer_setting = model_config.get("tokenizer_name_or_path", model_setting)
    
    if not isinstance(model_setting, str) or not isinstance(tokenizer_setting, str):
        raise ValueError("model_name_or_path and tokenizer_name_or_path are required")
    
    model_path = resolve_from_file(model_setting, config_path)
    tokenizer_path = resolve_from_file(tokenizer_setting, config_path)
    
    if not model_path.exists() or not tokenizer_path.exists():
        raise FileNotFoundError(f"local model path does not exist: {model_path}")
    
    local_only = bool(model_config.get("local_files_only", True))
    trust_remote_code = bool(model_config.get("trust_remote_code", False))
    dtype = _dtype_value(torch, str(model_config.get("torch_dtype", "auto")))
    
    tokenizer, model = _load_model_bundle(
        AutoModelForCausalLM,
        AutoTokenizer,
        model_path,
        tokenizer_path,
        local_only,
        trust_remote_code,
        dtype,
        model_config.get("device_map", "auto"),
        model_config.get("max_memory"),
    )
    
    if tool_method == "prompt_injection":
        prompt_messages = _build_prompt_injection_messages(messages, tools_schema, agent_mode)
        inputs = tokenizer.apply_chat_template(
            prompt_messages,
            tokenize=True,
            add_generation_prompt=True,
            return_tensors="pt",
            return_dict=True,
            enable_thinking=False,
        )
    else:
        prompt_messages = _build_builtin_tools_messages(messages, tools_schema, agent_mode)
        inputs = tokenizer.apply_chat_template(
            prompt_messages,
            tokenize=True,
            add_generation_prompt=True,
            return_tensors="pt",
            return_dict=True,
            enable_thinking=False,
            tools=tools_schema,
        )
    
    device = next(model.parameters()).device
    inputs = inputs.to(device)
    input_length = inputs["input_ids"].shape[-1]
    
    options = {
        "max_new_tokens": int(generation_config.get("max_new_tokens", 1024)),
        "do_sample": bool(generation_config.get("do_sample", False)),
        "temperature": float(generation_config.get("temperature", 0.0)),
        "top_p": float(generation_config.get("top_p", 1.0)),
    }
    
    with torch.no_grad():
        generated = model.generate(**inputs, **options)
    new_tokens = generated[0][input_length:]
    raw_text = tokenizer.decode(new_tokens, skip_special_tokens=True)
    
    return raw_text, model_name


def generate_ai_message(
    model_config: str,
    messages: list[dict],
    tools_schema: list[dict],
    mode: str = "prompt_json",
    agent_mode: str = "react",
    model_name: Optional[str] = None,
    tool_method: str = "prompt_injection",
    artifact_dir: str | None = None,
    artifact_stem: str | None = None,
) -> dict:
    config_path, config = _load_model_config(model_config)
    messages = validate_messages(deepcopy(messages))
    if not isinstance(tools_schema, list):
        raise ValueError("tools_schema must be an array")
    
    if agent_mode not in ["react", "plan_execute"]:
        raise ValueError("agent_mode must be react or plan_execute")
    
    if tool_method not in ["prompt_injection", "builtin_tools"]:
        raise ValueError("tool_method must be prompt_injection or builtin_tools")
    
    if model_name is None:
        model_name = config.get("runtime", {}).get("default_model", "qwen_4b")
    
    generated_at = now_iso()
    backend = "mock" if mode == "mock" else config.get("model", {}).get("backend", "transformers")
    
    if mode == "mock":
        ai_message = _mock_generate(messages, tool_method)
        raw_text = json.dumps({"content": ai_message["content"], "tool_calls": ai_message["tool_calls"]}, ensure_ascii=False)
        parsed_candidate = {"content": ai_message["content"], "tool_calls": ai_message["tool_calls"]}
        status = "success"
        error = None
        used_model_name = f"mock_{model_name}"
    elif mode == "prompt_json":
        raw_text, used_model_name = _prompt_json_generate(
            config_path, config, messages, tools_schema, model_name, tool_method, agent_mode
        )
        try:
            parsed_candidate, ai_message = _parse_model_output(raw_text)
            status = "success"
            error = None
        except Exception as exc:
            parsed_candidate = None
            ai_message = make_ai_message(PARSE_ERROR_CONTENT, [])
            status = "error"
            error = {"type": type(exc).__name__, "message": str(exc)}
    else:
        raise ValueError("mode must be mock or prompt_json")
    
    raw_record = {
        "mode": mode,
        "agent_mode": agent_mode,
        "model_name": used_model_name,
        "tool_method": tool_method,
        "backend": backend,
        "raw_text": raw_text,
        "parsed_candidate": parsed_candidate,
        "status": status,
        "error": error,
        "generated_at": generated_at,
    }
    
    if artifact_dir:
        raw_path, message_path, log_path = _artifact_paths(artifact_dir, artifact_stem)
        write_json(raw_record, raw_path)
        write_json(ai_message, message_path)
        append_jsonl(
            {
                "timestamp": generated_at,
                "mode": mode,
                "agent_mode": agent_mode,
                "model_name": used_model_name,
                "tool_method": tool_method,
                "status": status,
                "raw_output_path": str(raw_path),
                "ai_message_path": str(message_path),
                "error": error,
            },
            log_path,
        )
    
    return {
        "ai_message": ai_message,
        "status": status,
        "error": error,
        "model_name": used_model_name,
        "tool_method": tool_method,
    }


def run_benchmark(
    model_config: str,
    test_cases: list[dict],
    tools_schema: list[dict],
    model_name: str = "qwen_4b",
    agent_mode: str = "react",
    iterations: int = 3,
    mode: str = "mock"
) -> dict:
    results = {
        "prompt_injection": BenchmarkResult(
            method="prompt_injection",
            total_tests=0,
            success_count=0,
            success_rate=0.0,
            avg_tool_calls=0.0,
            avg_parse_time_ms=0.0,
            avg_generation_time_ms=0.0,
            total_time_ms=0.0,
            errors=[],
            details=[]
        ),
        "builtin_tools": BenchmarkResult(
            method="builtin_tools",
            total_tests=0,
            success_count=0,
            success_rate=0.0,
            avg_tool_calls=0.0,
            avg_parse_time_ms=0.0,
            avg_generation_time_ms=0.0,
            total_time_ms=0.0,
            errors=[],
            details=[]
        )
    }
    
    for test_case in test_cases:
        messages = test_case.get("messages", [])
        expected_tool_count = test_case.get("expected_tool_count", 0)
        description = test_case.get("description", "Unknown test")
        
        print(f"\n📝 测试: {description}")
        print(f"   期望工具调用数: {expected_tool_count}")
        
        for method in ["prompt_injection", "builtin_tools"]:
            print(f"   🔧 方法: {method}")
            
            for i in range(iterations):
                try:
                    start_time = time.time()
                    
                    result = generate_ai_message(
                        model_config=model_config,
                        messages=messages,
                        tools_schema=tools_schema,
                        mode=mode,
                        agent_mode=agent_mode,
                        model_name=model_name,
                        tool_method=method,
                        artifact_dir=None,
                    )
                    
                    total_time = (time.time() - start_time) * 1000
                    
                    if result['status'] == 'success':
                        ai_message = result['ai_message']
                        tool_calls = ai_message.get("tool_calls", [])
                        success = len(tool_calls) >= expected_tool_count
                        
                        detail = {
                            "test": description,
                            "iteration": i + 1,
                            "success": success,
                            "tool_calls_count": len(tool_calls),
                            "expected_tool_count": expected_tool_count,
                            "total_time_ms": total_time,
                            "model_name": result.get('model_name', 'unknown'),
                        }
                        
                        results[method].details.append(detail)
                        results[method].total_tests += 1
                        
                        if success:
                            results[method].success_count += 1
                            results[method].avg_tool_calls += len(tool_calls)
                            results[method].avg_generation_time_ms += total_time
                            results[method].total_time_ms += total_time
                        
                        print(f"      迭代 {i+1}: {'✅' if success else '❌'} 工具调用数={len(tool_calls)}/{expected_tool_count}, 耗时={total_time:.1f}ms")
                    else:
                        error_msg = result.get('error', {}).get('message', 'Unknown error')
                        results[method].errors.append(f"{description}: {error_msg}")
                        print(f"      迭代 {i+1}: ❌ 错误: {error_msg[:50]}")
                        
                except Exception as e:
                    results[method].errors.append(f"{description}: {str(e)}")
                    print(f"      迭代 {i+1}: ❌ 异常: {str(e)[:50]}")
    
    for method in ["prompt_injection", "builtin_tools"]:
        result = results[method]
        if result.success_count > 0:
            result.avg_tool_calls /= result.success_count
            result.avg_parse_time_ms = 0
            result.avg_generation_time_ms /= result.success_count
        result.success_rate = result.success_count / max(result.total_tests, 1) * 100
    
    return results


def print_benchmark_results(results: dict) -> None:
    print("\n" + "=" * 80)
    print("📊 工具绑定方式对比结果")
    print("=" * 80)
    
    for method, result in results.items():
        print(f"\n📋 {method.upper()}")
        print(f"  总测试数: {result.total_tests}")
        print(f"  成功数: {result.success_count}")
        print(f"  成功率: {result.success_rate:.1f}%")
        print(f"  平均工具调用数: {result.avg_tool_calls:.2f}")
        print(f"  平均生成耗时: {result.avg_generation_time_ms:.2f} ms")
        
        if result.errors:
            print(f"  错误数: {len(result.errors)}")
            for err in result.errors[:3]:
                print(f"    - {err}")
    
    print("\n" + "=" * 80)
    print("📈 对比分析")
    print("=" * 80)
    
    pi = results["prompt_injection"]
    bt = results["builtin_tools"]
    
    if pi.total_tests > 0 and bt.total_tests > 0:
        success_diff = pi.success_rate - bt.success_rate
        time_diff = pi.avg_generation_time_ms - bt.avg_generation_time_ms
        
        print(f"  成功率差异: {success_diff:+.1f}%")
        print(f"  耗时差异: {time_diff:+.1f} ms")
        
        if success_diff > 5:
            print("  ✅ Prompt 注入方式成功率显著更高")
        elif success_diff < -5:
            print("  ✅ 内置工具方式成功率显著更高")
        else:
            print("  ℹ️ 两种方式成功率接近")
        
        if time_diff > 100:
            print("  ⚠️ Prompt 注入方式明显更慢")
        elif time_diff < -100:
            print("  ⚠️ 内置工具方式明显更慢")
        else:
            print("  ℹ️ 两种方式耗时接近")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="B4 LLM with multiple tool binding methods"
    )
    
    parser.add_argument("--model_config", required=True)
    parser.add_argument("--messages", default=None)
    parser.add_argument("--tools_schema", required=True)
    parser.add_argument("--mode", choices=["mock", "prompt_json"], required=True)
    parser.add_argument("--agent_mode", choices=["react", "plan_execute"], default="react")
    parser.add_argument("--model_name", default=None)
    parser.add_argument("--tool_method", choices=["prompt_injection", "builtin_tools"], default="prompt_injection")
    parser.add_argument("--outdir", required=True)
    
    parser.add_argument("--benchmark", action="store_true")
    parser.add_argument("--benchmark_input", default=None)
    parser.add_argument("--iterations", type=int, default=3)
    
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    
    try:
        outdir = resolve_cli_path(args.outdir)
        
        if args.benchmark:
            if args.benchmark_input is None:
                print("Error: --benchmark_input required for benchmark mode", file=sys.stderr)
                return 1
            
            benchmark_data = read_json(resolve_cli_path(args.benchmark_input))
            test_cases = benchmark_data.get("test_cases", [])
            model_name = args.model_name or "qwen_4b"
            
            if not test_cases:
                print("Error: No test cases found in benchmark input", file=sys.stderr)
                return 1
            
            print("=" * 80)
            print("🚀 开始基准测试")
            print("=" * 80)
            print(f"测试用例数: {len(test_cases)}")
            print(f"每个用例迭代: {args.iterations} 次")
            print(f"模型: {model_name}")
            print(f"模式: {args.mode}")
            
            if args.mode == "mock":
                print("\n⚠️  Mock 模式: 使用模拟输出进行对比")
            
            results = run_benchmark(
                str(resolve_cli_path(args.model_config)),
                test_cases,
                read_json(resolve_cli_path(args.tools_schema)),
                model_name,
                args.agent_mode,
                args.iterations,
                args.mode
            )
            
            output = {
                "timestamp": now_iso(),
                "model_name": model_name,
                "agent_mode": args.agent_mode,
                "mode": args.mode,
                "iterations": args.iterations,
                "results": {
                    method: {
                        "total_tests": r.total_tests,
                        "success_count": r.success_count,
                        "success_rate": r.success_rate,
                        "avg_tool_calls": r.avg_tool_calls,
                        "avg_generation_time_ms": r.avg_generation_time_ms,
                        "total_time_ms": r.total_time_ms,
                        "errors": r.errors[:10],
                        "details": r.details
                    }
                    for method, r in results.items()
                }
            }
            
            write_json(output, outdir / "benchmark_results.json")
            
            print_benchmark_results(results)
            print(f"\n📁 详细结果已保存至: {outdir / 'benchmark_results.json'}")
            return 0
        
        if args.messages is None:
            print("Error: --messages is required for normal mode", file=sys.stderr)
            return 1
        
        result = generate_ai_message(
            str(resolve_cli_path(args.model_config)),
            read_json(resolve_cli_path(args.messages)),
            read_json(resolve_cli_path(args.tools_schema)),
            args.mode,
            args.agent_mode,
            args.model_name,
            args.tool_method,
            str(outdir),
        )
        
        print(f"✅ 状态: {result['status']}")
        print(f"📁 输出: {outdir / 'ai_message.json'}")
        return 0
        
    except Exception as exc:
        print(f"❌ fatal: {type(exc).__name__}: {exc}", file=sys.stderr)
        import traceback
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    raise SystemExit(main())