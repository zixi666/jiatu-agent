"""通知接口：教练发送短信、学员通过回执链接确认或取消。"""

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from app.api.auth import session_coach_id
from app.db.base import SessionLocal
from app.services.notification_service import (
    get_notification,
    record_receipt,
    retry_notification,
    send_notifications,
)
from app.services.student_service import ServiceError

router = APIRouter(prefix="/api/notifications", tags=["notifications"])


class SendNotificationsRequest(BaseModel):
    lesson_ids: list[int] = Field(..., min_length=1)


class ReceiptRequest(BaseModel):
    action: str = Field(..., description="confirm 或 decline")


@router.post("")
def send_notifications_endpoint(payload: SendNotificationsRequest, request: Request) -> dict:
    """教练确认后批量发送短信；每节课生成一条通知记录。"""
    coach_id = session_coach_id(request)
    if coach_id is None:
        raise HTTPException(status_code=401, detail="请先登录")

    session = SessionLocal()
    try:
        items = send_notifications(session, coach_id, payload.lesson_ids)
        return {"notifications": items}
    except ServiceError as exc:
        raise HTTPException(status_code=400, detail=exc.message) from exc
    finally:
        session.close()


@router.post("/{notification_id}/retry")
def retry_notification_endpoint(notification_id: int, request: Request) -> dict:
    """重试一条发送失败的通知。"""
    coach_id = session_coach_id(request)
    if coach_id is None:
        raise HTTPException(status_code=401, detail="请先登录")

    session = SessionLocal()
    try:
        return retry_notification(session, notification_id, coach_id=coach_id)
    except ServiceError as exc:
        status_code = 404 if exc.code == "NOTIFICATION_NOT_FOUND" else 400
        raise HTTPException(status_code=status_code, detail=exc.message) from exc
    finally:
        session.close()


@router.get("/{token}")
def get_notification_endpoint(token: str) -> dict:
    """回执页读取通知与课程摘要，不需要登录。"""
    session = SessionLocal()
    try:
        return get_notification(session, token)
    except ServiceError as exc:
        raise HTTPException(status_code=404, detail=exc.message) from exc
    finally:
        session.close()


@router.post("/{token}/receipt")
def receipt_endpoint(token: str, payload: ReceiptRequest) -> dict:
    """学员回执：confirm 把课程置为 confirmed，decline 置为 cancelled。"""
    session = SessionLocal()
    try:
        return record_receipt(session, token, payload.action)
    except ServiceError as exc:
        raise HTTPException(status_code=400, detail=exc.message) from exc
    finally:
        session.close()
