from sqlalchemy import BigInteger, Column, DateTime, ForeignKey, String, Text, UniqueConstraint

from database import Base
from .user import now


class UserApiKey(Base):
    __tablename__ = "user_api_key"
    __table_args__ = (
        UniqueConstraint("user_id", "key_name", name="uq_user_api_key_name"),
    )

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    user_id = Column(BigInteger, ForeignKey("user.id"), nullable=False, index=True)
    key_name = Column(String(64), nullable=False, index=True)
    encrypted_value = Column(Text, nullable=False)
    value_hint = Column(String(32), default="")
    created_at = Column(DateTime, default=now)
    updated_at = Column(DateTime, default=now, onupdate=now)
