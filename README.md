## 1. 项目概述

### 1.1 项目名称

Agent智能体系统

### 1.2 项目目标

本项目实现一个完整的本地 Agent 智能体系统，能够接收用户任务，通过 LLM 决策、工具调用和记忆管理，自主完成复杂任务。系统采用模块化设计，包含运行管理、工具执行、工具绑定、LLM 决策和记忆存储五个核心模块，支持 ReAct 和 Plan-and-Execute 两种 Agent 工作模式。

### 1.3 当前完成情况

| 类型 | 完成情况 |
|---|---|
| 基础要求 | B1-B5基础要求全部完成 |
| 进阶要求 | B1-B4进阶要求全部完成 |
| 支持的主要任务类型 | 文件读取、数学计算、本地搜索、表格分析、格式转换、多工具组合 |
| 当前限制 | 模型需本地部署（GPU），暂不支持流式输出 |

---

## 2. 整体流程与模块结构

### 2.1 模块边界

| 模块 / 阶段 | 入口文件 / 入口函数 | 主要职责 | 输入 | 输出 |
|---|---|---|---|---|
| Agent运行与消息管理模块 | /agent/code/b1_agent_runtime.py | 任务编排、消息管理、循环控制 | runtime_input.json | messages.json, trace.json, final_answer.md |
| Skill工具函数模块 | /agent/code/b2_run_skill.py | 实现具体工具函数 | tool_input_*.json | *_result.json |
| 说明生成与工具调用模块 | /agent/code/b3_tool_layer.py | 生成 tools_schema，执行 tool_calls | tools.yaml, tool_calls | tools_schema.json, ToolMessage |
| Agent LLM决策模块 | /agent/code/b4_local_agent_llm.py | 模型加载、决策生成、输出解析 | messages, tools_schema | AIMessage |
| 记忆文档存储与查找模块 | /agent/code/b5_memory.py | 记忆查找与保存 | memory.yaml, memory_id | selected_memory.json, memory_index.json |

### 2.2 系统架构图或流程图

示例占位：

![系统架构图](docs/images/system_architecture.png)

### 2.3 一次完整任务或实验的流程

![系统流程图](docs/images/system_flowchart.png)

---

## 3. 模型、数据集与外部资源

### 3.1 模型说明

| 项目 | 内容 |
|---|---|
| 使用模型 | Qwen3.5-4B / Qwen2.5-1.5B-Instruct |
| 模型来源 | ModelScope / HuggingFace |
| 项目内相对路径 | /Qwen3.5-4B、/Qwen2.5-1.5B-Instruct |
| 是否需要 GPU | 需要 |
| 是否需要联网运行 | 仅首次下载需要，后续可离线运行 |

```bash
pip install modelscope
modelscope download --model Qwen/Qwen3.5-4B --local_dir /root/siton-tmp/assignment_B/Qwen3.5-4B
modelscope download --model Qwen/Qwen2.5-1.5B-Instruct --local_dir /root/siton-tmp/assignment_B/Qwen2.5-1.5B-Instruct
```

### 3.2 数据集 / 示例数据说明

| 数据或文件 | 用途 | 来源 | 项目内相对路径 |
|---|---|---|---|
| runtime_input.json | 完整系统输入	 | 项目自带 | data/runtime_input.json |
| messages_*.json | B4 测试用例 | 项目自带 | data/messages/ |
| tool_input_*.json | B2 测试用例 | 项目自带 | data/tool_inputs/ |
| benchmark_100_tests.json | 模型对比测试 | 自行构造 | data/benchmark/benchmark_100_tests.json |
| memory_index.json | 记忆索引 | 系统自动生成 | memory/memory_index.json |
| local_tool_agent.txt | 系统提示词 | 项目自带 | prompts/local_tool_agent.txt |

---

## 4. 环境安装

### 4.1 运行环境

| 项目 | 要求 |
|---|---|
| Python 版本 | Python 3.10 |
| 操作系统 / 服务器环境 | Ubuntu 20.04 / 兼容 Linux |
| GPU 要求 | NVIDIA GPU + 16GB+ 显存 |
| 主要依赖 | transformers, torch, pyyaml, sentencepiece |

### 4.2 安装步骤

从克隆项目到安装依赖，给出完整步骤。

```bash
# 1. 创建 conda 环境
conda create -n agent python=3.10 -y
conda activate agent

# 2. 进入项目目录
cd agent

# 3. 安装依赖
pip install -r requirements.txt

# 4. 额外依赖（用于新模型）
pip install sentencepiece tiktoken
```

---

## 5. 输入文件与配置文件说明

### 5.1 主要配置文件

| 配置文件 | 作用 | 需要修改的字段 |
|---|---|---|
| configs/model.yaml | 多模型配置 | model_name_or_path, torch_dtype |
| configs/tools.yaml | 工具集配置 | toolsets, tools |
| configs/memory.yaml | 记忆存储路径 | root_dir, max_memory_chars |

