"""全局配置。"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Config:
    """运行期配置。"""

    enabled: bool = True
    threshold: int = 100
    debug: bool = False


config = Config()


def configure(
    *,
    enabled: bool | None = None,
    threshold: int | None = None,
    debug: bool | None = None,
) -> Config:
    """修改全局配置并返回当前配置。"""
    if enabled is not None:
        config.enabled = enabled
    if threshold is not None:
        if threshold < 1:
            raise ValueError("threshold 必须大于等于 1")
        config.threshold = threshold
    if debug is not None:
        config.debug = debug
    return config
