# PromptLab

Version control and evaluation for prompts: git-style prompt history, claim-level LLM-as-judge scoring, and paired statistical comparison of runs, wired into CI and live traffic.

FastAPI · async SQLAlchemy · PostgreSQL · Celery + Redis · React 18 + TypeScript · Clerk

## What it does

| Area | Implementation |
| --- | --- |
| Prompt registry | Immutable versions with short hashes and commit messages, `dev` / `staging` / `production` tags (one production version per prompt), unified diffs across system prompt, message list and body, forks, `{{variable}}` extraction |
| Evaluation | Five judge metrics (faithfulness, answer relevance, context precision, context recall, answer correctness) plus latency, tokens and cost from per-model pricing |
| Comparison | Paired t-test per metric on shared dataset rows, 95% confidence intervals, direction-aware winners, coverage accounting for every excluded row |
| Human review | Per-score overrides; summaries and comparisons use the human score when present |
| Regression detection | A completed run is checked against earlier matching runs and flagged as an anomaly (`eval.anomaly` webhook) when a metric mean drops by a configurable threshold, 0.1 by default |
| Integrations | Ingest API and Python SDK for live traces, GitHub Action as an eval gate, HMAC-signed webhooks with a delivery log, SVG score badges |

## Evaluation design

**Verdicts, not scores.** The judge returns atomic verdicts under a strict JSON schema (`statement`, `pass`); the score is computed in code as the passed fraction. Faithfulness splits the answer into claims, context recall splits the reference into facts, context precision issues one verdict per retrieved chunk. Models that do not support structured output fall back to a plain request, and the parser extracts the JSON object from the reply.

**Judge input is data.** Question, context, chunks, answer and reference are fenced in tags that cannot be closed by the content, under a system prompt that tells the judge to ignore instructions found inside them.

**Applicability is recorded, not inferred.** Context recall and answer correctness only apply to rows with a reference answer. Each run stores the exact eligible row IDs per metric and a SHA-256 fingerprint over canonical JSON of the sampled rows (IDs, questions, contexts, references, extras). Two runs are compared only when their fingerprints match, and conditional metrics are paired only when their eligibility manifests agree.

**Resumable pipeline.** Rows are processed in bounded concurrent batches with exponential-backoff judge retries. Results commit per batch; a retried task skips rows that already have results and folds their stored scores into the summary. Sampling is seeded by the run ID, so a resumed run evaluates the same rows. Cancellation is checked between batches and before each row.

**Run outcome is explicit.** A run where every row fails ends `failed` with the first error in its summary; per-row failures are logged. Webhook delivery happens after the run state is committed, so a receiver error never changes a run's result.

## Statistics

The t-test is implemented in `app/core/stats.py` without SciPy: the regularised incomplete beta function (Lentz continued fraction) gives the two-sided p-value, and the 95% critical value is found by bisection on the Student-t survival function. It handles zero-variance differences and single-pair inputs (no CI, no significance claim).

`app/core/comparison.py` keeps raw A−B deltas and orients winners per metric: latency, cost and token counts are lower-is-better, quality metrics higher-is-better, unknown metrics never get a winner. An overall winner requires complete row coverage, complete metric coverage and agreement across every quality metric.

## Security

- Every resource a request references (prompt, version, dataset, model, judge model, eval runs in an A/B test) must belong to the caller; foreign IDs return 404.
- Provider API keys and webhook secrets are Fernet-encrypted at rest with a key derived from `SECRET_KEY`. Production start-up fails on a default or short key.
- `pl_…` API tokens are shown once and stored as SHA-256 hashes with a prefix for display.
- Webhooks: HMAC-SHA256 signature header, SSRF guard (http/https only, every resolved address must be public), three delivery attempts per event, with status, attempt count and last error recorded per delivery.
- CSV export neutralises spreadsheet formula injection.
- Uploads are validated by extension and schema; synthetic generation is bounded and runs only against the caller's own models.
- Outbound LLM calls use per-call clients with explicit timeouts and are closed after use.

## Architecture

