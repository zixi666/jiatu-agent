"""语音合成入口：按 TTS_PROVIDER 选择本地 VITS；browser 模式由前端朗读。"""

from functools import lru_cache

from app.config import get_settings
from app.integrations.tts.base import TtsError, TtsProvider
from app.integrations.tts.local import LocalVitsTtsProvider

__all__ = ["TtsError", "TtsProvider", "get_tts_provider"]


@lru_cache
def get_tts_provider() -> TtsProvider | None:
    settings = get_settings()
    if settings.tts_provider == "local":
        return LocalVitsTtsProvider()
    # browser / mock：不在服务端合成，前端用 Web Speech API 或静默
    return None
