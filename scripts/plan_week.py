"""Day 4 验收：给教练排未来一周的课；默认只打印方案，--apply 才落库。"""

import argparse
from datetime import date, timedelta

from app.db.base import SessionLocal
from app.db.models import Coach, Student, StudentStatus
from app.services.scheduling_service import (
    apply_schedule,
    confirm_schedule,
    create_schedule,
)
from app.services.student_service import ServiceError, remaining_minutes


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="确认方案并写入 lessons")
    parser.add_argument("--days", type=int, default=7, help="排课天数，默认 7")
    parser.add_argument("--duration", type=int, default=60, help="每节时长，默认 60")
    args = parser.parse_args()

    session = SessionLocal()
    try:
        coach = session.query(Coach).order_by(Coach.id).first()
        if coach is None:
            print("没有教练数据，请先运行 scripts.seed")
            return

        students = (
            session.query(Student)
            .filter(Student.coach_id == coach.id, Student.status == StudentStatus.ACTIVE)
            .all()
        )
        plans = []
        for student in students:
            if student.lng is None or student.lat is None:
                print(f"跳过 {student.name}：缺少坐标，请先运行 scripts.geocode_students")
                continue
            if remaining_minutes(student) < args.duration:
                print(f"跳过 {student.name}：剩余 {remaining_minutes(student)} 分钟，不够一节")
                continue
            plans.append(
                {
                    "student_id": student.id,
                    "duration_minutes": args.duration,
                    "sessions_per_week": 1,
                }
            )
        if not plans:
            print("没有可以参与排课的学员")
            return

        start = date.today() + timedelta(days=1)
        schedule = create_schedule(
            session, coach.id, start, start + timedelta(days=args.days - 1), plans
        )
        result = schedule.result
        print(f"状态：{schedule.status.value}，{result['message']}")
        print(f"求解耗时：{result['elapsed_seconds']} 秒")

        for day in result.get("days", []):
            print(f"\n{day['date']}  当天通勤约 {day['commute_minutes']} 分钟")
            for item in day["lessons"]:
                print(
                    f"  {item['start']}-{item['end']}  "
                    f"{item['student_name']}（{item['duration_minutes']} 分钟）"
                )

        if not result["solved"]:
            for blocked in result["blocked_students"]:
                print(f"  无法安排：{blocked['student_name']} - {blocked['reason']}")
            return

        if args.apply:
            confirm_schedule(session, schedule.id)
            lessons = apply_schedule(session, schedule.id)
            print(f"\n已写入 {len(lessons)} 节课，id：{[lesson.id for lesson in lessons]}")
        else:
            print("\n未写入数据库（加 --apply 才会落库）")
    except ServiceError as exc:
        print(f"排课失败：{exc.code} {exc.message}")
    finally:
        session.close()


if __name__ == "__main__":
    main()
