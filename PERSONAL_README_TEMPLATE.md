# 个人模块 README 模板

## 1. 模块概述

### 1.1 模块名称

说明生成与工具调用模块

### 1.2 模块说明


本模块是项目统一工具调度入口，负责读取工具配置、校验入参、批量执行 LLM 下发的 tool_call，同时提供日志持久化、结构化结果输出能力。
解决痛点：统一管理所有技能（calculator、file_reader 等）调用流程，标准化异常处理、批量数据统计；
新增三项进阶容错 / 性能能力：IO 异常有限次数重试、同名同参结果缓存、批量调用自动统计报表；
输入：yaml 工具配置文件、json 批量调用任务文件；
输出：工具执行日志、缓存持久化文件、结构化统计报表、工具返回结果；
是 Agent 系统中 LLM 与底层技能代码的中间调度核心，不可缺失。


### 1.3 完成情况概览

| 类型 | 完成情况 |
|---|---|
| 基础要求 | 全部完成：工具分组解析、参数类型 / 必填项校验、自动生成 function schema、批量执行、标准化异常封装、日志 jsonl 持久化 |
| 进阶要求 | 全部完成：1. 可恢复异常有限次数重试 2. 同名同参双层缓存复用 3. 批量调用自动统计报表 |
| 可独立运行的演示 | 3 套独立测试输入：test_retry.json（重试场景）、test_cache.json（缓存场景）、混合批量可自定义构造 |
| 与团队系统集成情况 |团队主控脚本通过命令行参数调用本文件，传入配置与 tool_call 文件，读取 outputs 目录生成的 tool_messages.json 交付 LLM 使用；配套batch_schema_compare.py完成不同详细程度 Schema 对模型调用准确率对照实验 |

---

## 2. 环境、模型与数据依赖

### 2.1 运行环境

| 项目 | 要求 |
|---|---|
| Python 版本 |Python 3.10 |
| 必要依赖 |argparse、json、hashlib、pathlib、inspect、pyyaml、dataclasses、time、collections |
| 是否需要模型 | 需要  |
| 是否需要 GPU | 需要 |
| 是否需要外部数据集 | 不需要|

### 2.2 模型依赖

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

### 2.3 数据集或样例数据依赖

如果本模块需要数据集、训练样本、测试文件、知识库、音频文件、表格或其他资源，说明来源和放置路径。

| 数据或文件 | 来源 | 项目内相对路径 | 用途 |
|---|---|---|---|
| tools.yaml | 项目配置 | configs/tools.yaml | 注册全部工具、定义工具分组、参数描述 |
| test_retry.json | 自行构造 | code/test_retry.json | 重试功能测试：调用不存在文件触发 IO 异常 |
| test_cache.json | 自行构造 | code/test_cache.json | 缓存功能测试：两条完全相同计算器调用 |
| batch_schema_compare.py | 自主开发 | code/batch_schema_compare.py | 对比简略 / 标准 / 详细三种 Schema 下工具调用准确率 |



---

## 3. 文件结构与接口边界

### 3.1 文件结构

只列出与本模块直接相关的文件，不需要复制整个团队项目目录。
agent/
├── code
│   ├── b3_tool_layer.py        
│   ├── batch_schema_compare.py 
│   ├── test_retry.json         
│   ├── test_cache.json         
├── configs
│   └── tools.yaml              
├── common/                     
├── errors/                     
├── skills/                     
└── outputs/                    
    ├── verify_retry/           
    ├── verify_cache/           
    ├── B3_schema_compare/      

### 3.2 接口边界


| 类型 | 来源 / 去向 | 数据格式 | 说明 |
| ---- | ----------- | -------- | ---- |
| 输入 | 命令行传入配置、tool_calls 任务文件 | yaml、json | tools.yaml 注册工具；xxx.json 存放批量 tool_call 数组 |
| 输出 | outputs 目录持久化文件 | json、jsonl | tool_messages.json（给 LLM 的工具返回）、tool_call_log.jsonl（全量执行日志）、tool_call_cache.jsonl（磁盘缓存）、tool_call_stats_report.json（统计报表）、tools_schema.json（Function 标准描述） |

