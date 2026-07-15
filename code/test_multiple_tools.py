#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
B4 多工具调用功能测试脚本
位置: /root/siton-tmp/assignment_B/agent/code/test_multiple_tools.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

# 添加 code 目录到 Python 路径
CODE_DIR = Path(__file__).parent
sys.path.insert(0, str(CODE_DIR))

# 项目根目录 - code 的父目录 (agent/)
PROJECT_ROOT = Path(__file__).parent.parent

from b4_local_agent_llm import generate_ai_message
from common.io_utils import read_json, ensure_dir


def print_separator(char="=", length=60):
    """打印分隔线"""
    print(char * length)


def test_mock_multiple_tools():
    """测试 Mock 模式生成多个 tool_calls"""
    
    model_config = PROJECT_ROOT / "configs/model.yaml"
    tools_schema_path = PROJECT_ROOT / "data/messages/tools_schema_basic.json"
    messages_path = PROJECT_ROOT / "data/messages/messages_multiple_tools.json"
    outdir = PROJECT_ROOT / "outputs/B4_llm/mock_multiple_tools_test"
    
    ensure_dir(outdir)
    
    print_separator()
    print("B4 Mock 多工具调用测试")
    print_separator()
    print(f"项目根目录: {PROJECT_ROOT}")
    print(f"输入文件: {messages_path}")
    print(f"输出目录: {outdir}")
    print_separator()
    
    if not messages_path.exists():
        print(f"❌ 错误: 输入文件不存在: {messages_path}")
        print("请先创建 data/messages/messages_multiple_tools.json")
        return None
    
    messages = read_json(messages_path)
    tools_schema = read_json(tools_schema_path)
    
    print("\n输入 messages:")
    for msg in messages:
        role = msg.get("role", "unknown")
        content = msg.get("content", "")[:80]
        print(f"  [{role}] {content}...")
    
    print("\n" + "-" * 40)
    print("调用 B4 generate_ai_message (mock 模式)...")
    print("-" * 40)
    
    result = generate_ai_message(
        model_config=str(model_config),
        messages=messages,
        tools_schema=tools_schema,
        mode="mock",
        artifact_dir=str(outdir),
        artifact_stem="mock"
    )
    
    print(f"\n✅ 状态: {result['status']}")
    
    if result['status'] == 'success':
        ai_msg = result['ai_message']
        tool_calls = ai_msg.get('tool_calls', [])
        content = ai_msg.get('content', '')
        
        print(f"\n生成的 AIMessage:")
        print(f"  content: {content[:200] if content else '(空)'}")
        print(f"  tool_calls 数量: {len(tool_calls)}")
        
        for idx, tc in enumerate(tool_calls):
            print(f"\n  工具调用 [{idx+1}]:")
            print(f"    name: {tc.get('name')}")
            print(f"    id: {tc.get('id')}")
            print(f"    args: {json.dumps(tc.get('args', {}), ensure_ascii=False, indent=4)}")
    else:
        print(f"❌ 错误: {result.get('error', 'Unknown error')}")
    
    print_separator()
    print(f"输出文件保存在: {outdir}")
    print("  - mock_ai_message.json")
    print("  - mock_raw_model_output.json")
    print("  - llm_run_log.jsonl")
    print_separator()
    
    return result


def test_real_multiple_tools():
    """测试真实模型生成多个 tool_calls"""
    
    model_config = PROJECT_ROOT / "configs/model.yaml"
    tools_schema_path = PROJECT_ROOT / "data/messages/tools_schema_basic.json"
    messages_path = PROJECT_ROOT / "data/messages/messages_multiple_tools.json"
    outdir = PROJECT_ROOT / "outputs/B4_llm/real_multiple_tools_test"
    
    ensure_dir(outdir)
    
    print_separator()
    print("B4 真实模型多工具调用测试 (prompt_json 模式)")
    print_separator()
    print(f"项目根目录: {PROJECT_ROOT}")
    print(f"Model config: {model_config}")
    print(f"Messages: {messages_path}")
    print(f"Tools schema: {tools_schema_path}")
    print(f"Output dir: {outdir}")
    print_separator()
    
    if not messages_path.exists():
        print(f"❌ 错误: 输入文件不存在: {messages_path}")
        return None
    
    if not model_config.exists():
        print(f"❌ 错误: 模型配置文件不存在: {model_config}")
        return None
    
    messages = read_json(messages_path)
    tools_schema = read_json(tools_schema_path)
    
    print("\n输入 messages:")
    for msg in messages:
        role = msg.get("role", "unknown")
        content = msg.get("content", "")[:80]
        print(f"  [{role}] {content}...")
    
    print("\n" + "-" * 40)
    print("调用 B4 generate_ai_message (prompt_json 模式)...")
    print("注意: 需要 GPU 和模型文件")
    print("-" * 40)
    
    try:
        result = generate_ai_message(
            model_config=str(model_config),
            messages=messages,
            tools_schema=tools_schema,
            mode="prompt_json",
            artifact_dir=str(outdir),
            artifact_stem="real"
        )
        
        print(f"\n✅ 状态: {result['status']}")
        
        if result['status'] == 'success':
            ai_msg = result['ai_message']
            tool_calls = ai_msg.get('tool_calls', [])
            content = ai_msg.get('content', '')
            
            print(f"\n生成的 AIMessage:")
            print(f"  content: {content[:200] if content else '(空)'}")
            print(f"  tool_calls 数量: {len(tool_calls)}")
            
            for idx, tc in enumerate(tool_calls):
                print(f"\n  工具调用 [{idx+1}]:")
                print(f"    name: {tc.get('name')}")
                print(f"    id: {tc.get('id')}")
                print(f"    args: {json.dumps(tc.get('args', {}), ensure_ascii=False, indent=4)}")
            
            raw_path = outdir / "real_raw_model_output.json"
            if raw_path.exists():
                raw_data = read_json(raw_path)
                raw_text = raw_data.get('raw_text', '')
                print(f"\n原始输出 (前200字符):")
                print(f"  {raw_text[:200]}...")
        else:
            print(f"❌ 错误: {result.get('error', 'Unknown error')}")
            
    except FileNotFoundError as e:
        print(f"\n❌ 模型文件未找到: {e}")
        print("请检查 model.yaml 中的 model_name_or_path 配置")
    except Exception as e:
        print(f"\n❌ 测试失败: {e}")
        import traceback
        traceback.print_exc()
    
    print_separator()
    print(f"输出文件保存在: {outdir}")
    print("  - real_ai_message.json")
    print("  - real_raw_model_output.json")
    print("  - llm_run_log.jsonl")
    print_separator()
    
    return result


