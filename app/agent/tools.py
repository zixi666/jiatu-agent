"""Agent 工具：只读查询 + 写操作预览（Day 5）。

工具用 InjectedState 拿 coach_id，模型不能自己指定，避免越权查别人数据；
每个工具自己开/关 session，不把长连接挂在对话状态里。
写操作只生成 pending_action，确认后由 actions.execute_action 落库。
"""

import datetime as dt
import json
from typing import Annotated

from langchain_core.tools import tool
from langchain_core.utils.function_calling import convert_to_openai_tool
from langgraph.prebuilt import InjectedState

from app.agent.actions import student_name
from app.db.base import SessionLocal
from app.db.models import (
    Lesson,
    LessonStatus,
    LessonType,
    Notification,
    Student,
    StudentStatus,
)
from app.services.conflict_service import VALID_DURATIONS, check_lesson_conflict
from app.services.lesson_service import (
    check_event_conflict,
    event_title,
    list_lessons as query_lessons,
)
from app.services.scheduling_service import create_schedule
from app.services.student_service import (
    ALLOWED_STATUS_FLOW,
    PHONE_PATTERN,
    ServiceError,
    remaining_minutes,
    search_students,
)

# 学员状态中英文别名，模型传中文也能识别
STATUS_ALIASES = {
    "active": StudentStatus.ACTIVE,
    "活跃": StudentStatus.ACTIVE,
    "启用": StudentStatus.ACTIVE,
    "paused": StudentStatus.PAUSED,
    "暂停": StudentStatus.PAUSED,
    "graduated": StudentStatus.GRADUATED,
    "已毕业": StudentStatus.GRADUATED,
    "毕业": StudentStatus.GRADUATED,
}
STATUS_LABELS = {
    StudentStatus.ACTIVE: "活跃",
    StudentStatus.PAUSED: "暂停",
    StudentStatus.GRADUATED: "已毕业",
    StudentStatus.DELETED: "已删除",
}


def _parse_status(value: str | None) -> StudentStatus | None:
    if not value:
        return None
    return STATUS_ALIASES.get(value.strip().lower()) or STATUS_ALIASES.get(value.strip())


LESSON_STATUS_ALIASES = {
    "pending": LessonStatus.PENDING,
    "待确认": LessonStatus.PENDING,
    "confirmed": LessonStatus.CONFIRMED,
    "已确认": LessonStatus.CONFIRMED,
    "completed": LessonStatus.COMPLETED,
    "已完成": LessonStatus.COMPLETED,
    "cancelled": LessonStatus.CANCELLED,
    "canceled": LessonStatus.CANCELLED,
    "已取消": LessonStatus.CANCELLED,
}


def _parse_lesson_status(value: str | None) -> LessonStatus | None:
    if not value:
        return None
    return (
        LESSON_STATUS_ALIASES.get(value.strip().lower())
        or LESSON_STATUS_ALIASES.get(value.strip())
    )


def _ok(data) -> str:
    return json.dumps({"ok": True, "data": data}, ensure_ascii=False)


def _error(code: str, message: str) -> str:
    return json.dumps({"ok": False, "code": code, "message": message}, ensure_ascii=False)


def _pending(action: dict, extra: dict | None = None) -> str:
    """统一的待确认返回格式，graph 靠 pending_action 字段识别。"""
    payload = {
        "ok": True,
        "pending_action": action,
        "message": f"待确认：{action['summary']}。教练确认后才会写入。",
    }
    if extra is not None:
        payload["data"] = extra
    return json.dumps(payload, ensure_ascii=False)


def _student_brief(student) -> dict:
    return {
        "id": student.id,
        "name": student.name,
        "phone": student.phone,
        "status": student.status.value,
        "remaining_minutes": remaining_minutes(student),
        "address": student.address,
        "time_preference": student.time_preference,
    }


