"""ImageProvider 抽象接口（PRD §6.2）。"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional


class ProviderCapability(Enum):
    """供应商标识的能力"""

    TEXT_TO_IMAGE = "t2i"
    IMAGE_TO_IMAGE = "i2i"
    MULTI_REF = "multi_ref"
    INPAINTING = "inpainting"
    UPSCALE = "upscale"
    PROMPT_SENSITIVE = "prompt_sensitive"


@dataclass
class ReferenceMedia:
    """生成请求中的参考媒体（图/视频/音频）。"""

    url: str
    media_kind: str = "image"  # image | video | audio
    mime: str | None = None
    asset_id: int | None = None


@dataclass
class GenerationRequest:
    """统一的生成请求"""

    prompt: str
    reference_media: list[ReferenceMedia] = field(default_factory=list)
    size: Optional[str] = None
    negative_prompt: Optional[str] = None
    seed: Optional[int] = None
    extra_params: dict = field(default_factory=dict)


@dataclass
class GenerationResult:
    """统一的生成结果"""

    image_url: str
    width: int = 0
    height: int = 0
    seed: Optional[int] = None
    provider_name: str = ""
    model_name: str = ""
    raw_response: dict = field(default_factory=dict)
    error: Optional[str] = None


@dataclass
class ProviderCapabilities:
    """供应商能力描述"""

    name: str
    model_id: str
    capabilities: list[ProviderCapability]
    supported_sizes: list[str]
    max_reference_images: int = 0
    prompt_language: str = "zh"
    notes: str = ""
    supports_reference_image: bool = True
    supports_reference_video: bool = False
    supports_reference_audio: bool = False


class ImageProvider(ABC):
    """图像生成供应商抽象基类"""

    @abstractmethod
    async def generate(self, request: GenerationRequest) -> GenerationResult:
        """生成图像（异步）"""
        ...

    @abstractmethod
    def get_capabilities(self) -> ProviderCapabilities:
        """获取供应商能力描述"""
        ...

    @abstractmethod
    def validate_request(self, request: GenerationRequest) -> tuple[bool, str]:
        """校验请求参数是否合法，返回 (ok, error_message)"""
        ...

    def is_capable(self, capability: ProviderCapability) -> bool:
        """检查是否支持某项能力"""
        caps = self.get_capabilities()
        return capability in caps.capabilities

    _ALLOWED_REFERENCE_KINDS = frozenset({"image", "video", "audio"})

    def _validate_reference_kinds(self, request: GenerationRequest) -> tuple[bool, str]:
        """按 ProviderCapabilities 门禁校验 reference_media 的 media_kind。"""
        caps = self.get_capabilities()
        for m in request.reference_media:
            kind = (m.media_kind or "").lower()
            if kind not in self._ALLOWED_REFERENCE_KINDS:
                return False, f"不支持的参考素材类型: {m.media_kind or ''}"
            if kind == "image" and not caps.supports_reference_image:
                return False, "当前模型不支持图片参考素材"
            if kind == "video" and not caps.supports_reference_video:
                return False, "当前模型不支持视频参考素材"
            if kind == "audio" and not caps.supports_reference_audio:
                return False, "当前模型不支持音频参考素材"
        return True, ""
