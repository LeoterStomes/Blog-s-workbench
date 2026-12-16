from __future__ import annotations

import base64
import os
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy.orm import Session

from config import AI_API_KEY, AI_BASE_URL, AI_MODEL, BAIDU_API_KEY
from models import User, UserApiKey


USER_API_KEY_SPECS = (
    {
        "key": "AI_API_KEY",
        "label": "模型服务 API Key",
        "group": "模型服务",
        "description": "用于内容工作台的对话、总结和文档生成。",
        "sensitive": True,
        "placeholder": "例如：sk-...",
    },
    {
        "key": "AI_BASE_URL",
        "label": "OpenAI 兼容接口地址",
        "group": "模型服务",
        "description": "填写服务根地址；包含或不包含 /v1 都可以。",
        "sensitive": False,
        "placeholder": "https://api.deepseek.com",
    },
    {
        "key": "AI_MODEL",
        "label": "模型名称",
        "group": "模型服务",
        "description": "使用接口提供方要求的模型 ID。",
        "sensitive": False,
        "placeholder": "deepseek-chat",
    },
    {
        "key": "BAIDU_API_KEY",
        "label": "百度千帆搜索 Key",
        "group": "联网搜索",
        "description": "可选；配置后优先使用百度 AI 搜索。",
        "sensitive": True,
        "placeholder": "可选",
    },
)

_SPEC_BY_KEY = {item["key"]: item for item in USER_API_KEY_SPECS}
_ENV_DEFAULTS = {
    "AI_API_KEY": AI_API_KEY or "",
    "AI_BASE_URL": AI_BASE_URL or "https://api.deepseek.com",
    "AI_MODEL": AI_MODEL or "deepseek-chat",
    "BAIDU_API_KEY": BAIDU_API_KEY or "",
}
_ALLOW_USER_SYSTEM_FALLBACK = os.getenv("ALLOW_USER_API_KEY_FALLBACK", "false").lower() == "true"


@dataclass(frozen=True)
class ApiRuntimeConfig:
    api_key: str
    base_url: str
    model: str
    baidu_api_key: str = ""

    @property
    def chat_completions_url(self) -> str:
        base_url = self.base_url.rstrip("/")
        if base_url.endswith("/v1"):
            return f"{base_url}/chat/completions"
        return f"{base_url}/v1/chat/completions"

    @property
    def openai_base_url(self) -> str:
        base_url = self.base_url.rstrip("/")
        return base_url if base_url.endswith("/v1") else f"{base_url}/v1"


def _data_root() -> Path:
    configured = os.getenv("WORKBENCH_DATA_ROOT", "").strip()
    if configured:
        return Path(configured).expanduser().resolve()
    return (Path(__file__).resolve().parents[1] / ".workbench-data").resolve()


def _key_path() -> Path:
    return _data_root() / "secret_master.key"


def _load_or_create_master_key() -> bytes:
    key_path = _key_path()
    if key_path.exists():
        try:
            raw = key_path.read_bytes().strip()
            base64.urlsafe_b64decode(raw)
            return raw
        except Exception as exc:
            raise RuntimeError("本地密钥库凭据损坏，无法解密已保存的 API Key") from exc

    key_path.parent.mkdir(parents=True, exist_ok=True)
    raw = Fernet.generate_key()
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    try:
        descriptor = os.open(key_path, flags, 0o600)
    except FileExistsError:
        return key_path.read_bytes().strip()
    with os.fdopen(descriptor, "wb") as handle:
        handle.write(raw)
    return raw


def _fernet() -> Fernet:
    return Fernet(_load_or_create_master_key())


def _encrypt(value: str) -> str:
    return _fernet().encrypt(value.encode("utf-8")).decode("ascii")


def _decrypt(ciphertext: str) -> str:
    try:
        return _fernet().decrypt(ciphertext.encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError) as exc:
        raise RuntimeError("已保存的 API Key 无法解密，请重新填写") from exc


def _mask(value: str) -> str:
    if not value:
        return ""
    if len(value) <= 8:
        return "•" * len(value)
    return f"{'•' * 8}{value[-4:]}"


