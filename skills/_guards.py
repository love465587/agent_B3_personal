"""B2 进阶要求5：通用限制机制（超时 + 文件大小）。

Windows 平台无 signal.alarm，超时采用 threading daemon worker 方案。
固有局限：无法强制中断 CPU 密集代码——超时后主线程返回错误，
worker 仍可能在后台跑完。
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any, Callable

from errors.skill_exceptions import FileTooLargeError, SystemTimeoutError


class _ResultHolder:
    """跨线程传递结果/异常的容器。"""

    __slots__ = ("value", "error", "done")

    def __init__(self) -> None:
        self.value: Any = None
        self.error: BaseException | None = None
        self.done: bool = False


def run_with_timeout(
    func: Callable[..., Any],
    args: tuple = (),
    kwargs: dict | None = None,
    timeout_seconds: float = 5.0,
    skill_name: str = "unknown",
) -> Any:
    """在 daemon worker 线程中执行 func，超时抛 SystemTimeoutError。

    Args:
        func: 要执行的函数
        args: 位置参数
        kwargs: 关键字参数
        timeout_seconds: 超时秒数
        skill_name: 用于错误信息的 Skill 名

    Returns:
        func 的返回值

    Raises:
        SystemTimeoutError: 超时
        重新抛出 func 内部抛出的异常
    """
    kwargs = kwargs or {}
    holder = _ResultHolder()
    done_event = threading.Event()

    def _worker() -> None:
        try:
            holder.value = func(*args, **kwargs)
        except BaseException as exc:  # noqa: BLE001  需捕获所有异常传回主线程
            holder.error = exc
        finally:
            holder.done = True
            done_event.set()

    worker = threading.Thread(target=_worker, daemon=True, name=f"{skill_name}-worker")
    worker.start()
    if not done_event.wait(timeout=timeout_seconds):
        raise SystemTimeoutError(skill_name, timeout_seconds)
    # 在超时窗口内完成：传播 worker 的异常或返回值
    if holder.error is not None:
        raise holder.error
    return holder.value


def check_file_size(path: Path, max_bytes: int, skill_name: str = "unknown") -> None:
    """读取前检查文件大小，超限抛 FileTooLargeError。

    Args:
        path: 文件路径（已 resolve）
        max_bytes: 最大允许字节数
        skill_name: 用于错误信息的 Skill 名

    Raises:
        FileTooLargeError: 文件超过 max_bytes
        OSError: 无法获取文件大小
    """
    size = path.stat().st_size
    if size > max_bytes:
        raise FileTooLargeError(str(path), size, max_bytes)
