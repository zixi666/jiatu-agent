"""对话接口：把一轮用户消息交给 LangGraph，返回回复与待确认选项。"""

import base64
import hashlib
import hmac
import re
from datetime import date, datetime, timedelta
from uuid import uuid4

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from langchain_core.messages import HumanMessage
from pydantic import BaseModel, Field

from app.agent.actions import is_confirm
from app.agent.graph import get_agent
from app.api.auth import session_coach_id
from app.config import get_settings
from app.db.base import SessionLocal
from app.db.models import Coach
from app.integrations.asr import AsrError, get_asr_provider
from app.integrations.map import get_map_provider
from app.integrations.vision import VisionError, get_vision_provider

router = APIRouter(prefix="/api", tags=["chat"])

MAX_IMAGE_BYTES = 5 * 1024 * 1024
MAX_AUDIO_BASE64 = 4 * 1024 * 1024
VALID_SAMPLE_RATES = {8000, 16000, 24000, 32000, 44100, 48000}
ALLOWED_IMAGE_TYPES = {
    "image/jpeg",
    "image/png",
    "image/webp",
    "image/gif",
    "image/bmp",
}

# 有待确认动作时返回给前端的选项，前端渲染成 A/B/C 按钮
CONFIRM_OPTIONS = [
    {"key": "A", "value": "confirm", "label": "确认", "hint": "执行这个操作"},
    {"key": "B", "value": "cancel", "label": "取消", "hint": "不执行"},
    {"key": "C", "value": "edit", "label": "输入其他答案", "hint": "修改后再确认"},
]

# 这些动作确认执行后会给学员发短信，本轮要把短信和回执链接回显给教练
NOTIFYING_ACTIONS = {
    "apply_schedule",
    "create_lesson",
    "update_lesson",
    "cancel_lesson",
}


class ChatRequest(BaseModel):
    message: str = Field(..., description="教练这一轮说的话")
    thread_id: str | None = Field(None, description="会话 id；不传则新建")
    edit: bool = Field(False, description="点 C 输入修改意见时为 true")


class VoiceRequest(BaseModel):
    audio_data: str = Field(..., description="base64 编码的单轨 PCM")
    sample_rate: int = Field(16000, description="采样率")


class ChatOption(BaseModel):
    key: str
    value: str
    label: str
    hint: str


class ChatResponse(BaseModel):
    thread_id: str
    reply: str
    pending_action: dict | None = None
    options: list[ChatOption] = Field(default_factory=list)
    # 确认执行排课后自动发送的短信，供前端展示正文与回执链接
    notifications: list[dict] = Field(default_factory=list)


def _thread_signature(coach_id: int, base: str) -> str:
    """用会话密钥给 thread_id 签名，把会话绑定到教练。"""
    secret = get_settings().session_secret.encode("utf-8")
    digest = hmac.new(secret, f"{coach_id}:{base}".encode("utf-8"), hashlib.sha256)
    return digest.hexdigest()[:16]


def _bound_thread_id(coach_id: int, raw: str | None) -> str:
    """校验客户端回传的会话归属；不是本人的会话则新建，避免续接他人上下文。"""
    if raw and "." in raw:
        base, signature = raw.split(".", 1)
        if hmac.compare_digest(signature, _thread_signature(coach_id, base)):
            return raw
    base = uuid4().hex
    return f"{base}.{_thread_signature(coach_id, base)}"


# 小模型对“今天星期几”“现在几点”会随机误判成无关问题，这里做确定性兜底：
# 只在模型回了拒绝话术、而问题确实是日期/时间时，改回正确回答。
REFUSAL_REPLY = "换一个话题吧~"
WEEKDAY_CN = "一二三四五六日"
DATE_OFFSETS = {
    "今天": 0,
    "今日": 0,
    "明天": 1,
    "明日": 1,
    "后天": 2,
    "昨天": -1,
    "前天": -2,
}
DATE_ASK_WORDS = (
    "几号",
    "多少号",
    "几月几号",
    "什么日期",
    "星期几",
    "周几",
    "礼拜几",
    "几点",
    "什么时间",
)


def _answer_date_question(message: str) -> str | None:
    """确定性回答日期/时间问句；不是这类问题返回 None。"""
    text = (message or "").strip()
    if not text or len(text) > 30:
        return None
    if not any(word in text for word in DATE_ASK_WORDS):
        return None

    # “今天几点了”问的是时间，优先回答时间
    if "几点" in text or "什么时间" in text:
        return f"现在是 {datetime.now().strftime('%H:%M')}。"

    for word, offset in DATE_OFFSETS.items():
        if word in text:
            target = date.today() + timedelta(days=offset)
            return f"{word}是 {target.isoformat()}（周{WEEKDAY_CN[target.weekday()]}）。"

    return None


