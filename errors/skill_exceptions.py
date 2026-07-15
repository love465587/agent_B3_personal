"""B2 模块结构化异常类。

所有 Skill 抛出的异常都继承自 SkillError，携带 error_code、message、
details、cause 四个字段，并可通过 to_dict() 序列化为 SkillResult.error。
"""

from __future__ import annotations

from typing import Any

from .error_codes import ErrorCode


class SkillError(Exception):
    """所有 Skill 异常的基类。"""

    def __init__(
        self,
        error_code: str,
        message: str,
        details: dict[str, Any] | None = None,
        cause: Exception | None = None,
    ):
        super().__init__(message)
        self.error_code = error_code
        self.message = message
        self.details = details or {}
        self.cause = cause

    def to_dict(self) -> dict[str, Any]:
        """转换为 SkillResult.error 字段所需的结构。"""
        result: dict[str, Any] = {
            "error_code": self.error_code,
            "message": self.message,
            "details": self.details,
        }
        if self.cause is not None:
            result["cause"] = {
                "type": type(self.cause).__name__,
                "message": str(self.cause),
            }
        return result


# ============ 参数相关异常 ============

class ParamError(SkillError):
    """参数错误基类。"""


class ParamMissingError(ParamError):
    def __init__(self, param_name: str):
        super().__init__(
            error_code=ErrorCode.PARAM_MISSING,
            message=f"missing required parameter: {param_name}",
            details={"param_name": param_name},
        )


class ParamTypeError(ParamError):
    def __init__(self, param_name: str, expected_type: str, actual_type: str):
        super().__init__(
            error_code=ErrorCode.PARAM_INVALID_TYPE,
            message=f"parameter '{param_name}' must be {expected_type}, got {actual_type}",
            details={
                "param_name": param_name,
                "expected_type": expected_type,
                "actual_type": actual_type,
            },
        )


class ParamValueError(ParamError):
    def __init__(self, param_name: str, reason: str, value: Any | None = None):
        super().__init__(
            error_code=ErrorCode.PARAM_INVALID_VALUE,
            message=f"parameter '{param_name}' is invalid: {reason}",
            details={"param_name": param_name, "reason": reason, "value": value},
        )


class ParamFormatError(ParamError):
    def __init__(self, param_name: str, reason: str, expected: str):
        super().__init__(
            error_code=ErrorCode.PARAM_FORMAT_ERROR,
            message=f"parameter '{param_name}' has invalid format: {reason}",
            details={"param_name": param_name, "reason": reason, "expected_format": expected},
        )


# ============ 文件相关异常 ============

class FileError(SkillError):
    """文件错误基类。"""


class FileNotFoundError(FileError):  # noqa: A001  覆盖内置名，便于 Skill 统一抛出
    def __init__(self, file_path: str):
        super().__init__(
            error_code=ErrorCode.FILE_NOT_FOUND,
            message=f"file not found: {file_path}",
            details={"file_path": file_path},
        )


class FileFormatError(FileError):
    def __init__(self, file_path: str, supported: list[str]):
        super().__init__(
            error_code=ErrorCode.FILE_INVALID_FORMAT,
            message=f"unsupported file format: {file_path}",
            details={"file_path": file_path, "supported_extensions": supported},
        )


class FileReadError(FileError):
    def __init__(self, file_path: str, reason: str, cause: Exception | None = None):
        super().__init__(
            error_code=ErrorCode.FILE_READ_ERROR,
            message=f"failed to read file: {file_path} ({reason})",
            details={"file_path": file_path, "reason": reason},
            cause=cause,
        )


class FileTooLargeError(FileError):
    def __init__(self, file_path: str, file_size: int, max_bytes: int):
        super().__init__(
            error_code=ErrorCode.FILE_TOO_LARGE,
            message=f"file too large: {file_path} ({file_size} > {max_bytes} bytes)",
            details={"file_path": file_path, "file_size": file_size, "max_bytes": max_bytes},
        )


# ============ 计算相关异常 ============

class CalcError(SkillError):
    """计算错误基类。"""


class CalcSyntaxError(CalcError):
    def __init__(self, expression: str, detail: str, cause: Exception | None = None):
        super().__init__(
            error_code=ErrorCode.CALC_SYNTAX_ERROR,
            message=f"invalid arithmetic expression: {detail}",
            details={"expression": expression, "detail": detail},
            cause=cause,
        )


class CalcOverflowError(CalcError):
    def __init__(self, expression: str, result: Any, limit: float = 1e100):
        super().__init__(
            error_code=ErrorCode.CALC_OVERFLOW,
            message="calculation result is out of range",
            details={
                "expression": expression,
                "result": result,
                "max_allowed": limit,
            },
        )


class CalcExponentError(CalcError):
    def __init__(self, expression: str, exponent: float, limit: int = 12):
        super().__init__(
            error_code=ErrorCode.CALC_OVERFLOW,
            message=f"exponent magnitude must not exceed {limit}",
            details={"expression": expression, "exponent": exponent, "limit": limit},
        )


class CalcDivisionByZeroError(CalcError):
    def __init__(self, expression: str = ""):
        super().__init__(
            error_code=ErrorCode.CALC_DIVISION_BY_ZERO,
            message="division by zero",
            details={"expression": expression},
        )


