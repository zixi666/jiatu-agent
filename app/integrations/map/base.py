"""地图服务接口与数据结构。

业务层只依赖这里的类型，不 import 高德的具体实现，
以后换服务商只改工厂，不动业务代码。
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass(frozen=True)
class GeoPoint:
    """经纬度坐标，高德使用 GCJ-02 坐标系。"""

    lng: float
    lat: float
    formatted_address: str | None = None


@dataclass(frozen=True)
class RouteResult:
    """两点间的驾车结果，距离用米、时长用秒，所有实现统一口径。"""

    distance_meters: int
    duration_seconds: int
    source: str = "api"  # api | cache


class MapProvider(ABC):
    """地图服务抽象：地理编码 + 驾车距离。"""

    name: str

    @abstractmethod
    def geocode(self, address: str) -> GeoPoint | None:
        """地址转坐标；查不到返回 None，由调用方决定提示还是标记待补。"""

    @abstractmethod
    def driving(self, origin: GeoPoint, destination: GeoPoint) -> RouteResult:
        """两点间驾车距离与时长。"""

    def driving_matrix(
        self, origin: GeoPoint, destinations: list[GeoPoint]
    ) -> list[RouteResult]:
        """批量距离：默认逐个调用，具体实现可覆盖为批量接口。"""
        return [self.driving(origin, dest) for dest in destinations]
