"""前端：字节码到 IR 的单元测试。"""

from __future__ import annotations

import pytest

from pyjit.errors import UnsupportedError
from pyjit.frontend.ir import Bin, Return
from pyjit.frontend.lift import lift


def sum_loop(n):
    s = 0
    i = 0
    while i < n:
        s += i
        i += 1
    return s


def mul_add(a, b):
    return a * b + 2


def max_of(a, b):
    if a > b:
        r = a
    else:
        r = b
    return r


def test_lift_while_loop():
    function_ir = lift(sum_loop.__code__, ["int"])

    assert function_ir.return_type == "int"
    assert function_ir.args == [("n", "int")]
    assert len(function_ir.blocks) >= 3
    assert function_ir.entry == 0


def test_lift_straight_line():
    function_ir = lift(mul_add.__code__, ["int", "int"])

    assert function_ir.return_type == "int"
    block = function_ir.blocks[0]
    returns = [stmt for stmt in block.instrs if isinstance(stmt, Return)]
    assert len(returns) == 1
    assert isinstance(returns[0].value, Bin)
    assert returns[0].value.type == "int"


def test_lift_branch():
    function_ir = lift(max_of.__code__, ["int", "int"])

    assert function_ir.return_type == "int"
    assert len(function_ir.blocks) == 3


def test_lift_float_kernel():
    def kernel(x, y):
        return x * 1.5 - y

    function_ir = lift(kernel.__code__, ["float", "float"])

    assert function_ir.return_type == "float"
    assert function_ir.args == [("x", "float"), ("y", "float")]


def test_lift_rejects_loop_over_range():
    def loop(n):
        s = 0
        for i in range(n):
            s += i
        return s

    with pytest.raises(UnsupportedError, match="不支持"):
        lift(loop.__code__, ["int"])


def test_lift_rejects_string_concat():
    def concat(s):
        return s + "!"

    with pytest.raises(UnsupportedError):
        lift(concat.__code__, ["int"])


def test_lift_rejects_closure():
    def outer():
        captured = 1

        def inner(n):
            return n + captured

        return inner

    with pytest.raises(UnsupportedError, match="闭包"):
        lift(outer().__code__, ["int"])


def test_lift_rejects_division():
    def divide(a, b):
        return a / b

    with pytest.raises(UnsupportedError):
        lift(divide.__code__, ["int", "int"])
