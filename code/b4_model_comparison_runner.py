#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
B4 模型对比工具 - 比较不同系列模型的工具调用成功率与token使用量
基于 b4_model_comparison.py 扩展
"""

import json
import sys
import time
import re
from pathlib import Path
from datetime import datetime
from typing import Dict, List, Any, Optional
from dataclasses import dataclass, field

from b4_local_agent_llm import generate_ai_message, _load_model_config, _list_available_models
from common.io_utils import read_json, write_json, ensure_dir, append_jsonl
from common.logging_utils import now_iso
from common.path_utils import resolve_cli_path


@dataclass
class ModelTestResult:
    """单个测试结果"""
    model_name: str
    model_family: str
    model_size: str
    test_case: str
    test_id: str
    category: str
    difficulty: str
    iteration: int
    success: bool
    tool_calls_count: int
    expected_tool_count: int
    input_tokens: int
    output_tokens: int
    total_tokens: int
    generation_time_ms: float
    total_time_ms: float
    error: Optional[str] = None
    tool_method: str = "prompt_injection"


@dataclass
class ModelSummary:
    """模型汇总结果"""
    model_name: str
    model_family: str
    model_size: str
    total_tests: int
    success_count: int
    success_rate: float
    avg_tool_calls: float
    avg_input_tokens: float
    avg_output_tokens: float
    avg_total_tokens: float
    avg_generation_time_ms: float
    avg_total_time_ms: float
    token_per_second: float
    errors: list = field(default_factory=list)
    details: list = field(default_factory=list)
    # 按类别统计
    category_stats: dict = field(default_factory=dict)
    # 按难度统计
    difficulty_stats: dict = field(default_factory=dict)


def count_tokens_estimate(text: str) -> int:
    """
    估算token数量
    中文约1.5字符/token，英文约4字符/token
    """
    if not text:
        return 0
    chinese_chars = len(re.findall(r'[\u4e00-\u9fff]', text))
    other_chars = len(text) - chinese_chars
    return int(chinese_chars / 1.5 + other_chars / 4) + 1


def estimate_tokens_for_messages(messages: list) -> int:
    """估算消息的token数量"""
    total = 0
    for msg in messages:
        content = msg.get("content", "")
        if isinstance(content, str):
            total += count_tokens_estimate(content)
        tool_calls = msg.get("tool_calls", [])
        for tc in tool_calls:
            total += count_tokens_estimate(json.dumps(tc, ensure_ascii=False))
    return total


def run_model_test(
    model_config: str,
    model_name: str,
    test_cases: list,
    tools_schema: list,
    mode: str = "prompt_json",
    agent_mode: str = "react",
    tool_method: str = "prompt_injection",
    iterations: int = 2,
    output_dir: Optional[str] = None
) -> list:
    """
    运行单个模型的测试
    """
    results = []
    
    # 加载模型配置获取模型信息
    _, config = _load_model_config(model_config)
    models_config = config.get("models", {})
    model_info = models_config.get(model_name, {})
    model_family = model_info.get("family", "unknown")
    model_size = model_info.get("size", "unknown")
    
    print(f"\n{'='*70}")
    print(f"测试模型: {model_name} ({model_family} {model_size})")
    print(f"模式: {mode}, 迭代次数: {iterations}")
    print(f"{'='*70}")
    
    total_tests = len(test_cases)
    success_count = 0
    
    for idx, test_case in enumerate(test_cases):
        messages = test_case.get("messages", [])
        expected_tool_count = test_case.get("expected_tool_count", 0)
        description = test_case.get("description", "Unknown test")
        test_id = test_case.get("id", f"test_{idx:04d}")
        category = test_case.get("category", "unknown")
        difficulty = test_case.get("difficulty", "medium")
        
        # 估算输入token
        input_tokens_estimate = estimate_tokens_for_messages(messages)
        
        print(f"\n  [{idx+1}/{total_tests}] {description[:50]}...")
        print(f"     期望工具数: {expected_tool_count}, 输入token估算: {input_tokens_estimate}")
        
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
                    tool_method=tool_method,
                    artifact_dir=output_dir,
                    artifact_stem=f"{model_name}_{test_id}_{i}"
                )
                
                total_time_ms = (time.time() - start_time) * 1000
                
                if result['status'] == 'success':
                    ai_message = result['ai_message']
                    tool_calls = ai_message.get("tool_calls", [])
                    content = ai_message.get("content", "")
                    
                    # 计算输出token
                    output_tokens = count_tokens_estimate(content)
                    for tc in tool_calls:
                        output_tokens += count_tokens_estimate(json.dumps(tc, ensure_ascii=False))
                    
                    success = len(tool_calls) >= expected_tool_count
                    if success:
                        success_count += 1
                    
                    test_result = ModelTestResult(
                        model_name=model_name,
                        model_family=model_family,
                        model_size=model_size,
                        test_case=description,
                        test_id=test_id,
                        category=category,
                        difficulty=difficulty,
                        iteration=i + 1,
                        success=success,
                        tool_calls_count=len(tool_calls),
                        expected_tool_count=expected_tool_count,
                        input_tokens=input_tokens_estimate,
                        output_tokens=output_tokens,
                        total_tokens=input_tokens_estimate + output_tokens,
                        generation_time_ms=total_time_ms,
                        total_time_ms=total_time_ms,
                        error=None,
                        tool_method=tool_method
                    )
                    
                    status_icon = "✅" if success else "❌"
                    print(f"     迭代 {i+1}: {status_icon} 工具数={len(tool_calls)}/{expected_tool_count}, "
                          f"tokens={test_result.total_tokens}, 耗时={total_time_ms:.1f}ms")
                    
                else:
                    error_msg = result.get('error', {}).get('message', 'Unknown error')
                    test_result = ModelTestResult(
                        model_name=model_name,
                        model_family=model_family,
                        model_size=model_size,
                        test_case=description,
                        test_id=test_id,
                        category=category,
                        difficulty=difficulty,
                        iteration=i + 1,
                        success=False,
                        tool_calls_count=0,
                        expected_tool_count=expected_tool_count,
                        input_tokens=input_tokens_estimate,
                        output_tokens=0,
                        total_tokens=input_tokens_estimate,
                        generation_time_ms=total_time_ms,
                        total_time_ms=total_time_ms,
                        error=error_msg,
                        tool_method=tool_method
                    )
                    print(f"     迭代 {i+1}: ❌ 错误: {error_msg[:50]}")
                
                results.append(test_result)
                
            except Exception as e:
                test_result = ModelTestResult(
                    model_name=model_name,
                    model_family=model_family,
                    model_size=model_size,
                    test_case=description,
                    test_id=test_id,
                    category=category,
                    difficulty=difficulty,
                    iteration=i + 1,
                    success=False,
                    tool_calls_count=0,
                    expected_tool_count=expected_tool_count,
                    input_tokens=input_tokens_estimate,
                    output_tokens=0,
                    total_tokens=input_tokens_estimate,
                    generation_time_ms=0,
                    total_time_ms=0,
                    error=str(e),
                    tool_method=tool_method
                )
                results.append(test_result)
                print(f"     迭代 {i+1}: ❌ 异常: {str(e)[:50]}")
    
    # 打印该模型的统计
    rate = success_count / (total_tests * iterations) * 100 if total_tests * iterations > 0 else 0
    print(f"\n  📊 {model_name} 总成功率: {rate:.1f}% ({success_count}/{total_tests * iterations})")
    
    return results


def summarize_results(results: list) -> dict:
    """
    汇总测试结果，按模型分组
    """
    summaries = {}
    
    # 按模型分组
    model_groups = {}
    for r in results:
        key = r.model_name
        if key not in model_groups:
            model_groups[key] = []
        model_groups[key].append(r)
    
    for model_name, model_results in model_groups.items():
        total = len(model_results)
        success = sum(1 for r in model_results if r.success)
        success_rate = success / total * 100 if total > 0 else 0
        
        avg_tool_calls = sum(r.tool_calls_count for r in model_results) / total if total > 0 else 0
        avg_input_tokens = sum(r.input_tokens for r in model_results) / total if total > 0 else 0
        avg_output_tokens = sum(r.output_tokens for r in model_results) / total if total > 0 else 0
        avg_total_tokens = sum(r.total_tokens for r in model_results) / total if total > 0 else 0
        avg_gen_time = sum(r.generation_time_ms for r in model_results) / total if total > 0 else 0
        avg_total_time = sum(r.total_time_ms for r in model_results) / total if total > 0 else 0
        
        token_per_second = avg_total_tokens / (avg_total_time / 1000) if avg_total_time > 0 else 0
        
        errors = [r.error for r in model_results if r.error]
        
        # 按类别统计
        category_stats = {}
        for r in model_results:
            cat = r.category
            if cat not in category_stats:
                category_stats[cat] = {"total": 0, "success": 0}
            category_stats[cat]["total"] += 1
            if r.success:
                category_stats[cat]["success"] += 1
        
        # 按难度统计
        difficulty_stats = {}
        for r in model_results:
            diff = r.difficulty
            if diff not in difficulty_stats:
                difficulty_stats[diff] = {"total": 0, "success": 0}
            difficulty_stats[diff]["total"] += 1
            if r.success:
                difficulty_stats[diff]["success"] += 1
        
        summaries[model_name] = ModelSummary(
            model_name=model_name,
            model_family=model_results[0].model_family if model_results else "unknown",
            model_size=model_results[0].model_size if model_results else "unknown",
            total_tests=total,
            success_count=success,
            success_rate=success_rate,
            avg_tool_calls=avg_tool_calls,
            avg_input_tokens=avg_input_tokens,
            avg_output_tokens=avg_output_tokens,
            avg_total_tokens=avg_total_tokens,
            avg_generation_time_ms=avg_gen_time,
            avg_total_time_ms=avg_total_time,
            token_per_second=token_per_second,
            errors=errors[:10],
            details=[r.__dict__ for r in model_results],
            category_stats=category_stats,
            difficulty_stats=difficulty_stats
        )
    
    return summaries


def print_comparison_report(summaries: dict) -> None:
    """
    打印详细的对比报告
    """
    print("\n" + "=" * 90)
    print("📊 模型对比报告")
    print("=" * 90)
    
    # 按模型名称排序
    sorted_models = sorted(summaries.keys())
    
    # 打印表格头
    print(f"\n{'模型':<20} {'家族':<10} {'大小':<8} {'成功率':<10} {'工具数':<10} "
          f"{'输入Token':<12} {'输出Token':<12} {'总Token':<12} {'Token/s':<10} {'耗时(ms)':<10}")
    print("-" * 130)
    
    for model_name in sorted_models:
        s = summaries[model_name]
        print(f"{model_name:<20} {s.model_family:<10} {s.model_size:<8} "
              f"{s.success_rate:>6.1f}%    {s.avg_tool_calls:>6.2f}     "
              f"{s.avg_input_tokens:>10.0f}  {s.avg_output_tokens:>10.0f}  "
              f"{s.avg_total_tokens:>10.0f}  {s.token_per_second:>8.1f}   {s.avg_generation_time_ms:>8.1f}")
    
    print("-" * 130)
    
    # 找出最佳模型
    if sorted_models:
        best_success = max(summaries.values(), key=lambda x: x.success_rate)
        best_speed = max(summaries.values(), key=lambda x: x.token_per_second)
        best_tokens = min(summaries.values(), key=lambda x: x.avg_total_tokens)
        
        print("\n🏆 最佳表现:")
        print(f"  最高成功率: {best_success.model_name} ({best_success.success_rate:.1f}%)")
        print(f"  最快速度: {best_speed.model_name} ({best_speed.token_per_second:.1f} tokens/s)")
        print(f"  最少Token: {best_tokens.model_name} ({best_tokens.avg_total_tokens:.0f} tokens)")
    
    # 按类别详细分析
    print("\n" + "=" * 90)
    print("📈 按类别详细分析")
    print("=" * 90)
    
    categories = ["single_tool", "multi_tool", "complex", "edge_case", "language_variant"]
    cat_names = {
        "single_tool": "单工具",
        "multi_tool": "多工具",
        "complex": "复杂场景",
        "edge_case": "边界情况",
        "language_variant": "语言变体"
    }
    
    print(f"\n{'类别':<15}", end="")
    for model_name in sorted_models:
        print(f"{model_name:<20}", end="")
    print()
    print("-" * (15 + 20 * len(sorted_models)))
    
    for cat in categories:
        if cat not in cat_names:
            continue
        print(f"{cat_names[cat]:<15}", end="")
        for model_name in sorted_models:
            s = summaries[model_name]
            stats = s.category_stats.get(cat, {"total": 0, "success": 0})
            rate = stats["success"] / stats["total"] * 100 if stats["total"] > 0 else 0
            print(f"{rate:>6.1f}% ({stats['success']}/{stats['total']})".ljust(20), end="")
        print()
    
    # 按难度分析
    print("\n" + "=" * 90)
    print("📊 按难度分析")
    print("=" * 90)
    
    difficulties = ["easy", "medium", "hard", "expert"]
    diff_names = {
        "easy": "简单",
        "medium": "中等",
        "hard": "困难",
        "expert": "专家级"
    }
    
    print(f"\n{'难度':<15}", end="")
    for model_name in sorted_models:
        print(f"{model_name:<20}", end="")
    print()
    print("-" * (15 + 20 * len(sorted_models)))
    
    for diff in difficulties:
        if diff not in diff_names:
            continue
        print(f"{diff_names[diff]:<15}", end="")
        for model_name in sorted_models:
            s = summaries[model_name]
            stats = s.difficulty_stats.get(diff, {"total": 0, "success": 0})
            rate = stats["success"] / stats["total"] * 100 if stats["total"] > 0 else 0
            print(f"{rate:>6.1f}% ({stats['success']}/{stats['total']})".ljust(20), end="")
        print()
    
    # Token效率对比
    print("\n" + "=" * 90)
    print("💡 Token效率对比")
    print("=" * 90)
    
    print(f"\n{'模型':<20} {'平均Token/成功用例':<20} {'Token速度':<15} {'效率评分':<10}")
    print("-" * 70)
    
    for model_name in sorted_models:
        s = summaries[model_name]
        # 效率评分 = 成功率 / (平均token数 / 1000)
        efficiency = s.success_rate / (s.avg_total_tokens / 1000) if s.avg_total_tokens > 0 else 0
        print(f"{model_name:<20} {s.avg_total_tokens:<20.0f} {s.token_per_second:<15.1f} {efficiency:<10.2f}")
    
    print("\n" + "=" * 90)
    print("📋 总结建议")
    print("=" * 90)
    
    # 根据结果给出建议
    if len(sorted_models) >= 2:
        m1 = summaries[sorted_models[0]]
        m2 = summaries[sorted_models[1]]
        
        print(f"\n对比 {sorted_models[0]} vs {sorted_models[1]}:")
        
        if m1.success_rate > m2.success_rate:
            print(f"  ✅ {sorted_models[0]} 成功率更高 ({m1.success_rate:.1f}% vs {m2.success_rate:.1f}%)")
        else:
            print(f"  ✅ {sorted_models[1]} 成功率更高 ({m2.success_rate:.1f}% vs {m1.success_rate:.1f}%)")
        
        if m1.token_per_second > m2.token_per_second:
            print(f"  ⚡ {sorted_models[0]} 速度更快 ({m1.token_per_second:.1f} vs {m2.token_per_second:.1f} tokens/s)")
        else:
            print(f"  ⚡ {sorted_models[1]} 速度更快 ({m2.token_per_second:.1f} vs {m1.token_per_second:.1f} tokens/s)")
        
        if m1.avg_total_tokens < m2.avg_total_tokens:
            print(f"  💰 {sorted_models[0]} 更节省Token ({m1.avg_total_tokens:.0f} vs {m2.avg_total_tokens:.0f})")
        else:
            print(f"  💰 {sorted_models[1]} 更节省Token ({m2.avg_total_tokens:.0f} vs {m1.avg_total_tokens:.0f})")


def run_model_comparison(
    model_config: str,
    test_cases: list,
    tools_schema: list,
    model_names: list,
    mode: str = "prompt_json",
    agent_mode: str = "react",
    tool_method: str = "prompt_injection",
    iterations: int = 2,
    output_dir: Optional[str] = None
) -> dict:
    """
    运行模型对比测试
    """
    all_results = []
    
    for model_name in model_names:
        results = run_model_test(
            model_config=model_config,
            model_name=model_name,
            test_cases=test_cases,
            tools_schema=tools_schema,
            mode=mode,
            agent_mode=agent_mode,
            tool_method=tool_method,
            iterations=iterations,
            output_dir=output_dir
        )
        all_results.extend(results)
    
    summaries = summarize_results(all_results)
    
    return {
        "summaries": summaries,
        "all_results": all_results,
        "timestamp": now_iso(),
        "config": {
            "mode": mode,
            "agent_mode": agent_mode,
            "tool_method": tool_method,
            "iterations": iterations,
            "models": model_names
        }
    }


def main():
    """主函数"""
    import argparse
    
    parser = argparse.ArgumentParser(
        description="B4 模型对比工具 - 比较不同系列模型的工具调用能力"
    )
    parser.add_argument("--model_config", default="../configs/model.yaml")
    parser.add_argument("--tools_schema", default="../data/messages/tools_schema_basic.json")
    parser.add_argument("--benchmark_input", default="../data/benchmark/benchmark_100_tests.json")
    parser.add_argument("--mode", choices=["mock", "prompt_json"], default="prompt_json")
    parser.add_argument("--agent_mode", choices=["react", "plan_execute"], default="react")
    parser.add_argument("--tool_method", choices=["prompt_injection", "builtin_tools"], default="prompt_injection")
    parser.add_argument("--models", default=None,
                        help="逗号分隔的模型名称列表，如: qwen_4b,qwen_1.5b")
    parser.add_argument("--iterations", type=int, default=2,
                        help="每个用例的迭代次数")
    parser.add_argument("--outdir", default="../outputs/B4_model_comparison")
    parser.add_argument("--list_models", action="store_true",
                        help="列出所有可用模型")
    
    args = parser.parse_args()
    
    try:
        outdir = resolve_cli_path(args.outdir)
        ensure_dir(outdir)
        
        # 列出模型
        if args.list_models:
            _, config = _load_model_config(args.model_config)
            models = _list_available_models(config)
            print("\n📋 可用模型:")
            print("-" * 60)
            for model in models:
                name = model.get('name', 'unknown')
                desc = model.get('description', '')
                caps = ", ".join(model.get('capabilities', []))
                print(f"  {name}: {desc}")
                if caps:
                    print(f"    能力: {caps}")
            return 0
        
        # 加载测试用例
        benchmark_path = resolve_cli_path(args.benchmark_input)
        if not benchmark_path.exists():
            print(f"❌ 错误: 测试用例文件不存在: {benchmark_path}")
            print("请先运行: python b4_test_generator.py")
            return 1
        
        benchmark_data = read_json(benchmark_path)
        test_cases = benchmark_data.get("test_cases", [])
        
        if not test_cases:
            print("❌ 错误: 没有找到测试用例")
            return 1
        
        # 获取模型列表
        if args.models:
            model_names = [m.strip() for m in args.models.split(",")]
        else:
            # 默认使用 qwen_4b 和 qwen_1.5b
            _, config = _load_model_config(args.model_config)
            models = _list_available_models(config)
            model_names = [m['name'] for m in models if m['name'] in ['qwen_4b', 'qwen_1.5b', 'qwen_4b_fast']]
            if not model_names:
                model_names = ["qwen_4b", "qwen_1.5b"]
        
        tools_schema = read_json(resolve_cli_path(args.tools_schema))
        
        print("=" * 80)
        print("🚀 模型对比测试")
        print("=" * 80)
        print(f"测试用例数: {len(test_cases)}")
        print(f"模型数: {len(model_names)}")
        print(f"迭代次数: {args.iterations}")
        print(f"模式: {args.mode}")
        print(f"工具方法: {args.tool_method}")
        print("=" * 80)
        
        # 运行对比
        comparison_result = run_model_comparison(
            model_config=args.model_config,
            test_cases=test_cases,
            tools_schema=tools_schema,
            model_names=model_names,
            mode=args.mode,
            agent_mode=args.agent_mode,
            tool_method=args.tool_method,
            iterations=args.iterations,
            output_dir=str(outdir)
        )
        
        # 保存结果
        output = {
            "timestamp": comparison_result["timestamp"],
            "config": comparison_result["config"],
            "summaries": {
                name: {
                    "model_name": s.model_name,
                    "model_family": s.model_family,
                    "model_size": s.model_size,
                    "total_tests": s.total_tests,
                    "success_count": s.success_count,
                    "success_rate": s.success_rate,
                    "avg_tool_calls": s.avg_tool_calls,
                    "avg_input_tokens": s.avg_input_tokens,
                    "avg_output_tokens": s.avg_output_tokens,
                    "avg_total_tokens": s.avg_total_tokens,
                    "avg_generation_time_ms": s.avg_generation_time_ms,
                    "avg_total_time_ms": s.avg_total_time_ms,
                    "token_per_second": s.token_per_second,
                    "category_stats": s.category_stats,
                    "difficulty_stats": s.difficulty_stats,
                    "errors": s.errors[:5],
                }
                for name, s in comparison_result["summaries"].items()
            },
            "all_results": [
                {
                    "model_name": r.model_name,
                    "test_id": r.test_id,
                    "test_case": r.test_case,
                    "category": r.category,
                    "difficulty": r.difficulty,
                    "iteration": r.iteration,
                    "success": r.success,
                    "tool_calls_count": r.tool_calls_count,
                    "expected_tool_count": r.expected_tool_count,
                    "input_tokens": r.input_tokens,
                    "output_tokens": r.output_tokens,
                    "total_tokens": r.total_tokens,
                    "generation_time_ms": r.generation_time_ms,
                    "total_time_ms": r.total_time_ms,
                    "error": r.error,
                }
                for r in comparison_result["all_results"]
            ]
        }
        
        write_json(output, outdir / "model_comparison_results.json")
        
        # 打印报告
        print_comparison_report(comparison_result["summaries"])
        
        print(f"\n📁 详细结果已保存至: {outdir / 'model_comparison_results.json'}")
        return 0
        
    except Exception as exc:
        print(f"❌ fatal: {type(exc).__name__}: {exc}", file=sys.stderr)
        import traceback
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    raise SystemExit(main())