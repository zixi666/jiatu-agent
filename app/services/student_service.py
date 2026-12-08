"""学员服务：建档、查询、编辑、状态流转、软删除（Day 2 范围）。"""

import re
from datetime import date

from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError

from app.db.models import Lesson, LessonStatus, Student, StudentStatus
from app.services.time_preference import parse_time_preference

# 大陆手机号：1 开头，第二位 3-9，共 11 位
PHONE_PATTERN = re.compile(r"^1[3-9]\d{9}$")

# 状态流转白名单：活跃/暂停/已毕业之间可切换；已删除是终态
ALLOWED_STATUS_FLOW = {
    StudentStatus.ACTIVE: {StudentStatus.PAUSED, StudentStatus.GRADUATED, StudentStatus.DELETED},
    StudentStatus.PAUSED: {StudentStatus.ACTIVE, StudentStatus.GRADUATED, StudentStatus.DELETED},
    StudentStatus.GRADUATED: {StudentStatus.ACTIVE, StudentStatus.PAUSED, StudentStatus.DELETED},
    StudentStatus.DELETED: set(),
}


class ServiceError(Exception):
    """业务校验失败。code 供接口层映射 HTTP 状态码，message 直接给教练看。"""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def remaining_minutes(student: Student) -> int:
    """剩余课时 = 购买课时 − 已累计课时。"""
    return student.purchased_minutes - student.accumulated_minutes


def _clean_phone(phone: str | None) -> str:
    """去空格与横线后校验格式，返回规范化号码。"""
    phone = (phone or "").strip().replace(" ", "").replace("-", "")
    if not PHONE_PATTERN.match(phone):
        raise ServiceError("INVALID_PHONE", "手机号格式不正确，应为 11 位大陆号码")
    return phone


def _ensure_phone_available(
    session, coach_id: int, phone: str, exclude_id: int | None = None
) -> None:
    """同一教练名下手机号唯一；exclude_id 用于编辑时排除自己。"""
    query = session.query(Student).filter(
        Student.coach_id == coach_id, Student.phone == phone
    )
    if exclude_id is not None:
        query = query.filter(Student.id != exclude_id)
    existing = query.first()
    if existing:
        raise ServiceError(
            "PHONE_EXISTS",
            f"该手机号已存在学员：{existing.name}（剩余 {remaining_minutes(existing)} 分钟）",
        )


def _get_student(session, student_id: int) -> Student:
    student = session.get(Student, student_id)
    if student is None:
        raise ServiceError("STUDENT_NOT_FOUND", f"学员 {student_id} 不存在")
    return student


def create_student(
    session,
    coach_id: int,
    name: str,
    phone: str,
    address: str,
    purchased_minutes: int,
    time_preference: str | None = None,
) -> Student:
    """建档。必填：姓名、手机号、地址、购买课时。"""
    name = (name or "").strip()
    address = (address or "").strip()
    if not name:
        raise ServiceError("INVALID_NAME", "姓名不能为空")
    if not address:
        raise ServiceError("INVALID_ADDRESS", "地址不能为空")
    if not isinstance(purchased_minutes, int) or purchased_minutes <= 0:
        raise ServiceError("INVALID_MINUTES", "购买课时必须是大于 0 的整数（分钟）")

    phone = _clean_phone(phone)
    _ensure_phone_available(session, coach_id, phone)

    preference = (time_preference or "").strip() or None
    student = Student(
        coach_id=coach_id,
        name=name,
        phone=phone,
        address=address,
        purchased_minutes=purchased_minutes,
        time_preference=preference,
        time_rules=parse_time_preference(preference),
    )
    session.add(student)
    try:
        session.commit()
    except IntegrityError:
        # 并发重复提交时由唯一索引兜底
        session.rollback()
        raise ServiceError("PHONE_EXISTS", "该手机号已存在学员，请勿重复提交")
    return student


def get_student(session, student_id: int) -> Student:
    return _get_student(session, student_id)


