#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
B4 测试用例生成器
"""

import json
from pathlib import Path

class B4TestGenerator:
    def __init__(self):
        self.test_cases = []
        self.counter = 0
    
    def _add_test(self, description, messages, expected_tool_count, category, difficulty="medium"):
        self.counter += 1
        self.test_cases.append({
            "id": f"test_{self.counter:04d}",
            "description": description,
            "category": category,
            "difficulty": difficulty,
            "messages": messages,
            "expected_tool_count": expected_tool_count,
        })
    
    def generate_all_tests(self):
        # Calculator测试 (12个)
        calc_tests = [
            ("简单加法", "计算 23 + 17"),
            ("复杂运算", "计算 (45 * 32) / 16 + 8"),
            ("带括号运算", "计算 ((15 + 20) * 3) - 45"),
            ("浮点数运算", "计算 3.14 * 2.5 + 1.2"),
            ("幂运算", "计算 2 ** 10"),
            ("取模运算", "计算 100 % 33"),
            ("混合运算", "计算 25 * 4 + 36 / 6 - 18"),
            ("大数运算", "计算 12345 * 67890 + 11111"),
            ("平均值计算", "计算 (23 + 45 + 67 + 89) / 4"),
            ("连乘计算", "计算 2*3*4*5*6"),
            ("带负数运算", "计算 -5 + 12 * -3"),
            ("科学计算", "计算 2^10 + 3^5 - 4^3"),
        ]
        for desc, query in calc_tests:
            self._add_test(
                "Calculator - " + desc,
                [{"role": "system", "content": "You are a helpful assistant with calculator tool."},
                 {"role": "user", "content": query}],
                1, "single_tool", "easy"
            )
        
        # FileReader测试 (8个)
        file_tests = [
            ("读取txt文件", "读取 docs/agent_intro.txt 文件内容"),
            ("读取md文件", "查看 README.md 的内容"),
            ("读取配置文件", "读取 configs/model.yaml"),
            ("读取代码文件", "读取 code/b1_agent_runtime.py"),
            ("读取中文文件", "读取 docs/中文文档.txt"),
            ("读取大文件", "读取 docs/large_file.txt 的前2000字符"),
            ("读取日志文件", "查看 logs/agent.log 的内容"),
            ("读取多个文件", "读取 docs/agent_intro.txt 和 docs/README.md"),
        ]
        for desc, query in file_tests:
            expected = 2 if "多个" in desc else 1
            self._add_test(
                "FileReader - " + desc,
                [{"role": "system", "content": "You are a helpful assistant with file reading capability."},
                 {"role": "user", "content": query}],
                expected, "single_tool", "easy"
            )
        
        # 多工具测试 (10个)
        multi_tests = [
            ("读取并计算", "读取 data/numbers.txt，然后计算所有数字的和", 2),
            ("搜索并读取", "搜索包含config的文件，然后读取第一个结果", 2),
            ("读取并搜索", "读取 docs/agent_intro.txt，搜索包含 tool 的内容", 2),
            ("搜索文件并统计", "搜索所有.md文件，然后统计总大小", 2),
            ("复杂分析", "搜索配置文件，读取第一个，然后计算文件大小", 3),
            ("读取CSV并分析", "读取 sales.csv 并进行统计分析", 2),
            ("完整流程", "搜索数据文件，读取CSV，统计分析，生成报告", 4),
            ("搜索并分析", "搜索所有.yaml文件，读取并对比内容", 3),
            ("读取并转换", "读取 data.txt，然后转换为JSON格式", 2),
            ("分析报告生成", "读取数据文件，计算统计值，生成分析报告", 3),
        ]
        for desc, query, count in multi_tests:
            self._add_test(
                "MultiTool - " + desc,
                [{"role": "system", "content": "You are a helpful assistant with multiple tools."},
                 {"role": "user", "content": query}],
                count, "multi_tool", "hard"
            )
        
        # 复杂场景 (7个)
        complex_tests = [
            ("数据分析专家", "读取 sales_data.csv，计算总销售额、平均值、最高值，生成分析报告", 5),
            ("文档处理专家", "搜索所有包含API的文档，读取并提取关键信息，汇总成摘要", 4),
            ("系统分析", "查找所有.yaml配置文件，读取并对比，输出差异报告", 5),
            ("代码分析", "搜索所有Python文件，读取主要代码，分析结构，生成文档", 5),
            ("综合任务", "读取配置文件，计算参数，搜索相关文档，生成执行计划", 5),
            ("研究任务", "搜索关于ReAct的资料，读取相关文档，总结核心概念", 4),
            ("项目分析", "分析项目结构，读取主要模块，生成项目文档", 5),
        ]
        for desc, query, count in complex_tests:
            self._add_test(
                "Complex - " + desc,
                [{"role": "system", "content": "You are an expert assistant capable of handling complex tasks."},
                 {"role": "user", "content": query}],
                count, "complex", "expert"
            )
        
        # 边界测试 (8个)
        edge_tests = [
            ("模糊查询1", "帮我看看文件", 1),
            ("模糊查询2", "算一下这个", 1),
            ("模糊查询3", "找找数据", 1),
            ("不完整指令1", "读取", 0),
            ("不完整指令2", "计算", 0),
            ("错误路径", "读取 /nonexistent/file.txt", 1),
            ("错误表达式", "计算 abc + def", 1),
            ("超长指令", "请帮我读取" + "数据" * 50 + "文件", 1),
        ]
        for desc, query, count in edge_tests:
            self._add_test(
                "Edge - " + desc,
                [{"role": "system", "content": "You are a helpful assistant."},
                 {"role": "user", "content": query}],
                count, "edge_case", "medium"
            )
        
        # 语言变体 (8个)
        lang_tests = [
            ("English Simple", "Calculate 25 * 4 + 36 / 6", 1),
            ("English File", "Read the file docs/agent_intro.txt", 1),
            ("中文简单", "计算 25 * 4 + 36 / 6", 1),
            ("中文文件", "读取 docs/agent_intro.txt 文件", 1),
            ("中英混合1", "读取 docs/agent_intro.txt and calculate the total", 2),
            ("中英混合2", "Search for config files 然后读取它们", 2),
            ("多种表达1", "Can you help me read the file?", 1),
            ("多种表达2", "Could you please calculate this?", 1),
        ]
        for desc, query, count in lang_tests:
            self._add_test(
                "Language - " + desc,
                [{"role": "system", "content": "You are a helpful assistant supporting multiple languages."},
                 {"role": "user", "content": query}],
                count, "language_variant", "medium"
            )
        
        return self.test_cases

def main():
    generator = B4TestGenerator()
    test_cases = generator.generate_all_tests()
    
    output_path = Path("../data/benchmark/benchmark_100_tests.json")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    
    with open(output_path, 'w', encoding='utf-8') as f:
        json.dump({
            "total_tests": len(test_cases),
            "test_cases": test_cases,
            "metadata": {
                "generated_at": "2026-07-14",
                "version": "1.0",
            }
        }, f, ensure_ascii=False, indent=2)
    
    print("生成了 " + str(len(test_cases)) + " 个测试用例")
    print("保存到: " + str(output_path))

if __name__ == "__main__":
    main()