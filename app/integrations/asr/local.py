"""本地 SenseVoice 语音识别（sherpa-onnx）：无网络依赖，CPU 上远快于实时。"""

import array
import logging
import threading
import time
from pathlib import Path

from app.config import get_settings
from app.integrations.asr.base import AsrError, AsrProvider

logger = logging.getLogger(__name__)

# 模型 229MB，进程内只加载一次；多实例各持一份，避免请求时反复初始化
_recognizer = None
_load_lock = threading.Lock()


def _build_recognizer(model_dir: str, threads: int, language: str):
    import sherpa_onnx  # 延迟导入：mock/teleai 模式不必加载 onnxruntime

    model = Path(model_dir) / "model.int8.onnx"
    tokens = Path(model_dir) / "tokens.txt"
    if not model.exists() or not tokens.exists():
        raise AsrError(f"本地语音模型缺失：{model_dir}")
    return sherpa_onnx.OfflineRecognizer.from_sense_voice(
        model=str(model),
        tokens=str(tokens),
        num_threads=threads,
        use_itn=True,
        language=language,
        debug=False,
    )


class LocalSenseVoiceAsrProvider(AsrProvider):
    name = "local"

    def __init__(self) -> None:
        settings = get_settings()
        self.model_dir = settings.local_asr_model_dir
        self.threads = max(1, int(settings.local_asr_num_threads))
        self.language = settings.local_asr_language or "zh"
        self._recognizer = None

    def _get_recognizer(self):
        global _recognizer
        if self._recognizer is None:
            with _load_lock:
                if _recognizer is None:
                    started = time.monotonic()
                    _recognizer = _build_recognizer(
                        self.model_dir, self.threads, self.language
                    )
                    logger.info(
                        "本地 ASR 模型加载完成：%.1fs", time.monotonic() - started
                    )
            self._recognizer = _recognizer
        return self._recognizer

    def transcribe(self, audio_bytes: bytes, sample_rate: int) -> str:
        if int(sample_rate) != 16000:
            raise AsrError(f"本地语音模型只支持 16kHz（收到 {sample_rate}Hz）")

        pcm = array.array("h")
        pcm.frombytes(audio_bytes[: len(audio_bytes) // 2 * 2])
        samples = [value / 32768.0 for value in pcm]
        if not samples:
            raise AsrError("语音内容为空")

        # 静音/环境噪声会被模型幻觉成“我。”之类的单字，先按能量挡掉
        peak = max(abs(value) for value in samples)
        rms = (sum(value * value for value in samples) / len(samples)) ** 0.5

        started = time.monotonic()
        try:
            recognizer = self._get_recognizer()
            stream = recognizer.create_stream()
            stream.accept_waveform(16000, samples)
            recognizer.decode_stream(stream)
            text = (stream.result.text or "").strip()
        except AsrError:
            raise
        except Exception as exc:  # onnxruntime/模型异常，消息可直接给教练看
            raise AsrError(f"本地语音识别失败：{exc}") from exc

        elapsed = time.monotonic() - started
        logger.info(
            "本地 ASR 完成：%.1fs 音频，%.2fs 推理，%d 字，peak=%.3f rms=%.4f",
            len(samples) / 16000,
            elapsed,
            len(text),
            peak,
            rms,
        )

        # 峰值太低说明麦克风没收到人声（或权限被禁/设备静音）
        if peak < 0.02 or rms < 0.004:
            raise AsrError(
                "没有录到声音（麦克风可能被静音），请检查浏览器麦克风权限，靠近说话再试一次"
            )
        # 极短结果多半是噪声幻觉，保留原始音频供排查
        if len(text) <= 2:
            self._dump_debug_audio(audio_bytes, rms, text)
            raise AsrError("没有识别到清晰语音，请靠近麦克风再说一次")
        return text

    def _dump_debug_audio(self, audio_bytes: bytes, rms: float, text: str) -> None:
        try:
            debug_dir = Path("/app/data/asr_debug")
            debug_dir.mkdir(parents=True, exist_ok=True)
            files = sorted(debug_dir.glob("*.pcm"))
            for old in files[:-9]:  # 只留最近 10 份
                old.unlink()
            stamp = time.strftime("%Y%m%d-%H%M%S")
            path = debug_dir / f"{stamp}-rms{rms:.4f}-{len(text)}字.pcm"
            path.write_bytes(audio_bytes)
            logger.info("本地 ASR 疑似无效音频已保存：%s", path)
        except Exception as exc:  # 排查辅助不能影响主流程
            logger.warning("保存调试音频失败：%s", exc)
