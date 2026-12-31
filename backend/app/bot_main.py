import asyncio
import logging
from datetime import datetime, timezone
from decimal import Decimal

from aiogram import Bot, Dispatcher
from aiogram.filters import Command
from aiogram.types import Message
from sqlalchemy import and_, func, select

from app.config import settings
from app.models import Account, Provider, Server, Transaction, TransactionKind
from app.services.currency import convert_to_rub
from app.services.forecast import compute_forecast

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

dp = Dispatcher()

HELP_TEXT = (
    "Это бот BillingPanel. Команды: /balance — балансы и прогноз, "
    "/status — статус, /ping — проверка связи."
)
MAX_BALANCE_ACCOUNTS = 14


def _safe_error(exc: Exception) -> str:
    message = str(exc) or type(exc).__name__
    for secret in (
        settings.TELEGRAM_BOT_TOKEN,
        settings.SECRET_KEY,
        settings.ADMIN_PASSWORD,
        settings.SELECTEL_API_TOKEN,
        settings.CLOUD_RU_SECRET_ID,
        settings.FIRST_VDS_PASSWORD,
    ):
        if secret:
            message = message.replace(secret, "***")
    return f"{type(exc).__name__}: {message}"


@dp.message(Command("start"))
async def cmd_start(message: Message) -> None:
    await message.answer(HELP_TEXT)


@dp.message(Command("help"))
async def cmd_help(message: Message) -> None:
    await message.answer(HELP_TEXT)


@dp.message(Command("ping"))
async def cmd_ping(message: Message) -> None:
    await message.answer("pong")


@dp.message(Command("balance"))
async def cmd_balance(message: Message) -> None:
    from app.db import async_session_maker

    try:
        async with async_session_maker() as session:
            rows = (
                await session.execute(
                    select(Account, Provider.name)
                    .join(Provider, Account.provider_id == Provider.id)
                    .where(Account.archived.is_(False))
                    .order_by(Account.id)
                )
            ).all()
            if not rows:
                await message.answer("Аккаунты не добавлены.")
                return

            lines: list[str] = []
            for account, provider_name in rows[:MAX_BALANCE_ACCOUNTS]:
                forecast = await compute_forecast(session, account.id)
                if forecast.balance is not None:
                    balance_text = f"{forecast.balance:.2f} {forecast.currency}"
                else:
                    balance_text = "нет данных"
                lines.append(f"{provider_name} · {account.name}: {balance_text}")

                avg_text = (
                    f"{forecast.avg_daily_charge:.2f} ₽/день"
                    if forecast.avg_daily_charge is not None
                    else "нет данных"
                )
                days_text = (
                    f"{forecast.days_left:.1f} дн."
                    if forecast.days_left is not None
                    else "нет данных"
                )
                topup_text = (
                    f"{forecast.recommended_topup_30d:.2f} ₽ (30 дн.)"
                    if forecast.recommended_topup_30d is not None
                    else "нет данных"
                )
                lines.append(
                    f"  расход ≈ {avg_text}, хватит на {days_text}, "
                    f"пополнить ≈ {topup_text}"
                )
            remaining = len(rows) - MAX_BALANCE_ACCOUNTS
            if remaining > 0:
                lines.append(f"… ещё {remaining} аккаунтов")
        await message.answer("\n".join(lines))
    except Exception as exc:
        await message.answer(f"Ошибка: {_safe_error(exc)}")


@dp.message(Command("status"))
async def cmd_status(message: Message) -> None:
    from app.db import async_session_maker

    try:
        now = datetime.now(timezone.utc)
        month_start = datetime(now.year, now.month, 1, tzinfo=timezone.utc)
        if now.month == 12:
            next_month = datetime(now.year + 1, 1, 1, tzinfo=timezone.utc)
        else:
            next_month = datetime(now.year, now.month + 1, 1, tzinfo=timezone.utc)
        in_month = and_(
            Transaction.happened_at >= month_start,
            Transaction.happened_at < next_month,
        )

        async with async_session_maker() as session:
            accounts_count = await session.scalar(
                select(func.count()).select_from(Account)
            )
            servers_count = await session.scalar(
                select(func.count()).select_from(Server)
            )
            month_rows = (
                await session.execute(
                    select(
                        Transaction.kind,
                        Transaction.currency,
                        func.sum(Transaction.amount),
                    )
                    .where(in_month)
                    .group_by(Transaction.kind, Transaction.currency)
                )
            ).all()
            topups_value = Decimal("0")
            charges_value = Decimal("0")
            for kind, currency, total in month_rows:
                converted = await convert_to_rub(session, Decimal(total), currency)
                if kind == TransactionKind.topup:
                    topups_value += converted
                elif kind == TransactionKind.charge:
                    charges_value += converted
        await message.answer(
            f"Аккаунтов: {accounts_count or 0}, серверов: {servers_count or 0}\n"
            f"За текущий месяц списано {float(charges_value):.2f} ₽ / "
            f"пополнено {float(topups_value):.2f} ₽"
        )
    except Exception as exc:
        await message.answer(f"Ошибка: {_safe_error(exc)}")


async def main() -> None:
    token = settings.TELEGRAM_BOT_TOKEN
    if not token:
        logger.info("TELEGRAM_BOT_TOKEN not set, bot disabled")
        await asyncio.Event().wait()
        return

    bot = Bot(token=token)
    try:
        await dp.start_polling(bot)
    finally:
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
