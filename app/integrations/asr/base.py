"""语音识别接口：把短语音转成文字。"""

from abc import ABC, abstractmethod


class AsrError(Exception):
    """语音识别失败，消息可直接展示给教练。"""


class AsrProvider(ABC):
    """ASR 抽象；audio_bytes 为单轨 PCM 原始字节。"""

    name: str

    @abstractmethod
    def transcribe(self, audio_bytes: bytes, sample_rate: int) -> str:
        """返回识别文本；失败抛 AsrError。"""
