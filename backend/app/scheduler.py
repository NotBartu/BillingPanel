from apscheduler.schedulers.asyncio import AsyncIOScheduler

scheduler = AsyncIOScheduler(timezone="UTC")


def start() -> None:
    if not scheduler.running:
        scheduler.start()


def shutdown() -> None:
    if scheduler.running:
        scheduler.shutdown(wait=False)


# TODO(phase 2): register scheduled jobs in this scheduler.
# TODO(phase 2): implement provider API adapters for Selectel, Cloud.ru and FirstVDS.
# TODO(phase 3): schedule forecast calculation jobs.
# TODO(phase 4): schedule Telegram notification jobs.
