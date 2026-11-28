"""pyjit：Python 3.14 上的分层 JIT 加速实验项目。

用法::

    from pyjit import jit

    @jit
    def sum_loop(n):
        s = 0
        i = 0
        while i < n:
            s += i
            i += 1
        return s

函数前若干次调用走解释执行；达到热点阈值后编译为本机代码并替换执行入口，
类型不再匹配或整数溢出时自动回退到原函数。
"""

from .api import configure, jit, stats
from .config import config

__all__ = ["jit", "configure", "stats", "config"]
__version__ = "0.1.0.dev0"
