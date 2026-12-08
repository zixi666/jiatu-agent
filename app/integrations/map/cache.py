"""地图查询缓存：读写 map_cache 表，命中就不再请求高德。"""

from datetime import datetime, timedelta

from sqlalchemy.exc import IntegrityError

from app.config import get_settings
from app.db.models import MapCache
from app.integrations.map.base import GeoPoint, MapProvider, RouteResult


def _point_key(point: GeoPoint) -> str:
    """坐标统一保留 6 位小数，避免同一点因精度不同击穿缓存。"""
    return f"{point.lng:.6f},{point.lat:.6f}"


def driving_cache_key(
    provider_name: str, origin: GeoPoint, destination: GeoPoint
) -> str:
    """驾车缓存键：provider|driving|起点|终点，脚本与缓存层共用同一算法。"""
    return (
        f"{provider_name}|driving|"
        f"{_point_key(origin)}|{_point_key(destination)}"
    )


class CachedMapProvider(MapProvider):
    """包装任意 MapProvider，给驾车查询加一层 MySQL 缓存。"""

    def __init__(
        self, inner: MapProvider, session_factory, ttl_seconds: int | None = None
    ) -> None:
        self.inner = inner
        self.session_factory = session_factory
        self.name = inner.name
        self.ttl_seconds = ttl_seconds or get_settings().map_cache_ttl_seconds

    def geocode(self, address: str) -> GeoPoint | None:
        # 坐标不缓存：查到的坐标会直接写回学员/教练表，后续不再重复查询
        return self.inner.geocode(address)

    def driving(self, origin: GeoPoint, destination: GeoPoint) -> RouteResult:
        origin_key = _point_key(origin)
        destination_key = _point_key(destination)
        key = driving_cache_key(self.name, origin, destination)
        now = datetime.now()

        session = self.session_factory()
        try:
            row = session.query(MapCache).filter(MapCache.cache_key == key).first()
            if row is not None and row.expires_at > now:
                return RouteResult(
                    distance_meters=row.distance_meters,
                    duration_seconds=row.duration_seconds,
                    source="cache",
                )

            result = self.inner.driving(origin, destination)

            if row is None:
                session.add(
                    MapCache(
                        cache_key=key,
                        provider=self.name,
                        origin=origin_key,
                        destination=destination_key,
                        distance_meters=result.distance_meters,
                        duration_seconds=result.duration_seconds,
                        created_at=now,
                        expires_at=now + timedelta(seconds=self.ttl_seconds),
                    )
                )
            else:
                # 过期记录直接覆盖，避免表无限增长
                row.distance_meters = result.distance_meters
                row.duration_seconds = result.duration_seconds
                row.created_at = now
                row.expires_at = now + timedelta(seconds=self.ttl_seconds)

            try:
                session.commit()
            except IntegrityError:
                # 并发下另一个进程先写入了同一 key，忽略即可
                session.rollback()
            return result
        finally:
            session.close()
