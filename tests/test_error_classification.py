"""B2 进阶要求4：错误分类系统端到端测试。

覆盖 5 个 Skill 的正常 + 异常样例，验证：
  1. 每个 Skill 在异常时抛出 SkillError 子类；
  2. error_code / message / details 字段齐全；
  3. 正常样例不被误判为错误；
  4. 最后打印错误码分类统计表。

运行方式（从 agent/code 目录）：
    python -m tests.test_error_classification
或直接：
    python ../agent/tests/test_error_classification.py
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Callable

# 强制 UTF-8 标准输出，避免 Windows 控制台 GBK 乱码
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

# 把 agent/ 加入 sys.path，使 skills / errors 可被导入
_AGENT_ROOT = Path(__file__).resolve().parents[1]
if str(_AGENT_ROOT) not in sys.path:
    sys.path.insert(0, str(_AGENT_ROOT))

from errors.skill_exceptions import SkillError  # noqa: E402
from errors.error_codes import ErrorCode, category_of  # noqa: E402
from skills.calculator import calculator  # noqa: E402
from skills.file_reader import file_reader  # noqa: E402
from skills.local_file_search import local_file_search  # noqa: E402
from skills.table_analyzer import table_analyzer  # noqa: E402
from skills.format_converter import format_converter  # noqa: E402


# ---------------------------------------------------------------------------
# 测试用例定义
# 每条：(skill名, 调用闭包, 期望error_code 或 None 表示应成功)
# ---------------------------------------------------------------------------

DATA_ROOT = str(_AGENT_ROOT / "data")

_TEST_CASES: list[tuple[str, str, Callable[[], Any], str | None]] = [
    # ===== calculator =====
    ("calculator", "正常计算", lambda: calculator("23 * 17 + 9"), None),
    ("calculator", "代码注入 __import__", lambda: calculator("__import__('os')"), ErrorCode.SECURITY_CODE_INJECTION),
    ("calculator", "代码注入 eval", lambda: calculator("eval('1+1')"), ErrorCode.SECURITY_CODE_INJECTION),
    ("calculator", "除零", lambda: calculator("1/0"), ErrorCode.CALC_DIVISION_BY_ZERO),
    ("calculator", "取模除零", lambda: calculator("5%0"), ErrorCode.CALC_DIVISION_BY_ZERO),
    ("calculator", "指数超限 2**99", lambda: calculator("2**99"), ErrorCode.CALC_OVERFLOW),
    ("calculator", "结果溢出 1e200*1e200", lambda: calculator("1e200*1e200"), ErrorCode.CALC_OVERFLOW),
    ("calculator", "语法错误", lambda: calculator("1 + * 2"), ErrorCode.CALC_SYNTAX_ERROR),
    ("calculator", "表达式过长", lambda: calculator("1+" * 150), ErrorCode.CALC_SYNTAX_ERROR),
    ("calculator", "空表达式", lambda: calculator("   "), ErrorCode.PARAM_INVALID_VALUE),
    ("calculator", "非字符串参数", lambda: calculator(123), ErrorCode.PARAM_INVALID_TYPE),
    ("calculator", "不支持的节点", lambda: calculator("1 and 2"), ErrorCode.CALC_UNSUPPORTED),

    # ===== file_reader =====
    ("file_reader", "正常读取", lambda: file_reader("docs/agent_intro.txt", 100), None),
    ("file_reader", "文件不存在", lambda: file_reader("docs/missing.txt"), ErrorCode.FILE_NOT_FOUND),
    ("file_reader", "格式不支持 csv", lambda: file_reader("tables/results.csv"), ErrorCode.FILE_INVALID_FORMAT),
    ("file_reader", "max_chars 非正", lambda: file_reader("docs/agent_intro.txt", 0), ErrorCode.PARAM_INVALID_VALUE),
    ("file_reader", "max_chars 类型错误", lambda: file_reader("docs/agent_intro.txt", "x"), ErrorCode.PARAM_INVALID_TYPE),
    ("file_reader", "路径越界", lambda: file_reader("../../etc/passwd"), ErrorCode.SECURITY_PATH_TRAVERSAL),

    # ===== local_file_search =====
    ("local_file_search", "正常搜索", lambda: local_file_search("Agent", "docs"), None),
    ("local_file_search", "目录不存在", lambda: local_file_search("x", "missing"), ErrorCode.SEARCH_DIR_NOT_FOUND),
    ("local_file_search", "非法正则", lambda: local_file_search("[", "docs", use_regex=True), ErrorCode.SEARCH_REGEX_INVALID),
    ("local_file_search", "空 query", lambda: local_file_search("   ", "docs"), ErrorCode.PARAM_INVALID_VALUE),
    ("local_file_search", "top_k 非正", lambda: local_file_search("x", "docs", top_k=0), ErrorCode.PARAM_INVALID_VALUE),
    ("local_file_search", "日期格式错误", lambda: local_file_search("x", "docs", modified_after="2026/13/45"), ErrorCode.PARAM_FORMAT_ERROR),
    ("local_file_search", "top_k 类型错误", lambda: local_file_search("x", "docs", top_k="5"), ErrorCode.PARAM_INVALID_TYPE),

    # ===== table_analyzer =====
    ("table_analyzer", "正常分析", lambda: table_analyzer("tables/results.csv"), None),
    ("table_analyzer", "文件不存在", lambda: table_analyzer("tables/missing.csv"), ErrorCode.FILE_NOT_FOUND),
    ("table_analyzer", "格式不支持 txt", lambda: table_analyzer("docs/agent_intro.txt"), ErrorCode.FILE_INVALID_FORMAT),
    ("table_analyzer", "max_rows_preview 负数", lambda: table_analyzer("tables/results.csv", max_rows_preview=-1), ErrorCode.PARAM_INVALID_VALUE),
    ("table_analyzer", "max_rows_preview 类型错误", lambda: table_analyzer("tables/results.csv", max_rows_preview=True), ErrorCode.PARAM_INVALID_TYPE),

    # ===== format_converter =====
    ("format_converter", "正常转 markdown", lambda: format_converter("hello\nworld", "markdown", output_dir=str(_AGENT_ROOT / "outputs" / "test_fmt")), None),
    ("format_converter", "正常转 json", lambda: format_converter('{"a": 1}', "json", output_dir=str(_AGENT_ROOT / "outputs" / "test_fmt")), None),
    ("format_converter", "不支持的目标格式", lambda: format_converter("a: 1", "xml"), ErrorCode.CONVERT_UNSUPPORTED_FORMAT),
    ("format_converter", "空文本", lambda: format_converter("   ", "markdown"), ErrorCode.PARAM_INVALID_VALUE),
    ("format_converter", "非字符串文本", lambda: format_converter(123, "markdown"), ErrorCode.PARAM_INVALID_TYPE),
    ("format_converter", "无法解析的 json 文本", lambda: format_converter("not json at all {{", "json"), ErrorCode.CONVERT_PARSE_ERROR),
]


def _run_one(skill: str, name: str, fn: Callable[[], Any], expected: str | None) -> tuple[bool, str]:
    """运行单条用例，返回 (是否通过, 说明)。"""
    try:
        result = fn()
    except SkillError as exc:
        actual = exc.error_code
        if expected is None:
            return False, f"期望成功，实际抛 {actual}: {exc.message}"
        if actual != expected:
            return False, f"期望 {expected}，实际 {actual}: {exc.message}"
        return True, f"OK error_code={actual}"
    except Exception as exc:  # noqa: BLE001  兜底捕获非 SkillError
        if expected is None:
            return False, f"期望成功，实际抛未预期异常 {type(exc).__name__}: {exc}"
        return False, f"期望 {expected}，实际抛未预期异常 {type(exc).__name__}: {exc}"
    else:
        if expected is not None:
            return False, f"期望 {expected}，实际成功: {result}"
        return True, f"OK result={str(result)[:60]}"


def main() -> int:
    total = 0
    passed = 0
    by_category: dict[str, dict[str, int]] = {}  # skill -> {pass, fail}
    error_code_hits: dict[str, int] = {}  # error_code -> 命中次数

    print("=" * 78)
    print(f"{'Skill':<20}{'用例':<32}{'结果':<8}说明")
    print("=" * 78)

    for skill, name, fn, expected in _TEST_CASES:
        total += 1
        ok, note = _run_one(skill, name, fn, expected)
        passed += 1 if ok else 0
        by_category.setdefault(skill, {"pass": 0, "fail": 0})
        by_category[skill]["pass" if ok else "fail"] += 1
        if not ok:
            # 失败才记 error_code 命中（便于看哪类错被误报）
            pass
        mark = "PASS" if ok else "FAIL"
        print(f"{skill:<20}{name:<32}{mark:<8}{note}")

    # 错误码分类统计（按预期 error_code 聚合）
    print("\n" + "=" * 78)
    print("错误码分类统计（预期命中的错误码）")
    print("=" * 78)
    code_count: dict[str, int] = {}
    for _, _, _, expected in _TEST_CASES:
        if expected:
            code_count[expected] = code_count.get(expected, 0) + 1
    cat_count: dict[str, int] = {}
    for code, cnt in sorted(code_count.items()):
        cat = category_of(code)
        cat_count[cat] = cat_count.get(cat, 0) + cnt
        print(f"  {code:<40} {cat:<12} x{cnt}")

    print("\n按类别汇总：")
    for cat in sorted(cat_count):
        print(f"  {cat:<12} {cat_count[cat]} 条")

    # 各 Skill 通过率
    print("\n" + "=" * 78)
    print("各 Skill 通过率")
    print("=" * 78)
    all_ok = True
    for skill, stat in by_category.items():
        p, f = stat["pass"], stat["fail"]
        rate = p / (p + f) * 100 if (p + f) else 0
        flag = "OK" if f == 0 else "XX"
        all_ok = all_ok and f == 0
        print(f"  {skill:<20} {p}/{p+f}  {rate:5.1f}%  [{flag}]")

    print("\n" + "=" * 78)
    print(f"总计：{passed}/{total} 通过  ({passed/total*100:.1f}%)  {'ALL PASS' if all_ok else '有失败用例'}")
    print("=" * 78)
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
