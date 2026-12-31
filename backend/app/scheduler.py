from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from app.config import settings

scheduler = AsyncIOScheduler(timezone="UTC")

SYNC_JOB_ID = "sync-providers"
ALERT_CHECK_JOB_ID = "alert-check"
MONTHLY_SUMMARY_JOB_ID = "monthly-summary"
CHARGE_REMINDERS_JOB_ID = "charge-reminders"
CURRENCY_RATES_JOB_ID = "currency-rates"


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
        if scheduler.get_job(ALERT_CHECK_JOB_ID) is None:
            scheduler.add_job(
                "app.services.alerts:run_alert_check_job",
                trigger=CronTrigger(
                    hour=settings.ALERT_CHECK_HOUR,
                    minute=0,
                    timezone="UTC",
                ),
                id=ALERT_CHECK_JOB_ID,
                max_instances=1,
                coalesce=True,
                replace_existing=True,
            )
        if scheduler.get_job(CHARGE_REMINDERS_JOB_ID) is None:
            scheduler.add_job(
                "app.services.alerts:run_charge_reminder_job",
                trigger=CronTrigger(
                    day_of_week="*",
                    hour=settings.ALERT_CHECK_HOUR,
                    minute=10,
                    timezone="UTC",
                ),
                id=CHARGE_REMINDERS_JOB_ID,
                max_instances=1,
                coalesce=True,
                replace_existing=True,
            )
        if scheduler.get_job(MONTHLY_SUMMARY_JOB_ID) is None:
            scheduler.add_job(
                "app.services.alerts:run_monthly_summary_job",
                trigger=CronTrigger(
                    day=1,
                    hour=settings.ALERT_CHECK_HOUR,
                    minute=5,
                    timezone="UTC",
                ),
                id=MONTHLY_SUMMARY_JOB_ID,
                max_instances=1,
                coalesce=True,
                replace_existing=True,
            )
        if scheduler.get_job(CURRENCY_RATES_JOB_ID) is None:
            scheduler.add_job(
                "app.services.currency:fetch_cbr_rates_job",
                trigger=CronTrigger(hour=6, minute=0, timezone="UTC"),
                id=CURRENCY_RATES_JOB_ID,
                max_instances=1,
                coalesce=True,
                replace_existing=True,
            )
        scheduler.start()


def shutdown() -> None:
    if scheduler.running:
        scheduler.shutdown(wait=False)
