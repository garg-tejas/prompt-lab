"""Requests through the real FastAPI app: tenant isolation, deletes, exports, comparisons."""
from __future__ import annotations

import hashlib
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.exc import StatementError

from app.models.access import ApiToken, Webhook, WebhookDelivery
from app.models.ab_test import ABTest
from app.services import ab_test_service, prompt_service
from tests.factories import add_finished_run, add_run, seed


async def _everything(db, owner):
    s = await seed(db, owner)
    s.run = await add_finished_run(db, s, 0.9)
    s.other = await add_finished_run(db, s, 0.4)
    s.ab = ABTest(
        name="ab", eval_run_a_id=s.run.id, eval_run_b_id=s.other.id, dataset_id=s.dataset.id,
        created_by=owner.id,
    )
    s.hook = Webhook(url="https://example.com", secret="s", events=[], created_by=owner.id)
    s.token = ApiToken(
        name="t", token_prefix="pl_", token_hash=hashlib.sha256(b"t").hexdigest(), created_by=owner.id
    )
    db.add_all([s.ab, s.hook, s.token])
    await db.commit()
    return s


FOREIGN_REQUESTS = [
    ("GET", "/prompts/{prompt.id}", None),
    ("PATCH", "/prompts/{prompt.id}", {"name": "x"}),
    ("POST", "/prompts/{prompt.id}/versions", {"content": "x", "commit_message": "x"}),
    ("POST", "/prompts/{prompt.id}/versions/{version.id}/promote", {"tag": "dev"}),
    ("GET", "/prompts/{prompt.id}/versions/{version.id}/diff/{version.id}", None),
    ("POST", "/prompts/{prompt.id}/fork", {"version_id": "{version.id}", "new_name": "stolen"}),
    ("GET", "/datasets/{dataset.id}", None),
    ("DELETE", "/datasets/{dataset.id}", None),
    ("GET", "/models/{model.id}", None),
    ("DELETE", "/models/{model.id}", None),
    ("GET", "/eval-runs/{run.id}", None),
    ("POST", "/eval-runs/{run.id}/cancel", None),
    ("GET", "/eval-runs/{run.id}/export/json", None),
    ("GET", "/eval-runs/{run.id}/export/csv", None),
    ("GET", "/analytics/prompts/{prompt.id}/trends", None),
    ("GET", "/analytics/runs/{run.id}/compare/{other.id}", None),
    ("POST", "/ab-tests", {"name": "x", "eval_run_a_id": "{run.id}", "eval_run_b_id": "{other.id}"}),
    ("POST", "/ingest", {"prompt_id": "{prompt.id}", "inputs": {}, "output": "x"}),
    ("POST", "/eval-runs", {
        "name": "x", "prompt_id": "{prompt.id}", "prompt_version_id": "{version.id}",
        "dataset_id": "{dataset.id}", "model_id": "{model.id}", "judge_model_id": "{judge.id}",
    }),
    ("GET", "/ab-tests/{ab.id}", None),
    ("DELETE", "/ab-tests/{ab.id}", None),
    ("GET", "/webhooks/{hook.id}/deliveries", None),
    ("DELETE", "/webhooks/{hook.id}", None),
    ("DELETE", "/tokens/{token.id}", None),
]


@pytest.mark.parametrize("method, path, body", FOREIGN_REQUESTS, ids=lambda v: v if isinstance(v, str) else "")
async def test_another_users_resources_look_like_they_do_not_exist(
    api, db, test_user, other_user, method, path, body
):
    s = await _everything(db, test_user)
    api.user = other_user
    if body:
        body = {k: v.format(**vars(s)) if isinstance(v, str) else v for k, v in body.items()}
    response = await api.request(method, path.format(**vars(s)), json=body)
    assert response.status_code == 404


async def test_owner_can_fork(api, db, test_user):
    s = await seed(db, test_user)
    api.user = test_user
    response = await api.post(
        f"/prompts/{s.prompt.id}/fork", json={"version_id": str(s.version.id), "new_name": "copy"}
    )
    assert response.status_code == 200
    assert response.json()["name"] == "copy"
    copy = response.json()["versions"][0]
    assert copy["content"] == "{{question}}"
    assert copy["parent_id"] == str(s.version.id)


