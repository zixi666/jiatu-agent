"""排课服务：把排课需求翻译成 CP-SAT 模型，求解出排课方案并暂存到 schedules。

本步只负责求解与暂存，不写 lessons；确认落库在下一步 apply_schedule 实现。
"""

from __future__ import annotations

import math
import threading
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, time, timedelta
from decimal import Decimal
from time import perf_counter

from ortools.sat.python import cp_model

from app.config import get_settings
from app.db.base import SessionLocal
from app.db.models import (
    Coach,
    Lesson,
    LessonSource,
    LessonStatus,
    LessonType,
    Schedule,
    ScheduleStatus,
    Student,
    StudentStatus,
)
from app.integrations.map.base import GeoPoint, MapProvider
from app.services.conflict_service import VALID_DURATIONS, check_lesson_conflict
from app.services.student_service import ServiceError, remaining_minutes
from app.services.time_preference import parse_time_preference

# 排课粒度固定 30 分钟，与 conflict_service 的重叠判断保持一致
SLOT_MINUTES = 30
DEFAULT_TIME_LIMIT_SECONDS = 30
# 坐标缺失时不再按 0 分钟处理，否则会把个人行程当成瞬移点
UNKNOWN_TRAVEL_MINUTES = 30
# 无解诊断的时间预算，避免为了解释原因把后台任务拖太久
DIAGNOSIS_TIME_LIMIT_SECONDS = 1
DIAGNOSIS_BUDGET_SECONDS = 8

# 目标函数各项权重（统一折算成「分钟」）
# 真实路线通勤：出发地→首节、相邻两节、末节→出发地，均按驾车分钟计费
PAIR_WEIGHT = 1
# 每往后挪一格开始时间扣 1 分，轻微倾向早开始
SLOT_WEIGHT = 1
# 软性时间偏好：每违反一项扣 10 分，低于通勤权重但足以压过“早开始”倾向
SOFT_WEIGHT = 10

# 异步排课后台线程池：单进程部署下使用，避免求解阻塞 HTTP 请求
_JOB_EXECUTOR = ThreadPoolExecutor(max_workers=2, thread_name_prefix="schedule-job")


def _to_minutes(value) -> int:
    """time 转成从 0 点起的分钟数。"""
    return value.hour * 60 + value.minute


def _fmt(total: int) -> str:
    """分钟数格式化成 HH:MM。"""
    return f"{total // 60:02d}:{total % 60:02d}"


def _parse_hm(value: str) -> int:
    """把 "08:30" 这类字符串转回分钟数。"""
    hour, minute = value.split(":")
    return int(hour) * 60 + int(minute)


def _soft_penalty(rules: dict, day: date, start: int, duration: int) -> int:
    """软性偏好违反项数：星期不符、早于偏好开始、晚于偏好结束各算一项。"""
    soft = (rules or {}).get("soft") or {}
    if not soft:
        return 0

    penalty = 0
    weekdays = soft.get("weekdays")
    if weekdays and day.weekday() not in weekdays:
        penalty += 1
    if soft.get("start") and start < _parse_hm(soft["start"]):
        penalty += 1
    if soft.get("end") and start + duration > _parse_hm(soft["end"]):
        penalty += 1
    return penalty


def _overlaps(a_start: int, a_end: int, b_start: int, b_end: int) -> bool:
    """半开区间 [start, end) 重叠，首尾相接不算冲突。"""
    return a_start < b_end and b_start < a_end


def _lesson_point(
    session, lesson: Lesson, event_fallback: GeoPoint | None = None
) -> GeoPoint | None:
    """已排课程的地点：课程坐标优先，其次学员地址。

    个人事件通常没有坐标，用教练出发点兜底，避免被当成零成本传送点。
    """
    if lesson.lng is not None and lesson.lat is not None:
        return GeoPoint(float(lesson.lng), float(lesson.lat))
    if lesson.student_id is not None:
        student = session.get(Student, lesson.student_id)
        if student is not None and student.lng is not None and student.lat is not None:
            return GeoPoint(float(student.lng), float(student.lat))
    if lesson.type == LessonType.EVENT and event_fallback is not None:
        return event_fallback
    return None


def _default_provider() -> MapProvider:
    """延迟导入，避免业务模块启动时就依赖地图配置。"""
    from app.integrations.map import get_map_provider

    return get_map_provider()


