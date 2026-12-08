"""建表脚本：按 ORM 模型创建表（不负责建库）。"""

from app.db import models  # noqa: F401  确保模型注册到 Base.metadata
from app.db.base import Base, engine


def main() -> None:
    Base.metadata.create_all(engine)
    print("建表完成：", ", ".join(sorted(Base.metadata.tables)))


if __name__ == "__main__":
    main()
