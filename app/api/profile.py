"""教练设置接口：读取/更新个人资料与授课设置。"""

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from app.api.auth import session_coach_id
from app.db.base import SessionLocal
from app.services.coach_service import get_profile, update_profile
from app.services.student_service import ServiceError

router = APIRouter(prefix="/api/profile", tags=["profile"])


class ProfileUpdateRequest(BaseModel):
    name: str
    phone: str | None = None
    depart_address: str
    work_start: str
    work_end: str
    max_daily_minutes: int


def _coach_id(request: Request) -> int:
    coach_id = session_coach_id(request)
    if coach_id is None:
        raise HTTPException(status_code=401, detail="请先登录")
    return coach_id


@router.get("")
def read_profile(request: Request) -> dict:
    session = SessionLocal()
    try:
        return get_profile(session, _coach_id(request))
    except ServiceError as exc:
        raise HTTPException(status_code=404, detail=exc.message) from exc
    finally:
        session.close()


@router.put("")
def save_profile(payload: ProfileUpdateRequest, request: Request) -> dict:
    session = SessionLocal()
    try:
        return update_profile(
            session,
            _coach_id(request),
            name=payload.name,
            phone=payload.phone,
            depart_address=payload.depart_address,
            work_start=payload.work_start,
            work_end=payload.work_end,
            max_daily_minutes=payload.max_daily_minutes,
        )
    except ServiceError as exc:
        raise HTTPException(status_code=400, detail=exc.message) from exc
    finally:
        session.close()
