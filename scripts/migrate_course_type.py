"""为 lessons 表增加 course_type 列（幂等，仅 MySQL 部署时执行）。"""

from sqlalchemy import text

from app.db.base import engine


def main() -> None:
    with engine.begin() as conn:
        exists = conn.execute(
            text(
                "SELECT COUNT(*) FROM information_schema.COLUMNS "
                "WHERE TABLE_SCHEMA = DATABASE() "
                "AND TABLE_NAME = 'lessons' "
                "AND COLUMN_NAME = 'course_type'"
            )
        ).scalar()
        if exists:
            print("course_type already exists")
            return

        conn.execute(
            text(
                "ALTER TABLE lessons "
                "ADD COLUMN course_type VARCHAR(20) NULL AFTER type"
            )
        )
        print("added lessons.course_type")


if __name__ == "__main__":
    main()