```
React (Clerk) ──► FastAPI /api/v1 ──► PostgreSQL
                       │
                       └─► Redis ──► Celery workers ──► OpenAI-compatible endpoints
                                         │              (target model + judge model)
                                         └─► webhooks
```

- Celery workers run with late acknowledgement and `reject_on_worker_lost`, so a task from a killed worker is redelivered and resumes where it stopped. Each worker process reuses one event loop for the async engine.
- Alembic migrations (7 revisions) own the schema; timestamps are timezone-aware.
- The frontend lazy-loads every page route; Recharts only ships with the trends page.
- `/health` reports database and Redis status and returns 503 when either is down.

## Integrations

Live traces:

```python
from promptlab import PromptLab

lab = PromptLab("https://promptlab.example.com", "pl_...")
lab.ingest(
    prompt_id="<uuid>",
    inputs={"question": "...", "context": "...", "expected_answer": "..."},
    output="the model's answer",
)
```

Omit `output` and pass `model_id` to have PromptLab run the prompt. Traces are judged asynchronously on a Celery queue.

CI gate (`.github/actions/promptlab-eval`): creates a run, polls to completion and fails the job when the chosen metric mean is below `min_score`.

```yaml
- uses: ./.github/actions/promptlab-eval
  with:
    api_url: ${{ vars.PROMPTLAB_URL }}
    api_token: ${{ secrets.PROMPTLAB_API_TOKEN }}
    prompt_id: ...
    prompt_version_id: ...
    dataset_id: ...
    model_id: ...
    judge_model_id: ...
    metric: answer_correctness
    min_score: "0.7"
```

Badge: `GET /api/v1/badges/{prompt_id}.svg?metric=answer_correctness`

## Quality gates

CI runs on every push: `ruff`, the backend test suite, frontend `eslint`, `tsc` and a production `vite build`.

The 92 backend tests run against in-memory SQLite and cover the statistics (incomplete beta, t-critical, paired stats), A/B comparison coverage rules, dataset fingerprints, eligibility manifests, ownership checks, CSV and SSRF guards, secret-key validation, Celery task registration, and the full eval pipeline with a stubbed LLM (completion, all-rows-failed, webhook failure isolation).

```bash
cd backend && uv run ruff check app tests && uv run pytest -q
cd frontend && pnpm lint && pnpm build
```

## Quick start

```bash
cp .env.example .env && cp frontend/.env.example frontend/.env   # add Clerk keys
docker-compose up -d postgres redis

cd backend
uv sync
uv run alembic upgrade head
uv run uvicorn app.main:app --reload                              # API
uv run celery -A app.tasks.celery_app worker --loglevel=info      # worker (second terminal)

cd ../frontend && pnpm install && pnpm dev                        # http://localhost:5173
```

`docker-compose up --build` starts the full stack (API, worker, Postgres, Redis).

### Configuration

| Variable | Purpose |
| --- | --- |
| `DATABASE_URL` | PostgreSQL async URL |
| `REDIS_URL` | Celery broker and result backend |
| `SECRET_KEY` | Key material for secret encryption; 32+ random characters when `ENVIRONMENT=production` |
| `ENVIRONMENT` | `development` allows local webhook targets and SQL echo |
| `CLERK_SECRET_KEY`, `CLERK_JWT_ISSUER` | Backend auth |
| `VITE_CLERK_PUBLISHABLE_KEY` | Frontend auth (required at build time) |
| `ALLOWED_ORIGINS` | CORS origins, comma-separated |

## Layout

```
backend/app/
  api/v1/      routes (prompts, datasets, models, eval_runs, ab_tests, analytics, ingest, access, badges)
  core/        stats, comparison, dataset_snapshot, crypto, url_guard, csv_safe, security
  services/    eval pipeline, A/B computation, webhooks, ingest, prompt versioning
  tasks/       Celery app and tasks
backend/alembic/   migrations
frontend/src/      pages, components, stores, types
sdk/promptlab.py   ingest client
.github/           CI workflow and the eval-gate action
```

## License

MIT