---

## 4. 基础要求实现与演示



### 4.1 基础功能说明

1.解析 tools.yaml，支持多工具分组（basic_tools、all_tools 等）；
2.支持--export_schema参数自动生成 LLM 可用 Function Calling 标准 JSON，支持 yaml 配置读取、反射技能函数注释两种生成模式；
3._validate_args严格校验入参：必填参数缺失拦截、未知参数拦截、参数类型不匹配拦截；
4.动态导入对应技能模块执行，统一封装 success/error 标准返回结构，内置全局错误码；
5.批量执行所有 tool_call，每条调用完整日志写入 jsonl 持久化，方便问题回溯；
6.配套实验脚本batch_schema_compare.py，生成简略 / 标准 / 详细三套 Schema，批量测试模型工具调用准确率。

### 4.2 基础功能实现路径

| 文件 / 核心函数 | 作用 |
| ---- | ---- |
| get_tools_schema | 解析配置 / 反射代码，输出标准化工具描述 JSON |
| execute_tool_calls | 批量工具调度主循环，完成参数校验、技能执行、结果封装 |
| _validate_args | 参数合法性强校验 |
| _error_result | 统一标准化异常返回体封装 |
| batch_schema_compare.py | 多版本 Schema 对照实验，输出准确率报表 |

简短流程：

基础流程：读取配置文件 → 加载批量 tool_call 任务 → 参数校验 → 动态执行技能 → 封装结果 → 落地全部日志文件



### 4.3 基础功能输入格式与样例

样例文件：data/messages/ai_message_with_tool_calls.json

```bash
{
  "role": "assistant",
  "content": "",
  "tool_calls": [
    {
      "id": "call_001",
      "name": "file_reader",
      "args": {
        "path": "docs/agent_intro.txt",
        "max_chars": 2000
      }
    }
  ]
}
```

### 4.4 基础功能演示命令
演示 1：导出工具 Function Schema

```bash
cd agent/code
python b3_tool_layer.py \
--tools_config ../configs/tools.yaml \
--toolset basic_tools \
--export_schema \
--outdir ../outputs/B3_tools
```
运行观测点：
- outputs/B3_tools 生成tools_schema.json标准工具描述；
- 同步生成tool_schema_report.json，记录工具集名称、工具总数、工具列表；
- json 结构完全兼容 LLM function calling 入参格式。

演示 2：批量执行 tool_calls 工具调用
```bash
cd agent/code
python b3_tool_layer.py \
--tools_config ../configs/tools.yaml \
--toolset basic_tools \
--tool_calls ../data/messages/ai_message_with_tool_calls.json \
--execute \
--outdir ../outputs/B3_tools
```
运行观测点：
- 读取 json 内 tool_calls，校验 file_reader 工具与参数；
- 动态执行文件读取 skill，成功 / 失败分别封装对应 result；
- 输出tool_messages.json给 B1 模块使用；
- ool_call_log.jsonl存储每条调用完整记录、耗时、状态。

### 4.5 基础功能输出格式

| 输出文件 | 格式 | 说明 |
|---|---|
| tools_schema.json | JSON | LLM 专用 Function 标准工具描述，含名称、描述、参数、返回值 |
| tool_schema_report.json | JSON Schema 导出汇总信息 |
| tool_messages.json | JSON | 标准化 ToolMessage 数组，可直接传入 B1 消息队列 |
| tool_call_log.jsonl | JSON 行文件 | 每条工具调用全量日志，记录时间、工具名、入参、状态、耗时 |

### 4.6 基础功能结果截图

![工具Schema生成截图](./image/tools_schema.png)
![工具调用消息输出截图](./image/tool_messages.png)
![调用日志文件截图](./image/tool_call_log.png)

---

## 5. 进阶要求实现与演示

建议重点展开该部分。

### 5.1 选择的进阶要求

