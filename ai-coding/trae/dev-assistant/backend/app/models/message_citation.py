from sqlalchemy import Integer
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class MessageCitation(Base):
    __tablename__ = "message_citations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    message_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    chunk_id: Mapped[int] = mapped_column(Integer, nullable=False)
    ref_no: Mapped[int] = mapped_column(Integer, nullable=False)