async def test_versions_form_a_chain_and_ids_cover_their_history(api, db, test_user, monkeypatch):
    s = await seed(db, test_user)
    api.user = test_user
    body = {"content": "same", "commit_message": "m"}
    first = (await api.post(f"/prompts/{s.prompt.id}/versions", json=body)).json()
    second = (await api.post(f"/prompts/{s.prompt.id}/versions", json=body)).json()
    assert first["parent_id"] == str(s.version.id)
    assert second["parent_id"] == first["id"]

    monkeypatch.setattr(prompt_service.time, "time", lambda: 1.0)
    base = prompt_service.generate_version_hash("c", "m", "s", [], "parent1")
    assert base == prompt_service.generate_version_hash("c", "m", "s", [], "parent1")
    for changed in [
        ("x", "m", "s", [], "parent1"), ("c", "x", "s", [], "parent1"), ("c", "m", "x", [], "parent1"),
        ("c", "m", "s", [{"role": "user", "content": "x"}], "parent1"), ("c", "m", "s", [], "parent2"),
    ]:
        assert prompt_service.generate_version_hash(*changed) != base


async def test_ingest_refuses_another_users_judge(api, db, test_user, other_user):
    mine, theirs = await seed(db, test_user), await seed(db, other_user)
    api.user = test_user
    response = await api.post("/ingest", json={
        "prompt_id": str(mine.prompt.id), "inputs": {}, "output": "x", "judge_model_id": str(theirs.judge.id),
    })
    assert response.status_code == 404


async def test_promotion_replaces_the_production_version(api, db, test_user):
    s = await seed(db, test_user)
    api.user = test_user
    base = f"/prompts/{s.prompt.id}"
    created = await api.post(f"{base}/versions", json={"content": "new", "commit_message": "m"})
    promoted = await api.post(f"{base}/versions/{created.json()['id']}/promote", json={"tag": "production"})
    assert promoted.status_code == 200
    versions = (await api.get(base)).json()["versions"]
    assert [v["content"] for v in versions if v["tag"] == "production"] == ["new"]


async def test_deleting_a_used_dataset_or_model_is_a_conflict(api, db, test_user):
    s = await _everything(db, test_user)
    api.user = test_user
    assert (await api.delete(f"/datasets/{s.dataset.id}")).status_code == 409
    assert (await api.delete(f"/models/{s.model.id}")).status_code == 409
    assert (await api.delete(f"/models/{s.judge.id}")).status_code == 409


async def test_unused_resources_and_used_webhooks_can_be_deleted(api, db, test_user):
    s = await seed(db, test_user)
    hook = Webhook(url="https://example.com", secret="s", events=[], created_by=test_user.id)
    db.add(hook)
    await db.flush()
    db.add(WebhookDelivery(webhook_id=hook.id, event="eval.completed", status="delivered", attempts=1))
    await db.commit()
    api.user = test_user
    for path in (f"/webhooks/{hook.id}", f"/datasets/{s.dataset.id}", f"/models/{s.model.id}"):
        assert (await api.delete(path)).status_code == 200


async def test_run_comparison_keeps_the_requested_order(api, db, test_user):
    s = await _everything(db, test_user)
    api.user = test_user
    forward = (await api.get(f"/analytics/runs/{s.run.id}/compare/{s.other.id}")).json()
    reverse = (await api.get(f"/analytics/runs/{s.other.id}/compare/{s.run.id}")).json()
    assert forward["comparison"]["faithfulness"] == {"a": 0.9, "b": 0.4, "delta": 0.5}
    assert reverse["comparison"]["faithfulness"] == {"a": 0.4, "b": 0.9, "delta": -0.5}


async def test_export_carries_verdicts_and_human_scores(api, db, test_user):
    s = await _everything(db, test_user)
    api.user = test_user
    detail = (await api.get(f"/eval-runs/{s.run.id}")).json()
    score = detail["results"][0]["scores"][0]
    assert score["verdicts"] == [{"statement": "claim", "pass": True}]
    await api.post(f"/eval-runs/scores/{score['id']}/review", json={"score": 0.25, "note": "wrong"})
    exported = (await api.get(f"/eval-runs/{s.run.id}/export/json")).json()
    scores = [item["scores"][0] for item in exported["results"]]
    assert [x["human_score"] for x in scores if x["human_score"] is not None] == [0.25]


