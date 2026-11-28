"""字节码解码工具（针对 CPython 3.14）。"""

from __future__ import annotations

import dis
from dataclasses import dataclass
from types import CodeType
from typing import Any


@dataclass(frozen=True)
class Instr:
    offset: int
    opname: str
    arg: int | None
    argval: Any


def decode(code: CodeType) -> list[Instr]:
    """解码代码对象，丢弃行内缓存（CACHE 默认不显示）。"""
    return [
        Instr(ins.offset, ins.opname, ins.arg, ins.argval)
        for ins in dis.get_instructions(code)
    ]