def _resolve_student(session, coach_id: int, name: str):
    """姓名 → 学员；重名或查无此人时返回 (None, 错误 JSON)。"""
    matches = search_students(session, coach_id, name)
    if len(matches) > 1:
        names = "、".join(
            f"{m.name}（尾号 {m.phone[-4:] if m.phone else m.id}）" for m in matches
        )
        return None, _error("AMBIGUOUS_STUDENT", f"匹配到多位学员：{names}，请说明是哪一位")
    if not matches:
        return None, _error("STUDENT_NOT_FOUND", f"没有找到学员：{name}")
    return matches[0], None


def _owned_lesson(session, coach_id: int, lesson_id: int):
    """按 id 取课程或个人行程，并校验归属，防止跨教练读写。"""
    lesson = session.get(Lesson, lesson_id)
    if lesson is None or lesson.coach_id != coach_id:
        return None
    return lesson


@tool
def list_students(
    state: Annotated[dict, InjectedState],
    keyword: str | None = None,
    status: str | None = None,
) -> str:
    """按姓名/手机号和状态查询学员；status 可选 active、paused、graduated。"""
    parsed_status = _parse_status(status)
    if status and parsed_status is None:
        return _error("INVALID_STATUS", "状态只能是 active、paused 或 graduated")

    session = SessionLocal()
    try:
        students = search_students(
            session, state["coach_id"], keyword, status=parsed_status
        )
        return _ok([_student_brief(student) for student in students])
    except ServiceError as exc:
        return _error(exc.code, exc.message)
    finally:
        session.close()


@tool
def list_lessons(
    state: Annotated[dict, InjectedState],
    date_from: str,
    date_to: str,
    student_name: str | None = None,
    status: str | None = None,
) -> str:
    """查询日期范围内的课表；可按学员姓名、状态（pending/confirmed/completed/cancelled）过滤。"""
    try:
        start = dt.date.fromisoformat(date_from)
        end = dt.date.fromisoformat(date_to)
    except ValueError:
        return _error("INVALID_DATE", "日期格式应为 YYYY-MM-DD")

    parsed_status = _parse_lesson_status(status)
    if status and parsed_status is None:
        return _error(
            "INVALID_STATUS",
            "状态只能是 pending、confirmed、completed 或 cancelled",
        )

    session = SessionLocal()
    try:
        student_id = None
        if student_name:
            student, error = _resolve_student(session, state["coach_id"], student_name)
            if error:
                return error
            student_id = student.id

        lessons = query_lessons(
            session,
            state["coach_id"],
            start,
            end,
            student_id,
            status=parsed_status,
        )
        items = []
        for lesson in lessons:
            student = session.get(Student, lesson.student_id) if lesson.student_id else None
            items.append(
                {
                    "id": lesson.id,
                    "date": lesson.date.isoformat(),
                    "start": lesson.start_time.strftime("%H:%M"),
                    "end": lesson.end_time.strftime("%H:%M"),
                    "student_name": student.name if student else None,
                    "type": lesson.type.value,
                    "course_type": lesson.course_type,
                    "status": lesson.status.value,
                    "address": lesson.address,
                    "note": lesson.note,
                }
            )
        return _ok(items)
    except ServiceError as exc:
        return _error(exc.code, exc.message)
    finally:
        session.close()


@tool
def preview_create_student(
    state: Annotated[dict, InjectedState],
    name: str,
    phone: str,
    address: str,
    purchased_minutes: int,
    time_preference: str | None = None,
) -> str:
    """预览新建学员（不写库）。必填：姓名、手机号、地址、购买课时。
    手机号用于联系和发送课程通知；购买课时单位是分钟，例如 600。
    """
    cleaned_phone = (phone or "").strip().replace(" ", "").replace("-", "")
    if not PHONE_PATTERN.match(cleaned_phone):
        return _error("INVALID_PHONE", "手机号格式不正确，应为 11 位大陆号码")

    action = {
        "type": "create_student",
        "args": {
            "name": name,
            "phone": cleaned_phone,
            "address": address,
            "purchased_minutes": int(purchased_minutes),
            "time_preference": time_preference,
        },
        "summary": f"新建学员 {name}（{cleaned_phone}），购买 {purchased_minutes} 分钟",
    }
    return _pending(action)


