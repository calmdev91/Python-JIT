"""LLVM 后端。

约定：生成函数的 C 签名为 ``ret fn(int64_t *status, <args...>)``。
调用前由调用方把 ``*status`` 置 0；若运行期发生 int64 溢出，
生成代码会把 ``*status`` 写为 1 并立即返回零值，由分发器回退到解释执行。
"""

from __future__ import annotations

import ctypes

from llvmlite import binding as llvm
from llvmlite import ir

from ..frontend import ir as fir
from ..frontend.ir import Bin, Cmp, CondJump, Const, FunctionIR, Jump, Local, Return, Store
from . import CompiledFunction

_i64 = ir.IntType(64)
_i1 = ir.IntType(1)
_double = ir.DoubleType()
_overflow_struct = ir.LiteralStructType([_i64, _i1])

_LLVM_TYPE = {fir.INT: _i64, fir.FLOAT: _double}
_CTYPES_TYPE = {fir.INT: ctypes.c_int64, fir.FLOAT: ctypes.c_double}
_FLOAT_BIN = {"+": "fadd", "-": "fsub", "*": "fmul"}
_OVERFLOW_OPS = {
    "+": "llvm.sadd.with.overflow.i64",
    "-": "llvm.ssub.with.overflow.i64",
    "*": "llvm.smul.with.overflow.i64",
}


def compile_ir(function_ir: FunctionIR, entry_name: str = "jit_entry") -> CompiledFunction:
    """把 IR 编译为本机代码，返回可被 ctypes 调用的入口。"""
    llvm.initialize_native_target()
    llvm.initialize_native_asmprinter()

    target = llvm.Target.from_default_triple()
    target_machine = target.create_target_machine()

    module = ir.Module(name=f"pyjit_{_sanitize(function_ir.name)}")
    module.triple = llvm.get_process_triple()
    module.data_layout = str(target_machine.target_data)

    ret_ty = _LLVM_TYPE[function_ir.return_type]
    param_types = [_i64.as_pointer()] + [_LLVM_TYPE[t] for _, t in function_ir.args]
    fn = ir.Function(module, ir.FunctionType(ret_ty, param_types), name=entry_name)

    entry_block = fn.append_basic_block("entry")
    builder = ir.IRBuilder(entry_block)
    builder.store(ir.Constant(_i64, 0), fn.args[0])

    allocas: dict = {}
    for index, (name, type_name) in enumerate(function_ir.args):
        slot = builder.alloca(_LLVM_TYPE[type_name], name=name)
        builder.store(fn.args[index + 1], slot)
        allocas[name] = slot

    for name, type_name in function_ir.locals.items():
        if name in allocas:
            continue
        slot = builder.alloca(_LLVM_TYPE[type_name], name=name)
        builder.store(ir.Constant(_LLVM_TYPE[type_name], 0), slot)
        allocas[name] = slot

    llvm_blocks = {bid: fn.append_basic_block(f"b{bid}") for bid in function_ir.blocks}
    builder.branch(llvm_blocks[function_ir.entry])

    emitter = _Emitter(fn, module, allocas, ret_ty, fn.args[0])
    for bid, block in function_ir.blocks.items():
        emitter.builder = ir.IRBuilder(llvm_blocks[bid])
        for stmt in block.instrs:
            if isinstance(stmt, Store):
                value = emitter.emit(stmt.value)
                emitter.builder.store(value, allocas[stmt.name])
            elif isinstance(stmt, Return):
                value = emitter.emit(stmt.value)
                emitter.builder.ret(value)
            elif isinstance(stmt, Jump):
                emitter.builder.branch(llvm_blocks[stmt.target])
            elif isinstance(stmt, CondJump):
                cond = emitter.emit(stmt.cond)
                target_block = llvm_blocks[stmt.target]
                other_block = llvm_blocks[block.fallthrough]
                if stmt.when_true:
                    emitter.builder.cbranch(cond, target_block, other_block)
                else:
                    emitter.builder.cbranch(cond, other_block, target_block)
            else:  # pragma: no cover - 内部一致性检查
                raise TypeError(f"未知 IR 语句 {stmt!r}")

    return _finalize(module, target_machine, ret_ty, function_ir, entry_name)


class _Emitter:
    """表达式代码生成器；checked 整型运算会按需插入去优化分支。"""

    def __init__(self, fn, module, allocas, ret_ty, status):
        self.fn = fn
        self.module = module
        self.allocas = allocas
        self.ret_ty = ret_ty
        self.status = status
        self.builder = ir.IRBuilder()
        self._zero = ir.Constant(ret_ty, 0)
        self._intrinsics: dict = {}

    def emit(self, expr):
        if isinstance(expr, Const):
            return ir.Constant(_LLVM_TYPE[expr.type], expr.value)
        if isinstance(expr, Local):
            return self.builder.load(self.allocas[expr.name])
        if isinstance(expr, Bin):
            left = self.emit(expr.left)
            right = self.emit(expr.right)
            if expr.type == fir.INT:
                return self._checked_int(expr.op, left, right)
            return getattr(self.builder, _FLOAT_BIN[expr.op])(left, right)
        if isinstance(expr, Cmp):
            left = self.emit(expr.left)
            right = self.emit(expr.right)
            if expr.type == fir.INT:
                return self.builder.icmp_signed(expr.op, left, right)
            if expr.op == "!=":
                return self.builder.fcmp_unordered("!=", left, right)
            return self.builder.fcmp_ordered(expr.op, left, right)
        raise TypeError(f"未知 IR 表达式 {expr!r}")

    def _checked_int(self, op: str, left, right):
        callee = self._intrinsic(
            _OVERFLOW_OPS[op], ir.FunctionType(_overflow_struct, [_i64, _i64])
        )
        result = self.builder.call(callee, [left, right])
        value = self.builder.extract_value(result, 0)
        overflow = self.builder.extract_value(result, 1)

        deopt_block = self.fn.append_basic_block("deopt")
        continue_block = self.fn.append_basic_block("continue")
        self.builder.cbranch(overflow, deopt_block, continue_block)

        deopt_builder = ir.IRBuilder(deopt_block)
        deopt_builder.store(ir.Constant(_i64, 1), self.status)
        deopt_builder.ret(self._zero)

        self.builder = ir.IRBuilder(continue_block)
        return value

    def _intrinsic(self, name: str, fn_type):
        if name not in self._intrinsics:
            self._intrinsics[name] = ir.Function(self.module, fn_type, name=name)
        return self._intrinsics[name]


def _finalize(module, target_machine, ret_ty, function_ir: FunctionIR, entry_name: str):
    backing = llvm.parse_assembly(str(module))
    backing.verify()
    engine = llvm.create_mcjit_compiler(backing, target_machine)
    engine.finalize_object()
    address = engine.get_function_address(entry_name)
    if not address:
        raise RuntimeError("JIT 引擎未能解析入口函数地址")

    prototype = ctypes.CFUNCTYPE(
        _CTYPES_TYPE[function_ir.return_type],
        ctypes.POINTER(ctypes.c_int64),
        *[_CTYPES_TYPE[t] for _, t in function_ir.args],
    )
    return CompiledFunction(
        entry=prototype(address),
        arg_types=tuple(t for _, t in function_ir.args),
        return_type=function_ir.return_type,
        engine=engine,
        target_machine=target_machine,
    )


def _sanitize(name: str) -> str:
    return "".join(ch if ch.isalnum() else "_" for ch in name) or "fn"
