"""函数级热点与编译状态记录。"""

from __future__ import annotations

from dataclasses import asdict, dataclass


@dataclass
class Profile:
    """单个被 @jit 装饰函数的运行统计。"""

    name: str
    calls: int = 0
    native_calls: int = 0
    fallbacks: int = 0
    compiled: bool = False
    disabled_reason: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)