| 进阶要求 | 是否完成 | 对应文件 / 函数 | 简要说明 |
|---|---|---|
| 进阶1：通用异常有限次数自动重试 | 是 | b3_tool_layer.py execute_tool_calls while循环 | 捕获IO/自定义异常，最多重试2次，提供--no_retry开关关闭容错 |
| 进阶2：同名同参双层持久缓存 | 是 | b3_tool_layer.py _get_cache/_load_cache/_save_cache | MD5生成唯一缓存键，内存+磁盘持久化，--no_cache关闭缓存复用 |
| 进阶3：批量调用自动统计报表 | 是 | b3_tool_layer.py ToolCallStats类 | 全局/单工具双维度统计调用量、失败率、平均耗时，自动输出JSON报表 |
| 进阶4：Python函数自动反射生成工具Schema | 是 | b3_tool_layer.py _parse_skill_function_to_schema | 无需手写yaml配置，反射函数签名、注释自动生成标准Function描述，--auto_parse_skill开启 |
| 进阶5：多版本Schema准确率对照实验 | 是 | batch_schema_compare.py | 生成简略/标准/详细三套Schema，批量测试LLM工具调用正确率，输出对比报告 |

### 5.2 进阶功能 1：通用异常有限次数自动重试

#### 功能说明

基础版本工具报错直接判定失败，无法处理文件丢失、IO 瞬时抖动等可恢复故障。新增内部重试循环：
- 全局MAX_RETRY_TIMES=2，单次工具最多尝试 3 次（初始 1 次 + 2 次重试），防止死循环；
- 统一捕获所有 Exception（包含原生 IO 异常、自定义 SkillError）；
- 每次重试打印终端日志，直观观测重试流程；
- 命令行--no_retry一键关闭重试逻辑。

#### 实现路径

| 文件 / 函数 / 脚本 | 作用 |
|---|---|
| MAX_RETRY_TIMES / RETRY_EXCEPTIONS | 全局重试阈值配置 |
| execute_tool_calls while 循环 | 重试计数、异常捕获、打印提示 |
| build_parser / main | 解析 --no_retry 控制开关 |

读取单条tool_call → 进入循环执行skill → 捕获异常计数打印 → 未达上限继续重试，超限封装error结果

#### 输入格式与样例
``` json
{
  "tool_calls": [
    {
      "id": "call_001",
      "name": "file_reader",
      "args": {"path": "docs/not_exist_123456.txt"}
    }
  ]
}
```

#### 演示命令
``` bash
# 首次运行生成缓存
rm -rf outputs/verify_cache
python code/b3_tool_layer.py --tools_config configs/tools.yaml --toolset basic_tools --execute --tool_calls code/test_cache.json --outdir outputs/verify_cache

# 二次运行全部命中缓存
python code/b3_tool_layer.py --tools_config configs/tools.yaml --toolset basic_tools --execute --tool_calls code/test_cache.json --outdir outputs/verify_cache

# 禁用缓存
rm -rf outputs/verify_cache
python code/b3_tool_layer.py --tools_config configs/tools.yaml --toolset basic_tools --execute --tool_calls code/test_cache.json --outdir outputs/verify_cache --no_cache

```

#### 输出格式

| 输出文件 / 输出内容 | 格式 | 说明 |
|---|---|
| 终端控制台输出 | 文本 | 打印每一轮重试提示日志 |
| tool_messages.json | JSON | 存储标准化失败返回，携带文件不存在错误码 |
| tool_call_stats_report.json | JSON | 统计该工具总调用 1 次、全部失败 |

#### 示例图片

![重试调用日志截图](./image/retry_tool_call_log.png)
![重试统计报表截图](./image/retry_tool_call_stats_report.png)
![重试工具返回消息截图](./image/retry_tool_messages.png)

### 5.3 进阶功能 2：同名同参数双层持久缓存

#### 功能说明

批量重复调用相同工具参数会造成冗余计算，设计双层缓存降低开销：
- 缓存 key = 工具名 + 排序序列化参数 MD5 哈希，保证同输入唯一标识；
- 内存字典高速读取 + tool_call_cache.jsonl 磁盘持久化，重启程序可加载旧缓存；
- 命中缓存跳过 skill 执行，日志标记 cache_hit；
- --no_cache 参数强制禁用缓存，每次真实运行函数。