@router.post("/chat", response_model=ChatResponse)
def chat_endpoint(payload: ChatRequest, request: Request) -> ChatResponse:
    message = payload.message.strip()
    if not message:
        raise HTTPException(status_code=422, detail="消息不能为空")

    coach_id = session_coach_id(request)
    if coach_id is None:
        raise HTTPException(status_code=401, detail="请先登录")

    session = SessionLocal()
    try:
        coach = session.get(Coach, coach_id)
    finally:
        session.close()

    if coach is None:
        raise HTTPException(status_code=404, detail="教练档案不存在，请重新登录")

    thread_id = _bound_thread_id(coach.id, payload.thread_id)
    config = {"configurable": {"thread_id": thread_id}}
    graph = get_agent()

    snapshot = graph.get_state(config)
    previous_pending = snapshot.values.get("pending_action") if snapshot.values else None

    # 点 C 后提交修改意见：暂存原动作，下一轮按原参数做增量修改
    if payload.edit:
        if snapshot.values:
            graph.update_state(
                config,
                {
                    "editing_action": snapshot.values.get("pending_action"),
                    "pending_action": None,
                },
            )

    result = graph.invoke(
        {"messages": [HumanMessage(content=message)], "coach_id": coach.id},
        config=config,
    )
    pending = result.get("pending_action")
    notifications = []
    # 本轮确实确认执行了排课/加课/改课/取消，就把短信回显出来，避免把上一轮的旧结果重复带出
    if (
        not payload.edit
        and previous_pending
        and previous_pending.get("type") in NOTIFYING_ACTIONS
        and is_confirm(message)
    ):
        notifications = result.get("notifications") or []
    reply = _final_reply(message, result["messages"][-1].content)
    return ChatResponse(
        thread_id=thread_id,
        reply=reply,
        pending_action=pending,
        options=CONFIRM_OPTIONS if pending else [],
        notifications=notifications,
    )


def _final_reply(message: str, reply: str) -> str:
    """模型把日期/时间问句误拒或说看不到时钟时，改回确定性答案。"""
    text = reply or ""
    if "换一个话题吧" not in text and "看不到" not in text and "无法查看" not in text:
        return text
    fallback = _answer_date_question(message)
    return fallback or text


@router.post("/chat/voice")
def chat_voice(payload: VoiceRequest, request: Request) -> dict:
    """语音转文字：接收前端上传的短语音 PCM。"""
    if session_coach_id(request) is None:
        raise HTTPException(status_code=401, detail="请先登录")

    if payload.sample_rate not in VALID_SAMPLE_RATES:
        raise HTTPException(status_code=422, detail="不支持的采样率")
    if len(payload.audio_data) > MAX_AUDIO_BASE64:
        raise HTTPException(status_code=413, detail="语音数据不能超过 4MB")

    try:
        audio = base64.b64decode(payload.audio_data, validate=True)
    except Exception as exc:
        raise HTTPException(status_code=422, detail="语音数据不是有效的 base64") from exc
    if not audio:
        raise HTTPException(status_code=422, detail="语音内容为空")

    try:
        text = get_asr_provider().transcribe(audio, payload.sample_rate)
    except AsrError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    text = (text or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="没有识别到语音内容，请再说一次")
    return {"text": text}


def _normalize_profile(raw: dict) -> dict:
    """统一清洗识别字段：手机号只留 11 位，课时转正整数。"""
    raw = raw or {}

    def _text(key: str):
        value = raw.get(key)
        if value is None:
            return None
        text = str(value).strip()
        return text or None

    phone = _text("phone")
    if phone:
        digits = re.sub(r"\D", "", phone)
        if digits.startswith("86") and len(digits) == 13:
            digits = digits[2:]
        phone = digits if re.match(r"^1[3-9]\d{9}$", digits) else None

    minutes = raw.get("purchased_minutes")
    try:
        minutes = int(minutes) if minutes not in (None, "") else None
    except (TypeError, ValueError):
        minutes = None
    if minutes is not None and minutes <= 0:
        minutes = None

    return {
        "name": _text("name"),
        "phone": phone,
        "address": _text("address"),
        "purchased_minutes": minutes,
        "time_preference": _text("time_preference"),
    }


@router.post("/chat/image")
def chat_image(request: Request, file: UploadFile = File(...)) -> dict:
    """图片自动识别：识别到姓名+手机号走学员资料，否则回退地址截图。"""
    if session_coach_id(request) is None:
        raise HTTPException(status_code=401, detail="请先登录")

    mime_type = (file.content_type or "").split(";")[0].strip().lower()
    if mime_type not in ALLOWED_IMAGE_TYPES:
        raise HTTPException(status_code=422, detail="只支持 JPG、PNG、WEBP、GIF、BMP 图片")

    image_bytes = file.file.read()
    if not image_bytes:
        raise HTTPException(status_code=422, detail="图片内容为空")
    if len(image_bytes) > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=413, detail="图片不能超过 5MB")

    try:
        profile = get_vision_provider().extract_profile(image_bytes, mime_type)
    except VisionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    profile = _normalize_profile(profile)
    address = profile.get("address") or ""

    # 识别到姓名或手机号就按学员资料处理，否则回退成地址识别
    if profile.get("name") or profile.get("phone"):
        scene = "student"
    elif address:
        scene = "address"
    else:
        raise HTTPException(
            status_code=400, detail="图片中没有识别到地址或学员资料，请换一张更清晰的照片"
        )

    missing: list[str] = []
    if scene == "student":
        for field in ("name", "phone", "address", "purchased_minutes"):
            if not profile.get(field):
                missing.append(field)

    formatted_address = None
    lng = lat = None
    note = ""
    if not address:
        note = "未识别到地址，建档时请补充"
    else:
        try:
            point = get_map_provider().geocode(address)
            if point is None:
                note = "地址已识别，但没有解析到坐标，建档时会再次尝试"
            else:
                lng, lat = point.lng, point.lat
                formatted_address = point.formatted_address
        except Exception:
            note = "地址已识别，但地图服务暂时不可用，建档时会再次尝试"

    return {
        "scene": scene,
        "address": address or None,
        "formatted_address": formatted_address,
        "lng": lng,
        "lat": lat,
        "note": note,
        "profile": profile,
        "missing": missing,
    }
