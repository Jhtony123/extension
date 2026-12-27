"""Image / Video Provider 包。

生图、生视频、语音都按模型行的 ``http_json`` 配置发送。
"""
from __future__ import annotations

from .base import (
    GenerationRequest,
    GenerationResult,
    ImageProvider,
    ProviderCapability,
    ProviderCapabilities,
    ReferenceMedia,
)
from .registry import ProviderRegistry
from .video_base import (
    VideoGenerationRequest,
    VideoGenerationResult,
    VideoMediaItem,
    VideoProvider,
)
from .video_registry import VideoProviderRegistry

PROVIDER_KEY = "bailian_qwen_image_3_pro"
VIDEO_PROVIDER_KEY = "bailian_wan3_video"


def ensure_video_providers_registered() -> None:
    """视频请求由模型行的 HTTP 配置发送，这里不再注册执行器。"""


def ensure_providers_registered() -> None:
    """图像和视频请求由模型行的 HTTP 配置发送，这里不再注册执行器。"""


__all__ = [
    "GenerationRequest",
    "GenerationResult",
    "ImageProvider",
    "PROVIDER_KEY",
    "VIDEO_PROVIDER_KEY",
    "ProviderCapability",
    "ProviderCapabilities",
    "ProviderRegistry",
    "ReferenceMedia",
    "VideoGenerationRequest",
    "VideoGenerationResult",
    "VideoMediaItem",
    "VideoProvider",
    "VideoProviderRegistry",
    "ensure_providers_registered",
    "ensure_video_providers_registered",
]
