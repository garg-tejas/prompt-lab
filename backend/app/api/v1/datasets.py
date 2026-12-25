from typing import List
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.api.deps import get_current_user
from app.models.user import User
from app.models.dataset import Dataset, DatasetRow
from app.services import dataset_service, file_parser
from app.schemas.eval import DatasetCreate, DatasetResponse, DatasetDetailResponse, DatasetRowBase

router = APIRouter(prefix="/datasets", tags=["datasets"])


@router.post("", response_model=DatasetResponse)
async def create_dataset(
    data: DatasetCreate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    dataset = await dataset_service.create_dataset(db, data, user)
    return DatasetResponse(
        id=dataset.id,
        name=dataset.name,
        description=dataset.description,
        domain_tag=dataset.domain_tag,
        owner_id=dataset.owner_id,
        created_at=dataset.created_at,
        row_count=len(dataset.rows),
    )


@router.post("/upload", response_model=DatasetResponse)
async def upload_dataset(
    name: str = Form(...),
    description: str = Form(""),
    domain_tag: str = Form(""),
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    try:
        rows = await file_parser.parse_upload_file(file)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"File parsing error: {e}")

    try:
        data = DatasetCreate(
            name=name,
            description=description or None,
            domain_tag=domain_tag or None,
            rows=[DatasetRowBase(**r) for r in rows],
        )
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Data validation error: {e}")

    try:
        dataset = await dataset_service.create_dataset(db, data, user)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Database error: {e}")

    return DatasetResponse(
        id=dataset.id,
        name=dataset.name,
        description=dataset.description,
        domain_tag=dataset.domain_tag,
        owner_id=dataset.owner_id,
        created_at=dataset.created_at,
        row_count=len(dataset.rows),
    )


@router.post("/synthetic", response_model=DatasetResponse)
async def generate_synthetic(
    name: str = Form(...),
    context: str = Form(...),
    num_pairs: int = Form(5),
    description: str = Form(""),
    domain_tag: str = Form(""),
    model_id: UUID = Form(None),  # type: ignore[assignment]
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    from app.services.synthetic_service import generate_qa_pairs
    try:
        rows = await generate_qa_pairs(db, context, min(max(num_pairs, 1), 50), model_id, user)
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=502, detail=str(e))
    data = DatasetCreate(
        name=name,
        description=description or None,
        domain_tag=domain_tag or None,
        rows=[DatasetRowBase(**r) for r in rows],
    )
    dataset = await dataset_service.create_dataset(db, data, user)
    return DatasetResponse(
        id=dataset.id,
        name=dataset.name,
        description=dataset.description,
        domain_tag=dataset.domain_tag,
        owner_id=dataset.owner_id,
        created_at=dataset.created_at,
        row_count=len(dataset.rows),
    )


@router.get("", response_model=List[DatasetResponse])
async def list_datasets(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    datasets = await dataset_service.list_datasets(db, user)
    return [
        DatasetResponse(
            id=d.id,
            name=d.name,
            description=d.description,
            domain_tag=d.domain_tag,
            owner_id=d.owner_id,
            created_at=d.created_at,
            row_count=len(d.rows),
        )
        for d in datasets
    ]


@router.get("/{dataset_id}", response_model=DatasetDetailResponse)
async def get_dataset(
    dataset_id: UUID,
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    result = await db.execute(select(Dataset).where(Dataset.id == dataset_id))
    dataset = result.scalar_one_or_none()
    if not dataset or dataset.owner_id != user.id:
        raise HTTPException(status_code=404, detail="Dataset not found")
    total = await db.scalar(
        select(func.count()).select_from(DatasetRow).where(DatasetRow.dataset_id == dataset.id)
    )
    rows = await db.execute(
        select(DatasetRow)
        .where(DatasetRow.dataset_id == dataset.id)
        .order_by(DatasetRow.created_at)
        .offset(offset)
        .limit(limit)
    )
    return DatasetDetailResponse(
        id=dataset.id,
        name=dataset.name,
        description=dataset.description,
        domain_tag=dataset.domain_tag,
        owner_id=dataset.owner_id,
        created_at=dataset.created_at,
        row_count=total or 0,
        rows=list(rows.scalars().all()),
    )


@router.delete("/{dataset_id}")
async def delete_dataset(
    dataset_id: UUID,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    dataset = await dataset_service.get_dataset(db, dataset_id)
    if not dataset or dataset.owner_id != user.id:
        raise HTTPException(status_code=404, detail="Dataset not found")
    try:
        await dataset_service.delete_dataset(db, dataset)
    except dataset_service.ResourceInUse as e:
        raise HTTPException(status_code=409, detail=str(e))
    return {"ok": True}
