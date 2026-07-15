from __future__ import annotations

import argparse
import sys
from copy import deepcopy
from pathlib import Path
from time import perf_counter

from common.io_utils import append_jsonl, read_json, read_text, read_yaml, write_json, write_text
from common.logging_utils import now_iso
from common.path_utils import resolve_cli_path, resolve_from_file
from common.schemas import validate_ai_message
import traceback

from pathlib import Path
def compact_chat_history(
    messages: list[dict],
    model_config_path: str,
    keep_recent: int = 4,
    threshold: int = 8,
    latest_system=None
) -> list[dict]:
    if len(messages) <= threshold:
        return messages

    from b4_local_agent_llm import _load_model_config, generate_ai_message

    system_msg = latest_system
    rest_msg_list = []
    for item in messages:
        if item.get("role") == "system":
            system_msg = item
        else:
            rest_msg_list.append(item)
    if system_msg is None:
        return messages

    if keep_recent <= 0:
        to_compact = rest_msg_list
        recent_reserve = []
    elif len(rest_msg_list) > keep_recent:
        to_compact = rest_msg_list[:-keep_recent]
        recent_reserve = rest_msg_list[-keep_recent:]
    else:
        to_compact = rest_msg_list
        recent_reserve = []

    concat_context = ""
    for m in to_compact:
        concat_context += f"【{m['role']}】{m.get('content', '')}\n"

    summary_input = [
        {"role": "system", "content": "仅输出精简对话核心摘要，无多余解释文字"},
        {"role": "user", "content": f"将下面对话压缩为简短摘要：\n{concat_context}"}
    ]

    cfg_path, _ = _load_model_config(Path(model_config_path))
    summary_result = generate_ai_message(
        model_config=str(cfg_path),
        messages=summary_input,
        tools_schema=[],
        mode="prompt_json",
        agent_mode="react",
        model_name="qwen_4b",
        tool_method="prompt_injection",
        artifact_dir=None
    )
    summary_text = summary_result["ai_message"]["content"].strip()

    new_messages = [system_msg]
    new_messages.append({
        "role": "user",
        "content": f"===== 往期对话摘要 =====\n{summary_text}"
    })
    new_messages.extend(recent_reserve)
    return new_messages

def clean_undefined(obj):
    cls = obj.__class__.__name__

    if "Undefined" in cls:
        return None

    if isinstance(obj, dict):
        return {k: clean_undefined(v) for k, v in obj.items()}

    if isinstance(obj, list):
        return [clean_undefined(v) for v in obj]

    if isinstance(obj, tuple):
        return tuple(clean_undefined(v) for v in obj)

    return obj

def _dump_snapshot(out_dir: Path, state: dict):
    import json
    safe_state = clean_undefined(state)
    json.dumps(safe_state, ensure_ascii=False)
    write_json(safe_state, out_dir / "runtime_snapshot.json")

def _load_snapshot(out_dir: Path) -> dict | None:
    snap_path = out_dir / "runtime_snapshot.json"
    if not snap_path.exists():
        return None
    raw_data = read_json(snap_path)
    return clean_undefined(raw_data)

