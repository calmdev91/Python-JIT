"""简单基准：对比解释执行与 JIT 编译后的耗时。

用法::

    python benchmarks/bench.py
"""

from __future__ import annotations

import timeit

from pyjit import configure, jit

configure(threshold=5)

N = 200_000
REPEAT = 3
NUMBER = 20


def sum_loop(n):
    s = 0
    i = 0
    while i < n:
        s += i
        i += 1
    return s


def float_loop(n):
    x = 0.0
    i = 0
    while i < n:
        x = x + 0.5
        i = i + 1
    return x


def _measure(func, arg):
    best = min(timeit.repeat(lambda: func(arg), number=NUMBER, repeat=REPEAT))
    return best / NUMBER


def _bench(name, func, arg):
    jitted = jit(func)
    for _ in range(10):  # 触发编译并预热
        jitted(arg)

    assert jitted.profile.compiled, jitted.profile.disabled_reason
    assert jitted(arg) == func(arg)

    baseline = _measure(func, arg)
    optimized = _measure(jitted, arg)
    speedup = baseline / optimized
    print(
        f"{name:12s} 解释 {baseline * 1e3:8.3f} ms   JIT {optimized * 1e3:8.3f} ms   "
        f"加速 {speedup:5.2f}x"
    )


if __name__ == "__main__":
    print(f"Python {__import__('sys').version.split()[0]}  n={N}")
    _bench("sum_loop", sum_loop, N)
    _bench("float_loop", float_loop, N)
