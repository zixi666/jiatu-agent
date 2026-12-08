"""短信通知服务：生成正文、调用渠道、记录投递与学员回执。"""

import secrets
import time
from datetime import datetime

from app.config import get_settings
from app.db.models import (
    Coach,
    CoachAccount,
    Lesson,
    LessonStatus,
    Notification,
    NotificationChannel,
    NotificationDeliveryStatus,
    NotificationReceiptStatus,
    Student,
)
from app.integrations.sms import SmsError, SmsProvider, get_sms_provider
from app.services.student_service import ServiceError


def _receipt_url(token: str) -> str:
    base = get_settings().app_base_url.rstrip("/")
    return f"{base}/receipt/{token}"


def receipt_url(token: str) -> str:
    """学员短信里那条回执链接的完整地址；对话里也要把同一条给教练。"""
    return _receipt_url(token)


def _build_content(coach: Coach, student: Student, lesson: Lesson, token: str) -> str:
    day = lesson.date.strftime("%m月%d日")
    start = lesson.start_time.strftime("%H:%M")
    end = lesson.end_time.strftime("%H:%M")
    return (
        f"【驾途智排】{coach.name}提醒：{student.name} 的陪练课 {day} {start}-{end}，"
        f"地点：{lesson.address}。确认或取消请打开：{_receipt_url(token)}"
    )


def _notify_coach_decline(session, lesson: Lesson, student: Student) -> bool:
    """学员拒课后给教练发一条提醒；失败不影响回执结果。"""
    account = (
        session.query(CoachAccount)
        .filter(CoachAccount.coach_id == lesson.coach_id)
        .first()
    )
    phone = account.phone if account else None
    if not phone:
        return False

    content = (
        f"【驾途智排】{student.name} 已通过短信回执取消 "
        f"{lesson.date.strftime('%m月%d日')} "
        f"{lesson.start_time:%H:%M}-{lesson.end_time:%H:%M} 的课。"
    )
    try:
        get_sms_provider().send(phone, content)
        return True
    except SmsError:
        return False


def _enum_value(value):
    """兼容 SQLAlchemy 枚举与字符串两种返回形态。"""
    return value.value if hasattr(value, "value") else value


def _serialize(session, notification: Notification) -> dict:
    lesson = session.get(Lesson, notification.lesson_id)
    student = session.get(Student, lesson.student_id) if lesson and lesson.student_id else None
    coach = session.get(Coach, lesson.coach_id) if lesson else None
    return {
        "id": notification.id,
        "lesson_id": notification.lesson_id,
        "channel": _enum_value(notification.channel),
        "content": notification.content,
        "sent_at": notification.sent_at.isoformat() if notification.sent_at else None,
        "delivery_status": _enum_value(notification.delivery_status),
        "receipt_status": _enum_value(notification.receipt_status),
        "retry_count": notification.retry_count,
        "error": notification.error,
        "token": notification.token,
        "receipt_path": f"/receipt/{notification.token}",
        "coach_name": coach.name if coach else None,
        "student_phone": student.phone if student else None,
        "lesson": {
            "date": lesson.date.isoformat() if lesson else None,
            "start": lesson.start_time.strftime("%H:%M") if lesson else None,
            "end": lesson.end_time.strftime("%H:%M") if lesson else None,
            "student_name": student.name if student else "个人事件",
            "address": lesson.address if lesson else None,
            "status": _enum_value(lesson.status) if lesson else None,
        },
    }


