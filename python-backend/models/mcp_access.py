from sqlalchemy import BigInteger, Column, DateTime, ForeignKey, Integer, String, UniqueConstraint

from database import Base
from .user import now


class UserMcpGrant(Base):
    __tablename__ = "user_mcp_grant"
    __table_args__ = (
        UniqueConstraint("user_id", "server_name", name="uq_user_mcp_grant_server"),
    )

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    user_id = Column(BigInteger, ForeignKey("user.id"), nullable=False, index=True)
    server_name = Column(String(120), nullable=False, index=True)
    enabled = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime, default=now)
    updated_at = Column(DateTime, default=now, onupdate=now)