### 5.2 主要输入文件

| 输入文件 | 用途 | 适用场景 |
|---|---|---|
| data/runtime_input.json | 完整系统任务输入 | 完整系统 |
| data/messages/messages_no_tool.json | 验证 B4 生成工具调用 | 模块测试 |
| data/messages/messages_with_tool.json | 验证 B4 基于工具结果回答 | 模块测试 |
| data/messages/messages_multiple_tools.json | 验证多工具调用 | 模块测试 |
| data/messages/messages_plan_execute.json | 验证 Plan-and-Execute | 模块测试 |
| data/benchmark/benchmark_100_tests.json | 模型对比测试 | 模块测试 |
| data/tool_inputs/tool_input_*.json | 单个工具测试 | 模块测试 |
| data/b1_fixtures/b1_fixture_input.json | B1 演示模式 | 模块演示 |

---

## 6. 完整流程 Demo 运行

给出可以直接复现的完整流程 Demo，重点填写具体样例、运行命令、关键参数和成功运行的判断方式。

### 6.1 Demo 样例说明

| Demo | 输入文件 / 输入内容 | 演示目的 |
|---|---|---|
| 完整系统 Demo | data/runtime_input.json | 验证 B1-B5 完整流程，包含记忆加载、工具调用、最终回答 |

### 6.2 运行命令

```bash
cd /agent/code

# ===== 完整系统 Demo =====
python run_full_demo.py \
    --input ../data/runtime_input.json \
    --tools_config ../configs/tools.yaml \
    --memory_config ../configs/memory.yaml \
    --model_config ../configs/model.yaml \
    --llm_mode prompt_json \
    --outdir ../outputs/full_demo

# 查看报告
cat ../outputs/full_demo/demo_report.md
```

### 6.3 关键参数说明

| 参数 | 说明 |
|---|---|
| --input | 任务输入 JSON 文件路径 |
| --tools_config | 工具配置文件路径 |
| --memory_config | 记忆配置文件路径 |
| --model_config | 模型配置文件路径 |
| --llm_mode | LLM 模式：mock 或 prompt_json |
| --outdir | 输出目录 |

### 6.4 运行成功的判断方式

- 终端显示 demo_report.md 路径且无报错
  
outputs/full_demo/ 目录生成以下文件：
- messages.json - 完整消息序列
- trace.json - 运行轨迹
- final_answer.md - 最终回答
- demo_report.md - 演示报告
- tools_schema.json - 工具说明
- selected_memory.json - 记忆选择结果

---

## 7. 输出文件与结果说明

### 7.1 主要输出文件

本节说明完整流程 Demo 运行后生成的关键输出文件、文件格式和含义。如果输出文件很多，可以按训练、推理、评测、Demo 或模块分类。

| 输出文件 | 生成模块 / 阶段 | 格式 | 说明 |
|---|---|---|---|
| messages.json | B1 |	JSON	  |完整消息序列（System/User/Assistant/Tool）|
| trace.json |	B1 |	JSON	|运行轨迹、工具轮次、LLM调用次数|
| final_answer.md |	B1	| Markdown|	Agent 最终回答|
| demo_report.md |  run_full_demo.py	| Markdown |	完整系统演示报告|
| tools_schema.json  |	B3	|JSON|	工具说明（OpenAI 格式）|
| tool_messages.json |	B3	|JSON|	工具执行后的 ToolMessage|
| tool_call_log.jsonl |	B3	|JSONL|	工具调用日志|
| selected_memory.json |	B5	|JSON|	记忆选择结果|
| saved_memory.json  | B5	|JSON|	记忆保存结果|
| memory_log.jsonl | B5	|JSONL	|记忆操作日志|
| raw_model_output.json |	B4	|JSON|	模型原始输出|
| ai_message.json |	B4	|JSON|	标准 AIMessage|

### 7.2 运行截图或结果图例

![运行结果](docs/images/demo_result_placeholder.png)

---

## 8. 协作实现说明

B1 - Agent Runtime
```bash
cd /agent/code

# 演示模式
python b1_agent_runtime.py \
    --input ../data/b1_fixtures/b1_fixture_input.json \
    --outdir ../outputs/B1_fixture

# 完整模式
python b1_agent_runtime.py \
    --input ../data/runtime_input.json \
    --tools_config ../configs/tools.yaml \
    --memory_config ../configs/memory.yaml \
    --model_config ../configs/model.yaml \
    --llm_mode prompt_json \
    --outdir ../outputs/B1_runtime
```

