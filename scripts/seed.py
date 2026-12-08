"""种子数据：1 个教练 + 5 个学员 + 7 节课。

包含历史已完成课程与明天的待上课程，课时数据彼此对得上。
重复执行会先清空通知、排课任务、课程、学员、账号与教练，仅用于开发环境。
"""

from datetime import date, time, timedelta

from app.config import get_settings
from app.db.base import SessionLocal
from app.db.models import (
    Coach,
    CoachAccount,
    Lesson,
    LessonStatus,
    Notification,
    Schedule,
    Student,
    StudentStatus,
)

settings = get_settings()
TODAY = date.today()
TOMORROW = TODAY + timedelta(days=1)


def _parse_time(value: str) -> time:
    hour, minute = value.split(":")
    return time(int(hour), int(minute))


def _end_time(start: time, minutes: int) -> time:
    """由开始时间和时长算出结束时间。"""
    total = start.hour * 60 + start.minute + minutes
    return time(total // 60, total % 60)


def _make_lesson(
    coach_id: int,
    student: Student,
    day: date,
    start: time,
    minutes: int,
    status: LessonStatus,
) -> Lesson:
    return Lesson(
        coach_id=coach_id,
        student_id=student.id,
        date=day,
        start_time=start,
        end_time=_end_time(start, minutes),
        duration_minutes=minutes,
        address=student.address,
        status=status,
    )


def main() -> None:
    session = SessionLocal()
    try:
        # 开发期直接重建种子数据，注意外键顺序
        session.query(Notification).delete()
        session.query(Schedule).delete()
        session.query(Lesson).delete()
        session.query(Student).delete()
        session.query(CoachAccount).delete()
        session.query(Coach).delete()

        coach = Coach(
            name=settings.coach_name,
            depart_address=settings.coach_depart_address,
            # 种子自带望京 SOHO 坐标，避免首次排课因缺坐标失败
            depart_lng=settings.coach_depart_lng,
            depart_lat=settings.coach_depart_lat,
            work_start=_parse_time(settings.coach_work_start),
            work_end=_parse_time(settings.coach_work_end),
            max_daily_minutes=settings.coach_daily_max_minutes,
        )
        session.add(coach)
        session.flush()

        # 演示登录账号：登录页默认提示这个手机号
        session.add(
            CoachAccount(
                coach_id=coach.id,
                phone=settings.demo_coach_phone,
            )
        )

        students = [
            Student(
                coach_id=coach.id,
                name="张伟",
                phone="13910881234",
                address="北京市朝阳区望京SOHO T1座",
                lng=116.470293,
                lat=39.996171,
                purchased_minutes=600,
                accumulated_minutes=180,
                time_preference="周末上午",
            ),
            Student(
                coach_id=coach.id,
                name="李娜",
                phone="13801356789",
                address="北京市朝阳区酒仙桥路4号798艺术区",
                lng=116.496909,
                lat=39.984289,
                purchased_minutes=1200,
                accumulated_minutes=0,
                time_preference="工作日晚上七点以后",
            ),
            Student(
                coach_id=coach.id,
                name="王芳",
                phone="13621098765",
                address="北京市海淀区中关村大街1号",
                lng=116.315419,
                lat=39.983342,
                purchased_minutes=480,
                accumulated_minutes=240,
            ),
            Student(
                coach_id=coach.id,
                name="刘洋",
                phone="15901234567",
                address="北京市朝阳区三里屯路19号太古里",
                lng=116.454,
                lat=39.936,
                purchased_minutes=360,
                accumulated_minutes=90,
                status=StudentStatus.PAUSED,
            ),
            Student(
                coach_id=coach.id,
                name="陈静",
                phone="13511002233",
                address="北京市东城区东直门南大街1号来福士",
                lng=116.434,
                lat=39.941,
                purchased_minutes=600,
                accumulated_minutes=600,
                status=StudentStatus.GRADUATED,
            ),
        ]
        session.add_all(students)
        session.flush()

        zhang, li, wang = students[0], students[1], students[2]

        lessons = [
            # 历史已完成课程：张伟累计 180、王芳累计 240 与此对应
            _make_lesson(coach.id, zhang, TODAY - timedelta(days=2), time(9, 0), 90, LessonStatus.COMPLETED),
            _make_lesson(coach.id, zhang, TODAY - timedelta(days=1), time(9, 0), 90, LessonStatus.COMPLETED),
            _make_lesson(coach.id, wang, TODAY - timedelta(days=2), time(14, 0), 120, LessonStatus.COMPLETED),
            _make_lesson(coach.id, wang, TODAY - timedelta(days=1), time(14, 0), 120, LessonStatus.COMPLETED),
            # 明天的待上课程
            _make_lesson(coach.id, zhang, TOMORROW, time(9, 0), 90, LessonStatus.PENDING),
            _make_lesson(coach.id, li, TOMORROW, time(11, 0), 60, LessonStatus.CONFIRMED),
            _make_lesson(coach.id, wang, TOMORROW, time(14, 0), 90, LessonStatus.CONFIRMED),
        ]
        session.add_all(lessons)
        session.commit()

        remaining = {s.name: s.purchased_minutes - s.accumulated_minutes for s in students}
        print(f"种子数据完成：教练 1、学员 {len(students)}、课程 {len(lessons)}")
        print("剩余课时：", "，".join(f"{name} {minutes} 分钟" for name, minutes in remaining.items()))
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


if __name__ == "__main__":
    main()
