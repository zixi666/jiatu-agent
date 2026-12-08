"""Mock 短信：打印到控制台，离线演示用。"""

from app.integrations.sms.base import SmsProvider, SmsResult


class MockSmsProvider(SmsProvider):
    name = "mock"

    def send(self, phone: str, content: str) -> SmsResult:
        print(f"[mock sms] -> {phone}: {content}")
        return SmsResult(success=True)
