#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Agent系统可视化后端API服务器
位置: /root/siton-tmp/assignment_B/agent/code/server.py
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from flask import Flask, request, jsonify, send_from_directory
from flask_cors import CORS
from flask_socketio import SocketIO, emit

# 添加code目录到路径
CODE_DIR = Path(__file__).parent
sys.path.insert(0, str(CODE_DIR))

from b1_agent_runtime import run_agent_single_task, clean_undefined
from b2_run_skill import run_skill, SKILL_MODULES
from b3_tool_layer import get_tools_schema, execute_tool_calls, _load_tools_config
from b4_local_agent_llm import generate_ai_message, _load_model_config, _list_available_models
from b5_memory import load_memory, save_memory, _memory_paths

app = Flask(__name__, static_folder='../frontend/dist', static_url_path='')
CORS(app)
socketio = SocketIO(app, cors_allowed_origins="*")

# 全局状态
agent_status = {
    "running": False,
    "current_task": None,
    "progress": 0,
    "logs": [],
    "result": None
}

# 配置路径 - 修复：使用 agent 目录作为基础
BASE_DIR = Path(__file__).resolve().parent.parent  # /root/siton-tmp/assignment_B/agent
CONFIG_DIR = BASE_DIR / "configs"
DATA_DIR = BASE_DIR / "data"
OUTPUT_DIR = BASE_DIR / "outputs"
PROMPTS_DIR = BASE_DIR / "prompts"  # /root/siton-tmp/assignment_B/agent/prompts

# 确保目录存在
for d in [CONFIG_DIR, DATA_DIR, OUTPUT_DIR, PROMPTS_DIR]:
    d.mkdir(parents=True, exist_ok=True)

print(f"BASE_DIR: {BASE_DIR}")
print(f"PROMPTS_DIR: {PROMPTS_DIR}")

# ==================== API路由 ====================

@app.route('/')
def index():
    """前端页面"""
    return send_from_directory(app.static_folder, 'index.html')

@app.route('/api/status')
def get_status():
    """获取系统状态"""
    return jsonify({
        "status": "running",
        "agent_running": agent_status["running"],
        "current_task": agent_status["current_task"],
        "progress": agent_status["progress"],
        "timestamp": datetime.now().isoformat()
    })

@app.route('/api/models')
def list_models():
    """列出可用模型"""
    try:
        model_config = CONFIG_DIR / "model.yaml"
        _, config = _load_model_config(str(model_config))
        models = _list_available_models(config)
        return jsonify({"success": True, "models": models})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)})

@app.route('/api/toolsets')
def list_toolsets():
    """列出可用工具集"""
    try:
        tools_config = CONFIG_DIR / "tools.yaml"
        config_path, config = _load_tools_config(str(tools_config))
        toolsets = list(config.get("toolsets", {}).keys())
        return jsonify({"success": True, "toolsets": toolsets})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)})

@app.route('/api/tools_schema', methods=['POST'])
def generate_tools_schema():
    """生成工具Schema"""
    try:
        data = request.get_json()
        toolset = data.get('toolset', 'basic_tools')
        tools_config = CONFIG_DIR / "tools.yaml"
        
        schema = get_tools_schema(
            str(tools_config),
            toolset,
            str(OUTPUT_DIR / "api_tools")
        )
        return jsonify({"success": True, "schema": schema})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)})

@app.route('/api/skill/run', methods=['POST'])
def run_skill_api():
    """运行单个Skill"""
    try:
        data = request.get_json()
        skill_name = data.get('skill_name')
        input_data = data.get('input_data', {})
        
        if skill_name not in SKILL_MODULES:
            return jsonify({"success": False, "error": f"Unknown skill: {skill_name}"})
        
        result = run_skill(
            skill_name,
            input_data,
            str(DATA_DIR),
            str(OUTPUT_DIR / "api_skills")
        )
        
        socketio.emit('skill_result', {
            'skill': skill_name,
            'result': result
        })
        
        return jsonify({"success": True, "result": result})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)})

