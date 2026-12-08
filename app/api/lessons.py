"""课程接口：完成课程累计课时、撤销完成。"""

from fastapi import APIRouter, HTTPException, Request

from app.api.auth import session_coach_id
from app.db.base import SessionLocal
from app.db.models import Lesson, Student
from app.services.lesson_service import complete_lesson, delete_lesson, undo_complete
from app.services.student_service import ServiceError, remaining_minutes

router = APIRouter(prefix="/api/lessons", tags=["lessons"])


def _owned_lesson(session, lesson_id: int, coach_id: int) -> Lesson:
    lesson = session.get(Lesson, lesson_id)
    if lesson is None or lesson.coach_id != coach_id:
        raise HTTPException(status_code=404, detail=f"课程 {lesson_id} 不存在")
    return lesson


def _payload(session, lesson: Lesson) -> dict:
    student = session.get(Student, lesson.student_id) if lesson.student_id else None
    return {
        "lesson": {
            "id": lesson.id,
            "date": lesson.date.isoformat(),
            "start": lesson.start_time.strftime("%H:%M"),
            "end": lesson.end_time.strftime("%H:%M"),
            "duration_minutes": lesson.duration_minutes,
            "course_type": lesson.course_type,
            "status": lesson.status.value,
            "student_name": student.name if student else "个人事件",
        },
        "student": (
            {
                "id": student.id,
                "name": student.name,
                "purchased_minutes": student.purchased_minutes,
                "accumulated_minutes": student.accumulated_minutes,
                "remaining_minutes": remaining_minutes(student),
            }
            if student
            else None
        ),
    }


@router.post("/{lesson_id}/complete")
def complete(lesson_id: int, request: Request) -> dict:
    """完成课程：按课程时长累加学员累计驾驶时长。"""
    coach_id = session_coach_id(request)
    if coach_id is None:
        raise HTTPException(status_code=401, detail="请先登录")

    session = SessionLocal()
    try:
        _owned_lesson(session, lesson_id, coach_id)
        lesson = complete_lesson(session, lesson_id)
        return _payload(session, lesson)
    except ServiceError as exc:
        raise HTTPException(status_code=400, detail=exc.message) from exc
    finally:
        session.close()


@router.delete("/{lesson_id}")
def remove(lesson_id: int, request: Request) -> dict:
    """删除课程或个人行程；已完成或已有通知记录时拒绝。"""
    coach_id = session_coach_id(request)
    if coach_id is None:
        raise HTTPException(status_code=401, detail="请先登录")

    session = SessionLocal()
    try:
        _owned_lesson(session, lesson_id, coach_id)
        delete_lesson(session, lesson_id)
        return {"deleted": lesson_id}
    except ServiceError as exc:
        raise HTTPException(status_code=400, detail=exc.message) from exc
    finally:
        session.close()


@router.post("/{lesson_id}/uncomplete")
def uncomplete(lesson_id: int, request: Request) -> dict:
    """撤销完成：扣回课时，课程转为已取消。"""
    coach_id = session_coach_id(request)
    if coach_id is None:
        raise HTTPException(status_code=401, detail="请先登录")

    session = SessionLocal()
    try:
        _owned_lesson(session, lesson_id, coach_id)
        lesson = undo_complete(session, lesson_id)
        return _payload(session, lesson)
    except ServiceError as exc:
        raise HTTPException(status_code=400, detail=exc.message) from exc
    finally:
        session.close()
