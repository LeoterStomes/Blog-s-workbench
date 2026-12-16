from sqlalchemy import BigInteger, Column, DateTime, ForeignKey, String, Text, UniqueConstraint

from database import Base
from .user import now


class WebMaterial(Base):
    __tablename__ = "web_material"
    __table_args__ = (
        UniqueConstraint("user_id", "url_hash", name="uq_web_material_user_url_hash"),
    )

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    user_id = Column(BigInteger, ForeignKey("user.id"), nullable=False, index=True)
    title = Column(String(500), nullable=False)
    url = Column(String(2000), nullable=False)
    normalized_url = Column(String(2000), nullable=False)
    url_hash = Column(String(64), nullable=False)
    summary = Column(String(1000), default="")
    content = Column(Text, default="")
    selected_text = Column(Text, default="")
    tags = Column(String(500), default="")
    created_at = Column(DateTime, default=now)
    updated_at = Column(DateTime, default=now, onupdate=now)
