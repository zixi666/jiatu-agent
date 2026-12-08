"""本地中文 TTS（sherpa-onnx VITS / aishell3）：CPU 上 RTF≈0.07，无外部依赖。"""

import io
import logging
import re
import threading
import time
import wave
from pathlib import Path

from app.config import get_settings
from app.integrations.tts.base import TtsError, TtsProvider

logger = logging.getLogger(__name__)

_tts = None
_load_lock = threading.Lock()
_decode_lock = threading.Lock()

DIGITS = "零一二三四五六七八九"
UNITS = ["", "十", "百", "千"]


def _num2cn(value: int) -> str:
    if value == 0:
        return "零"
    text = ""
    digits = str(value)
    for index, ch in enumerate(digits):
        digit = int(ch)
        pos = len(digits) - index - 1
        if digit == 0:
            if text and not text.endswith("零"):
                text += "零"
        else:
            text += DIGITS[digit] + UNITS[pos]
    return text.rstrip("零").replace("一十", "十")


def _cn_numbers(text: str) -> str:
    """aishell3 的词典没有阿拉伯数字，先转中文读法，避免 OOV 被丢掉。"""
    return re.sub(r"\d+", lambda m: _num2cn(int(m.group())), text)


def _build_tts(model_dir: str, threads: int):
    import sherpa_onnx

    base = Path(model_dir)
    model = base / "model.onnx"
    if not model.exists():
        raise TtsError(f"本地语音合成模型缺失：{model_dir}")
    vits = sherpa_onnx.OfflineTtsVitsModelConfig(
        model=str(model),
        tokens=str(base / "tokens.txt"),
        lexicon=str(base / "lexicon.txt"),
    )
    config = sherpa_onnx.OfflineTtsConfig(
        model=sherpa_onnx.OfflineTtsModelConfig(
            vits=vits, num_threads=threads, provider="cpu"
        ),
        max_num_sentences=1,
    )
    return sherpa_onnx.OfflineTts(config)


class LocalVitsTtsProvider(TtsProvider):
    name = "local"

    def __init__(self) -> None:
        settings = get_settings()
        self.model_dir = settings.local_tts_model_dir
        self.threads = max(1, int(settings.local_tts_num_threads))
        self.speaker_id = int(settings.local_tts_speaker_id)
        self.speed = float(settings.local_tts_speed)
        self._tts = None

    def _get_tts(self):
        global _tts
        if self._tts is None:
            with _load_lock:
                if _tts is None:
                    started = time.monotonic()
                    _tts = _build_tts(self.model_dir, self.threads)
                    logger.info(
                        "本地 TTS 模型加载完成：%.1fs", time.monotonic() - started
                    )
            self._tts = _tts
        return self._tts

    def synthesize(self, text: str) -> bytes:
        content = _cn_numbers((text or "").strip())
        if not content:
            raise TtsError("没有要朗读的文字")

        started = time.monotonic()
        try:
            tts = self._get_tts()
            # sherpa 的 generate 不是线程安全的，串行化保证多请求不交错
            with _decode_lock:
                audio = tts.generate(content, sid=self.speaker_id, speed=self.speed)
        except TtsError:
            raise
        except Exception as exc:
            raise TtsError(f"本地语音合成失败：{exc}") from exc

        if not audio.samples:
            raise TtsError("语音合成为空，请换个说法再试")

        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(audio.sample_rate)
            handle.writeframes(
                b"".join(
                    int(max(-1.0, min(1.0, sample)) * 32767).to_bytes(
                        2, "little", signed=True
                    )
                    for sample in audio.samples
                )
            )
        data = buffer.getvalue()
        duration = len(audio.samples) / audio.sample_rate
        logger.info(
            "本地 TTS 完成：%d 字，%.1fs 音频，%.2fs 合成，RTF=%.2f",
            len(content),
            duration,
            time.monotonic() - started,
            (time.monotonic() - started) / duration if duration else 0,
        )
        return data