def _validate_runtime_input(payload: dict) -> dict:
    if not isinstance(payload, dict):
        raise ValueError("runtime_input.json must contain an object")
    execution_mode = payload.setdefault("execution_mode", "integrated")
    if execution_mode not in {"integrated", "fixture"}:
        raise ValueError("execution_mode must be integrated or fixture")
    required = ["conversation_id", "user_input", "system_prompt_path", "toolset", "max_turns", "save_memory"]
    missing = [field for field in required if field not in payload]
    if missing:
        raise ValueError(f"runtime input missing: {', '.join(missing)}")
    if not isinstance(payload["conversation_id"], str) or not payload["conversation_id"]:
        raise ValueError("conversation_id must be a non-empty string")
    if not isinstance(payload["user_input"], str) or not payload["user_input"].strip():
        raise ValueError("user_input must be a non-empty string")
    if not isinstance(payload["max_turns"], int) or isinstance(payload["max_turns"], bool) or payload["max_turns"] < 1:
        raise ValueError("max_turns must be a positive integer")
    if payload["save_memory"] not in {"none", "conversation", "global"}:
        raise ValueError("save_memory must be none, conversation, or global")
    if execution_mode == "fixture":
        fixtures = payload.get("fixtures")
        if not isinstance(fixtures, dict):
            raise ValueError("fixture mode requires a fixtures object")
        required_fixtures = [
            "selected_memory_path",
            "tools_schema_path",
            "ai_messages_path",
            "tool_messages_path",
        ]
        missing_fixtures = [field for field in required_fixtures if not isinstance(fixtures.get(field), str)]
        if missing_fixtures:
            raise ValueError(f"fixtures missing path: {', '.join(missing_fixtures)}")
        if payload["save_memory"] != "none":
            raise ValueError("fixture mode requires save_memory=none")
    else:
        selected_ids = payload.setdefault("selected_memory_ids", [])
        if not isinstance(selected_ids, list) or not all(isinstance(item, str) for item in selected_ids):
            raise ValueError("selected_memory_ids must be a list of strings")
        payload.setdefault("use_global_memory", False)
        if not isinstance(payload["use_global_memory"], bool):
            raise ValueError("use_global_memory must be boolean")

    prompt_series = payload.get("system_prompt_series")
    if prompt_series is not None:
        if not isinstance(prompt_series, list):
            raise ValueError("system_prompt_series must be a list")
        for idx, item in enumerate(prompt_series):
            if not isinstance(item, dict):
                raise ValueError(f"system_prompt_series[{idx}] must be dict")
            op_type = item.get("type")
            if op_type not in ("switch", "append"):
                raise ValueError(f"system_prompt_series[{idx}] type only support switch / append")
            if op_type == "switch" and "path" not in item:
                raise ValueError(f"switch type must contain path field")
            if op_type == "append" and "text" not in item:
                raise ValueError(f"append type must contain text field")

    return payload

def _memory_context(selected_memory: dict) -> str:
    sections = []
    for document in selected_memory.get("selected_memory_docs", []):
        sections.append(
            f'<memory id="{document["memory_id"]}" type="{document["memory_type"]}">\n'
            f'{document["content"].strip()}\n</memory>'
        )
    return "\n\n".join(sections)

def _default_llm_mode(model_config: Path) -> str:
    config = read_yaml(model_config)
    return config.get("runtime", {}).get("mock")

def generate_ai_message(
    model_config_path: str,
    messages: list[dict],
    tools_schema: list[dict],
    mode: str,
    out_dir: str,
    call_tag: str
) -> dict:
    from pathlib import Path
    from copy import deepcopy
    from b4_local_agent_llm import _load_model_config, _mock_generate, generate_ai_message

    def clean_undefined(obj):
        if hasattr(obj, "__class__") and obj.__class__.__name__ == "Undefined":
            return None
        if isinstance(obj, dict):
            return {k: clean_undefined(v) for k, v in obj.items()}
        if isinstance(obj, list):
            return [clean_undefined(item) for item in obj]
        return obj
    safe_messages = clean_undefined(deepcopy(messages))

    config_path, full_config = _load_model_config(Path(model_config_path))
    runtime_cfg = full_config.get("runtime", {})
    agent_mode = runtime_cfg.get("agent_mode", "react")
    model_name = runtime_cfg.get("default_model", "qwen_4b")

    if mode == "mock":
        ai_msg = _mock_generate(safe_messages, tool_method="prompt_injection")
        return {
            "status": "success",
            "ai_message": ai_msg,
            "raw_text": "",
            "generation_time_ms": 0.0
        }
    elif mode == "prompt_json":
        import time
        start = time.time()
        llm_out = generate_ai_message(
            model_config=str(config_path),
            messages=safe_messages,
            tools_schema=tools_schema,
            mode="prompt_json",
            agent_mode=agent_mode,
            model_name=model_name,
            tool_method="prompt_injection",
            artifact_dir=None
        )
        gen_ms = (time.time() - start) * 1000
        ai_msg = llm_out["ai_message"]
        raw_text = llm_out.get("raw_record", {}).get("raw_text", "")
        return {
            "status": "success",
            "ai_message": ai_msg,
            "raw_text": raw_text,
            "generation_time_ms": gen_ms
        }
    else:
        raise ValueError(f"unsupported llm_mode: {mode}, only mock / prompt_json")

