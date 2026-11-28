"""IR 数据结构。

表达式是树形结构，语句构成基本块，基本块之间用显式跳转连接。
目前只建模 int64 / float64 两种数值类型，不支持的对象类型一律拒绝编译。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Union

INT = "int"
FLOAT = "float"


@dataclass(frozen=True)
class Const:
    value: Union[int, float]
    type: str


@dataclass(frozen=True)
class Local:
    name: str
    type: str


@dataclass(frozen=True)
class Bin:
    op: str
    left: "Expr"
    right: "Expr"
    type: str


@dataclass(frozen=True)
class Cmp:
    op: str
    left: "Expr"
    right: "Expr"
    type: str  # 操作数类型：int 或 float


Expr = Union[Const, Local, Bin, Cmp]


@dataclass
class Store:
    name: str
    value: Expr


@dataclass
class Return:
    value: Expr


@dataclass
class Jump:
    target: int


@dataclass
class CondJump:
    """条件跳转：当 cond 等于 when_true 时跳到 target，否则走到 block.fallthrough。"""

    cond: Expr
    target: int
    when_true: bool


@dataclass
class Block:
    id: int
    start: int
    instrs: list = field(default_factory=list)
    fallthrough: int | None = None


@dataclass
class FunctionIR:
    name: str
    args: list  # list[tuple[str, str]]
    locals: dict  # dict[str, str]
    return_type: str
    blocks: dict  # dict[int, Block]
    entry: int