class _Distance:
    """驾车分钟数缓存：同一对坐标只请求一次，减少地图调用。"""

    def __init__(self, provider: MapProvider) -> None:
        self._provider = provider
        self._cache: dict[tuple[GeoPoint, GeoPoint], int] = {}

    def minutes(self, origin: GeoPoint | None, dest: GeoPoint | None) -> int:
        # 坐标缺失时给保守值，宁可多留通勤，也不要排出物理上不可能的一天
        if origin is None or dest is None:
            return UNKNOWN_TRAVEL_MINUTES
        key = (origin, dest)
        if key not in self._cache:
            seconds = self._provider.driving(origin, dest).duration_seconds
            # 向上取整：28 分 10 秒按 29 分钟算，宁可多留一分钟
            self._cache[key] = math.ceil(seconds / 60)
        return self._cache[key]


def build_requirements(
    session,
    coach_id: int,
    date_from: date,
    date_to: date,
    plans: list[dict],
    lunch_start=None,
    lunch_end=None,
) -> dict:
    """把表单参数规范化成可入库的 requirements。

    plans 每项：{"student_id": 1, "duration_minutes": 60, "sessions_per_week": 1}
    """
    coach = session.get(Coach, coach_id)
    if coach is None:
        raise ServiceError("COACH_NOT_FOUND", f"教练 {coach_id} 不存在")
    if coach.depart_lng is None or coach.depart_lat is None:
        raise ServiceError("COACH_NO_COORDINATES", "教练出发点缺少坐标，无法排课")

    if date_from < date.today():
        raise ServiceError("DATE_IN_PAST", "开始日期不能早于今天")
    days = (date_to - date_from).days + 1
    if days <= 0:
        raise ServiceError("INVALID_DATE_RANGE", "结束日期不能早于开始日期")
    if days > 31:
        raise ServiceError("DATE_RANGE_TOO_LONG", "一次最多排 31 天")

    if lunch_start is not None and lunch_end is not None:
        if _to_minutes(lunch_start) >= _to_minutes(lunch_end):
            raise ServiceError("INVALID_LUNCH_WINDOW", "午休开始时间必须早于结束时间")
    if not plans:
        raise ServiceError("EMPTY_PLANS", "至少选择一位学员")

    items, seen = [], set()
    for plan in plans:
        student_id = plan["student_id"]
        if student_id in seen:
            raise ServiceError("DUPLICATE_STUDENT", f"学员 {student_id} 在需求里重复出现")
        seen.add(student_id)

        student = session.get(Student, student_id)
        if student is None or student.coach_id != coach_id:
            raise ServiceError("STUDENT_NOT_FOUND", f"学员 {student_id} 不存在")
        if student.status != StudentStatus.ACTIVE:
            raise ServiceError(
                "STUDENT_NOT_ACTIVE", f"学员 {student.name} 当前不是 active，不能排课"
            )
        if student.lng is None or student.lat is None:
            raise ServiceError(
                "STUDENT_NO_COORDINATES", f"学员 {student.name} 缺少坐标，请先补全地址"
            )

        duration = int(plan.get("duration_minutes", 60))
        if duration not in VALID_DURATIONS:
            raise ServiceError("INVALID_DURATION", "课程时长只能是 60、90 或 120 分钟")

        per_week = int(plan.get("sessions_per_week", 1))
        if not 1 <= per_week <= 7:
            raise ServiceError("INVALID_FREQUENCY", "每周上课次数需在 1-7 之间")
        # 周期不是整周时按比例四舍五入（避免 Python 银行家舍入），至少保证 1 节
        sessions = max(1, int(per_week * days / 7 + 0.5))

        need = sessions * duration
        if remaining_minutes(student) < need:
            raise ServiceError(
                "INSUFFICIENT_MINUTES",
                f"学员 {student.name} 剩余 {remaining_minutes(student)} 分钟，"
                f"本次计划 {sessions} 节共 {need} 分钟，不够",
            )
        items.append(
            {
                "student_id": student_id,
                "duration_minutes": duration,
                "sessions": sessions,
                "sessions_per_week": per_week,
            }
        )

    return {
        "slot_minutes": SLOT_MINUTES,
        "lunch_start": _fmt(_to_minutes(lunch_start)) if lunch_start else None,
        "lunch_end": _fmt(_to_minutes(lunch_end)) if lunch_end else None,
        "students": items,
    }


