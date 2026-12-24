import difflib
import hashlib
import json
import time
from typing import List, Optional
from uuid import UUID
from app.core.time import utcnow

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_, update
from sqlalchemy.orm import selectinload

from app.core.errors import NotFound
from app.core.templating import extract_variables
from app.models.prompt import Prompt, PromptVersion, PromptTag
from app.models.user import User


def _message_text(messages: list | None) -> str:
    parts = []
    for turn in messages or []:
        if isinstance(turn, dict):
            parts.append(str(turn.get("content") or ""))
    return "\n".join(parts)


def generate_version_hash(
    content: str,
    commit_message: str = "",
    system_content: str | None = None,
    messages: list | None = None,
    parent_hash: str | None = None,
) -> str:
    """Like a git commit ID: covers the content, message, time and parent version."""
    parts = [parent_hash, system_content or "", messages or [], content, commit_message, time.time()]
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()[:7]


def version_text(version: PromptVersion) -> str:
    messages = json.dumps(version.messages or [], sort_keys=True)
    return "\n".join([version.system_content or "", messages, version.content or ""])


def compute_diff(content_a: str, content_b: str) -> str:
    a_lines = content_a.splitlines(keepends=True)
    b_lines = content_b.splitlines(keepends=True)
    diff = list(
        difflib.unified_diff(
            a_lines, b_lines, fromfile="a", tofile="b", lineterm=""
        )
    )
    return "\n".join(diff)


async def get_or_create_tags(db: AsyncSession, tag_names: List[str]) -> List[PromptTag]:
    tags: List[PromptTag] = []
    for name in tag_names:
        result = await db.execute(select(PromptTag).where(PromptTag.name == name))
        tag = result.scalar_one_or_none()
        if not tag:
            tag = PromptTag(name=name)
            db.add(tag)
            await db.flush()
        tags.append(tag)
    return tags


async def create_prompt(db: AsyncSession, data, owner: User) -> Prompt:
    prompt = Prompt(
        name=data.name,
        description=data.description,
        owner_id=owner.id,
    )
    db.add(prompt)
    await db.flush()

    version = PromptVersion(
        prompt_id=prompt.id,
        version_hash=generate_version_hash(
            data.content,
            data.commit_message,
            getattr(data, "system_content", None),
            getattr(data, "messages", None),
        ),
        commit_message=data.commit_message,
        content=data.content,
        system_content=getattr(data, "system_content", None) or None,
        messages=getattr(data, "messages", None) or [],
        variables=extract_variables(
            data.content,
            getattr(data, "system_content", None),
            _message_text(getattr(data, "messages", None)),
        ),
        tag="production",
        created_by=owner.id,
    )
    db.add(version)

    if data.tags:
        tags = await get_or_create_tags(db, data.tags)
        # Eager-load tags before mutating to avoid lazy-load in async context
        result = await db.execute(
            select(Prompt)
            .options(selectinload(Prompt.tags))
            .where(Prompt.id == prompt.id)
        )
        prompt = result.scalar_one()
        prompt.tags.extend(tags)

    await db.commit()
    # Re-fetch with relationships loaded to avoid lazy-load errors in async context
    result = await db.execute(
        select(Prompt)
        .options(selectinload(Prompt.tags), selectinload(Prompt.versions))
        .where(Prompt.id == prompt.id)
    )
    return result.scalar_one()


async def get_prompt(db: AsyncSession, prompt_id: UUID) -> Optional[Prompt]:
    result = await db.execute(
        select(Prompt)
        .options(selectinload(Prompt.tags), selectinload(Prompt.versions))
        .where(Prompt.id == prompt_id)
    )
    return result.scalar_one_or_none()


async def list_prompts(db: AsyncSession, owner: User) -> List[Prompt]:
    result = await db.execute(
        select(Prompt)
        .options(selectinload(Prompt.tags), selectinload(Prompt.versions))
        .where(Prompt.owner_id == owner.id)
        .order_by(Prompt.updated_at.desc())
    )
    return list(result.scalars().all())


async def update_prompt(
    db: AsyncSession, prompt: Prompt, data
) -> Prompt:
    if data.name is not None:
        prompt.name = data.name
    if data.description is not None:
        prompt.description = data.description
    if data.tags is not None:
        tags = await get_or_create_tags(db, data.tags)
        prompt.tags = tags
    prompt.updated_at = utcnow()
    await db.commit()
    # Re-fetch with relationships loaded to avoid lazy-load errors in async context
    result = await db.execute(
        select(Prompt)
        .options(selectinload(Prompt.tags), selectinload(Prompt.versions))
        .where(Prompt.id == prompt.id)
    )
    return result.scalar_one()


