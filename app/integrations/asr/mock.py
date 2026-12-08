"""Mock 语音识别：离线演示时返回固定句子。"""

from app.integrations.asr.base import AsrProvider

DEFAULT_TEXT = "查一下王芳的信息"


class MockAsrProvider(AsrProvider):
    name = "mock"

    def __init__(self, text: str | None = None) -> None:
        self.text = (text or DEFAULT_TEXT).strip() or DEFAULT_TEXT

    def transcribe(self, audio_bytes: bytes, sample_rate: int) -> str:
        return self.text
