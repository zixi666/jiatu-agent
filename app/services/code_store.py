"""登录验证码存储：默认进程内存，配置 REDIS_URL 后跨实例共享。"""

from __future__ import annotations

import threading
from functools import lru_cache
from typing import Protocol

import redis

from app.config import get_settings


class CodeStoreError(RuntimeError):
    """验证码存储不可用（Redis 连接或命令失败）。"""


class CodeStore(Protocol):
    """验证码存储需要的最小接口。"""

    def get(self, phone: str) -> dict | None: ...

    def set(self, phone: str, record: dict, ttl: int) -> None: ...

    def incr_attempts(self, phone: str) -> int: ...

    def delete(self, phone: str) -> None: ...


class MemoryCodeStore:
    """单实例回退：进程内存 + 线程锁。"""

    def __init__(self) -> None:
        self._data: dict[str, dict] = {}
        self._lock = threading.Lock()

    def get(self, phone: str) -> dict | None:
        with self._lock:
            record = self._data.get(phone)
            return dict(record) if record is not None else None

    def set(self, phone: str, record: dict, ttl: int) -> None:
        with self._lock:
            self._data[phone] = dict(record)

    def incr_attempts(self, phone: str) -> int:
        with self._lock:
            record = self._data.get(phone)
            if record is None:
                return 0
            record["attempts"] = int(record.get("attempts", 0)) + 1
            return record["attempts"]

    def delete(self, phone: str) -> None:
        with self._lock:
            self._data.pop(phone, None)


class RedisCodeStore:
    """多实例共享：验证码存 Redis Hash，过期时间交给 Redis。"""

    PREFIX = "jiatu:login-code:"
    # 只在 key 仍存在时自增，避免过期后重新创建无 TTL 的残留键
    INCR_ATTEMPTS_SCRIPT = """
if redis.call('exists', KEYS[1]) == 0 then
    return 0
end
return redis.call('hincrby', KEYS[1], 'attempts', 1)
"""

    def __init__(self, url: str) -> None:
        self._client = redis.Redis.from_url(url, decode_responses=True)

    def _key(self, phone: str) -> str:
        return f"{self.PREFIX}{phone}"

    def _call(self, func, *args, **kwargs):
        try:
            return func(*args, **kwargs)
        except redis.RedisError as exc:
            raise CodeStoreError("验证码存储不可用") from exc

    def get(self, phone: str) -> dict | None:
        values = self._call(self._client.hgetall, self._key(phone))
        if not values:
            return None
        return {
            "code": values.get("code", ""),
            "expires_at": float(values.get("expires_at", 0)),
            "attempts": int(values.get("attempts", 0)),
            "sent_at": float(values.get("sent_at", 0)),
        }

    def set(self, phone: str, record: dict, ttl: int) -> None:
        key = self._key(phone)
        pipe = self._client.pipeline()
        pipe.delete(key)
        pipe.hset(
            key,
            mapping={
                "code": str(record["code"]),
                "expires_at": str(record["expires_at"]),
                "attempts": str(record.get("attempts", 0)),
                "sent_at": str(record["sent_at"]),
            },
        )
        pipe.expire(key, ttl)
        self._call(pipe.execute)

    def incr_attempts(self, phone: str) -> int:
        attempts = self._call(
            self._client.eval, self.INCR_ATTEMPTS_SCRIPT, 1, self._key(phone)
        )
        return int(attempts)

    def delete(self, phone: str) -> None:
        self._call(self._client.delete, self._key(phone))


def _redis_enabled(url: str) -> bool:
    return bool((url or "").strip())


@lru_cache
def get_code_store() -> CodeStore:
    """按配置返回存储；未配置 Redis 时退回进程内存。"""
    settings = get_settings()
    if _redis_enabled(settings.redis_url):
        return RedisCodeStore(settings.redis_url)
    return MemoryCodeStore()


def reset_code_store() -> None:
    """测试或配置热更新时清空缓存。"""
    get_code_store.cache_clear()
