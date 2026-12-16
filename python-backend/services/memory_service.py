"""跨会话记忆系统 — 基于 Mem0，自动提取/去重/合并事实"""
import hashlib
import os
os.environ["MEM0_TELEMETRY"] = "false"  # 关闭遥测
from mem0 import Memory
from config import EMBEDDING_MODEL
from services.runtime_api_config import current_api_runtime_config

# ChromaDB 持久化目录
_CHROMA_DIR = os.path.join(os.path.dirname(__file__), "..", "chroma_db")

# Mem0 配置
_memory_clients: dict[tuple[int, str], Memory] = {}


def _get_memory(user_id: int, runtime_config=None) -> Memory:
    runtime_config = runtime_config or current_api_runtime_config()
    if not runtime_config.api_key:
        raise RuntimeError("请先在“密钥管理”中配置模型服务 API Key")
    signature = hashlib.sha256(
        f"{runtime_config.api_key}\0{runtime_config.openai_base_url}\0{runtime_config.model}".encode("utf-8")
    ).hexdigest()
    cache_key = (user_id, signature)
    if cache_key in _memory_clients:
        return _memory_clients[cache_key]

    config = {
        "vector_store": {
            "provider": "chroma",
            "config": {
                "collection_name": "mem0_core",
                "path": _CHROMA_DIR,
            },
        },
        "llm": {
            "provider": "openai",
            "config": {
                "api_key": runtime_config.api_key,
                "model": runtime_config.model,
                "openai_base_url": runtime_config.openai_base_url,
                "temperature": 0.1,
                "max_tokens": 500,
            },
        },
        "embedder": {
            "provider": "huggingface",
            "config": {
                "model": EMBEDDING_MODEL or "BAAI/bge-small-zh-v1.5",
            },
        },
        "history_db_path": os.path.join(_CHROMA_DIR, "mem0_history.db"),
    }

    client = Memory.from_config(config)
    _memory_clients[cache_key] = client
    print(f"[Mem0] 记忆系统已初始化 (user={user_id})")
    return client


def add_memory(text: str, user_id: int, runtime_config=None):
    """添加对话消息到记忆（Mem0 自动提取事实、去重、合并）"""
    try:
        m = _get_memory(user_id, runtime_config)
        m.add(text, user_id=str(user_id))
    except Exception as e:
        print(f"[Mem0] add error: {e}")


def search_memories(user_id: int, query: str, limit: int = 5, runtime_config=None) -> list[str]:
    """搜索用户记忆，返回相关事实列表"""
    try:
        m = _get_memory(user_id, runtime_config)
        results = m.search(query, filters={"user_id": str(user_id)}, limit=limit)
        items = results.get("results", []) if isinstance(results, dict) else results
        memories = []
        for r in items:
            mem = r.get("memory", "") if isinstance(r, dict) else str(r)
            if mem and mem.strip():
                memories.append(mem.strip())
        return memories
    except Exception as e:
        print(f"[Mem0] search error: {e}")
        return []


def get_all_memories(user_id: int) -> list[dict]:
    """获取用户所有记忆"""
    try:
        m = _get_memory(user_id)
        return m.get_all(user_id=str(user_id))
    except Exception:
        return []


def delete_all(user_id: int):
    """删除用户所有记忆"""
    try:
        m = _get_memory(user_id)
        m.delete_all(user_id=str(user_id))
    except Exception:
        pass
