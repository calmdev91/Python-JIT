"""运行期：守卫检查、原生代码调用与失败回退。"""

from __future__ import annotations

import ctypes

from . import config as config_module
from .backend.llvm_backend import CompiledFunction, compile_ir
from .errors import UnsupportedError
from .frontend.lift import lift
from .profiler import Profile

_I64_MIN = -(2**63)
_I64_MAX = 2**63 - 1
_IR_TYPE = {int: "int", float: "float"}
_PY_TYPE = {"int": int, "float": float}


class Dispatcher:
    """``@jit`` 装饰后的可调用对象。

    前 ``threshold`` 次调用走解释执行；达到阈值后尝试把函数编译为本机代码，
    之后每次调用先做参数类型守卫，守卫通过则走原生代码，否则回退到原函数。
    """

    def __init__(self, func, threshold: int | None = None):
        self.func = func
        self.threshold = threshold
        self.profile = Profile(name=func.__qualname__)
        self.native: CompiledFunction | None = None
        self._arg_py_types: tuple = ()

    def __call__(self, *args, **kwargs):
        if self.profile.compiled:
            if not kwargs and self._guard(args):
                status = ctypes.c_int64(0)
                result = self.native.entry(status, *args)
                if status.value == 0:
                    self.profile.native_calls += 1
                    return result
            self.profile.fallbacks += 1
            return self.func(*args, **kwargs)

        if self.profile.disabled_reason is None:
            self.profile.calls += 1
            if self.profile.calls >= self._threshold():
                self._compile(args, kwargs)

        return self.func(*args, **kwargs)

    def _threshold(self) -> int:
        return self.threshold if self.threshold is not None else config_module.config.threshold

    def _guard(self, args) -> bool:
        if len(args) != len(self._arg_py_types):
            return False
        for value, expected in zip(args, self._arg_py_types):
            if type(value) is not expected:
                return False
            if expected is int and not _I64_MIN <= value <= _I64_MAX:
                return False
        return True

    def _compile(self, args, kwargs) -> None:
        if not config_module.config.enabled:
            return
        if kwargs or len(args) != self.func.__code__.co_argcount:
            self._disable("调用签名不受支持")
            return

        arg_types = []
        for value in args:
            type_name = _IR_TYPE.get(type(value))
            if type_name is None:
                self._disable(f"参数类型 {type(value).__name__} 不受支持")
                return
            if type_name == "int" and not _I64_MIN <= value <= _I64_MAX:
                self._disable("整数参数超出 int64 范围")
                return
            arg_types.append(type_name)

        try:
            function_ir = lift(self.func.__code__, arg_types)
            native = compile_ir(function_ir)
        except UnsupportedError as exc:
            self._disable(str(exc))
            return

        self.native = native
        self._arg_py_types = tuple(_PY_TYPE[t] for t in arg_types)
        self.profile.compiled = True

    def _disable(self, reason: str) -> None:
        self.profile.disabled_reason = reason
        if config_module.config.debug:
            print(f"[pyjit] 跳过编译 {self.profile.name}: {reason}")
