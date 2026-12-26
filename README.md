# PromptLab

[![CI](https://github.com/garg-tejas/prompt-lab/actions/workflows/ci.yml/badge.svg)](https://github.com/garg-tejas/prompt-lab/actions/workflows/ci.yml)

**Find out whether a prompt change made things better, and be able to show why.**

Version control and evaluation for prompts: git-style prompt history, claim-level LLM-as-judge scoring, and paired statistical comparison of runs, wired into CI and live traffic. The evaluation pipeline is a distributed job that keeps its results through worker crashes, duplicate deliveries and provider outages.

FastAPI · async SQLAlchemy · PostgreSQL · Celery + Redis · React 18 + TypeScript · Clerk

## Highlights

- **Claims, not vibes.** The judge never picks a number. It returns pass or fail for each claim, code computes the score, and the UI shows which claim failed.
- **Statistics that can say no.** Paired t-tests written from scratch and checked against SciPy, one primary metric that decides, Holm-corrected guardrails, and a refusal to compare runs that saw different rows or judges.
- **Exactly one result per row.** Leases, heartbeats and fenced writes, tested by sending `SIGKILL` to real Celery workers in the middle of a run.
- **A CI gate that is hard to fool.** A high average over the few rows that survived does not pass.

## What it does

| Area | Implementation |
| --- | --- |
| Prompt registry | Immutable versions with short hashes, commit messages and a link to their parent version, `dev` / `staging` / `production` tags (one production version per prompt, enforced by the database), unified diffs across system prompt, message list and body, forks, `{{variable}}` extraction |
| Evaluation | Five judge metrics (faithfulness, answer relevance, context precision, context recall, answer correctness) plus latency, tokens and cost from per-model pricing, with target and judge cost kept apart |
| Comparison | Paired t-test per metric on shared dataset rows, 95% confidence intervals, direction-aware winners, a primary metric with guardrails, coverage accounting for every excluded row |
| Human review | Per-score overrides; summaries and comparisons use the human score when present |
| Regression detection | A completed run is checked against earlier matching runs (same rows, model and judge; up to five) and flagged as an anomaly (`eval.anomaly` webhook) when a metric mean drops by a configurable threshold (`anomaly_drop`), 0.1 by default |
| Command line | `promptlab run` and `compare` on prompt and dataset files, with the same judge and statistics, no server or database |
| Integrations | Ingest API and Python SDK for live traces, GitHub Action as an eval gate, HMAC-signed webhooks with a delivery log, SVG score badges |

## How evaluation works

**Verdicts, not scores.** The judge returns atomic verdicts under a strict JSON schema (`statement`, `pass`); the score is computed in code as the passed fraction. Faithfulness splits the answer into claims, context recall splits the reference into facts, context precision issues one verdict per retrieved chunk, and a reply with the wrong count is rejected. Models that do not support structured output fall back to a plain request, and the parser extracts the JSON object from the reply. A malformed or ambiguous reply is retried and then recorded as a judge error; it is never guessed into a score.

**"I don't know" is not an error.** An answer that makes no checkable claim is stored as its own outcome, so cautious prompts are not mistaken for judge failures.

**Judge input is data.** Question, context, chunks, answer and reference are fenced in tags that cannot be closed by the content, because anything resembling a fence tag is escaped. A system prompt tells the judge to ignore instructions found inside them.

**Applicability is recorded, not inferred.** Context recall and answer correctness only apply to rows with a reference answer. Each run stores the exact eligible row IDs per metric, a SHA-256 fingerprint over canonical JSON of the sampled rows (IDs, questions, contexts, references, extras), and a hash of the judge's instructions. An A/B test refuses runs whose recorded inputs, judges or instructions differ, and no winner is declared for older runs without a fingerprint. Conditional metrics count as fully covered only when the two eligibility manifests agree.

**Resumable pipeline.** Rows are processed in bounded concurrent batches (1 to 50 rows) with exponential-backoff judge retries. Results commit per batch; a retried task skips rows that already have results and folds their stored scores into the summary. Sampling is seeded by the dataset, sample size and an optional seed, so a resumed run evaluates the same rows, and so does every other run with the same settings. Cancellation is checked before each row and before each batch is saved.

**Run outcome is explicit.** A run where every row fails ends `failed` with the first error in its summary, and so does a run below its minimum row coverage; per-row failures are logged. Webhook delivery happens after the run state is committed, so a receiver error never changes a run's result.

## Command line

The same rendering, judging, summaries and A/B decision as the app, on files. No web UI, PostgreSQL or Redis.

```bash
cd backend && uv sync
export OPENAI_API_KEY=...          # any OpenAI-compatible endpoint: --base-url or OPENAI_BASE_URL
uv run promptlab compare old.txt new.txt --dataset data.jsonl \
  --model <target> --judge <judge> --out-dir runs/
```

A prompt is a text file with `{{variable}}` placeholders (or JSON with `system_content`, `messages`, `content`); a dataset is CSV, JSON or JSONL with `question`, `context` and optionally `expected_answer`. `promptlab run` stores one run as JSON and resumes it, and `promptlab compare` also takes two such files. Exit status: `0` no regression, `1` the candidate is significantly worse on the primary metric or a guardrail, `2` no decision (bad input, missing coverage, or runs that cannot be compared), so a CI step fails on both.

## Measured: the judge against running the SQL

400 Spider dev questions, two prompts (SQL only, or plan first) on two models, 1,600 answers. `gpt-oss-120b` judged `answer_correctness` against the gold SQL; the reference measurement is Spider's execution evaluator. [Protocol](studies/spider/run.sh), committed before the runs; [scores](studies/spider/results/scores.json).

**The claim-level judge is a poor grader of SQL.** It passed an answer (score 1.0) exactly when execution did on **71.8%** of answers (Cohen's kappa 0.44). Calling every answer correct would have scored 68.2%.

| | Judge failed it | Judge passed it |
| --- | --- | --- |
| Execution says correct (1,091) | 387 (35.5%) | 704 |
| Execution says wrong (509) | 445 | 64 (12.6%) |

| Direct minus plan-first | By execution (accuracy) | By judge (mean score) |
| --- | --- | --- |
| Llama 3.1 8B | **+15.5 points** (95% CI 10.4 to 20.6) | +3.8 points (0.1 to 7.4, p = 0.044) |
| Gemma 3 12B | +0.8 points (-2.4 to 3.9) | -0.3 points (-3.5 to 2.8) |

Both A/B decisions matched execution, but on Llama the judge saw a quarter of the drop and only just reached significance.

A manual review of a random sample of verdicts ([labels](studies/spider/results/review.json)) found the judge wrong in 28 of 30 rejections that disagreed with execution, mostly equivalent SQL written differently (`COUNT(id)` for `COUNT(*)`, `MAX` for `ORDER BY ... LIMIT 1`). It also found that execution is not ground truth either: in 8 of the 50 disagreements the judge was right, because of errors in Spider's gold queries or evaluator artefacts. Lowering the pass threshold does not help (at most 74.9% agreement, checked after the fact). The judge sees the question, the gold SQL and the answer, not the schema or data. This is one judge model on one task; it says nothing about prose answers.

To repeat it (about $0.25 through the Hugging Face router):

```bash
# databases/ and dev.json from the Spider release; spider-eval from github.com/taoyds/test-suite-sql-eval
cd studies/spider
uv run --no-project python prepare.py <spider dir> /tmp/spider400.jsonl
rm results/*-direct.json results/*-plan.json      # stored runs would otherwise be resumed
HF_TOKEN=... ./run.sh /tmp/spider400.jsonl
uv run --project ../../backend --with sqlparse --with tqdm --with nltk \
  python score.py /tmp/spider400.jsonl <spider dir>/database <spider-eval>
```

## How a winner is decided

1. One **primary metric** decides: the one you choose, or answer correctness when the dataset has references.
2. Both runs must have evaluated every row, and the primary metric must be scored on all of its eligible rows.
3. The paired difference must be significant at 0.05.
4. If another answer metric is significantly worse after Holm correction, the result is a tie, and the reason is shown.

Context precision and recall are reported but never vote. They grade the dataset's context, which both prompts share, so they cannot tell two prompts apart.

### Statistics

The t-test is implemented in `app/core/stats.py` without SciPy: the regularised incomplete beta function (Lentz continued fraction) gives the two-sided p-value, and the 95% critical value is found by bisection on the Student-t survival function. The tests check both against SciPy. Single-pair inputs get no confidence interval and no significance claim. Zero-variance differences, where the t statistic is undefined, go to an exact sign test that needs at least six pairs to reach significance.

`app/core/comparison.py` keeps raw A−B deltas and orients winners per metric: latency, cost and token counts are lower-is-better, quality metrics higher-is-better, unknown metrics never get a winner.

## Built to survive failure

| What goes wrong | What happens |
| --- | --- |
| A worker is killed mid-run | Late acknowledgement and `reject_on_worker_lost` redeliver the task; once the dead worker's lease expires, the run resumes where it stopped and evaluates only the missing rows |
| The queue delivers a job twice | The second worker cannot take the lease; a unique constraint on (run, row) is the backstop |
| A stalled worker wakes up after losing its lease | Every write re-checks the lease under a row lock, so its results are discarded |
| A run outlives Celery's time limit | It checkpoints between batches and requeues itself |
| A run keeps killing its workers | It is abandoned after three recoveries and marked failed |
| Some rows fail | Only those rows are retried; below 95% coverage (configurable) the run fails instead of reporting a mean |
| The provider rate-limits | One retry loop with exponential backoff; a request is resent without the schema only when the provider rejects the schema |
| A webhook receiver is down | Three attempts, logged; the run's result is unaffected |

## Security

- Every resource a request references (prompt, version, dataset, model, judge model, eval runs in an A/B test) must belong to the caller; foreign IDs return 404. A test sends 24 requests across the API as a second user to check this.
- Provider API keys and webhook secrets are Fernet-encrypted at rest with a key derived from `SECRET_KEY`. Production start-up fails on a default or short key.
- `pl_…` API tokens are shown once and stored as SHA-256 hashes with a prefix for display.
- Webhooks: HMAC-SHA256 signature header, SSRF guard (http/https only, every resolved address must be public), three delivery attempts per event, with status, attempt count and last error recorded per delivery.
- The same SSRF guard covers model endpoints. Both apply outside development; set `ALLOW_PRIVATE_MODEL_HOSTS=true` to use a local model server.
- CSV export neutralises spreadsheet formula injection.
- Uploads are validated by extension and schema; synthetic generation is bounded and runs only against the caller's own models.
- Outbound LLM calls use per-call clients with explicit timeouts and are closed after use.

## Architecture

```
React (Clerk) ──► FastAPI /api/v1 ──► PostgreSQL ◄── leases, results, provenance
                       │                   ▲
                       └─► Redis ──► Celery workers ──► OpenAI-compatible endpoints
                              ▲            │              (target model + judge model)
                        Celery beat        └─► webhooks
                   (recovers stale runs)
```

- Celery workers run with late acknowledgement and `reject_on_worker_lost`. Each worker process reuses one event loop for the async engine.
- Alembic migrations (9 revisions) own the schema; timestamps are timezone-aware. CI checks that the migrations match the models.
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

The SDK has no dependencies:

```bash
uv pip install "git+https://github.com/garg-tejas/prompt-lab#subdirectory=sdk"
```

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

203 backend tests: 195 run anywhere on in-memory SQLite, and 8 use real PostgreSQL, Redis and Celery worker processes. CI runs all of them on every push, along with `ruff`, `eslint`, `tsc`, a production frontend build, and a job that starts the full Docker Compose stack and checks its health.

The suite covers the statistics (incomplete beta, t-critical, paired stats), A/B comparison coverage rules, dataset fingerprints, eligibility manifests, ownership checks, CSV and SSRF guards, secret-key validation, Celery task registration, and the full eval pipeline with a stubbed LLM (completion, all-rows-failed, retries, checkpoints, webhook failure isolation).

The integration tests cover what mocks cannot: killing workers mid-run, duplicate deliveries, ten claims racing for one run, concurrent commits, promotions and first logins, and a migration that must clean up old duplicates before adding constraints.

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

- Judge agreement has been measured only on text-to-SQL, where it is weak (see [above](#measured-the-judge-against-running-the-sql)); treat scores as relative between versions rather than absolute, and prefer a deterministic check where one exists.
- Regression alerts use a fixed drop in the mean, not a significance test. On small datasets, raise `anomaly_drop` or confirm with an A/B comparison.
- API tokens carry the full rights of their owner.

## Layout

```
backend/app/
  cli.py       the `promptlab` command
  api/v1/      routes (prompts, datasets, models, eval_runs, ab_tests, analytics, ingest, access, badges)
  core/        statistics, comparison, templating, fingerprints, encryption, URL guard
  services/    eval pipeline, judge parsing, A/B computation, webhooks, ingest, prompt versioning
  tasks/       Celery app, tasks and the stale-run sweep
backend/alembic/   migrations
backend/tests/     unit and API tests; integration/ needs PostgreSQL and Redis
frontend/src/      pages, components, hooks, types
sdk/               ingest client
studies/           measured results, with the files to repeat them
.github/           CI workflow and the eval-gate action
```

## License

[MIT](LICENSE)
