import logging
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from aiogram import Bot
from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models import (
    Account,
    Provider,
    Server,
    Transaction,
    TransactionKind,
    utcnow,
)
from app.services.currency import convert_to_rub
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

CYCLE_DAYS = {
    "monthly": 30,
    "quarterly": 91,
    "semiannual": 182,
    "annual": 365,
}

RU_CYCLE_NAMES = {
    "monthly": "раз в месяц",
    "quarterly": "раз в 3 месяца",
    "semiannual": "раз в 6 месяцев",
    "annual": "раз в год",
}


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

    forecast = await compute_forecast(session, account_id, window_days=14)
    balance = forecast.balance
    if balance is None:
        return False

    threshold_rub = (
        float(account.alert_balance_rub)
        if account.alert_balance_rub is not None
        else settings.ALERT_BALANCE_RUB
    )
    threshold_days = (
        float(account.alert_days_left)
        if account.alert_days_left is not None
        else settings.ALERT_DAYS_LEFT
    )
    triggered = balance <= threshold_rub or (
        forecast.days_left is not None and forecast.days_left <= threshold_days
    )
    if not triggered:
        return False

    now = utcnow()
    if account.last_alert_sent_at is not None:
        elapsed = now - _ensure_utc(account.last_alert_sent_at)
        if elapsed <= ALERT_COOLDOWN:
            return False

    currency = account.currency
    if currency == "RUB":
        balance_text = f"{balance:.2f} ₽"
    else:
        rub_balance = await convert_to_rub(session, Decimal(str(balance)), currency)
        balance_text = f"{balance:.2f} {currency} (≈ {rub_balance:.2f} ₽)"
    lines = [f"⚠️ {provider_name} · {account.name}: баланс {balance_text}"]
    if forecast.avg_daily_charge is not None:
        line = f"Расход ≈ {forecast.avg_daily_charge:.2f} ₽/день"
        if forecast.days_left is not None:
            line += f", хватит примерно на {forecast.days_left:.1f} дн."
        lines.append(line)
    if forecast.recommended_topup_30d is not None:
        topup_currency = currency if currency != "RUB" else "₽"
        lines.append(
            f"Рекомендуемое пополнение: {forecast.recommended_topup_30d:.2f} {topup_currency}"
        )
    lines.append(f"Порог: {threshold_rub:.0f} ₽ / {threshold_days:.0f} дн.")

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


async def check_server_charge_reminders(session: AsyncSession) -> int:
    rows = (
        await session.execute(
            select(Server, Account.name, Provider.name)
            .join(Account, Server.account_id == Account.id)
            .join(Provider, Account.provider_id == Provider.id)
            .where(
                Server.archived.is_(False),
                Account.archived.is_(False),
                Server.next_charge_at.is_not(None),
            )
            .order_by(Server.id)
        )
    ).all()

    now = utcnow()
    sent_count = 0
    for server, account_name, provider_name in rows:
        try:
            next_charge_at = _ensure_utc(server.next_charge_at)
            days_left = (next_charge_at.date() - now.date()).days
            if days_left > settings.CHARGE_REMIND_DAYS:
                continue
            if (
                server.reminded_charge_at is not None
                and _ensure_utc(server.reminded_charge_at) == next_charge_at
            ):
                continue

            lines = [
                f"📅 {provider_name} · {account_name}: "
                f"списание за сервер «{server.name}»"
            ]
            details: list[str] = []
            if server.price is not None:
                quantized = Decimal(server.price).quantize(Decimal("0.01"))
                price_text = f"{quantized:,.2f}".replace(",", " ").replace(".", ",")
                details.append(f"{price_text} {server.currency}")
            cycle_name = RU_CYCLE_NAMES.get(server.cycle.value)
            if cycle_name is not None:
                details.append(f"({cycle_name})")
            if details:
                lines.append(" ".join(details))

            if days_left >= 0:
                timing = f"через {days_left} дн."
            elif days_left == -1:
                timing = "вчера"
            else:
                timing = f"просрочено на {-days_left} дн."
            lines.append(
                f"Списание {timing} (дата {next_charge_at.strftime('%d.%m.%Y')})"
            )

            if await notify(session, "\n".join(lines)):
                server.reminded_charge_at = next_charge_at
                sent_count += 1
        except Exception as exc:
            logger.warning(
                "Charge reminder failed for server %d: %s",
                server.id,
                type(exc).__name__,
            )
            continue

    if sent_count:
        await session.commit()
    return sent_count


async def run_charge_reminder_job() -> None:
    from app.db import async_session_maker

    async with async_session_maker() as session:
        sent = await check_server_charge_reminders(session)
    logger.info("Charge reminders finished: sent=%d", sent)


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
                    Account.currency,
                    topup_expr,
                    charge_expr,
                )
                .join(Account, Transaction.account_id == Account.id)
                .join(Provider, Account.provider_id == Provider.id)
                .where(
                    Account.archived.is_(False),
                    Transaction.happened_at >= month_start,
                    Transaction.happened_at < month_end,
                )
                .group_by(Account.id, Account.currency, Provider.name, Account.name)
                .order_by(Account.id)
            )
        ).all()

        lines: list[str] = []
        for provider_name, account_name, currency, topups, charges in rows:
            topups_value = Decimal(topups)
            charges_value = Decimal(charges)
            net = topups_value - charges_value
            if currency == "RUB":
                lines.append(
                    f"{provider_name} · {account_name}: списано {_format_rub(charges_value)}, "
                    f"пополнено {_format_rub(topups_value)}, итог {_format_signed_rub(net)}"
                )
            else:
                charges_rub = await convert_to_rub(session, charges_value, currency)
                topups_rub = await convert_to_rub(session, topups_value, currency)
                net_rub = await convert_to_rub(session, net, currency)
                lines.append(
                    f"{provider_name} · {account_name}: "
                    f"списано {charges_value:.2f} {currency} (≈ {charges_rub:.2f} ₽), "
                    f"пополнено {topups_value:.2f} {currency} (≈ {topups_rub:.2f} ₽), "
                    f"итог {net:.2f} {currency} (≈ {net_rub:.2f} ₽)"
                )

    if not lines:
        logger.info("Monthly summary: no transactions, skipping")
        return

    header = f"📊 Сводка за {month_name_ru(month_start.month)} {month_start.year}:"
    text = "\n".join([header, *lines])
    async with async_session_maker() as session:
        sent = await notify(session, text)
    logger.info("Monthly summary finished: accounts=%d sent=%s", len(lines), sent)
