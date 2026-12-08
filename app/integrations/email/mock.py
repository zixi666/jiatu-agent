"""Mock 邮件：打印到控制台，离线演示用。"""

from app.integrations.email.base import EmailProvider


class MockEmailProvider(EmailProvider):
    name = "mock"

    def send(self, to: str, subject: str, body: str) -> None:
        print(f"[mock email] -> {to}: {subject}\n{body}")
