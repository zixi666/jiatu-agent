"""教练资料与账号设置：读取档案、更新资料、修改密码。"""

from datetime import time

from app.db.models import Coach, CoachAccount
from app.services.student_service import PHONE_PATTERN, ServiceError


def _get_coach(session, coach_id: int) -> Coach:
    coach = session.get(Coach, coach_id)
    if coach is None:
        raise ServiceError("COACH_NOT_FOUND", "教练档案不存在")
    return coach


def _get_account(session, coach_id: int) -> CoachAccount:
    account = (
        session.query(CoachAccount)
        .filter(CoachAccount.coach_id == coach_id)
        .first()
    )
    if account is None:
        raise ServiceError("ACCOUNT_NOT_FOUND", "教练账号不存在")
    return account


def _parse_time(value: str, label: str) -> time:
    text = (value or "").strip()
    try:
        hour, minute = text.split(":")
        return time(int(hour), int(minute))
    except (ValueError, AttributeError) as exc:
        raise ServiceError("INVALID_TIME", f"{label}格式应为 HH:MM") from exc


def get_profile(session, coach_id: int) -> dict:
    coach = _get_coach(session, coach_id)
    account = _get_account(session, coach_id)
    return {
        "coach_id": coach.id,
        "name": coach.name,
        "phone": account.phone or "",
        "depart_address": coach.depart_address,
        "depart_lng": float(coach.depart_lng) if coach.depart_lng is not None else None,
        "depart_lat": float(coach.depart_lat) if coach.depart_lat is not None else None,
        "work_start": coach.work_start.strftime("%H:%M"),
        "work_end": coach.work_end.strftime("%H:%M"),
        "max_daily_minutes": coach.max_daily_minutes,
    }


def update_profile(
    session,
    coach_id: int,
    name: str,
    phone: str | None,
    depart_address: str,
    work_start: str,
    work_end: str,
    max_daily_minutes: int,
) -> dict:
    """更新教练资料与授课设置；出发点变化时重新解析坐标。"""
    coach = _get_coach(session, coach_id)
    account = _get_account(session, coach_id)

    cleaned_name = (name or "").strip()
    if not cleaned_name:
        raise ServiceError("INVALID_NAME", "姓名不能为空")
    if len(cleaned_name) > 50:
        raise ServiceError("INVALID_NAME", "姓名最多 50 个字符")

    cleaned_phone = (phone or "").strip().replace(" ", "").replace("-", "")
    if not cleaned_phone:
        raise ServiceError("INVALID_PHONE", "手机号不能为空")
    if not PHONE_PATTERN.match(cleaned_phone):
        raise ServiceError("INVALID_PHONE", "手机号格式不正确，应为 11 位大陆号码")
    duplicate = (
        session.query(CoachAccount)
        .filter(
            CoachAccount.phone == cleaned_phone,
            CoachAccount.coach_id != coach_id,
        )
        .first()
    )
    if duplicate is not None:
        raise ServiceError("PHONE_EXISTS", "该手机号已绑定其他教练账号")

    cleaned_address = (depart_address or "").strip()
    if not cleaned_address:
        raise ServiceError("INVALID_ADDRESS", "出发点地址不能为空")

    start = _parse_time(work_start, "上班时间")
    end = _parse_time(work_end, "下班时间")
    if end <= start:
        raise ServiceError("INVALID_WORK_WINDOW", "下班时间必须晚于上班时间")

    if not isinstance(max_daily_minutes, int) or not 60 <= max_daily_minutes <= 720:
        raise ServiceError(
            "INVALID_DAILY_MINUTES", "每日最大授课时长需在 60-720 分钟之间"
        )

    if cleaned_address != coach.depart_address or coach.depart_lng is None:
        try:
            from app.integrations.map import get_map_provider

            point = get_map_provider().geocode(cleaned_address)
        except Exception:
            point = None
        if point is None:
            raise ServiceError(
                "ADDRESS_NOT_RESOLVED", "地址解析失败，请填写更完整的出发点地址"
            )
        coach.depart_lng = point.lng
        coach.depart_lat = point.lat

    coach.name = cleaned_name
    coach.depart_address = cleaned_address
    coach.work_start = start
    coach.work_end = end
    coach.max_daily_minutes = max_daily_minutes
    account.phone = cleaned_phone

    session.commit()
    return get_profile(session, coach_id)
