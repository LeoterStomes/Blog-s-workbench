from contextvars import ContextVar, Token

from config import AI_API_KEY, AI_BASE_URL, AI_MODEL, BAIDU_API_KEY
from services.user_api_key_service import ApiRuntimeConfig


_runtime_config: ContextVar[ApiRuntimeConfig | None] = ContextVar(
    "workbench_runtime_api_config",
    default=None,
)


def default_api_runtime_config() -> ApiRuntimeConfig:
    return ApiRuntimeConfig(
        api_key=AI_API_KEY or "",
        base_url=AI_BASE_URL or "https://api.deepseek.com",
        model=AI_MODEL or "deepseek-chat",
        baidu_api_key=BAIDU_API_KEY or "",
    )


def current_api_runtime_config() -> ApiRuntimeConfig:
    return _runtime_config.get() or default_api_runtime_config()


def set_api_runtime_config(value: ApiRuntimeConfig) -> Token:
    return _runtime_config.set(value)


def reset_api_runtime_config(token: Token) -> None:
    _runtime_config.reset(token)