@tool
def preview_update_student(
    state: Annotated[dict, InjectedState],
    student_name: str,
    new_name: str | None = None,
    phone: str | None = None,
    address: str | None = None,
    time_preference: str | None = None,
) -> str:
    """预览修改学员资料（不写库），只传需要修改的字段。"""
    session = SessionLocal()
    try:
        student, error = _resolve_student(session, state["coach_id"], student_name)
        if error:
            return error

        fields: dict = {}
        changes: list[str] = []

        if new_name is not None:
            name = new_name.strip()
            if not name:
                return _error("INVALID_NAME", "姓名不能为空")
            fields["name"] = name
            changes.append(f"姓名→{name}")

        if phone is not None:
            cleaned = phone.strip().replace(" ", "").replace("-", "")
            if not PHONE_PATTERN.match(cleaned):
                return _error("INVALID_PHONE", "手机号格式不正确，应为 11 位大陆号码")
            duplicate = (
                session.query(Student)
                .filter(
                    Student.coach_id == state["coach_id"],
                    Student.phone == cleaned,
                    Student.id != student.id,
                )
                .first()
            )
            if duplicate is not None:
                return _error(
                    "PHONE_EXISTS", f"该手机号已存在学员：{duplicate.name}"
                )
            fields["phone"] = cleaned
            changes.append(f"手机号→{cleaned}")

        if address is not None:
            cleaned_address = address.strip()
            if not cleaned_address:
                return _error("INVALID_ADDRESS", "地址不能为空")
            fields["address"] = cleaned_address
            changes.append(f"地址→{cleaned_address}")

        if time_preference is not None:
            fields["time_preference"] = time_preference.strip() or None
            changes.append(f"时间偏好→{time_preference.strip() or '清空'}")

        if not fields:
            return _error("EMPTY_UPDATE", "没有要修改的字段")

        return _pending(
            {
                "type": "update_student",
                "args": {"student_id": student.id, **fields},
                "summary": f"修改 {student.name}：" + "；".join(changes),
            }
        )
    finally:
        session.close()


@tool
def preview_change_student_status(
    state: Annotated[dict, InjectedState],
    student_name: str,
    status: str,
) -> str:
    """预览学员状态变更（不写库），status 支持 active/paused/graduated。"""
    target = _parse_status(status)
    if target is None or target == StudentStatus.DELETED:
        return _error(
            "INVALID_STATUS", "状态只能是 active（活跃）、paused（暂停）或 graduated（已毕业）"
        )

    session = SessionLocal()
    try:
        student, error = _resolve_student(session, state["coach_id"], student_name)
        if error:
            return error

        if target not in ALLOWED_STATUS_FLOW[student.status]:
            return _error(
                "INVALID_STATUS_FLOW",
                f"学员当前状态为 {STATUS_LABELS.get(student.status, student.status.value)}，"
                "不能变更为该状态",
            )

        return _pending(
            {
                "type": "change_student_status",
                "args": {"student_id": student.id, "status": target.value},
                "summary": (
                    f"把 {student.name} 的状态从 "
                    f"{STATUS_LABELS.get(student.status, student.status.value)} "
                    f"改为 {STATUS_LABELS[target]}"
                ),
            }
        )
    finally:
        session.close()


@tool
def preview_create_lesson(
    state: Annotated[dict, InjectedState],
    student_name: str,
    date: str,
    start_time: str,
    duration_minutes: int,
    course_type: str | None = None,
) -> str:
    """预览加课（不写库）。日期 YYYY-MM-DD，时间 HH:MM，时长只能是 60/90/120。"""
    try:
        day = dt.date.fromisoformat(date)
        start = dt.time.fromisoformat(start_time)
    except ValueError:
        return _error("INVALID_DATETIME", "日期用 YYYY-MM-DD，时间用 HH:MM")
    if duration_minutes not in VALID_DURATIONS:
        return _error("INVALID_DURATION", "课程时长只能是 60、90 或 120 分钟")
    clean_course_type = (course_type or "").strip()
    if len(clean_course_type) > 20:
        return _error("INVALID_COURSE_TYPE", "课型最多 20 个字符")

    session = SessionLocal()
    try:
        student, error = _resolve_student(session, state["coach_id"], student_name)
        if error:
            return error
        # 预览阶段就跑一次冲突校验，问题在这里暴露，而不是确认后才失败
        check_lesson_conflict(
            session, state["coach_id"], student.id, day, start, duration_minutes
        )
        end = start.hour * 60 + start.minute + duration_minutes
        action = {
            "type": "create_lesson",
            "args": {
                "student_id": student.id,
                "date": day.isoformat(),
                "start_time": start.strftime("%H:%M"),
                "duration_minutes": duration_minutes,
                **({"course_type": clean_course_type} if clean_course_type else {}),
            },
            "summary": (
                f"给 {student.name} 在 {day.isoformat()} "
                f"{start:%H:%M}-{end // 60:02d}:{end % 60:02d} 加一节 {duration_minutes} 分钟的课"
                + (f"（{clean_course_type}）" if clean_course_type else "")
            ),
        }
        return _pending(action)
    except ServiceError as exc:
        return _error(exc.code, exc.message)
    finally:
        session.close()


