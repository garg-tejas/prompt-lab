"""The evaluation pipeline with a stubbed model: coverage, leases, retries, sampling."""
from __future__ import annotations

import json
from datetime import timedelta
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from openai import BadRequestError, RateLimitError
from sqlalchemy import func, select

from app.core.time import utcnow
from app.models.eval import EvalResult, EvalRun, MetricScore
from app.services import eval_service
from tests.factories import add_run, seed


def reply(content, tokens=(10, 5)):
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=content))],
        usage=SimpleNamespace(prompt_tokens=tokens[0], completion_tokens=tokens[1]),
    )


def verdicts(*passes):
    items = [{"statement": f"claim {i}", "pass": value} for i, value in enumerate(passes)]
    return json.dumps({"verdicts": items, "explanation": "because"})


@pytest.fixture
def pipeline(monkeypatch, sessions):
    """Route the pipeline to the test database and a scriptable model."""
    env = SimpleNamespace(events=[], seen=[], broken=set(), judge=lambda prompt: verdicts(True))

    async def fake_llm(model, messages, **_):
        text = messages[-1]["content"]
        if model.name == "j":
            return reply(env.judge(text)), 1.0
        env.seen.append(text)
        if text in env.broken:
            raise RuntimeError("provider down")
        return reply(f"answer to {text}"), 1.0

    async def record(_db, _owner, event, _payload):
        env.events.append(event)

    async def no_sleep(_seconds):
        return None

    monkeypatch.setattr(eval_service, "AsyncSessionLocal", sessions)
    monkeypatch.setattr(eval_service, "call_llm", fake_llm)
    monkeypatch.setattr(eval_service, "_keep_lease", lambda *_: no_sleep(0))
    monkeypatch.setattr(eval_service.asyncio, "sleep", no_sleep)
    monkeypatch.setattr("app.services.webhook_service.dispatch_event", record)
    return env


async def count_results(db, run):
    return await db.scalar(
        select(func.count()).select_from(EvalResult).where(EvalResult.eval_run_id == run.id)
    )


async def test_mostly_failed_run_is_not_completed(pipeline, db, test_user):
    s = await seed(db, test_user, rows=20)
    run = await add_run(db, s)
    pipeline.broken = {f"q{i}" for i in range(1, 20)}
    with pytest.raises(RuntimeError, match="Only 1 of 20 rows"):
        await eval_service.run_eval_pipeline(run.id)
    await db.refresh(run)
    assert run.status == "failed"
    assert pipeline.events == ["eval.failed"]


async def test_retry_only_reruns_failed_rows_and_reports_once(pipeline, db, test_user):
    s = await seed(db, test_user, rows=4)
    run = await add_run(db, s)
    pipeline.broken = {"q3"}
    with pytest.raises(RuntimeError):
        await eval_service.run_eval_pipeline(run.id, final_attempt=False)
    await db.refresh(run)
    assert run.status == "retrying"
    assert pipeline.events == []

    pipeline.broken, pipeline.seen = set(), []
    await eval_service.run_eval_pipeline(run.id)
    await db.refresh(run)
    assert run.status == "completed"
    assert pipeline.seen == ["q3"]
    assert run.results_summary["metrics"]["faithfulness"]["n"] == 4
    assert "error" not in run.results_summary
    assert pipeline.events == ["eval.completed"]


async def test_run_without_any_judge_score_fails(pipeline, db, test_user):
    s = await seed(db, test_user, rows=2)
    run = await add_run(db, s)
    pipeline.judge = lambda _: "not json"
    with pytest.raises(ValueError, match="judge model failed"):
        await eval_service.run_eval_pipeline(run.id, final_attempt=False)
    await db.refresh(run)
    assert run.status == "failed"


async def test_verdicts_are_stored_and_an_answer_without_claims_is_not_an_error(pipeline, db, test_user):
    s = await seed(db, test_user, rows=1)
    run = await add_run(db, s)
    pipeline.judge = lambda text: verdicts() if "atomic claims" in text else verdicts(True, False)
    # The single-chunk context needs exactly one verdict.
    base = pipeline.judge
    pipeline.judge = lambda text: verdicts(True) if "retrieved chunk" in text else base(text)
    await eval_service.run_eval_pipeline(run.id)
    stored = {x.metric_name: x for x in (await db.execute(select(MetricScore))).scalars()}
    assert stored["answer_correctness"].verdicts == [
        {"statement": "claim 0", "pass": True}, {"statement": "claim 1", "pass": False},
    ]
    assert stored["faithfulness"].score is None and stored["faithfulness"].verdicts == []
    await db.refresh(run)
    assert run.results_summary["judge_errors"] == 0


async def test_target_and_judge_costs_are_separate(pipeline, db, test_user):
    s = await seed(db, test_user, rows=1)
    await eval_service.run_eval_pipeline((await add_run(db, s)).id)
    result = (await db.execute(select(EvalResult))).scalar_one()
    assert result.estimated_cost == pytest.approx(0.015)  # 15 tokens at 1.0 per 1k
    assert result.judge_cost == pytest.approx(5 * 0.15)  # 5 judge calls at 10.0 per 1k


