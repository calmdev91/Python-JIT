"""把 CPython 3.14 字节码提升为 IR。

只支持数值型（int / float）的纯计算子集：

- 局部变量、常量
- 算术 ``+ - *``（int 走溢出检查，float 走 IEEE 双精度）
- 比较 ``< <= > >= == !=``
- ``if`` / ``while`` 分支与循环

超出子集的函数一律抛出 :class:`UnsupportedError`，由调用方回退到解释执行。
"""

from __future__ import annotations

import dis
from types import CodeType

from ..errors import UnsupportedError
from .bytecode import Instr, decode
from .ir import (
    INT,
    Block,
    Bin,
    Cmp,
    CondJump,
    Const,
    FunctionIR,
    Jump,
    Local,
    Return,
    Store,
)

_I64_MIN = -(2**63)
_I64_MAX = 2**63 - 1

_SKIP = {"RESUME", "NOP", "NOT_TAKEN", "CACHE", "EXTENDED_ARG"}
_BRANCH = {"POP_JUMP_IF_FALSE", "POP_JUMP_IF_TRUE"}
_UNCOND = {"JUMP_FORWARD", "JUMP_BACKWARD", "JUMP"}
_RETURN = {"RETURN_VALUE", "RETURN_CONST"}
_PAIR_LOAD = {
    "LOAD_FAST_LOAD_FAST",
    "LOAD_FAST_BORROW_LOAD_FAST_BORROW",
    "LOAD_FAST_BORROW_LOAD_FAST",
    "LOAD_FAST_LOAD_FAST_BORROW",
}

_COMPARE_OPS = {"<", "<=", ">", ">=", "==", "!="}
_FALLBACK_BIN_OPS = {
    0: "NB_ADD",
    5: "NB_MULTIPLY",
    10: "NB_SUBTRACT",
    13: "NB_INPLACE_ADD",
    18: "NB_INPLACE_MULTIPLY",
    23: "NB_INPLACE_SUBTRACT",
}


def lift(code: CodeType, arg_types: list[str]) -> FunctionIR:
    """把代码对象提升为 IR；遇到不支持的构造时抛出 UnsupportedError。"""
    _check_function(code, arg_types)
    instrs = decode(code)
    if not instrs:
        raise UnsupportedError("函数体为空")

    raw_blocks, succs, fallthrough, off_to_bid, entry = _build_blocks(instrs)
    in_sets, reachable = _definite_assignment(
        raw_blocks, succs, entry, code.co_varnames[: code.co_argcount], code.co_varnames
    )

    env = {
        name: arg_type
        for name, arg_type in zip(code.co_varnames[: code.co_argcount], arg_types)
    }
    blocks: dict[int, Block] = {}
    return_types: set[str] = set()

    for bid in _bfs_order(succs, entry):
        if bid not in reachable:
            continue
        block = _lift_block(
            bid,
            raw_blocks[bid],
            in_sets[bid],
            env,
            fallthrough.get(bid),
            off_to_bid,
            return_types,
        )
        blocks[bid] = block

    if not return_types:
        raise UnsupportedError("函数没有返回值")
    if len(return_types) > 1:
        raise UnsupportedError("函数存在 int / float 混合返回值")

    return FunctionIR(
        name=getattr(code, "co_qualname", code.co_name),
        args=[(name, env[name]) for name in code.co_varnames[: code.co_argcount]],
        locals=dict(env),
        return_type=next(iter(return_types)),
        blocks=blocks,
        entry=entry,
    )


def _check_function(code: CodeType, arg_types: list[str]) -> None:
    flags = code.co_flags
    if flags & 0x04:
        raise UnsupportedError("暂不支持 *args")
    if flags & 0x08:
        raise UnsupportedError("暂不支持 **kwargs")
    if flags & 0x20:
        raise UnsupportedError("暂不支持生成器")
    if flags & 0x80:
        raise UnsupportedError("暂不支持协程")
    if flags & 0x200:
        raise UnsupportedError("暂不支持异步生成器")
    if code.co_kwonlyargcount:
        raise UnsupportedError("暂不支持关键字专用参数")
    if code.co_freevars:
        raise UnsupportedError("暂不支持闭包")
    if len(arg_types) != code.co_argcount:
        raise UnsupportedError("参数个数与类型信息不匹配")


