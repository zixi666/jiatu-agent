"""FastAPI 应用入口。"""

import logging
from datetime import datetime, timedelta
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app.api.auth import COOKIE_NAME, router as auth_router, session_coach_id
from app.api.calendar import router as calendar_router
from app.api.chat import router as chat_router
from app.api.lessons import router as lessons_router
from app.api.map import router as map_router
from app.api.notifications import router as notifications_router
from app.api.profile import router as profile_router
from app.api.schedules import router as schedules_router
from app.api.tts import router as tts_router
from app.config import get_settings
from app.db.base import SessionLocal
from app.db.models import Schedule, ScheduleStatus

BASE_DIR = Path(__file__).resolve().parent

# 统一日志：ASR/外部调用耗时与失败要能在 docker logs 里看到
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logging.getLogger("httpx").setLevel(logging.WARNING)

settings = get_settings()

app = FastAPI(title="驾途智排 Agent", version="0.1.0")
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))
app.include_router(auth_router)
app.include_router(chat_router)
app.include_router(lessons_router)
app.include_router(schedules_router)
app.include_router(calendar_router)
app.include_router(map_router)
app.include_router(notifications_router)
app.include_router(profile_router)
app.include_router(tts_router)


@app.on_event("startup")
def mark_interrupted_schedules() -> None:
    """只清理长时间没有心跳的任务，避免多实例启动时误伤其他实例正在跑的任务。"""
    session = SessionLocal()
    try:
        stale_before = datetime.now() - timedelta(minutes=5)
        stale = (
            session.query(Schedule)
            .filter(
                Schedule.status.in_(
                    [ScheduleStatus.QUEUED, ScheduleStatus.RUNNING]
                ),
                Schedule.updated_at < stale_before,
            )
            .all()
        )
        for schedule in stale:
            schedule.status = ScheduleStatus.FAILED
            schedule.result = {
                **(schedule.result or {}),
                "solved": False,
                "progress": 100,
                "stage": "failed",
                "message": "服务重启，排课任务已中断，请重新求解",
            }
        if stale:
            session.commit()
    finally:
        session.close()


def _redirect_to_login(request: Request, next_path: str) -> RedirectResponse | None:
    """页面级保护：没有有效会话就回登录页。"""
    if session_coach_id(request) is None:
        return RedirectResponse(f"/login?next={next_path}", status_code=303)
    return None


@app.get("/login", response_class=HTMLResponse, include_in_schema=False)
def login_page(request: Request):
    """登录页：已登录直接进入对话。"""
    if session_coach_id(request) is not None:
        return RedirectResponse("/chat", status_code=303)
    return templates.TemplateResponse(request=request, name="login.html")


@app.get("/logout", include_in_schema=False)
def logout_page() -> RedirectResponse:
    """退出登录：清 Cookie 后回登录页。"""
    response = RedirectResponse("/login", status_code=303)
    response.delete_cookie(COOKIE_NAME, path="/")
    return response


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
@app.get("/chat", response_class=HTMLResponse, include_in_schema=False)
def chat_page(request: Request):
    """对话页：氰版路书风格的应用入口。"""
    redirect = _redirect_to_login(request, "/chat")
    if redirect is not None:
        return redirect
    return templates.TemplateResponse(request=request, name="chat.html")


@app.get("/schedule", response_class=HTMLResponse, include_in_schema=False)
def schedule_page(request: Request):
    """排课页：选择周期、学员与每人配置，求解后确认落库。"""
    redirect = _redirect_to_login(request, "/schedule")
    if redirect is not None:
        return redirect
    return templates.TemplateResponse(request=request, name="schedule.html")


@app.get("/calendar", response_class=HTMLResponse, include_in_schema=False)
def calendar_page(request: Request):
    """日历页：按天展示课程与时间分布。"""
    redirect = _redirect_to_login(request, "/calendar")
    if redirect is not None:
        return redirect
    return templates.TemplateResponse(request=request, name="calendar.html")


@app.get("/map", response_class=HTMLResponse, include_in_schema=False)
def map_page(request: Request):
    """地图页：以教练出发点为中心，展示学员点位，地图可拖动缩放。"""
    redirect = _redirect_to_login(request, "/map")
    if redirect is not None:
        return redirect
    return templates.TemplateResponse(
        request=request,
        name="map.html",
        context={
            "amap_js_key": settings.amap_js_api_key,
            "amap_security_code": settings.amap_js_security_code,
        },
    )


@app.get("/settings", response_class=HTMLResponse, include_in_schema=False)
def settings_page(request: Request):
    """设置页：教练个人资料、出发点、授课时间与密码。"""
    redirect = _redirect_to_login(request, "/settings")
    if redirect is not None:
        return redirect
    return templates.TemplateResponse(request=request, name="settings.html")


@app.get("/receipt/{token}", response_class=HTMLResponse, include_in_schema=False)
def receipt_page(request: Request, token: str):
    """学员回执页：短信里的链接直接打开，不需要登录。"""
    return templates.TemplateResponse(
        request=request, name="receipt.html", context={"token": token}
    )


@app.get("/health", tags=["system"])
def health() -> dict:
    """健康检查：确认服务与配置加载正常。"""
    return {
        "status": "ok",
        "env": settings.app_env,
        "instance": settings.instance_id,
    }
