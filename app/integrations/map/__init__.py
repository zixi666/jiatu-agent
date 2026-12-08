"""地图服务入口：业务层通过 get_map_provider() 获取带缓存的地图实例。"""

from functools import lru_cache

from app.config import get_settings
from app.db.base import SessionLocal
from app.integrations.map.amap import AmapMapProvider
from app.integrations.map.base import GeoPoint, MapProvider, RouteResult
from app.integrations.map.cache import CachedMapProvider

__all__ = ["GeoPoint", "MapProvider", "RouteResult", "get_map_provider"]


@lru_cache
def get_map_provider() -> MapProvider:
    """进程内单例：高德实现 + 数据库缓存。"""
    settings = get_settings()
    inner = AmapMapProvider(settings.amap_api_key)
    return CachedMapProvider(inner, SessionLocal, settings.map_cache_ttl_seconds)