@tool
def preview_update_lesson(
    state: Annotated[dict, InjectedState],
    lesson_id: int,
    date: str | None = None,
    start_time: str | None = None,
    duration_minutes: int | None = None,
    address: str | None = None,
    course_type: str | None = None,
) -> str:
    """预览改课（不写库），只传需要修改的字段。日期 YYYY-MM-DD，时间 HH:MM。

    address 可改上课地点，course_type 可改课型（如常规课/体验课）。
    """
    if duration_minutes is not None and duration_minutes not in VALID_DURATIONS:
        return _error("INVALID_DURATION", "课程时长只能是 60、90 或 120 分钟")

    session = SessionLocal()
    try:
        lesson = _owned_lesson(session, state["coach_id"], lesson_id)
        if lesson is None:
            return _error("LESSON_NOT_FOUND", f"课程 {lesson_id} 不存在")
        if lesson.status not in (LessonStatus.PENDING, LessonStatus.CONFIRMED):
            return _error("LESSON_NOT_EDITABLE", f"课程状态为 {lesson.status.value}，不能修改")
        if lesson.student_id is None:
            return _error(
                "LESSON_NOT_EDITABLE", "个人行程请使用 preview_update_event 修改"
            )

        new_date = dt.date.fromisoformat(date) if date else lesson.date
        new_start = dt.time.fromisoformat(start_time) if start_time else lesson.start_time
        new_duration = duration_minutes or lesson.duration_minutes
        end_minutes = new_start.hour * 60 + new_start.minute + new_duration
        time_changed = (
            new_date != lesson.date
            or new_start != lesson.start_time
            or new_duration != lesson.duration_minutes
        )

        new_address = (address or "").strip() if address is not None else None
        if address is not None and not new_address:
            return _error("INVALID_ADDRESS", "地址不能为空")
        address_changed = (
            new_address is not None and new_address != (lesson.address or "")
        )
        new_point = None
        if address_changed:
            try:
                from app.integrations.map import get_map_provider

                new_point = get_map_provider().geocode(new_address)
            except Exception:
                new_point = None
            if new_point is None:
                return _error(
                    "ADDRESS_NOT_RESOLVED", "地址解析失败，请填写更完整的上课地址"
                )

        clean_course_type = None
        if course_type is not None:
            clean_course_type = course_type.strip()
            if len(clean_course_type) > 20:
                return _error("INVALID_COURSE_TYPE", "课型最多 20 个字符")

        # 只改课型/备注不需要重新算通勤；时间或地点变了才预校验
        if time_changed or address_changed:
            target_point = new_point
            if (
                target_point is None
                and lesson.lng is not None
                and lesson.lat is not None
            ):
                from app.integrations.map.base import GeoPoint

                target_point = GeoPoint(float(lesson.lng), float(lesson.lat))
            check_lesson_conflict(
                session,
                state["coach_id"],
                lesson.student_id,
                new_date,
                new_start,
                new_duration,
                exclude_lesson_id=lesson.id,
                point=target_point,
            )

        args = {"lesson_id": lesson.id}
        if time_changed:
            args.update(
                {
                    "date": new_date.isoformat(),
                    "start_time": new_start.strftime("%H:%M"),
                    "duration_minutes": new_duration,
                }
            )
        if address_changed:
            args["address"] = new_address
        if course_type is not None:
            args["course_type"] = clean_course_type

        summary = (
            f"把 {student_name(session, lesson.student_id)} 的课从 "
            f"{lesson.date} {lesson.start_time:%H:%M} 改为 "
            f"{new_date} {new_start:%H:%M}-{end_minutes // 60:02d}:{end_minutes % 60:02d}"
        )
        if address_changed:
            summary += f"，地址改为 {new_address}"
        if course_type is not None:
            summary += (
                f"，课型改为 {clean_course_type}"
                if clean_course_type
                else "，清空课型"
            )

        return _pending(
            {
                "type": "update_lesson",
                "args": args,
                "summary": summary,
            }
        )
    except ServiceError as exc:
        return _error(exc.code, exc.message)
    except ValueError:
        return _error("INVALID_DATETIME", "日期用 YYYY-MM-DD，时间用 HH:MM")
    finally:
        session.close()


