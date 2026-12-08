"""语音合成接口：把回复文本转成可播放的 wav。"""

from abc import ABC, abstractmethod


class TtsError(Exception):
    """语音合成失败，消息可直接展示给教练。"""


class TtsProvider(ABC):
    """TTS 抽象；返回 16bit 单声道 wav 字节。"""

    name: str

    @abstractmethod
    def synthesize(self, text: str) -> bytes:
        """成功返回 wav bytes；失败抛 TtsError。"""