def verify_output_files():
    """验证输出文件是否正确"""
    
    test_dirs = [
        PROJECT_ROOT / "outputs/B4_llm/mock_multiple_tools_test",
        PROJECT_ROOT / "outputs/B4_llm/real_multiple_tools_test"
    ]
    
    print_separator()
    print("验证输出文件")
    print_separator()
    
    for test_dir in test_dirs:
        if not test_dir.exists():
            print(f"⚠️  目录不存在: {test_dir}")
            continue
        
        print(f"\n📁 {test_dir}")
        files = list(test_dir.glob("*.json"))
        if not files:
            print("  ⚠️  没有 JSON 文件")
            continue
        
        for file in sorted(files):
            try:
                data = read_json(file)
                print(f"  ✅ {file.name}")
                
                if "ai_message" in file.name:
                    tool_calls = data.get('tool_calls', [])
                    content = data.get('content', '')
                    print(f"      content: {content[:50] if content else '(空)'}")
                    print(f"      tool_calls: {len(tool_calls)}")
                    
                if "raw_model_output" in file.name:
                    status = data.get('status', 'unknown')
                    print(f"      status: {status}")
                    
            except Exception as e:
                print(f"  ❌ {file.name}: {e}")


def test_cli_style():
    """使用 CLI 风格的简化测试"""
    print_separator()
    print("CLI 风格快速测试 (仅 Mock 模式)")
    print_separator()
    
    model_config = PROJECT_ROOT / "configs/model.yaml"
    tools_schema_path = PROJECT_ROOT / "data/messages/tools_schema_basic.json"
    messages_path = PROJECT_ROOT / "data/messages/messages_multiple_tools.json"
    outdir = PROJECT_ROOT / "outputs/B4_llm/cli_style_test"
    
    ensure_dir(outdir)
    
    if not messages_path.exists():
        print(f"❌ 错误: 输入文件不存在: {messages_path}")
        return
    
    messages = read_json(messages_path)
    tools_schema = read_json(tools_schema_path)
    
    print("调用 generate_ai_message (mock 模式)...")
    
    result = generate_ai_message(
        model_config=str(model_config),
        messages=messages,
        tools_schema=tools_schema,
        mode="mock",
        artifact_dir=str(outdir),
        artifact_stem="cli"
    )
    
    if result['status'] == 'success':
        tc = result['ai_message'].get('tool_calls', [])
        print(f"\n✅ 成功生成 {len(tc)} 个工具调用:")
        for t in tc:
            print(f"  - {t['name']}: {json.dumps(t['args'], ensure_ascii=False)}")
        print(f"\n输出文件: {outdir}/cli_ai_message.json")
    else:
        print(f"❌ 失败: {result.get('error')}")


def main():
    """主测试函数"""
    
    print_separator(char="=", length=70)
    print("B4 多工具调用功能验证")
    print(f"项目根目录: {PROJECT_ROOT}")
    print(f"脚本位置: {Path(__file__).resolve()}")
    print_separator(char="=", length=70)
    
    # 快速测试
    print("\n" + "=" * 70)
    print("快速测试 (仅 Mock 模式)")
    print("=" * 70)
    test_cli_style()
    
    # 1. Mock 模式测试
    print("\n" + "=" * 70)
    print("步骤 1: Mock 模式测试 (不依赖真实模型)")
    print("=" * 70)
    test_mock_multiple_tools()
    
    # 2. 真实模型测试
    print("\n" + "=" * 70)
    print("步骤 2: 真实模型测试 (需要 GPU 和模型文件)")
    print("=" * 70)
    test_real_multiple_tools()
    
    # 3. 验证输出
    print("\n" + "=" * 70)
    print("步骤 3: 验证输出文件")
    print("=" * 70)
    verify_output_files()
    
    print("\n" + "=" * 70)
    print("测试完成!")
    print("=" * 70)
    print("\n查看结果:")
    print(f"  cat {PROJECT_ROOT}/outputs/B4_llm/mock_multiple_tools_test/mock_ai_message.json")
    print(f"  cat {PROJECT_ROOT}/outputs/B4_llm/cli_style_test/cli_ai_message.json")


if __name__ == "__main__":
    main()