def _load_fixture_inputs(input_file: Path, runtime: dict) -> dict:
    fixtures = runtime["fixtures"]
    selected_memory = read_json(resolve_from_file(fixtures["selected_memory_path"], input_file))
    tools_schema = read_json(resolve_from_file(fixtures["tools_schema_path"], input_file))
    ai_messages = read_json(resolve_from_file(fixtures["ai_messages_path"], input_file))
    tool_messages = read_json(resolve_from_file(fixtures["tool_messages_path"], input_file))
    if not isinstance(selected_memory, dict):
        raise ValueError("preset memory must be a JSON object")
    if not isinstance(tools_schema, list):
        raise ValueError("preset tools_schema must be a JSON array")
    if not isinstance(ai_messages, list) or not ai_messages:
        raise ValueError("preset AI messages must be a non-empty JSON array")
    if not isinstance(tool_messages, dict):
        raise ValueError("preset ToolMessages must be an object keyed by tool_call_id")
    for message in ai_messages:
        validate_ai_message(message)
    return {
        "selected_memory": selected_memory,
        "tools_schema": tools_schema,
        "ai_messages": ai_messages,
        "tool_messages": tool_messages,
    }

def _fixture_tool_messages(tool_calls: list[dict], preset_messages: dict) -> list[dict]:
    results = []
    for call in tool_calls:
        call_id = call.get("id")
        message = deepcopy(preset_messages.get(call_id))
        if not isinstance(message, dict):
            raise ValueError(f"fixture ToolMessage does not exist for tool_call_id: {call_id}")
        if message.get("role") != "tool" or message.get("tool_call_id") != call_id:
            raise ValueError(f"invalid fixture ToolMessage for tool_call_id: {call_id}")
        if message.get("name") != call.get("name"):
            raise ValueError(f"fixture ToolMessage name does not match call: {call_id}")
        results.append(message)
    return results

