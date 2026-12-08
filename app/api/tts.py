"""语音合成接口：返回 wav，前端直接播放。"""

import logging

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

from app.api.auth import session_coach_id
from app.config import get_settings
from app.integrations.tts import TtsError, get_tts_provider

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["tts"])

MAX_TTS_CHARS = 300


class TtsRequest(BaseModel):
    text: str = Field(..., description="要朗读的文字")


@router.get("/tts/config")
def tts_config() -> dict:
    """前端启动时问一次：服务端合成还是浏览器朗读。"""
    return {"provider": get_settings().tts_provider}


@router.post("/tts")
def synthesize(payload: TtsRequest, request: Request) -> Response:
    if session_coach_id(request) is None:
        raise HTTPException(status_code=401, detail="请先登录")

    text = (payload.text or "").strip()
    if not text:
        raise HTTPException(status_code=422, detail="没有要朗读的文字")
    if len(text) > MAX_TTS_CHARS:
        text = text[:MAX_TTS_CHARS]

    provider = get_tts_provider()
    if provider is None:
        raise HTTPException(status_code=501, detail="当前未启用服务端语音合成")

    try:
        audio = provider.synthesize(text)
    except TtsError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return Response(
        content=audio,
        media_type="audio/wav",
        headers={"Cache-Control": "no-store"},
    )
