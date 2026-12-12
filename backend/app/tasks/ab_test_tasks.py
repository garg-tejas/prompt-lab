from uuid import UUID

from app.database import AsyncSessionLocal
from app.services.ab_test_service import compute_ab_test
from app.tasks.celery_app import celery_app
from app.tasks.runtime import run_async


async def compute_ab_test_by_id(ab_test_id: str):
    async with AsyncSessionLocal() as db:
        await compute_ab_test(db, UUID(ab_test_id))


@celery_app.task(bind=True, max_retries=3)
def execute_ab_test(self, ab_test_id: str):
    try:
        run_async(compute_ab_test_by_id(ab_test_id))
    except ValueError:
        return
    except Exception as exc:
        raise self.retry(exc=exc, countdown=30)
