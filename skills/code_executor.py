"""B2 进阶要求2：代码执行 Skill，限制沙箱。

两层防御：
1. AST 编译期白名单：递归遍历 AST，禁止 import / 危险内置 / dunder 属性 /
   函数与类定义 / 闭包逃逸节点。
2. 运行期受限 builtins：exec 时 globals 只含白名单内置函数，
   无 __import__ / open / eval / exec 等；print 输出受限大小。

执行在 daemon worker 线程中，配合 _guards.run_with_timeout 实现超时
（Windows 无 signal.alarm）。超时后 worker 仍可能跑，但 globals 无
文件 IO 与 import 入口，无法造成破坏。
"""

from __future__ import annotations

import ast
from io import StringIO
from time import perf_counter
from typing import Any

from skills._guards import run_with_timeout
from errors.skill_exceptions import (
    ExecCompileError,
    ExecOutputTooLargeError,
    ExecRuntimeError,
    ParamTypeError,
    ParamValueError,
    SecurityForbiddenBuiltinError,
    SecurityForbiddenImportError,
)


# ---- 参数范围限制 ----
_MAX_CODE_LEN = 5000       # 代码最大字符数（防止超大 payload）
_MIN_TIMEOUT = 0.1          # 最短超时（防止传 0 造成死锁）
_MAX_TIMEOUT = 30.0         # 最长超时（防止单个请求霸占资源）
_MIN_OUTPUT = 1
_MAX_OUTPUT = 100000       # 最大输出字符数上限
_DEFAULT_TIMEOUT = 5.0      # 默认超时
_DEFAULT_MAX_OUTPUT = 10000 # 默认输出限制

# 沙箱禁止调用的内置函数名（编译期拦截）
_FORBIDDEN_BUILTINS = frozenset({
    "open", "exec", "eval", "compile", "__import__",
    "globals", "locals", "vars", "dir",
    "getattr", "setattr", "delattr", "hasattr",
    "exit", "quit", "breakpoint", "input",
    "memoryview", "bytearray",
})

# 运行期白名单 builtins（exec globals["__builtins__"] 只含这些）
_SAFE_BUILTINS = {
    "abs": abs, "min": min, "max": max, "sum": sum,
    "len": len, "range": range, "enumerate": enumerate, "zip": zip,
    "sorted": sorted, "reversed": reversed, "round": round,
    "all": all, "any": any, "map": map, "filter": filter,
    "int": int, "float": float, "str": str, "bool": bool,
    "list": list, "dict": dict, "set": set, "tuple": tuple, "frozenset": frozenset,
    "isinstance": isinstance, "type": type,
    "True": True, "False": False, "None": None,
}


def _check_ast_safety(node: ast.AST, code: str) -> None:
    """递归检查 AST 节点是否在白名单内，违规则抛 SecurityError 子类。"""
    # 禁止 import
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        module = ""
        if isinstance(node, ast.Import):
            module = node.names[0].name if node.names else ""
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
        raise SecurityForbiddenImportError(code, module)
    # 禁止函数/类/Lambda 定义（防闭包逃逸）
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
        raise SecurityForbiddenBuiltinError(code, f"<def {type(node).__name__}>", type(node).__name__)
    # 禁止 global / nonlocal 声明
    if isinstance(node, (ast.Global, ast.Nonlocal)):
        raise SecurityForbiddenBuiltinError(code, f"<{type(node).__name__}>", type(node).__name__)
    # 禁止 yield / await（生成器与协程）
    if isinstance(node, (ast.Yield, ast.YieldFrom, ast.Await)):
        raise SecurityForbiddenBuiltinError(code, f"<{type(node).__name__}>", type(node).__name__)
    # 禁止调用危险内置函数
    if isinstance(node, ast.Call):
        func = node.func
        if isinstance(func, ast.Name) and func.id in _FORBIDDEN_BUILTINS:
            raise SecurityForbiddenBuiltinError(code, func.id, "Call")
        if isinstance(func, ast.Attribute):
            attr = func.attr
            if attr in _FORBIDDEN_BUILTINS or attr.startswith("__"):
                raise SecurityForbiddenBuiltinError(code, attr, "Call")
    # 禁止 dunder 属性访问
    if isinstance(node, ast.Attribute) and node.attr.startswith("__"):
        raise SecurityForbiddenBuiltinError(code, node.attr, "Attribute")
    # 递归检查所有子节点
    for child in ast.iter_child_nodes(node):
        _check_ast_safety(child, code)

"""创建受限 print 函数：输出写入 StringIO 而非 stdout。"""
def _make_safe_print(buf: StringIO, limit: int, code: str):
    """返回受限 print：写入 StringIO，超限抛 ExecOutputTooLargeError。"""
    def _safe_print(*args: Any, **kwargs: Any) -> None:
        sep = kwargs.get("sep", " ")
        end = kwargs.get("end", "\n")
        text = sep.join(str(a) for a in args) + end
        buf.write(text)
        if buf.tell() > limit:
            raise ExecOutputTooLargeError(code, buf.tell(), limit)
    return _safe_print


