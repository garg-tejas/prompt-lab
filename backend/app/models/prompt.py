import uuid
from datetime import datetime
from typing import TYPE_CHECKING, List
from app.core.time import utcnow

from sqlalchemy import String, Text, DateTime, ForeignKey, Index, Table, Column, JSON, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base

if TYPE_CHECKING:
    from app.models.user import User

prompt_tag_association = Table(
    "prompt_tag_associations",
    Base.metadata,
    Column("prompt_id", UUID(as_uuid=True), ForeignKey("prompts.id"), primary_key=True),
    Column("tag_id", UUID(as_uuid=True), ForeignKey("prompt_tags.id"), primary_key=True),
)


class PromptTag(Base):
    __tablename__ = "prompt_tags"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String, unique=True, nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    prompts: Mapped[List["Prompt"]] = relationship(
        "Prompt", secondary=prompt_tag_association, back_populates="tags"
    )


class Prompt(Base):
    __tablename__ = "prompts"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String, nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    owner_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    owner: Mapped["User"] = relationship("User")
    tags: Mapped[List[PromptTag]] = relationship(
        PromptTag, secondary=prompt_tag_association, back_populates="prompts"
    )
    versions: Mapped[List["PromptVersion"]] = relationship(
        "PromptVersion",
        back_populates="prompt",
        cascade="all, delete-orphan",
        order_by="desc(PromptVersion.created_at)",
    )


class PromptVersion(Base):
    __tablename__ = "prompt_versions"
    __table_args__ = (
        Index(
            "uq_prompt_versions_production",
            "prompt_id",
            unique=True,
            postgresql_where=text("tag = 'production'"),
            sqlite_where=text("tag = 'production'"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    prompt_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("prompts.id"), nullable=False)
    # The version this one was based on; a fork points at the version it was forked from.
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("prompt_versions.id", name="fk_prompt_versions_parent"), nullable=True
    )
    version_hash: Mapped[str] = mapped_column(String(7), nullable=False, index=True)
    commit_message: Mapped[str] = mapped_column(String, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    system_content: Mapped[str | None] = mapped_column(Text, nullable=True)
    messages: Mapped[list | None] = mapped_column(JSON, nullable=True)
    variables: Mapped[List[str]] = mapped_column(JSON, default=list)
    tag: Mapped[str | None] = mapped_column(String, nullable=True)  # dev, staging, production
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    prompt: Mapped[Prompt] = relationship(Prompt, back_populates="versions")
    creator: Mapped["User"] = relationship("User")