#### 实现路径

| 文件 / 函数 / 脚本 | 作用 |
|---|---|
| _get_cache_key | 生成 MD5 唯一缓存标识 |
| _load_cache / _save_cache | 读写磁盘缓存、同步内存 |
| execute_tool_calls 缓存分支 | 优先匹配缓存复用结果 |

生成cache_key → 内存存在直接复用消息 → 无缓存执行skill → 成功写入双层缓存

#### 输入格式与样例
``` json
{
  
  "tool_calls": [
    {"id":"c1","name":"calculator","args":{"expression":"12*5+3"}},
    {"id":"c2","name":"calculator","args":{"expression":"12*5+3"}}
  ]

}
```

#### 演示命令
``` bash
# 首次运行生成缓存
rm -rf outputs/verify_cache
python code/b3_tool_layer.py --tools_config configs/tools.yaml --toolset basic_tools --execute --tool_calls code/test_cache.json --outdir outputs/verify_cache

# 二次运行全部命中缓存
python code/b3_tool_layer.py --tools_config configs/tools.yaml --toolset basic_tools --execute --tool_calls code/test_cache.json --outdir outputs/verify_cache

# 禁用缓存
rm -rf outputs/verify_cache
python code/b3_tool_layer.py --tools_config configs/tools.yaml --toolset basic_tools --execute --tool_calls code/test_cache.json --outdir outputs/verify_cache --no_cache

```

#### 输出格式

| 输出文件 | 格式 | 说明 |
|---|---|
| tool_call_cache.jsonl | JSON 行 | 磁盘持久化缓存存储文件 |
| tool_call_log.jsonl | JSON 行 | 缓存命中记录，status 标记 cache_hit |
| tool_messages.json | JSON | 复用之前工具执行返回结果 |

### 5.4 进阶功能 3：批量调用自动化统计报表模块

#### 功能说明

批量执行后人工统计调用量、失败率效率低下，封装统计实体自动聚合所有调用数据：
- 两个数据类：SingleToolStat单工具独立指标、ToolCallStats全局汇总容器；
- 每条工具调用完成执行add_record更新计数、总耗时；
- 内置fail_rate、avg_latency_ms属性自动计算百分比与平均耗时，无需人工计算；
- 批量执行结束自动导出tool_call_stats_report.json结构化报表。

#### 实现路径

| 文件 / 函数 / 脚本 | 作用 |
|---|---|
| SingleToolStat | 单工具统计实体，自动计算失败率、平均耗时 |
| ToolCallStats / GLOBAL_TOOL_STATS | 全局统一统计容器 |
| add_record | 单条调用指标更新函数 |
| export_report | 导出标准 JSON 统计报表 |

每条tool_call结束调用add_record → 全部执行完成导出统计文件



#### 演示命令
``` bash
rm -rf outputs/B3_batch_test
python code/batch_test_toolcall.py
cat outputs/B3_batch_test/tool_call_stats_report.json

```

#### 输出格式
```json
{
  "timestamp": "2026-07-15T15:53:02+08:00",
  "global_total_calls": 6,
  "global_success": 4,
  "global_failed": 2,
  "global_fail_rate_pct": 33.33,
  "tool_detail": {
    "calculator": {
      "total_calls": 3,
      "success": 3,
      "failed": 0,
      "fail_rate_pct": 0.0,
      "avg_latency_ms": 0.025
    },
    "file_reader": {
      "total_calls": 2,
      "success": 1,
      "failed": 1,
      "fail_rate_pct": 50.0,
      "avg_latency_ms": 1.68
    }
  }
}
```
### 5.5 进阶功能 4：Python 函数自动反射生成工具 Schema

#### 功能说明

基础能力仅支持读取 tools.yaml 生成工具描述，新增代码自动解析进阶功能：
- _parse_skill_function_to_schema 使用importlib/inspect 动态导入 skill 源码；
- 自动提取函数名、文档注释、参数名、参数类型、必填项、返回值；
- --auto_parse_skill 命令行开关开启，无 yaml 配置也能生成标准 OpenAI Function Schema；
- 输出结构和 yaml 生成完全兼容，无需修改 LLM 侧代码。

