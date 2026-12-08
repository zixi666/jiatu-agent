"""语音识别入口：按 ASR_PROVIDER 切换 Mock、TeleAI 与本地 SenseVoice。"""

from functools import lru_cache

from app.config import get_settings
from app.integrations.asr.base import AsrError, AsrProvider
from app.integrations.asr.local import LocalSenseVoiceAsrProvider
from app.integrations.asr.mock import MockAsrProvider
from app.integrations.asr.teleai import TeleAIAsrProvider

__all__ = ["AsrError", "AsrProvider", "get_asr_provider"]


@lru_cache
def get_asr_provider() -> AsrProvider:
    settings = get_settings()
    if settings.asr_provider == "teleai":
        return TeleAIAsrProvider()
    if settings.asr_provider == "local":
        return LocalSenseVoiceAsrProvider()
    return MockAsrProvider(settings.mock_asr_text)