def _deliver(
    sms: SmsProvider,
    phone: str,
    content: str,
    notification: Notification,
    max_retries: int | None = None,
    delay: float | None = None,
    retry_offset: int = 0,
) -> bool:
    """调用渠道并按配置重试；成功返回 True，失败保留最后一次错误。"""
    settings = get_settings()
    retries = settings.sms_max_retries if max_retries is None else max_retries
    delay = settings.sms_retry_delay_seconds if delay is None else delay
    attempts = max(0, int(retries)) + 1

    last_error = None
    for attempt in range(attempts):
        notification.retry_count = retry_offset + attempt
        try:
            sms.send(phone, content)
            notification.delivery_status = NotificationDeliveryStatus.SENT
            notification.sent_at = datetime.now()
            notification.error = None
            return True
        except SmsError as exc:
            last_error = str(exc)
            notification.error = last_error
            if attempt < attempts - 1 and delay > 0:
                time.sleep(delay)

    notification.delivery_status = NotificationDeliveryStatus.FAILED
    notification.retry_count = retry_offset + attempts - 1
    notification.error = last_error
    return False


def _latest_notification(session, lesson_id: int) -> Notification | None:
    """同一课程最近一条通知，用于幂等发送与失败复用。"""
    return (
        session.query(Notification)
        .filter(Notification.lesson_id == lesson_id)
        .order_by(Notification.id.desc())
        .first()
    )


def _deliver_batch(
    sms: SmsProvider, deliveries: list[tuple[Notification, str]]
) -> None:
    """批量发送：先逐条试一次，再按轮次统一等待重试。

    这样 20 节课各失败一次时只会等待 retries 次，而不是 20 × retries 次。
    """
    if not deliveries:
        return

    settings = get_settings()
    rounds = max(0, int(settings.sms_max_retries)) + 1
    delay = float(settings.sms_retry_delay_seconds or 0)

    pending = []
    for notification, phone in deliveries:
        offset = int(notification.retry_count or 0)
        if (
            _enum_value(notification.delivery_status)
            == NotificationDeliveryStatus.FAILED.value
        ):
            offset += 1
        _deliver(
            sms,
            phone,
            notification.content,
            notification,
            max_retries=0,
            delay=0,
            retry_offset=offset,
        )
        if (
            _enum_value(notification.delivery_status)
            == NotificationDeliveryStatus.FAILED.value
        ):
            pending.append((notification, phone))

    for _ in range(1, rounds):
        if not pending:
            break
        if delay > 0:
            time.sleep(delay)
        next_pending = []
        for notification, phone in pending:
            _deliver(
                sms,
                phone,
                notification.content,
                notification,
                max_retries=0,
                delay=0,
                retry_offset=int(notification.retry_count or 0) + 1,
            )
            if (
                _enum_value(notification.delivery_status)
                == NotificationDeliveryStatus.FAILED.value
            ):
                next_pending.append((notification, phone))
        pending = next_pending


