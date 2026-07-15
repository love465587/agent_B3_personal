#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
运行真实模型基准测试
"""

import sys
from pathlib import Path
from b4_benchmark_runner import BenchmarkRunner
from common.io_utils import read_json
from common.path_utils import resolve_cli_path

def main():
    model_config = "../configs/model.yaml"
    tools_schema = "../data/messages/tools_schema_basic.json"
    benchmark_input = "../data/benchmark/benchmark_100_tests.json"
    output_dir = "../outputs/B4_benchmark_real"
    
    if not Path(benchmark_input).exists():
        print("错误: 测试用例文件不存在: " + benchmark_input)
        print("请先运行: python b4_test_generator.py")
        sys.exit(1)
    
    benchmark_data = read_json(resolve_cli_path(benchmark_input))
    test_cases = benchmark_data.get("test_cases", [])
    
    if not test_cases:
        print("错误: 没有找到测试用例")
        sys.exit(1)
    
    print("加载了 " + str(len(test_cases)) + " 个测试用例")
    print("使用真实模型: Qwen3.5-4B")
    
    runner = BenchmarkRunner(
        model_config=model_config,
        tools_schema=tools_schema,
        mode="prompt_json",
        agent_mode="react"
    )
    
    runner.run_benchmark(test_cases, iterations=3)
    runner.print_report()
    runner.save_results(output_dir)

if __name__ == "__main__":
    main()