async def create_version(
    db: AsyncSession,
    prompt_id: UUID,
    content: str,
    commit_message: str,
    user: User,
    system_content: str | None = None,
    messages: list | None = None,
) -> PromptVersion:
    # Lock the prompt so concurrent commits form a chain instead of sharing a parent.
    await db.execute(select(Prompt.id).where(Prompt.id == prompt_id).with_for_update())
    latest = await db.execute(
        select(PromptVersion)
        .where(PromptVersion.prompt_id == prompt_id)
        .order_by(PromptVersion.created_at.desc())
        .limit(1)
    )
    parent = latest.scalar_one_or_none()
    version = PromptVersion(
        prompt_id=prompt_id,
        parent_id=parent.id if parent else None,
        version_hash=generate_version_hash(
            content, commit_message, system_content, messages, parent.version_hash if parent else None
        ),
        commit_message=commit_message,
        content=content,
        system_content=system_content or None,
        messages=messages or [],
        variables=extract_variables(content, system_content, _message_text(messages)),
        tag="dev",
        created_by=user.id,
    )
    db.add(version)
    await db.commit()
    await db.refresh(version)

    # Update prompt timestamp
    result = await db.execute(select(Prompt).where(Prompt.id == prompt_id))
    prompt = result.scalar_one_or_none()
    if prompt:
        prompt.updated_at = utcnow()
        await db.commit()

    return version


async def promote_version(
    db: AsyncSession, prompt_id: UUID, version_id: UUID, tag: str
) -> PromptVersion:
    if tag not in ("dev", "staging", "production"):
        raise ValueError("Invalid tag. Must be dev, staging, or production")

    # Lock the prompt so concurrent promotions queue up; the partial unique index on
    # production versions is the backstop.
    await db.execute(select(Prompt.id).where(Prompt.id == prompt_id).with_for_update())
    result = await db.execute(
        select(PromptVersion).where(
            and_(
                PromptVersion.id == version_id,
                PromptVersion.prompt_id == prompt_id,
            )
        )
    )
    version = result.scalar_one_or_none()
    if not version:
        raise NotFound("Version not found")

    if tag == "production":
        await db.execute(
            update(PromptVersion)
            .where(
                PromptVersion.prompt_id == prompt_id,
                PromptVersion.tag == "production",
                PromptVersion.id != version_id,
            )
            .values(tag=None)
        )

    version.tag = tag
    await db.commit()
    await db.refresh(version)
    return version


async def fork_prompt(
    db: AsyncSession, prompt_id: UUID, version_id: UUID, new_name: str, user: User
) -> Prompt:
    source = await db.get(Prompt, prompt_id)
    if source is None or source.owner_id != user.id:
        raise NotFound("Prompt not found")

    result = await db.execute(
        select(PromptVersion).where(
            and_(
                PromptVersion.id == version_id,
                PromptVersion.prompt_id == prompt_id,
            )
        )
    )
    source_version = result.scalar_one_or_none()
    if not source_version:
        raise NotFound("Source version not found")

    new_prompt = Prompt(
        name=new_name,
        description=f"Forked from {prompt_id} (version {source_version.version_hash})",
        owner_id=user.id,
    )
    db.add(new_prompt)
    await db.flush()

    commit_message = f"Forked from version {source_version.version_hash}"
    new_version = PromptVersion(
        prompt_id=new_prompt.id,
        parent_id=source_version.id,
        version_hash=generate_version_hash(
            source_version.content,
            commit_message,
            source_version.system_content,
            source_version.messages,
            source_version.version_hash,
        ),
        commit_message=commit_message,
        content=source_version.content,
        system_content=source_version.system_content,
        messages=source_version.messages,
        variables=source_version.variables,
        tag="production",
        created_by=user.id,
    )
    db.add(new_version)
    await db.commit()
    # Re-fetch with relationships loaded to avoid lazy-load errors in async context
    result = await db.execute(
        select(Prompt)
        .options(selectinload(Prompt.tags), selectinload(Prompt.versions))
        .where(Prompt.id == new_prompt.id)
    )
    return result.scalar_one()
