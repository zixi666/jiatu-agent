"""SMTP 邮件发送：兼容 Brevo、Resend、QQ/163 邮箱等。"""

import smtplib
from email.message import EmailMessage

from app.config import get_settings
from app.integrations.email.base import EmailError, EmailProvider


class SmtpEmailProvider(EmailProvider):
    name = "smtp"

    def __init__(self) -> None:
        settings = get_settings()
        self.host = settings.smtp_host.strip()
        self.port = int(settings.smtp_port)
        self.user = settings.smtp_user.strip()
        self.password = settings.smtp_password
        self.from_addr = (settings.smtp_from or settings.smtp_user).strip()
        self.use_ssl = settings.smtp_use_ssl
        self.starttls = settings.smtp_starttls
        if not self.host or not self.from_addr:
            raise EmailError("未配置 SMTP_HOST 或 SMTP_FROM")

    def send(self, to: str, subject: str, body: str) -> None:
        message = EmailMessage()
        message["From"] = self.from_addr
        message["To"] = to
        message["Subject"] = subject
        message.set_content(body)

        try:
            if self.use_ssl:
                server = smtplib.SMTP_SSL(self.host, self.port, timeout=20)
            else:
                server = smtplib.SMTP(self.host, self.port, timeout=20)
                if self.starttls:
                    server.starttls()
            if self.user:
                server.login(self.user, self.password)
            server.send_message(message)
            server.quit()
        except Exception as exc:
            raise EmailError(f"邮件发送失败：{exc}") from exc
