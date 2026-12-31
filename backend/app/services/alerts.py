import logging
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from aiogram import Bot
from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models import Account, Provider, Transaction, TransactionKind, utcnow
from app.services.forecast import compute_forecast

logger = logging.getLogger(__name__)

RU_MONTH_NAMES = (
    "январь",
    "февраль",
    "март",
    "апрель",
    "май",
    "июнь",
    "июль",
    "август",
    "сентябрь",
    "октябрь",
    "ноябрь",
    "декабрь",
)

ALERT_COOLDOWN = timedelta(hours=20)


def month_name_ru(month: int) -> str:
    return RU_MONTH_NAMES[month - 1]


def _ensure_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _format_rub(value: Decimal) -> str:
    quantized = value.quantize(Decimal("0.01"))
    text = f"{quantized:,.2f}".replace(",", " ").replace(".", ",")
    return f"{text} ₽"


def _format_signed_rub(value: Decimal) -> str:
    if value < 0:
        return f"−{_format_rub(-value)}"
    return _format_rub(value)


async def notify(session: AsyncSession, text: str) -> bool:
    del session
    token = settings.TELEGRAM_BOT_TOKEN
    chat_id = settings.TELEGRAM_ADMIN_CHAT_ID
    if not token or not chat_id:
        logger.info("Telegram is not configured, skipping notification")
        return False

    bot = Bot(token=token)
    try:
        await bot.send_message(chat_id=chat_id, text=text)
        return True
    except Exception as exc:
        logger.warning(
            "Failed to send Telegram notification (chat_configured=%s): %s",
            bool(chat_id),
            type(exc).__name__,
        )
        return False
    finally:
        try:
            await bot.session.close()
        except Exception:
            logger.warning("Failed to close Telegram bot session")


async def check_account_alerts(session: AsyncSession, account_id: int) -> bool:
    row = (
        await session.execute(
            select(Account, Provider.name)
            .join(Provider, Account.provider_id == Provider.id)
            .where(Account.id == account_id)
        )
    ).first()
    if row is None:
        return False
    account, provider_name = row

    if account.currency != "RUB":
        logger.info("Skipping alert for account %d: currency is not RUB", account_id)
        return False

    forecast = await compute_forecast(session, account_id, window_days=14)
    balance = forecast.balance
    if balance is None:
        return False

    triggered = balance <= settings.ALERT_BALANCE_RUB or (
        forecast.days_left is not None
        and forecast.days_left <= settings.ALERT_DAYS_LEFT
    )
    if not triggered:
        return False

    now = utcnow()
    if account.last_alert_sent_at is not None:
        elapsed = now - _ensure_utc(account.last_alert_sent_at)
        if elapsed <= ALERT_COOLDOWN:
            return False

    lines = [f"⚠️ {provider_name} · {account.name}: баланс {balance:.2f} ₽"]
    if forecast.avg_daily_charge is not None:
        line = f"Расход ≈ {forecast.avg_daily_charge:.2f} ₽/день"
        if forecast.days_left is not None:
            line += f", хватит примерно на {forecast.days_left:.1f} дн."
        lines.append(line)
    if forecast.recommended_topup_30d is not None:
        lines.append(
            f"Рекомендуемое пополнение: {forecast.recommended_topup_30d:.2f} ₽"
        )

    sent = await notify(session, "\n".join(lines))
    if sent:
        account.last_alert_sent_at = now
        await session.commit()
    return sent


async def run_alert_check_job() -> None:
    from app.db import async_session_maker

    async with async_session_maker() as session:
        account_ids = (
            (
                await session.execute(
                    select(Account.id)
                    .where(Account.archived.is_(False))
                    .order_by(Account.id)
                )
            )
            .scalars()
            .all()
        )
        checked = 0
        sent = 0
        for account_id in account_ids:
            checked += 1
            try:
                if await check_account_alerts(session, account_id):
                    sent += 1
            except Exception as exc:
                await session.rollback()
                logger.warning(
                    "Alert check failed for account %d: %s",
                    account_id,
                    type(exc).__name__,
                )
    logger.info("Alert check finished: accounts=%d sent=%d", checked, sent)


def _previous_month_bounds(now: datetime) -> tuple[datetime, datetime]:
    year = now.year
    month = now.month
    if month == 1:
        prev_year, prev_month = year - 1, 12
    else:
        prev_year, prev_month = year, month - 1
    start = datetime(prev_year, prev_month, 1, tzinfo=timezone.utc)
    if prev_month == 12:
        end = datetime(prev_year + 1, 1, 1, tzinfo=timezone.utc)
    else:
        end = datetime(prev_year, prev_month + 1, 1, tzinfo=timezone.utc)
    return start, end


async def run_monthly_summary_job() -> None:
    from app.db import async_session_maker

    now = utcnow()
    month_start, month_end = _previous_month_bounds(now)
    topup_expr = func.coalesce(
        func.sum(
            case(
                (Transaction.kind == TransactionKind.topup, Transaction.amount),
                else_=Decimal("0"),
            )
        ),
        Decimal("0"),
    )
    charge_expr = func.coalesce(
        func.sum(
            case(
                (Transaction.kind == TransactionKind.charge, Transaction.amount),
                else_=Decimal("0"),
            )
        ),
        Decimal("0"),
    )

    async with async_session_maker() as session:
        rows = (
            await session.execute(
                select(
                    Provider.name,
                    Account.name,
                    topup_expr,
                    charge_expr,
                )
                .join(Account, Transaction.account_id == Account.id)
                .join(Provider, Account.provider_id == Provider.id)
                .where(
                    Account.archived.is_(False),
                    Account.currency == "RUB",
                    Transaction.happened_at >= month_start,
                    Transaction.happened_at < month_end,
                )
                .group_by(Account.id, Provider.name, Account.name)
                .order_by(Account.id)
            )
        ).all()

    lines: list[str] = []
    for provider_name, account_name, topups, charges in rows:
        topups_value = Decimal(topups)
        charges_value = Decimal(charges)
        net = topups_value - charges_value
        lines.append(
            f"{provider_name} · {account_name}: списано {_format_rub(charges_value)}, "
            f"пополнено {_format_rub(topups_value)}, итог {_format_signed_rub(net)}"
        )

    if not lines:
        logger.info("Monthly summary: no transactions, skipping")
        return

    header = f"📊 Сводка за {month_name_ru(month_start.month)} {month_start.year}:"
    text = "\n".join([header, *lines])
    async with async_session_maker() as session:
        sent = await notify(session, text)
    logger.info("Monthly summary finished: accounts=%d sent=%s", len(lines), sent)