def run_agent_single_task(
    task_input: dict,
    input_base_path: Path,
    tools_config: str | None,
    memory_config: str | None,
    model_config: str | None,
    task_out_dir: Path,
    llm_mode: str | None = None,
    is_batch: bool = False,
) -> dict:
    started = perf_counter()
    task_out_dir.mkdir(parents=True, exist_ok=True)
    runtime = _validate_runtime_input(task_input)
    print(f"\n===== 开始任务 {runtime['conversation_id']} | 用户输入：{runtime['user_input']} =====")
    execution_mode = runtime["execution_mode"]
    prompt_path = resolve_from_file(runtime["system_prompt_path"], input_base_path)
    system_prompt = read_text(prompt_path).strip()
    fixture_data = None
    tools_file = memory_file = model_file = None
    if execution_mode == "fixture":
        fixture_data = _load_fixture_inputs(input_base_path, runtime)
        selected_memory = fixture_data["selected_memory"]
        tools_schema = fixture_data["tools_schema"]
        mode = "fixture"
    else:
        if not tools_config or not memory_config or not model_config:
            raise ValueError("integrated mode requires tools_config, memory_config, and model_config")
        from b3_tool_layer import execute_tool_calls, get_tools_schema
        from b5_memory import load_memory
        tools_file = Path(tools_config).resolve()
        memory_file = Path(memory_config).resolve()
        model_file = Path(model_config).resolve()
        selected_memory = load_memory(
            str(memory_file),
            runtime["selected_memory_ids"],
            runtime["user_input"],
            str(task_out_dir),
        )
        tools_schema = get_tools_schema(str(tools_file), runtime["toolset"], str(task_out_dir))
        mode = llm_mode or _default_llm_mode(model_file)

    memory_context = _memory_context(selected_memory)
    init_system_prompt = system_prompt
    if memory_context:
        init_system_prompt = f"{system_prompt}\n\n{memory_context}"

    prompt_series = runtime.get("system_prompt_series", [])
    prompt_ptr = 0
    current_sys_prompt = init_system_prompt

    while prompt_ptr < len(prompt_series):
        op = prompt_series[prompt_ptr]
        if op["type"] == "switch":
            new_p = resolve_from_file(op["path"], input_base_path)
            current_sys_prompt = read_text(new_p).strip()
        elif op["type"] == "append":
            current_sys_prompt = current_sys_prompt + "\n\n【强制作答要求】\n" + op["text"]
        prompt_ptr += 1

    init_messages = [
        {"role": "system", "content": current_sys_prompt},
        {"role": "user", "content": runtime["user_input"]},
    ]

    snapshot = _load_snapshot(task_out_dir)
    tool_rounds = 0
    llm_calls = 0
    turns = []
    all_tool_messages = []
    final_answer = ""
    status = "success"
    terminal_error = None
    warnings = []
    messages = init_messages
    if snapshot is not None:
        tool_rounds = snapshot["tool_rounds"]
        llm_calls = snapshot["llm_calls"]
        turns = snapshot["turns"]
        all_tool_messages = snapshot["all_tool_messages"]
        final_answer = snapshot["final_answer"]
        status = snapshot["status"]
        terminal_error = snapshot["terminal_error"]
        warnings = snapshot["warnings"]
        messages = snapshot["messages"]
        current_sys_prompt = snapshot.get("current_sys_prompt", init_system_prompt)
        prompt_ptr = snapshot.get("prompt_ptr", 0)
        if "prompt_series" in snapshot and isinstance(snapshot["prompt_series"], list):
            prompt_series = snapshot["prompt_series"]
        if not (0 <= prompt_ptr < len(prompt_series)):
            prompt_ptr = 0
            current_sys_prompt = prompt_series[prompt_ptr] if prompt_series else init_system_prompt
        print(f"检测快照，断点恢复：已LLM{llm_calls}次，工具{tool_rounds}轮，当前Prompt序号{prompt_ptr}")

    def refresh_system_message():
        nonlocal messages
        system_item = {
            "role": "system",
            "content": current_sys_prompt
        }
        if messages and messages[0].get("role") == "system":
            messages[0] = system_item
        else:
            messages.insert(0, system_item)

    def run_single_question():
        nonlocal tool_rounds, llm_calls, turns, all_tool_messages, final_answer, status, terminal_error, warnings
        nonlocal messages

        if len(messages) > 0 and messages[0]["role"] == "system":
            messages[0]["content"] = current_sys_prompt
        else:
            messages.insert(0, {"role": "system", "content": current_sys_prompt})

        if execution_mode == "integrated" and model_file is not None:
            new_msg_list = compact_chat_history(
                messages,
                str(model_file),
                keep_recent=0,
                latest_system={
                    "role":"system",
                    "content":current_sys_prompt
                }
            )
            messages = new_msg_list
            for item in new_msg_list:
                if "===== 往期对话摘要 =====" in item.get("content", ""):
                    print("\n【本次生成的对话摘要】")
                    print(item["content"])
        if selected_memory.get("status") in {"partial", "error"}:
            warnings.append("memory selection completed with errors")
        while True:
            llm_calls += 1
            turn_start = perf_counter()
            if execution_mode == "fixture":
                if llm_calls > len(fixture_data["ai_messages"]):
                    raise ValueError("fixture AIMessage sequence ended before a final answer")
                ai_message = deepcopy(fixture_data["ai_messages"][llm_calls - 1])
                llm_status = "success"
                llm_error = None
            else:
                llm_result = generate_ai_message(
                    str(model_file),
                    messages,
                    tools_schema,
                    mode,
                    str(task_out_dir / "llm_calls"),
                    f"llm_call_{llm_calls:03d}",
                )
                if not isinstance(llm_result, dict) or not isinstance(llm_result.get("ai_message"), dict):
                    raise ValueError("B4 result must contain an ai_message object")
                ai_message = llm_result["ai_message"]
                llm_status = llm_result.get("status")
                llm_error = llm_result.get("error")
            messages.append(ai_message)
            turn = {
                "turn_index": llm_calls,
                "ai_message": ai_message,
                "llm_status": llm_status,
                "llm_error": llm_error,
                "tool_messages": [],
                "latency_ms": None,
            }
            if llm_status != "success":
                status = "llm_parse_error"
                terminal_error = {
                    "type": "LLMParseError",
                    "message": "B4 failed to parse the model output as a valid AIMessage JSON object.",
                    "llm_call_index": llm_calls,
                    "cause": llm_error,
                }
                turn["latency_ms"] = round((perf_counter() - turn_start) * 1000, 3)
                turns.append(turn)
                break
            tool_calls = ai_message.get("tool_calls", [])
            if not tool_calls:
                final_answer = ai_message["content"]
                print(f"输出答案：{final_answer}")
                turn["latency_ms"] = round((perf_counter() - turn_start) * 1000, 3)
                turns.append(turn)
                break
            if tool_rounds >= runtime["max_turns"]:
                requested = ", ".join(call.get("name", "unknown") for call in tool_calls)
                final_answer = f"任务超最大工具轮次，仍需调用：{requested}"
                status = "max_turns_exceeded"
                terminal_error = {"type": "MaxTurnsExceeded", "message": final_answer, "unexecuted_tool_calls": tool_calls}
                turn["latency_ms"] = round((perf_counter() - turn_start) * 1000, 3)
                turns.append(turn)
                break
            if execution_mode == "fixture":
                tool_messages = _fixture_tool_messages(tool_calls, fixture_data["tool_messages"])
            else:
                tool_messages = execute_tool_calls(tool_calls, str(tools_file), runtime["toolset"], str(task_out_dir))
            tool_rounds += 1
            messages.extend(tool_messages)
            all_tool_messages.extend(tool_messages)
            turn["tool_messages"] = tool_messages
            turn["latency_ms"] = round((perf_counter() - turn_start) * 1000, 3)
            turns.append(turn)
            snap_state = {
                "messages": messages, "tool_rounds": tool_rounds, "llm_calls": llm_calls,
                "turns": turns, "all_tool_messages": all_tool_messages,
                "final_answer": final_answer, "status": status,
                "terminal_error": terminal_error, "warnings": warnings,
                "current_sys_prompt": current_sys_prompt,
                "prompt_ptr": prompt_ptr,
                "prompt_series": prompt_series
            }
            snap_state = clean_undefined(snap_state)
            _dump_snapshot(task_out_dir, snap_state)

    run_single_question()

    if execution_mode == "integrated" and not is_batch:
        while True:
            print("\n===== 多轮对话输入，exit退出 =====")
            user_input = input("你的问题：").strip()

            if user_input == "switch_sys_next":
                prompt_ptr += 1
                if prompt_ptr >= len(prompt_series):
                    prompt_ptr = 0
                op_item = prompt_series[prompt_ptr]
                if op_item["type"] == "append":
                    current_sys_prompt = op_item["text"]
                elif op_item["type"] == "switch":
                    new_p = resolve_from_file(op_item["path"], input_base_path)
                    current_sys_prompt = read_text(new_p).strip()
                print(f"✅ 已切换至第{prompt_ptr+1}条预置系统提示模板")
                snap_state = {
                    "messages": messages, "tool_rounds": tool_rounds, "llm_calls": llm_calls,
                    "turns": turns, "all_tool_messages": all_tool_messages,
                    "final_answer": final_answer, "status": status,
                    "terminal_error": terminal_error, "warnings": warnings,
                    "current_sys_prompt": current_sys_prompt,
                    "prompt_ptr": prompt_ptr,
                    "prompt_series": prompt_series
                }
                snap_state = clean_undefined(snap_state)
                _dump_snapshot(task_out_dir, snap_state)
                continue

            if user_input.startswith("switch_sys_idx:"):
                try:
                    idx = int(user_input.split(":")[-1])
                    if 0 <= idx < len(prompt_series):
                        prompt_ptr = idx
                        op_item = prompt_series[prompt_ptr]
                        if op_item["type"] == "append":
                            current_sys_prompt = op_item["text"]
                        elif op_item["type"] == "switch":
                            new_p = resolve_from_file(op_item["path"], input_base_path)
                            current_sys_prompt = read_text(new_p).strip()
                        print(f"✅ 已指定切换至第{idx+1}条模板")
                        snap_state = {
                            "messages": messages, "tool_rounds": tool_rounds, "llm_calls": llm_calls,
                            "turns": turns, "all_tool_messages": all_tool_messages,
                            "final_answer": final_answer, "status": status,
                            "terminal_error": terminal_error, "warnings": warnings,
                            "current_sys_prompt": current_sys_prompt,
                            "prompt_ptr": prompt_ptr,
                            "prompt_series": prompt_series
                        }
                        snap_state = clean_undefined(snap_state)
                        _dump_snapshot(task_out_dir, snap_state)
                    else:
                        print("❌ 序号超出模板列表范围")
                except ValueError:
                    print("❌ 格式错误，正确格式：switch_sys_idx:数字")
                continue

            if user_input.startswith("add_sys:"):
                new_prompt_text = user_input[len("add_sys:"):].strip()
                if new_prompt_text:
                    prompt_series.append({
                        "type": "append",
                        "text": new_prompt_text
                    })
                    prompt_ptr = len(prompt_series) - 1
                    current_sys_prompt += (
                        "\n\n【新增系统要求】\n"
                        + new_prompt_text
                    )
                    if messages and messages[0].get("role") == "system":
                        messages[0]["content"] = current_sys_prompt
                    else:
                        messages.insert(
                            0,
                            {
                                "role": "system",
                                "content": current_sys_prompt
                            }
                        )
                    print("✅ 已新增自定义系统提示，并立即更新当前上下文")
                else:
                    print("❌ 追加内容不能为空")
                continue

            if user_input.strip().lower() == "compress":
                if execution_mode == "integrated" and model_file is not None:
                    messages = compact_chat_history(messages, str(model_file), keep_recent=0, threshold=1)
                    write_json(messages, task_out_dir / "messages.json")
                    print("✅ 对话历史已全部压缩为摘要，上下文已精简")
                continue

            if user_input.lower() == "exit":
                break
            if not user_input:
                continue
            messages.append({"role": "user", "content": user_input})
            run_single_question()
            snap_state = {
                "messages": messages, "tool_rounds": tool_rounds, "llm_calls": llm_calls,
                "turns": turns, "all_tool_messages": all_tool_messages,
                "final_answer": final_answer, "status": status,
                "terminal_error": terminal_error, "warnings": warnings,
                "current_sys_prompt": current_sys_prompt,
                "prompt_ptr": prompt_ptr,
                "prompt_series": prompt_series
            }
            _dump_snapshot(task_out_dir, snap_state)
    elif is_batch:
        print(f"批量任务自动跳过交互式多轮提问，仅执行单次用户请求")

    write_json(messages, task_out_dir / "messages.json")
    if execution_mode == "integrated":
        write_json(all_tool_messages, task_out_dir / "tool_messages.json")
    write_text(final_answer.strip() + "\n", task_out_dir / "final_answer.md")
    memory_save = {"requested": runtime["save_memory"], "status": "not_requested"}
    if status != "success" and runtime["save_memory"] != "none":
        memory_save = {"requested": runtime["save_memory"], "status": "skipped", "reason": status}
    trace = {
        "conversation_id": runtime["conversation_id"],
        "execution_mode": execution_mode,
        "status": status,
        "toolset": runtime["toolset"],
        "max_turns": runtime["max_turns"],
        "tool_rounds_used": tool_rounds,
        "llm_call_count": llm_calls,
        "turns": turns,
        "final_answer_path": "final_answer.md",
        "memory_save": memory_save,
        "warnings": warnings,
        "error": terminal_error,
    }
    write_json(trace, task_out_dir / "trace.json")
    saved_memory = None
    if execution_mode == "integrated" and runtime["save_memory"] != "none" and trace["status"] == "success":
        try:
            from b5_memory import save_memory
            saved_memory = save_memory(
                str(memory_file), runtime["conversation_id"], runtime["save_memory"],
                str(task_out_dir / "messages.json"), str(task_out_dir / "trace.json"),
                str(task_out_dir / "final_answer.md"), str(task_out_dir)
            )
            trace["memory_save"] = {"requested": runtime["save_memory"], "status": "success"}
        except Exception as exc:
            trace["memory_save"] = {"requested": runtime["save_memory"], "status": "error", "error": {"type": type(exc).__name__, "message": str(exc)}}
            trace["warnings"].append("memory save failed")
            if trace["status"] == "success":
                trace["status"] = "partial"
        write_json(trace, task_out_dir / "trace.json")
    result = {
        "conversation_id": runtime["conversation_id"],
        "execution_mode": execution_mode,
        "status": trace["status"],
        "final_answer": final_answer,
        "messages_path": str(task_out_dir / "messages.json"),
        "trace_path": str(task_out_dir / "trace.json"),
        "final_answer_path": str(task_out_dir / "final_answer.md"),
        "selected_memory": selected_memory,
        "saved_memory": saved_memory,
        "elapsed_ms": round((perf_counter() - started) * 1000, 3),
    }
    if execution_mode == "integrated":
        append_jsonl({
            "timestamp": now_iso(), "conversation_id": runtime["conversation_id"],
            "execution_mode": execution_mode, "status": trace["status"],
            "llm_mode": mode, "tool_rounds_used": tool_rounds,
            "llm_call_count": llm_calls, "elapsed_ms": result["elapsed_ms"]
        }, task_out_dir / "runtime_log.jsonl")
    return result