class CalcUnsupportedError(CalcError):
    def __init__(self, node_type: str, expression: str = ""):
        super().__init__(
            error_code=ErrorCode.CALC_UNSUPPORTED,
            message=f"unsupported expression element: {node_type}",
            details={"node_type": node_type, "expression": expression},
        )


# ============ 搜索相关异常 ============

class SearchError(SkillError):
    """搜索错误基类。"""


class SearchDirNotFoundError(SearchError):
    def __init__(self, root_dir: str):
        super().__init__(
            error_code=ErrorCode.SEARCH_DIR_NOT_FOUND,
            message=f"search directory not found: {root_dir}",
            details={"root_dir": root_dir},
        )


class SearchRegexError(SearchError):
    def __init__(self, pattern: str, reason: str, cause: Exception | None = None):
        super().__init__(
            error_code=ErrorCode.SEARCH_REGEX_INVALID,
            message=f"invalid regex pattern: {reason}",
            details={"pattern": pattern, "reason": reason},
            cause=cause,
        )


class SearchNoResultsError(SearchError):
    """可恢复错误：无匹配结果，B3 可据此重试或换关键词。"""

    def __init__(self, query: str, root_dir: str):
        super().__init__(
            error_code=ErrorCode.SEARCH_NO_RESULTS,
            message="no matching files found",
            details={"query": query, "root_dir": root_dir},
        )


# ============ 转换相关异常 ============

class ConvertError(SkillError):
    """转换错误基类。"""


class ConvertFormatError(ConvertError):
    def __init__(self, target_format: str, supported: list[str]):
        super().__init__(
            error_code=ErrorCode.CONVERT_UNSUPPORTED_FORMAT,
            message=f"target_format must be one of {supported}, got {target_format!r}",
            details={"target_format": target_format, "supported": supported},
        )


class ConvertParseError(ConvertError):
    def __init__(self, reason: str, cause: Exception | None = None):
        super().__init__(
            error_code=ErrorCode.CONVERT_PARSE_ERROR,
            message=f"failed to parse text: {reason}",
            details={"reason": reason},
            cause=cause,
        )


# ============ 安全相关异常 ============

class SecurityError(SkillError):
    """安全错误基类。"""


class CodeInjectionError(SecurityError):
    def __init__(self, expression: str, detected_pattern: str):
        super().__init__(
            error_code=ErrorCode.SECURITY_CODE_INJECTION,
            message="potential code injection detected",
            details={
                "expression": expression,
                "detected_pattern": detected_pattern,
            },
        )


class PathTraversalError(SecurityError):
    def __init__(self, path: str):
        super().__init__(
            error_code=ErrorCode.SECURITY_PATH_TRAVERSAL,
            message=f"path escapes data root: {path}",
            details={"path": path},
        )


class SecurityForbiddenBuiltinError(SecurityError):
    def __init__(self, code: str, forbidden: str, node_type: str = "Call"):
        super().__init__(
            error_code=ErrorCode.SECURITY_FORBIDDEN_BUILTIN,
            message=f"forbidden builtin '{forbidden}' in sandbox",
            details={"code": code, "forbidden": forbidden, "node_type": node_type},
        )


class SecurityForbiddenImportError(SecurityError):
    def __init__(self, code: str, module: str = ""):
        super().__init__(
            error_code=ErrorCode.SECURITY_FORBIDDEN_IMPORT,
            message="import is forbidden in sandbox",
            details={"code": code, "module": module},
        )


# ============ 执行相关异常 (EXEC) ============

class ExecError(SkillError):
    """代码执行错误基类。"""


class ExecCompileError(ExecError):
    def __init__(self, code: str, reason: str, cause: Exception | None = None):
        super().__init__(
            error_code=ErrorCode.EXEC_COMPILE_ERROR,
            message=f"failed to compile code: {reason}",
            details={"code": code, "reason": reason},
            cause=cause,
        )


class ExecRuntimeError(ExecError):
    def __init__(self, code: str, reason: str, cause: Exception | None = None):
        super().__init__(
            error_code=ErrorCode.EXEC_RUNTIME_ERROR,
            message=f"runtime error in sandbox: {reason}",
            details={"code": code, "reason": reason},
            cause=cause,
        )


class ExecOutputTooLargeError(ExecError):
    def __init__(self, code: str, output_size: int, limit: int):
        super().__init__(
            error_code=ErrorCode.EXEC_OUTPUT_TOO_LARGE,
            message="sandbox output exceeds limit",
            details={"code": code, "output_size": output_size, "limit": limit},
        )


# ============ 系统相关异常 (SYSTEM 扩展) ============

class SystemError(SkillError):
    """系统错误基类。"""


class SystemTimeoutError(SystemError):
    def __init__(self, skill_name: str, timeout_seconds: float):
        super().__init__(
            error_code=ErrorCode.SYSTEM_TIMEOUT,
            message=f"skill '{skill_name}' timed out after {timeout_seconds}s",
            details={"skill_name": skill_name, "timeout_seconds": timeout_seconds},
        )


class SystemMemoryLimitError(SystemError):
    def __init__(self, skill_name: str, used: int, limit: int):
        super().__init__(
            error_code=ErrorCode.SYSTEM_MEMORY_LIMIT,
            message=f"skill '{skill_name}' exceeded memory/resource limit",
            details={"skill_name": skill_name, "used": used, "limit": limit},
        )