class _Planner:
    """一次排课的全部模型状态：候选槽、硬约束、目标与结果整理。"""

    def __init__(self, coach, days, plans, students, existing_by_day, lunch, dist):
        self.coach = coach
        self.days = days
        self.plans = {p["student_id"]: p for p in plans}
        self.students = students
        # {日期: [(已有课程, 地点坐标)]}，取消的课在外部已过滤
        self.existing_by_day = existing_by_day
        self.lunch = lunch  # (开始分钟, 结束分钟) 或 None
        self.dist = dist
        self.depart = GeoPoint(float(coach.depart_lng), float(coach.depart_lat))
        self.points = {
            sid: GeoPoint(float(s.lng), float(s.lat)) for sid, s in students.items()
        }
        self.work_start = _to_minutes(coach.work_start)
        self.work_end = _to_minutes(coach.work_end)
        # H5：相邻两节课之间额外预留的通勤缓冲
        self.buffer = max(0, get_settings().schedule_commute_buffer_minutes)
        # 优先用建档时解析好的规则；老数据回退到现场解析原话
        self.time_rules = {
            sid: (student.time_rules or parse_time_preference(student.time_preference))
            or {}
            for sid, student in students.items()
        }

    def _fixed_minutes(self, day: date) -> int:
        """当天已有教学课占用的分钟数（个人事件不占授课额度）。"""
        return sum(
            lesson.duration_minutes
            for lesson, _ in self.existing_by_day.get(day, [])
            if lesson.type == LessonType.LESSON
        )

    def _fits(self, point, start: int, end: int, fixed) -> bool:
        """候选课与当天已有安排是否相容：不重叠，且前后两段通勤都够。

        这里精确取「最近前驱 / 最近后继」：只要与紧邻的已有课程或出发地
        之间的通勤够，就认为可行；候选之间的通勤由求解模型统一约束。
        """
        prev_end = next_start = None
        prev_point = next_point = None
        for lesson, lesson_point in fixed:
            lesson_start = _to_minutes(lesson.start_time)
            lesson_end = _to_minutes(lesson.end_time)
            if _overlaps(start, end, lesson_start, lesson_end):
                return False
            if lesson_end <= start and (prev_end is None or lesson_end > prev_end):
                prev_end, prev_point = lesson_end, lesson_point
            if lesson_start >= end and (next_start is None or lesson_start < next_start):
                next_start, next_point = lesson_start, lesson_point

        # 前一段：上一节（或出发地）→ 本节
        if prev_end is None:
            if start - self.work_start < self.dist.minutes(self.depart, point):
                return False
        elif start - prev_end < self.dist.minutes(prev_point, point) + self.buffer:
            return False

        # 后一段：本节 → 下一节（或返回出发地）
        if next_start is None:
            if self.work_end - end < self.dist.minutes(point, self.depart):
                return False
        elif next_start - end < self.dist.minutes(point, next_point) + self.buffer:
            return False
        return True

    def _candidates(self) -> list[dict]:
        """枚举所有「学员 × 日期 × 开始时间」的可行候选。"""
        result = []
        for day in self.days:
            fixed = self.existing_by_day.get(day, [])
            capacity = self.coach.max_daily_minutes - self._fixed_minutes(day)
            for sid, plan in self.plans.items():
                duration = plan["duration_minutes"]
                if duration > capacity:
                    continue

                # 硬性时间偏好：过滤星期与时间窗，不满足的日期不生成候选
                rules = self.time_rules.get(sid) or {}
                hard = rules.get("hard") or {}
                weekdays = hard.get("weekdays")
                if weekdays and day.weekday() not in weekdays:
                    continue

                window_start = self.work_start
                window_end = self.work_end
                if hard.get("start"):
                    window_start = max(window_start, _parse_hm(hard["start"]))
                if hard.get("end"):
                    window_end = min(window_end, _parse_hm(hard["end"]))

                # 对齐到 30 分钟网格，避免出现 08:15 这类候选
                window_start = (
                    (window_start + SLOT_MINUTES - 1) // SLOT_MINUTES
                ) * SLOT_MINUTES
                last_start = window_end - duration
                if last_start < window_start:
                    continue

                point = self.points[sid]
                for start in range(window_start, last_start + 1, SLOT_MINUTES):
                    end = start + duration
                    if self.lunch and _overlaps(start, end, self.lunch[0], self.lunch[1]):
                        continue
                    if self._fits(point, start, end, fixed):
                        result.append(
                            {
                                "sid": sid,
                                "day": day,
                                "start": start,
                                "duration": duration,
                                "soft_penalty": _soft_penalty(
                                    rules, day, start, duration
                                ),
                            }
                        )
        return result

    def solve(self, time_limit_seconds: int):
        """建立模型并求解；返回 (选中的候选列表 或 None, 求解器状态)。"""
        candidates = self._candidates()
        if not candidates:
            return None, "EMPTY"

        model = cp_model.CpModel()
        x = [model.NewBoolVar(f"x{i}") for i in range(len(candidates))]

        by_student, by_student_day, by_day = (
            defaultdict(list),
            defaultdict(list),
            defaultdict(list),
        )
        for i, cand in enumerate(candidates):
            by_student[cand["sid"]].append(i)
            by_student_day[(cand["sid"], cand["day"])].append(i)
            by_day[cand["day"]].append(i)

        # 每位学员每天最多一节
        for idxs in by_student_day.values():
            model.Add(sum(x[i] for i in idxs) <= 1)

        # 周期内每人的总节数必须正好满足
        for sid, plan in self.plans.items():
            model.Add(sum(x[i] for i in by_student.get(sid, [])) == plan["sessions"])

        # H6：按自然周限制每人上课次数，避免全部挤在同一周
        for sid, plan in self.plans.items():
            per_week = plan.get("sessions_per_week")
            if not per_week:
                continue
            weekly = defaultdict(list)
            for i in by_student.get(sid, []):
                iso = candidates[i]["day"].isocalendar()
                weekly[(iso.year, iso.week)].append(i)
            for idxs in weekly.values():
                model.Add(sum(x[i] for i in idxs) <= int(per_week))

        # 当天新排 + 已有教学课不超过每日上限
        for day, idxs in by_day.items():
            total = sum(candidates[i]["duration"] * x[i] for i in idxs)
            model.Add(total <= self.coach.max_daily_minutes - self._fixed_minutes(day))

        # 目标：真实路线通勤（出发地 → 首节 → … → 末节 → 出发地）
        # 每天用「访问 + 有向弧」建模一条从出发地回到出发地的路线：
        # 学员数量很少（一天最多几位），弧变量远少于按候选两两建边。
        cost_terms = []
        for day in by_day:
            day_students = [
                sid for sid in self.plans if by_student_day.get((sid, day))
            ]
            visits = {}
            starts = {}
            for sid in day_students:
                student_idxs = by_student_day[(sid, day)]
                visit = model.NewBoolVar(f"visit_{day.isoformat()}_{sid}")
                model.Add(sum(x[i] for i in student_idxs) == visit)
                start = model.NewIntVar(0, self.work_end, f"start_{day.isoformat()}_{sid}")
                model.Add(
                    start
                    == sum(candidates[i]["start"] * x[i] for i in student_idxs)
                )
                visits[sid] = visit
                starts[sid] = start

            day_used = model.NewBoolVar(f"day_{day.isoformat()}")
            for visit in visits.values():
                model.Add(day_used >= visit)
            model.Add(day_used <= sum(visits.values()))

            nodes = [0, *day_students]  # 0 表示教练出发地
            arcs = {}
            for origin in nodes:
                for dest in nodes:
                    if origin == dest:
                        continue
                    arcs[(origin, dest)] = model.NewBoolVar(
                        f"arc_{day.isoformat()}_{origin}_{dest}"
                    )

            # 每个节点一进一出；出发地仅在当天排课时入路线
            for sid, visit in visits.items():
                model.Add(
                    sum(arcs[(sid, dest)] for dest in nodes if dest != sid) == visit
                )
                model.Add(
                    sum(arcs[(origin, sid)] for origin in nodes if origin != sid)
                    == visit
                )
            model.Add(sum(arcs[(0, sid)] for sid in day_students) == day_used)
            model.Add(sum(arcs[(sid, 0)] for sid in day_students) == day_used)

            # 弧上的时间递增天然排除学员之间的子环（每节至少 60 分钟）
            durations = {
                sid: self.plans[sid]["duration_minutes"] for sid in day_students
            }
            for (origin, dest), arc in arcs.items():
                if origin == 0:
                    travel = self.dist.minutes(self.depart, self.points[dest])
                    model.Add(
                        starts[dest] >= self.work_start + travel
                    ).OnlyEnforceIf(arc)
                elif dest == 0:
                    travel = self.dist.minutes(self.points[origin], self.depart)
                    model.Add(
                        starts[origin] + durations[origin] + travel
                        <= self.work_end
                    ).OnlyEnforceIf(arc)
                else:
                    travel = self.dist.minutes(
                        self.points[origin], self.points[dest]
                    )
                    model.Add(
                        starts[dest]
                        >= starts[origin]
                        + durations[origin]
                        + travel
                        + self.buffer
                    ).OnlyEnforceIf(arc)
                cost_terms.append(PAIR_WEIGHT * travel * arc)

        for i, cand in enumerate(candidates):
            slot_index = (cand["start"] - self.work_start) // SLOT_MINUTES
            cost_terms.append(SLOT_WEIGHT * slot_index * x[i])
            if cand.get("soft_penalty"):
                cost_terms.append(SOFT_WEIGHT * cand["soft_penalty"] * x[i])

        model.Minimize(sum(cost_terms))

        solver = cp_model.CpSolver()
        solver.parameters.max_time_in_seconds = float(time_limit_seconds)
        solver.parameters.num_search_workers = 4
        status = solver.Solve(model)

        if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            return None, status
        chosen = [cand for i, cand in enumerate(candidates) if solver.Value(x[i]) == 1]
        return chosen, status

    def result(self, chosen: list[dict], status: int, elapsed: float) -> dict:
        """把求解结果整理成按天的方案，并算真实通勤。"""
        grouped = defaultdict(list)
        for cand in chosen:
            grouped[cand["day"]].append(cand)

        days_out = []
        total_commute = 0
        for day in sorted(grouped):
            items = sorted(grouped[day], key=lambda c: c["start"])
            commute = 0
            prev_point = self.depart
            lessons_out = []
            for cand in items:
                point = self.points[cand["sid"]]
                commute += self.dist.minutes(prev_point, point)
                prev_point = point
                student = self.students[cand["sid"]]
                lessons_out.append(
                    {
                        "student_id": cand["sid"],
                        "student_name": student.name,
                        "start": _fmt(cand["start"]),
                        "end": _fmt(cand["start"] + cand["duration"]),
                        "duration_minutes": cand["duration"],
                        "address": student.address,
                        "lng": float(student.lng),
                        "lat": float(student.lat),
                    }
                )
            commute += self.dist.minutes(prev_point, self.depart)
            total_commute += commute
            days_out.append(
                {"date": day.isoformat(), "commute_minutes": commute, "lessons": lessons_out}
            )

        soft_violations = sum(1 for cand in chosen if cand.get("soft_penalty"))
        message = f"共排 {len(chosen)} 节，总通勤约 {total_commute} 分钟"
        if soft_violations:
            message += f"；{soft_violations} 节在偏好时间外"

        return {
            "solved": True,
            "solver_status": "OPTIMAL" if status == cp_model.OPTIMAL else "FEASIBLE",
            "elapsed_seconds": round(elapsed, 2),
            "total_lessons": len(chosen),
            "total_commute_minutes": total_commute,
            "soft_preference_violations": soft_violations,
            "days": days_out,
            "message": message,
        }

    def _solve_subset(self, plans, time_limit=DIAGNOSIS_TIME_LIMIT_SECONDS):
        """只求解一部分学员，用于定位最小冲突集合。"""
        subset_students = {
            plan["student_id"]: self.students[plan["student_id"]] for plan in plans
        }
        planner = _Planner(
            self.coach,
            self.days,
            plans,
            subset_students,
            self.existing_by_day,
            self.lunch,
            self.dist,
        )
        return planner.solve(time_limit)

    def _blocked_item(self, student_id: int, reason: str) -> dict:
        return {
            "student_id": student_id,
            "student_name": self.students[student_id].name,
            "reason": reason,
        }

    def _failure_payload(
        self, status, elapsed: float, blocked: list[dict], diagnosis: str
    ) -> dict:
        names = "、".join(item["student_name"] for item in blocked) or "相关学员"
        return {
            "solved": False,
            "solver_status": "INFEASIBLE",
            "elapsed_seconds": round(elapsed, 2),
            "diagnosis": diagnosis,
            "blocked_students": blocked,
            "message": (
                f"无法在给定条件下排完，主要冲突：{names}。"
                "请调整这些学员的时间窗、减少节数或已有课程"
            ),
        }

    def failure(self, status, elapsed: float) -> dict:
        """无解时尽量定位到最小冲突学员集合，而不是把所有人列成 blocked。"""
        if status == "EMPTY":
            return {
                "solved": False,
                "solver_status": "NO_CANDIDATE",
                "elapsed_seconds": round(elapsed, 2),
                "diagnosis": "no_candidate",
                "blocked_students": [
                    {
                        "student_id": sid,
                        "student_name": self.students[sid].name,
                        "reason": (
                            "受硬性时间偏好限制，周期内没有可用时间"
                            if (self.time_rules.get(sid) or {}).get("hard")
                            else "周期内没有可用时间"
                        ),
                    }
                    for sid in self.plans
                ],
                "message": "没有任何可用时间，请检查工作时间窗、午休、学员时间偏好和已有课程",
            }

        if status == cp_model.UNKNOWN:
            return {
                "solved": False,
                "solver_status": "TIMEOUT",
                "elapsed_seconds": round(elapsed, 2),
                "diagnosis": "timeout",
                "blocked_students": [],
                "message": (
                    "求解超时，未能在时限内给出方案；"
                    "请缩短周期、减少学员或放宽时间窗后重试"
                ),
            }

        deadline = perf_counter() + DIAGNOSIS_BUDGET_SECONDS
        plans = list(self.plans.values())

        # 1. 先看是不是某位学员单独就排不进
        blocked = []
        for plan in plans:
            if perf_counter() >= deadline:
                break
            chosen, sub_status = self._solve_subset([plan])
            if chosen is None and sub_status == cp_model.INFEASIBLE:
                reason = "该学员在本周期内排不进任何时间"
                if (self.time_rules.get(plan["student_id"]) or {}).get("hard"):
                    reason += "，受硬性时间偏好限制"
                blocked.append(self._blocked_item(plan["student_id"], reason))
        if blocked:
            return self._failure_payload(status, elapsed, blocked, "single")

        # 2. 两人组合冲突最常见，先两两验证
        for i in range(len(plans)):
            if perf_counter() >= deadline:
                break
            for j in range(i + 1, len(plans)):
                if perf_counter() >= deadline:
                    break
                pair = [plans[i], plans[j]]
                chosen, sub_status = self._solve_subset(pair)
                if chosen is None and sub_status == cp_model.INFEASIBLE:
                    blocked = [
                        self._blocked_item(
                            plan["student_id"],
                            "两人组合在当前时间窗和已有课程下无法同时安排",
                        )
                        for plan in pair
                    ]
                    return self._failure_payload(status, elapsed, blocked, "pair")

        # 3. 删除法缩小不可行集合，人数不多时执行
        current = list(plans)
        if len(plans) <= 8:
            for plan in plans:
                if perf_counter() >= deadline:
                    break
                candidate = [
                    item
                    for item in current
                    if item["student_id"] != plan["student_id"]
                ]
                if not candidate:
                    break
                chosen, sub_status = self._solve_subset(candidate)
                if chosen is None and sub_status == cp_model.INFEASIBLE:
                    current = candidate

        if len(current) < len(plans):
            diagnosis = "minimal_subset"
            reason = "这几位学员的时间窗和已有课程组合后无法同时满足"
        else:
            diagnosis = "combination"
            reason = "与其他学员或已有课程组合后无解"
        blocked = [
            self._blocked_item(plan["student_id"], reason) for plan in current
        ]
        return self._failure_payload(status, elapsed, blocked, diagnosis)


