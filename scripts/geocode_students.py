"""为教练和学员批量回填经纬度（Day 3）。

逐条提交：中途失败不影响已完成的部分；
统计区分「地址为空」「解析不到」「接口异常」三种情况。
"""

import time

from app.db.base import SessionLocal
from app.db.models import Coach, Student
from app.integrations.map import get_map_provider
from app.integrations.map.amap import AmapError

RETRY_TIMES = 2
RETRY_DELAY = 1.0
REQUEST_INTERVAL = 0.2  # 个人 Key QPS 低，主动控速


def _geocode_with_retry(provider, address: str):
    """接口异常时重试；地址解析不到属于正常结果，直接返回 None。"""
    last_error: Exception | None = None
    for attempt in range(RETRY_TIMES):
        try:
            return provider.geocode(address)
        except AmapError as exc:
            last_error = exc
            if attempt < RETRY_TIMES - 1:
                time.sleep(RETRY_DELAY * (attempt + 1))
    raise last_error  # type: ignore[misc]


def main() -> None:
    session = SessionLocal()
    provider = get_map_provider()

    coach = session.query(Coach).first()
    # (对象, 地址, 经度字段, 纬度字段)：教练用出发地坐标，学员用地址坐标
    targets = [(coach, coach.depart_address, "depart_lng", "depart_lat")]
    targets += [(s, s.address, "lng", "lat") for s in session.query(Student).all()]

    ok = skipped = not_found = failed = 0
    try:
        for obj, address, lng_attr, lat_attr in targets:
            if getattr(obj, lng_attr) is not None and getattr(obj, lat_attr) is not None:
                skipped += 1
                continue

            if not (address or "").strip():
                not_found += 1
                print(f"[跳过] {obj.name}: 地址为空")
                continue

            try:
                point = _geocode_with_retry(provider, address)
            except AmapError as exc:
                failed += 1
                print(f"[失败] {obj.name}: {address} -> {exc}")
                continue

            if point is None:
                not_found += 1
                print(f"[未找到] {obj.name}: {address}")
                continue

            setattr(obj, lng_attr, point.lng)
            setattr(obj, lat_attr, point.lat)
            session.commit()  # 逐条提交，失败不牵连已成功的记录
            ok += 1
            print(f"[成功] {obj.name}: {address} -> {point.lng},{point.lat}")
            time.sleep(REQUEST_INTERVAL)

        print(
            f"\n完成：成功 {ok}，跳过 {skipped}，未找到 {not_found}，接口失败 {failed}"
        )
    finally:
        session.close()


if __name__ == "__main__":
    main()
