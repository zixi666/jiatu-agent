"""阿里云短信占位实现：配置齐全后再接入官方 SDK。"""

from app.integrations.sms.base import SmsError, SmsProvider, SmsResult


class AliyunSmsProvider(SmsProvider):
    name = "aliyun"

    def send(self, phone: str, content: str) -> SmsResult:
        raise SmsError("阿里云短信渠道尚未接入，请使用 SMS_PROVIDER=mock")