@tool
def preview_cancel_lesson(
    state: Annotated[dict, InjectedState],
    lesson_id: int,
    reason: str | None = None,
) -> str:
    """预览取消课程（不写库），需要教练确认后才执行。"""
    session = SessionLocal()
    try:
        lesson = _owned_lesson(session, state["coach_id"], lesson_id)
        if lesson is None:
            return _error("LESSON_NOT_FOUND", f"课程 {lesson_id} 不存在")
        if lesson.status == LessonStatus.COMPLETED:
            return _error("LESSON_COMPLETED", "已完成的课请用撤销完成，取消不会扣回课时")
        if lesson.status == LessonStatus.CANCELLED:
            return _error("LESSON_CANCELLED", "课程已经取消")

        # 个人行程和课程共用 lessons 表，取消时返回不同的动作类型，便于文案区分
        if lesson.type == LessonType.EVENT:
            action = {
                "type": "cancel_event",
                "args": {"lesson_id": lesson.id, "reason": reason},
                "summary": (
                    f"取消个人行程「{event_title(lesson)}」"
                    f"{lesson.date} {lesson.start_time:%H:%M}-{lesson.end_time:%H:%M}"
                ),
            }
            return _pending(action)

        action = {
            "type": "cancel_lesson",
            "args": {"lesson_id": lesson.id, "reason": reason},
            "summary": (
                f"取消 {student_name(session, lesson.student_id)} "
                f"{lesson.date} {lesson.start_time:%H:%M} 的课"
            ),
        }
        return _pending(action)
    finally:
        session.close()


@tool
def preview_create_event(
    state: Annotated[dict, InjectedState],
    date: str,
    start_time: str,
    duration_minutes: int,
    title: str,
) -> str:
    """预览新增个人行程（不写库）。日期 YYYY-MM-DD，时间 HH:MM，时长按 30 分钟递增。"""
    try:
        day = dt.date.fromisoformat(date)
        start = dt.time.fromisoformat(start_time)
    except ValueError:
        return _error("INVALID_DATETIME", "日期用 YYYY-MM-DD，时间用 HH:MM")

    clean_title = (title or "").strip()
    if not clean_title:
        return _error("INVALID_EVENT_TITLE", "请说明是什么个人行程")

    session = SessionLocal()
    try:
        check_event_conflict(
            session, state["coach_id"], day, start, int(duration_minutes)
        )
        end = start.hour * 60 + start.minute + int(duration_minutes)
        return _pending(
            {
                "type": "create_event",
                "args": {
                    "date": day.isoformat(),
                    "start_time": start.strftime("%H:%M"),
                    "duration_minutes": int(duration_minutes),
                    "title": clean_title,
                },
                "summary": (
                    f"添加个人行程：{day.isoformat()} "
                    f"{start:%H:%M}-{end // 60:02d}:{end % 60:02d} {clean_title}"
                ),
            }
        )
    except ServiceError as exc:
        return _error(exc.code, exc.message)
    finally:
        session.close()


