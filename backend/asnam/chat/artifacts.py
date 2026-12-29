"""Persist actual generated image assets against chat messages (not model-provided URLs)."""
from pathlib import Path
from sqlalchemy import ForeignKey, Integer, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, Session
from asnam.core.database import Base
from asnam.core.models import AssetRecord, ChatMessage
from asnam.config import get_config

class ChatArtifact(Base):
    __tablename__ = "chat_artifacts"
    __table_args__ = (UniqueConstraint("message_id", "asset_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    message_id: Mapped[int] = mapped_column(ForeignKey("chat_messages.id", ondelete="CASCADE"), index=True)
    asset_id: Mapped[int] = mapped_column(ForeignKey("assets.id", ondelete="CASCADE"))

def image_path(asset: AssetRecord) -> Path:
    path = Path(asset.path).resolve()
    root = get_config().assets_dir.resolve()
    if not path.is_relative_to(root) or path.suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp"} or not path.is_file():
        raise ValueError("Generated image is unavailable or outside the asset library.")
    return path

def attach_result(session: Session, message_id: int, result: dict) -> int | None:
    if not result.get("ok") or not isinstance(result.get("result"), dict):
        return None
    payload = result["result"]
    entry = payload.get("asset")
    if not isinstance(entry, dict) or not entry.get("id") or not payload.get("path"):
        return None
    asset = session.get(AssetRecord, int(entry["id"]))
    message = session.get(ChatMessage, message_id)
    if asset is None or message is None or message.role != "assistant":
        return None
    image_path(asset)
    previous = session.query(ChatArtifact).filter_by(message_id=message_id,asset_id=asset.id).first()
    if previous:
        return previous.id
    row = ChatArtifact(message_id=message_id,asset_id=asset.id)
    session.add(row); session.commit(); session.refresh(row)
    return row.id

def for_messages(session: Session, ids: list[int]) -> dict[int,list[dict]]:
    result: dict[int,list[dict]] = {}
    for row, asset in session.query(ChatArtifact,AssetRecord).join(AssetRecord, ChatArtifact.asset_id == AssetRecord.id).filter(ChatArtifact.message_id.in_(ids)).all():
        result.setdefault(row.message_id,[]).append({"id":row.id,"name":asset.name,"kind":"image","url":f"/api/chat/artifacts/{row.id}"})
    return result
