"""
相比基础版新增 5 个能力（即进阶要求1"增强现有Skill"的实现）：
1. 支持 9 种文件类型（txt/md/json/csv/py/js/html/css/xml）
2. 文件名 + 内容双重搜索（search_in_filename 参数）
3. 正则表达式匹配（use_regex 参数）
4. 文件修改时间过滤（modified_after 参数）
5. TF-IDF 改进评分（use_tfidf 参数）"""
from __future__ import annotations

import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from skills import resolve_data_path
from skills._guards import run_with_timeout
from errors.skill_exceptions import (
    ParamTypeError,
    ParamValueError,
    ParamFormatError,
    SearchDirNotFoundError,
    SearchRegexError,
)

# 默认搜索的文件类型（9 种常见文本格式）
DEFAULT_FILE_TYPES = [".txt", ".md", ".json", ".csv", ".py", ".js", ".html", ".css", ".xml"]
# 进阶要求5：遍历超时 15 秒
_SCAN_TIMEOUT_SECONDS = 15.0


def _snippet(text: str, terms: list[str], radius: int = 60) -> str:
    """提取第一个匹配关键词周围的文本片段。

    实现思路：找到所有关键词在文本中的最早出现位置（casefold
    忽略大小写），取该位置前后各 radius 个字符作为摘录片段。

    Args:
        text: 文件全文
        terms: 搜索关键词列表
        radius: 摘录半径（前后各取的字符数，共 radius*2）

    Returns:
        带 "..." 前后缀的摘录文本片段，内部换行替换为空格
    """
    lowered = text.casefold()
    # 找到每个关键词在文本中首次出现的位置
    positions = [lowered.find(term.casefold()) for term in terms]
    positions = [position for position in positions if position >= 0]
    # 以最早出现位置为中心，取 radius*2 的窗口
    start = max(0, (min(positions) if positions else 0) - radius)
    end = min(len(text), start + radius * 2)
    prefix = "..." if start else ""
    suffix = "..." if end < len(text) else ""
    return prefix + text[start:end].replace("\n", " ").strip() + suffix


def _calculate_tfidf_score(text: str, query_terms: list[str]) -> float:
    """简化版 TF-IDF 评分

    完整 TF-IDF 需要预计算所有文档的逆文档频率（IDF），此处用启发式
    公式作为替代：假设长词更稀有 → IDF 更高，短词更常见 → IDF 更低。

    公式：score = Σ (tf(term) * (1.0 + 5.0 / (len(term) + 1)))

    返回值放大 1000 倍，使其量级与简单词频评分（10-100+）可比。

    Args:
        text: 文档全文
        query_terms: 查询词列表

    Returns:
        浮点评分（已放大 1000 倍）
    """
    words = re.findall(r"\b\w+\b", text.lower())
    word_count = Counter(words)
    total_words = len(words)
    if total_words == 0:
        return 0.0
    score = 0.0
    for term in query_terms:
        # 词频 (TF)：term 出现次数 / 总词数
        tf = word_count.get(term, 0) / total_words
        # 逆文档频率 (IDF) 的启发式替代：长词更稀有
        idf = 1.0 + 5.0 / (len(term) + 1)
        score += tf * idf
    return score * 1000