async def test_reviewing_an_old_run_never_uses_a_later_run_as_baseline(api, db, test_user):
    s = await seed(db, test_user, rows=1)
    old = await add_finished_run(db, s, 0.5, minutes_ago=60)
    await add_finished_run(db, s, 1.0, minutes_ago=0)
    api.user = test_user
    score = (await api.get(f"/eval-runs/{old.id}")).json()["results"][0]["scores"][0]
    await api.post(f"/eval-runs/scores/{score['id']}/review", json={"score": 0.1})
    assert "anomaly" not in (await api.get(f"/eval-runs/{old.id}")).json()["results_summary"]


async def test_run_settings_reach_the_run_and_are_bounded(api, db, test_user, monkeypatch):
    monkeypatch.setattr(
        "app.api.v1.eval_runs.execute_eval_run", SimpleNamespace(delay=lambda *_: None)
    )
    s = await seed(db, test_user)
    api.user = test_user
    body = {
        "name": "r", "prompt_id": str(s.prompt.id), "prompt_version_id": str(s.version.id),
        "dataset_id": str(s.dataset.id), "model_id": str(s.model.id), "judge_model_id": str(s.judge.id),
    }
    created = await api.post("/eval-runs", json={**body, "config": {"anomaly_drop": 0.25}})
    assert created.json()["config"]["anomaly_drop"] == 0.25
    for config in ({"concurrency": 100000}, {"retry_count": 1000}, {"sample_size": 0}):
        assert (await api.post("/eval-runs", json={**body, "config": config})).status_code == 422


async def test_private_model_hosts_are_refused_outside_development(api, db, test_user, monkeypatch):
    from app.core import url_guard

    monkeypatch.setattr(
        url_guard, "get_settings",
        lambda: SimpleNamespace(environment="production", allow_private_model_hosts=False),
    )
    api.user = test_user
    body = {"name": "m", "model_name": "m", "provider": "x", "api_key": "k"}
    for base_url in ("http://127.0.0.1:9", "http://localhost:99999"):
        assert (await api.post("/models", json={**body, "base_url": base_url})).status_code == 400


async def test_negative_offsets_are_refused(api, db, test_user):
    s = await seed(db, test_user)
    api.user = test_user
    for path in (f"/datasets/{s.dataset.id}", "/traces"):
        assert (await api.get(path, params={"offset": -1})).status_code == 422


async def test_upload_accepts_upper_case_extensions(api, db, test_user):
    api.user = test_user
    response = await api.post(
        "/datasets/upload", data={"name": "d"}, files={"file": ("A.CSV", b"question,context\nq,c\n")}
    )
    assert response.json()["row_count"] == 1


async def test_one_unreadable_webhook_secret_does_not_stop_the_others(db, test_user, monkeypatch):
    from app.services import webhook_service

    sent = []

    async def post(_client, url, **_):
        sent.append(url)
        return httpx.Response(200, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    for name, secret in (("a", "s"), ("b", "enc:v1:broken"), ("c", "s")):
        db.add(Webhook(url=f"https://{name}.example", secret=secret, events=[], created_by=test_user.id))
    await db.commit()
    await webhook_service.dispatch_event(db, test_user.id, "eval.completed", {})
    assert sorted(sent) == ["https://a.example", "https://c.example"]
    statuses = (await db.execute(select(WebhookDelivery.status))).scalars().all()
    assert sorted(statuses) == ["delivered", "delivered", "failed"]


async def test_comparison_that_cannot_be_stored_is_marked_failed(db, test_user, monkeypatch):
    s = await _everything(db, test_user)
    monkeypatch.setattr(ab_test_service, "compare_scores", lambda *_, **__: ({"bad": object()}, []))
    with pytest.raises(StatementError):
        await ab_test_service.compute_ab_test(db, s.ab.id)
    await db.refresh(s.ab)
    assert s.ab.status == "failed"


async def test_cancel_stops_a_run_waiting_to_retry(api, db, test_user):
    s = await seed(db, test_user)
    run = await add_run(db, s, status="retrying")
    api.user = test_user
    assert (await api.post(f"/eval-runs/{run.id}/cancel")).json()["status"] == "cancelled"
