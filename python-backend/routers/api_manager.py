"""API Key 管理 —— 读写 .env 文件"""
import os
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from database import get_db
from auth import get_current_user_id
from models import User
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/admin/api-keys", tags=["API管理"])

_ENV_PATH = os.path.join(os.path.dirname(__file__), "..", ".env")

# 哪些 key 是 API 相关的（显示在管理面板）
API_KEYS = [
    {
        "key": "AI_API_KEY",
        "label": "模型服务 API Key",
        "group": "AI 默认值",
        "description": "普通用户未配置个人 Key 时使用的部署级兜底。",
        "placeholder": "sk-...",
    },
    {
        "key": "AI_BASE_URL",
        "label": "OpenAI 兼容接口地址",
        "group": "AI 默认值",
        "description": "系统默认的模型服务根地址。",
        "placeholder": "https://api.deepseek.com",
    },
    {
        "key": "AI_MODEL",
        "label": "默认模型名称",
        "group": "AI 默认值",
        "description": "普通用户未指定模型时使用。",
        "placeholder": "deepseek-chat",
    },
    {
        "key": "BAIDU_API_KEY",
        "label": "百度千帆搜索 Key",
        "group": "搜索默认值",
        "description": "系统默认的百度 AI 搜索凭证。",
        "placeholder": "可选",
    },
    {
        "key": "SMTP_HOST",
        "label": "SMTP 服务器",
        "group": "邮件服务",
        "description": "注册验证码与邮件通知使用的 SMTP 主机。",
        "placeholder": "smtp.qq.com",
    },
    {
        "key": "SMTP_PORT",
        "label": "SMTP 端口",
        "group": "邮件服务",
        "description": "常用端口为 587 或 465。",
        "placeholder": "587",
    },
    {
        "key": "SMTP_USER",
        "label": "发件邮箱地址",
        "group": "邮件服务",
        "description": "SMTP 登录账号和默认发件地址。",
        "placeholder": "name@example.com",
    },
    {
        "key": "SMTP_PASSWORD",
        "label": "邮箱授权码",
        "group": "邮件服务",
        "description": "邮箱服务商生成的 SMTP 授权码，不是登录密码。",
        "placeholder": "输入新授权码",
    },
    {
        "key": "SMTP_FROM_NAME",
        "label": "发件人名称",
        "group": "邮件服务",
        "description": "收件人看到的发件人展示名称。",
        "placeholder": "Ray的垃圾站",
    },
    {
        "key": "APP_ID",
        "label": "飞书 App ID",
        "group": "飞书服务",
        "description": "飞书开放平台应用的 App ID。",
        "placeholder": "cli_...",
    },
    {
        "key": "APP_SECRET",
        "label": "飞书 App Secret",
        "group": "飞书服务",
        "description": "飞书开放平台应用的 App Secret。",
        "placeholder": "输入新 Secret",
    },
]
_ALLOWED_KEYS = {item["key"] for item in API_KEYS}

# 敏感 key 值脱敏显示
SENSITIVE_KEYS = {"AI_API_KEY", "BAIDU_API_KEY", "SMTP_PASSWORD", "APP_SECRET", "JWT_SECRET"}


def _read_env() -> dict[str, str]:
    """读取 .env 为 dict"""
    result = {}
    if os.path.exists(_ENV_PATH):
        with open(_ENV_PATH, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                result[k.strip()] = v.strip()
    return result


def _write_env(data: dict[str, str]):
    """将 dict 写回 .env（保留注释和空行）"""
    if not os.path.exists(_ENV_PATH):
        return
    with open(_ENV_PATH, "r", encoding="utf-8") as f:
        lines = f.readlines()

    updated = set()
    for i, line in enumerate(lines):
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        k = stripped.split("=", 1)[0].strip()
        if k in data:
            lines[i] = f"{k}={data[k]}\n"
            updated.add(k)

    # 追加新 key
    for k, v in data.items():
        if k not in updated:
            lines.append(f"{k}={v}\n")

    with open(_ENV_PATH, "w", encoding="utf-8") as f:
        f.writelines(lines)


class ApiKeyUpdate(BaseModel):
    key: str = Field(min_length=1, max_length=64)
    value: str = Field(default="", max_length=4096)


def _require_admin(db: Session, user_id: int):
    user = db.query(User).filter(User.id == user_id).first()
    if not user or user.user_type != 2:
        raise HTTPException(status_code=403, detail="仅管理员可以管理部署级密钥")


@router.get("")
def list_keys(
    user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    """列出所有 API 相关配置"""
    _require_admin(db, user_id)
    env = _read_env()
    items = []
    for ak in API_KEYS:
        raw = env.get(ak["key"], "")
        display = "***" + raw[-4:] if raw and ak["key"] in SENSITIVE_KEYS else raw
        items.append({
            "key": ak["key"],
            "label": ak["label"],
            "group": ak["group"],
            "description": ak["description"],
            "placeholder": ak["placeholder"],
            "value": display,
            "is_sensitive": ak["key"] in SENSITIVE_KEYS,
        })
    return {"code": "200", "msg": "ok", "data": {"items": items}}


@router.put("")
def update_key(
    body: ApiKeyUpdate,
    user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    """更新单个配置项"""
    _require_admin(db, user_id)
    if body.key not in _ALLOWED_KEYS:
        raise HTTPException(status_code=400, detail="不支持的系统配置项")
    if any(ord(character) < 32 for character in body.value):
        raise HTTPException(status_code=400, detail="配置值不能包含换行或控制字符")
    env = _read_env()
    env[body.key] = body.value
    _write_env(env)
    return {"code": "200", "msg": f"{body.key} 已更新（需重启后端生效）", "data": None}