async def test_prompt_with_an_unknown_variable_fails_before_spending(pipeline, db, test_user):
    s = await seed(db, test_user, content="{{question}} {{tone}}")
    run = await add_run(db, s)
    with pytest.raises(ValueError, match="tone"):
        await eval_service.run_eval_pipeline(run.id)
    assert pipeline.seen == []


async def test_sampled_runs_draw_the_same_rows(pipeline, db, test_user):
    s = await seed(db, test_user, rows=30)
    fingerprints = []
    for seed_value in (0, 0, 1):
        run = await add_run(db, s, config={"sample_size": 10, "sample_seed": seed_value})
        await eval_service.run_eval_pipeline(run.id)
        await db.refresh(run)
        fingerprints.append(run.results_summary["dataset_fingerprint"])
    assert fingerprints[0] == fingerprints[1] != fingerprints[2]


def test_sample_does_not_depend_on_database_row_order():
    rows = [SimpleNamespace(id=uuid4()) for _ in range(50)]
    first = eval_service.sample_rows(rows, "dataset", 10)
    assert first == eval_service.sample_rows(rows[::-1], "dataset", 10)


async def test_live_lease_blocks_a_second_worker(pipeline, db, test_user):
    s = await seed(db, test_user)
    run = await add_run(db, s)
    assert await eval_service.claim_run(run.id)
    with pytest.raises(eval_service.RunBusy):
        await eval_service.claim_run(run.id)


async def test_finished_runs_are_never_run_again(pipeline, db, test_user):
    s = await seed(db, test_user, rows=2)
    run = await add_run(db, s)
    await eval_service.run_eval_pipeline(run.id)
    await eval_service.run_eval_pipeline(run.id)
    assert await count_results(db, run) == 2
    assert pipeline.events == ["eval.completed"]


async def test_stale_run_is_found_recovered_and_eventually_abandoned(pipeline, db, test_user):
    s = await seed(db, test_user)
    long_ago = utcnow() - timedelta(hours=1)
    run = await add_run(db, s, status="running", heartbeat_at=long_ago)
    assert await eval_service.find_stale_runs() == [run.id]
    for _ in range(eval_service.MAX_RECOVERIES):
        assert await eval_service.claim_run(run.id)
        await db.refresh(run)
        run.heartbeat_at = long_ago
        await db.commit()
    assert await eval_service.claim_run(run.id) is None
    await db.refresh(run)
    assert run.status == "failed"
    assert pipeline.events == ["eval.failed"]


async def test_worker_that_lost_its_lease_cannot_write(pipeline, db, test_user, sessions):
    s = await seed(db, test_user, rows=2)
    run = await add_run(db, s)

    original = eval_service._is_cancelled

    async def takeover(run_id):
        async with sessions() as other:
            stolen = await other.get(EvalRun, run.id)
            stolen.lease_token = uuid4()
            await other.commit()
        return await original(run_id)

    eval_service._is_cancelled = takeover
    try:
        with pytest.raises(eval_service.LeaseLost):
            await eval_service.run_eval_pipeline(run.id)
    finally:
        eval_service._is_cancelled = original
    assert await count_results(db, run) == 0


async def test_long_run_is_checkpointed_and_continues(pipeline, db, test_user, monkeypatch):
    s = await seed(db, test_user, rows=4)
    run = await add_run(db, s, config={"concurrency": 2})
    monkeypatch.setattr(eval_service.get_settings(), "eval_run_budget_seconds", -1)
    with pytest.raises(eval_service.RunCheckpointed):
        await eval_service.run_eval_pipeline(run.id)
    await db.refresh(run)
    assert run.status == "pending"
    assert await count_results(db, run) == 2
    await eval_service.run_eval_pipeline(run.id)
    await db.refresh(run)
    assert run.status == "completed"
    assert sorted(pipeline.seen) == ["q0", "q1", "q2", "q3"]


def _status_error(cls, code):
    request = httpx.Request("POST", "http://x")
    return cls("no", response=httpx.Response(code, request=request), body=None)


@pytest.mark.parametrize("error, sent", [
    (_status_error(RateLimitError, 429), 1),
    (_status_error(BadRequestError, 400), 2),
])
async def test_only_a_rejected_schema_triggers_the_plain_request(monkeypatch, error, sent):
    calls = []

    class Client:
        def __init__(self, **options):
            self.chat = SimpleNamespace(completions=self)

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return None

        async def create(self, **request):
            calls.append("response_format" in request)
            if "response_format" in request:
                raise error
            return reply("{}")

    monkeypatch.setattr(eval_service, "AsyncOpenAI", Client)
    model = SimpleNamespace(base_url="http://x", api_key="k", model_name="m")
    try:
        await eval_service.call_llm(model, [], response_format={"type": "json_schema"})
    except RateLimitError:
        pass
    assert len(calls) == sent
