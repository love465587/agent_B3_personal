#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
B4 模型对比工具
位置: /root/siton-tmp/assignment_B/agent/code/b4_model_comparison.py
功能: 比较不同系列模型的工具调用成功率与token使用量
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

# 添加 code 目录到路径
CODE_DIR = Path(__file__).parent
sys.path.insert(0, str(CODE_DIR))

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
    iteration: int
    success: bool
    tool_calls_count: int
    expected_tool_count: int
    input_tokens: int
    output_tokens: int
    total_tokens: int
    generation_time_ms: float
    parse_time_ms: float
    total_time_ms: float
    error: Optional[str] = None
    raw_output_preview: str = ""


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
    errors: list[str] = field(default_factory=list)
    details: list[dict] = field(default_factory=list)


def count_tokens(text: str, tokenizer: Any = None) -> int:
    """
    计算token数量
    如果提供了tokenizer，使用tokenizer计算；否则使用简单估算
    """
    if tokenizer is not None:
        try:
            return len(tokenizer.encode(text))
        except:
            pass
    # 简单估算：中文约1.5字符/token，英文约4字符/token
    chinese_chars = len(re.findall(r'[\u4e00-\u9fff]', text))
    other_chars = len(text) - chinese_chars
    return int(chinese_chars / 1.5 + other_chars / 4) + 1


def estimate_tokens_for_messages(messages: list[dict]) -> int:
    """估算消息的token数量"""
    total = 0
    for msg in messages:
        content = msg.get("content", "")
        if isinstance(content, str):
            total += count_tokens(content)
        # 工具调用也计入
        tool_calls = msg.get("tool_calls", [])
        for tc in tool_calls:
            total += count_tokens(json.dumps(tc, ensure_ascii=False))
    return total


def run_model_test(
    model_config: str,
    model_name: str,
    test_cases: list[dict],
    tools_schema: list[dict],
    mode: str = "mock",
    agent_mode: str = "react",
    tool_method: str = "prompt_injection",
    iterations: int = 3,
    output_dir: Optional[str] = None
) -> list[ModelTestResult]:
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
    
    print(f"\n{'='*60}")
    print(f"测试模型: {model_name} ({model_family} {model_size})")
    print(f"模式: {mode}")
    print(f"迭代次数: {iterations}")
    print(f"{'='*60}")
    
    for test_case in test_cases:
        messages = test_case.get("messages", [])
        expected_tool_count = test_case.get("expected_tool_count", 0)
        description = test_case.get("description", "Unknown test")
        
        # 估算输入token
        input_tokens_estimate = estimate_tokens_for_messages(messages)
        
        print(f"\n  📝 {description}")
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
                    artifact_stem=f"{model_name}_{i}"
                )
                
                total_time_ms = (time.time() - start_time) * 1000
                
                if result['status'] == 'success':
                    ai_message = result['ai_message']
                    tool_calls = ai_message.get("tool_calls", [])
                    content = ai_message.get("content", "")
                    
                    # 计算输出token
                    output_tokens = count_tokens(content)
                    for tc in tool_calls:
                        output_tokens += count_tokens(json.dumps(tc, ensure_ascii=False))
                    
                    success = len(tool_calls) >= expected_tool_count
                    
                    test_result = ModelTestResult(
                        model_name=model_name,
                        model_family=model_family,
                        model_size=model_size,
                        test_case=description,
                        iteration=i + 1,
                        success=success,
                        tool_calls_count=len(tool_calls),
                        expected_tool_count=expected_tool_count,
                        input_tokens=input_tokens_estimate,
                        output_tokens=output_tokens,
                        total_tokens=input_tokens_estimate + output_tokens,
                        generation_time_ms=total_time_ms,
                        parse_time_ms=0,
                        total_time_ms=total_time_ms,
                        error=None,
                        raw_output_preview=result.get('raw_text', '')[:200]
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
                        iteration=i + 1,
                        success=False,
                        tool_calls_count=0,
                        expected_tool_count=expected_tool_count,
                        input_tokens=input_tokens_estimate,
                        output_tokens=0,
                        total_tokens=input_tokens_estimate,
                        generation_time_ms=total_time_ms,
                        parse_time_ms=0,
                        total_time_ms=total_time_ms,
                        error=error_msg
                    )
                    print(f"     迭代 {i+1}: ❌ 错误: {error_msg[:50]}")
                
                results.append(test_result)
                
            except Exception as e:
                test_result = ModelTestResult(
                    model_name=model_name,
                    model_family=model_family,
                    model_size=model_size,
                    test_case=description,
                    iteration=i + 1,
                    success=False,
                    tool_calls_count=0,
                    expected_tool_count=expected_tool_count,
                    input_tokens=input_tokens_estimate,
                    output_tokens=0,
                    total_tokens=input_tokens_estimate,
                    generation_time_ms=0,
                    parse_time_ms=0,
                    total_time_ms=0,
                    error=str(e)
                )
                results.append(test_result)
                print(f"     迭代 {i+1}: ❌ 异常: {str(e)[:50]}")
    
    return results


