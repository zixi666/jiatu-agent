"""排课冲突校验：时长、状态、课时、时间窗、每日上限、时间重叠、通勤。

通勤校验依赖地图服务，校验前后两段是否留够驾车时间。
"""

import math
from datetime import date, time

from app.db.models import (
    Coach,
    Lesson,
    LessonStatus,
    LessonType,
    Student,
    StudentStatus,
)
from app.integrations.map.base import GeoPoint, MapProvider
from app.services.student_service import ServiceError, remaining_minutes

# 只允许这三个时长档位
VALID_DURATIONS = {60, 90, 120}
DAY_MINUTES = 24 * 60


def _to_minutes(value: time) -> int:
    """时间转成从 0 点起的分钟数，便于做加减和比较。"""
    return value.hour * 60 + value.minute


def _overlaps(a_start: int, a_end: int, b_start: int, b_end: int) -> bool:
    """半开区间 [start, end) 重叠：首尾相接不算冲突。"""
    return a_start < b_end and b_start < a_end


def _lesson_point(session, lesson: Lesson) -> GeoPoint | None:
    """课程地点：优先用课程自身坐标，缺失时回退到学员地址坐标。"""
    if lesson.lng is not None and lesson.lat is not None:
        return GeoPoint(float(lesson.lng), float(lesson.lat))
    if lesson.student_id is not None:
        student = session.get(Student, lesson.student_id)
        if student is not None and student.lng is not None and student.lat is not None:
            return GeoPoint(float(student.lng), float(student.lat))
    return None


def _default_provider() -> MapProvider:
    """延迟导入，避免业务模块启动时就依赖地图配置。"""
    from app.integrations.map import get_map_provider

    return get_map_provider()


def _check_commute(
    session,
    coach: Coach,
    target: GeoPoint,
    start: int,
    end: int,
    lessons: list[Lesson],
    provider: MapProvider,
) -> tuple[str, str] | None:
    """通勤校验：前后两段都要留够驾车时间，返回 (code, message) 或 None。"""
    depart = GeoPoint(float(coach.depart_lng), float(coach.depart_lat))

    # 找出本节之前结束的最后一节、之后开始的最早一节（不含本节）
    prev_lesson = next_lesson = None
    for item in lessons:
        item_start = _to_minutes(item.start_time)
        item_end = _to_minutes(item.end_time)
        if item_end <= start and (
            prev_lesson is None or item_end > _to_minutes(prev_lesson.end_time)
        ):
            prev_lesson = item
        if item_start >= end and (
            next_lesson is None or item_start < _to_minutes(next_lesson.start_time)
        ):
            next_lesson = item

    # 前一段：上一节地点（或出发地）到本节地点
    if prev_lesson is not None:
        from_point = _lesson_point(session, prev_lesson)
        gap = start - _to_minutes(prev_lesson.end_time)
        label = "上一节到本节"
    else:
        from_point = depart
        gap = start - _to_minutes(coach.work_start)
        label = "出发地到本节"

    if from_point is not None:
        need = math.ceil(provider.driving(from_point, target).duration_seconds / 60)
        if need > gap:
            suggest = start + (need - gap)
            return (
                "COMMUTE_CONFLICT",
                f"{label}需要 {need} 分钟通勤，但只有 {gap} 分钟，"
                f"建议推迟到 {suggest // 60:02d}:{suggest % 60:02d} 之后",
            )

    # 后一段：本节地点到下一节（或返回出发地）
    if next_lesson is not None:
        to_point = _lesson_point(session, next_lesson)
        gap = _to_minutes(next_lesson.start_time) - end
        label = "本节到下一节"
    else:
        to_point = depart
        gap = _to_minutes(coach.work_end) - end
        label = "本节返回出发地"

    if to_point is not None:
        need = math.ceil(provider.driving(target, to_point).duration_seconds / 60)
        if need > gap:
            suggest = end - (need - gap)
            return (
                "COMMUTE_CONFLICT",
                f"{label}需要 {need} 分钟通勤，但只有 {gap} 分钟，"
                f"建议 {suggest // 60:02d}:{suggest % 60:02d} 前结束",
            )

    return None


