"""VideoProvider 抽象接口（万相视频生成）。"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Callable, Optional


ProgressCb = Callable[[int, str], None]


@dataclass
class VideoMediaItem:
    """视频生成请求中的媒体素材（对齐 wan3.0 media[]）。"""

    type: str  # first_frame | last_frame | reference_image | reference_video | reference_audio
    url: str
    asset_id: int | None = None


@dataclass
class VideoGenerationRequest:
    """统一的视频生成请求。"""

    prompt: str
    mode: str  # t2v | first_frame | first_last_frame | reference
    media: list[VideoMediaItem] = field(default_factory=list)
    resolution: str = "720P"
    ratio: str = "adaptive"
    duration: int = 5
    audio: bool = True
    seed: Optional[int] = None
    watermark: bool = False
    extra_params: dict[str, Any] = field(default_factory=dict)


@dataclass(init=False)
class VideoGenerationResult:
    """统一的视频生成结果。"""

    video_url: str = ""
    remote_task_id: str = ""
    provider_name: str = ""
    model_name: str = ""
    error: Optional[str] = None
    duration: float | None = None
    ratio: str | None = None
    raw_response: dict[str, Any] = field(default_factory=dict)

    def __init__(
        self,
        video_url: str = "",
        remote_task_id: str = "",
        provider_name: str = "",
        model_name: str = "",
        error: Optional[str] = None,
        duration: float | None = None,
        ratio: str | None = None,
        raw_response: dict[str, Any] | None = None,
    ) -> None:
        self.video_url = video_url
        self.remote_task_id = remote_task_id
        self.provider_name = provider_name
        self.model_name = model_name
        self.error = error
        self.duration = duration
        self.ratio = ratio
        self.raw_response = raw_response if raw_response is not None else {}


@dataclass
class VideoProviderCapabilities:
    name: str
    model_id: str
    media_kind: str = "video"
    notes: str = ""
    modes: list[str] = field(
        default_factory=lambda: [
            "t2v",
            "first_frame",
            "first_last_frame",
            "reference",
        ]
    )


class VideoProvider(ABC):
    """视频生成供应商抽象基类。"""

    @abstractmethod
    async def generate(
        self,
        request: VideoGenerationRequest,
        *,
        progress: ProgressCb | None = None,
        is_cancelled: Callable[[], bool] | None = None,
    ) -> VideoGenerationResult:
        ...

    @abstractmethod
    def get_capabilities(self) -> VideoProviderCapabilities:
        ...

    @abstractmethod
    def validate_request(self, request: VideoGenerationRequest) -> tuple[bool, str]:
        ...

    async def cancel(self, remote_task_id: str) -> bool:
        """尽力取消远程任务；默认不支持。"""
        _ = remote_task_id
        return False

    async def fetch_existing(
        self,
        remote_task_id: str,
        *,
        progress: ProgressCb | None = None,
        is_cancelled: Callable[[], bool] | None = None,
    ) -> VideoGenerationResult:
        """Re-query an already submitted remote task. Default: unsupported."""
        _ = progress, is_cancelled
        return VideoGenerationResult(
            error="当前视频供应商不支持按 task_id 召回",
            remote_task_id=remote_task_id,
        )
