from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from auth import get_current_user_id
from database import get_db
from models import User
from services.mcp_access_service import list_mcp_access, set_mcp_access


router = APIRouter(prefix="/api/admin/mcp-access", tags=["MCP 权限"])


class McpAccessUpdate(BaseModel):
    server: str = Field(min_length=1, max_length=120)
    enabled: bool


def _require_admin(db: Session, user_id: int) -> None:
    user = db.query(User).filter(User.id == user_id).first()
    if not user or user.user_type != 2:
        raise HTTPException(status_code=403, detail="仅管理员可以分配 MCP 权限")


@router.get("/{target_user_id}")
def get_access(
    target_user_id: int,
    user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    _require_admin(db, user_id)
    target = db.query(User).filter(User.id == target_user_id).first()
    if not target:
        raise HTTPException(status_code=404, detail="用户不存在")
    return {
        "code": "200",
        "msg": "ok",
        "data": {
            "user": {"id": target.id, "username": target.username},
            "servers": list_mcp_access(db, target_user_id),
        },
    }


@router.put("/{target_user_id}")
def update_access(
    target_user_id: int,
    body: McpAccessUpdate,
    user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    _require_admin(db, user_id)
    target = db.query(User).filter(User.id == target_user_id).first()
    if not target:
        raise HTTPException(status_code=404, detail="用户不存在")
    try:
        set_mcp_access(db, target_user_id, body.server, body.enabled)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "code": "200",
        "msg": "MCP 权限已更新",
        "data": {"userId": target_user_id, "server": body.server, "enabled": body.enabled},
    }