def check_lesson_conflict(
    session,
    coach_id: int,
    student_id: int,
    day: date,
    start_time: time,
    duration_minutes: int,
    exclude_lesson_id: int | None = None,
    map_provider: MapProvider | None = None,
    point: GeoPoint | None = None,
) -> None:
    """校验一节课能否安排；不通过时抛 ServiceError，通过则静默返回。

    exclude_lesson_id 用于改课时排除课程自身。
    map_provider 仅测试时注入假地图；不传则使用带缓存的真实高德。
    point 用于指定本节课地点；不传则回退到学员地址坐标。
    """
    # 1. 时长必须是 60 / 90 / 120
    if duration_minutes not in VALID_DURATIONS:
        raise ServiceError("INVALID_DURATION", "课程时长只能是 60、90 或 120 分钟")

    # 2. 不能排到过去
    if day < date.today():
        raise ServiceError("DATE_IN_PAST", "不能给过去的日期排课")

    start = _to_minutes(start_time)
    end = start + duration_minutes
    # 3. 不能跨天
    if end > DAY_MINUTES:
        raise ServiceError("CROSS_DAY", "课程结束时间超过 24 点，课程不能跨天")

    # 4. 教练与学员必须存在且归属一致
    coach = session.get(Coach, coach_id)
    if coach is None:
        raise ServiceError("COACH_NOT_FOUND", f"教练 {coach_id} 不存在")

    student = session.get(Student, student_id)
    if student is None or student.coach_id != coach_id:
        raise ServiceError("STUDENT_NOT_FOUND", f"学员 {student_id} 不存在")

    # 5. 只有 active 学员能排课
    if student.status != StudentStatus.ACTIVE:
        raise ServiceError(
            "STUDENT_NOT_ACTIVE",
            f"学员当前状态为 {student.status.value}，只有 active 可以排课",
        )

    # 6. 课时必须够一整节
    remaining = remaining_minutes(student)
    if remaining < duration_minutes:
        raise ServiceError(
            "INSUFFICIENT_MINUTES",
            f"学员剩余 {remaining} 分钟，不足一节 {duration_minutes} 分钟",
        )

    # 7. 必须落在教练可授课时间窗内
    work_start = _to_minutes(coach.work_start)
    work_end = _to_minutes(coach.work_end)
    if start < work_start or end > work_end:
        raise ServiceError(
            "OUT_OF_WORK_HOURS",
            f"可授课时间为 {coach.work_start.strftime('%H:%M')}-"
            f"{coach.work_end.strftime('%H:%M')}",
        )

    # 当天已有安排（取消的不算）
    query = session.query(Lesson).filter(
        Lesson.coach_id == coach_id,
        Lesson.date == day,
        Lesson.status != LessonStatus.CANCELLED,
    )
    if exclude_lesson_id is not None:
        query = query.filter(Lesson.id != exclude_lesson_id)
    same_day = query.all()

    # 8. 每日授课时长上限（只统计教学课，个人事件不占授课额度）
    used = sum(l.duration_minutes for l in same_day if l.type == LessonType.LESSON)
    if used + duration_minutes > coach.max_daily_minutes:
        raise ServiceError(
            "DAILY_LIMIT_EXCEEDED",
            f"当天已排 {used} 分钟，上限 {coach.max_daily_minutes} 分钟，"
            f"再加 {duration_minutes} 分钟会超出",
        )

    # 9. 学员同一时间不能有两节课（先查学员，提示更准确）
    for lesson in same_day:
        if lesson.student_id == student_id and _overlaps(
            start, end, _to_minutes(lesson.start_time), _to_minutes(lesson.end_time)
        ):
            raise ServiceError(
                "STUDENT_CONFLICT",
                f"该学员 {lesson.start_time.strftime('%H:%M')}-"
                f"{lesson.end_time.strftime('%H:%M')} 已有课程",
            )

    # 10. 教练时间不能重叠（教学课和个人事件都占时间）
    for lesson in same_day:
        if _overlaps(
            start, end, _to_minutes(lesson.start_time), _to_minutes(lesson.end_time)
        ):
            raise ServiceError(
                "LESSON_CONFLICT",
                f"与 {lesson.start_time.strftime('%H:%M')}-"
                f"{lesson.end_time.strftime('%H:%M')} 的安排重叠",
            )

    # 11. 通勤：与前后两节课之间要留够驾车时间
    if point is None:
        if student.lng is None or student.lat is None:
            raise ServiceError("STUDENT_NO_COORDINATES", "学员地址缺少坐标，无法校验通勤")
        point = GeoPoint(float(student.lng), float(student.lat))
    if coach.depart_lng is None or coach.depart_lat is None:
        raise ServiceError("COACH_NO_COORDINATES", "教练出发点缺少坐标，无法校验通勤")

    provider = map_provider or _default_provider()
    commute_error = _check_commute(
        session, coach, point, start, end, same_day, provider
    )
    if commute_error is not None:
        raise ServiceError(*commute_error)
