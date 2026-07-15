"""B2 模块标准错误码定义。

错误码按类别分组，命名采用 `CATEGORY_DETAIL` 形式，便于 B3/B1
按类别做错误码路由（如对 PARAM_* 错误重新询问用户、对 FILE_* 错误
提示路径、对 SECURITY_* 错误告警）。
"""

from __future__ import annotations


class ErrorCode:
    """标准错误码常量（共 28 个，覆盖 8 大类）。"""

    # ---- 参数错误 (PARAM) ----
    PARAM_MISSING = "PARAM_MISSING"                   # 缺少必填参数
    PARAM_INVALID_TYPE = "PARAM_INVALID_TYPE"         # 参数类型错误
    PARAM_INVALID_VALUE = "PARAM_INVALID_VALUE"       # 参数值无效（空串、负数等）
    PARAM_OUT_OF_RANGE = "PARAM_OUT_OF_RANGE"         # 参数超出允许范围
    PARAM_FORMAT_ERROR = "PARAM_FORMAT_ERROR"         # 参数格式错误（日期、正则等）

    # ---- 文件错误 (FILE) ----
    FILE_NOT_FOUND = "FILE_NOT_FOUND"                 # 文件不存在
    FILE_ACCESS_DENIED = "FILE_ACCESS_DENIED"         # 文件访问被拒绝
    FILE_INVALID_FORMAT = "FILE_INVALID_FORMAT"       # 文件扩展名/格式不支持
    FILE_READ_ERROR = "FILE_READ_ERROR"               # 文件读取失败（编码、IO 等）
    FILE_TOO_LARGE = "FILE_TOO_LARGE"                 # 文件过大

    # ---- 计算错误 (CALC) ----
    CALC_SYNTAX_ERROR = "CALC_SYNTAX_ERROR"           # 表达式语法错误
    CALC_OVERFLOW = "CALC_OVERFLOW"                   # 结果溢出或指数超限
    CALC_DIVISION_BY_ZERO = "CALC_DIVISION_BY_ZERO"   # 除零
    CALC_UNSUPPORTED = "CALC_UNSUPPORTED"             # 不支持的运算符/节点

    # ---- 搜索错误 (SEARCH) ----
    SEARCH_DIR_NOT_FOUND = "SEARCH_DIR_NOT_FOUND"     # 搜索目录不存在
    SEARCH_REGEX_INVALID = "SEARCH_REGEX_INVALID"     # 正则表达式非法
    SEARCH_NO_RESULTS = "SEARCH_NO_RESULTS"           # 无匹配结果（可恢复）

    # ---- 转换错误 (CONVERT) ----
    CONVERT_UNSUPPORTED_FORMAT = "CONVERT_UNSUPPORTED_FORMAT"  # 不支持的目标格式
    CONVERT_PARSE_ERROR = "CONVERT_PARSE_ERROR"       # 文本解析失败

    # ---- 安全错误 (SECURITY) ----
    SECURITY_CODE_INJECTION = "SECURITY_CODE_INJECTION"        # 代码注入
    SECURITY_PATH_TRAVERSAL = "SECURITY_PATH_TRAVERSAL"        # 路径越界遍历
    SECURITY_FORBIDDEN_BUILTIN = "SECURITY_FORBIDDEN_BUILTIN"  # 沙箱禁止的内置函数
    SECURITY_FORBIDDEN_IMPORT = "SECURITY_FORBIDDEN_IMPORT"    # 沙箱禁止 import

    # ---- 执行错误 (EXEC) ----
    EXEC_COMPILE_ERROR = "EXEC_COMPILE_ERROR"         # 代码编译失败
    EXEC_RUNTIME_ERROR = "EXEC_RUNTIME_ERROR"         # 沙箱内运行时错误
    EXEC_OUTPUT_TOO_LARGE = "EXEC_OUTPUT_TOO_LARGE"   # 输出超过限制

    # ---- 系统错误 (SYSTEM) ----
    SYSTEM_INTERNAL_ERROR = "SYSTEM_INTERNAL_ERROR"   # 未预期的内部错误
    SYSTEM_TIMEOUT = "SYSTEM_TIMEOUT"                 # 执行超时
    SYSTEM_MEMORY_LIMIT = "SYSTEM_MEMORY_LIMIT"       # 内存/资源超限


# 错误码 -> 类别前缀映射，用于日志聚合统计
ERROR_CATEGORIES = {
    "PARAM": "参数错误",
    "FILE": "文件错误",
    "CALC": "计算错误",
    "SEARCH": "搜索错误",
    "CONVERT": "转换错误",
    "SECURITY": "安全错误",
    "EXEC": "执行错误",
    "SYSTEM": "系统错误",
}


def category_of(error_code: str) -> str:
    """从错误码提取类别前缀，如 'CALC_OVERFLOW' -> 'CALC'。"""
    return error_code.split("_", 1)[0] if error_code else "SYSTEM"
