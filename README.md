# Python-JIT

一个用 Python 编写的 JIT（即时编译）实验项目，基于 CPython 3.14。

## 简介

本项目用于探索 Python 层面的 JIT 技术：函数先解释执行，被判定为热点后，
把字节码提升为 IR 并编译成本机代码，通过守卫检查替换执行入口；
类型不匹配或整数溢出时自动回退到原函数，保证语义不变。

当前为**链路原型**：已经打通「热点计数 → 字节码 → IR → LLVM 本机码 → 守卫调用」，
覆盖数值型子集。

## 规划

- [x] 项目基础结构搭建
- [x] 热点检测（调用计数 + 参数类型特化）
- [x] 字节码分析与中间表示（IR）
- [x] 代码生成与运行时支持（LLVM / llvmlite）
- [x] 基准测试与性能对比
- [ ] 更广的字节码覆盖（`for range`、除法语义、对象操作）
- [ ] 基于 `sys.monitoring` 的低开销热点采集

## 环境要求

- Python 3.14+
- [llvmlite](https://pypi.org/project/llvmlite/) >= 0.50

## 快速开始

```bash
uv venv --python 3.14
uv pip install -e ".[dev]"
python -m pytest
python benchmarks/bench.py
```

使用方式：

```python
from pyjit import jit

@jit
def sum_loop(n):
    s = 0
    i = 0
    while i < n:
        s += i
        i += 1
    return s

print(sum_loop(1000))  # 前 100 次调用解释执行，随后自动切换到本机代码
```

## 当前支持范围

支持编译的构造：

- 局部变量与 int / float 常量
- 算术 `+ - *`（int 走溢出检查，float 走 IEEE 双精度）
- 比较 `< <= > >= == !=`
- `if` / `while` 分支与循环

其余情况（`for`、函数调用、属性访问、字符串、容器、`/ // %`、bool 返回值、
`*args` / `**kwargs` / 闭包等）一律保持解释执行，不影响原有语义。

已知限制：

- 按首次触发热点时的参数类型做特化，编译后类型变化只回退、不重新特化
- 编译需要本机 LLVM 目标支持（通过 llvmlite 提供）
- 暂不支持 free-threaded 构建

## 目录结构

```
Python-JIT/
├── pyproject.toml
├── src/pyjit/
│   ├── api.py              # @jit 装饰器与统计
│   ├── config.py           # 全局开关与热点阈值
│   ├── runtime.py          # 守卫、原生调用与回退
│   ├── profiler.py         # 运行统计
│   ├── frontend/           # 字节码解码、IR、提升
│   └── backend/            # LLVM 代码生成
├── tests/{unit,integration}/
└── benchmarks/
```

## 贡献

欢迎提交 Issue 或 Pull Request。提交前请确保代码风格统一，并通过相关测试。

## 许可证

本项目基于 [MIT License](LICENSE) 开源。
