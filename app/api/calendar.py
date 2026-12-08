"""日历接口：按天读取课程，供日视图展示。"""

from datetime import date

from fastapi import APIRouter, HTTPException, Query, Request

from app.api.auth import session_coach_id
from app.db.base import SessionLocal
from app.db.models import Coach, LessonStatus, LessonType, Student
from app.services.lesson_service import list_lessons

router = APIRouter(prefix="/api", tags=["calendar"])

STATUS_KEYS = [
    LessonStatus.PENDING,
    LessonStatus.CONFIRMED,
    LessonStatus.COMPLETED,
]


def _current_coach(session, request: Request) -> Coach:
    """日历接口要求登录，只返回当前教练的课表。"""
    coach_id = session_coach_id(request)
    if coach_id is None:
        raise HTTPException(status_code=401, detail="请先登录")
    coach = session.get(Coach, coach_id)
    if coach is None:
        raise HTTPException(status_code=404, detail="教练档案不存在，请重新登录")
    return coach


@router.get("/calendar")
def calendar_day(
    request: Request,
    day: date = Query(..., alias="date"),
) -> dict:
    """按天返回课程与统计；默认不展示已取消的课。"""
    session = SessionLocal()
    try:
        coach = _current_coach(session, request)
        lessons = list_lessons(session, coach.id, day, day)

        student_ids = {lesson.student_id for lesson in lessons if lesson.student_id}
        students = (
            session.query(Student).filter(Student.id.in_(student_ids)).all()
            if student_ids
            else []
        )
        names = {student.id: student.name for student in students}

        items = []
        for lesson in lessons:
            title = (
                (lesson.note or "").splitlines()[0].strip()
                if lesson.type == LessonType.EVENT and lesson.note
                else None
            )
            items.append(
                {
                    "id": lesson.id,
                    "start": lesson.start_time.strftime("%H:%M"),
                    "end": lesson.end_time.strftime("%H:%M"),
                    "duration_minutes": lesson.duration_minutes,
                    "student_id": lesson.student_id,
                    "student_name": names.get(lesson.student_id, "个人行程"),
                    "status": lesson.status.value,
                    "type": lesson.type.value,
                    "course_type": lesson.course_type,
                    "title": title,
                    "address": lesson.address,
                    "note": lesson.note,
                }
            )

        # 教学统计只算课程；个人行程单独统计，不占教学分钟
        teaching = [l for l in lessons if l.type == LessonType.LESSON]
        events = [l for l in lessons if l.type == LessonType.EVENT]
        counts = {status.value: 0 for status in STATUS_KEYS}
        for lesson in teaching:
            if lesson.status.value in counts:
                counts[lesson.status.value] += 1

        return {
            "date": day.isoformat(),
            "weekday": day.weekday(),
            "lessons": items,
            "summary": {
                "total": len(teaching),
                "total_minutes": sum(l.duration_minutes for l in teaching),
                "event_count": len(events),
                "event_minutes": sum(l.duration_minutes for l in events),
                "pending": counts[LessonStatus.PENDING.value],
                "confirmed": counts[LessonStatus.CONFIRMED.value],
                "completed": counts[LessonStatus.COMPLETED.value],
                "first_start": items[0]["start"] if items else None,
                "last_end": max((item["end"] for item in items), default=None),
            },
        }
    finally:
        session.close()
