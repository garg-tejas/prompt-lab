"""Small builders shared by the database-backed tests."""
from __future__ import annotations

from datetime import timedelta
from types import SimpleNamespace

from app.core.time import utcnow
from app.models.dataset import Dataset, DatasetRow
from app.models.eval import EvalResult, EvalRun, MetricScore
from app.models.model import ModelEndpoint
from app.models.prompt import Prompt, PromptVersion


async def seed(db, owner, *, rows=4, content="{{question}}", base_url="http://x", model_name="m"):
    prompt = Prompt(name="p", owner_id=owner.id)
    dataset = Dataset(name="d", owner_id=owner.id)
    model = ModelEndpoint(
        name="m", model_name=model_name, provider="stub", base_url=base_url, api_key="k",
        cost_per_1k_input=1.0, cost_per_1k_output=1.0, created_by=owner.id,
    )
    judge = ModelEndpoint(
        name="j", model_name="judge", provider="stub", base_url=base_url, api_key="k",
        cost_per_1k_input=10.0, cost_per_1k_output=10.0, is_judge=True, created_by=owner.id,
    )
    db.add_all([prompt, dataset, model, judge])
    await db.flush()
    version = PromptVersion(
        prompt_id=prompt.id, version_hash="abc1234", commit_message="c", content=content,
        tag="production", created_by=owner.id,
    )
    db.add(version)
    items = [
        DatasetRow(dataset_id=dataset.id, question=f"q{i}", context="c", expected_answer="a")
        for i in range(rows)
    ]
    db.add_all(items)
    await db.commit()
    return SimpleNamespace(
        owner=owner, prompt=prompt, version=version, dataset=dataset, model=model, judge=judge, rows=items
    )


async def add_run(db, s, **fields) -> EvalRun:
    values = {
        "name": "run", "prompt_id": s.prompt.id, "prompt_version_id": s.version.id,
        "dataset_id": s.dataset.id, "model_id": s.model.id, "judge_model_id": s.judge.id,
        "config": {}, "created_by": s.owner.id, **fields,
    }
    run = EvalRun(**values)
    db.add(run)
    await db.commit()
    return run


async def add_finished_run(db, s, score: float, minutes_ago: int = 0) -> EvalRun:
    run = await add_run(
        db, s, status="completed", completed_at=utcnow() - timedelta(minutes=minutes_ago),
        results_summary={"total_samples": len(s.rows), "metrics": {"faithfulness": {"mean": score}}},
    )
    for row in s.rows:
        result = EvalResult(
            eval_run_id=run.id, dataset_row_id=row.id, output="o", latency_ms=1.0,
            input_tokens=1, output_tokens=1, estimated_cost=0.0,
        )
        db.add(result)
        await db.flush()
        db.add(MetricScore(
            eval_result_id=result.id, metric_name="faithfulness", score=score,
            verdicts=[{"statement": "claim", "pass": score >= 0.5}], judge_model_id=s.judge.id,
        ))
    await db.commit()
    return run
