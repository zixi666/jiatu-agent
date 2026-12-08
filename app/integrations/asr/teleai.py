"""TeleAI 短语音识别：PCM 音频直连同步接口。"""

import base64
import logging
import time
from uuid import uuid4

import httpx

from app.config import get_settings
from app.integrations.asr.base import AsrError, AsrProvider

DEFAULT_URL = "https://api-maas.teleai.com.cn/aipaas/voice/v1/asr/short"
SUCCESS_CODES = {10000, 0}

logger = logging.getLogger(__name__)


class TeleAIAsrProvider(AsrProvider):
    name = "teleai"

    def __init__(self) -> None:
        settings = get_settings()
        self.api_key = settings.teleai_api_key.strip()
        if not self.api_key:
            raise AsrError("未配置 TELEAI_API_KEY，无法调用语音识别")
        self.url = settings.teleai_asr_url or DEFAULT_URL
        self.app_id = (settings.teleai_app_id or "").strip()
        # 该接口偶发 50 秒级超时和 WAF 403：快速失败 + 重试，比死等一次更稳
        self.timeout = max(5.0, float(settings.teleai_asr_timeout))
        self.retries = max(0, int(settings.teleai_asr_retries))

    def _post(self, audio_bytes: bytes, sample_rate: int) -> dict:
        payload = {
            "req_id": uuid4().hex,
            "audio_data": base64.b64encode(audio_bytes).decode("ascii"),
            "sample_rate": int(sample_rate),
            "enable_punc": True,
            "enable_itn": True,
        }
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        if self.app_id:
            headers["X-APP-ID"] = self.app_id

        response = httpx.post(
            self.url, json=payload, headers=headers, timeout=self.timeout
        )
        response.raise_for_status()
        return response.json()

    def transcribe(self, audio_bytes: bytes, sample_rate: int) -> str:
        last_error = "未知错误"
        attempts = self.retries + 1

        for attempt in range(1, attempts + 1):
            started = time.monotonic()
            try:
                data = self._post(audio_bytes, sample_rate)
            except Exception as exc:  # 网络异常、超时、403 页面、非 JSON 都在这里
                last_error = f"{type(exc).__name__}: {exc}"
                logger.warning(
                    "TeleAI ASR 第 %s/%s 次请求失败（%.1fs）：%s",
                    attempt,
                    attempts,
                    time.monotonic() - started,
                    last_error[:300],
                )
            else:
                elapsed = time.monotonic() - started
                code = data.get("code")
                if code in SUCCESS_CODES:
                    sentences = (data.get("result") or {}).get("sentences") or []
                    text = "".join(
                        str(item.get("texts") or "") for item in sentences
                    ).strip()
                    logger.info(
                        "TeleAI ASR 成功：%d 字节 %dHz，%.1fs，识别 %d 字",
                        len(audio_bytes),
                        sample_rate,
                        elapsed,
                        len(text),
                    )
                    return text
                # 业务侧明确报错（配额、参数等），重试无意义
                raise AsrError(
                    f"语音识别失败：{data.get('message') or '未知错误'}（{code}）"
                )

            if attempt < attempts:
                time.sleep(0.5 * attempt)

        raise AsrError(
            "语音识别服务暂时不可用（第三方接口超时或被拒绝），"
            "请再说一次或改用文字输入"
        )
