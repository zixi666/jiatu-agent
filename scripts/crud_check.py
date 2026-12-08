"""Day 2 验收：用脚本独立完成学员与课程的增删改查，逐项打印 PASS/FAIL。"""

from datetime import date, time, timedelta

from app.db.base import SessionLocal
from app.db.models import Coach, Lesson, Student, StudentStatus
from app.services.lesson_service import (
    cancel_lesson,
    create_lesson,
    list_lessons,
    update_lesson,
)
from app.services.student_service import (
    create_student,
    search_students,
    soft_delete_student,
    update_student,
)

# 专用测试号码，跑完会清理
TEST_PHONE = "13000000099"
failures: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(f"[{'PASS' if ok else 'FAIL'}] {label}" + (f" - {detail}" if detail else ""))
    if not ok:
        failures.append(label)


def main() -> int:
    session = SessionLocal()
    coach = session.query(Coach).first()
    day = date.today() + timedelta(days=1)

    try:
        # 增：建档
        student = create_student(
            session,
            coach.id,
            "验收学员",
            TEST_PHONE,
            "北京市朝阳区验收路1号",
            600,
        )
        check("建档", student.id is not None and student.status == StudentStatus.ACTIVE)

        # 查：按手机号
        found = search_students(session, coach.id, TEST_PHONE)
        check("按手机号查到", len(found) == 1 and found[0].id == student.id)

        # 改：地址
        update_student(session, student.id, address="北京市海淀区验收路2号")
        check("修改地址", student.address.endswith("验收路2号"))

        # 补坐标：通勤校验需要，测试用固定坐标避免额外调用高德
        update_student(session, student.id, lng=116.470293, lat=39.996171)

        # 课程增
        lesson = create_lesson(session, coach.id, student.id, day, time(16, 0), 60)
        check("加课", lesson.status.value == "pending")

        # 课程查
        lessons = list_lessons(session, coach.id, day, day, student_id=student.id)
        check("按日期查课", len(lessons) == 1 and lessons[0].id == lesson.id)

        # 课程改
        lesson = update_lesson(session, lesson.id, start_time=time(17, 0))
        check("修改课程时间", lesson.start_time == time(17, 0))

        # 课程删（取消）
        lesson = cancel_lesson(session, lesson.id, reason="验收取消")
        check("取消课程", lesson.status.value == "cancelled")

        # 学员删（软删除）
        soft_delete_student(session, student.id)
        check(
            "软删除学员",
            student.status == StudentStatus.DELETED and "#d" in student.phone,
        )

        # 同号重建
        again = create_student(
            session,
            coach.id,
            "验收学员2",
            TEST_PHONE,
            "北京市海淀区验收路2号",
            300,
        )
        check("同号重新建档", again.id != student.id)
    finally:
        # 清理本次产生的数据，保持库干净
        session.rollback()
        ids = [
            row.id
            for row in session.query(Student)
            .filter(Student.phone.like(f"{TEST_PHONE}%"))
            .all()
        ]
        if ids:
            session.query(Lesson).filter(Lesson.student_id.in_(ids)).delete(
                synchronize_session=False
            )
            session.query(Student).filter(Student.id.in_(ids)).delete(
                synchronize_session=False
            )
            session.commit()
        session.close()

    print(f"\n结果：{len(failures)} 项失败")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
