#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
B4 基准测试运行器 - 对比Prompt注入和内置工具
"""

import json
import sys
import time
from pathlib import Path
from datetime import datetime
from typing import Dict, List, Any

from b4_local_agent_llm import generate_ai_message
from common.io_utils import read_json, write_json, ensure_dir
from common.path_utils import resolve_cli_path


class BenchmarkRunner:
    """基准测试运行器"""
    
    def __init__(self, model_config: str, tools_schema: str, 
                 mode: str = "mock", agent_mode: str = "react"):
        self.model_config = model_config
        self.tools_schema = read_json(resolve_cli_path(tools_schema))
        self.mode = mode
        self.agent_mode = agent_mode
        self.results = {
            "prompt_injection": [],
            "builtin_tools": []
        }
        self.summary = {
            "prompt_injection": {},
            "builtin_tools": {}
        }
    
    def run_single_test(self, test_case: Dict, method: str, iteration: int) -> Dict:
        """运行单个测试"""
        messages = test_case.get("messages", [])
        expected_count = test_case.get("expected_tool_count", 0)
        
        start_time = time.time()
        
        try:
            result = generate_ai_message(
                model_config=self.model_config,
                messages=messages,
                tools_schema=self.tools_schema,
                mode=self.mode,
                agent_mode=self.agent_mode,
                model_name="qwen_4b",
                tool_method=method,
                artifact_dir=None,
            )
            
            elapsed_ms = (time.time() - start_time) * 1000
            
            success = False
            tool_calls_count = 0
            
            if result['status'] == 'success':
                ai_message = result['ai_message']
                tool_calls = ai_message.get("tool_calls", [])
                tool_calls_count = len(tool_calls)
                success = tool_calls_count >= expected_count
            
            return {
                "success": success,
                "tool_calls_count": tool_calls_count,
                "expected_count": expected_count,
                "elapsed_ms": elapsed_ms,
                "status": result['status'],
                "error": result.get('error'),
                "test_id": test_case.get('id'),
                "description": test_case.get('description'),
                "category": test_case.get('category'),
                "difficulty": test_case.get('difficulty'),
                "iteration": iteration,
                "method": method,
            }
            
        except Exception as e:
            return {
                "success": False,
                "tool_calls_count": 0,
                "expected_count": expected_count,
                "elapsed_ms": (time.time() - start_time) * 1000,
                "status": "error",
                "error": str(e),
                "test_id": test_case.get('id'),
                "description": test_case.get('description'),
                "category": test_case.get('category'),
                "difficulty": test_case.get('difficulty'),
                "iteration": iteration,
                "method": method,
            }
    
    def run_benchmark(self, test_cases: List[Dict], iterations: int = 3):
        """运行完整基准测试"""
        
        sep = "=" * 80
        print(sep)
        print("开始基准测试")
        print(sep)
        print("测试用例数: " + str(len(test_cases)))
        print("每用例迭代: " + str(iterations))
        print("模式: " + self.mode)
        print("Agent模式: " + self.agent_mode)
        if self.mode == "mock":
            print("Mock模式: 使用模拟输出")
        else:
            print("真实模型模式: 调用本地LLM")
        print(sep)
        
        for idx, test_case in enumerate(test_cases):
            desc = test_case.get('description', 'Unknown')
            expected = test_case.get('expected_tool_count', 0)
            print("\n[" + str(idx+1) + "/" + str(len(test_cases)) + "] " + desc)
            print("期望工具数: " + str(expected))
            
            for method in ["prompt_injection", "builtin_tools"]:
                print("\n   方法: " + method)
                
                for i in range(iterations):
                    result = self.run_single_test(test_case, method, i+1)
                    self.results[method].append(result)
                    
                    icon = "OK" if result['success'] else "FAIL"
                    tc = result['tool_calls_count']
                    exp = result['expected_count']
                    ms = result['elapsed_ms']
                    print("      迭代 " + str(i+1) + ": " + icon + 
                          " 工具数=" + str(tc) + "/" + str(exp) + 
                          " 耗时=" + str(round(ms, 1)) + "ms")
        
        self._generate_summary()
    
    def _generate_summary(self):
        """生成测试摘要"""
        for method in ["prompt_injection", "builtin_tools"]:
            results = self.results[method]
            total = len(results)
            success = sum(1 for r in results if r['success'])
            success_rate = success / total * 100 if total > 0 else 0
            
            avg_tool_calls = sum(r['tool_calls_count'] for r in results) / total if total > 0 else 0
            avg_time = sum(r['elapsed_ms'] for r in results) / total if total > 0 else 0
            
            errors = [r for r in results if r.get('error')]
            
            self.summary[method] = {
                "total_tests": total,
                "success_count": success,
                "success_rate": success_rate,
                "avg_tool_calls": avg_tool_calls,
                "avg_time_ms": avg_time,
                "error_count": len(errors),
                "errors": errors[:10],
                "details": results
            }
    
    def print_report(self):
        """打印报告"""
        sep = "=" * 80
        print("\n" + sep)
        print("基准测试报告")
        print(sep)
        
        for method in ["prompt_injection", "builtin_tools"]:
            s = self.summary[method]
            print("\n" + method.upper())
            print("  总测试: " + str(s['total_tests']))
            print("  成功: " + str(s['success_count']))
            print("  成功率: " + str(round(s['success_rate'], 1)) + "%")
            print("  平均工具调用: " + str(round(s['avg_tool_calls'], 2)))
            print("  平均耗时: " + str(round(s['avg_time_ms'], 1)) + "ms")
            print("  错误数: " + str(s['error_count']))
        
        print("\n" + sep)
        print("对比分析")
        print(sep)
        
        pi = self.summary["prompt_injection"]
        bt = self.summary["builtin_tools"]
        
        if pi['total_tests'] > 0 and bt['total_tests'] > 0:
            success_diff = pi['success_rate'] - bt['success_rate']
            time_diff = pi['avg_time_ms'] - bt['avg_time_ms']
            
            print("\n成功率差异: " + str(round(success_diff, 1)) + "%")
            print("耗时差异: " + str(round(time_diff, 1)) + "ms")
            
            if success_diff > 5:
                print("Prompt注入方式成功率显著更高")
            elif success_diff < -5:
                print("内置工具方式成功率显著更高")
            else:
                print("两种方式成功率接近")
            
            if time_diff > 50:
                print("Prompt注入方式明显更慢")
            elif time_diff < -50:
                print("内置工具方式明显更慢")
            else:
                print("两种方式耗时接近")
    
    def save_results(self, output_dir: str):
        """保存结果"""
        outdir = Path(output_dir)
        ensure_dir(outdir)
        
        detailed_output = {
            "timestamp": datetime.now().isoformat(),
            "config": {
                "model_config": self.model_config,
                "mode": self.mode,
                "agent_mode": self.agent_mode,
            },
            "summary": self.summary,
            "all_results": self.results
        }
        
        write_json(detailed_output, outdir / "benchmark_results.json")
        
        csv_path = outdir / "benchmark_results.csv"
        with open(csv_path, 'w', encoding='utf-8') as f:
            f.write("test_id,method,success,tool_calls,expected,time_ms,category,difficulty\n")
            for method in ["prompt_injection", "builtin_tools"]:
                for r in self.results[method]:
                    f.write(r['test_id'] + "," + r['method'] + "," + str(r['success']) + ","
                           + str(r['tool_calls_count']) + "," + str(r['expected_count']) + ","
                           + str(round(r['elapsed_ms'], 1)) + "," + r.get('category','') + "," + r.get('difficulty','') + "\n")
        
        print("\n结果已保存到: " + str(outdir))
        print("  - benchmark_results.json (详细结果)")
        print("  - benchmark_results.csv (CSV格式)")