def send_notifications(
    session,
    coach_id: int,
    lesson_ids: list[int],
    provider: SmsProvider | None = None,
) -> list[dict]:
    """逐条发送通知：能发的先发，发不了的记录失败原因，不阻断整批。"""
    ids = list(dict.fromkeys(int(item) for item in lesson_ids))
    if not ids:
        raise ServiceError("EMPTY_LESSON_IDS", "至少选择一节课")

    coach = session.get(Coach, coach_id)
    if coach is None:
        raise ServiceError("COACH_NOT_FOUND", f"教练 {coach_id} 不存在")

    query = session.query(Lesson).filter(
        Lesson.id.in_(ids), Lesson.coach_id == coach_id
    )
    # MySQL 下锁住这些课程，避免两个实例同时发送同一节课产生重复记录
    bind = session.get_bind()
    if bind is not None and bind.dialect.name != "sqlite":
        query = query.with_for_update()
    lessons = query.order_by(Lesson.date, Lesson.start_time).all()

    found = {lesson.id for lesson in lessons}
    missing = [lesson_id for lesson_id in ids if lesson_id not in found]
    if missing:
        raise ServiceError("LESSON_NOT_FOUND", f"课程不存在或不属于当前教练：{missing}")

    sms = provider or get_sms_provider()
    results = []
    deliveries: list[tuple[Notification, str]] = []
    for lesson in lessons:
        student = session.get(Student, lesson.student_id) if lesson.student_id else None
        error = None
        if lesson.status in (LessonStatus.CANCELLED, LessonStatus.COMPLETED):
            error = f"课程状态为 {lesson.status.value}，不能发送通知"
        elif student is None:
            error = "课程没有关联学员"
        elif not student.phone:
            error = f"学员 {student.name} 没有手机号"

        existing = _latest_notification(session, lesson.id)

        if error is not None:
            # 同样的失败原因不重复堆记录
            if (
                existing is not None
                and _enum_value(existing.delivery_status)
                == NotificationDeliveryStatus.FAILED.value
                and existing.error == error
            ):
                results.append(existing)
                continue
            notification = Notification(
                lesson_id=lesson.id,
                channel=NotificationChannel.MOCK,
                content="",
                token=secrets.token_urlsafe(24),
                delivery_status=NotificationDeliveryStatus.FAILED,
                error=error,
            )
            session.add(notification)
            session.flush()
            results.append(notification)
            continue

        # 内容没变且已发送成功：直接返回旧记录，重复点击不重复发短信
        if existing is not None:
            probe = _build_content(coach, student, lesson, existing.token)
            status = _enum_value(existing.delivery_status)
            if existing.content == probe:
                if status == NotificationDeliveryStatus.SENT.value:
                    results.append(existing)
                    continue
                if status in (
                    NotificationDeliveryStatus.FAILED.value,
                    NotificationDeliveryStatus.PENDING.value,
                ):
                    deliveries.append((existing, student.phone))
                    results.append(existing)
                    continue

        token = secrets.token_urlsafe(24)
        content = _build_content(coach, student, lesson, token)
        notification = Notification(
            lesson_id=lesson.id,
            channel=NotificationChannel.MOCK,
            content=content,
            token=token,
        )
        session.add(notification)
        session.flush()
        deliveries.append((notification, student.phone))
        results.append(notification)

    _deliver_batch(sms, deliveries)
    session.commit()
    return [_serialize(session, notification) for notification in results]


def retry_notification(
    session,
    notification_id: int,
    coach_id: int | None = None,
    provider: SmsProvider | None = None,
) -> dict:
    """手动重试一条失败通知；已发送的直接返回当前状态。"""
    notification = session.get(Notification, notification_id)
    if notification is None:
        raise ServiceError("NOTIFICATION_NOT_FOUND", "通知不存在")

    lesson = session.get(Lesson, notification.lesson_id)
    if lesson is None:
        raise ServiceError("LESSON_NOT_FOUND", "关联课程不存在")
    if coach_id is not None and lesson.coach_id != coach_id:
        raise ServiceError("NOTIFICATION_NOT_FOUND", "通知不存在")

    if _enum_value(notification.delivery_status) == NotificationDeliveryStatus.SENT.value:
        return _serialize(session, notification)

    student = session.get(Student, lesson.student_id) if lesson.student_id else None
    if student is None or not student.phone:
        raise ServiceError("STUDENT_NO_PHONE", "学员没有手机号，无法重试")

    sms = provider or get_sms_provider()
    _deliver(
        sms,
        student.phone,
        notification.content,
        notification,
        retry_offset=int(notification.retry_count or 0) + 1,
    )
    session.commit()
    return _serialize(session, notification)