def _build_blocks(
    instrs: list[Instr],
) -> tuple[dict[int, list[Instr]], dict[int, list[int]], dict[int, int | None], dict[int, int], int]:
    """切分基本块，返回 raw_blocks、后继表、fallthrough、偏移到块号映射与入口块号。"""
    offsets = [ins.offset for ins in instrs]
    leaders = {offsets[0]}
    for index, ins in enumerate(instrs):
        if ins.arg is None:
            continue
        if ins.opname in _BRANCH:
            leaders.add(int(ins.argval))
            if index + 1 < len(instrs):
                leaders.add(offsets[index + 1])
        elif ins.opname in _UNCOND:
            leaders.add(int(ins.argval))
            if index + 1 < len(instrs):
                leaders.add(offsets[index + 1])
        elif ins.opname in _RETURN:
            if index + 1 < len(instrs):
                leaders.add(offsets[index + 1])

    starts = sorted(leaders)
    raw_blocks: dict[int, list[Instr]] = {}
    off_to_bid: dict[int, int] = {}
    for bid, start in enumerate(starts):
        end = starts[bid + 1] if bid + 1 < len(starts) else None
        chunk = [
            ins for ins in instrs if ins.offset >= start and (end is None or ins.offset < end)
        ]
        raw_blocks[bid] = chunk
        for ins in chunk:
            off_to_bid[ins.offset] = bid

    succs: dict[int, list[int]] = {}
    fallthrough: dict[int, int | None] = {}
    last_bid = len(starts) - 1
    for bid, chunk in raw_blocks.items():
        last = chunk[-1]
        nxt = bid + 1 if bid < last_bid else None
        if last.opname in _UNCOND:
            succs[bid] = [off_to_bid[int(last.argval)]]
            fallthrough[bid] = None
        elif last.opname in _BRANCH:
            succs[bid] = [off_to_bid[int(last.argval)]] + ([nxt] if nxt is not None else [])
            fallthrough[bid] = nxt
        elif last.opname in _RETURN:
            succs[bid] = []
            fallthrough[bid] = None
        else:
            succs[bid] = [nxt] if nxt is not None else []
            fallthrough[bid] = nxt

    return raw_blocks, succs, fallthrough, off_to_bid, 0


def _bfs_order(succs: dict[int, list[int]], entry: int) -> list[int]:
    order: list[int] = []
    seen: set[int] = set()
    queue = [entry]
    while queue:
        bid = queue.pop(0)
        if bid in seen:
            continue
        seen.add(bid)
        order.append(bid)
        for succ in succs.get(bid, []):
            if succ is not None and succ not in seen:
                queue.append(succ)
    return order


def _definite_assignment(
    raw_blocks: dict[int, list[Instr]],
    succs: dict[int, list[int]],
    entry: int,
    arg_names: tuple[str, ...],
    all_names: tuple[str, ...],
) -> tuple[dict[int, set[str]], set[int]]:
    """前向数据流：计算每个块入口处「一定已赋值」的局部变量集合。

    这是 must 分析，初值取全集（所有局部变量名）后逐步收缩；
    循环回边因此不会错误地丢失变量。
    """
    reachable = set(_bfs_order(succs, entry))
    preds: dict[int, list[int]] = {bid: [] for bid in raw_blocks}
    for bid, succ_list in succs.items():
        for succ in succ_list:
            if succ is not None:
                preds[succ].append(bid)

    universe = set(all_names)
    in_sets: dict[int, set[str]] = {bid: set(universe) for bid in raw_blocks}
    out_sets: dict[int, set[str]] = {bid: set(universe) for bid in raw_blocks}
    in_sets[entry] = set(arg_names)

    changed = True
    while changed:
        changed = False
        for bid in reachable:
            if bid == entry:
                new_in = set(arg_names)
            else:
                pred_outs = [out_sets[p] for p in preds[bid] if p in reachable]
                new_in = set.intersection(*pred_outs) if pred_outs else set(universe)
            stores = {ins.argval for ins in raw_blocks[bid] if ins.opname == "STORE_FAST"}
            new_out = new_in | stores
            if new_in != in_sets[bid] or new_out != out_sets[bid]:
                in_sets[bid], out_sets[bid] = new_in, new_out
                changed = True

    return in_sets, reachable


