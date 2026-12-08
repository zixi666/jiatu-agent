"""学员时间偏好解析：把常见中文表达解析成硬性/软性规则。

规则结构：
    {"hard": {"weekdays": [0, 2, 4], "start": "08:00", "end": "18:00"}}
    {"soft": {"start": "12:00", "end": "18:00"}}
weekdays 用 Python weekday()：周一 0，周日 6。
"""

import re

WEEKDAY_MAP = {
    "一": 0,
    "二": 1,
    "三": 2,
    "四": 3,
    "五": 4,
    "六": 5,
    "日": 6,
    "天": 6,
}

WEEKDAY_RANGE = re.compile(
    r"(?:周|星期|礼拜)\s*([一二三四五六日天])\s*(?:到|至|-|~)\s*"
    r"(?:周|星期|礼拜)\s*([一二三四五六日天])"
)
WEEKDAY_TOKEN = re.compile(r"(?:周|星期|礼拜)\s*([一二三四五六日天])")

# 8:00-18:00 / 8点到18点 / 8点半到18点 / 8-18
TIME_RANGE = re.compile(
    r"(\d{1,2})(?:[:：点时](半|\d{1,2})?)?\s*(?:-|到|至|~)\s*"
    r"(\d{1,2})(?:[:：点时](半|\d{1,2})?)?"
)

SOFT_MARKERS = ("最好", "优先", "尽量", "偏好", "希望", "倾向于")
HARD_MARKERS = ("只能", "只有", "仅", "必须", "才有空", "才有时间")
AVAILABILITY_MARKERS = ("有空", "能上课", "可以上课", "方便")

PERIOD_WINDOWS = {
    "上午": (8 * 60, 12 * 60),
    "中午": (12 * 60, 14 * 60),
    "下午": (12 * 60, 18 * 60),
    "晚上": (18 * 60, 20 * 60),
}
PM_PERIODS = ("下午", "晚上")
# 按标点把一句话拆成多个偏好片段，分别判断软硬
CLAUSE_SPLIT = re.compile(r"[，,；;。\n]+")


def _fmt(minutes: int) -> str:
    minutes = max(0, min(minutes, 24 * 60))
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def _parse_weekdays(text: str) -> list[int] | None:
    if "每天" in text:
        return list(range(7))
    if "周末" in text:
        return [5, 6]
    if "工作日" in text:
        return list(range(5))

    match = WEEKDAY_RANGE.search(text)
    if match:
        start = WEEKDAY_MAP[match.group(1)]
        end = WEEKDAY_MAP[match.group(2)]
        low, high = min(start, end), max(start, end)
        return list(range(low, high + 1))

    days = sorted({WEEKDAY_MAP[item] for item in WEEKDAY_TOKEN.findall(text)})
    return days or None


def _clock_to_minutes(hour_text: str, minute_text: str | None) -> int:
    hour = int(hour_text)
    if minute_text == "半":
        minute = 30
    elif minute_text:
        minute = int(minute_text)
    else:
        minute = 0
    return hour * 60 + minute


def _parse_window(text: str) -> tuple[str, str] | None:
    match = TIME_RANGE.search(text)
    if match:
        start = _clock_to_minutes(match.group(1), match.group(2))
        end = _clock_to_minutes(match.group(3), match.group(4))

        # “下午3点到4点”这类 12 小时制表达需要补 12 小时；
        # 12 点本身保持 12:00，不要变成 24:00
        if any(period in text for period in PM_PERIODS):
            if start < 12 * 60:
                start += 12 * 60
            if end < 12 * 60:
                end += 12 * 60

        if start < end <= 24 * 60:
            return _fmt(start), _fmt(end)
        # 解析出的区间无效时，继续用“下午/晚上”等兜底

    for period, (start, end) in PERIOD_WINDOWS.items():
        if period in text:
            return _fmt(start), _fmt(end)
    return None


def _is_soft_clause(clause: str) -> bool:
    """片段里出现软性语气且没有硬性语气时，整段按软偏好处理。"""
    return any(marker in clause for marker in SOFT_MARKERS) and not any(
        marker in clause for marker in HARD_MARKERS
    )


def parse_time_preference(text: str | None) -> dict | None:
    """解析学员时间偏好；同一条偏好里允许硬约束和软偏好共存。"""
    text = (text or "").strip()
    if not text:
        return None

    hard: dict = {}
    soft: dict = {}
    for clause in (item.strip() for item in CLAUSE_SPLIT.split(text)):
        if not clause:
            continue
        weekdays = _parse_weekdays(clause)
        window = _parse_window(clause)
        if weekdays is None and window is None:
            continue

        target = soft if _is_soft_clause(clause) else hard
        if weekdays is not None:
            target.setdefault("weekdays", weekdays)
        if window is not None and "start" not in target:
            target["start"], target["end"] = window

    if not hard and not soft:
        return None

    rules: dict = {}
    if hard:
        rules["hard"] = hard
    if soft:
        rules["soft"] = soft
    return rules
