"""TeleAI 星辰多模态理解：直连 HTTP，避免 OpenAI SDK 拼错自定义路径。"""

import base64
import time
from uuid import uuid4

import httpx

from app.config import get_settings
from app.integrations.vision.base import VisionError
from app.integrations.vision.openai_vision import (
    ADDRESS_PROMPT,
    PROFILE_PROMPT,
    OpenAIVisionProvider,
)

DEFAULT_URL = "https://api-maas.teleai.com.cn/aipaas/mllm/v1/telemm30b/completions"
DEFAULT_MODEL = "TeleAI/TeleMM"


class TeleAIVisionProvider(OpenAIVisionProvider):
    name = "teleai"

    def __init__(self) -> None:
        settings = get_settings()
        self.api_key = settings.teleai_api_key.strip()
        if not self.api_key:
            raise VisionError("未配置 TELEAI_API_KEY，无法调用 TeleAI 视觉模型")
        self.url = settings.teleai_vision_url or DEFAULT_URL
        self.model = settings.vision_model or DEFAULT_MODEL

    def _ask(
        self,
        image_bytes: bytes,
        mime_type: str,
        prompt: str,
        response_format: dict | None = None,
    ) -> str:
        encoded = base64.b64encode(image_bytes).decode("ascii")
        data_uri = f"data:{mime_type or 'image/jpeg'};base64,{encoded}"

        payload = {
            "traceId": uuid4().hex,
            "timestamp": int(time.time()),
            "model": self.model,
            "stream": False,
            "temperature": 0,
            "chat_template_kwargs": {"enable_thinking": False},
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {"type": "image_url", "image_url": {"url": data_uri}},
                    ],
                }
            ],
        }
        if response_format is not None:
            payload["response_format"] = response_format

        try:
            response = httpx.post(
                self.url,
                json=payload,
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json",
                },
                timeout=60,
            )
            response.raise_for_status()
            data = response.json()
            content = (data.get("choices") or [{}])[0].get("message", {}).get("content")
        except VisionError:
            raise
        except Exception as exc:
            raise VisionError(f"TeleAI 图片识别失败：{exc}") from exc

        if not content:
            raise VisionError("TeleAI 没有返回识别内容")
        return str(content).strip()

    def extract_profile(self, image_bytes: bytes, mime_type: str) -> dict:
        # 让模型直接返回 JSON，减少解析失败
        text = self._ask(
            image_bytes,
            mime_type,
            PROFILE_PROMPT,
            response_format={"type": "json_object"},
        )
        return self._profile_from_text(text)

    def extract_address(self, image_bytes: bytes, mime_type: str) -> str:
        text = self._ask(image_bytes, mime_type, ADDRESS_PROMPT)
        text = text.strip().strip("`\"'“”")
        if not text or "NO_ADDRESS" in text:
            raise VisionError("图片中没有识别到地址，请换一张更清晰的截图")
        return text.splitlines()[0].strip()[:200]
