"""把已有库升级到「邮箱 + 密码登录」版本：新增邮箱、密码哈希与邮件主题。

只做增量变更，不删除已有数据。新库直接跑 scripts/init_db.py 即可。
"""

from sqlalchemy import inspect, text

from app.db.base import engine


def _columns(table: str) -> dict[str, dict]:
    inspector = inspect(engine)
    if table not in inspector.get_table_names():
        return {}
    return {column["name"]: column for column in inspector.get_columns(table)}


def _run(statements: list[str]) -> None:
    with engine.begin() as connection:
        for statement in statements:
            connection.execute(text(statement))


def main() -> None:
    dialect = engine.dialect.name
    statements: list[str] = []

    coach_columns = _columns("coach_accounts")
    if "email" not in coach_columns:
        statements.append(
            "ALTER TABLE coach_accounts ADD COLUMN email VARCHAR(255) NULL"
        )

    # 密码登录：历史账号为空时只能走验证码登录
    if "password_hash" not in coach_columns:
        statements.append(
            "ALTER TABLE coach_accounts ADD COLUMN password_hash VARCHAR(255) NULL"
        )

    student_columns = _columns("students")
    if "email" not in student_columns:
        statements.append("ALTER TABLE students ADD COLUMN email VARCHAR(255) NULL")
    # 手机号改为选填，通知统一发邮箱
    if dialect == "mysql" and not student_columns.get("phone", {}).get("nullable", True):
        statements.append("ALTER TABLE students MODIFY phone VARCHAR(32) NULL")

    notification_columns = _columns("notifications")
    if "subject" not in notification_columns:
        statements.append(
            "ALTER TABLE notifications ADD COLUMN subject VARCHAR(200) NULL"
        )

    # 唯一索引：同一邮箱只能绑定一个账号
    inspector = inspect(engine)
    indexes = inspector.get_indexes("coach_accounts") if coach_columns else []
    index_names = {index["name"] for index in indexes}
    if "ix_coach_accounts_email" not in index_names:
        statements.append(
            "CREATE UNIQUE INDEX ix_coach_accounts_email ON coach_accounts (email)"
        )

    # MySQL 需要显式把 phone 改成可空；SQLite 加列时天然允许空值
    if dialect == "mysql" and not coach_columns.get("phone", {}).get("nullable", True):
        statements.append("ALTER TABLE coach_accounts MODIFY phone VARCHAR(20) NULL")

    if not statements:
        print("账号迁移无需执行：字段已存在")
        return

    _run(statements)
    print(f"账号迁移完成（{dialect}）：")
    for statement in statements:
        print(" -", statement)


if __name__ == "__main__":
    main()
