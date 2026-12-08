"""邮件发送接口：登录验证码与课程通知共用。"""

from abc import ABC, abstractmethod


class EmailError(Exception):
    """邮件发送失败，消息可直接展示给用户。"""


class EmailProvider(ABC):
    name: str

    @abstractmethod
    def send(self, to: str, subject: str, body: str) -> None:
        """发送纯文本邮件；失败抛 EmailError。"""
