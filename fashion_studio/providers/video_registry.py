"""视频供应商注册表（与 Image ProviderRegistry 并行）。"""
from __future__ import annotations

from .video_base import VideoProvider


class VideoProviderRegistry:
    _providers: dict[str, VideoProvider] = {}
    _default: str = ""

    @classmethod
    def register(cls, name: str, provider: VideoProvider, default: bool = False) -> None:
        cls._providers[name] = provider
        if default or not cls._default:
            cls._default = name

    @classmethod
    def get(cls, name: str | None = None) -> VideoProvider:
        key = name or cls._default
        if key not in cls._providers:
            raise ValueError(
                f"Video provider '{key}' not registered. "
                f"Available: {list(cls._providers.keys())}"
            )
        return cls._providers[key]

    @classmethod
    def list_providers(cls) -> list[dict]:
        return [
            {
                "name": k,
                "media_kind": "video",
                "capabilities": v.get_capabilities().__dict__,
            }
            for k, v in cls._providers.items()
        ]

    @classmethod
    def set_default(cls, name: str) -> None:
        if name not in cls._providers:
            raise ValueError(f"Video provider '{name}' not registered")
        cls._default = name

    @classmethod
    def clear(cls) -> None:
        cls._providers = {}
        cls._default = ""
