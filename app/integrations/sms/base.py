"""短信发送接口：登录验证码与课程通知共用。"""

from abc import ABC, abstractmethod
from dataclasses import dataclass


class SmsError(Exception):
    """短信发送失败，消息可直接展示给用户。"""


@dataclass(frozen=True)
class SmsResult:
    success: bool
    message_id: str | None = None


class SmsProvider(ABC):
    name: str

    @abstractmethod
    def send(self, phone: str, content: str) -> SmsResult:
        """发送短信；失败抛 SmsError。"""
