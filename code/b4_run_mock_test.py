#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Mock模式快速测试 - 不需要GPU
"""

import sys
import time
from pathlib import Path
from b4_local_agent_llm import generate_ai_message
from common.io_utils import read_json, resolve_cli_path

def main():
    先确保测 #
    benchmark_input = "../data/benchmark/benchmark_100_tests.json"
    
    if not Path(benchmark_input).exists():
        print("❌ 测试用例文件不存在，请先运行: python b4_test_generator.py")
        sys.exit(1)
    
    model_config = "../configs/model.yaml"
    tools_schema = "../data/messages/tools_schema_basic.json"
    
    benchmark_data = read_json(resolve_cli_path(benchmark_input))
    test_cases = benchmark_data.get("test_cases", [])[:20]
    tools = read_json(resolve_cli_path(tools_schema))
    
    print("=" * 60)
    print("🎭 Mock模式快速测试")
    print("=" * 60)
    print(f"测试用例数: {len(test_cases)}")
    print("=" * 60)
    
    results = {}
    
    for method in ["prompt_injection", "builtin_tools"]:
        print(f"\n🔧 测试方法: {method.upper()}")
        results[method] = {"success": 0, "total": 0}
        
        for idx, test_case in enumerate(test_cases):
            messages = test_case.get("messages", [])
            expected = test_case.get("expected_tool_count", 0)
            desc = test_case.get("description", f"Test_{idx}")[:30]
            
            result = generate_ai_message(
                model_config=model_config,
                messages=messages,
                tools_schema=tools,
                mode="mock",
                agent_mode="react",
                model_name="qwen_4b",
                tool_method=method,
                artifact_dir=None,
            )
            
            success = False
            tool_count = 0
            if result['status'] == 'success':
                ai_msg = result['ai_message']
                tool_count = len(ai_msg.get("tool_calls", []))
                success = tool_count >= expected
            
            if success:
                results[method]["success"] += 1
            results[method]["total"] += 1
            
            icon = "✅" if success else "❌"
            print(f"  [{idx+1:2d}] {icon} {desc}... 工具={tool_count}/{expected}")
    
    # 打印结果
    print("\n" + "=" * 60)
    print("📊 测试结果汇总")
    print("=" * 60)
    
    for method in ["prompt_injection", "builtin_tools"]:
        r = results[method]
        rate = r["success"] / r["total"] * 100 if r["total"] > 0 else 0
        print(f"\n{method.upper()}:")
        print(f"  成功: {r['success']}/{r['total']}")
        print(f"  成功率: {rate:.1f}%")

if __name__ == "__main__":
    main()
