"""课程服务：新增、查询、编辑、取消、完成与撤销完成（Day 2）。"""

from datetime import date, time

from app.db.models import (
    Lesson,
    LessonSource,
    LessonStatus,
    LessonType,
    Notification,
    Student,
)
from app.integrations.map.base import GeoPoint
from app.services.conflict_service import check_lesson_conflict
from app.services.student_service import ServiceError, remaining_minutes


def _end_time(start: time, minutes: int) -> time:
    """由开始时间和时长算结束时间。"""
    total = start.hour * 60 + start.minute + minutes
    return time(total // 60, total % 60)


def _get_lesson(session, lesson_id: int) -> Lesson:
    lesson = session.get(Lesson, lesson_id)
    if lesson is None:
        raise ServiceError("LESSON_NOT_FOUND", f"课程 {lesson_id} 不存在")
    return lesson


def _clean_course_type(value: str | None) -> str | None:
    text = (value or "").strip()
    if len(text) > 20:
        raise ServiceError("INVALID_COURSE_TYPE", "课型最多 20 个字符")
    return text or None


def create_lesson(
    session,
    coach_id: int,
    student_id: int,
    day: date,
    start_time: time,
    duration_minutes: int,
    address: str | None = None,
    course_type: str | None = None,
) -> Lesson:
    """新增课程：先过冲突校验，再落库。"""
    check_lesson_conflict(session, coach_id, student_id, day, start_time, duration_minutes)

    student = session.get(Student, student_id)
    lesson = Lesson(
        coach_id=coach_id,
        student_id=student_id,
        date=day,
        start_time=start_time,
        end_time=_end_time(start_time, duration_minutes),
        duration_minutes=duration_minutes,
        address=address or student.address,
        lng=student.lng,
        lat=student.lat,
        course_type=_clean_course_type(course_type),
        status=LessonStatus.PENDING,
        source=LessonSource.MANUAL,
    )
    session.add(lesson)
    session.commit()
    return lesson


def get_lesson(session, lesson_id: int) -> Lesson:
    return _get_lesson(session, lesson_id)


def list_lessons(
    session,
    coach_id: int,
    date_from: date,
    date_to: date,
    student_id: int | None = None,
    include_cancelled: bool = False,
    status: LessonStatus | None = None,
) -> list[Lesson]:
    """按日期范围查课表；默认不返回已取消的课，指定 status 时精确过滤。"""
    query = session.query(Lesson).filter(
        Lesson.coach_id == coach_id,
        Lesson.date >= date_from,
        Lesson.date <= date_to,
    )
    if status is not None:
        query = query.filter(Lesson.status == status)
    elif not include_cancelled:
        query = query.filter(Lesson.status != LessonStatus.CANCELLED)
    if student_id is not None:
        query = query.filter(Lesson.student_id == student_id)
    return query.order_by(Lesson.date, Lesson.start_time).all()


def update_lesson(
    session,
    lesson_id: int,
    map_provider=None,
    **fields,
) -> Lesson:
    """改时间/地点/备注：时间或地址变化才重新校验并退回 pending。"""
    lesson = _get_lesson(session, lesson_id)
    if lesson.status not in (LessonStatus.PENDING, LessonStatus.CONFIRMED):
        raise ServiceError(
            "LESSON_NOT_EDITABLE",
            f"课程当前状态为 {lesson.status.value}，不能修改",
        )
    if lesson.student_id is None:
        raise ServiceError("LESSON_NOT_EDITABLE", "个人事件不走课程修改")

    allowed = {"date", "start_time", "duration_minutes", "address", "note", "course_type"}
    unknown = set(fields) - allowed
    if unknown:
        raise ServiceError(
            "UNSUPPORTED_FIELD", f"不支持修改字段：{', '.join(sorted(unknown))}"
        )

    new_date = fields.get("date", lesson.date)
    new_start = fields.get("start_time", lesson.start_time)
    new_duration = fields.get("duration_minutes", lesson.duration_minutes)
    time_changed = (
        new_date != lesson.date
        or new_start != lesson.start_time
        or new_duration != lesson.duration_minutes
    )

    new_address = None
    new_point = None
    address_changed = False
    if "address" in fields:
        new_address = (fields["address"] or "").strip()
        if not new_address:
            raise ServiceError("INVALID_ADDRESS", "地址不能为空")
        address_changed = new_address != (lesson.address or "")
        if address_changed:
            try:
                from app.integrations.map import get_map_provider

                new_point = (map_provider or get_map_provider()).geocode(new_address)
            except Exception:
                new_point = None
            if new_point is None:
                raise ServiceError(
                    "ADDRESS_NOT_RESOLVED", "课程地址解析失败，请填写更完整的地址"
                )

    if time_changed or address_changed:
        target_point = new_point
        if target_point is None and lesson.lng is not None and lesson.lat is not None:
            target_point = GeoPoint(float(lesson.lng), float(lesson.lat))
        check_lesson_conflict(
            session,
            lesson.coach_id,
            lesson.student_id,
            new_date,
            new_start,
            new_duration,
            exclude_lesson_id=lesson.id,
            map_provider=map_provider,
            point=target_point,
        )

    lesson.date = new_date
    lesson.start_time = new_start
    lesson.duration_minutes = new_duration
    lesson.end_time = _end_time(new_start, new_duration)
    if time_changed or address_changed:
        lesson.status = LessonStatus.PENDING  # 时间或地点变了，需要重新确认

    if address_changed:
        lesson.address = new_address
        lesson.lng = new_point.lng if new_point is not None else None
        lesson.lat = new_point.lat if new_point is not None else None
    if "note" in fields:
        lesson.note = (fields["note"] or "").strip() or None
    if "course_type" in fields:
        lesson.course_type = _clean_course_type(fields["course_type"])

    session.commit()
    return lesson


def delete_lesson(session, lesson_id: int) -> Lesson:
    """物理删除课程/行程；已完成或已有通知记录时拒绝，避免丢失课时与回执留痕。"""
    lesson = _get_lesson(session, lesson_id)
    if lesson.status == LessonStatus.COMPLETED:
        raise ServiceError("LESSON_COMPLETED", "已完成的课请先撤销完成，再删除")
    if lesson.status == LessonStatus.CONFIRMED:
        raise ServiceError(
            "LESSON_CONFIRMED", "已确认课程请改用取消，取消会通知学员"
        )

    has_notification = (
        session.query(Notification.id)
        .filter(Notification.lesson_id == lesson.id)
        .first()
    )
    if has_notification is not None:
        raise ServiceError(
            "LESSON_HAS_NOTIFICATION",
            "该课程已有通知记录，请改用取消课程，保留发送与回执留痕",
        )

    session.delete(lesson)
    session.commit()
    return lesson


def cancel_lesson(session, lesson_id: int, reason: str | None = None) -> Lesson:
    """取消未完成的课；已完成的课请用 undo_complete 扣回课时。"""
    lesson = _get_lesson(session, lesson_id)
    if lesson.status == LessonStatus.COMPLETED:
        raise ServiceError("LESSON_COMPLETED", "已完成课程请用撤销完成，取消不会自动扣回课时")
    if lesson.status == LessonStatus.CANCELLED:
        raise ServiceError("LESSON_CANCELLED", "课程已经取消")

    lesson.status = LessonStatus.CANCELLED
    if reason:
        lesson.note = f"{lesson.note or ''}\n取消原因：{reason}".strip()
    session.commit()
    return lesson


def complete_lesson(session, lesson_id: int) -> Lesson:
    """完成课程：累加学员课时。重复调用不会重复累加。"""
    lesson = _get_lesson(session, lesson_id)
    if lesson.status == LessonStatus.COMPLETED:
        return lesson
    if lesson.status not in (LessonStatus.PENDING, LessonStatus.CONFIRMED):
        raise ServiceError(
            "LESSON_NOT_COMPLETABLE",
            f"课程当前状态为 {lesson.status.value}，不能完成",
        )
    if lesson.student_id is None:
        raise ServiceError("LESSON_NOT_COMPLETABLE", "个人事件不结算课时")
    if lesson.date > date.today():
        raise ServiceError("LESSON_IN_FUTURE", "未来的课不能提前完成")

    student = session.get(Student, lesson.student_id)
    if student is None:
        raise ServiceError("STUDENT_NOT_FOUND", "课程关联学员不存在")
    remaining = remaining_minutes(student)
    if remaining < lesson.duration_minutes:
        raise ServiceError(
            "INSUFFICIENT_MINUTES",
            f"学员剩余 {remaining} 分钟，不足以完成这节 "
            f"{lesson.duration_minutes} 分钟的课",
        )

    student.accumulated_minutes += lesson.duration_minutes
    lesson.status = LessonStatus.COMPLETED
    session.commit()
    return lesson


def undo_complete(session, lesson_id: int) -> Lesson:
    """撤销完成：扣回已累计课时，恢复到确认前应有的状态。"""
    lesson = _get_lesson(session, lesson_id)
    if lesson.status != LessonStatus.COMPLETED:
        raise ServiceError("LESSON_NOT_COMPLETED", "只有已完成课程才能撤销完成")
    if lesson.student_id is None:
        raise ServiceError("LESSON_NOT_COMPLETED", "个人事件没有课时可回退")

    student = session.get(Student, lesson.student_id)
    if student is None:
        raise ServiceError("STUDENT_NOT_FOUND", "课程关联学员不存在")
    student.accumulated_minutes = max(
        0, student.accumulated_minutes - lesson.duration_minutes
    )

    # 学员已经确认过就回到 confirmed，否则回到 pending 等回执
    latest = (
        session.query(Notification)
        .filter(Notification.lesson_id == lesson.id)
        .order_by(Notification.id.desc())
        .first()
    )
    receipt = (
        getattr(latest.receipt_status, "value", latest.receipt_status)
        if latest is not None
        else None
    )
    lesson.status = (
        LessonStatus.CONFIRMED
        if receipt == "confirmed"
        else LessonStatus.PENDING
    )
    session.commit()
    return lesson
    session.commit()
    return lesson


# ---------- 个人行程（event） ----------
EVENT_DURATION_STEP = 30


def event_title(lesson: Lesson) -> str:
    """个人行程标题存在 note 里；取消原因另起一行，只取第一行展示。"""
    first_line = (lesson.note or "").splitlines()[0].strip() if lesson.note else ""
    return first_line or "个人行程"


def _event_label(session, lesson: Lesson) -> str:
    if lesson.type == LessonType.EVENT:
        return f"个人行程「{event_title(lesson)}」"
    student = session.get(Student, lesson.student_id) if lesson.student_id else None
    return f"{student.name} 的课" if student else "已有安排"


def _validate_event(day: date, start_time: time, duration_minutes: int) -> None:
    """个人行程按 30 分钟粒度，不能排到过去，不能跨天。"""
    if day < date.today():
        raise ServiceError("DATE_IN_PAST", "不能添加过去的个人行程")
    if start_time.minute not in (0, 30):
        raise ServiceError("INVALID_EVENT_TIME", "开始时间需要是整点或半点")
    if duration_minutes <= 0 or duration_minutes % EVENT_DURATION_STEP != 0:
        raise ServiceError(
            "INVALID_EVENT_DURATION", "个人行程时长必须是 30 分钟的整数倍"
        )
    end = start_time.hour * 60 + start_time.minute + duration_minutes
    if end > 24 * 60:
        raise ServiceError("CROSS_DAY", "个人行程不能跨天")


def check_event_conflict(
    session,
    coach_id: int,
    day: date,
    start_time: time,
    duration_minutes: int,
    exclude_lesson_id: int | None = None,
) -> None:
    """个人行程不能和已有课程或行程重叠。"""
    _validate_event(day, start_time, duration_minutes)
    start = start_time.hour * 60 + start_time.minute
    end = start + duration_minutes

    query = session.query(Lesson).filter(
        Lesson.coach_id == coach_id,
        Lesson.date == day,
        Lesson.status != LessonStatus.CANCELLED,
    )
    if exclude_lesson_id is not None:
        query = query.filter(Lesson.id != exclude_lesson_id)

    for item in query.all():
        item_start = item.start_time.hour * 60 + item.start_time.minute
        item_end = item_start + item.duration_minutes
        if start < item_end and item_start < end:
            raise ServiceError(
                "EVENT_CONFLICT",
                f"与 {_event_label(session, item)}"
                f"（{item.start_time:%H:%M}-{item.end_time:%H:%M}）重叠",
            )


def create_event(
    session,
    coach_id: int,
    day: date,
    start_time: time,
    duration_minutes: int,
    title: str,
) -> Lesson:
    """新增个人行程：不关联学员、不发通知，但占用教练时间。"""
    clean_title = (title or "").strip()
    if not clean_title:
        raise ServiceError("INVALID_EVENT_TITLE", "请说明是什么个人行程")

    check_event_conflict(session, coach_id, day, start_time, duration_minutes)
    lesson = Lesson(
        coach_id=coach_id,
        student_id=None,
        type=LessonType.EVENT,
        date=day,
        start_time=start_time,
        end_time=_end_time(start_time, duration_minutes),
        duration_minutes=duration_minutes,
        address="",
        status=LessonStatus.CONFIRMED,
        source=LessonSource.MANUAL,
        note=clean_title[:100],
    )
    session.add(lesson)
    session.commit()
    return lesson


def update_event(session, lesson_id: int, **fields) -> Lesson:
    """修改个人行程：日期、开始时间、时长或标题，仍按 30 分钟粒度。"""
    lesson = _get_lesson(session, lesson_id)
    if lesson.type != LessonType.EVENT:
        raise ServiceError("NOT_EVENT", "该记录不是个人行程")

    allowed = {"date", "start_time", "duration_minutes", "title"}
    unknown = set(fields) - allowed
    if unknown:
        raise ServiceError(
            "UNSUPPORTED_FIELD", f"不支持修改字段：{', '.join(sorted(unknown))}"
        )

    new_date = fields.get("date", lesson.date)
    new_start = fields.get("start_time", lesson.start_time)
    new_duration = fields.get("duration_minutes", lesson.duration_minutes)
    new_title = fields.get("title", event_title(lesson))

    check_event_conflict(
        session,
        lesson.coach_id,
        new_date,
        new_start,
        new_duration,
        exclude_lesson_id=lesson.id,
    )

    lesson.date = new_date
    lesson.start_time = new_start
    lesson.duration_minutes = new_duration
    lesson.end_time = _end_time(new_start, new_duration)
    lesson.note = (new_title or "").strip()[:100] or "个人行程"
    session.commit()
    return lesson
