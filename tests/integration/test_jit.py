"""端到端测试：编译、原生执行、守卫与去优化。"""

from __future__ import annotations

import pytest

from pyjit import configure, jit, stats


@pytest.fixture(autouse=True)
def _default_config():
    configure(enabled=True, threshold=100, debug=False)
    yield
    configure(enabled=True, threshold=100, debug=False)


def _sum_loop(n):
    s = 0
    i = 0
    while i < n:
        s += i
        i += 1
    return s


def _mul_add(a, b):
    return a * b + 2


def test_while_loop_compiles_and_matches():
    fast = jit(_sum_loop, threshold=2)

    for n in (0, 1, 10, 1000):
        assert fast(n) == _sum_loop(n)

    assert fast.profile.compiled
    assert fast.profile.native_calls > 0
    assert fast.profile.disabled_reason is None


def test_float_kernel_compiles():
    def kernel(x, y):
        return x * 1.5 - y

    fast = jit(kernel, threshold=1)
    for x, y in ((0.0, 0.0), (2.0, 0.5), (-3.5, 1.25)):
        assert fast(x, y) == kernel(x, y)

    assert fast.profile.compiled
    assert fast.profile.native_calls > 0


def test_branch_compiles():
    def max_of(a, b):
        if a > b:
            r = a
        else:
            r = b
        return r

    fast = jit(max_of, threshold=1)
    for a, b in ((1, 2), (5, 3), (-7, -9), (0, 0)):
        assert fast(a, b) == max_of(a, b)

    assert fast.profile.compiled


def test_guard_falls_back_on_type_change():
    fast = jit(_mul_add, threshold=1)
    assert fast(2, 3) == _mul_add(2, 3)
    assert fast.profile.compiled

    assert fast(1.5, 2.0) == _mul_add(1.5, 2.0)
    assert fast.profile.fallbacks >= 1


def test_guard_falls_back_on_bool_argument():
    fast = jit(_mul_add, threshold=1)
    assert fast(2, 3) == 8
    assert fast(True, 2) == 4
    assert fast.profile.fallbacks >= 1


def test_overflow_deopts_to_python():
    fast = jit(_mul_add, threshold=1)
    assert fast(3, 4) == 14
    assert fast.profile.compiled

    big = 2**62
    assert fast(big, 4) == _mul_add(big, 4)
    assert fast.profile.fallbacks >= 1


def test_unsupported_function_stays_interpreted():
    def join(text):
        return text + "!"

    fast = jit(join, threshold=1)
    assert fast("hi") == "hi!"
    assert not fast.profile.compiled
    assert fast.profile.disabled_reason


def test_disabled_by_config_never_compiles():
    configure(enabled=False, threshold=1)

    fast = jit(_mul_add, threshold=1)
    for _ in range(5):
        assert fast(2, 3) == 8

    assert not fast.profile.compiled


def test_stats_snapshot():
    fast = jit(_mul_add, threshold=1)
    fast(2, 3)

    snapshot = stats()
    assert any(item["name"] == fast.profile.name for item in snapshot)
    assert all({"name", "calls", "native_calls"} <= set(item) for item in snapshot)
