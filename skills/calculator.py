from __future__ import annotations

import ast
import math
import operator
from typing import Any

from errors.skill_exceptions import (
    CalcDivisionByZeroError,
    CalcExponentError,
    CalcOverflowError,
    CalcSyntaxError,
    CalcUnsupportedError,
    CodeInjectionError,
    ParamTypeError,
    ParamValueError,
)


_BINARY_OPERATORS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_UNARY_OPERATORS = {ast.UAdd: operator.pos, ast.USub: operator.neg}

# 危险模式：用于在解析前拦截代码注入尝试
_DANGEROUS_PATTERNS = (
    "__import__",
    "exec(",
    "eval(",
    "compile(",
    "globals(",
    "locals(",
    "getattr(",
    "open(",
)

_MAX_EXPRESSION_LEN = 200
_MAX_EXPONENT = 12
_MAX_RESULT = 1e100


def _evaluate(node: ast.AST, expression: str) -> int | float:
    "Calculate a mathematical expression. "
    if isinstance(node, ast.Expression):
        return _evaluate(node.body, expression)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        return node.value
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY_OPERATORS:
        return _UNARY_OPERATORS[type(node.op)](_evaluate(node.operand, expression))
    if isinstance(node, ast.BinOp) and type(node.op) in _BINARY_OPERATORS:
        left = _evaluate(node.left, expression)
        right = _evaluate(node.right, expression)
        if isinstance(node.op, (ast.Div, ast.FloorDiv, ast.Mod)) and right == 0:
            raise CalcDivisionByZeroError(expression)
        if isinstance(node.op, ast.Pow) and abs(right) > _MAX_EXPONENT:
            raise CalcExponentError(expression, right, _MAX_EXPONENT)
        result = _BINARY_OPERATORS[type(node.op)](left, right)
        if isinstance(result, complex) or not math.isfinite(float(result)) or abs(result) > _MAX_RESULT:
            raise CalcOverflowError(expression, result, _MAX_RESULT)
        return result
    raise CalcUnsupportedError(type(node).__name__, expression)


def calculator(expression: str) -> dict[str, Any]:

    """
        支持的运算：+、-、*、/、//、%、**（幂）、一元 +、一元 -
    限制：表达式 ≤200 字符，指数 ≤12，结果 ≤1e100

    Args:
        expression: 数学表达式字符串，如 "23 * 17 + 9" 或 "(1+2)*3"

    Returns:
        {"result": <int|float>}  — 计算结果

    Raises:
        ParamTypeError: expression 不是字符串
        ParamValueError: expression 是空串
        CalcSyntaxError: 表达式过长或包含语法错误
        CodeInjectionError: 检测到危险模式（__import__/eval 等）
        CalcDivisionByZeroError: 除零
        CalcExponentError: 指数 > 12
        CalcOverflowError: 结果溢出
        CalcUnsupportedError: 不支持的操作
    """
    
    # === 阶段0：参数校验（ParamError 系列）===
    if not isinstance(expression, str):
        raise ParamTypeError("expression", "str", type(expression).__name__)
    if not expression.strip():
        raise ParamValueError("expression", "must be a non-empty string", expression)
    if len(expression) > _MAX_EXPRESSION_LEN:
        raise CalcSyntaxError(
            expression,
            f"expression is too long (max {_MAX_EXPRESSION_LEN} chars)",
        )

    # === 防线1：危险模式字符串扫描 ===
    for pattern in _DANGEROUS_PATTERNS:
        if pattern in expression:
            raise CodeInjectionError(expression, pattern)

    # === 防线2：AST 解析（mode="eval" 只允许单个表达式）===
    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError as exc:
        raise CalcSyntaxError(expression, "invalid arithmetic expression", exc) from exc

    # === 防线3：白名单 AST 遍历求值 ===
    return {"result": _evaluate(tree, expression)}