def prepare_schedule(
    session,
    coach_id: int,
    date_from: date,
    date_to: date,
    plans: list[dict],
    lunch_start=None,
    lunch_end=None,
) -> Schedule:
    """只创建任务与需求，不求解；异步排课接口用它立即返回。"""
    requirements = build_requirements(
        session, coach_id, date_from, date_to, plans, lunch_start, lunch_end
    )
    schedule = Schedule(
        coach_id=coach_id,
        date_from=date_from,
        date_to=date_to,
        requirements=requirements,
        result={
            "solved": False,
            "progress": 0,
            "stage": "queued",
            "message": "排课任务已创建，等待求解",
        },
        status=ScheduleStatus.QUEUED,
    )
    session.add(schedule)
    session.commit()
    return schedule


def solve_schedule(
    session,
    schedule: Schedule,
    map_provider: MapProvider | None = None,
    time_limit_seconds: int = DEFAULT_TIME_LIMIT_SECONDS,
) -> Schedule:
    """按 requirements 求解一次，把 result 与状态写回数据库。"""
    coach = session.get(Coach, schedule.coach_id)
    if coach is None:
        raise ServiceError("COACH_NOT_FOUND", f"教练 {schedule.coach_id} 不存在")

    plans = schedule.requirements.get("students", [])
    students = {}
    for plan in plans:
        student = session.get(Student, plan["student_id"])
        if student is None:
            raise ServiceError("STUDENT_NOT_FOUND", f"学员 {plan['student_id']} 不存在")
        if student.lng is None or student.lat is None:
            raise ServiceError("STUDENT_NO_COORDINATES", f"学员 {student.name} 缺少坐标")
        students[student.id] = student

    # 周期内已有课程（取消的不算）也要参与冲突校验
    existing = (
        session.query(Lesson)
        .filter(
            Lesson.coach_id == coach.id,
            Lesson.date >= schedule.date_from,
            Lesson.date <= schedule.date_to,
            Lesson.status != LessonStatus.CANCELLED,
        )
        .all()
    )
    existing_by_day = defaultdict(list)
    depart_point = GeoPoint(float(coach.depart_lng), float(coach.depart_lat))
    for lesson in existing:
        existing_by_day[lesson.date].append(
            (lesson, _lesson_point(session, lesson, event_fallback=depart_point))
        )

    lunch = None
    if schedule.requirements.get("lunch_start") and schedule.requirements.get("lunch_end"):
        lunch = (
            _parse_hm(schedule.requirements["lunch_start"]),
            _parse_hm(schedule.requirements["lunch_end"]),
        )

    days = [
        schedule.date_from + timedelta(days=offset)
        for offset in range((schedule.date_to - schedule.date_from).days + 1)
    ]

    planner = _Planner(
        coach,
        days,
        plans,
        students,
        existing_by_day,
        lunch,
        _Distance(map_provider or _default_provider()),
    )
    # 数据准备完成，进入求解；前端从这一步开始能看到 running 与进度
    schedule.status = ScheduleStatus.RUNNING
    schedule.result = {
        **(schedule.result or {}),
        "progress": 10,
        "stage": "preparing",
        "message": "正在准备排课数据",
    }
    session.commit()
    started = perf_counter()
    chosen, status = planner.solve(time_limit_seconds)
    elapsed = perf_counter() - started

    result = (
        planner.failure(status, elapsed)
        if chosen is None
        else planner.result(chosen, status, elapsed)
    )

    result["progress"] = 100
    result["stage"] = "done"
    schedule.result = result
    schedule.status = ScheduleStatus.DRAFT if result["solved"] else ScheduleStatus.FAILED
    session.commit()
    return schedule