def summarize_results(results: list[ModelTestResult]) -> dict[str, ModelSummary]:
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
        
        # token/秒
        token_per_second = avg_total_tokens / (avg_total_time / 1000) if avg_total_time > 0 else 0
        
        errors = [r.error for r in model_results if r.error]
        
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
            details=[r.__dict__ for r in model_results]
        )
    
    return summaries


def print_comparison_report(summaries: dict[str, ModelSummary]) -> None:
    """
    打印对比报告
    """
    print("\n" + "=" * 90)
    print("📊 模型对比报告")
    print("=" * 90)
    
    # 按模型名称排序
    sorted_models = sorted(summaries.keys())
    
    # 打印表格头
    print(f"\n{'模型':<20} {'家族':<10} {'大小':<8} {'成功率':<10} {'工具数':<10} {'输入Token':<12} {'输出Token':<12} {'总Token':<12} {'Token/s':<10} {'耗时(ms)':<10}")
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
    
    # 按系列分组统计
    print("\n📈 按系列分组统计:")
    family_stats = {}
    for s in summaries.values():
        if s.model_family not in family_stats:
            family_stats[s.model_family] = []
        family_stats[s.model_family].append(s)
    
    for family, stats in family_stats.items():
        avg_success = sum(s.success_rate for s in stats) / len(stats)
        avg_tokens = sum(s.avg_total_tokens for s in stats) / len(stats)
        avg_speed = sum(s.token_per_second for s in stats) / len(stats)
        print(f"  {family}: 平均成功率={avg_success:.1f}%, 平均Token={avg_tokens:.0f}, 平均速度={avg_speed:.1f} tokens/s")


def run_model_comparison(
    model_config: str,
    test_cases: list[dict],
    tools_schema: list[dict],
    model_names: list[str],
    mode: str = "mock",
    agent_mode: str = "react",
    tool_method: str = "prompt_injection",
    iterations: int = 3,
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


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="B4 模型对比工具 - 比较不同系列模型的工具调用能力"
    )
    parser.add_argument("--model_config", required=True)
    parser.add_argument("--tools_schema", required=True)
    parser.add_argument("--mode", choices=["mock", "prompt_json"], default="mock")
    parser.add_argument("--agent_mode", choices=["react", "plan_execute"], default="react")
    parser.add_argument("--tool_method", choices=["prompt_injection", "builtin_tools"], default="prompt_injection")
    parser.add_argument("--models", default=None,
                        help="逗号分隔的模型名称列表，如: qwen_4b,qwen_4b_fast")
    parser.add_argument("--benchmark_input", required=True,
                        help="测试用例JSON文件")
    parser.add_argument("--iterations", type=int, default=3,
                        help="每个用例的迭代次数")
    parser.add_argument("--outdir", required=True)
    parser.add_argument("--list_models", action="store_true",
                        help="列出所有可用模型")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    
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
        benchmark_data = read_json(resolve_cli_path(args.benchmark_input))
        test_cases = benchmark_data.get("test_cases", [])
        
        if not test_cases:
            print("❌ 错误: 没有找到测试用例", file=sys.stderr)
            return 1
        
        # 获取模型列表
        if args.models:
            model_names = [m.strip() for m in args.models.split(",")]
        else:
            # 默认使用所有可用模型
            _, config = _load_model_config(args.model_config)
            models = _list_available_models(config)
            model_names = [m['name'] for m in models if m['name'] != 'default']
            if not model_names:
                model_names = ["qwen_4b"]
        
        tools_schema = read_json(resolve_cli_path(args.tools_schema))
        
        print("=" * 80)
        print("🚀 模型对比测试")
        print("=" * 80)
        print(f"测试用例数: {len(test_cases)}")
        print(f"模型数: {len(model_names)}")
        print(f"迭代次数: {args.iterations}")
        print(f"模式: {args.mode}")
        print("=" * 80)
        
        # 运行对比
        comparison_result = run_model_comparison(
            model_config=str(resolve_cli_path(args.model_config)),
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
                    "errors": s.errors,
                }
                for name, s in comparison_result["summaries"].items()
            },
            "all_results": [
                {
                    "model_name": r.model_name,
                    "test_case": r.test_case,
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