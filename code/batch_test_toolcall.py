from pathlib import Path
import json
from b3_tool_layer import execute_tool_calls, get_tools_schema

PROJECT_ROOT = Path(__file__).parent
TOOLS_CONFIG = PROJECT_ROOT.parent / "configs" / "tools.yaml"
OUT_DIR = PROJECT_ROOT.parent / "outputs" / "B3_batch_test"

BATCH_TOOL_CALLS = {
    "tool_calls": [
        {"id": "b_001", "name": "calculator", "args": {"expression": "100 * 20 + 5"}},
        {"id": "b_002", "name": "calculator", "args": {"expression": "100 * 20 + 5"}},
        {"id": "b_003", "name": "calculator", "args": {"expression": "100 * 20 + 5"}},
        {"id": "b_004", "name": "file_reader", "args": {"path": "docs/agent_intro.txt", "max_chars": 1000}},
        {"id": "b_005", "name": "file_reader", "args": {"path": "docs/not_exist.txt", "max_chars": 1000}},
        {"id": "b_006", "name": "calculator", "args": {}}
    ]
}

def run_batch_test():
    OUT_DIR.mkdir(exist_ok=True, parents=True)
    get_tools_schema(str(TOOLS_CONFIG), "basic_tools", str(OUT_DIR), auto_parse_skill=True)
    execute_tool_calls(
        tool_calls=BATCH_TOOL_CALLS["tool_calls"],
        tools_config=str(TOOLS_CONFIG),
        toolset="basic_tools",
        outdir=str(OUT_DIR),
        enable_cache=True,
        enable_retry=True
    )
    print(f"Batch test finished, output directory: {OUT_DIR}")
    print("- tools_schema.json")
    print("- tool_call_cache.jsonl")
    print("- tool_call_stats_report.json")
    print("- tool_call_log.jsonl")

if __name__ == "__main__":
    run_batch_test()