B2 - Skills
```bash
cd /agent/code

# Calculator
python b2_run_skill.py \
    --skill calculator \
    --input ../data/tool_inputs/tool_input_calculator.json \
    --outdir ../outputs/B2_skills

# File Reader
python b2_run_skill.py \
    --skill file_reader \
    --input ../data/tool_inputs/tool_input_file_reader.json \
    --outdir ../outputs/B2_skills

# Local File Search
python b2_run_skill.py \
    --skill local_file_search \
    --input ../data/tool_inputs/tool_input_file_search.json \
    --outdir ../outputs/B2_skills

# Table Analyzer
python b2_run_skill.py \
    --skill table_analyzer \
    --input ../data/tool_inputs/tool_input_table_analyzer.json \
    --outdir ../outputs/B2_skills

# Format Converter
python b2_run_skill.py \
    --skill format_converter \
    --input ../data/tool_inputs/tool_input_format_converter.json \
    --outdir ../outputs/B2_skills
```

B3 - Tool Layer
```bash
cd /agent/code

# 生成 tools_schema
python b3_tool_layer.py \
    --tools_config ../configs/tools.yaml \
    --toolset basic_tools \
    --export_schema \
    --outdir ../outputs/B3_tools

# 执行 tool_calls
python b3_tool_layer.py \
    --tools_config ../configs/tools.yaml \
    --toolset basic_tools \
    --tool_calls ../data/messages/ai_message_with_tool_calls.json \
    --execute \
    --outdir ../outputs/B3_tools
```

B4 - LLM Decision
```bash
cd /agent/code

# 测试1: 生成工具调用
python b4_local_agent_llm.py \
    --model_config ../configs/model.yaml \
    --messages ../data/messages/messages_no_tool.json \
    --tools_schema ../data/messages/tools_schema_basic.json \
    --mode prompt_json \
    --outdir ../outputs/B4_llm/no_tool_real

# 测试2: 基于工具结果生成回答
python b4_local_agent_llm.py \
    --model_config ../configs/model.yaml \
    --messages ../data/messages/messages_with_tool.json \
    --tools_schema ../data/messages/tools_schema_basic.json \
    --mode prompt_json \
    --outdir ../outputs/B4_llm/with_tool_real

# 测试3: 多工具调用（进阶一）
python b4_local_agent_llm.py \
    --model_config ../configs/model.yaml \
    --messages ../data/messages/messages_multiple_tools.json \
    --tools_schema ../data/messages/tools_schema_basic.json \
    --mode prompt_json \
    --outdir ../outputs/B4_llm/multiple_tools

# 测试4: Plan-and-Execute（进阶二）
python b4_local_agent_llm.py \
    --model_config ../configs/model.yaml \
    --messages ../data/messages/messages_plan_execute.json \
    --tools_schema ../data/messages/tools_schema_basic.json \
    --mode prompt_json \
    --agent_mode plan_execute \
    --outdir ../outputs/B4_llm/plan_execute

# 测试5: 指定模型（进阶三）
python b4_local_agent_llm.py \
    --model_config ../configs/model.yaml \
    --messages ../data/messages/messages_no_tool.json \
    --tools_schema ../data/messages/tools_schema_basic.json \
    --mode prompt_json \
    --model_name qwen_1_5b \
    --outdir ../outputs/B4_llm/with_1_5b

# 测试6: 工具绑定方式对比（进阶四）
python b4_local_agent_llm.py \
    --model_config ../configs/model.yaml \
    --messages ../data/messages/messages_multiple_tools.json \
    --tools_schema ../data/messages/tools_schema_basic.json \
    --mode prompt_json \
    --tool_method builtin_tools \
    --outdir ../outputs/B4_llm/builtin_tools

# 测试7: 多模型对比（进阶五）
python b4_model_comparison.py \
    --model_config ../configs/model.yaml \
    --tools_schema ../data/messages/tools_schema_basic.json \
    --benchmark_input ../data/benchmark/model_comparison_input.json \
    --models qwen_4b,qwen_1_5b \
    --mode prompt_json \
    --iterations 3 \
    --outdir ../outputs/B4_llm/model_comparison
```

B5 - Memory
```bash
cd /agent/code

# 查找记忆
python b5_memory.py \
    --config ../configs/memory.yaml \
    --select_memory_ids mem_conversation_conv_000 \
    --use_global_memory true \
    --query "Agent 系统如何调用工具" \
    --outdir ../outputs/B5_memory

# 保存记忆
python b5_memory.py \
    --config ../configs/memory.yaml \
    --save_type conversation \
    --save_input_path ../data/memory_inputs/memory_save_input.json \
    --outdir ../outputs/B5_memory
```

|接口|	数据格式|	说明|
|---|---|---|
|B1 ↔ B4|	messages + tools_schema → AIMessage|	标准消息格式|
|B1 ↔ B3|	tool_calls → ToolMessage|	工具调用与结果|
|B1 ↔ B5|	memory_ids → selected_memory|	记忆查询|
|B3 ↔ B2|	args → SkillResult|	工具执行|

---

## 9. 已知问题与改进方向

| 问题 | 当前原因 | 可能改进 |
|---|---|---|
| 1.5B 模型工具调用成功率低 | 模型参数量小，理解能力有限 | 使用更大的模型或针对性微调 |
| 模型加载时间长 | 每次加载完整模型到 GPU | 实现模型常驻内存，或使用 vLLM |
