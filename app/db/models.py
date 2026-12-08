"""ORM 模型：教练、学员、课程、地图缓存、排课任务。"""

from datetime import date, datetime, time
from decimal import Decimal
from enum import Enum

from sqlalchemy import (
    JSON,
    Date,
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    Time,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


def _enum(enum_cls: type[Enum], length: int = 16) -> SAEnum:
    """枚举统一按 value 存字符串，MySQL 用 VARCHAR 而不是 ENUM。"""
    return SAEnum(
        enum_cls,
        native_enum=False,
        length=length,
        values_callable=lambda e: [m.value for m in e],
    )


class StudentStatus(str, Enum):
    """学员状态：active 活跃（可排课）、paused 暂停、graduated 已毕业（终态）、deleted 软删除。"""

    ACTIVE = "active"
    PAUSED = "paused"
    GRADUATED = "graduated"
    DELETED = "deleted"


class LessonStatus(str, Enum):
    """课程状态：pending 待确认、confirmed 已确认、cancelled 已取消、completed 已完成（课时已结算）。"""

    PENDING = "pending"
    CONFIRMED = "confirmed"
    CANCELLED = "cancelled"
    COMPLETED = "completed"


class LessonType(str, Enum):
    """课程类型：lesson 教学课（关联学员）、event 教练个人事件（不关联学员）。"""

    LESSON = "lesson"
    EVENT = "event"


class LessonSource(str, Enum):
    """课程来源：manual 手工添加、schedule 排课任务生成。"""

    MANUAL = "manual"
    SCHEDULE = "schedule"


class NotificationChannel(str, Enum):
    """通知渠道：mock 本地模拟、aliyun 阿里云短信；email 仅用于读取历史数据。"""

    MOCK = "mock"
    ALIYUN = "aliyun"
    EMAIL = "email"


class NotificationDeliveryStatus(str, Enum):
    """通知投递状态：pending 待发、sent 已发、failed 失败。"""

    PENDING = "pending"
    SENT = "sent"
    FAILED = "failed"


class NotificationReceiptStatus(str, Enum):
    """学员回执：none 未回、confirmed 确认、declined 取消。"""

    NONE = "none"
    CONFIRMED = "confirmed"
    DECLINED = "declined"


class Coach(Base):
    """教练：一个账号对应一个教练，学员与课程均按 coach_id 隔离。"""

    __tablename__ = "coaches"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(50))
    # 每日出发点：用于计算当天首节课前的通勤
    depart_address: Mapped[str] = mapped_column(Text)
    depart_lng: Mapped[Decimal | None] = mapped_column(Numeric(10, 6), nullable=True)
    depart_lat: Mapped[Decimal | None] = mapped_column(Numeric(10, 6), nullable=True)
    # 可授课时间窗，排课时课程必须落在其中
    work_start: Mapped[time] = mapped_column(Time, default=time(8, 0))
    work_end: Mapped[time] = mapped_column(Time, default=time(20, 0))
    # 每日最大授课时长（分钟），默认 8 小时
    max_daily_minutes: Mapped[int] = mapped_column(Integer, default=480)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.now, onupdate=datetime.now
    )


