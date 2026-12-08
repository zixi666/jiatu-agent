"""Mock 图片识别：离线演示时返回配置的示例地址。"""

from app.integrations.vision.base import VisionProvider

DEFAULT_ADDRESS = "北京市朝阳区望京SOHO T1座"


class MockVisionProvider(VisionProvider):
    name = "mock"

    def __init__(self, address: str | None = None, mode: str = "address") -> None:
        self.address = (address or DEFAULT_ADDRESS).strip() or DEFAULT_ADDRESS
        # address：只返回地址；student：返回一份完整学员资料，便于离线演示场景二
        self.mode = (mode or "address").strip().lower()

    def extract_address(self, image_bytes: bytes, mime_type: str) -> str:
        return self.address

    def extract_profile(self, image_bytes: bytes, mime_type: str) -> dict:
        if self.mode != "student":
            return super().extract_profile(image_bytes, mime_type)
        return {
            "name": "李明",
            "phone": "13800138000",
            "address": self.address,
            "purchased_minutes": 720,
            "time_preference": "周末上课",
        }
