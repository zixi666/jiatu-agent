"""密码哈希：PBKDF2-SHA256，避免明文存储，也不引入额外依赖。"""

import hashlib
import hmac
import secrets

ITERATIONS = 240_000
ALGORITHM = "pbkdf2_sha256"
PASSWORD_MIN_LENGTH = 8
PASSWORD_MAX_LENGTH = 64


def password_error(password: str) -> str | None:
    """密码规则：8-64 位，同时包含字母和数字。"""
    if len(password) < PASSWORD_MIN_LENGTH:
        return f"密码至少 {PASSWORD_MIN_LENGTH} 位"
    if len(password) > PASSWORD_MAX_LENGTH:
        return f"密码最多 {PASSWORD_MAX_LENGTH} 位"
    if not any(char.isalpha() and char.isascii() for char in password):
        return "密码需同时包含字母和数字"
    if not any(char.isdigit() for char in password):
        return "密码需同时包含字母和数字"
    return None


def hash_password(password: str) -> str:
    """返回 pbkdf2_sha256$迭代次数$盐$摘要 格式的字符串。"""
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, ITERATIONS
    )
    return f"{ALGORITHM}${ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str | None) -> bool:
    """校验密码；格式不合法或未设置密码时返回 False。"""
    if not stored or not password:
        return False
    try:
        algorithm, iterations, salt_hex, digest_hex = stored.split("$", 3)
        if algorithm != ALGORITHM:
            return False
        digest = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            bytes.fromhex(salt_hex),
            int(iterations),
        )
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(digest.hex(), digest_hex)
