"""图片理解入口：按 VISION_PROVIDER 切换 Mock 与多模态模型。"""

from functools import lru_cache

from app.config import get_settings
from app.integrations.vision.base import VisionError, VisionProvider
from app.integrations.vision.mock import MockVisionProvider
from app.integrations.vision.openai_vision import OpenAIVisionProvider
from app.integrations.vision.teleai import TeleAIVisionProvider

__all__ = ["VisionError", "VisionProvider", "get_vision_provider"]


@lru_cache
def get_vision_provider() -> VisionProvider:
    settings = get_settings()
    if settings.vision_provider == "teleai":
        return TeleAIVisionProvider()
    if settings.vision_provider == "openai":
        return OpenAIVisionProvider()
    return MockVisionProvider(settings.mock_ocr_address, settings.mock_ocr_mode)