@tool
def preview_update_event(
    state: Annotated[dict, InjectedState],
    lesson_id: int,
    date: str | None = None,
    start_time: str | None = None,
    duration_minutes: int | None = None,
    title: str | None = None,
) -> str:
    """预览修改个人行程（不写库），只传需要修改的字段。"""
    session = SessionLocal()
    try:
        lesson = _owned_lesson(session, state["coach_id"], lesson_id)
        if lesson is None or lesson.type != LessonType.EVENT:
            return _error("EVENT_NOT_FOUND", f"个人行程 {lesson_id} 不存在")

        try:
            new_date = dt.date.fromisoformat(date) if date else lesson.date
            new_start = dt.time.fromisoformat(start_time) if start_time else lesson.start_time
        except ValueError:
            return _error("INVALID_DATETIME", "日期用 YYYY-MM-DD，时间用 HH:MM")

        new_duration = duration_minutes or lesson.duration_minutes
        new_title = title.strip() if title is not None else event_title(lesson)
        check_event_conflict(
            session,
            state["coach_id"],
            new_date,
            new_start,
            new_duration,
            exclude_lesson_id=lesson.id,
        )
        end = new_start.hour * 60 + new_start.minute + new_duration
        return _pending(
            {
                "type": "update_event",
                "args": {
                    "lesson_id": lesson.id,
                    **({"date": new_date.isoformat()} if date else {}),
                    **({"start_time": new_start.strftime("%H:%M")} if start_time else {}),
                    **({"duration_minutes": new_duration} if duration_minutes else {}),
                    **({"title": new_title} if title is not None else {}),
                },
                "summary": (
                    f"把个人行程「{event_title(lesson)}」改为 "
                    f"{new_date.isoformat()} {new_start:%H:%M}-"
                    f"{end // 60:02d}:{end % 60:02d} {new_title}"
                ),
            }
        )
    except ServiceError as exc:
        return _error(exc.code, exc.message)
    finally:
        session.close()


@tool
def preview_cancel_event(
    state: Annotated[dict, InjectedState],
    lesson_id: int,
    reason: str | None = None,
) -> str:
    """预览取消个人行程（不写库），需要教练确认后才执行。"""
    session = SessionLocal()
    try:
        lesson = _owned_lesson(session, state["coach_id"], lesson_id)
        if lesson is None or lesson.type != LessonType.EVENT:
            return _error("EVENT_NOT_FOUND", f"个人行程 {lesson_id} 不存在")
        if lesson.status == LessonStatus.CANCELLED:
            return _error("EVENT_CANCELLED", "个人行程已经取消")
        return _pending(
            {
                "type": "cancel_event",
                "args": {"lesson_id": lesson.id, "reason": reason},
                "summary": (
                    f"取消个人行程「{event_title(lesson)}」"
                    f"{lesson.date} {lesson.start_time:%H:%M}-{lesson.end_time:%H:%M}"
                ),
            }
        )
    finally:
        session.close()


@tool
def preview_delete_lesson(
    state: Annotated[dict, InjectedState],
    lesson_id: int,
) -> str:
    """预览删除课程或个人行程（不写库）；已完成或已有通知记录时不能删除。"""
    session = SessionLocal()
    try:
        lesson = _owned_lesson(session, state["coach_id"], lesson_id)
        if lesson is None:
            return _error("LESSON_NOT_FOUND", f"记录 {lesson_id} 不存在")
        if lesson.status == LessonStatus.COMPLETED:
            return _error("LESSON_COMPLETED", "已完成的课请先撤销完成，再删除")
        if lesson.status == LessonStatus.CONFIRMED:
            return _error("LESSON_CONFIRMED", "已确认课程请改用取消，取消会通知学员")
        if (
            session.query(Notification.id)
            .filter(Notification.lesson_id == lesson.id)
            .first()
            is not None
        ):
            return _error(
                "LESSON_HAS_NOTIFICATION",
                "该课程已有通知记录，请改用取消课程，保留发送与回执留痕",
            )

        if lesson.type == LessonType.EVENT:
            summary = (
                f"删除个人行程「{event_title(lesson)}」"
                f"{lesson.date} {lesson.start_time:%H:%M}-{lesson.end_time:%H:%M}"
            )
        else:
            summary = (
                f"删除 {student_name(session, lesson.student_id)} "
                f"{lesson.date} {lesson.start_time:%H:%M} 的课"
            )
        return _pending(
            {
                "type": "delete_lesson",
                "args": {"lesson_id": lesson.id},
                "summary": summary,
            }
        )
    finally:
        session.close()


