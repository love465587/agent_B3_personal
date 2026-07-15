from pathlib import Path
import json
from b3_tool_layer import get_tools_schema
from b4_local_agent_llm import generate_ai_message

PROJECT_ROOT = Path(__file__).parent
TOOLS_CONFIG = PROJECT_ROOT.parent / "configs" / "tools.yaml"
MODEL_CONFIG = PROJECT_ROOT.parent / "configs" / "model.yaml"
OUT_DIR = PROJECT_ROOT.parent / "outputs" / "B3_schema_compare"
TEST_MESSAGES = [
    {
        "role": "system",
        "content": "You are a local tool Agent, you need to call the corresponding tool according to the user's question"
    },
    {"role": "user", "content": "Calculate 123*45+9, read the content of docs/agent_intro.txt"}
]

SCHEMA_TYPES = {
    "brief": "Brief description: only tool name without parameter explanation",
    "normal": "Standard description: original format from tools.yaml",
    "detailed": "Detailed description: parameter usage, constraints and examples"
}

def generate_diff_schema():
    base_schema = get_tools_schema(str(TOOLS_CONFIG), "basic_tools", auto_parse_skill=True)
    schema_set = {}
    brief = []
    for item in base_schema:
        func = item["function"]
        brief.append({
            "type": "function",
            "function": {"name": func["name"], "description": func["name"]}
        })
    schema_set["brief"] = brief
    schema_set["normal"] = base_schema
    detailed = []
    for item in base_schema:
        func = item["function"]
        desc = f"{func['description']}; All parameters are required, strictly match data types, output structured results, do not fabricate parameters"
        func["description"] = desc
        detailed.append(item)
    schema_set["detailed"] = detailed
    OUT_DIR.mkdir(exist_ok=True, parents=True)
    for k, sch in schema_set.items():
        json.dump(sch, open(OUT_DIR / f"schema_{k}.json", "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    return schema_set

def calc_accuracy(schema_list: list[dict], target_tool_names: set) -> float:
    correct = 0
    total = len(schema_list)
    for msg in schema_list:
        calls = msg.get("tool_calls", [])
        call_names = {c["name"] for c in calls}
        if call_names == target_tool_names:
            correct += 1
    return round(correct / total * 100, 2) if total >0 else 0

def run_compare_experiment():
    schema_set = generate_diff_schema()
    exp_report = {}
    target_tools = {"calculator", "file_reader"}
    test_round = 5
    for schema_type, schema in schema_set.items():
        success_cnt = 0
        all_ai_msgs = []
        for i in range(test_round):
            res = generate_ai_message(
                model_config=str(MODEL_CONFIG),
                messages=TEST_MESSAGES,
                tools_schema=schema,
                mode="prompt_json",
                artifact_dir=str(OUT_DIR / f"exp_{schema_type}"),
                artifact_stem=f"round_{i}"
            )
            ai_msg = res["ai_message"]
            all_ai_msgs.append(ai_msg)
            call_names = {c["name"] for c in ai_msg.get("tool_calls", [])}
            if call_names == target_tools:
                success_cnt +=1
        acc = round(success_cnt / test_round *100,2)
        exp_report[schema_type] = {
            "schema_desc": SCHEMA_TYPES[schema_type],
            "test_rounds": test_round,
            "match_success": success_cnt,
            "accuracy_pct": acc
        }
    json.dump(exp_report, open(OUT_DIR / "schema_compare_report.json", "w", encoding="utf-8"), indent=2, ensure_ascii=False)
    print("===== Schema Description Accuracy Comparison Result =====")
    for k, v in exp_report.items():
        print(f"{k}({v['schema_desc']}) : Accuracy {v['accuracy_pct']}%")

if __name__ == "__main__":
    run_compare_experiment()