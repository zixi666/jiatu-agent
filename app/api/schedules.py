"""排课接口：学员列表、方案预览、确认落库。"""

from datetime import date, time

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from app.api.auth import session_coach_id
from app.db.base import SessionLocal
from app.db.models import Coach, Schedule, StudentStatus
from app.services.notification_service import send_notifications
from app.services.scheduling_service import (
    apply_schedule,
    confirm_schedule,
    prepare_schedule,
    submit_schedule_job,
)
from app.services.student_service import (
    ServiceError,
    remaining_minutes,
    search_students,
)

router = APIRouter(prefix="/api", tags=["schedules"])


def _current_coach(session, request: Request) -> Coach:
    """排课相关接口一律要求登录，并按会话里的教练隔离数据。"""
    coach_id = session_coach_id(request)
    if coach_id is None:
        raise HTTPException(status_code=401, detail="请先登录")
    coach = session.get(Coach, coach_id)
    if coach is None:
        raise HTTPException(status_code=404, detail="教练档案不存在，请重新登录")
    return coach


def _parse_clock(value: str | None, label: str) -> time | None:
    if not value:
        return None
    try:
        return time.fromisoformat(value)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=f"{label}格式应为 HH:MM") from exc


def _schedule_payload(schedule: Schedule) -> dict:
    """统一的排课结果结构，预览和按 id 读取共用。"""
    result = schedule.result or {}
    return {
        "schedule_id": schedule.id,
        "solved": bool(result.get("solved")),
        "status": schedule.status.value,
        "progress": result.get("progress", 100 if result.get("solved") else 0),
        "stage": result.get("stage", ""),
        "message": result.get("message", ""),
        "total_lessons": result.get("total_lessons", 0),
        "total_commute_minutes": result.get("total_commute_minutes", 0),
        "elapsed_seconds": result.get("elapsed_seconds", 0),
        "days": result.get("days", []),
        "blocked_students": result.get("blocked_students", []),
    }


class StudentBrief(BaseModel):
    id: int
    name: str
    phone: str | None = None
    remaining_minutes: int
    address: str


@router.get("/students", response_model=list[StudentBrief])
def list_active_students(request: Request) -> list[StudentBrief]:
    """排课页只展示当前教练名下可排课的 active 学员。"""
    session = SessionLocal()
    try:
        coach = _current_coach(session, request)
        students = search_students(session, coach.id, status=StudentStatus.ACTIVE)
        return [
            StudentBrief(
                id=student.id,
                name=student.name,
                phone=student.phone,
                remaining_minutes=remaining_minutes(student),
                address=student.address,
            )
            for student in students
        ]
    finally:
        session.close()


class PlanIn(BaseModel):
    student_id: int
    duration_minutes: int = Field(60, description="课程时长：60/90/120")
    sessions_per_week: int = Field(1, ge=1, le=7, description="每周上课次数")


class PreviewRequest(BaseModel):
    date_from: date
    date_to: date
    plans: list[PlanIn] = Field(..., min_length=1)
    lunch_start: str | None = None
    lunch_end: str | None = None


@router.post("/schedules/preview")
def preview_schedule(payload: PreviewRequest, request: Request) -> dict:
    """创建异步排课任务；立即返回 queued，前端轮询 GET 查看进度与结果。"""
    lunch_start = _parse_clock(payload.lunch_start, "午休开始时间")
    lunch_end = _parse_clock(payload.lunch_end, "午休结束时间")
    if (lunch_start is None) != (lunch_end is None):
        raise HTTPException(status_code=422, detail="午休开始和结束时间需要同时填写")

    session = SessionLocal()
    try:
        coach = _current_coach(session, request)
        schedule = prepare_schedule(
            session,
            coach.id,
            payload.date_from,
            payload.date_to,
            [plan.model_dump() for plan in payload.plans],
            lunch_start=lunch_start,
            lunch_end=lunch_end,
        )
        submit_schedule_job(schedule.id, time_limit_seconds=25)
        return _schedule_payload(schedule)
    except ServiceError as exc:
        raise HTTPException(status_code=400, detail=exc.message) from exc
    finally:
        session.close()


@router.get("/schedules/{schedule_id}")
def get_schedule(schedule_id: int, request: Request) -> dict:
    """按 id 读取一次排课结果，只允许读取本人的任务。"""
    session = SessionLocal()
    try:
        coach = _current_coach(session, request)
        schedule = session.get(Schedule, schedule_id)
        if schedule is None or schedule.coach_id != coach.id:
            raise HTTPException(status_code=404, detail=f"排课任务 {schedule_id} 不存在")
        return _schedule_payload(schedule)
    finally:
        session.close()


@router.post("/schedules/{schedule_id}/apply")
def apply_schedule_endpoint(schedule_id: int, request: Request) -> dict:
    """确认并落库：先校验归属，再 confirm，最后逐节校验后写入 lessons。"""
    session = SessionLocal()
    try:
        coach = _current_coach(session, request)
        schedule = session.get(Schedule, schedule_id)
        if schedule is None or schedule.coach_id != coach.id:
            raise HTTPException(status_code=404, detail=f"排课任务 {schedule_id} 不存在")
        confirm_schedule(session, schedule_id)
        lessons = apply_schedule(session, schedule_id)
        lesson_ids = [lesson.id for lesson in lessons]
        notifications = []
        notification_error = None
        try:
            # 落库后自动发送；单个学员失败只会留下 failed 记录，不阻断整批
            notifications = send_notifications(session, coach.id, lesson_ids)
        except Exception as exc:
            notification_error = str(exc)
        return {
            "schedule_id": schedule_id,
            "applied_lessons": len(lessons),
            "lesson_ids": lesson_ids,
            "notifications": notifications,
            "notification_error": notification_error,
        }
    except ServiceError as exc:
        raise HTTPException(status_code=400, detail=exc.message) from exc
    finally:
        session.close()