@tool
def preview_plan_schedule(
    state: Annotated[dict, InjectedState],
    student_names: list[str],
    date_from: str,
    date_to: str,
    duration_minutes: int = 60,
    sessions_per_week: int = 1,
    lunch_start: str | None = None,
    lunch_end: str | None = None,
) -> str:
    """预览排课：求解后保存草稿，不写入课程。

    Args:
        student_names: 参与排课的学员姓名列表。
        date_from: 开始日期，格式 YYYY-MM-DD。
        date_to: 结束日期，格式 YYYY-MM-DD。
        duration_minutes: 每节时长，只能是 60、90、120。
        sessions_per_week: 每周上课次数。每天一节填 7，隔天一次约填 3，每周一次填 1。
        lunch_start: 午休开始时间 HH:MM，可选。
        lunch_end: 午休结束时间 HH:MM，可选。
    """
    try:
        start_day = dt.date.fromisoformat(date_from)
        end_day = dt.date.fromisoformat(date_to)
        lunch = (
            dt.time.fromisoformat(lunch_start) if lunch_start else None,
            dt.time.fromisoformat(lunch_end) if lunch_end else None,
        )
    except ValueError:
        return _error("INVALID_DATETIME", "日期用 YYYY-MM-DD，午餐时间用 HH:MM")

    if not student_names:
        return _error("EMPTY_PLANS", "至少选择一位学员")
    if duration_minutes not in VALID_DURATIONS:
        return _error("INVALID_DURATION", "课程时长只能是 60、90 或 120 分钟")

    session = SessionLocal()
    try:
        plans, seen = [], set()
        for name in student_names:
            student, error = _resolve_student(session, state["coach_id"], name)
            if error:
                return error
            if student.id in seen:
                continue
            seen.add(student.id)
            plans.append(
                {
                    "student_id": student.id,
                    "duration_minutes": duration_minutes,
                    "sessions_per_week": sessions_per_week,
                }
            )

        schedule = create_schedule(
            session,
            state["coach_id"],
            start_day,
            end_day,
            plans,
            lunch_start=lunch[0],
            lunch_end=lunch[1],
            time_limit_seconds=20,  # 对话场景控制等待，默认 30 秒偏长
        )
        result = schedule.result or {}
        if not result.get("solved"):
            blocked = "、".join(
                item["student_name"] for item in result.get("blocked_students", [])
            )
            return _error(
                "SCHEDULE_INFEASIBLE",
                f"{result.get('message', '排课无解')}；排不进：{blocked}",
            )

        action = {
            "type": "apply_schedule",
            "args": {"schedule_id": schedule.id},
            "summary": (
                f"排课方案 {date_from}~{date_to}：{len(plans)} 位学员，"
                f"{result['total_lessons']} 节，总通勤约 {result['total_commute_minutes']} 分钟"
            ),
        }
        # days 一并返回，模型可以按天复述，教练确认前就能看到完整方案
        return _pending(action, extra={"days": result.get("days", [])})
    except ServiceError as exc:
        return _error(exc.code, exc.message)
    finally:
        session.close()


READ_TOOLS = [list_students, list_lessons]
WRITE_TOOLS = [
    preview_create_student,
    preview_update_student,
    preview_change_student_status,
    preview_create_lesson,
    preview_update_lesson,
    preview_cancel_lesson,
    preview_create_event,
    preview_update_event,
    preview_cancel_event,
    preview_delete_lesson,
    preview_plan_schedule,
]
ALL_TOOLS = [*READ_TOOLS, *WRITE_TOOLS]

# 工具定义只写一次，schema 自动生成，避免手写参数和实现不一致
TOOL_SCHEMAS = [convert_to_openai_tool(item) for item in ALL_TOOLS]
