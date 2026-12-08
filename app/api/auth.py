"""教练登录：手机号 + 验证码，会话用签名 Cookie。

验证码默认存进程内存；配置 REDIS_URL 后存 Redis，多实例共享。
"""

import hashlib
import hmac
import re
import secrets
import time
from datetime import datetime

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel

from app.config import get_settings
from app.db.base import SessionLocal
from app.db.models import Coach, CoachAccount
from app.integrations.sms import SmsError, get_sms_provider
from app.services.code_store import CodeStoreError, get_code_store

router = APIRouter(prefix="/api/auth", tags=["auth"])

COOKIE_NAME = "jtp_session"
CODE_TTL_SECONDS = 300
RESEND_SECONDS = 60
MAX_ATTEMPTS = 5
PHONE_PATTERN = re.compile(r"^1[3-9]\d{9}$")


def _normalize_phone(value: str) -> str:
    return (value or "").strip().replace(" ", "").replace("-", "")


def _sign(coach_id: int) -> str:
    secret = get_settings().session_secret.encode("utf-8")
    signature = hmac.new(secret, str(coach_id).encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{coach_id}.{signature}"


def _parse_token(token: str | None) -> int | None:
    if not token or "." not in token:
        return None
    coach_part, signature = token.split(".", 1)
    if not coach_part.isdigit():
        return None
    expected = _sign(int(coach_part)).split(".", 1)[1]
    if not hmac.compare_digest(signature, expected):
        return None
    return int(coach_part)


def session_coach_id(request: Request) -> int | None:
    """从签名 Cookie 里取教练 id；无效或缺失返回 None。"""
    return _parse_token(request.cookies.get(COOKIE_NAME))


def _account_for_phone(session, phone: str) -> CoachAccount | None:
    account = (
        session.query(CoachAccount).filter(CoachAccount.phone == phone).first()
    )
    if account is not None:
        return account

    # 开发引导：演示手机号首次登录时绑定到第一个教练；生产环境禁用
    settings = get_settings()
    if settings.app_env == "prod":
        return None
    if phone != _normalize_phone(settings.demo_coach_phone):
        return None
    coach = session.query(Coach).order_by(Coach.id).first()
    if coach is None:
        return None
    # 已有账号只补手机号，避免 coach_id 唯一约束冲突
    account = (
        session.query(CoachAccount)
        .filter(CoachAccount.coach_id == coach.id)
        .first()
    )
    if account is None:
        account = CoachAccount(coach_id=coach.id, phone=phone)
        session.add(account)
    else:
        account.phone = phone
    session.commit()
    session.refresh(account)
    return account


class SendCodeRequest(BaseModel):
    phone: str


class VerifyRequest(BaseModel):
    phone: str
    code: str


@router.post("/send-code")
def send_code(payload: SendCodeRequest) -> dict:
    phone = _normalize_phone(payload.phone)
    if not PHONE_PATTERN.match(phone):
        raise HTTPException(status_code=422, detail="请输入 11 位大陆手机号")

    session = SessionLocal()
    try:
        if _account_for_phone(session, phone) is None:
            raise HTTPException(status_code=404, detail="该手机号还没有绑定教练账号")

        now = time.time()
        store = get_code_store()
        try:
            record = store.get(phone)
            if record and now - record["sent_at"] < RESEND_SECONDS:
                retry_after = int(RESEND_SECONDS - (now - record["sent_at"])) + 1
                raise HTTPException(
                    status_code=429, detail=f"请 {retry_after} 秒后再获取验证码"
                )

            code = str(secrets.randbelow(900000) + 100000)
            store.set(
                phone,
                {
                    "code": code,
                    "expires_at": now + CODE_TTL_SECONDS,
                    "attempts": 0,
                    "sent_at": now,
                },
                CODE_TTL_SECONDS,
            )
        except CodeStoreError as exc:
            raise HTTPException(
                status_code=503, detail="验证码服务暂不可用，请稍后重试"
            ) from exc

        settings = get_settings()
        try:
            get_sms_provider().send(
                phone,
                f"【驾途智排】登录验证码：{code}，{CODE_TTL_SECONDS // 60} 分钟内有效。",
            )
        except SmsError as exc:
            if settings.app_env == "prod":
                try:
                    store.delete(phone)
                except CodeStoreError:
                    pass
                raise HTTPException(
                    status_code=502, detail=f"验证码短信发送失败：{exc}"
                ) from exc
            print(f"[auth] 短信发送失败（开发模式继续）：{exc}")

        if settings.app_env != "prod":
            print(f"[auth] {phone} 验证码 {code}")
            return {
                "ok": True,
                "expires_in": CODE_TTL_SECONDS,
                "debug_code": code,
            }
        return {"ok": True, "expires_in": CODE_TTL_SECONDS}
    finally:
        session.close()


@router.post("/verify")
def verify(payload: VerifyRequest, response: Response) -> dict:
    phone = _normalize_phone(payload.phone)
    code = payload.code.strip()
    if not PHONE_PATTERN.match(phone):
        raise HTTPException(status_code=422, detail="请输入 11 位大陆手机号")
    if not code:
        raise HTTPException(status_code=422, detail="请输入验证码")

    store = get_code_store()
    try:
        record = store.get(phone)
        if record is None:
            raise HTTPException(status_code=400, detail="请先获取验证码")
        if time.time() > record["expires_at"]:
            store.delete(phone)
            raise HTTPException(status_code=400, detail="验证码已过期，请重新获取")
        if int(record.get("attempts", 0)) >= MAX_ATTEMPTS:
            store.delete(phone)
            raise HTTPException(status_code=429, detail="尝试次数过多，请重新获取验证码")
        if not hmac.compare_digest(record["code"], code):
            attempts = store.incr_attempts(phone)
            if attempts == 0:
                raise HTTPException(status_code=400, detail="验证码已过期，请重新获取")
            if attempts >= MAX_ATTEMPTS:
                store.delete(phone)
                raise HTTPException(
                    status_code=429, detail="尝试次数过多，请重新获取验证码"
                )
            raise HTTPException(status_code=400, detail="验证码不正确")
    except CodeStoreError as exc:
        raise HTTPException(
            status_code=503, detail="验证码服务暂不可用，请稍后重试"
        ) from exc

    session = SessionLocal()
    try:
        account = _account_for_phone(session, phone)
        if account is None:
            raise HTTPException(status_code=404, detail="该手机号还没有绑定教练账号")
        coach = session.get(Coach, account.coach_id)
        if coach is None:
            raise HTTPException(status_code=404, detail="教练档案不存在")

        account.last_login_at = datetime.now()
        session.commit()
        try:
            store.delete(phone)
        except CodeStoreError:
            # 登录已经成功，验证码清理失败不影响本次会话
            pass

        settings = get_settings()
        response.set_cookie(
            COOKIE_NAME,
            _sign(coach.id),
            max_age=settings.session_max_age_days * 86400,
            httponly=True,
            samesite="lax",
            path="/",
        )
        return {"coach_id": coach.id, "name": coach.name, "phone": phone}
    finally:
        session.close()


@router.get("/me")
def me(request: Request) -> dict:
    coach_id = session_coach_id(request)
    if coach_id is None:
        raise HTTPException(status_code=401, detail="请先登录")

    session = SessionLocal()
    try:
        coach = session.get(Coach, coach_id)
        account = (
            session.query(CoachAccount)
            .filter(CoachAccount.coach_id == coach_id)
            .first()
        )
        if coach is None or account is None:
            raise HTTPException(status_code=401, detail="登录已失效，请重新登录")
        return {
            "coach_id": coach.id,
            "name": coach.name,
            "phone": account.phone or "",
        }
    finally:
        session.close()


@router.post("/logout")
def logout(response: Response) -> dict:
    response.delete_cookie(COOKIE_NAME, path="/")
    return {"ok": True}
