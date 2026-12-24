from celery import Celery
from app.config import get_settings

settings = get_settings()

celery_app = Celery(
    "promptlab",
    broker=settings.redis_url,
    backend=settings.redis_url,
    include=["app.tasks.eval_tasks", "app.tasks.ab_test_tasks"],
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    task_track_started=True,
    task_time_limit=3600,
    worker_prefetch_multiplier=1,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    beat_schedule={
        "recover-stale-runs": {
            "task": "app.tasks.eval_tasks.recover_stale_runs",
            "schedule": 60.0,
        },
    },
)
