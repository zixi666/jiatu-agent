"""图片理解接口：从图片中提取地址文本。"""

from abc import ABC, abstractmethod


class VisionError(Exception):
    """图片识别失败，消息可直接展示给教练。"""


class VisionProvider(ABC):
    """图片理解抽象；业务层不依赖具体多模态模型。"""

    name: str

    @abstractmethod
    def extract_address(self, image_bytes: bytes, mime_type: str) -> str:
        """返回图片中的地址文本；没有地址时抛 VisionError。"""

    def extract_profile(self, image_bytes: bytes, mime_type: str) -> dict:
        """返回学员资料字段；默认只识别地址，兼容旧实现。"""
        return {
            "name": None,
            "phone": None,
            "address": self.extract_address(image_bytes, mime_type),
            "purchased_minutes": None,
            "time_preference": None,
        }
