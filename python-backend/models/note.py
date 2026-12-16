from sqlalchemy import BigInteger, Column, DateTime, ForeignKey, Integer, String, Text

from database import Base
from .user import now


class NoteFolder(Base):
    __tablename__ = "workbench_note_folder"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    user_id = Column(BigInteger, ForeignKey("user.id"), nullable=False, index=True)
    name = Column(String(100), nullable=False)
    status = Column(Integer, default=1, index=True)
    created_at = Column(DateTime, default=now)
    updated_at = Column(DateTime, default=now, onupdate=now)


class Note(Base):
    __tablename__ = "workbench_note"

    id = Column(String(64), primary_key=True)
    user_id = Column(BigInteger, ForeignKey("user.id"), nullable=False, index=True)
    folder_id = Column(
        BigInteger,
        ForeignKey("workbench_note_folder.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    title = Column(String(200), nullable=False, default="未命名笔记")
    template_id = Column(String(64), nullable=False, default="free", index=True)
    content_json = Column(Text(length=16_777_215), nullable=False, default="{}")
    plain_text = Column(Text(length=16_777_215), default="")
    summary = Column(String(1000), default="")
    tags = Column(String(500), default="")
    status = Column(Integer, default=1, index=True)
    revision = Column(Integer, default=1, nullable=False)
    created_at = Column(DateTime, default=now)
    updated_at = Column(DateTime, default=now, onupdate=now)


class NoteArticleLink(Base):
    __tablename__ = "workbench_note_article_link"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    user_id = Column(BigInteger, ForeignKey("user.id"), nullable=False, index=True)
    note_id = Column(String(64), ForeignKey("workbench_note.id"), nullable=False, index=True)
    article_id = Column(
        String(64),
        ForeignKey("knowledge_article.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    note_revision = Column(Integer, nullable=False)
    created_at = Column(DateTime, default=now)
