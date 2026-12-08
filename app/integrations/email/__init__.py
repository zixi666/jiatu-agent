"""邮件发送入口：按 EMAIL_PROVIDER 切换 Mock 与 SMTP。"""

from functools import lru_cache

from app.config import get_settings
from app.integrations.email.base import EmailError, EmailProvider
from app.integrations.email.mock import MockEmailProvider
from app.integrations.email.smtp import SmtpEmailProvider

__all__ = ["EmailError", "EmailProvider", "get_email_provider"]


@lru_cache
def get_email_provider() -> EmailProvider:
    settings = get_settings()
    if settings.email_provider == "smtp":
        return SmtpEmailProvider()
    return MockEmailProvider()
