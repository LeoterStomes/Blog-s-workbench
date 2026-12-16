from sqlalchemy.orm import Session

from models import User, UserMcpGrant
from services.mcp_client import get_mcp_catalog


def _is_admin(db: Session, user_id: int) -> bool:
    user = db.query(User).filter(User.id == user_id).first()
    return bool(user and user.user_type == 2)


def _server_from_tool_name(tool_name: str) -> str:
    if not tool_name.startswith("mcp_"):
        return ""
    return tool_name.split("__", 1)[0].removeprefix("mcp_")


def list_mcp_access(db: Session, user_id: int) -> list[dict]:
    is_admin = _is_admin(db, user_id)
    grants = {
        row.server_name: bool(row.enabled)
        for row in db.query(UserMcpGrant).filter(UserMcpGrant.user_id == user_id).all()
    }
    return [
        {
            "name": server["name"],
            "transport": server.get("transport", "unknown"),
            "tool_count": len(server.get("tools", [])),
            "allowed": True if is_admin else grants.get(server["name"], False),
            "inherited": is_admin,
        }
        for server in get_mcp_catalog()
    ]


def set_mcp_access(db: Session, user_id: int, server_name: str, enabled: bool) -> None:
    available = {server["name"] for server in get_mcp_catalog()}
    if server_name not in available:
        raise ValueError("MCP 服务不存在或未连接")
    row = (
        db.query(UserMcpGrant)
        .filter(
            UserMcpGrant.user_id == user_id,
            UserMcpGrant.server_name == server_name,
        )
        .first()
    )
    if row is None:
        row = UserMcpGrant(user_id=user_id, server_name=server_name)
        db.add(row)
    row.enabled = 1 if enabled else 0
    db.commit()


def filter_mcp_tools_for_user(db: Session, user_id: int, tools: list[dict]) -> list[dict]:
    if _is_admin(db, user_id):
        return list(tools)
    allowed = {
        row.server_name
        for row in db.query(UserMcpGrant).filter(
            UserMcpGrant.user_id == user_id,
            UserMcpGrant.enabled == 1,
        ).all()
    }
    return [
        tool
        for tool in tools
        if _server_from_tool_name(tool.get("function", {}).get("name", "")) in allowed
    ]


def is_mcp_tool_allowed(db: Session, user_id: int, tool_name: str) -> bool:
    if _is_admin(db, user_id):
        return True
    server_name = _server_from_tool_name(tool_name)
    if not server_name:
        return False
    row = (
        db.query(UserMcpGrant)
        .filter(
            UserMcpGrant.user_id == user_id,
            UserMcpGrant.server_name == server_name,
            UserMcpGrant.enabled == 1,
        )
        .first()
    )
    return row is not None