def create_schedule(
    session,
    coach_id: int,
    date_from: date,
    date_to: date,
    plans: list[dict],
    lunch_start=None,
    lunch_end=None,
    map_provider: MapProvider | None = None,
    time_limit_seconds: int = DEFAULT_TIME_LIMIT_SECONDS,
) -> Schedule:
    """同步创建并求解；对话工具与测试使用这条路径。"""
    schedule = prepare_schedule(
        session, coach_id, date_from, date_to, plans, lunch_start, lunch_end
    )
    return solve_schedule(
        session,
        schedule,
        map_provider=map_provider,
        time_limit_seconds=time_limit_seconds,
    )


def _write_progress(schedule_id: int, elapsed: float, time_limit: int) -> None:
    """后台线程写进度；只在任务仍为 running 时更新，避免覆盖最终结果。"""
    session = SessionLocal()
    try:
        schedule = session.get(Schedule, schedule_id)
        if schedule is None or schedule.status != ScheduleStatus.RUNNING:
            return
        progress = min(90, 30 + int(60 * elapsed / max(1, time_limit)))
        payload = {
            **(schedule.result or {}),
            "progress": progress,
            "stage": "solving",
            "elapsed_seconds": round(elapsed, 1),
            "message": f"正在求解，已用时 {int(elapsed)} 秒",
        }
        # 带状态条件更新，避免和最终结果提交竞争
        session.query(Schedule).filter(
            Schedule.id == schedule_id,
            Schedule.status == ScheduleStatus.RUNNING,
        ).update({"result": payload}, synchronize_session=False)
        session.commit()
    finally:
        session.close()