def local_file_search(
    query: str,
    root_dir: str = "docs",
    file_types: list[str] | None = None,
    top_k: int = 5,
    *,
    data_root: str | None = None,
    # === 进阶要求1：新增增强参数 ===
    search_in_filename: bool = False,      # 是否在文件名中搜索
    use_regex: bool = False,                # 是否将 query 视为正则表达式
    modified_after: str | None = None,      # 时间过滤（ISO 格式：YYYY-MM-DD）
    use_tfidf: bool = False,                # 是否用 TF-IDF 评分替代简单词频
) -> dict[str, list[dict[str, Any]]]:
    """增强版本地文件搜索。

    搜索流程：
    1. 参数校验（query/top_k/日期格式）
    2. 路径解析 + 越界检查
    3. 编译匹配函数（正则或关键词）
    4. rglob 遍历目录（外包超时保护）
    5. 评分排序 + 截断 top_k

    Args:
        query: 搜索查询（普通关键词空格分隔，或正则表达式）
        root_dir: 相对 data_root 的目录，默认 "docs"
        file_types: 文件扩展名过滤，如 [".txt", ".md"]
        top_k: 返回前 k 个结果
        data_root: 数据根目录（由 B2/B3 自动注入）
        search_in_filename: 是否在文件名中搜索（进阶1）
        use_regex: 是否将 query 视为正则表达式（进阶1）
        modified_after: 只返回此日期后修改的文件（进阶1）
        use_tfidf: 是否使用 TF-IDF 评分（进阶1）

    Returns:
        {"results": [{"path": str, "score": float, "snippet": str, "match_type": str}]}
    """
    # ==================== 参数校验 ====================
    if not isinstance(query, str):
        raise ParamTypeError("query", "str", type(query).__name__)
    if not query.strip():
        raise ParamValueError("query", "must be a non-empty string", query)
    # top_k 必须是正整数（排除 bool，因为 bool 是 int 子类）
    if not isinstance(top_k, int) or isinstance(top_k, bool):
        raise ParamTypeError("top_k", "int", type(top_k).__name__)
    if top_k <= 0:
        raise ParamValueError("top_k", "must be a positive integer", top_k)

    # ==================== 路径解析 + 越界检查 ====================
    search_root, data_root_path = resolve_data_path(root_dir, data_root)
    if not search_root.is_dir():
        raise SearchDirNotFoundError(root_dir)

    # 规范化扩展名：统一去掉点号、转小写、再加回点号
    extensions = file_types or DEFAULT_FILE_TYPES
    normalized_extensions = {f".{item.lower().lstrip('.')}" for item in extensions}

    # ==================== 进阶1：时间过滤阈值 ====================
    time_threshold: datetime | None = None
    if modified_after:
        try:
            time_threshold = datetime.fromisoformat(modified_after)
            # 如果未指定时区，默认 UTC
            if time_threshold.tzinfo is None:
                time_threshold = time_threshold.replace(tzinfo=timezone.utc)
        except ValueError as exc:
            raise ParamFormatError("modified_after", str(exc), "YYYY-MM-DD") from exc

    # ==================== 进阶1：正则 vs 关键词匹配 ====================
    # 根据 use_regex 决定匹配策略。这里用闭包统一 match_func 接口：
    # match_func(text) -> bool，对内容/文件名都用同一个函数
    if use_regex:
        try:
            # re.IGNORECASE：不区分大小写
            pattern = re.compile(query, re.IGNORECASE)
        except re.error as exc:
            raise SearchRegexError(query, str(exc), exc) from exc

        def match_func(text: str) -> bool:
            """正则匹配：文本中任意位置找到匹配即返回 True"""
            return pattern.search(text) is not None

        terms: list[str] = []  # 正则模式不需要 terms 列表
    else:
        # 关键词模式：按空白字符分词
        terms = [term for term in re.split(r"\s+", query.strip()) if term]

        def match_func(text: str) -> bool:
            """关键词匹配：文本中命中任意一个关键词即返回 True"""
            return any(term.casefold() in text.casefold() for term in terms)

    # ==================== 遍历文件并匹配 ====================
    # _scan 是内部函数，被 run_with_timeout 包裹以支持超时。
    # 设计为闭包是为了方便访问 terms/match_func/time_threshold 等外层变量，
    # 避免显式传参。
    def _scan() -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        # rglob("*") 递归遍历所有子目录（已在 resolve_data_path 限制在 root 内）
        # sorted 保证结果可复现（同一目录下多次运行结果顺序一致）
        for path in sorted(search_root.rglob("*")):
            # 跳过非文件和扩展名不匹配的文件
            if not path.is_file() or path.suffix.lower() not in normalized_extensions:
                continue

            # 进阶1：按修改时间过滤
            if time_threshold:
                try:
                    mtime = datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)
                except OSError:
                    continue  # 无法获取时间的文件跳过
                if mtime < time_threshold:
                    continue

            # 进阶1：文件名匹配（权重 +10，高于普通内容匹配）
            filename_match = match_func(path.name) if search_in_filename else False

            # 尝试读取文件内容（非文本文件会触发 UnicodeDecodeError，直接跳过）
            try:
                text = path.read_text(encoding="utf-8")
            except (UnicodeDecodeError, PermissionError, OSError):
                continue

            # 内容匹配
            content_match = match_func(text)

            # 文件名或内容任一匹配即纳入结果
            if filename_match or content_match:
                # === 进阶1：改进评分机制 ===
                score = 0
                # 文件名匹配给固定高分（文件名是强信号）
                if filename_match:
                    score += 10
                if content_match:
                    if use_tfidf:
                        # TF-IDF 评分：考虑词频 + 词稀有度
                        score += _calculate_tfidf_score(text, terms)
                    else:
                        # 简单词频评分：统计所有关键词的出现次数
                        lowered = text.casefold()
                        score += sum(lowered.count(term.casefold()) for term in terms)

                # 纯文件名匹配（内容无命中）：snippet 提示文件名匹配
                if filename_match and not content_match:
                    snippet = f"Filename match: {path.name}"
                else:
                    # 内容匹配：提取关键词周围的文本片段
                    snippet = _snippet(text, terms)

                results.append({
                    "path": path.relative_to(data_root_path).as_posix(),
                    "score": score,
                    "snippet": snippet,
                    "match_type": "filename" if (filename_match and not content_match) else "content",
                })
        return results

    # === 进阶要求5：超时包裹遍历逻辑 ===
    results = run_with_timeout(
        _scan, timeout_seconds=_SCAN_TIMEOUT_SECONDS, skill_name="local_file_search",
    )

    # 按 score 降序、path 升序排序
    results.sort(key=lambda item: (-item["score"], item["path"]))
    # 返回前 top_k 个结果
    return {"results": results[:top_k]}