@app.route('/api/skill/list')
def list_skills():
    """列出所有可用Skills"""
    return jsonify({
        "success": True,
        "skills": list(SKILL_MODULES.keys())
    })

@app.route('/api/agent/run', methods=['POST'])
def run_agent_api():
    """运行Agent任务"""
    try:
        data = request.get_json()
        
        single_shot = data.get('single_shot', False)
        
        # 构建正确的提示词路径 - 修复：使用绝对路径
        system_prompt_path = str(PROMPTS_DIR / 'local_tool_agent.txt')
        
        # 准备任务输入
        task_input = {
            "conversation_id": data.get('conversation_id', f"conv_{int(time.time())}"),
            "user_input": data.get('user_input', ''),
            "system_prompt_path": system_prompt_path,  # 使用绝对路径
            "selected_memory_ids": data.get('selected_memory_ids', []),
            "use_global_memory": data.get('use_global_memory', False),
            "toolset": data.get('toolset', 'basic_tools'),
            "max_turns": data.get('max_turns', 3),
            "save_memory": data.get('save_memory', 'none'),
            "execution_mode": "integrated",
            "single_shot": single_shot,
            "history": data.get('history', [])
        }
        
        print(f"Task input: {task_input}")
        print(f"System prompt path: {system_prompt_path}")
        print(f"File exists: {Path(system_prompt_path).exists()}")
        
        # 更新状态
        agent_status["running"] = True
        agent_status["current_task"] = task_input["conversation_id"]
        agent_status["progress"] = 0
        agent_status["logs"] = []
        agent_status["result"] = None
        
        # 在后台线程运行
        def run_task():
            try:
                out_dir = OUTPUT_DIR / "api_agent" / task_input["conversation_id"]
                out_dir.mkdir(parents=True, exist_ok=True)
                
                result = run_agent_single_task(
                    task_input=task_input,
                    input_base_path=DATA_DIR,
                    tools_config=str(CONFIG_DIR / "tools.yaml"),
                    memory_config=str(CONFIG_DIR / "memory.yaml"),
                    model_config=str(CONFIG_DIR / "model.yaml"),
                    task_out_dir=out_dir,
                    llm_mode=data.get('llm_mode', 'mock')
                )
                
                agent_status["result"] = result
                agent_status["progress"] = 100
                agent_status["running"] = False
                
                socketio.emit('agent_complete', {
                    'task_id': task_input["conversation_id"],
                    'result': clean_undefined(result)
                })
                
            except Exception as e:
                import traceback
                traceback.print_exc()
                agent_status["running"] = False
                agent_status["result"] = {"error": str(e)}
                # 修复：使用 socketio 发送错误
                socketio.emit('agent_error', {
                    'task_id': task_input["conversation_id"],
                    'error': str(e)
                })
        
        thread = threading.Thread(target=run_task)
        thread.daemon = True
        thread.start()
        
        return jsonify({
            "success": True,
            "task_id": task_input["conversation_id"],
            "message": "Task started",
            "single_shot": single_shot
        })
        
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({"success": False, "error": str(e)})

@app.route('/api/agent/status')
def get_agent_status():
    """获取Agent运行状态"""
    return jsonify({
        "running": agent_status["running"],
        "current_task": agent_status["current_task"],
        "progress": agent_status["progress"],
        "has_result": agent_status["result"] is not None
    })

@app.route('/api/agent/result')
def get_agent_result():
    """获取Agent运行结果"""
    return jsonify({
        "success": True,
        "result": clean_undefined(agent_status["result"])
    })

@app.route('/api/memory/load', methods=['POST'])
def load_memory_api():
    """加载记忆"""
    try:
        data = request.get_json()
        memory_config = CONFIG_DIR / "memory.yaml"
        
        result = load_memory(
            str(memory_config),
            data.get('selected_memory_ids', []),
            data.get('use_global_memory', False),
            data.get('query', ''),
            str(OUTPUT_DIR / "api_memory")
        )
        return jsonify({"success": True, "result": result})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)})

