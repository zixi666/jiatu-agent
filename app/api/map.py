"""地图页数据接口：只读取本地坐标，不调用高德接口。"""

from datetime import date

from fastapi import APIRouter, HTTPException, Request

from app.api.auth import session_coach_id
from app.db.base import SessionLocal
from app.db.models import (
    Coach,
    Lesson,
    LessonStatus,
    LessonType,
    Student,
    StudentStatus,
)
from app.services.student_service import remaining_minutes, search_students

router = APIRouter(prefix="/api", tags=["map"])


def _lesson_point(lesson: Lesson, student: Student) -> tuple[float, float] | None:
    """课程地点优先、学员档案兜底；两者都没坐标时返回 None。"""
    if lesson.lng is not None and lesson.lat is not None:
        return float(lesson.lng), float(lesson.lat)
    if student.lng is not None and student.lat is not None:
        return float(student.lng), float(student.lat)
    return None


@router.get("/map/points")
def map_points(request: Request) -> dict:
    """返回教练出发点与学员坐标；坐标在建档时已落库，刷新页面零外部调用。

    额外返回当天的行程停靠点（按上课时间排序），供前端沿出发点连线画路线。
    """
    coach_id = session_coach_id(request)
    if coach_id is None:
        raise HTTPException(status_code=401, detail="请先登录")

    today = date.today()

    session = SessionLocal()
    try:
        coach = session.get(Coach, coach_id)
        if coach is None:
            raise HTTPException(status_code=404, detail="教练不存在")

        students = search_students(session, coach.id, status=StudentStatus.ACTIVE)
        students_by_id = {student.id: student for student in students}

        # 今天的可执行课程：排除个人事件与已取消；已完成的课也算当天行程
        today_lessons = (
            session.query(Lesson)
            .filter(
                Lesson.coach_id == coach.id,
                Lesson.date == today,
                Lesson.type == LessonType.LESSON,
                Lesson.status != LessonStatus.CANCELLED,
            )
            .order_by(Lesson.start_time)
            .all()
        )

        lessons_by_student: dict[int, list[dict]] = {}
        route_stops: list[dict] = []
        route_missing: list[dict] = []

        for lesson in today_lessons:
            if lesson.student_id is None:
                continue
            # 暂停/毕业学员也可能有今天已排的课，单独取档案，避免漏掉行程
            student = students_by_id.get(lesson.student_id) or session.get(
                Student, lesson.student_id
            )
            if student is None:
                continue

            slot = {
                "id": lesson.id,
                "start_time": lesson.start_time.strftime("%H:%M"),
                "end_time": lesson.end_time.strftime("%H:%M"),
                "status": lesson.status.value,
            }
            lessons_by_student.setdefault(student.id, []).append(slot)

            stop = {
                "lesson_id": lesson.id,
                "student_id": student.id,
                "name": student.name,
                "phone": student.phone,
                "start_time": slot["start_time"],
                "end_time": slot["end_time"],
                "status": slot["status"],
                "address": lesson.address or student.address,
                "remaining_minutes": remaining_minutes(student),
            }
            point = _lesson_point(lesson, student)
            if point is None:
                route_missing.append(stop)
            else:
                route_stops.append({**stop, "lng": point[0], "lat": point[1]})

        located: list[dict] = []
        missing: list[dict] = []
        for student in students:
            item = {
                "id": student.id,
                "name": student.name,
                "phone": student.phone,
                "address": student.address,
                "remaining_minutes": remaining_minutes(student),
                "today_lessons": lessons_by_student.get(student.id, []),
            }
            if student.lng is None or student.lat is None:
                missing.append(item)
            else:
                located.append(
                    {**item, "lng": float(student.lng), "lat": float(student.lat)}
                )

        return {
            "today": today.isoformat(),
            "coach": {
                "name": coach.name,
                "address": coach.depart_address,
                "lng": float(coach.depart_lng) if coach.depart_lng is not None else None,
                "lat": float(coach.depart_lat) if coach.depart_lat is not None else None,
            },
            "students": located,
            "missing": missing,
            "route_stops": route_stops,
            "route_missing": route_missing,
        }
    finally:
        session.close()