def run_schedule_job(
    schedule_id: int,
    map_provider: MapProvider | None = None,
    time_limit_seconds: int = DEFAULT_TIME_LIMIT_SECONDS,
) -> None:
    """后台执行一次排课；任何异常都落成 failed，避免任务永远停在 running。"""
    stop = threading.Event()
    reporter = None
    session = SessionLocal()
    try:
        schedule = session.get(Schedule, schedule_id)
        if schedule is None:
            return
        if schedule.status not in (ScheduleStatus.QUEUED, ScheduleStatus.RUNNING):
            return

        def report_progress() -> None:
            started = perf_counter()
            while not stop.wait(2):
                try:
                    _write_progress(
                        schedule_id, perf_counter() - started, time_limit_seconds
                    )
                except Exception:
                    # 进度写失败不应影响主求解
                    pass

        reporter = threading.Thread(target=report_progress, daemon=True)
        reporter.start()
        solve_schedule(
            session,
            schedule,
            map_provider=map_provider,
            time_limit_seconds=time_limit_seconds,
        )
    except Exception as exc:  # 后台线程不能把异常抛给请求
        session.rollback()
        failed = session.get(Schedule, schedule_id)
        if failed is not None:
            failed.status = ScheduleStatus.FAILED
            failed.result = {
                **(failed.result or {}),
                "solved": False,
                "progress": 100,
                "stage": "failed",
                "message": f"排课任务执行失败：{exc}",
            }
            session.commit()
    finally:
        stop.set()
        if reporter is not None:
            reporter.join(timeout=1)
        session.close()