def _run_sandbox(code: str, compiled: Any, max_output_chars: int) -> dict[str, Any]:
    """在受限 globals 中执行编译后的 code 对象，返回 {stdout, result}。"""
    buf = StringIO()
    safe_builtins = dict(_SAFE_BUILTINS)
    safe_builtins["print"] = _make_safe_print(buf, max_output_chars, code)
    globals_dict: dict[str, Any] = {"__builtins__": safe_builtins, "__name__": "__sandbox__"}
    locals_dict: dict[str, Any] = {}

    try:
        exec(compiled, globals_dict, locals_dict)  # noqa: S102  受限沙箱执行
    except ExecOutputTooLargeError:
        raise
    except BaseException as exc:  # noqa: BLE001  沙箱内异常统一包装
        raise ExecRuntimeError(code, f"{type(exc).__name__}: {exc}", exc) from exc

    # 取最后一个表达式语句的值作为 result（IPython 魔术简化版）。
    # 仅当最后一条是"纯表达式"（非函数调用）时才单独 eval 求值，
    # 否则跳过——避免对末尾的 print(...) 调用重复求值导致重复输出。
    result = None
    try:
        tree = ast.parse(code)
    except SyntaxError:
        pass
    else:
        last = tree.body[-1] if tree.body else None
        if isinstance(last, ast.Expr) and not isinstance(last.value, ast.Call):
            last_expr = ast.Expression(body=last.value)
            try:
                result = eval(compile(last_expr, "<sandbox>", "eval"), globals_dict, locals_dict)  # noqa: S307
            except BaseException:
                result = None
    return {"stdout": buf.getvalue(), "result": result}


def code_executor(
    code: str,
    *,
    timeout_seconds: float = _DEFAULT_TIMEOUT,
    max_output_chars: int = _DEFAULT_MAX_OUTPUT,
) -> dict[str, Any]:
    """
    在受限沙箱中执行 Python 代码片段。

    Args:
        code: 要执行的 Python 代码字符串
        timeout_seconds: 超时秒数（0.1-30，默认5）
        max_output_chars: 最大输出字符数（1-100000，默认10000）

    Returns:
        {"stdout", "result", "executed", "code_length", "elapsed_ms"}

    Raises:
        ParamTypeError / ParamValueError: 参数校验失败
        SecurityForbiddenImportError: 沙箱禁止 import
        SecurityForbiddenBuiltinError: 沙箱禁止的内置函数/dunder
        ExecCompileError: 代码编译失败
        ExecRuntimeError: 沙箱内运行时错误
        ExecOutputTooLargeError: 输出超限
        SystemTimeoutError: 执行超时
    """
    if not isinstance(code, str):
        raise ParamTypeError("code", "str", type(code).__name__)
    if not code.strip():
        raise ParamValueError("code", "must be a non-empty string", code)
    if len(code) > _MAX_CODE_LEN:
        raise ParamValueError("code", f"code too long (max {_MAX_CODE_LEN} chars)", code)
    if not isinstance(timeout_seconds, (int, float)) or isinstance(timeout_seconds, bool):
        raise ParamTypeError("timeout_seconds", "number", type(timeout_seconds).__name__)
    if not (_MIN_TIMEOUT <= timeout_seconds <= _MAX_TIMEOUT):
        raise ParamValueError("timeout_seconds", f"must be in [{_MIN_TIMEOUT}, {_MAX_TIMEOUT}]", timeout_seconds)
    if not isinstance(max_output_chars, int) or isinstance(max_output_chars, bool):
        raise ParamTypeError("max_output_chars", "int", type(max_output_chars).__name__)
    if not (_MIN_OUTPUT <= max_output_chars <= _MAX_OUTPUT):
        raise ParamValueError("max_output_chars", f"must be in [{_MIN_OUTPUT}, {_MAX_OUTPUT}]", max_output_chars)

    # 第一层：AST 编译期安全检查
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        raise ExecCompileError(code, f"syntax error: {exc.msg}", exc) from exc
    _check_ast_safety(tree, code)
    try:
        compiled = compile(tree, "<sandbox>", "exec")
    except SyntaxError as exc:
        raise ExecCompileError(code, f"compile failed: {exc.msg}", exc) from exc

    # 第二层：运行期受限执行 + 超时
    start = perf_counter()
    sandbox_result = run_with_timeout(
        _run_sandbox,
        args=(code, compiled, max_output_chars),
        timeout_seconds=timeout_seconds,
        skill_name="code_executor",
    )
    elapsed_ms = round((perf_counter() - start) * 1000, 3)
    return {
        "stdout": sandbox_result["stdout"],
        "result": sandbox_result["result"],
        "executed": True,
        "code_length": len(code),
        "elapsed_ms": elapsed_ms,
    }
