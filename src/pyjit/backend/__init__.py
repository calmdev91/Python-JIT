"""后端：把 IR 编译为 LLVM 本机代码。"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class CompiledFunction:
    """编译产物：可直接调用的 ctypes 函数与签名信息。"""

    entry: object
    arg_types: tuple
    return_type: str
    engine: object
    target_machine: object
