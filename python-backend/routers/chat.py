import json
import re
import asyncio
import copy
import time
import uuid
from datetime import datetime, timezone

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Query
from fastapi.responses import StreamingResponse, Response
from sqlalchemy.orm import Session

from database import get_db, SessionLocal
from models import ConsultationSession, ConsultationMessage, ConsultationTaskEvent
from schemas import ChatSessionStartRequest, ChatTaskStatusRequest, ChatConfirmationRequest
from auth import get_current_user_id, verify_token
from services.runtime_api_config import (
    current_api_runtime_config,
    reset_api_runtime_config,
    set_api_runtime_config,
)
from services.user_api_key_service import resolve_api_runtime_config
from services.agent_service import (
    TOOLS_SCHEMA,
    agent_mode_instruction,
    execute_tool,
    filter_tools_by_mode,
    normalize_agent_mode,
)
from services.mcp_client import load_mcp_servers, get_mcp_tools, call_mcp_tool
from services.asset_service import (
    capability_state_map,
    filter_enabled_mcp_tools,
    imported_prompt_context,
    imported_skill_index,
)
from services.workflow_service import tool_result_workflow_meta
from services.task_event_service import append_task_event, serialize_task_event
from services.local_file_service import normalize_authorized_roots
from services.local_file_grant_service import (
    clear_session_local_roots,
    get_session_local_roots,
    grant_local_access_requests,
    list_persistent_local_grants,
    set_session_local_roots,
)
from services.mcp_access_service import filter_mcp_tools_for_user, is_mcp_tool_allowed
from services.capability_override_service import prompt_overrides_for_user

# ── 加载 MCP Server ──
_mcp_servers = load_mcp_servers()
_MCP_TOOLS = get_mcp_tools()
if _MCP_TOOLS:
    print(f"[MCP] Loaded {len(_MCP_TOOLS)} external tools from {len(_mcp_servers)} servers")

# ── 预加载 RAG 嵌入模型，避免首次对话等待 ──
def _preload_embedding():
    try:
        from services.rag_service import _get_embedding_fn
        _get_embedding_fn()
    except Exception:
        pass
import threading
threading.Thread(target=_preload_embedding, daemon=True).start()
ALL_TOOLS = list(TOOLS_SCHEMA) + _MCP_TOOLS

router = APIRouter(prefix="/api/psychological-chat", tags=["AI聊天"])

DEFAULT_TOOL_TIMEOUT_SECONDS = 15.0
TOOL_TIMEOUTS = {
    "search_web": 30.0,
    "read_url": 30.0,
    "web_fetch": 30.0,
    "read_document": 30.0,
    "extract_images": 30.0,
    "list_local_files": 30.0,
    "read_local_file": 30.0,
    "generate_presentation": 120.0,
    "news_research": 120.0,
    "generate_weekly_video": 300.0,
}


def tool_timeout_seconds(name: str) -> float:
    """Keep slow research and generation tools from using the default short budget."""
    return TOOL_TIMEOUTS.get(str(name or ""), DEFAULT_TOOL_TIMEOUT_SECONDS)

# ── Prompt/Skill 组装（services/prompt_builder.py，skill 按需注入）──
from services.prompt_builder import build_system_prompt as _build_prompt

# 每个会话上一轮的 prompt/skill 匹配结果（跟进消息无命中时继承）
_session_matches: dict[int, dict] = {}

MAX_TOOL_ROUNDS = 18  # 兜底值，配合连续 3 次失败断路器
MARKDOWN_RESPONSE_RULES = """

## Markdown 回复格式
- 正式回答使用标准 GitHub Flavored Markdown；标题标记后必须有空格。
- 多个条目需要对照相同字段、批量修改或多列说明时，优先使用 Markdown 表格。
- 标题和表格必须各自独占一行，表格前后保留空行，分隔行使用标准 `|---|`。
- 不要在表格行末添加反斜杠续行，不要用 `&#x20;` 等 HTML 实体填补表格格式。
- 单个结论、简短说明或自然对话不需要为了形式强行使用表格。
"""


async def _compress_and_store(session_id: int, user_id: int, runtime_config=None):
    """异步保存会话到 Mem0 记忆（自动提取事实/去重/合并）"""
    try:
        db = SessionLocal()
        msgs = db.query(ConsultationMessage).filter(
            ConsultationMessage.session_id == session_id
        ).order_by(ConsultationMessage.created_at.asc()).all()
        if len(msgs) < 3:
            return
        # 拼接最近 10 条消息，让 Mem0 自动提取事实
        lines = []
        for m in msgs[-10:]:
            role = "用户" if m.sender_type == 1 else "AI"
            lines.append(f"{role}: {m.content[:300]}")
        text = "\n".join(lines)
        from services.memory_service import add_memory
        add_memory(text, user_id, runtime_config)
    except Exception:
        pass
    finally:
        try:
            db.close()
        except Exception:
            pass


# ── 权限控制 ──
WRITE_TOOLS = {
    "create_draft",
    "export_file",
    "update_article",
    "apply_humanized_article",
    "set_status",
    "delete_article",
    "submit_capability_draft",
    "create_article_from_note",
}  # 仅 admin(user_type=2) 可用的工具
USER_WRITE_TOOLS = {
    "patch_note",
}  # 当前用户可写自己的数据，但仍需确认
CONFIRMATION_TOOLS = WRITE_TOOLS | USER_WRITE_TOOLS | {
    "make_mindmap",
    "generate_presentation",
    "generate_weekly_video",
    "request_local_file_access",
}
CONFIRMATION_TIMEOUT_SECONDS = 600
LOCAL_FILE_REQUEST_TOOL = "request_local_file_access"
LOCAL_FILE_TOOLS = {"list_local_files", "read_local_file"}
_pending_confirmations: dict[str, dict] = {}
_session_auto_confirm_tools: dict[int, set[str]] = {}
_session_auto_confirm_seen: dict[int, float] = {}
SESSION_AUTO_CONFIRM_TTL_SECONDS = 24 * 60 * 60
MAX_SESSION_AUTO_CONFIRM_ENTRIES = 500


def remember_session_auto_confirmations(session_id: int, tool_names: set[str]) -> None:
    _cleanup_session_auto_confirmations()
    allowed = {name for name in tool_names if name in USER_WRITE_TOOLS}
    if allowed:
        _session_auto_confirm_tools.setdefault(session_id, set()).update(allowed)
        _session_auto_confirm_seen[session_id] = time.monotonic()


def requires_confirmation(session_id: int, tool_name: str) -> bool:
    _cleanup_session_auto_confirmations()
    if session_id in _session_auto_confirm_seen:
        _session_auto_confirm_seen[session_id] = time.monotonic()
    return (
        tool_name in CONFIRMATION_TOOLS
        and tool_name not in _session_auto_confirm_tools.get(session_id, set())
    )


def trusted_local_file_roots(db: Session, user_id: int, session_id: int) -> list[str]:
    persistent_roots = list_persistent_local_grants(db, user_id)
    task_roots = get_session_local_roots(session_id)
    return normalize_authorized_roots([*persistent_roots, *task_roots])


def _cleanup_session_auto_confirmations() -> None:
    now = time.monotonic()
    expired = [
        session_id
        for session_id, seen_at in _session_auto_confirm_seen.items()
        if now - seen_at > SESSION_AUTO_CONFIRM_TTL_SECONDS
    ]
    for session_id in expired:
        _session_auto_confirm_tools.pop(session_id, None)
        _session_auto_confirm_seen.pop(session_id, None)
    if len(_session_auto_confirm_seen) <= MAX_SESSION_AUTO_CONFIRM_ENTRIES:
        return
    oldest = sorted(
        _session_auto_confirm_seen,
        key=_session_auto_confirm_seen.get,
    )[:len(_session_auto_confirm_seen) - MAX_SESSION_AUTO_CONFIRM_ENTRIES]
    for session_id in oldest:
        _session_auto_confirm_tools.pop(session_id, None)
        _session_auto_confirm_seen.pop(session_id, None)