def run_batch_tasks(
    batch_input_path: str,
    tools_config: str | None,
    memory_config: str | None,
    model_config: str | None,
    root_outdir: str,
    llm_mode: str | None = None,
):
    root_dir = Path(root_outdir).resolve()
    root_dir.mkdir(parents=True, exist_ok=True)
    batch_file = Path(batch_input_path).resolve()
    batch_data = read_json(batch_file)
    if not isinstance(batch_data, dict) or "tasks" not in batch_data or not isinstance(batch_data["tasks"], list):
        raise ValueError("批量文件格式：{\"tasks\": [单任务runtime输入对象数组]}")
    task_list = batch_data["tasks"]
    total = len(task_list)
    print(f"===== 批量任务启动，共 {total} 个任务 =====")
    summary_log = root_dir / "batch_summary.jsonl"
    for idx, task_input in enumerate(task_list):
        conv_id = task_input["conversation_id"]
        task_subdir = root_dir / f"task_{conv_id}"
        task_record = {
            "batch_index": idx + 1,
            "total_tasks": total,
            "conversation_id": conv_id,
            "task_out_dir": str(task_subdir),
            "start_time": now_iso(),
            "status": "unknown",
            "error": None,
            "task_result": None
        }
        try:
            res = run_agent_single_task(
                task_input=task_input,
                input_base_path=batch_file.parent,
                tools_config=tools_config,
                memory_config=memory_config,
                model_config=model_config,
                task_out_dir=task_subdir,
                llm_mode=llm_mode,
                is_batch=True
            )
            task_record["status"] = res["status"]
            task_record["task_result"] = clean_undefined(res)
        except Exception as e:
            task_record["status"] = "failed"
            task_record["error"] = {"type": type(e).__name__, "msg": str(e)}
            print(f"任务 {conv_id} 执行失败：{e}")
        task_record["end_time"] = now_iso()
        append_jsonl(task_record, summary_log)
    print(f"\n===== 批量全部执行完成，汇总日志：{summary_log} =====")

