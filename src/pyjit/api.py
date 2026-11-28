"""公开 API。"""

from __future__ import annotations

import functools

from .config import configure
from .runtime import Dispatcher

_REGISTRY: list[Dispatcher] = []


def jit(func=None, *, threshold: int | None = None):
    """把函数标记为可 JIT 编译。

    可用作 ``@jit`` 或 ``@jit(threshold=1000)``。达到阈值后尝试编译，
    不支持的函数自动保持解释执行，不影响原有语义。
    """
    if func is None:
        return lambda target: jit(target, threshold=threshold)

    dispatcher = Dispatcher(func, threshold=threshold)
    functools.update_wrapper(dispatcher, func)
    _REGISTRY.append(dispatcher)
    return dispatcher


def stats() -> list[dict]:
    """返回所有被装饰函数的运行统计快照。"""
    return [dispatcher.profile.to_dict() for dispatcher in _REGISTRY]


__all__ = ["jit", "stats", "configure"]
