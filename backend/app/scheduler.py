from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger

from app.config import settings

scheduler = AsyncIOScheduler(timezone="UTC")

SYNC_JOB_ID = "sync-providers"


def start() -> None:
    if not scheduler.running:
        if scheduler.get_job(SYNC_JOB_ID) is None:
            scheduler.add_job(
                "app.services.sync:run_sync_all_job",
                trigger=IntervalTrigger(minutes=max(1, settings.SYNC_INTERVAL_MINUTES)),
                id=SYNC_JOB_ID,
                max_instances=1,
                coalesce=True,
                replace_existing=True,
            )
        scheduler.start()


def shutdown() -> None:
    if scheduler.running:
        scheduler.shutdown(wait=False)


# TODO(phase 3): schedule forecast calculation jobs.
# TODO(phase 4): schedule Telegram notification jobs.
