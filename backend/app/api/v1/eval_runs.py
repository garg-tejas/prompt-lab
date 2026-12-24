import csv
import io
import json
from typing import List
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.csv_safe import csv_safe
from app.database import get_db
from app.api.deps import get_current_user
from app.models.user import User
from app.services import eval_service
from app.services.metrics import summary_value
from app.models.eval import EvalResult, MetricScore
from app.schemas.eval import EvalRunCreate, EvalRunResponse, EvalRunDetailResponse
from app.tasks.eval_tasks import execute_eval_run

router = APIRouter(prefix="/eval-runs", tags=["eval-runs"])


@router.post("", response_model=EvalRunResponse)
async def create_eval_run(
    data: EvalRunCreate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    try:
        eval_run = await eval_service.create_eval_run(db, data, user)
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    execute_eval_run.delay(str(eval_run.id))
    return EvalRunResponse.model_validate(eval_run)


@router.post("/{eval_run_id}/cancel", response_model=EvalRunResponse)
async def cancel_eval_run(
    eval_run_id: UUID,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    run = await eval_service.get_eval_run(db, eval_run_id)
    if not run or run.created_by != user.id:
        raise HTTPException(status_code=404, detail="Eval run not found")
    run = await eval_service.cancel_eval_run(db, run)
    return EvalRunResponse.model_validate(run)


class HumanReviewBody(BaseModel):
    score: float = Field(ge=0, le=1)
    note: str | None = None


@router.post("/scores/{score_id}/review", response_model=dict)
async def review_score(
    score_id: UUID,
    body: HumanReviewBody,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    score = await db.get(MetricScore, score_id)
    if not score:
        raise HTTPException(status_code=404, detail="Score not found")
    loaded = await db.execute(
        select(MetricScore)
        .options(selectinload(MetricScore.eval_result).selectinload(EvalResult.eval_run))
        .where(MetricScore.id == score_id)
    )
    score = loaded.scalar_one_or_none()
    if not score or score.eval_result.eval_run.created_by != user.id:
        raise HTTPException(status_code=404, detail="Score not found")
    score.human_score = body.score
    score.human_note = body.note
    run = score.eval_result.eval_run
    stored = await db.execute(
        select(MetricScore).join(EvalResult).where(EvalResult.eval_run_id == run.id)
    )
    buckets: dict[str, list] = {}
    for item in stored.scalars().all():
        buckets.setdefault(item.metric_name, []).append(
            summary_value(item)
        )
    previous = run.results_summary or {}
    progress = previous.get("progress") or {}
    # Recompute derived values while retaining evaluation-time provenance. Never
    # reconstruct the fingerprint or eligibility from the current mutable dataset.
    summary = {
        **previous,
        **eval_service._summarize(
            buckets,
            progress.get("total", previous.get("total_samples", 0)),
            previous.get("failed_rows") or 0,
            progress.get("completed") or 0,
        ),
    }
    # An anomaly is derived from metric means, so an old flag may no longer apply
    # after a review (and a review can also introduce a new regression).
    summary.pop("anomaly", None)
    anomaly = await eval_service._detect_anomaly(db, run, summary)
    if anomaly:
        summary["anomaly"] = anomaly
    run.results_summary = summary
    await db.commit()
    return {"id": str(score.id), "human_score": score.human_score}


@router.get("", response_model=List[EvalRunResponse])
async def list_eval_runs(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    runs = await eval_service.list_eval_runs(db, user)
    return [EvalRunResponse.model_validate(r) for r in runs]


@router.get("/{eval_run_id}", response_model=EvalRunDetailResponse)
async def get_eval_run(
    eval_run_id: UUID,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    run = await eval_service.get_eval_run(db, eval_run_id)
    if not run or run.created_by != user.id:
        raise HTTPException(status_code=404, detail="Eval run not found")
    return EvalRunDetailResponse.model_validate(run)


@router.get("/{eval_run_id}/export/json")
async def export_json(
    eval_run_id: UUID,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    run = await eval_service.get_eval_run(db, eval_run_id)
    if not run or run.created_by != user.id:
        raise HTTPException(status_code=404, detail="Eval run not found")

    data = {
        "run": {
            "id": str(run.id),
            "name": run.name,
            "status": run.status,
            "created_at": run.created_at.isoformat(),
            "config": run.config,
            "results_summary": run.results_summary,
        },
        "results": [
            {
                "dataset_row_id": str(r.dataset_row_id),
                "output": r.output,
                "latency_ms": r.latency_ms,
                "input_tokens": r.input_tokens,
                "output_tokens": r.output_tokens,
                "estimated_cost": r.estimated_cost,
                "judge_cost": r.judge_cost,
                "scores": [
                    {
                        "metric_name": s.metric_name,
                        "score": s.score,
                        "human_score": s.human_score,
                        "human_note": s.human_note,
                        "explanation": s.explanation,
                        "verdicts": s.verdicts,
                    }
                    for s in r.scores
                ],
            }
            for r in run.results
        ],
    }
    return Response(
        content=json.dumps(data, indent=2),
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="run-{eval_run_id}.json"'},
    )


@router.get("/{eval_run_id}/export/csv")
async def export_csv(
    eval_run_id: UUID,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    run = await eval_service.get_eval_run(db, eval_run_id)
    if not run or run.created_by != user.id:
        raise HTTPException(status_code=404, detail="Eval run not found")

    output = io.StringIO()
    writer = csv.writer(output)
    metric_names = sorted({score.metric_name for result in run.results for score in result.scores})
    writer.writerow([
        "dataset_row_id",
        "output",
        "latency_ms",
        "input_tokens",
        "output_tokens",
        "estimated_cost",
        "judge_cost",
        *metric_names,
    ])
    for r in run.results:
        by_name = {s.metric_name: s.human_score if s.human_score is not None else s.score for s in r.scores}
        writer.writerow([
            str(r.dataset_row_id),
            csv_safe(r.output),
            r.latency_ms,
            r.input_tokens,
            r.output_tokens,
            r.estimated_cost,
            r.judge_cost,
            *[by_name.get(name, "") for name in metric_names],
        ])

    return Response(
        content=output.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="run-{eval_run_id}.csv"'},
    )
