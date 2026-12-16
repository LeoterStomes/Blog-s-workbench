from sqlalchemy import BigInteger, Column, DateTime, ForeignKey, String, Text, UniqueConstraint

from database import Base
from .user import now


class CapabilityOverride(Base):
    __tablename__ = "capability_override"
    __table_args__ = (
        UniqueConstraint("scope", "kind", "name", name="uq_capability_override_scope"),
    )

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    scope = Column(String(64), nullable=False, index=True)
    user_id = Column(BigInteger, ForeignKey("user.id"), nullable=True, index=True)
    kind = Column(String(24), nullable=False, index=True)
    name = Column(String(160), nullable=False, index=True)
    content = Column(Text, nullable=False)
    config_json = Column(Text, default="{}")
    updated_by = Column(BigInteger, ForeignKey("user.id"), nullable=True)
    created_at = Column(DateTime, default=now)
    updated_at = Column(DateTime, default=now, onupdate=now)
