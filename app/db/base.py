"""数据库引擎、Session 工厂与 ORM 基类。"""

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.config import get_settings

settings = get_settings()

# 远程 MySQL 偶发握手超时：限制连接与读写时间，避免请求一直挂住
connect_args = {}
if settings.database_url.startswith("mysql"):
    connect_args = {
        "connect_timeout": 10,
        "read_timeout": 30,
        "write_timeout": 30,
    }

# pool_pre_ping：远程 MySQL 连接被断开后自动重连
# pool_recycle：每小时回收一次连接，避免使用过期连接
engine = create_engine(
    settings.database_url,
    pool_pre_ping=True,
    pool_recycle=3600,
    connect_args=connect_args,
    echo=False,
)

SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


class Base(DeclarativeBase):
    """所有 ORM 模型的基类。"""