@app.route('/api/memory/save', methods=['POST'])
def save_memory_api():
    """保存记忆"""
    try:
        data = request.get_json()
        memory_config = CONFIG_DIR / "memory.yaml"
        
        result = save_memory(
            str(memory_config),
            data.get('conversation_id', 'conv_001'),
            data.get('save_type', 'conversation'),
            data.get('messages_path', ''),
            data.get('trace_path', ''),
            data.get('answer_path', ''),
            str(OUTPUT_DIR / "api_memory")
        )
        return jsonify({"success": True, "result": result})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)})

@app.route('/api/memory/list')
def list_memory():
    """列出所有记忆"""
    try:
        memory_config = CONFIG_DIR / "memory.yaml"
        paths = _memory_paths(str(memory_config))
        index_path = paths["index"]
        
        if index_path.exists():
            import json
            with open(index_path, 'r') as f:
                index = json.load(f)
            return jsonify({"success": True, "memories": index})
        return jsonify({"success": True, "memories": {}})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)})

@app.route('/api/b4/generate', methods=['POST'])
def b4_generate():
    """B4 LLM生成"""
    try:
        data = request.get_json()
        model_config = CONFIG_DIR / "model.yaml"
        
        result = generate_ai_message(
            model_config=str(model_config),
            messages=data.get('messages', []),
            tools_schema=data.get('tools_schema', []),
            mode=data.get('mode', 'mock'),
            agent_mode=data.get('agent_mode', 'react'),
            model_name=data.get('model_name', 'qwen_4b'),
            tool_method=data.get('tool_method', 'prompt_injection'),
            artifact_dir=str(OUTPUT_DIR / "api_b4")
        )
        return jsonify({"success": True, "result": clean_undefined(result)})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)})

@app.route('/api/system/info')
def system_info():
    """获取系统信息"""
    return jsonify({
        "success": True,
        "info": {
            "base_dir": str(BASE_DIR),
            "config_dir": str(CONFIG_DIR),
            "data_dir": str(DATA_DIR),
            "output_dir": str(OUTPUT_DIR),
            "prompts_dir": str(PROMPTS_DIR),
            "skills": list(SKILL_MODULES.keys()),
            "python_version": sys.version,
            "timestamp": datetime.now().isoformat()
        }
    })

# ==================== Socket.IO事件 ====================

@socketio.on('connect')
def handle_connect():
    print('Client connected')
    emit('connected', {'status': 'ok'})

@socketio.on('disconnect')
def handle_disconnect():
    print('Client disconnected')

# ==================== 启动服务器 ====================

def main():
    parser = argparse.ArgumentParser(description="Agent系统可视化后端")
    parser.add_argument("--host", default="0.0.0.0", help="监听地址")
    parser.add_argument("--port", type=int, default=5000, help="监听端口")
    parser.add_argument("--debug", action="store_true", help="调试模式")
    args = parser.parse_args()
    
    print(f"""
    ╔═══════════════════════════════════════════════════════════════╗
    ║           Agent智能体系统 可视化后端服务器                    ║
    ╠═══════════════════════════════════════════════════════════════╣
    ║  地址: http://{args.host}:{args.port}                        ║
    ║  API文档: http://{args.host}:{args.port}/api/status          ║
    ║  调试模式: {args.debug}                                      ║
    ║  基础目录: {BASE_DIR}                                        ║
    ║  提示词目录: {PROMPTS_DIR}                                   ║
    ║  提示词文件存在: {Path(PROMPTS_DIR / 'local_tool_agent.txt').exists()} ║
    ╚═══════════════════════════════════════════════════════════════╝
    """)
    
    socketio.run(app, host=args.host, port=args.port, debug=args.debug)

if __name__ == "__main__":
    main()