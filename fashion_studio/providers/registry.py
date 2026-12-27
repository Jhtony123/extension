"""供应商注册表 — 运行时动态注册/切换（PRD §6.3）。"""
from __future__ import annotations

from .base import ImageProvider


class ProviderRegistry:
    """供应商注册表 — 运行时动态注册/切换"""

    _providers: dict[str, ImageProvider] = {}
    _default: str = ""

    @classmethod
    def register(cls, name: str, provider: ImageProvider, default: bool = False) -> None:
        cls._providers[name] = provider
        if default or not cls._default:
            cls._default = name

    @classmethod
    def get(cls, name: str | None = None) -> ImageProvider:
        key = name or cls._default
        if key not in cls._providers:
            raise ValueError(
                f"Provider '{key}' not registered. Available: {list(cls._providers.keys())}"
            )
        return cls._providers[key]

    @classmethod
    def list_providers(cls) -> list[dict]:
        return [
            {"name": k, "capabilities": v.get_capabilities().__dict__}
            for k, v in cls._providers.items()
        ]

    @classmethod
    def set_default(cls, name: str) -> None:
        if name not in cls._providers:
            raise ValueError(f"Provider '{name}' not registered")
        cls._default = name

    @classmethod
    def clear(cls) -> None:
        """测试用：清空注册表。"""
        cls._providers = {}
        cls._default = ""
