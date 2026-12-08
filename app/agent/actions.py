"""写操作执行：只有教练明确确认后才会被调用。"""

import re
from datetime import date, time

from app.db.base import SessionLocal
from app.db.models import (
    Lesson,
    LessonStatus,
    LessonType,
    Schedule,
    Student,
    StudentStatus,
)
from app.services.notification_service import (
    notify_lesson_change,
    send_notifications,
)
from app.services.lesson_service import (
    cancel_lesson,
    create_event,
    create_lesson,
    delete_lesson,
    event_title,
    update_event,
    update_lesson,
)
from app.services.scheduling_service import apply_schedule, confirm_schedule
from app.services.student_service import (
    ServiceError,
    change_status,
    create_student,
    update_student,
)

STATUS_LABELS = {
    StudentStatus.ACTIVE: "活跃",
    StudentStatus.PAUSED: "暂停",
    StudentStatus.GRADUATED: "已毕业",
    StudentStatus.DELETED: "已删除",
}

# A/B/C 是主要输入方式，口头词做短句兼容：
# 允许“确认，就按这个来”，但“确认一下张伟的课表”这类查询必须拒绝。
CONFIRM_INPUTS = {
    "a",
    "1",
    "确认",
    "确认执行",
    "执行",
    "好",
    "好的",
    "好滴",
    "好嘞",
    "行",
    "可以",
    "没问题",
    "ok",
    "okay",
    "yes",
}
CANCEL_INPUTS = {
    "b",
    "2",
    "取消",
    "取消吧",
    "取消掉",
    "算了",
    "不用",
    "不用了",
    "不要",
    "先不",
    "放弃",
}
EDIT_INPUTS = {"c", "3", "其他", "修改"}

# 短句白名单：去掉这些词后必须为空，才算一次确认/取消
CONFIRM_TOKENS = (
    "确认",
    "执行",
    "按这个",
    "按此",
    "按你说的",
    "就这个",
    "就这样",
    "这么办",
    "听你的",
    "可以",
    "没问题",
    "好的",
    "好",
    "行的",
    "行",
    "对的",
    "是的",
    "提交",
    "保存",
    "继续",
)
CANCEL_TOKENS = (
    "取消",
    "算了",
    "不用了",
    "不要了",
    "不要",
    "放弃",
    "先不",
    "停止",
    "不执行",
    "不",
    "no",
)
REPLY_FILLERS = (
    "一下",
    "这个",
    "这么",
    "直接",
    "本次",
    "操作",
    "定了",
    "谢谢",
    "那",
    "就",
    "按",
    "来",
    "吧",
    "了",
    "啊",
    "呀",
    "哦",
    "嗯",
    "啦",
    "哈",
)


def _normalize(text: str) -> str:
    """去掉标点和空白，"确认。" 和 "A." 都能归一成基础输入。"""
    return re.sub(r"[\s，。！？!?、,.~]", "", text or "").lower()


def _matches_short_reply(text: str, tokens: tuple[str, ...]) -> bool:
    """整句只由确认/取消词和语气词组成时才算短回复。"""
    normalized = _normalize(text)
    if not normalized or not any(token in normalized for token in tokens):
        return False
    remaining = normalized
    for token in sorted(set(tokens) | set(REPLY_FILLERS), key=len, reverse=True):
        remaining = remaining.replace(token, "")
    return remaining == ""


def is_confirm(text: str) -> bool:
    normalized = _normalize(text)
    return normalized in CONFIRM_INPUTS or _matches_short_reply(
        text, CONFIRM_TOKENS
    )


def is_cancel(text: str) -> bool:
    normalized = _normalize(text)
    # “不要取消 / 不用取消”表达的是否定取消，不能当成取消
    if any(
        phrase in normalized
        for phrase in ("不要取消", "不用取消", "别取消", "不取消")
    ):
        return False
    return normalized in CANCEL_INPUTS or _matches_short_reply(text, CANCEL_TOKENS)


def is_edit(text: str) -> bool:
    return _normalize(text) in EDIT_INPUTS


def student_name(session, student_id: int | None) -> str:
    """课程所属学员名，个人事件没有学员。"""
    if student_id is None:
        return "个人事件"
    student = session.get(Student, student_id)
    return student.name if student else f"学员 {student_id}"


def _notify_change(
    session,
    coach_id: int,
    lesson_id: int,
    kind: str,
    reason: str | None = None,
    collected: dict | None = None,
) -> str:
    """改课/取消后自动通知；失败不阻断已完成的写操作。

    只回一句话，回执链接不进对话正文——它随短信卡一起显示，
    正文再贴一遍反而重复，还容易被模型改写。
    """
    try:
        result = notify_lesson_change(
            session, coach_id, lesson_id, kind=kind, reason=reason
        )
    except Exception as exc:
        return f"，通知发送失败：{exc}"
    if collected is not None:
        collected["notifications"] = [result]
    if result.get("delivery_status") == "sent":
        return "，已通知学员"
    return "，通知发送失败，已记录，可在通知记录中重试"