class CoachAccount(Base):
    """教练登录账号：手机号与教练一对一，验证码登录时用它定位教练。"""

    __tablename__ = "coach_accounts"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    coach_id: Mapped[int] = mapped_column(ForeignKey("coaches.id"), unique=True)
    # 登录手机号；历史账号可能为空，新账号必填
    phone: Mapped[str | None] = mapped_column(String(20), unique=True, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class Student(Base):
    """学员档案：归属某一教练，剩余课时 = purchased_minutes − accumulated_minutes。"""

    __tablename__ = "students"
    __table_args__ = (
        UniqueConstraint("coach_id", "phone", name="uq_students_coach_phone"),
        Index("ix_students_coach_status", "coach_id", "status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    coach_id: Mapped[int] = mapped_column(ForeignKey("coaches.id"))
    name: Mapped[str] = mapped_column(String(50))
    # 手机号用于联系与课程通知；历史数据可能为空
    phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    address: Mapped[str] = mapped_column(Text)
    lng: Mapped[Decimal | None] = mapped_column(Numeric(10, 6), nullable=True)
    lat: Mapped[Decimal | None] = mapped_column(Numeric(10, 6), nullable=True)
    # 购买课时与累计驾驶时长，单位分钟
    purchased_minutes: Mapped[int] = mapped_column(Integer, default=0)
    # 只在课程状态变为 completed 时累加，撤销完成时扣回
    accumulated_minutes: Mapped[int] = mapped_column(Integer, default=0)
    # 仅 active 允许参与排课
    status: Mapped[StudentStatus] = mapped_column(
        _enum(StudentStatus), default=StudentStatus.ACTIVE
    )
    # 教练原话 + 解析后的硬/软规则（解析结果可为空，排课时回退原话）
    time_preference: Mapped[str | None] = mapped_column(Text, nullable=True)
    time_rules: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.now, onupdate=datetime.now
    )


class Lesson(Base):
    """课程与个人事件共表：type 区分；时间区间按 [start_time, end_time) 判断重叠。"""

    __tablename__ = "lessons"
    __table_args__ = (
        Index("ix_lessons_coach_date", "coach_id", "date"),
        Index("ix_lessons_student_date", "student_id", "date"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    coach_id: Mapped[int] = mapped_column(ForeignKey("coaches.id"))
    # event 类型不关联学员，因此允许为空
    student_id: Mapped[int | None] = mapped_column(
        ForeignKey("students.id"), nullable=True
    )
    type: Mapped[LessonType] = mapped_column(_enum(LessonType), default=LessonType.LESSON)
    # 课型：常规课/体验课/陪练课等，教练可自由填写，兼容历史数据为空
    course_type: Mapped[str | None] = mapped_column(String(20), nullable=True)
    date: Mapped[date] = mapped_column(Date)
    start_time: Mapped[time] = mapped_column(Time)
    # 由 start_time + duration_minutes 计算，入库时一起写入
    end_time: Mapped[time] = mapped_column(Time)
    # 只允许 60 / 90 / 120
    duration_minutes: Mapped[int] = mapped_column(Integer)
    address: Mapped[str] = mapped_column(Text)
    # 排课前必须有坐标，否则算不出通勤（Day 3 用高德回填）
    lng: Mapped[Decimal | None] = mapped_column(Numeric(10, 6), nullable=True)
    lat: Mapped[Decimal | None] = mapped_column(Numeric(10, 6), nullable=True)
    # pending 待确认 → confirmed 已确认 → completed 已完成；任意可取消
    status: Mapped[LessonStatus] = mapped_column(
        _enum(LessonStatus), default=LessonStatus.PENDING
    )
    source: Mapped[LessonSource] = mapped_column(
        _enum(LessonSource), default=LessonSource.MANUAL
    )
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.now, onupdate=datetime.now
    )


class MapCache(Base):
    """地图查询缓存：同一对起终点在 TTL 内直接复用，省额度、降延迟。"""

    __tablename__ = "map_cache"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    # provider|method|起点|终点，坐标统一保留 6 位小数后拼接
    cache_key: Mapped[str] = mapped_column(String(255), unique=True)
    provider: Mapped[str] = mapped_column(String(20))
    origin: Mapped[str] = mapped_column(String(255))
    destination: Mapped[str] = mapped_column(String(255))
    # 驾车距离（米）与时长（秒），高德和 Mock 统一用这两个单位
    distance_meters: Mapped[int] = mapped_column(Integer)
    duration_seconds: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    # 过期时间 = 创建时间 + MAP_CACHE_TTL_SECONDS
    expires_at: Mapped[datetime] = mapped_column(DateTime)


class ScheduleStatus(str, Enum):
    """排课任务状态：queued 排队、running 求解中、draft 草稿、confirmed 已确认、applied 已落库、failed 失败。"""

    QUEUED = "queued"
    RUNNING = "running"
    DRAFT = "draft"
    CONFIRMED = "confirmed"
    APPLIED = "applied"
    FAILED = "failed"


class Schedule(Base):
    """排课任务：保存一次排课的输入需求与求解结果，确认后才落成 lessons。"""

    __tablename__ = "schedules"
    __table_args__ = (
        Index("ix_schedules_coach_range", "coach_id", "date_from", "date_to"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    coach_id: Mapped[int] = mapped_column(ForeignKey("coaches.id"))
    # 排课周期（闭区间），课程只会落在其中
    date_from: Mapped[date] = mapped_column(Date)
    date_to: Mapped[date] = mapped_column(Date)
    # 输入需求：参与学员、频次、时长、午休窗等，结构由排课服务定义
    requirements: Mapped[dict] = mapped_column(JSON)
    # 求解输出：按天课程列表 + 通勤统计 + 求解耗时；未求解前为空
    result: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    status: Mapped[ScheduleStatus] = mapped_column(
        _enum(ScheduleStatus), default=ScheduleStatus.DRAFT
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.now, onupdate=datetime.now
    )


class Notification(Base):
    """短信通知与学员回执：一条课程可以有多条通知记录，保留发送留痕。"""

    __tablename__ = "notifications"
    __table_args__ = (
        Index("ix_notifications_lesson", "lesson_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    lesson_id: Mapped[int] = mapped_column(ForeignKey("lessons.id"))
    channel: Mapped[NotificationChannel] = mapped_column(
        _enum(NotificationChannel), default=NotificationChannel.MOCK
    )
    content: Mapped[str] = mapped_column(Text)
    # 回执链接里的随机 token；短信里带上它，学员无需登录即可回执
    token: Mapped[str] = mapped_column(String(64), unique=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    delivery_status: Mapped[NotificationDeliveryStatus] = mapped_column(
        _enum(NotificationDeliveryStatus), default=NotificationDeliveryStatus.PENDING
    )
    receipt_status: Mapped[NotificationReceiptStatus] = mapped_column(
        _enum(NotificationReceiptStatus), default=NotificationReceiptStatus.NONE
    )
    retry_count: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