def _filter_tools_for_user(
    db: Session,
    user_id: int,
    agent_mode: str = "execute",
    allow_local_files: bool = False,
) -> list[dict]:
    """根据用户角色与 Harness 模式过滤工具；未知模式按只读处理。"""
    from models import User
    user = db.query(User).filter(User.id == user_id).first()
    is_admin = user and user.user_type == 2
    mode = normalize_agent_mode(agent_mode)
    allow_local_files = bool(allow_local_files and is_admin)
    base_tools = []
    for tool in TOOLS_SCHEMA:
        name = tool["function"]["name"]
        if not is_admin and (
            name in LOCAL_FILE_TOOLS or name == LOCAL_FILE_REQUEST_TOOL
        ):
            continue
        if not allow_local_files and name in LOCAL_FILE_TOOLS:
            continue
        base_tools.append(tool)
    allowed_base_tools = (
        base_tools
        if is_admin
        else [t for t in base_tools if t["function"]["name"] not in WRITE_TOOLS]
    )
    tools = filter_tools_by_mode(allowed_base_tools, mode)
    if mode == "execute":
        tools = tools + filter_mcp_tools_for_user(db, user_id, get_mcp_tools())
    return tools

def _now():
    """返回当前本地时间（naive，MySQL 兼容）"""
    return datetime.now(timezone.utc).astimezone().replace(tzinfo=None)


@router.post("/session/start")
def start_session(
    req: ChatSessionStartRequest,
    user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db), #利用fastapi 进行数据库连接的自动注入
):
    title = req.sessionTitle or req.initialMessage or "新对话"    #agent 对话的标题截取，没有标题自动用首条消息当标题
    title = title[:30]  #阶段限制，防止会话列表过大；限制30个字符

    session = ConsultationSession(
        user_id=user_id,
        session_title=title,
        started_at=_now(),
    )
    db.add(session)
    db.commit()
    db.refresh(session)

    if req.initialMessage:
        msg = ConsultationMessage(
            session_id=session.id,
            sender_type=1,
            content=req.initialMessage,
            created_at=_now(),
        )
        db.add(msg)
        db.commit()

    return {"code": "200", "msg": "操作成功", "data": {"id": str(session.id)}}


# ── 会话历史 ──

