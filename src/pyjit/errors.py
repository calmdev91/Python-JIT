"""pyjit 内部异常。"""

from __future__ import annotations


class UnsupportedError(Exception):
    """当前实现无法编译该函数，调用方应回退到解释执行。"""