def submit_schedule_job(
    schedule_id: int,
    map_provider: MapProvider | None = None,
    time_limit_seconds: int = DEFAULT_TIME_LIMIT_SECONDS,
) -> None:
    """提交到后台线程池后立即返回。"""
    _JOB_EXECUTOR.submit(
        run_schedule_job, schedule_id, map_provider, time_limit_seconds
    )


def _get_schedule(session, schedule_id: int) -> Schedule:
    schedule = session.get(Schedule, schedule_id)
    if schedule is None:
        raise ServiceError("SCHEDULE_NOT_FOUND", f"排课任务 {schedule_id} 不存在")
    return schedule


def confirm_schedule(session, schedule_id: int) -> Schedule:
    """教练确认方案：只改状态，不落库。"""
    schedule = _get_schedule(session, schedule_id)
    if schedule.status != ScheduleStatus.DRAFT:
        raise ServiceError(
            "SCHEDULE_NOT_CONFIRMABLE",
            f"当前状态为 {schedule.status.value}，只有 draft 可以确认",
        )
    if not schedule.result or not schedule.result.get("solved"):
        raise ServiceError("SCHEDULE_NO_RESULT", "还没有可确认的排课结果")
    schedule.status = ScheduleStatus.CONFIRMED
    session.commit()
    return schedule


