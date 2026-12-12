from app.tasks.celery_app import celery_app
from app.tasks.runtime import run_async
from app.services.eval_service import EvalCancelled, run_eval_pipeline
from app.services.ingest_service import score_trace


@celery_app.task(bind=True, max_retries=3)
def execute_eval_run(self, eval_run_id: str):
    try:
        run_async(run_eval_pipeline(eval_run_id))
    except (EvalCancelled, ValueError):
        return
    except Exception as exc:
        raise self.retry(exc=exc, countdown=60)


@celery_app.task
def score_trace_task(trace_id: str, judge_model_id: str | None = None):
    run_async(score_trace(trace_id, judge_model_id))