def search_students(
    session,
    coach_id: int,
    keyword: str | None = None,
    status: StudentStatus | None = None,
) -> list[Student]:
    """按姓名或手机号模糊查；默认不返回已删除学员。"""
    query = session.query(Student).filter(
        Student.coach_id == coach_id,
        Student.status != StudentStatus.DELETED,
    )
    if keyword:
        like = f"%{keyword.strip()}%"
        query = query.filter(
            or_(Student.name.like(like), Student.phone.like(like))
        )
    if status is not None:
        query = query.filter(Student.status == status)
    return query.order_by(Student.id).all()


def update_student(session, student_id: int, **fields) -> Student:
    """只允许改基础资料；课时通过 add_purchased_minutes 增加。"""
    student = _get_student(session, student_id)
    if student.status == StudentStatus.DELETED:
        raise ServiceError("STUDENT_DELETED", "学员已删除，无法修改")

    allowed = {"name", "phone", "address", "time_preference", "lng", "lat"}
    unknown = set(fields) - allowed
    if unknown:
        raise ServiceError(
            "UNSUPPORTED_FIELD", f"不支持修改字段：{', '.join(sorted(unknown))}"
        )

    if "name" in fields:
        name = (fields["name"] or "").strip()
        if not name:
            raise ServiceError("INVALID_NAME", "姓名不能为空")
        student.name = name

    if "phone" in fields:
        phone = _clean_phone(fields["phone"])
        _ensure_phone_available(
            session, student.coach_id, phone, exclude_id=student.id
        )
        student.phone = phone

    if "address" in fields:
        address = (fields["address"] or "").strip()
        if not address:
            raise ServiceError("INVALID_ADDRESS", "地址不能为空")
        student.address = address
        # 地址变了旧坐标作废，Day 3 重新地理编码
        student.lng = None
        student.lat = None

    if "time_preference" in fields:
        preference = (fields["time_preference"] or "").strip() or None
        student.time_preference = preference
        student.time_rules = parse_time_preference(preference)

    if "lng" in fields:
        student.lng = fields["lng"]
    if "lat" in fields:
        student.lat = fields["lat"]

    session.commit()
    return student


def add_purchased_minutes(session, student_id: int, minutes: int) -> Student:
    """续费：累加购买课时。"""
    if not isinstance(minutes, int) or minutes <= 0:
        raise ServiceError("INVALID_MINUTES", "续费课时必须是大于 0 的整数（分钟）")
    student = _get_student(session, student_id)
    if student.status == StudentStatus.DELETED:
        raise ServiceError("STUDENT_DELETED", "学员已删除，无法续费")
    student.purchased_minutes += minutes
    session.commit()
    return student


def change_status(session, student_id: int, target: StudentStatus) -> Student:
    """按白名单流转状态；活跃/暂停/已毕业可互相切换，已删除不可恢复。"""
    student = _get_student(session, student_id)
    if target not in ALLOWED_STATUS_FLOW[student.status]:
        raise ServiceError(
            "INVALID_STATUS_FLOW",
            f"不允许从 {student.status.value} 变更为 {target.value}",
        )
    student.status = target
    session.commit()
    return student


def soft_delete_student(
    session, student_id: int, cancel_future_lessons: bool = False
) -> Student:
    """软删除：必须显式确认是否取消未来课程，避免课程静默消失。"""
    student = _get_student(session, student_id)
    if student.status == StudentStatus.DELETED:
        raise ServiceError("STUDENT_DELETED", "学员已是删除状态")

    future = (
        session.query(Lesson)
        .filter(
            Lesson.student_id == student.id,
            Lesson.date >= date.today(),
            Lesson.status.in_([LessonStatus.PENDING, LessonStatus.CONFIRMED]),
        )
        .order_by(Lesson.date, Lesson.start_time)
        .all()
    )
    if future and not cancel_future_lessons:
        raise ServiceError(
            "FUTURE_LESSONS_EXIST",
            f"该学员还有 {len(future)} 节未来课程，删除会一并取消；"
            "确认后请带 cancel_future_lessons=true 再删除",
        )

    student.status = StudentStatus.DELETED
    if student.phone:
        student.phone = f"{student.phone}#d{student.id}"

    for lesson in future:
        lesson.status = LessonStatus.CANCELLED
        note = "学员已删除，未来课程自动取消"
        lesson.note = f"{lesson.note}\n{note}".strip() if lesson.note else note

    session.commit()
    return student