def apply_schedule(
    session, schedule_id: int, map_provider: MapProvider | None = None
) -> list[Lesson]:
    """把已确认的方案写进 lessons（source=schedule、status=pending）。"""
    schedule = _get_schedule(session, schedule_id)
    if schedule.status == ScheduleStatus.APPLIED:
        raise ServiceError("SCHEDULE_ALREADY_APPLIED", "该排课任务已经落库")
    if schedule.status != ScheduleStatus.CONFIRMED:
        raise ServiceError("SCHEDULE_NOT_CONFIRMED", "请先确认方案再落库")

    created: list[Lesson] = []
    try:
        for day in schedule.result.get("days", []):
            day_value = date.fromisoformat(day["date"])
            for item in sorted(day["lessons"], key=lambda lesson: lesson["start"]):
                start_minutes = _parse_hm(item["start"])
                start = time(start_minutes // 60, start_minutes % 60)
                duration = int(item["duration_minutes"])

                # 确认到落库之间可能有人手工加课，逐节重新校验
                check_lesson_conflict(
                    session,
                    schedule.coach_id,
                    item["student_id"],
                    day_value,
                    start,
                    duration,
                    map_provider=map_provider,
                )

                lesson = Lesson(
                    coach_id=schedule.coach_id,
                    student_id=item["student_id"],
                    date=day_value,
                    start_time=start,
                    end_time=time(
                        (start_minutes + duration) // 60,
                        (start_minutes + duration) % 60,
                    ),
                    duration_minutes=duration,
                    address=item["address"],
                    lng=Decimal(str(item["lng"])),
                    lat=Decimal(str(item["lat"])),
                    status=LessonStatus.PENDING,
                    source=LessonSource.SCHEDULE,
                )
                session.add(lesson)
                # 先 flush 拿到 id，同时让下一节的冲突校验能看到它
                session.flush()
                created.append(lesson)

        schedule.status = ScheduleStatus.APPLIED
        schedule.result = {
            **schedule.result,
            "applied_lesson_ids": [lesson.id for lesson in created],
        }
        session.commit()
    except Exception:
        # 任意一节校验失败，整批回滚，不留半套课表
        session.rollback()
        raise
    return created