def _validate_value(key_name: str, value: str) -> str:
    if key_name not in _SPEC_BY_KEY:
        raise ValueError("不支持的密钥类型")
    value = value.strip()
    if any(ord(character) < 32 for character in value):
        raise ValueError("密钥不能包含控制字符")
    if len(value) > 4096:
        raise ValueError("密钥内容过长")
    if key_name == "AI_BASE_URL":
        parsed = urlparse(value)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError("接口地址必须是有效的 HTTP 或 HTTPS URL")
        if parsed.username or parsed.password:
            raise ValueError("接口地址不能包含用户名或密码")
        value = value.rstrip("/")
    elif key_name == "AI_MODEL":
        if not value or len(value) > 160 or not re.fullmatch(r"[A-Za-z0-9._:/+-]+", value):
            raise ValueError("模型名称格式无效")
    elif not value:
        raise ValueError("密钥不能为空")
    return value


def _rows_by_key(db: Session, user_id: int) -> dict[str, UserApiKey]:
    rows = db.query(UserApiKey).filter(UserApiKey.user_id == user_id).all()
    return {row.key_name: row for row in rows}


def _system_fallback_allowed(db: Session, user_id: int) -> bool:
    if _ALLOW_USER_SYSTEM_FALLBACK:
        return True
    user = db.query(User).filter(User.id == user_id).first()
    return bool(user and user.user_type == 2)


def list_user_api_keys(db: Session, user_id: int) -> list[dict]:
    rows = _rows_by_key(db, user_id)
    allow_fallback = _system_fallback_allowed(db, user_id)
    items = []
    for spec in USER_API_KEY_SPECS:
        row = rows.get(spec["key"])
        if row:
            value = _decrypt(row.encrypted_value)
            source = "user"
        else:
            allow_environment = allow_fallback or not spec["sensitive"]
            value = _ENV_DEFAULTS.get(spec["key"], "") if allow_environment else ""
            source = "environment" if value else "missing"
        items.append({
            **spec,
            "value": _mask(value) if spec["sensitive"] else value,
            "configured": bool(value),
            "source": source,
            "updated_at": row.updated_at.isoformat() if row and row.updated_at else None,
        })
    return items


def set_user_api_key(db: Session, user_id: int, key_name: str, value: str) -> bool:
    row = db.query(UserApiKey).filter(
        UserApiKey.user_id == user_id,
        UserApiKey.key_name == key_name,
    ).first()
    if not value.strip():
        if row:
            db.delete(row)
            db.commit()
        return False

    normalized = _validate_value(key_name, value)
    if row is None:
        row = UserApiKey(user_id=user_id, key_name=key_name)
        db.add(row)
    row.encrypted_value = _encrypt(normalized)
    row.value_hint = normalized[-4:]
    db.commit()
    return True


def clear_user_api_key(db: Session, user_id: int, key_name: str) -> None:
    if key_name not in _SPEC_BY_KEY:
        raise ValueError("不支持的密钥类型")
    row = db.query(UserApiKey).filter(
        UserApiKey.user_id == user_id,
        UserApiKey.key_name == key_name,
    ).first()
    if row:
        db.delete(row)
        db.commit()


def resolve_api_runtime_config(db: Session, user_id: int) -> ApiRuntimeConfig:
    rows = _rows_by_key(db, user_id)
    effective = dict(_ENV_DEFAULTS)
    if not _system_fallback_allowed(db, user_id):
        effective["AI_API_KEY"] = ""
        effective["BAIDU_API_KEY"] = ""
    for key_name, row in rows.items():
        if key_name in effective:
            effective[key_name] = _decrypt(row.encrypted_value)
    return ApiRuntimeConfig(
        api_key=effective["AI_API_KEY"],
        base_url=effective["AI_BASE_URL"] or "https://api.deepseek.com",
        model=effective["AI_MODEL"] or "deepseek-chat",
        baidu_api_key=effective["BAIDU_API_KEY"],
    )
