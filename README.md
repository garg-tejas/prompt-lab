# PromptLab

[![CI](https://github.com/garg-tejas/prompt-lab/actions/workflows/ci.yml/badge.svg)](https://github.com/garg-tejas/prompt-lab/actions/workflows/ci.yml)

**Find out whether a prompt change made things better, and be able to show why.**

PromptLab versions prompts like code, scores their answers claim by claim with an LLM judge, and compares two versions with a paired statistical test. The evaluation pipeline is a distributed job that keeps its results through worker crashes, duplicate deliveries and provider outages.

FastAPI · async SQLAlchemy · PostgreSQL · Celery + Redis · React 18 + TypeScript · Clerk

## Highlights

- **Claims, not vibes.** The judge never picks a number. It returns pass or fail for each claim, code computes the score, and the UI shows which claim failed.
- **Statistics that can say no.** Paired t-tests written from scratch and checked against SciPy, one primary metric that decides, Holm-corrected guardrails, and a refusal to compare runs that saw different rows or judges.
- **Exactly one result per row.** Leases, heartbeats and fenced writes, tested by sending `SIGKILL` to real Celery workers in the middle of a run.
- **A CI gate that is hard to fool.** A high average over the few rows that survived does not pass.

## What it does

| Area | Implementation |
| --- | --- |
| Prompt registry | Immutable versions with short IDs and commit messages, `dev` / `staging` / `production` tags, unified diffs across system prompt, messages and body, forks, `{{variable}}` extraction |
| Evaluation | Five judge metrics (faithfulness, answer relevance, context precision, context recall, answer correctness) plus latency, tokens, and separate target and judge cost |
| Comparison | Paired test per metric on shared dataset rows, 95% confidence intervals, a primary metric with guardrails, and an account of every excluded row |
| Human review | Per-score overrides; summaries and comparisons use the human score when present |
| Regression alerts | A completed run is compared with up to five earlier runs on the same rows and judge; a mean that falls by `anomaly_drop` (default 0.1) raises an `eval.anomaly` webhook |
| Integrations | Ingest API with a small Python client for live traces, GitHub Action, HMAC-signed webhooks with a delivery log, SVG score badges |

## How evaluation works

**Verdicts, not scores.** The judge returns `{statement, pass}` items under a strict JSON schema, and the score is the passed fraction. Faithfulness splits the answer into claims, context recall splits the reference into facts, and context precision must return exactly one verdict per retrieved chunk. A malformed or ambiguous reply is retried and then recorded as a judge error; it is never guessed into a score.

**"I don't know" is not an error.** An answer that makes no checkable claim is stored as its own outcome, so cautious prompts are not mistaken for judge failures.

**Judge input is treated as data.** Question, context, answer and reference sit inside tags, and anything resembling one of those tags in the content is escaped. The judge is told to ignore instructions found inside them.

**Every run records what it measured.** A run stores the eligible row IDs per metric, a SHA-256 fingerprint of the exact input rows, and a hash of the judge's instructions. Runs with different inputs, judges or instructions cannot be compared. Samples are drawn from a fixed seed, so two sampled runs score the same rows.

## How a winner is decided

1. One **primary metric** decides: the one you choose, or answer correctness when the dataset has references.
2. Both runs must have evaluated every row, and the primary metric must be scored on all of its eligible rows.
3. The paired difference must be significant at 0.05.
4. If another answer metric is significantly worse after Holm correction, the result is a tie, and the reason is shown.

Context precision and recall are reported but never vote. They grade the dataset's context, which both prompts share, so they cannot tell two prompts apart.

The t-test lives in `app/core/stats.py` with no SciPy at runtime: a regularised incomplete beta function (Lentz continued fraction) gives the p-value, and bisection gives the critical value. The tests compare both with SciPy. When every difference is identical the t statistic is undefined, so an exact sign test takes over; it needs at least six pairs before it will claim anything.

## Built to survive failure

| What goes wrong | What happens |
| --- | --- |
| A worker is killed mid-run | Its lease expires, another worker takes over and evaluates only the missing rows |
| The queue delivers a job twice | The second worker cannot take the lease; a unique constraint on (run, row) is the backstop |
| A stalled worker wakes up after losing its lease | Every write re-checks the lease under a row lock, so its results are discarded |
| A run outlives Celery's time limit | It checkpoints between batches and requeues itself |
| A run keeps killing its workers | It is abandoned after three recoveries and marked failed |
| Some rows fail | Only those rows are retried; below 95% coverage (configurable) the run fails instead of reporting a mean |
| The provider rate-limits | One retry loop with exponential backoff; a request is resent without the schema only when the provider rejects the schema |
| A webhook receiver is down | Three attempts, logged; the run's result is unaffected |

## Security

- Every resource belongs to one user, and another user's ID is treated as if it did not exist. A test sends 21 requests across the API as a second user to check this.
- Provider keys and webhook secrets are Fernet-encrypted at rest with a key derived from `SECRET_KEY`. Production start-up fails on a default or short key.
- `pl_…` API tokens are shown once and stored as SHA-256 hashes.
- Webhook and model URLs must resolve to public addresses outside development. Set `ALLOW_PRIVATE_MODEL_HOSTS=true` to use a local model server.
- CSV exports neutralise spreadsheet formulas.

## Architecture

```
React (Clerk) ──► FastAPI /api/v1 ──► PostgreSQL ◄── leases, results, provenance
                       │                   ▲
                       └─► Redis ──► Celery workers ──► OpenAI-compatible endpoints
                              ▲            │              (target model + judge model)
                        Celery beat        └─► webhooks
                   (recovers stale runs)
```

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

The client is a single dependency-free file, `sdk/promptlab.py`; copy it into your project.

CI gate (`.github/actions/promptlab-eval`): creates a run, waits for it, and fails the job when the metric mean is below `min_score` or fewer than `min_coverage` of the eligible rows were scored. The result is written to the job summary.

```yaml
- uses: garg-tejas/prompt-lab/.github/actions/promptlab-eval@main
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
    min_coverage: "0.95"
```

Badge: `GET /api/v1/badges/{prompt_id}.svg?metric=answer_correctness`

## Tests

185 backend tests: 178 run anywhere on in-memory SQLite, and 7 use real PostgreSQL, Redis and Celery worker processes. CI runs all of them on every push, along with `ruff`, `eslint`, `tsc`, a production frontend build, and a job that starts the full Docker Compose stack and checks its health.

The integration tests cover what mocks cannot: killing workers mid-run, duplicate deliveries, ten workers racing for one run, concurrent promotions and first logins, and a migration that must clean up old duplicates before adding constraints.

```bash
cd backend && uv run ruff check app tests && uv run pytest -q
cd frontend && pnpm lint && pnpm build

# Include the integration tests; the database is wiped, so use a throwaway one
TEST_DATABASE_URL=postgresql+asyncpg://user:pass@localhost:5432/promptlab_test \
TEST_REDIS_URL=redis://localhost:6379/15 uv run pytest -q
```

## Quick start

```bash
cp .env.example .env && cp frontend/.env.example frontend/.env   # add Clerk keys
docker compose up --build                                        # API, worker, beat, Postgres, Redis
cd frontend && pnpm install && pnpm dev                          # http://localhost:5173
```

Register a target and a judge model, upload `demo-dataset.csv`, and start a run.

To run the backend outside Docker:

```bash
docker compose up -d postgres redis
cd backend && uv sync && uv run alembic upgrade head
uv run uvicorn app.main:app --reload
uv run celery -A app.tasks.celery_app worker --beat --loglevel=info   # second terminal
```

### Configuration

| Variable | Purpose |
| --- | --- |
| `DATABASE_URL`, `REDIS_URL` | PostgreSQL async URL; Celery broker and result backend |
| `SECRET_KEY` | Key material for secret encryption; 32+ random characters when `ENVIRONMENT=production` |
| `ENVIRONMENT` | `development` allows private webhook and model URLs, and SQL echo |
| `ALLOW_PRIVATE_MODEL_HOSTS` | Permit local model servers (Ollama, vLLM) outside development |
| `EVAL_LEASE_SECONDS` | Silence after which a worker is presumed dead (default 90) |
| `CLERK_SECRET_KEY`, `CLERK_JWT_ISSUER` | Backend auth |
| `VITE_CLERK_PUBLISHABLE_KEY` | Frontend auth (required at build time) |
| `ALLOWED_ORIGINS` | CORS origins, comma-separated |

## Current limits

- Judge agreement with human labels has not been measured yet, so treat scores as relative between versions rather than absolute.
- Regression alerts use a fixed drop in the mean, not a significance test. On small datasets, raise `anomaly_drop` or confirm with an A/B comparison.
- API tokens carry the full rights of their owner.

## Layout

```
backend/app/
  api/v1/      routes
  core/        statistics, comparison, templating, fingerprints, encryption, URL guard
  services/    evaluation pipeline, judge parsing, A/B computation, webhooks, ingest
  tasks/       Celery app, tasks and the stale-run sweep
backend/tests/     unit and API tests; integration/ needs PostgreSQL and Redis
frontend/src/      pages, components, types
sdk/promptlab.py   ingest client
.github/           CI workflow and the eval-gate action
```

## License

[MIT](LICENSE)
