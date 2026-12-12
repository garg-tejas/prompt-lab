"""Shared fixtures: an in-memory SQLite database built from the ORM metadata."""

from __future__ import annotations

from uuid import uuid4

import pytest_asyncio
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.models  # noqa: F401  (registers every table on Base.metadata)
from app.database import Base
from app.models.user import User


@pytest_asyncio.fixture
async def engine():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def sessions(engine):
    return async_sessionmaker(engine, expire_on_commit=False, autoflush=False)


@pytest_asyncio.fixture
async def db(sessions):
    async with sessions() as session:
        yield session


async def make_user(db, name: str = "user") -> User:
    user = User(id=uuid4(), clerk_id=f"clerk_{uuid4().hex[:8]}", email=f"{name}@example.com", name=name)
    db.add(user)
    await db.commit()
    return user


@pytest_asyncio.fixture
async def test_user(db):
    return await make_user(db, "owner")


@pytest_asyncio.fixture
async def other_user(db):
    return await make_user(db, "other")