def _sent_count(items: list[dict]) -> int:
    return sum(1 for item in items if item.get("delivery_status") == "sent")


def _notify_new_lesson(session, coach_id: int, lesson, collected: dict | None) -> str:
    """加课后立刻发通知；回执链接走短信卡，不进回复正文。"""
    try:
        results = send_notifications(session, coach_id, [lesson.id])
    except Exception as exc:
        return f"，短信通知发送失败：{exc}"
    if collected is not None and results:
        collected["notifications"] = results
    if _sent_count(results):
        return "，已发短信通知学员"
    errors = [item.get("error") for item in results if item.get("error")]
    reason = errors[0] if errors else "未知原因"
    return f"，短信未发出（{reason}）"


def execute_action(
    action: dict, coach_id: int, collected: dict | None = None
) -> str:
    """执行已确认的动作，返回给教练看的执行结果。

    collected 用于把结构化结果（如本次发送的短信）回传给对话接口，
    默认不传，保持原有调用方式不变。
    """
    kind = action.get("type")
    args = action.get("args") or {}
    session = SessionLocal()
    try:
        if kind == "create_student":
            student = create_student(session, coach_id, **args)
            # 建档后顺手补坐标，失败不影响建档结果（排课前再补）
            point = None
            try:
                from app.integrations.map import get_map_provider

                point = get_map_provider().geocode(student.address)
            except Exception:
                point = None
            if point is not None:
                student.lng, student.lat = point.lng, point.lat
                session.commit()
            tail = "，坐标已补全" if point else "，坐标未解析成功，排课前需要补地址"
            return f"已建档：{student.name}，购买 {student.purchased_minutes} 分钟（学员 id {student.id}）{tail}"

        if kind == "update_student":
            student_id = int(args["student_id"])
            student = session.get(Student, student_id)
            if student is None or student.coach_id != coach_id:
                return "执行失败：学员不存在，本次没有写入。"
            fields = {key: value for key, value in args.items() if key != "student_id"}
            student = update_student(session, student_id, **fields)

            tail = ""
            if "address" in fields:
                point = None
                try:
                    from app.integrations.map import get_map_provider

                    point = get_map_provider().geocode(student.address)
                except Exception:
                    point = None
                if point is not None:
                    student.lng, student.lat = point.lng, point.lat
                    session.commit()
                    tail = "，坐标已更新"
                else:
                    tail = "，坐标未解析成功，排课前需要补地址"

            return f"已更新学员资料：{student.name}{tail}"

        if kind == "change_student_status":
            student_id = int(args["student_id"])
            try:
                target = StudentStatus(args["status"])
            except ValueError:
                return "执行失败：状态不合法，本次没有写入。"

            student = session.get(Student, student_id)
            if student is None or student.coach_id != coach_id:
                return "执行失败：学员不存在，本次没有写入。"
            before = student.status
            student = change_status(session, student_id, target)
            return (
                f"已更新：{student.name} 的状态从 "
                f"{STATUS_LABELS.get(before, before.value)} 改为 "
                f"{STATUS_LABELS.get(student.status, student.status.value)}"
            )

        if kind == "create_lesson":
            student = session.get(Student, int(args["student_id"]))
            if student is None or student.coach_id != coach_id:
                return "执行失败：学员不存在，本次没有写入。"
            lesson = create_lesson(
                session,
                coach_id,
                args["student_id"],
                date.fromisoformat(args["date"]),
                time.fromisoformat(args["start_time"]),
                int(args["duration_minutes"]),
                course_type=args.get("course_type"),
            )
            notice = _notify_new_lesson(session, coach_id, lesson, collected)
            return (
                f"已加课：{student_name(session, lesson.student_id)} "
                f"{lesson.date} {lesson.start_time:%H:%M}-{lesson.end_time:%H:%M}"
                f"（课程 id {lesson.id}，状态待确认）{notice}"
            )

        if kind == "update_lesson":
            lesson_id = int(args["lesson_id"])
            before = session.get(Lesson, lesson_id)
            if before is None or before.coach_id != coach_id:
                return "执行失败：课程不存在，本次没有写入。"
            was_confirmed = before.status == LessonStatus.CONFIRMED

            fields = {}
            if args.get("date"):
                fields["date"] = date.fromisoformat(args["date"])
            if args.get("start_time"):
                fields["start_time"] = time.fromisoformat(args["start_time"])
            if args.get("duration_minutes"):
                fields["duration_minutes"] = int(args["duration_minutes"])
            if args.get("address"):
                fields["address"] = args["address"]
            if "course_type" in args:
                fields["course_type"] = args["course_type"] or ""
            lesson = update_lesson(session, lesson_id, **fields)

            notice = (
                _notify_change(session, coach_id, lesson.id, "updated", collected=collected)
                if was_confirmed
                else ""
            )
            return (
                f"已改课：{student_name(session, lesson.student_id)} "
                f"{lesson.date} {lesson.start_time:%H:%M}-{lesson.end_time:%H:%M}"
                f"（课程 id {lesson.id}，已退回待确认）{notice}"
            )

        if kind == "cancel_lesson":
            lesson_id = int(args["lesson_id"])
            before = session.get(Lesson, lesson_id)
            if before is None or before.coach_id != coach_id:
                return "执行失败：课程不存在，本次没有写入。"
            was_confirmed = before.status == LessonStatus.CONFIRMED

            lesson = cancel_lesson(session, lesson_id, args.get("reason"))
            notice = (
                _notify_change(
                    session,
                    coach_id,
                    lesson.id,
                    "cancelled",
                    args.get("reason"),
                    collected=collected,
                )
                if was_confirmed
                else ""
            )
            return (
                f"已取消：{student_name(session, lesson.student_id)} "
                f"{lesson.date} {lesson.start_time:%H:%M} 的课（课程 id {lesson.id}）{notice}"
            )

        if kind == "create_event":
            event = create_event(
                session,
                coach_id,
                date.fromisoformat(args["date"]),
                time.fromisoformat(args["start_time"]),
                int(args["duration_minutes"]),
                args.get("title") or "个人行程",
            )
            return (
                f"已添加个人行程：{event.date} "
                f"{event.start_time:%H:%M}-{event.end_time:%H:%M}"
                f"（{event_title(event)}）"
            )

        if kind == "update_event":
            existing = session.get(Lesson, int(args["lesson_id"]))
            if (
                existing is None
                or existing.coach_id != coach_id
                or existing.type != LessonType.EVENT
            ):
                return "执行失败：个人行程不存在，本次没有写入。"
            fields = {}
            if args.get("date"):
                fields["date"] = date.fromisoformat(args["date"])
            if args.get("start_time"):
                fields["start_time"] = time.fromisoformat(args["start_time"])
            if args.get("duration_minutes"):
                fields["duration_minutes"] = int(args["duration_minutes"])
            if args.get("title"):
                fields["title"] = args["title"]
            event = update_event(session, int(args["lesson_id"]), **fields)
            return (
                f"已修改个人行程：{event.date} "
                f"{event.start_time:%H:%M}-{event.end_time:%H:%M}"
                f"（{event_title(event)}）"
            )

        if kind == "cancel_event":
            existing = session.get(Lesson, int(args["lesson_id"]))
            if (
                existing is None
                or existing.coach_id != coach_id
                or existing.type != LessonType.EVENT
            ):
                return "执行失败：个人行程不存在，本次没有写入。"
            event = cancel_lesson(
                session, int(args["lesson_id"]), args.get("reason")
            )
            return (
                f"已取消个人行程：{event.date} "
                f"{event.start_time:%H:%M}-{event.end_time:%H:%M}"
                f"（{event_title(event)}）"
            )

        if kind == "delete_lesson":
            lesson_id = int(args["lesson_id"])
            lesson = session.get(Lesson, lesson_id)
            if lesson is None or lesson.coach_id != coach_id:
                return "执行失败：记录不存在，本次没有删除。"
            label = (
                f"个人行程「{event_title(lesson)}」"
                if lesson.type == LessonType.EVENT
                else f"{student_name(session, lesson.student_id)} {lesson.date} "
                f"{lesson.start_time:%H:%M} 的课"
            )
            delete_lesson(session, lesson_id)
            return f"已删除：{label}"

        if kind == "apply_schedule":
            schedule_id = int(args["schedule_id"])
            schedule = session.get(Schedule, schedule_id)
            if schedule is None or schedule.coach_id != coach_id:
                return "执行失败：排课任务不存在，本次没有写入。"
            schedule = confirm_schedule(session, schedule_id)
            lessons = apply_schedule(session, schedule_id)
            commute = (schedule.result or {}).get("total_commute_minutes", 0)
            sent_notifications: list[dict] = []
            try:
                notifications = send_notifications(
                    session, coach_id, [lesson.id for lesson in lessons]
                )
                sent_notifications = notifications
                sent = sum(
                    1
                    for item in notifications
                    if item.get("delivery_status") == "sent"
                )
                notice = f"，已自动发送 {sent} 条通知"
                if sent < len(notifications):
                    notice += f"，{len(notifications) - sent} 条失败"
            except Exception:
                notice = "，通知发送失败，可在排课页重试"
            if collected is not None:
                # 把短信正文与回执链接一并带回对话，方便教练核对学员会看到什么
                collected["schedule_id"] = schedule_id
                collected["notifications"] = sent_notifications
            return (
                f"排课已落库：共 {len(lessons)} 节课，总通勤约 {commute} 分钟"
                f"（排课任务 id {schedule_id}）{notice}。"
            )

        return f"未知操作：{kind}"
    except ServiceError as exc:
        return f"执行失败：{exc.message}，本次没有写入。"
    finally:
        session.close()
