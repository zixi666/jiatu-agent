"""Day 3 验收：地址转坐标 + 连续两次驾车查询，验证缓存命中。

用法：
    python -m scripts.check_map --clear
    python -m scripts.check_map --origin "成都东站" --destination "成都双流机场"
"""

import argparse
import time

from app.db.base import SessionLocal
from app.db.models import MapCache
from app.integrations.map import get_map_provider
from app.integrations.map.cache import driving_cache_key

DEFAULT_ORIGIN = "北京市朝阳区望京SOHO"
DEFAULT_DESTINATION = "北京市海淀区中关村大街1号"


def main() -> int:
    # 命令行参数：允许临时换地址，--clear 保证第一次一定走真实接口
    parser = argparse.ArgumentParser(description="地图接口与缓存验收")
    parser.add_argument("--origin", default=DEFAULT_ORIGIN)
    parser.add_argument("--destination", default=DEFAULT_DESTINATION)
    parser.add_argument(
        "--clear",
        action="store_true",
        help="先清掉这对起终点的缓存，确保第一次是真实请求",
    )
    args = parser.parse_args()

    # geocode 不走缓存，直接调高德；查不到返回 None
    provider = get_map_provider()
    origin = provider.geocode(args.origin)
    destination = provider.geocode(args.destination)
    if origin is None or destination is None:
        print("地址解析失败，检查地址或高德 Key")
        return 1

    print(f"起点: {origin.formatted_address} {origin.lng:.6f},{origin.lat:.6f}")
    print(f"终点: {destination.formatted_address} {destination.lng:.6f},{destination.lat:.6f}")

    session = SessionLocal()
    try:
        # 清掉当前这对起终点的缓存记录，让第 1 次必然 miss
        if args.clear:
            key = driving_cache_key(provider.name, origin, destination)
            deleted = session.query(MapCache).filter(MapCache.cache_key == key).delete()
            session.commit()
            print(f"已清理缓存 {deleted} 条")

        # 同一对起终点连查两次：第 1 次应 api，第 2 次应 cache
        for i in (1, 2):
            started = time.time()
            result = provider.driving(origin, destination)
            elapsed = time.time() - started
            print(
                f"第 {i} 次: {result.distance_meters / 1000:.1f} 公里, "
                f"{result.duration_seconds / 60:.0f} 分钟, "
                f"source={result.source}, 耗时 {elapsed:.2f} 秒"
            )

        print(f"map_cache 行数: {session.query(MapCache).count()}")
    finally:
        session.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
