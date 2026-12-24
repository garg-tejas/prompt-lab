"""Behaviour that only exists with real locks, foreign keys and worker processes."""
from __future__ import annotations

import asyncio
import subprocess
import sys
import time
from uuid import uuid4

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError

from app.models.eval import EvalResult
from app.models.prompt import PromptVersion
from app.models.user import User
from app.services import eval_service, prompt_service
from tests.integration.conftest import BACKEND
from tests.factories import add_run, seed


def enqueue(env, run_id, times=1):
    code = (
        "import sys; from app.tasks.eval_tasks import execute_eval_run\n"
        "for _ in range(int(sys.argv[2])): execute_eval_run.delay(sys.argv[1])"
    )
    subprocess.run([sys.executable, "-c", code, str(run_id), str(times)], cwd=BACKEND, env=env, check=True)


async def wait_for(db, run, statuses, timeout=60):
    deadline = time.time() + timeout
    while time.time() < deadline:
        await db.refresh(run)
        await db.commit()
        if run.status in statuses:
            return
        await asyncio.sleep(0.2)
    raise AssertionError(f"run is still {run.status}")


async def result_counts(db, run):
    return tuple((await db.execute(
        select(func.count(), func.count(EvalResult.dataset_row_id.distinct()))
        .where(EvalResult.eval_run_id == run.id)
    )).one())


async def test_run_survives_its_worker_being_killed(db, test_user, stub_llm, worker, service_env):
    s = await seed(db, test_user, rows=12, base_url=stub_llm)
    run = await add_run(db, s, config={"concurrency": 2})
    enqueue(service_env, run.id)
    while (await result_counts(db, run))[0] < 2:
        await asyncio.sleep(0.1)
    stored = set((await db.execute(select(EvalResult.id))).scalars())
    worker.kill_children()
    assert len(stored) < 12

    await wait_for(db, run, ("completed", "failed"))
    assert run.status == "completed", worker.log.read_text()
    assert run.recoveries == 1
    assert await result_counts(db, run) == (12, 12)
    # Work finished before the crash was kept, not redone.
    assert stored <= set((await db.execute(select(EvalResult.id))).scalars())
    assert run.results_summary["metrics"]["faithfulness"]["n"] == 12


async def test_duplicate_deliveries_evaluate_each_row_once(db, test_user, stub_llm, worker, service_env):
    s = await seed(db, test_user, rows=8, base_url=stub_llm)
    run = await add_run(db, s, config={"concurrency": 2})
    enqueue(service_env, run.id, times=3)
    await wait_for(db, run, ("completed", "failed"))
    # Give the duplicates time to look again after the lease.
    await asyncio.sleep(5)
    await db.refresh(run)
    assert run.status == "completed"
    assert await result_counts(db, run) == (8, 8)


async def test_only_one_of_many_workers_claims_a_run(db, sessions, test_user, monkeypatch):
    monkeypatch.setattr(eval_service, "AsyncSessionLocal", sessions)
    s = await seed(db, test_user)
    run = await add_run(db, s)
    outcomes = await asyncio.gather(
        *[eval_service.claim_run(run.id) for _ in range(10)], return_exceptions=True
    )
    busy = [o for o in outcomes if isinstance(o, eval_service.RunBusy)]
    assert len(busy) == 9


async def test_concurrent_commits_form_one_chain(db, sessions, test_user):
    s = await seed(db, test_user)

    async def commit(index):
        async with sessions() as session:
            await prompt_service.create_version(session, s.prompt.id, f"v{index}", "c", test_user)

    await asyncio.gather(*[commit(i) for i in range(8)])
    parents = (await db.execute(select(PromptVersion.parent_id))).scalars().all()
    assert len(parents) == 9 and len(set(parents)) == 9


async def test_concurrent_promotions_leave_one_production_version(db, sessions, test_user):
    s = await seed(db, test_user)
    versions = [
        await prompt_service.create_version(db, s.prompt.id, f"v{i}", "c", test_user) for i in range(8)
    ]

    async def promote(version):
        async with sessions() as session:
            await prompt_service.promote_version(session, s.prompt.id, version.id, "production")

    await asyncio.gather(*[promote(v) for v in versions])
    production = await db.scalar(
        select(func.count()).select_from(PromptVersion)
        .where(PromptVersion.prompt_id == s.prompt.id, PromptVersion.tag == "production")
    )
    assert production == 1


async def test_concurrent_first_logins_create_one_user(db, sessions, monkeypatch):
    from types import SimpleNamespace

    from app.api import deps

    clerk_id = f"clerk_{uuid4().hex}"
    monkeypatch.setattr(deps, "verify_clerk_token", lambda _: {"sub": clerk_id})

    async def login():
        async with sessions() as session:
            return (await deps.get_current_user(SimpleNamespace(credentials="jwt"), session)).id

    ids = await asyncio.gather(*[login() for _ in range(8)])
    assert len(set(ids)) == 1
    assert await db.scalar(select(func.count()).select_from(User).where(User.clerk_id == clerk_id)) == 1


async def test_migrations_match_the_models(engine, alembic):
    result = alembic("check")
    assert result.returncode == 0, result.stderr


async def test_migration_cleans_up_duplicates_before_adding_constraints(db, test_user, engine, alembic):
    s = await seed(db, test_user, rows=1)
    run = await add_run(db, s)
    await db.commit()
    assert alembic("downgrade", "e7c3a1b90f44").returncode == 0
    async with engine.begin() as conn:
        for _ in range(2):
            await conn.execute(text(
                "INSERT INTO eval_results (id, eval_run_id, dataset_row_id, output, latency_ms,"
                " input_tokens, output_tokens, estimated_cost, created_at)"
                " VALUES (gen_random_uuid(), :run, :row, 'o', 1, 1, 1, 0, now())"
            ), {"run": run.id, "row": s.rows[0].id})
        await conn.execute(text(
            "INSERT INTO prompt_versions SELECT gen_random_uuid(), prompt_id, 'def5678', commit_message,"
            " 'newer', variables, tag, created_by, now(), system_content, messages FROM prompt_versions"
        ))
    upgraded = alembic("upgrade", "head")
    assert upgraded.returncode == 0, upgraded.stderr
    assert await result_counts(db, run) == (1, 1)
    kept = (await db.execute(
        select(PromptVersion.content).where(PromptVersion.tag == "production")
    )).scalars().all()
    assert kept == ["newer"]
    parent = await db.scalar(select(PromptVersion.parent_id).where(PromptVersion.content == "newer"))
    assert parent == s.version.id
    with pytest.raises(IntegrityError):
        async with engine.begin() as conn:
            await conn.execute(text("UPDATE prompt_versions SET tag = 'production'"))
