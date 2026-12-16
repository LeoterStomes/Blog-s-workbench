from sqlalchemy import BigInteger, Column, DateTime, ForeignKey, String, Text, UniqueConstraint

from database import Base
from .user import now


class UserLocalFileGrant(Base):
    __tablename__ = "user_local_file_grant"
    __table_args__ = (
        UniqueConstraint("user_id", "path_hash", name="uq_local_file_grant_user_path"),
    )

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    user_id = Column(BigInteger, ForeignKey("user.id"), nullable=False, index=True)
    path = Column(Text, nullable=False)
    path_hash = Column(String(64), nullable=False, index=True)
    created_at = Column(DateTime, default=now, nullable=False)

