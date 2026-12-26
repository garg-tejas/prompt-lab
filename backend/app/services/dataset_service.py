from typing import List, Optional
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import func, select
from sqlalchemy.orm import selectinload

from app.models.dataset import Dataset, DatasetRow
from app.models.eval import EvalRun
from app.models.user import User


async def create_dataset(db: AsyncSession, data, owner: User) -> Dataset:
    dataset = Dataset(
        name=data.name,
        description=data.description,
        domain_tag=data.domain_tag,
        owner_id=owner.id,
    )
    db.add(dataset)
    await db.flush()

    for row_data in data.rows:
        row = DatasetRow(
            dataset_id=dataset.id,
            question=row_data.question,
            context=row_data.context,
            expected_answer=row_data.expected_answer,
            extras=getattr(row_data, "extras", None) or {},
        )
        db.add(row)

    await db.commit()
    # Re-fetch with rows loaded to avoid lazy-load error in async context
    return await get_dataset(db, dataset.id)


async def get_dataset(db: AsyncSession, dataset_id: UUID) -> Optional[Dataset]:
    result = await db.execute(
        select(Dataset)
        .options(selectinload(Dataset.rows))
        .where(Dataset.id == dataset_id)
    )
    return result.scalar_one_or_none()


async def list_datasets(db: AsyncSession, owner: User) -> List[tuple[Dataset, int]]:
    """Each dataset with its row count, counted by the database instead of loading the rows."""
    row_count = (
        select(func.count()).where(DatasetRow.dataset_id == Dataset.id).scalar_subquery()
    )
    result = await db.execute(
        select(Dataset, row_count)
        .where(Dataset.owner_id == owner.id)
        .order_by(Dataset.created_at.desc())
    )
    return [tuple(row) for row in result.all()]


class ResourceInUse(Exception):
    """Deleting this would orphan recorded evaluation history."""


async def delete_dataset(db: AsyncSession, dataset: Dataset) -> None:
    used = await db.scalar(select(EvalRun.id).where(EvalRun.dataset_id == dataset.id).limit(1))
    if used:
        raise ResourceInUse("Dataset is used by eval runs and cannot be deleted")
    await db.delete(dataset)
    await db.commit()
