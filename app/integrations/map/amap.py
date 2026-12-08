"""高德地图 Web 服务实现：地理编码 + 驾车路线。"""

import json
import time
import urllib.parse
import urllib.request

from app.config import get_settings
from app.integrations.map.base import GeoPoint, MapProvider, RouteResult


class AmapError(Exception):
    """高德接口返回错误，保留 info 与 infocode 便于排查。"""

    def __init__(self, info: str, infocode: str = "") -> None:
        super().__init__(f"高德接口错误：{info}（{infocode}）")
        self.info = info
        self.infocode = infocode


class AmapMapProvider(MapProvider):
    name = "amap"
    BASE_URL = "https://restapi.amap.com/v3"

    def __init__(self, api_key: str | None = None, timeout: int = 10) -> None:
        self.api_key = api_key or get_settings().amap_api_key
        if not self.api_key:
            raise ValueError("未配置 AMAP_API_KEY，请在 .env 中填写")
        self.timeout = timeout

    def _get(self, path: str, params: dict) -> dict:
        """统一发请求并检查高德业务状态码；QPS 超限时退避重试。"""
        params = {**params, "key": self.api_key}
        url = f"{self.BASE_URL}{path}?{urllib.parse.urlencode(params)}"

        for attempt in range(3):
            try:
                with urllib.request.urlopen(url, timeout=self.timeout) as resp:
                    data = json.load(resp)
            except Exception as exc:  # 网络超时、DNS 失败等
                raise AmapError(f"请求失败：{exc}") from exc

            if data.get("status") == "1":
                return data

            infocode = data.get("infocode", "")
            if infocode == "10021" and attempt < 2:
                # CUQPS_HAS_EXCEEDED_THE_LIMIT：个人 Key 频率限制低，退避后重试
                time.sleep(1.5 * (attempt + 1))
                continue

            raise AmapError(data.get("info", "未知错误"), infocode)

        raise AmapError("请求重试次数已用完", "10021")

    def geocode(self, address: str) -> GeoPoint | None:
        """地址 -> 坐标；查不到返回 None。"""
        address = (address or "").strip()
        if not address:
            return None

        data = self._get("/geocode/geo", {"address": address})
        geocodes = data.get("geocodes") or []
        if not geocodes:
            return None

        first = geocodes[0]
        lng, lat = first["location"].split(",")
        return GeoPoint(
            lng=float(lng),
            lat=float(lat),
            formatted_address=first.get("formatted_address"),
        )

    def driving(self, origin: GeoPoint, destination: GeoPoint) -> RouteResult:
        """两点驾车距离（米）与时长（秒）。"""
        data = self._get(
            "/direction/driving",
            {
                "origin": f"{origin.lng:.6f},{origin.lat:.6f}",
                "destination": f"{destination.lng:.6f},{destination.lat:.6f}",
                "strategy": 0,  # 0 = 速度优先
            },
        )
        paths = (data.get("route") or {}).get("paths") or []
        if not paths:
            raise AmapError("未返回可用路线", data.get("infocode", ""))

        path = paths[0]
        return RouteResult(
            distance_meters=int(path["distance"]),
            duration_seconds=int(path["duration"]),
            source="api",
        )
