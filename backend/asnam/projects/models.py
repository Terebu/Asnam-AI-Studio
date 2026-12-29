"""Additive SQLite tables: no migration to the existing conversations table."""
from sqlalchemy import DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column
from datetime import datetime

from asnam.core.database import Base
from asnam.core.models import utcnow


class Project(Base):
    __tablename__ = "chat_projects"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ProjectConversation(Base):
    __tablename__ = "chat_project_conversations"
    # A conversation belongs to at most one project; deleting it removes its link.
    conversation_id: Mapped[int] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"), primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("chat_projects.id", ondelete="CASCADE"), index=True, nullable=False)
