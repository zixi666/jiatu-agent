"""多模态 LLM 图片识别：地址截图或学员纸质资料。"""

import base64
import json
import re

from app.agent.llm import get_client
from app.config import get_settings
from app.integrations.vision.base import VisionError, VisionProvider

ADDRESS_PROMPT = (
    "请提取图片中的完整中文地址（省市区 + 详细地址）。"
    "只输出地址本身，一行，不要任何解释；如果没有地址，只输出 NO_ADDRESS。"
)

PROFILE_PROMPT = """你是学员资料识别助手。请从图片中提取学员报名信息，只输出 JSON：
{
  "name": "姓名，没有则 null",
  "phone": "11 位手机号，没有则 null",
  "address": "完整上课地址，没有则 null",
  "purchased_minutes": "购买课时分钟数，没有则 null",
  "time_preference": "时间偏好原话，没有则 null"
}

要求：
1. 只提取图片中明确出现的信息，不要猜测或补全。
2. 课时若写“6 小时”请换算成 360；无法确定填 null。
3. 不要输出 JSON 以外的任何文字。"""


def _clean_text(value) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


class OpenAIVisionProvider(VisionProvider):
    name = "openai"

    def _ask(
        self,
        image_bytes: bytes,
        mime_type: str,
        prompt: str,
        response_format: dict | None = None,
    ) -> str:
        settings = get_settings()
        model = settings.vision_model or settings.llm_model
        if not model:
            raise VisionError("未配置视觉模型，请设置 VISION_MODEL 或 LLM_MODEL")

        encoded = base64.b64encode(image_bytes).decode("ascii")
        data_uri = f"data:{mime_type or 'image/jpeg'};base64,{encoded}"
        payload = {
            "model": model,
            "temperature": 0,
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
            response = get_client().chat.completions.create(**payload)
            return (response.choices[0].message.content or "").strip()
        except Exception as exc:
            raise VisionError(f"图片识别失败：{exc}") from exc

    def extract_address(self, image_bytes: bytes, mime_type: str) -> str:
        text = self._ask(image_bytes, mime_type, ADDRESS_PROMPT)
        text = text.strip().strip("`\"'“”")
        if not text or "NO_ADDRESS" in text:
            raise VisionError("图片中没有识别到地址，请换一张更清晰的截图")
        return text.splitlines()[0].strip()[:200]

    def extract_profile(self, image_bytes: bytes, mime_type: str) -> dict:
        text = self._ask(image_bytes, mime_type, PROFILE_PROMPT)
        return self._profile_from_text(text)

    def _profile_from_text(self, text: str) -> dict:
        data = self._parse_json(text)

        raw_minutes = data.get("purchased_minutes")
        minutes = None
        if raw_minutes not in (None, "", "null", "None"):
            digits = re.sub(r"\D", "", str(raw_minutes))
            if digits and int(digits) > 0:
                minutes = int(digits)

        profile = {
            "name": _clean_text(data.get("name")),
            "phone": _clean_text(data.get("phone")),
            "address": _clean_text(data.get("address")),
            "purchased_minutes": minutes,
            "time_preference": _clean_text(data.get("time_preference")),
        }
        if not any(profile.values()):
            raise VisionError("图片中没有识别到学员资料，请换一张更清晰的照片")
        return profile

    @staticmethod
    def _parse_json(text: str) -> dict:
        stripped = text.strip()
        if stripped.startswith("```"):
            stripped = re.sub(r"^```[a-zA-Z]*\s*", "", stripped)
            stripped = re.sub(r"\s*```$", "", stripped)

        start = stripped.find("{")
        end = stripped.rfind("}")
        if start == -1 or end <= start:
            raise VisionError("图片识别结果不是有效的学员资料")

        try:
            data = json.loads(stripped[start : end + 1])
        except ValueError as exc:
            raise VisionError("图片识别结果解析失败，请重试") from exc
        if not isinstance(data, dict):
            raise VisionError("图片识别结果格式不正确")
        return data