def _lift_block(
    bid: int,
    instrs: list[Instr],
    assigned: set[str],
    env: dict[str, str],
    fallthrough: int | None,
    off_to_bid: dict[int, int],
    return_types: set[str],
) -> Block:
    block = Block(id=bid, start=instrs[0].offset, fallthrough=fallthrough)
    stack: list = []

    for ins in instrs:
        op = ins.opname
        if op in _SKIP:
            continue

        if op in ("LOAD_SMALL_INT", "LOAD_CONST"):
            stack.append(_const(ins.argval))

        elif op in ("LOAD_FAST", "LOAD_FAST_BORROW"):
            stack.append(_local(ins.argval, assigned, env))

        elif op in _PAIR_LOAD:
            names = ins.argval
            if not isinstance(names, tuple):
                raise UnsupportedError(f"无法解析成对加载指令（偏移 {ins.offset}）")
            for name in names:
                stack.append(_local(name, assigned, env))

        elif op == "STORE_FAST":
            value = _pop(stack, ins)
            name = ins.argval
            if name in env and env[name] != value.type:
                raise UnsupportedError(f"局部变量 {name!r} 出现 int / float 类型不一致")
            env[name] = value.type
            assigned.add(name)
            block.instrs.append(Store(name, value))

        elif op == "BINARY_OP":
            right = _pop(stack, ins)
            left = _pop(stack, ins)
            symbol = _binary_symbol(ins.arg)
            if left.type != right.type:
                raise UnsupportedError("暂不支持 int / float 混合运算")
            stack.append(Bin(symbol, left, right, left.type))

        elif op == "COMPARE_OP":
            right = _pop(stack, ins)
            left = _pop(stack, ins)
            symbol = ins.argval
            if symbol not in _COMPARE_OPS:
                raise UnsupportedError(f"不支持的比较运算 {symbol!r}")
            if left.type != right.type:
                raise UnsupportedError("暂不支持 int / float 混合比较")
            stack.append(Cmp(symbol, left, right, left.type))

        elif op in _BRANCH:
            cond = _pop(stack, ins)
            if stack:
                raise UnsupportedError("分支处表达式栈不为空")
            if not isinstance(cond, Cmp):
                raise UnsupportedError("条件表达式必须是数值比较")
            block.instrs.append(
                CondJump(cond, off_to_bid[int(ins.argval)], op == "POP_JUMP_IF_TRUE")
            )

        elif op in _UNCOND:
            if stack:
                raise UnsupportedError("跳转处表达式栈不为空")
            block.instrs.append(Jump(off_to_bid[int(ins.argval)]))

        elif op == "RETURN_VALUE":
            value = _pop(stack, ins)
            if stack:
                raise UnsupportedError("返回值处表达式栈不为空")
            return_types.add(value.type)
            block.instrs.append(Return(value))

        elif op == "RETURN_CONST":
            value = _const(ins.argval)
            return_types.add(value.type)
            block.instrs.append(Return(value))

        else:
            raise UnsupportedError(f"不支持的指令 {op}（偏移 {ins.offset}）")

    if not block.instrs or not isinstance(block.instrs[-1], (Jump, CondJump, Return)):
        if stack:
            raise UnsupportedError("代码块结束时表达式栈不为空")
        if fallthrough is None:
            raise UnsupportedError("代码块缺少终止指令")
        block.instrs.append(Jump(fallthrough))

    return block


def _const(value: object) -> Const:
    if type(value) is int:
        if not _I64_MIN <= value <= _I64_MAX:
            raise UnsupportedError("整型常量超出 int64 范围")
        return Const(value, INT)
    if type(value) is float:
        return Const(value, "float")
    raise UnsupportedError(f"不支持的常量类型 {type(value).__name__}")


def _local(name: str, assigned: set[str], env: dict[str, str]) -> Local:
    if name not in assigned:
        raise UnsupportedError(f"局部变量 {name!r} 可能在赋值前被读取")
    if name not in env:
        raise UnsupportedError(f"局部变量 {name!r} 类型未知")
    return Local(name, env[name])


def _pop(stack: list, ins: Instr):
    if not stack:
        raise UnsupportedError(f"表达式栈下溢（偏移 {ins.offset}）")
    return stack.pop()


def _binary_symbol(arg: int | None) -> str:
    if arg is None:
        raise UnsupportedError("二元运算缺少操作数编码")
    table = getattr(dis, "_nb_ops", None)
    name = table[arg][0] if table is not None and 0 <= arg < len(table) else None
    if name is None:
        name = _FALLBACK_BIN_OPS.get(arg)
    core = (name or "").removeprefix("NB_INPLACE_").removeprefix("NB_")
    symbol = {"ADD": "+", "SUBTRACT": "-", "MULTIPLY": "*"}.get(core)
    if symbol is None:
        raise UnsupportedError(f"不支持的二元运算 {name or arg}")
    return symbol