#### 实现路径

| 文件 / 函数 / 脚本 | 作用 |
|---|---|
| _parse_skill_function_to_schema | 反射解析函数生成完整工具描述 |
| get_tools_schema | 判断是否开启自动解析分支 |
| main | 解析 --auto_parse_skill 参数 |


#### 演示命令
``` bash
rm -rf outputs/schema_auto
python code/b3_tool_layer.py --tools_config configs/tools.yaml --toolset basic_tools --export_schema --auto_parse_skill --outdir outputs/schema_auto

```

#### 输出格式

| 输出文件 | 格式 | 说明 |
|---|---|
| tools_schema.json | JSON | 自动从代码注释生成完整工具描述 |
| tool_schema_report.json | JSON | 导出汇总报告 |

#### 示例图片

![自动解析生成Schema汇总报告截图](./image/auto_schema_report.png)
![自动解析生成tools_schema.json内容截图](./image/auto_schema.png)

### 5.6 进阶功能 5：多版本 Schema 模型调用准确率对照实验

#### 功能说明

为验证工具描述详细程度对 LLM 调用正确率的影响，独立开发对照实验脚本：
- 基于 b3 的get_tools_schema生成 3 套 Schema：简略（仅工具名）、标准（yaml 原版）、详细（补充参数约束提示）；
- 循环多轮调用 B4 LLM 模块，统计每种 Schema 下模型正确调用目标工具的次数；
- 自动计算准确率，输出对比报表，直观判断哪种描述效果更好。

#### 实现路径

| 文件 / 函数 / 脚本 | 作用 |
|---|---|
| _parse_skill_function_to_schema | 反射解析函数生成完整工具描述 |
| get_tools_schema | 判断是否开启自动解析分支 |
| main | 解析 --auto_parse_skill 参数 |

调用B3生成基础schema → 拆分简略/标准/详细三套 → 循环多轮调用LLM → 统计每种schema准确率 → 输出对比报告

#### 演示命令
``` bash
python code/batch_schema_compare.py
cat outputs/B3_schema_compare/schema_compare_report.json

```

#### 输出格式示例

brief(Brief description: only tool name without parameter explanation) : Accuracy 100.0%
normal(Standard description: original format from tools.yaml) : Accuracy 100.0%
detailed(Detailed description: parameter usage, constraints and examples) : Accuracy 100.0%

#### 示例图片

![准确率对比截图](./image/compare.png)


---

## 6. 与团队系统的集成说明

- 完整系统run_full_demo.py直接调用本模块get_tools_schema、execute_tool_calls两个核心函数；
- B1 主运行模块可按需传入--no_retry/--no_cache/--auto_parse_skill切换进阶功能开关；
- batch_schema_compare.py作为辅助实验脚本，依赖 B3 生成的工具描述输入 B4 模型；
- 所有输出文件格式（ToolMessage、Schema、日志、统计报表）与 B1/B4 上下游完全统一，无字段适配问题；
- 模块支持独立运行，无需完整 Agent 链路即可单独测试重试、缓存、自动生成 Schema、对照实验所有进阶功能。
---

## 7. 已知问题与后续改进

| 问题 | 当前原因 | 后续改进 |
|---|---|---|
| 重试无间隔退避，瞬时大量 IO 报错快速耗尽重试次数 | 未实现 sleep 等待逻辑 | 增加指数退避休眠，每次重试延长等待时间 |
| 缓存无 TTL 过期清理，长期运行缓存文件持续增大 | 无过期淘汰机制 | 新增缓存过期时间，启动自动清理过期条目 |
| 统计报表无法区分真实执行与缓存命中 | cache_hit 统一归类为 success | 新增缓存命中独立统计字段，报表增加缓存命中率 |
| 重试日志仅打印控制台，未持久化存入日志文件 | 仅 print 输出，未写入 log_records | 将重试次数、异常类型写入每条调用日志 |
| Schema 对照实验测试轮次固定不可配置 | 脚本硬编码 test_round=5 | 增加命令行参数自定义测试循环次数 |

