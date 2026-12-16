from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from auth import get_current_user_id
from database import get_db
from services.user_api_key_service import (
    clear_user_api_key,
    list_user_api_keys,
    set_user_api_key,
)


router = APIRouter(prefix="/api/user/api-keys", tags=["用户密钥"])


class UserApiKeyUpdate(BaseModel):
    key: str = Field(min_length=1, max_length=64)
    value: str = Field(default="", max_length=4096)


@router.get("")
def list_keys(
    user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    try:
        items = list_user_api_keys(db, user_id)
    except RuntimeError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return {
        "code": "200",
        "msg": "ok",
        "data": {
            "items": items,
            "storage": "account-encrypted",
        },
    }


@router.put("")
def update_key(
    body: UserApiKeyUpdate,
    user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    try:
        configured = set_user_api_key(db, user_id, body.key, body.value)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "code": "200",
        "msg": "密钥已加密保存" if configured else "已恢复为系统默认配置",
        "data": {"key": body.key, "configured": configured},
    }


@router.delete("/{key_name}")
def delete_key(
    key_name: str,
    user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    try:
        clear_user_api_key(db, user_id, key_name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "code": "200",
        "msg": "已清除账号密钥",
        "data": {"key": key_name},
    }