def notify_lesson_change(
    session,
    coach_id: int,
    lesson_id: int,
    kind: str = "updated",
    reason: str | None = None,
    provider: SmsProvider | None = None,
) -> dict:
    """课程改期/取消后自动通知学员；kind 支持 updated / cancelled。"""
    if kind not in ("updated", "cancelled"):
        raise ServiceError("INVALID_NOTIFY_KIND", "通知类型只能是 updated 或 cancelled")

    coach = session.get(Coach, coach_id)
    if coach is None:
        raise ServiceError("COACH_NOT_FOUND", f"教练 {coach_id} 不存在")

    lesson = session.get(Lesson, lesson_id)
    if lesson is None or lesson.coach_id != coach_id:
        raise ServiceError("LESSON_NOT_FOUND", f"课程 {lesson_id} 不存在")
    student = session.get(Student, lesson.student_id) if lesson.student_id else None
    if student is None:
        raise ServiceError("STUDENT_NOT_FOUND", "课程没有关联学员")
    if not student.phone:
        raise ServiceError("STUDENT_NO_PHONE", f"学员 {student.name} 没有手机号")

    sms = provider or get_sms_provider()
    token = secrets.token_urlsafe(24)
    if kind == "cancelled":
        content = (
            f"【驾途智排】{coach.name}提醒：{student.name} 原定 "
            f"{lesson.date.strftime('%m月%d日')} "
            f"{lesson.start_time:%H:%M}-{lesson.end_time:%H:%M} 的陪练课已取消。"
        )
        if reason:
            content += f"原因：{reason}。"
    else:
        content = _build_content(coach, student, lesson, token)

    notification = Notification(
        lesson_id=lesson.id,
        channel=NotificationChannel.MOCK,
        content=content,
        token=token,
    )
    session.add(notification)
    session.flush()
    _deliver(sms, student.phone, content, notification)
    session.commit()
    return _serialize(session, notification)


def get_notification(session, token: str) -> dict:
    notification = (
        session.query(Notification).filter(Notification.token == token).first()
    )
    if notification is None:
        raise ServiceError("NOTIFICATION_NOT_FOUND", "通知不存在或链接已失效")
    return _serialize(session, notification)


def record_receipt(session, token: str, action: str) -> dict:
    """学员回执：确认 → 课程 confirmed；取消 → 课程 cancelled。"""
    if action not in ("confirm", "decline"):
        raise ServiceError("INVALID_RECEIPT", "回执动作只能是 confirm 或 decline")

    notification = (
        session.query(Notification).filter(Notification.token == token).first()
    )
    if notification is None:
        raise ServiceError("NOTIFICATION_NOT_FOUND", "通知不存在或链接已失效")
    if _enum_value(notification.delivery_status) != NotificationDeliveryStatus.SENT.value:
        raise ServiceError("NOTIFICATION_NOT_SENT", "通知尚未发送成功，不能回执")

    target = (
        NotificationReceiptStatus.CONFIRMED
        if action == "confirm"
        else NotificationReceiptStatus.DECLINED
    )
    current_receipt = _enum_value(notification.receipt_status)
    if current_receipt != NotificationReceiptStatus.NONE.value:
        if current_receipt == target.value:
            return _serialize(session, notification)
        raise ServiceError("RECEIPT_ALREADY_RECORDED", "这份通知已经回执过了")

    lesson = session.get(Lesson, notification.lesson_id)
    if lesson is None:
        raise ServiceError("LESSON_NOT_FOUND", "关联课程不存在")
    if _enum_value(lesson.status) == LessonStatus.COMPLETED.value:
        raise ServiceError("LESSON_COMPLETED", "课程已完成，不能再回执")
    student = session.get(Student, lesson.student_id) if lesson.student_id else None

    if action == "confirm":
        if _enum_value(lesson.status) == LessonStatus.CANCELLED.value:
            raise ServiceError("LESSON_CANCELLED", "课程已取消，不能再确认")
        lesson.status = LessonStatus.CONFIRMED
        notification.receipt_status = NotificationReceiptStatus.CONFIRMED
    else:
        lesson.status = LessonStatus.CANCELLED
        notification.receipt_status = NotificationReceiptStatus.DECLINED
        decline_note = "学员通过短信回执取消"
        lesson.note = (
            f"{lesson.note}\n{decline_note}".strip() if lesson.note else decline_note
        )

    session.commit()
    if action == "decline" and student is not None:
        _notify_coach_decline(session, lesson, student)
    return _serialize(session, notification)
