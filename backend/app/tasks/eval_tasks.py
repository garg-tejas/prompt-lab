from app.tasks.celery_app import celery_app
from app.tasks.runtime import run_async
from app.config import get_settings
from app.services.eval_service import (
    LeaseLost,
    RunBusy,
    RunCheckpointed,
    find_stale_runs,
    run_eval_pipeline,
)
from app.services.ingest_service import score_trace


@celery_app.task(bind=True, max_retries=3)
def execute_eval_run(self, eval_run_id: str, from_sweep: bool = False):
    final = self.request.retries >= self.max_retries
    try:
        run_async(run_eval_pipeline(eval_run_id, final_attempt=final))
    except RunBusy:
        # A duplicate delivery, or the redelivery of a task whose worker just died. The
        # two look the same, so look again once the current lease must have expired.
        if not from_sweep:
            execute_eval_run.apply_async(
                (eval_run_id,), countdown=get_settings().eval_lease_seconds
            )
    except RunCheckpointed:
        execute_eval_run.delay(eval_run_id)
    except (LeaseLost, ValueError):
        return
    except Exception as exc:
        if final:
            raise
        raise self.retry(exc=exc, countdown=60)


@celery_app.task
def recover_stale_runs():
    """Requeue runs whose worker disappeared without redelivery, e.g. on a hard time limit."""
    for run_id in run_async(find_stale_runs()):
        execute_eval_run.delay(str(run_id), from_sweep=True)


@celery_app.task
def score_trace_task(trace_id: str, judge_model_id: str | None = None):
    run_async(score_trace(trace_id, judge_model_id))
