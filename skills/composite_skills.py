"""B2 进阶要求3：复合 Skill，组合多个底层 Skill 形成多步骤工作流。

实现两个复合 Skill：
- file_reader_and_converter: 读文件 → 转格式
- search_and_summarize:       搜索文件 → 汇总结果

中间步骤失败时底层 SkillError 直接上抛（带原始 error_code），
由 run_skill 的 except SkillError 统一结构化处理。复合层不叠加超时，
子 Skill 各自受限。
"""

from __future__ import annotations

from typing import Any

from skills.file_reader import file_reader
from skills.format_converter import format_converter
from skills.local_file_search import local_file_search


def file_reader_and_converter(
    path: str,
    target_format: str = "markdown",
    max_chars: int = 2000,
    output_filename: str | None = None,
    output_dir: str | None = None,
    *,
    data_root: str | None = None,
) -> dict[str, Any]:
    """
    复合 Skill：读取文件内容并转换为指定格式（markdown/json）。

    调用链：file_reader -> format_converter。

    Args:
        path: 相对 data_root 的文件路径
        target_format: 目标格式，'markdown' 或 'json'
        max_chars: 最多读取的字符数
        output_filename: 输出文件名（可选）
        output_dir: 输出目录（可选，由 B3 注入）
        data_root: 数据根目录

    Returns:
        {"source", "content_length", "target_format", "formatted_text",
         "generated_file_path", "steps"}

    Raises:
        底层 Skill 的 SkillError（带原始 error_code）
    """
    # 步骤1：读文件（失败时异常直接上抛）
    read_result = file_reader(path, max_chars, data_root=data_root)
    content = read_result["content"]

    # 步骤2：转格式（失败时异常直接上抛）
    convert_result = format_converter(
        content, target_format,
        output_filename=output_filename, output_dir=output_dir,
    )

    return {
        "source": read_result["source"],
        "content_length": read_result["num_chars"],
        "target_format": target_format,
        "formatted_text": convert_result["formatted_text"],
        "generated_file_path": convert_result["generated_file_path"],
        "steps": ["file_reader", "format_converter"],
    }


def search_and_summarize(
    query: str,
    root_dir: str = "docs",
    top_k: int = 5,
    file_types: list[str] | None = None,
    *,
    data_root: str | None = None,
) -> dict[str, Any]:
    """
    复合 Skill：搜索本地文件并汇总结果（无需 LLM，纯逻辑汇总）。

    调用链：local_file_search -> 本地汇总。

    Args:
        query: 搜索查询
        root_dir: 搜索目录（相对 data_root）
        top_k: 返回前 k 个结果
        file_types: 文件扩展名过滤
        data_root: 数据根目录

    Returns:
        {"query", "total_matches", "top_files", "summary", "avg_score", "steps"}

    Raises:
        底层 Skill 的 SkillError（带原始 error_code）
    """
    # 步骤1：搜索（失败时异常直接上抛）
    search_result = local_file_search(
        query, root_dir=root_dir, file_types=file_types, top_k=top_k,
        data_root=data_root,
    )
    results = search_result["results"]

    # 步骤2：纯逻辑汇总
    total_matches = len(results)
    top_files = [
        {"path": r["path"], "score": r["score"]}
        for r in results[:3]
    ]
    avg_score = round(sum(r["score"] for r in results) / total_matches, 2) if total_matches else 0.0
    summary_parts = [f"[{r['path']}] {r['snippet']}" for r in results]
    summary = "\n".join(summary_parts)

    return {
        "query": query,
        "total_matches": total_matches,
        "top_files": top_files,
        "summary": summary,
        "avg_score": avg_score,
        "steps": ["local_file_search", "summarize"],
    }