@router.get("/session/list")
def list_sessions(
    user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    """列出当前用户的所有会话"""
    sessions = (
        db.query(ConsultationSession)
        .filter(ConsultationSession.user_id == user_id)
        .order_by(ConsultationSession.started_at.desc())
        .limit(50)
        .all()
    )
    result = []
    for s in sessions:
        # 取第一条用户消息作为预览
        first_msg = (
            db.query(ConsultationMessage)
            .filter(ConsultationMessage.session_id == s.id, ConsultationMessage.sender_type == 1)
            .order_by(ConsultationMessage.created_at.asc())
            .first()
        )
        result.append({
            "id": str(s.id),
            "title": s.session_title or "新对话",
            "preview": (first_msg.content[:60] if first_msg else ""),
            "startedAt": s.started_at.isoformat() if s.started_at else "",
        })
    return {"code": "200", "msg": "ok", "data": result}


@router.get("/session/{session_id}/messages")
def get_session_messages(
    session_id: str,
    user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    """加载某个会话的所有消息（用于恢复历史）"""
    try:
        sid_int = int(session_id)
    except (ValueError, TypeError):
        return {"code": "400", "msg": "会话ID格式错误", "data": None}

    # 验证会话属于当前用户
    session = db.query(ConsultationSession).filter(
        ConsultationSession.id == sid_int,
        ConsultationSession.user_id == user_id,
    ).first()
    if not session:
        return {"code": "404", "msg": "会话不存在", "data": None}

    # 只返回用户/AI 对话消息，工具执行记录（sender_type 3/4）不回放给前端
    messages = (
        db.query(ConsultationMessage)
        .filter(
            ConsultationMessage.session_id == sid_int,
            ConsultationMessage.sender_type.in_([1, 2]),
        )
        .order_by(ConsultationMessage.created_at.asc())
        .all()
    )
    result = []
    for m in messages:
        result.append({
            "role": "user" if m.sender_type == 1 else "assistant",
            "content": m.content,
            "createdAt": m.created_at.isoformat() if m.created_at else "",
        })
    return {"code": "200", "msg": "ok", "data": result}


@router.get("/session/{session_id}/task-state")
def get_task_state(
    session_id: str,
    user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    try:
        sid_int = int(session_id)
    except (ValueError, TypeError):
        return {"code": "400", "msg": "会话ID格式错误", "data": None}

    session = db.query(ConsultationSession).filter(
        ConsultationSession.id == sid_int,
        ConsultationSession.user_id == user_id,
    ).first()
    if not session:
        return {"code": "404", "msg": "会话不存在", "data": None}

    events = (
        db.query(ConsultationTaskEvent)
        .filter(ConsultationTaskEvent.session_id == sid_int)
        .order_by(ConsultationTaskEvent.id.asc())
        .all()
    )
    pending_confirmations: dict[str, dict] = {}
    task_status = "idle"
    for event in events:
        payload = serialize_task_event(event)["payload"]
        if event.event_type == "status":
            task_status = str(payload.get("state") or task_status)
        elif event.event_type == "confirmation_required":
            confirmation_id = str(payload.get("confirmationId") or "")
            if confirmation_id:
                pending_confirmations[confirmation_id] = {
                    **payload,
                    "confirmationId": confirmation_id,
                    "createdAt": event.created_at.isoformat() if event.created_at else "",
                }
        elif event.event_type == "confirmation_decision":
            pending_confirmations.pop(str(payload.get("confirmationId") or ""), None)

    pending_confirmation = next(reversed(pending_confirmations.values()), None) if pending_confirmations else None
    if pending_confirmation:
        pending_confirmation["live"] = pending_confirmation["confirmationId"] in _pending_confirmations
        if not pending_confirmation["live"]:
            task_status = "paused"

    return {
        "code": "200",
        "msg": "ok",
        "data": {
            "status": task_status,
            "events": [serialize_task_event(event) for event in events],
            "pendingConfirmation": pending_confirmation,
        },
    }


@router.post("/session/{session_id}/task-status")
async def update_task_status(
    session_id: str,
    req: ChatTaskStatusRequest,
    user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    if req.status not in {"paused", "cancelled"}:
        return {"code": "400", "msg": "不支持的任务状态", "data": None}
    try:
        sid_int = int(session_id)
    except (ValueError, TypeError):
        return {"code": "400", "msg": "会话ID格式错误", "data": None}
    session = db.query(ConsultationSession).filter(
        ConsultationSession.id == sid_int,
        ConsultationSession.user_id == user_id,
    ).first()
    if not session:
        return {"code": "404", "msg": "会话不存在", "data": None}

    if req.status in {"paused", "cancelled"}:
        for entry in _pending_confirmations.values():
            if entry.get("session_id") == sid_int and entry.get("user_id") == user_id:
                entry["decision"] = "reject"
                entry["event"].set()
    if req.status == "cancelled":
        clear_session_local_roots(sid_int)
        _session_auto_confirm_tools.pop(sid_int, None)
        _session_auto_confirm_seen.pop(sid_int, None)
    append_task_event(sid_int, "status", {"state": req.status}, status=req.status)
    return {"code": "200", "msg": "ok", "data": {"status": req.status}}


@router.post("/session/{session_id}/confirmation")
async def resolve_confirmation(
    session_id: str,
    req: ChatConfirmationRequest,
    user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    if req.decision not in {"approve", "reject"}:
        return {"code": "400", "msg": "确认操作无效", "data": None}
    try:
        sid_int = int(session_id)
    except (ValueError, TypeError):
        return {"code": "400", "msg": "会话ID格式错误", "data": None}
    session = db.query(ConsultationSession).filter(
        ConsultationSession.id == sid_int,
        ConsultationSession.user_id == user_id,
    ).first()
    if not session:
        return {"code": "404", "msg": "会话不存在", "data": None}

    entry = _pending_confirmations.get(req.confirmationId)
    if not entry or entry.get("session_id") != sid_int or entry.get("user_id") != user_id:
        return {"code": "409", "msg": "该确认已失效，请恢复任务后重试", "data": None}
    entry["decision"] = req.decision
    entry["scope"] = req.scope if req.scope in {"task", "always"} else "task"
    entry["event"].set()
    append_task_event(
        sid_int,
        "confirmation_decision",
        {
            "confirmationId": req.confirmationId,
            "decision": req.decision,
            "scope": entry["scope"],
        },
        status=req.decision,
    )
    return {"code": "200", "msg": "ok", "data": {"decision": req.decision}}


@router.delete("/session/{session_id}")
def delete_session(
    session_id: str,
    user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    """删除指定会话及其所有消息"""
    try:
        sid_int = int(session_id)
    except (ValueError, TypeError):
        return {"code": "400", "msg": "会话ID格式错误", "data": None}

    session = db.query(ConsultationSession).filter(
        ConsultationSession.id == sid_int,
        ConsultationSession.user_id == user_id,
    ).first()
    if not session:
        return {"code": "404", "msg": "会话不存在", "data": None}

    # 删除所有消息
    db.query(ConsultationMessage).filter(
        ConsultationMessage.session_id == sid_int
    ).delete()
    db.query(ConsultationTaskEvent).filter(
        ConsultationTaskEvent.session_id == sid_int
    ).delete()
    # 删除会话
    db.delete(session)
    _session_matches.pop(sid_int, None)  # 清理 prompt/skill 匹配缓存
    clear_session_local_roots(sid_int)
    _session_auto_confirm_tools.pop(sid_int, None)
    _session_auto_confirm_seen.pop(sid_int, None)
    db.commit()

    return {"code": "200", "msg": "已删除", "data": None}


@router.post("/stream")
async def stream_chat(
    request: Request,
    user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    try:
        runtime_config = resolve_api_runtime_config(db, user_id)
    except RuntimeError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    if not runtime_config.api_key:
        async def missing_key_events():
            message = "请先在“密钥管理”中配置模型服务 API Key"
            yield f"event: error\ndata: {json.dumps({'message': message}, ensure_ascii=False)}\n\n"
            yield "event: done\ndata: {}\n\n"

        return StreamingResponse(
            missing_key_events(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    raw_body = await request.body()
    try:
        body = json.loads(raw_body)
    except (UnicodeDecodeError, json.JSONDecodeError):
        # Windows 终端/curl 可能发送 GBK 编码的中文，尝试回退解码
        try:
            body = json.loads(raw_body.decode("gbk", errors="replace"))
        except Exception:
            body = json.loads(raw_body.decode("latin-1", errors="replace"))
    session_id = body.get("sessionId", "")
    user_message = body.get("userMessage", "")
    agent_mode = normalize_agent_mode(body.get("agentMode"))
    is_resume = bool(body.get("resume"))
    # Local paths are never accepted directly from the request body. They must
    # come from a persisted grant or a server-side confirmation.
    file_roots: list[str] = []

    if not session_id or not user_message:
        return {"code": "400", "msg": "参数缺失", "data": None}

    # 校验 session_id 类型
    try:
        sid_int = int(session_id)
    except (ValueError, TypeError):
        return {"code": "400", "msg": "会话ID格式错误", "data": None}

    session = db.query(ConsultationSession).filter(
        ConsultationSession.id == sid_int,
        ConsultationSession.user_id == user_id,
    ).first()
    if not session:
        return {"code": "404", "msg": "会话不存在", "data": None}

    # Resume requests reuse the existing task context and should not create a
    # visible synthetic user message in the conversation.
    if not is_resume:
        user_msg = ConsultationMessage(
            session_id=sid_int,
            sender_type=1,
            content=user_message,
            created_at=_now(),
        )
        db.add(user_msg)
        db.commit()
    append_task_event(
        sid_int,
        "status",
        {"state": "running", "resume": is_resume},
        status="running",
    )

    # Load history — 滑动窗口：最近5条原文 + 之前压缩为摘要
    all_history = (
        db.query(ConsultationMessage)
        .filter(ConsultationMessage.session_id == sid_int)
        .order_by(ConsultationMessage.created_at.desc())
        .all()
    )[::-1]

    from models import User
    current_user = db.query(User).filter(User.id == user_id).first()
    if not current_user or current_user.user_type != 2:
        file_roots = []
    else:
        file_roots = trusted_local_file_roots(db, user_id, sid_int)
    user_ctx = ""
    if current_user:
        if current_user.user_type == 2:
            user_ctx = (
                f"\n## 当前用户（博主/管理员）\n"
                f"用户名: {current_user.username}，昵称: {current_user.nickname or '未设置'}。\n"
                f"这是博客的站长，最高权限。像私人助理对老板：用\"您\"，专业高效，\n"
                f"主动汇报站点情况、提出运营建议、快速执行指令。"
            )
        else:
            user_ctx = (
                f"\n## 当前用户（读者）\n"
                f"用户名: {current_user.username}，昵称: {current_user.nickname or '未设置'}。\n"
                f"像热情的导览员对访客：用\"你\"，亲切友好，\n"
                f"主动推荐好文章、耐心解答问题、引导探索博客。"
            )

    now_str = _now().strftime("%Y年%m月%d日 %H:%M (星期%w)").replace('星期0','周日').replace('星期1','周一').replace('星期2','周二').replace('星期3','周三').replace('星期4','周四').replace('星期5','周五').replace('星期6','周六')
    local_file_ctx = (
        "\n## 本地文件权限\n"
        "本地文件权限由用户按任务授予。用户提到本机绝对路径、下载目录或本地文档而目标尚未出现在已授权目录中时，"
        f"必须先调用 `{LOCAL_FILE_REQUEST_TOOL}` 主动申请该文件或其父目录的只读访问；"
        "不得声称已经访问，也不得要求用户重新上传已有文件。"
        "用户批准后，下一轮再调用 list_local_files/read_local_file。"
    )
    if file_roots:
        local_file_ctx = (
            "\n## 用户已授权的本地目录\n"
            + "\n".join(f"- {root}" for root in file_roots)
            + "\n只能使用 `list_local_files` 和 `read_local_file` 访问这些目录内的文件。"
            "这是只读权限；不得声称可以移动、编辑或删除本机文件。"
            "当用户要求查看本地电脑文件时，直接调用工具，不要要求用户再次上传。"
            f"若用户给出的路径在这些目录之外，调用 `{LOCAL_FILE_REQUEST_TOOL}` 主动申请，不要自行扩大权限。"
        )

    # 检索跨会话记忆
    memory_ctx = ""
    try:
        from services.memory_service import search_memories
        memories = search_memories(user_id, user_message, limit=3, runtime_config=runtime_config)
        if memories:
            memory_ctx = "\n## 历史记忆（来自你与用户之前的对话，可供参考）\n"
            memory_ctx += "以下是用户之前聊过的话题摘要，如果当前问题与之相关可以引用：\n"
            for i, m in enumerate(memories, 1):
                memory_ctx += f"{i}. {m}\n"
            memory_ctx += "注：这些是历史总结，仅供参考，不要逐条回复。\n"
    except Exception:
        pass

    # 触发匹配文本：当前消息 + 最近 2 条用户消息（跟进问题也能命中上下文）
    recent_user_texts = [m.content or "" for m in all_history if m.sender_type == 1][-3:]
    match_text = " ".join(recent_user_texts).lower()
    capability_states = capability_state_map(db, user_id)
    disabled_capabilities = {
        capability_id for capability_id, enabled in capability_states.items() if not enabled
    }
    sys_prompt, matches = _build_prompt(
        match_text,
        _session_matches.get(sid_int),
        disabled_capabilities,
        prompt_overrides=prompt_overrides_for_user(db, user_id),
    )
    if matches["prompts"] or matches["skills"]:
        _session_matches[sid_int] = matches
        if len(_session_matches) > 500:  # 防无界增长
            _session_matches.clear()
    custom_prompt = imported_prompt_context(db, user_id, match_text)
    custom_skills = imported_skill_index(db, user_id)
    if custom_prompt:
        sys_prompt += "\n\n" + custom_prompt
    if custom_skills:
        sys_prompt += "\n\n" + custom_skills

    messages = [
        {
            "role": "system",
            "content": (
                sys_prompt
                + f"\n当前时间：{now_str}"
                + agent_mode_instruction(agent_mode)
                + MARKDOWN_RESPONSE_RULES
                + user_ctx
                + memory_ctx
                + local_file_ctx
            ),
        },
    ]

    KEEP_RECENT = 5
    # 分离工具记录和对话消息
    user_ai_history = [m for m in all_history if m.sender_type in (1, 2)]
    tool_history = [m for m in all_history if m.sender_type in (3, 4)]  # 3=工具计数, 4=工具结果

    if len(user_ai_history) > KEEP_RECENT:
        older = user_ai_history[:-KEEP_RECENT]
        recent = user_ai_history[-KEEP_RECENT:]
        lines = ["[历史摘要：仅供背景参考，与当前问题无关则忽略；与其他记忆冲突时以更新的信息为准。只回复最新消息]"]
        for m in older:
            role = "用户" if m.sender_type == 1 else "AI"
            preview = (m.content or "")[:80].replace("\n", " ")
            lines.append(f"{role}: {preview}")
        messages.append({"role": "system", "content": "\n".join(lines)})
        for msg in recent:
            role = "user" if msg.sender_type == 1 else "assistant"
            messages.append({"role": role, "content": msg.content})
    else:
        for msg in user_ai_history:
            role = "user" if msg.sender_type == 1 else "assistant"
            messages.append({"role": role, "content": msg.content})

    # 注入工具执行记录（包含搜索结果内容，让"继续"知道之前搜了什么）
    if tool_history:
        tool_ctx = "上一轮已执行工具的结果（与当前问题相关才使用；不要重复调用已成功的相同工具）：\n" + "\n".join(m.content[:200] for m in tool_history[-8:])
        messages.insert(1, {"role": "system", "content": tool_ctx})

    if is_resume:
        saved_events = (
            db.query(ConsultationTaskEvent)
            .filter(ConsultationTaskEvent.session_id == sid_int)
            .order_by(ConsultationTaskEvent.id.desc())
            .limit(80)
            .all()
        )[::-1]
        resume_lines = [
            "## 恢复执行",
            "用户正在恢复此前暂停或失败的任务。请基于已有上下文继续完成，不要重复已经成功的写操作；"
            "如果上一项操作结果不明确，先核验状态再决定是否重试。",
        ]
        for saved_event in saved_events:
            payload = serialize_task_event(saved_event)["payload"]
            if saved_event.event_type == "thinking" and payload.get("text"):
                resume_lines.append(f"- 计划记录：{str(payload['text'])[-600:]}")
            elif saved_event.event_type == "tool_result":
                resume_lines.append(
                    f"- {payload.get('tool', '工具')}：{saved_event.status or payload.get('status', 'done')}，"
                    f"{payload.get('summary', '')}"
                )
            elif saved_event.event_type == "confirmation_decision":
                resume_lines.append(f"- 用户确认：{payload.get('decision', '')}")
        messages.append({"role": "system", "content": "\n".join(resume_lines)})

    available_tools = _filter_tools_for_user(
        db,
        user_id,
        agent_mode,
        allow_local_files=bool(file_roots),
    )
    available_tools = filter_enabled_mcp_tools(available_tools, disabled_capabilities)
    allowed_tool_names = {
        tool["function"]["name"]
        for tool in available_tools
        if tool.get("function", {}).get("name")
    }

    async def event_generator_impl():
        nonlocal file_roots
        full_content = ""
        current_messages = messages
        plan_fragments: list[str] = []
        plan_flush_state = {"chars": 0, "last": time.monotonic()}
        tool_rounds = 0
        consecutive_failures = 0
        called_tools: set[str] = set()  # 去重：已调用的工具+参数
        tool_counts: dict[str, int] = {}  # 每类工具调用次数
        failed_urls: dict[str, str] = {}  # 本轮已读取失败的 URL → 错误摘要（跨工具防重试）
        call_started_at: dict[str, str] = {}
        URL_FETCH_TOOLS = {"read_url", "web_fetch", "read_document", "summarize_url", "extract_images"}

        def _norm_url(u: str) -> str:
            return (u or "").rstrip("/").split("?")[0].split("#")[0][:200]
        had_any_tool_calls = False  # 本轮是否调用过任何工具
        round_tasks: list[asyncio.Task] = []  # 当前轮次的并行任务，新一轮开始前取消
        MAX_SEARCH_CALLS = 8   # 联网搜索上限
        MAX_READ_CALLS = 8     # 读网页上限
        MAX_TOTAL_TOOLS = 30   # 单轮总工具硬上限（支持分页遍历完整文章库）
        BATCH_TIMEOUT = 300.0   # 并行批次总超时（需容纳视频生成）

        def thinking_sse(text: str) -> str:
            if text:
                plan_fragments.append(text)
                plan_flush_state["chars"] += len(text)
                now_monotonic = time.monotonic()
                if (
                    plan_flush_state["chars"] >= 400
                    or now_monotonic - plan_flush_state["last"] >= 2.0
                ):
                    flush_plan_event()
            return f"event: thinking\ndata: {json.dumps({'text': text}, ensure_ascii=False)}\n\n"

        def flush_plan_event() -> None:
            text = "".join(plan_fragments).strip()
            plan_fragments.clear()
            plan_flush_state["chars"] = 0
            plan_flush_state["last"] = time.monotonic()
            if text:
                append_task_event(
                    sid_int,
                    "thinking",
                    {"text": text},
                    status="done",
                )

        try:
            while tool_rounds < MAX_TOOL_ROUNDS:
                tool_rounds += 1
                if consecutive_failures >= 6:
                    yield thinking_sse("多次执行出错，用已有信息整理回答")
                    break
                # 状态心跳：让用户看到 Agent 正在做什么（而非长时间无反馈）
                if tool_rounds == 1:
                    yield thinking_sse("正在思考，规划下一步…")
                else:
                    yield thinking_sse("已获取结果，正在整理…")
                accumulated_tool_calls: dict[int, dict] = {}  # index -> {name, args}
                round_text = ""  # 本轮文本：有工具调用的轮次视为思考过程，不进最终回复

                async with httpx.AsyncClient(timeout=httpx.Timeout(60.0, read=45.0)) as client:
                    request_json = {
                        "model": runtime_config.model,
                        "messages": current_messages,
                        "stream": True,
                    }
                    # 根据用户角色过滤工具
                    if tool_rounds <= MAX_TOOL_ROUNDS:
                        request_json["tools"] = available_tools
                        request_json["tool_choice"] = "auto"

                    async with client.stream(
                        "POST",
                        runtime_config.chat_completions_url,
                        headers={
                            "Authorization": f"Bearer {runtime_config.api_key}",
                            "Content-Type": "application/json",
                        },
                        json=request_json,
                    ) as response:
                        # 检查 HTTP 状态：模型服务异常时显式重试，不再静默吞掉
                        if response.status_code != 200:
                            consecutive_failures += 2
                            yield thinking_sse(f"模型服务异常（HTTP {response.status_code}），正在重试…")
                            continue
                        async for line in response.aiter_lines():
                            if not line.startswith("data: "):
                                continue
                            data_str = line[6:]
                            if data_str == "[DONE]":
                                break
                            try:
                                chunk = json.loads(data_str)
                                delta = chunk["choices"][0].get("delta", {})

                                # 深度思考（reasoning_content）→ 实时推给前端思考卡片
                                reasoning = delta.get("reasoning_content")
                                if reasoning:
                                    yield thinking_sse(reasoning)

                                # 处理工具调用（先检测，因为有工具调用时内容要扣住）
                                tc_list = delta.get("tool_calls")
                                if tc_list:
                                    for tc in tc_list:
                                        idx = tc.get("index", 0)
                                        if idx not in accumulated_tool_calls:
                                            accumulated_tool_calls[idx] = {
                                                "id": tc.get("id", ""),
                                                "name": "",
                                                "args": "",
                                            }
                                        entry = accumulated_tool_calls[idx]
                                        if tc.get("id"):
                                            entry["id"] = tc["id"]
                                        if tc.get("function", {}).get("name"):
                                            entry["name"] = tc["function"]["name"]
                                        if tc.get("function", {}).get("arguments"):
                                            entry["args"] += tc["function"]["arguments"]

                                # 处理文本内容
                                content = delta.get("content", "")
                                if content:
                                    # 过滤 DeepSeek 误输出的原始 XML 工具调用标签
                                    if '<' in content and ('name=' in content or 'string=' in content or '</' in content):
                                        content = re.sub(r'<[^>]*(?:name|string|invoke|parameter|tool_calls|function_calls|xml)[^>]*>[\s\S]*?</[^>]*>', '', content)
                                        content = re.sub(r'<[^>]*(?:tool_calls|invoke|parameter)[^>]*/?>', '', content)
                                        content = re.sub(r'</[^>]*>', '', content)
                                        content = content.strip()
                                    if content.strip():
                                        round_text += content
                                        # 工具调用过程中的文本发 thinking（折叠），不影响最终正文
                                        if accumulated_tool_calls:
                                            yield thinking_sse(content)
                                        else:
                                            yield f"event: message\ndata: {json.dumps({'text': content})}\n\n"
                                        await asyncio.sleep(0.01)
                            except (json.JSONDecodeError, KeyError, IndexError):
                                continue

                # 如果有工具调用，执行它们
                if accumulated_tool_calls:
                    had_any_tool_calls = True
                    flush_plan_event()
                    # 本轮文本属于思考过程，保留在对话历史中供模型参考，但不计入最终回复
                    # 构建 assistant 消息（含 tool_calls）
                    assistant_msg = {"role": "assistant", "content": round_text or None}
                    tc_formatted = []
                    for idx in sorted(accumulated_tool_calls.keys()):
                        tc = accumulated_tool_calls[idx]
                        try:
                            args_parsed = json.loads(tc["args"])
                        except json.JSONDecodeError:
                            args_parsed = {}
                        tc_formatted.append({
                            "id": tc["id"],
                            "type": "function",
                            "function": {"name": tc["name"], "arguments": tc["args"]},
                        })
                        # tool_call 事件延迟到去重/限制检查之后再发，防止黄灯悬挂

                    if tc_formatted:
                        assistant_msg["tool_calls"] = tc_formatted

                    # 添加到消息历史
                    current_messages = copy.deepcopy(current_messages)
                    current_messages.append(assistant_msg)

                    # 执行工具（并行 + 去重 + 批次超时）
                    tool_names: dict[str, str] = {}
                    tasks_to_run: list[dict] = []

                    cap_reason = None  # 触发上限的原因；触发后剩余调用全部回填 skipped 响应，保证协议完整
                    for idx in sorted(accumulated_tool_calls.keys()):
                        tc = accumulated_tool_calls[idx]
                        try:
                            args_parsed = json.loads(tc["args"])
                        except json.JSONDecodeError:
                            args_parsed = {}

                        if tc["name"] not in allowed_tool_names:
                            current_messages.append({
                                "role": "tool",
                                "tool_call_id": tc["id"],
                                "content": json.dumps({
                                    "error": f"工具 {tc['name']} 在当前 {agent_mode} 模式下不可用",
                                    "mode": agent_mode,
                                }, ensure_ascii=False),
                            })
                            continue

                        # 上限检查：不中断循环，确保每个 tool_call 最终都有对应 tool 响应
                        if cap_reason is None:
                            total_called = sum(tool_counts.values())
                            if total_called >= MAX_TOTAL_TOOLS:
                                cap_reason = "已达工具调用总上限"
                            elif tc["name"] == "search_web" and tool_counts.get(tc["name"], 0) >= MAX_SEARCH_CALLS:
                                cap_reason = "搜索次数已达上限"
                            elif tc["name"] in ("read_url", "extract_images") and tool_counts.get(tc["name"], 0) >= MAX_READ_CALLS:
                                cap_reason = "网页读取次数已达上限"
                            if cap_reason:
                                yield thinking_sse(cap_reason + "，整理已有信息")

                        if cap_reason is not None:
                            # 协议合规：被上限拦截的调用回填 tool 响应，避免悬空 tool_calls
                            current_messages.append({
                                "role": "tool",
                                "tool_call_id": tc["id"],
                                "content": json.dumps({"skipped": True, "reason": cap_reason}, ensure_ascii=False),
                            })
                            continue

                        # 去重：同一工具+参数
                        # read_url 做 URL 规范化（去尾部斜杠和参数差异）
                        if tc["name"] in ("read_url", "extract_images") and "url" in args_parsed:
                            url = args_parsed["url"].rstrip("/").split("?")[0].split("#")[0]
                            dedup_key = f"{tc['name']}:{url[:120]}"
                        else:
                            dedup_key = f"{tc['name']}:{json.dumps(args_parsed, sort_keys=True, ensure_ascii=False)[:150]}"
                        if dedup_key in called_tools:
                            # 协议合规：重复调用回填 tool 响应，避免悬空 tool_calls
                            current_messages.append({
                                "role": "tool",
                                "tool_call_id": tc["id"],
                                "content": json.dumps({"skipped": True, "reason": "重复调用，已忽略，请基于已有结果继续"}, ensure_ascii=False),
                            })
                            continue
                        # 跨工具失败记忆：同一链接已读取失败，禁止换工具重试
                        if tc["name"] in URL_FETCH_TOOLS and isinstance(args_parsed.get("url"), str):
                            nu = _norm_url(args_parsed["url"])
                            if nu in failed_urls:
                                current_messages.append({
                                    "role": "tool",
                                    "tool_call_id": tc["id"],
                                    "content": json.dumps({"skipped": True, "reason": f"该链接刚刚读取失败（{failed_urls[nu]}），请勿更换工具重复尝试；请如实告知用户读取失败并给出替代方案（如请用户直接粘贴文字内容）"}, ensure_ascii=False),
                                })
                                continue
                        called_tools.add(dedup_key)
                        tool_counts[tc["name"]] = tool_counts.get(tc["name"], 0) + 1

                        tasks_to_run.append({"tc": tc, "args": args_parsed, "dedup_key": dedup_key})

                    if not tasks_to_run:
                        continue

                    # 取消上一轮仍未完成的任务
                    for old_task in round_tasks:
                        if not old_task.done():
                            old_task.cancel()
                    round_tasks.clear()

                    batch_id = f"session-{sid_int}-round-{tool_rounds}"
                    started_at = datetime.now(timezone.utc).isoformat()
                    for batch_index, task_item in enumerate(tasks_to_run):
                        tc = task_item["tc"]
                        call_id = tc.get("id") or f"{batch_id}-call-{batch_index + 1}"
                        task_item["call_id"] = call_id
                        task_item["started_at"] = started_at
                        call_started_at[call_id] = started_at
                        tool_call_payload = {
                            "tool": tc["name"],
                            "args": task_item["args"],
                            "call_id": call_id,
                            "round": tool_rounds,
                            "batch_id": batch_id,
                            "batch_index": batch_index,
                            "batch_size": len(tasks_to_run),
                            "started_at": started_at,
                        }
                        append_task_event(
                            sid_int,
                            "tool_call",
                            tool_call_payload,
                            status="running",
                            call_id=call_id,
                        )
                        yield f"event: tool_call\ndata: {json.dumps(tool_call_payload, ensure_ascii=False)}\n\n"

                    confirmation_tasks = [
                        item for item in tasks_to_run
                        if requires_confirmation(sid_int, item["tc"]["name"])
                    ]
                    if confirmation_tasks:
                        local_permission_actions = [
                            item for item in confirmation_tasks
                            if item["tc"]["name"] == LOCAL_FILE_REQUEST_TOOL
                        ]
                        confirmation_id = uuid.uuid4().hex
                        confirmation_payload = {
                            "confirmationId": confirmation_id,
                            "batchId": batch_id,
                            "round": tool_rounds,
                            "permissionType": (
                                "local_file_access"
                                if local_permission_actions
                                else "write"
                            ),
                            "actions": [
                                {
                                    "callId": item["call_id"],
                                    "tool": item["tc"]["name"],
                                    "args": item["args"],
                                }
                                for item in confirmation_tasks
                            ],
                        }
                        confirmation_event = asyncio.Event()
                        pending_entry = {
                            "event": confirmation_event,
                            "decision": None,
                            "scope": None,
                            "session_id": sid_int,
                            "user_id": user_id,
                        }
                        _pending_confirmations[confirmation_id] = pending_entry
                        append_task_event(
                            sid_int,
                            "confirmation_required",
                            confirmation_payload,
                            status="waiting",
                        )
                        append_task_event(
                            sid_int,
                            "status",
                            {"state": "waiting_confirmation"},
                            status="waiting_confirmation",
                        )
                        yield f"event: confirmation_required\ndata: {json.dumps(confirmation_payload, ensure_ascii=False)}\n\n"
                        try:
                            await asyncio.wait_for(
                                confirmation_event.wait(),
                                timeout=CONFIRMATION_TIMEOUT_SECONDS,
                            )
                        except asyncio.TimeoutError:
                            pending_entry["decision"] = "timeout"
                        finally:
                            _pending_confirmations.pop(confirmation_id, None)

                        decision = pending_entry.get("decision")
                        if decision == "timeout":
                            append_task_event(
                                sid_int,
                                "confirmation_decision",
                                {
                                    "confirmationId": confirmation_id,
                                    "decision": "timeout",
                                },
                                status="timeout",
                            )
                        append_task_event(
                            sid_int,
                            "status",
                            {
                                "state": "running",
                                "confirmationId": confirmation_id,
                                "decision": decision,
                            },
                            status="running",
                        )

                        if decision == "approve" and local_permission_actions:
                            granted_roots = grant_local_access_requests(
                                db,
                                user_id,
                                [
                                    str((item.get("args") or {}).get("path") or "")
                                    for item in local_permission_actions
                                ],
                                pending_entry.get("scope") or "task",
                            )
                            if granted_roots:
                                file_roots = normalize_authorized_roots([
                                    *file_roots,
                                    *granted_roots,
                                ])
                                set_session_local_roots(sid_int, list(file_roots))
                                local_tools = [
                                    tool for tool in _filter_tools_for_user(
                                        db,
                                        user_id,
                                        agent_mode,
                                        allow_local_files=True,
                                    )
                                    if tool["function"]["name"] in LOCAL_FILE_TOOLS
                                ]
                                existing_names = {
                                    tool["function"]["name"]
                                    for tool in available_tools
                                }
                                for tool in local_tools:
                                    name = tool["function"]["name"]
                                    if name not in existing_names:
                                        available_tools.append(tool)
                                        allowed_tool_names.add(name)

                        if decision == "approve" and pending_entry.get("scope") == "always":
                            remember_session_auto_confirmations(
                                sid_int,
                                {
                                    item["tc"]["name"]
                                    for item in confirmation_tasks
                                    if item["tc"]["name"] in USER_WRITE_TOOLS
                                },
                            )

                        if decision != "approve":
                            reason = (
                                "用户拒绝执行"
                                if decision == "reject"
                                else "确认超时，未执行"
                            )
                            confirmed_ids = {item["call_id"] for item in confirmation_tasks}
                            for item in confirmation_tasks:
                                cancelled_payload = {
                                    "tool": item["tc"]["name"],
                                    "result": {"cancelled": True, "reason": reason},
                                    "call_id": item["call_id"],
                                    "round": tool_rounds,
                                    "batch_id": batch_id,
                                    "status": "cancelled",
                                    "summary": reason,
                                    "started_at": item["started_at"],
                                    "finished_at": datetime.now(timezone.utc).isoformat(),
                                }
                                append_task_event(
                                    sid_int,
                                    "tool_result",
                                    cancelled_payload,
                                    status="cancelled",
                                    call_id=item["call_id"],
                                )
                                yield f"event: tool_result\ndata: {json.dumps(cancelled_payload, ensure_ascii=False)}\n\n"
                                current_messages.append({
                                    "role": "tool",
                                    "tool_call_id": item["tc"]["id"],
                                    "content": json.dumps({"cancelled": True, "reason": reason}, ensure_ascii=False),
                                })
                                called_tools.discard(item["dedup_key"])
                            tasks_to_run = [
                                item for item in tasks_to_run
                                if item["call_id"] not in confirmed_ids
                            ]
                            if not tasks_to_run:
                                continue

                    # 并行执行所有工具
                    progress_queue: asyncio.Queue[str] = asyncio.Queue()

                    async def report_progress(message: str):
                        await progress_queue.put(str(message or "").strip())

                    async def _run_one(tc, args_parsed, dedup_key, call_id):
                        task_started = time.perf_counter()
                        norm_url = _norm_url(args_parsed["url"]) if isinstance(args_parsed.get("url"), str) else None
                        if tc["name"].startswith("mcp_"):
                            permission_db = SessionLocal()
                            try:
                                allowed = is_mcp_tool_allowed(permission_db, user_id, tc["name"])
                            finally:
                                permission_db.close()
                            if not allowed:
                                result = json.dumps({"error": "当前账号没有该 MCP 服务的权限"}, ensure_ascii=False)
                            else:
                                result = await call_mcp_tool(tc["name"], args_parsed) or json.dumps({"error": "MCP 工具未找到"}, ensure_ascii=False)
                        else:
                            t_timeout = tool_timeout_seconds(tc["name"])
                            # 每个工具调用使用独立 DB Session，避免并发共享请求级 Session
                            tool_db = SessionLocal()
                            task = asyncio.create_task(execute_tool(
                                tc["name"],
                                args_parsed,
                                tool_db,
                                user_id,
                                file_roots=file_roots,
                                progress_callback=report_progress,
                            ))
                            try:
                                result = await asyncio.wait_for(task, timeout=t_timeout)
                            except asyncio.TimeoutError:
                                task.cancel()
                                try:
                                    await task
                                except (asyncio.CancelledError, Exception):
                                    pass
                                result = json.dumps({"error": "工具执行超时"}, ensure_ascii=False)
                            finally:
                                tool_db.close()
                        return {
                            "tc": tc,
                            "result": result,
                            "dedup_key": dedup_key,
                            "url": norm_url,
                            "call_id": call_id,
                            "duration_ms": round((time.perf_counter() - task_started) * 1000),
                        }

                    round_tasks = [
                        asyncio.create_task(_run_one(d["tc"], d["args"], d["dedup_key"], d["call_id"]))
                        for d in tasks_to_run
                    ]
                    batch_deadline = time.monotonic() + BATCH_TIMEOUT
                    pending_tasks = set(round_tasks)
                    batch_timed_out = False
                    while pending_tasks:
                        remaining = batch_deadline - time.monotonic()
                        if remaining <= 0:
                            batch_timed_out = True
                            break
                        done, pending_tasks = await asyncio.wait(
                            pending_tasks,
                            timeout=min(0.5, remaining),
                            return_when=asyncio.FIRST_COMPLETED,
                        )
                        while not progress_queue.empty():
                            progress_message = progress_queue.get_nowait()
                            if progress_message:
                                yield thinking_sse(progress_message)
                                flush_plan_event()
                    while not progress_queue.empty():
                        progress_message = progress_queue.get_nowait()
                        if progress_message:
                            yield thinking_sse(progress_message)
                            flush_plan_event()
                    if batch_timed_out:
                        for t in pending_tasks:
                            if not t.done():
                                t.cancel()
                        yield thinking_sse("部分搜索超时，用已有结果整理回答")
                    batch_results = []
                    for task in round_tasks:
                        try:
                            if task.done() and not task.cancelled():
                                batch_results.append(task.result())
                        except Exception:
                            pass

                    # 标记已完成工具的 ID
                    done_ids = set()

                    # 发送结果（成功完成的）
                    for br in (batch_results or []):
                        if br is None:
                            continue
                        tc = br["tc"]
                        call_id = br["call_id"]
                        result = br["result"]
                        done_ids.add(call_id)

                        # 跟踪连续失败
                        try:
                            r_parsed = json.loads(result) if result else {}
                            is_hard_error = "error" in r_parsed or "超时" in str(r_parsed)
                            if is_hard_error:
                                consecutive_failures += 1
                            else:
                                consecutive_failures = 0
                        except Exception:
                            pass

                        # 记录读取失败的 URL，防止模型换工具重试同一链接
                        if br.get("url"):
                            try:
                                rj = json.loads(result) if result else {}
                                err_txt = str(rj.get("error", "")) if isinstance(rj, dict) else ""
                                summ_txt = str(rj.get("summary", "")) if isinstance(rj, dict) else ""
                                if err_txt or "无法访问" in summ_txt or "请求失败" in summ_txt or "未能从页面" in summ_txt:
                                    failed_urls[br["url"]] = (err_txt or summ_txt)[:80]
                            except Exception:
                                pass

                        try:
                            result_parsed = json.loads(result) if result else {}
                        except Exception:
                            result_parsed = {"text": str(result)}
                        workflow_meta = tool_result_workflow_meta(result_parsed)
                        finished_at = datetime.now(timezone.utc).isoformat()
                        tool_result_payload = {
                            "tool": tc["name"],
                            "result": result_parsed,
                            "call_id": call_id,
                            "round": tool_rounds,
                            "batch_id": batch_id,
                            "status": workflow_meta["status"],
                            "summary": workflow_meta["summary"],
                            "started_at": call_started_at.get(call_id),
                            "finished_at": finished_at,
                            "duration_ms": br["duration_ms"],
                        }
                        append_task_event(
                            sid_int,
                            "tool_result",
                            tool_result_payload,
                            status=workflow_meta["status"],
                            call_id=call_id,
                        )
                        yield f"event: tool_result\ndata: {json.dumps(tool_result_payload, ensure_ascii=False)}\n\n"
                        await asyncio.sleep(0.01)

                        current_messages.append({
                            "role": "tool",
                            "tool_call_id": tc["id"],
                            "content": result,
                        })

                        # 保存工具结果到 DB（让"继续"有上下文）
                        try:
                            r_preview = json.loads(result) if result else {}
                            summary = r_preview.get("results", "") or r_preview.get("content", "") or ""
                            if isinstance(summary, str) and len(summary) > 300:
                                summary = summary[:300] + "..."
                            tool_db = SessionLocal()
                            tm = ConsultationMessage(
                                session_id=sid_int, sender_type=4,
                                content=f"{tc['name']}: {summary}" if summary else tc['name'],
                                created_at=_now(),
                            )
                            tool_db.add(tm)
                            tool_db.commit()
                            tool_db.close()
                        except Exception:
                            pass

                    # 发送未完成工具的结果（被取消/超时/跳过）
                    for d in tasks_to_run:
                        tc = d["tc"]
                        if d["call_id"] in done_ids:
                            continue
                        finished_at = datetime.now(timezone.utc).isoformat()
                        started_dt = datetime.fromisoformat(d["started_at"])
                        duration_ms = round((datetime.now(timezone.utc) - started_dt).total_seconds() * 1000)
                        cancelled_payload = {
                            "tool": tc["name"],
                            "result": {"cancelled": True, "reason": "批次超时或新轮次取消"},
                            "call_id": d["call_id"],
                            "round": tool_rounds,
                            "batch_id": batch_id,
                            "status": "cancelled",
                            "summary": "批次超时或新轮次取消",
                            "started_at": d["started_at"],
                            "finished_at": finished_at,
                            "duration_ms": duration_ms,
                        }
                        append_task_event(
                            sid_int,
                            "tool_result",
                            cancelled_payload,
                            status="cancelled",
                            call_id=d["call_id"],
                        )
                        yield f"event: tool_result\ndata: {json.dumps(cancelled_payload, ensure_ascii=False)}\n\n"
                        await asyncio.sleep(0.01)
                        current_messages.append({
                            "role": "tool",
                            "tool_call_id": tc["id"],
                            "content": json.dumps({"cancelled": True}),
                        })

                    # 继续循环让模型处理工具结果
                    continue

                # 没有工具调用，本轮文本就是最终回复，结束循环
                flush_plan_event()
                full_content += round_text
                break

            # 强制清理所有残留运行中的任务
            for t in round_tasks:
                if not t.done():
                    t.cancel()
            round_tasks.clear()

            # 有工具调用且没有文本输出 → 追加总结请求
            if had_any_tool_calls and not full_content:
                current_messages.append({"role": "user", "content": "请根据以上已经获取到的所有信息，用简体中文直接整理出最终回答。不要搜索、不要调用工具、不要描述你的执行过程，直接给用户有用的结论。"})
                try:
                    async with httpx.AsyncClient(timeout=httpx.Timeout(45.0, read=40.0)) as client:
                        async with client.stream(
                            "POST", runtime_config.chat_completions_url,
                            headers={"Authorization": f"Bearer {runtime_config.api_key}", "Content-Type": "application/json"},
                            json={"model": runtime_config.model, "messages": current_messages, "stream": True, "tool_choice": "none"},
                        ) as response:
                            if response.status_code != 200:
                                raise httpx.HTTPError(f"force summary request failed: HTTP {response.status_code}")
                            async for line in response.aiter_lines():
                                if not line.startswith("data: "): continue
                                data_str = line[6:]
                                if data_str == "[DONE]": break
                                try:
                                    chunk = json.loads(data_str)
                                    f_delta = chunk["choices"][0].get("delta", {})
                                    f_reasoning = f_delta.get("reasoning_content")
                                    if f_reasoning:
                                        yield thinking_sse(f_reasoning)
                                    text = f_delta.get("content", "")
                                    if text:
                                        full_content += text
                                        yield f"event: message\ndata: {json.dumps({'text': text})}\n\n"
                                        await asyncio.sleep(0.01)
                                except Exception:
                                    pass
                except Exception as e:
                    import traceback
                    print(f"[Agent] Force summary failed: {e}")
                    traceback.print_exc()
                    full_content = ""

            # 兜底：如果全程没产出任何内容，发一条提示
            flush_plan_event()
            if not full_content:
                full_content = "抱歉，处理你的请求时遇到了问题，请稍后重试。"
                yield f"event: message\ndata: {json.dumps({'text': full_content})}\n\n"

            # 保存工具执行记录（让后续"继续"知道之前做了什么）
            if had_any_tool_calls:
                save_db = SessionLocal()
                try:
                    tool_summary_parts = []
                    for tool_name, count in sorted(tool_counts.items()):
                        tool_summary_parts.append(f"{tool_name}: {count}次")
                    tool_summary = "已执行工具：" + "、".join(tool_summary_parts)
                    tool_msg = ConsultationMessage(
                        session_id=sid_int, sender_type=3,  # 3=工具记录
                        content=tool_summary, created_at=_now(),
                    )
                    save_db.add(tool_msg)
                    save_db.commit()
                finally:
                    save_db.close()

            # 保存前清理 XML 工具调用残留（不伤 HTML 标签）
            full_content = re.sub(r'<\s*(?:tool_calls|invoke|parameter|function_calls)\b[^>]*>[\s\S]*?</\s*(?:tool_calls|invoke|parameter|function_calls)\s*>', '', full_content or '')
            full_content = re.sub(r'<\s*(?:tool_calls|invoke|parameter|function_calls)\b[^>]*/?>', '', full_content)
            full_content = re.sub(r'<\s*/\s*(?:tool_calls|invoke|parameter|function_calls)\s*>', '', full_content)

            # 保存完整回复
            if full_content:
                save_db = SessionLocal()
                try:
                    ai_msg = ConsultationMessage(
                        session_id=sid_int,
                        sender_type=2,
                        content=full_content,
                        ai_model=runtime_config.model,
                        created_at=_now(),
                    )
                    save_db.add(ai_msg)
                    save_db.commit()
                finally:
                    save_db.close()

                # 异步压缩会话记忆（fire-and-forget，不阻塞响应）
                try:
                    asyncio.create_task(_compress_and_store(sid_int, user_id, runtime_config))
                except Exception:
                    pass

            append_task_event(
                sid_int,
                "status",
                {"state": "done"},
                status="done",
            )
            yield "event: done\ndata: {}\n\n"

        except httpx.HTTPError:
            flush_plan_event()
            append_task_event(
                sid_int,
                "error",
                {"message": "AI 服务连接异常，请稍后重试"},
                status="error",
            )
            append_task_event(
                sid_int,
                "status",
                {"state": "error", "message": "AI 服务连接异常，请稍后重试"},
                status="error",
            )
            yield f"event: error\ndata: {json.dumps({'message': 'AI 服务连接异常，请稍后重试'})}\n\n"
        except Exception:
            flush_plan_event()
            append_task_event(
                sid_int,
                "error",
                {"message": "服务暂时不可用，请稍后重试"},
                status="error",
            )
            append_task_event(
                sid_int,
                "status",
                {"state": "error", "message": "服务暂时不可用，请稍后重试"},
                status="error",
            )
            yield f"event: error\ndata: {json.dumps({'message': '服务暂时不可用，请稍后重试'})}\n\n"

    async def event_generator():
        context_token = set_api_runtime_config(runtime_config)
        try:
            async for chunk in event_generator_impl():
                yield chunk
        finally:
            reset_api_runtime_config(context_token)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


# ── 思考展示语言兜底 ──

@router.post("/thinking/translate")
async def translate_thinking_display(
    request: Request,
    user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    """将模型偶尔生成的英文内部推理转换为简体中文，仅用于界面展示。"""
    try:
        body = await request.json()
    except Exception:
        return {"code": "400", "msg": "请求内容格式错误", "data": None}

    text = str(body.get("text") or "").strip()
    if not text:
        return {"code": "400", "msg": "思考内容为空", "data": None}
    if len(text) > 12000:
        text = text[:12000]

    # 已经是中文就不额外调用模型，避免无意义的延迟和费用。
    latin_count = len(re.findall(r"[A-Za-z]", text))
    chinese_count = len(re.findall(r"[\u3400-\u9fff]", text))
    if chinese_count >= max(2, latin_count // 4):
        return {"code": "200", "msg": "ok", "data": {"text": text}}

    runtime_config = resolve_api_runtime_config(db, user_id)
    if not runtime_config.api_key:
        return {"code": "400", "msg": "请先在密钥管理配置模型服务 API Key", "data": None}

    messages = [
        {
            "role": "system",
            "content": (
                "你是内部思考内容的中文转写器。将输入内容忠实、简洁地转成简体中文。"
                "保留代码、URL、工具名、API 名、变量名和必要的英文专有名词，不补充原文没有的信息，"
                "不要回答问题，不要解释翻译过程，只输出中文结果。"
            ),
        },
        {"role": "user", "content": text},
    ]

    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(30.0, read=25.0)) as client:
            response = await client.post(
                runtime_config.chat_completions_url,
                headers={
                    "Authorization": f"Bearer {runtime_config.api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": runtime_config.model,
                    "messages": messages,
                    "stream": False,
                    "temperature": 0.1,
                },
            )
        if response.status_code != 200:
            return {"code": "502", "msg": "思考翻译服务暂不可用", "data": None}

        payload = response.json()
        translated = str(payload["choices"][0]["message"].get("content") or "").strip()
        translated = translated.strip("`").strip()
        if not translated:
            return {"code": "502", "msg": "思考翻译结果为空", "data": None}
        return {"code": "200", "msg": "ok", "data": {"text": translated}}
    except Exception:
        return {"code": "502", "msg": "思考翻译服务暂不可用", "data": None}


# ── Export endpoints ──

# 一次性下载令牌（避免 JWT 走 URL）
_download_tokens: dict[str, dict] = {}

@router.post("/export/token")
def create_export_token(
    sessionId: str,
    format: str = "txt",
    user_id: int = Depends(get_current_user_id),
):
    """生成一次性下载令牌（60秒有效，用完即删）"""
    import secrets, time
    dt = secrets.token_urlsafe(24)
    _download_tokens[dt] = {"sessionId": sessionId, "format": format, "expires": time.time() + 60}
    return {"code": "200", "msg": "ok", "data": {"downloadToken": dt}}


@router.get("/export")
def export_session(
    sessionId: str = Query(...),
    format: str = Query("txt"),
    dt: str = Query(""),
    db: Session = Depends(get_db),
):
    # 优先用一次性下载令牌，兼容旧 JWT 参数
    import time
    entry = _download_tokens.pop(dt, None) if dt else None
    if entry and time.time() < entry["expires"]:
        sessionId = entry.get("sessionId", sessionId)
        format = entry.get("format", format)
    elif dt:
        return {"code": "401", "msg": "下载链接已过期，请重新生成", "data": None}
    else:
        return {"code": "401", "msg": "请通过 Agent 页面重新导出", "data": None}

    # 校验 sessionId 类型
    try:
        sid_int = int(sessionId)
    except (ValueError, TypeError):
        return {"code": "400", "msg": "会话ID格式错误", "data": None}

    messages = (
        db.query(ConsultationMessage)
        .filter(ConsultationMessage.session_id == sid_int)
        .order_by(ConsultationMessage.created_at.asc())
        .all()
    )
    if not messages:
        return {"code": "404", "msg": "无消息记录", "data": None}

    # Build content
    lines = ["# 对话导出", f"# 导出时间: {datetime.now().strftime('%Y-%m-%d %H:%M')}", ""]
    for msg in messages:
        role = "用户" if msg.sender_type == 1 else "AI"
        lines.append(f"## {role}")
        lines.append(msg.content)
        lines.append("")

    text = "\n".join(lines)

    if format == "txt":
        return Response(
            content=text,
            media_type="text/plain; charset=utf-8",
            headers={"Content-Disposition": "attachment; filename=chat_export.txt"},
        )

    if format == "md":
        return Response(
            content=text,
            media_type="text/markdown; charset=utf-8",
            headers={"Content-Disposition": "attachment; filename=chat_export.md"},
        )

    if format == "html":
        html_lines = ["<!DOCTYPE html><html><head><meta charset='utf-8'><title>对话导出</title></head><body>"]
        for msg in messages:
            role = "用户" if msg.sender_type == 1 else "AI"
            html_lines.append(f"<h3>{role}</h3>")
            html_lines.append(f"<p>{msg.content.replace(chr(10), '<br>')}</p>")
        html_lines.append("</body></html>")
        return Response(
            content="\n".join(html_lines),
            media_type="text/html; charset=utf-8",
            headers={"Content-Disposition": "attachment; filename=chat_export.html"},
        )

    return {"code": "400", "msg": f"不支持的格式: {format}", "data": None}


# ── AI 文档生成 ──

@router.post("/generate-doc")
async def generate_doc(
    request: Request,
    user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    body = await request.json()
    topic = body.get("topic", "")
    format_type = body.get("format", "txt")
    if not topic:
        return {"code": "400", "msg": "请提供主题", "data": None}

    sys_prompt = (
        "你是一个专业的内容整理助手。请根据用户提供的主题，整合、梳理并生成一份结构清晰的文档。\n"
        "输出要求：\n"
        "- 包含标题、小标题、分段内容\n"
        "- 语言简洁专业，适合阅读和存档\n"
        "- 用简体中文\n"
        "- 纯文本格式，不要用 markdown 符号"
    )
    messages = [
        {"role": "system", "content": sys_prompt},
        {"role": "user", "content": f"请帮我整理以下内容并生成文档：\n{topic}"},
    ]

    runtime_config = resolve_api_runtime_config(db, user_id)
    if not runtime_config.api_key:
        return {"code": "400", "msg": "请先在密钥管理配置模型服务 API Key", "data": None}

    full_content = ""
    try:
        async with httpx.AsyncClient(timeout=60.0) as client:
            resp = await client.post(
                runtime_config.chat_completions_url,
                headers={"Authorization": f"Bearer {runtime_config.api_key}", "Content-Type": "application/json"},
                json={"model": runtime_config.model, "messages": messages, "stream": False},
            )
            data = resp.json()
            full_content = data["choices"][0]["message"]["content"]
    except Exception as e:
        return {"code": "500", "msg": f"生成失败: {str(e)}", "data": None}

    if format_type == "txt":
        return Response(content=full_content, media_type="text/plain; charset=utf-8",
            headers={"Content-Disposition": "attachment; filename=ai_doc.txt"})
    if format_type == "md":
        return Response(content=full_content, media_type="text/markdown; charset=utf-8",
            headers={"Content-Disposition": "attachment; filename=ai_doc.md"})
    return {"code": "400", "msg": f"不支持的格式: {format_type}", "data": None}