def run_agent(
    input_path: str,
    tools_config: str | None,
    memory_config: str | None,
    model_config: str | None,
    outdir: str,
    llm_mode: str | None = None,
) -> dict:
    input_file = Path(input_path).resolve()
    single_input = read_json(input_file)
    out_dir = Path(outdir).resolve()
    return run_agent_single_task(
        task_input=single_input,
        input_base_path=input_file.parent,
        tools_config=tools_config,
        memory_config=memory_config,
        model_config=model_config,
        task_out_dir=out_dir,
        llm_mode=llm_mode
    )

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Agent Runtime：支持单任务 / 批量任务、断点续跑、多轮对话")
    parser.add_argument("--input", help="单任务runtime输入文件路径")
    parser.add_argument("--batch", help="批量任务JSON文件，格式{\"tasks\":[...]}")
    parser.add_argument("--tools_config")
    parser.add_argument("--memory_config")
    parser.add_argument("--model_config")
    parser.add_argument("--llm_mode", choices=["mock", "prompt_json"], default=None)
    parser.add_argument("--outdir", required=True, help="输出根目录（批量会自动生成子文件夹）")
    return parser

def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    out_dir_root = Path(args.outdir).resolve()
    try:
        if args.batch is not None:
            if args.input is not None:
                raise ValueError("批量模式不可同时指定--input，仅使用--batch")
            run_batch_tasks(
                batch_input_path=args.batch,
                tools_config=args.tools_config,
                memory_config=args.memory_config,
                model_config=args.model_config,
                root_outdir=str(out_dir_root),
                llm_mode=args.llm_mode
            )
        else:
            if args.input is None:
                raise ValueError("单任务模式必须指定--input")
            res = run_agent(
                input_path=args.input,
                tools_config=args.tools_config,
                memory_config=args.memory_config,
                model_config=args.model_config,
                outdir=str(out_dir_root),
                llm_mode=args.llm_mode
            )
            print(res["final_answer_path"])
        return 0
    except Exception as exc:
        traceback.print_exc()
        snap_path = out_dir_root / "runtime_snapshot.json"
        if snap_path.exists():
            print(f"程序异常中断，快照存在：{snap_path}", file=sys.stderr)
        print(f"fatal: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

if __name__ == "__main__":
    raise SystemExit(main())