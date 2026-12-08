"""短信发送入口：按 SMS_PROVIDER 切换 Mock 与阿里云。"""

from functools import lru_cache

from app.config import get_settings
from app.integrations.sms.aliyun import AliyunSmsProvider
from app.integrations.sms.base import SmsError, SmsProvider, SmsResult
from app.integrations.sms.mock import MockSmsProvider

__all__ = ["SmsError", "SmsProvider", "SmsResult", "get_sms_provider"]


@lru_cache
def get_sms_provider() -> SmsProvider:
    settings = get_settings()
    if settings.sms_provider == "aliyun":
        return AliyunSmsProvider()
    return MockSmsProvider()
