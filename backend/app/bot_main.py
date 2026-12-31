import asyncio
import logging
import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation

from aiogram import Bot, Dispatcher
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    BotCommand,
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
    WebAppInfo,
)
from sqlalchemy import and_, func, select

from app.config import settings
from app.models import (
    Account,
    BalanceSnapshot,
    Provider,
    Server,
    SnapshotSource,
    Transaction,
    TransactionKind,
    TransactionSource,
    utcnow,
)
from app.services.currency import convert_to_rub
from app.services.forecast import compute_forecast
from app.services.sync import (
    SyncResult,
    sync_account as sync_account_service,
    sync_all as sync_all_service,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

dp = Dispatcher(storage=MemoryStorage())

MAX_BALANCE_ACCOUNTS = 14
UPCOMING_SERVER_LIMIT = 8
MAX_AMOUNT = Decimal("9999999999.99")
CHARGE_CYCLE_DAYS = {
    "monthly": 30,
    "quarterly": 91,
    "semiannual": 182,
    "annual": 365,
}

BOT_COMMANDS = [
    BotCommand(command="start", description="о боте и кнопка панели"),
    BotCommand(command="help", description="список команд"),
    BotCommand(command="balance", description="балансы и прогнозы"),
    BotCommand(command="status", description="сводка за месяц"),
    BotCommand(command="accounts", description="аккаунты (кнопки управления)"),
    BotCommand(command="servers", description="серверы (кнопки управления)"),
    BotCommand(command="upcoming", description="ближайшие списания"),
    BotCommand(command="sync", description="синхронизировать все аккаунты"),
    BotCommand(command="topup", description="пополнение: /topup <аккаунт> <сумма>"),
    BotCommand(
        command="charge", description="списание: /charge <аккаунт> <сумма> [сервер]"
    ),
    BotCommand(
        command="snapshot", description="снимок баланса: /snapshot <аккаунт> <сумма>"
    ),
    BotCommand(
        command="setnext", description="дата списания: /setnext <сервер> <ДД.ММ.ГГГГ>"
    ),
    BotCommand(command="cancel", description="отменить ввод"),
    BotCommand(command="ping", description="проверка связи"),
]

HELP_TEXT = (
    "Команды BillingPanel:\n"
    "/start — о боте и кнопка панели\n"
    "/help — этот список\n"
    "/balance — балансы и прогнозы\n"
    "/status — сводка за месяц\n"
    "/accounts — аккаунты (кнопки управления)\n"
    "/servers — серверы (кнопки управления)\n"
    "/upcoming — ближайшие списания\n"
    "/sync — синхронизировать все аккаунты\n"
    "/topup <id> <сумма> — пополнение; при одном аккаунте можно /topup <сумма>\n"
    "/charge <id> <сумма> [id сервера] — списание\n"
    "/snapshot <id> <сумма> — снимок баланса; при одном аккаунте можно /snapshot <сумма>\n"
    "/setnext <id сервера> <ДД.ММ.ГГГГ> — дата списания\n"
    "/cancel — отменить ввод\n"
    "/ping — проверка связи"
)

START_TEXT = "Это BillingPanel. Команды — меню или /help."
CANCEL_TEXT = "Отменено."
ASK_AMOUNT_TEXT = "Введите сумму (₽/валюта аккаунта):"
ASK_DATE_TEXT = "Введите дату (ДД.ММ.ГГГГ):"
INVALID_INPUT_TEXT = "Не понял, введите ещё раз или /cancel"


class TopupFlow(StatesGroup):
    amount = State()


class ChargeFlow(StatesGroup):
    amount = State()


class SnapFlow(StatesGroup):
    amount = State()


class DateFlow(StatesGroup):
    date_text = State()


def _secret_values() -> tuple[str, ...]:
    return tuple(
        secret
        for secret in (
            settings.TELEGRAM_BOT_TOKEN,
            settings.SECRET_KEY,
            settings.ADMIN_PASSWORD,
            settings.SELECTEL_API_TOKEN,
            settings.SELECTEL_SERVICE_PASSWORD,
            settings.CLOUD_RU_KEY_ID,
            settings.CLOUD_RU_SECRET_ID,
            settings.FIRST_VDS_PASSWORD,
        )
        if secret
    )


def _mask_secrets(text: str) -> str:
    for secret in _secret_values():
        text = text.replace(secret, "***")
    return text


def _safe_error(exc: Exception) -> str:
    message = str(exc) or type(exc).__name__
    return f"{type(exc).__name__}: {_mask_secrets(message)}"


def _is_allowed_chat(chat_id: int | None) -> bool:
    admin_chat_id = settings.TELEGRAM_ADMIN_CHAT_ID
    if not admin_chat_id:
        return True
    return chat_id is not None and str(chat_id) == admin_chat_id


async def _guard_message(message: Message) -> bool:
    chat = message.chat
    chat_id = chat.id if chat is not None else None
    if _is_allowed_chat(chat_id):
        return True
    await message.answer("Доступ запрещён")
    return False


async def _guard_callback(query: CallbackQuery) -> bool:
    chat_id = (
        query.message.chat.id
        if query.message is not None and query.message.chat is not None
        else None
    )
    if _is_allowed_chat(chat_id):
        return True
    await query.answer("Доступ запрещён", show_alert=True)
    return False


def _ensure_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _format_money(value: Decimal | float | str, currency: str) -> str:
    amount = Decimal(str(value)).quantize(Decimal("0.01"))
    text = f"{amount:,.2f}".replace(",", " ").replace(".", ",")
    if currency == "RUB":
        return f"{text} ₽"
    return f"{text} {currency}"


def _format_amount(value: Decimal, currency: str) -> str:
    amount = value.quantize(Decimal("0.01"))
    return f"{amount:.2f}".replace(".", ",") + f" {currency}"


def _format_days(value: float) -> str:
    if value == int(value):
        return str(int(value))
    return f"{value:.1f}"


def _timing_text(days: int) -> str:
    if days >= 0:
        return f"через {days} дн."
    if days == -1:
        return "вчера"
    return f"просрочено на {-days} дн."


def _days_until(target: datetime, now: datetime | None = None) -> int:
    current = _ensure_utc(now or utcnow())
    target_utc = _ensure_utc(target)
    return (target_utc.date() - current.date()).days


def _parse_amount(text: str) -> Decimal | None:
    raw = text.strip().replace(" ", "")
    if not raw:
        return None
    raw = raw.replace(",", ".")
    try:
        value = Decimal(raw)
    except InvalidOperation:
        return None
    if not value.is_finite() or value <= 0 or value > MAX_AMOUNT:
        return None
    return value.quantize(Decimal("0.01"))


_DATE_RE_4 = re.compile(r"^(\d{2})\.(\d{2})\.(\d{4})$")
_DATE_RE_2 = re.compile(r"^(\d{2})\.(\d{2})\.(\d{2})$")


def _parse_date(text: str) -> datetime | None:
    raw = text.strip()
    match = _DATE_RE_4.match(raw)
    if match is not None:
        day, month, year = (int(part) for part in match.groups())
    else:
        match = _DATE_RE_2.match(raw)
        if match is None:
            return None
        day, month, short_year = (int(part) for part in match.groups())
        year = 2000 + short_year
    try:
        return datetime(year, month, day, 12, 0, tzinfo=timezone.utc)
    except ValueError:
        return None


def _split_args(message: Message) -> list[str]:
    return (message.text or "").split()[1:]


def _parse_int(value: str) -> int | None:
    try:
        return int(value)
    except ValueError:
        return None


def _advance_server_charge(server: Server, happened_at: datetime) -> None:
    cycle_days = CHARGE_CYCLE_DAYS.get(server.cycle.value)
    if cycle_days is None or server.next_charge_at is None:
        return
    next_charge = _ensure_utc(server.next_charge_at)
    happened = _ensure_utc(happened_at)
    while next_charge <= happened:
        next_charge += timedelta(days=cycle_days)
    server.next_charge_at = next_charge


def _format_sync_result(
    result: SyncResult, provider_name: str, account_name: str
) -> str:
    if result.error:
        return f"❌ {account_name}: {_mask_secrets(result.error)}"
    label = f"{provider_name} · {account_name}" if provider_name else account_name
    return f"ok: {label} (+{result.transactions_added} транзакций)"


async def _active_account_ids(session) -> list[int]:
    return list(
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


@dp.message(Command("start"))
async def cmd_start(message: Message) -> None:
    if not await _guard_message(message):
        return
    keyboard = ReplyKeyboardMarkup(
        keyboard=[
            [
                KeyboardButton(
                    text="Открыть панель",
                    web_app=WebAppInfo(url=settings.PANEL_URL),
                )
            ]
        ],
        resize_keyboard=True,
    )
    await message.answer(START_TEXT, reply_markup=keyboard)


@dp.message(Command("help"))
async def cmd_help(message: Message) -> None:
    if not await _guard_message(message):
        return
    await message.answer(HELP_TEXT)


@dp.message(Command("ping"))
async def cmd_ping(message: Message) -> None:
    if not await _guard_message(message):
        return
    await message.answer("pong")


@dp.message(Command("cancel"))
async def cmd_cancel(message: Message, state: FSMContext) -> None:
    if not await _guard_message(message):
        return
    await state.clear()
    await message.answer(CANCEL_TEXT)


@dp.message(Command("balance"))
async def cmd_balance(message: Message) -> None:
    if not await _guard_message(message):
        return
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
        logger.warning("Command balance failed: %s", type(exc).__name__)
        await message.answer(f"Ошибка: {_safe_error(exc)}")


@dp.message(Command("status"))
async def cmd_status(message: Message) -> None:
    if not await _guard_message(message):
        return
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
        logger.warning("Command status failed: %s", type(exc).__name__)
        await message.answer(f"Ошибка: {_safe_error(exc)}")


@dp.message(Command("accounts"))
async def cmd_accounts(message: Message) -> None:
    if not await _guard_message(message):
        return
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
            buttons: list[list[InlineKeyboardButton]] = []
            for index, (account, provider_name) in enumerate(rows, start=1):
                forecast = await compute_forecast(session, account.id)
                if forecast.balance is not None:
                    balance_text = _format_money(forecast.balance, forecast.currency)
                else:
                    balance_text = "нет данных"
                if forecast.days_left is not None:
                    days_text = f", хватит на ~{_format_days(forecast.days_left)} дн."
                else:
                    days_text = ""
                lines.append(
                    f"{index}. id {account.id} · {provider_name} · "
                    f"{account.name} ({account.currency}) — "
                    f"баланс {balance_text}{days_text}"
                )
                buttons.append(
                    [
                        InlineKeyboardButton(
                            text="🔄 Синк",
                            callback_data=f"acc:sync:{account.id}",
                        ),
                        InlineKeyboardButton(
                            text="💰 Снимок",
                            callback_data=f"acc:snap:{account.id}",
                        ),
                        InlineKeyboardButton(
                            text="➕ Топ-ап",
                            callback_data=f"acc:topup:{account.id}",
                        ),
                        InlineKeyboardButton(
                            text="➖ Списание",
                            callback_data=f"acc:charge:{account.id}",
                        ),
                    ]
                )
        await message.answer(
            "\n".join(lines),
            reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
        )
    except Exception as exc:
        logger.warning("Command accounts failed: %s", type(exc).__name__)
        await message.answer(f"Ошибка: {_safe_error(exc)}")


@dp.message(Command("servers"))
async def cmd_servers(message: Message) -> None:
    if not await _guard_message(message):
        return
    from app.db import async_session_maker

    try:
        async with async_session_maker() as session:
            rows = (
                await session.execute(
                    select(Server, Account.name, Provider.name)
                    .join(Account, Server.account_id == Account.id)
                    .join(Provider, Account.provider_id == Provider.id)
                    .where(Server.archived.is_(False), Account.archived.is_(False))
                    .order_by(Server.id)
                )
            ).all()
            if not rows:
                await message.answer("Серверы не добавлены.")
                return

            now = utcnow()
            lines: list[str] = []
            buttons: list[list[InlineKeyboardButton]] = []
            for index, (server, _account_name, provider_name) in enumerate(
                rows, start=1
            ):
                details: list[str] = []
                if server.ip:
                    details.append(f"IP {server.ip}")
                details.append(f"тариф {server.plan}")
                if server.next_charge_at is not None:
                    charge_at = _ensure_utc(server.next_charge_at)
                    days = _days_until(charge_at, now)
                    details.append(
                        f"списание {charge_at.strftime('%d.%m.%Y')} "
                        f"({_timing_text(days)})"
                    )
                else:
                    details.append("списание не задано")
                lines.append(
                    f"{index}. id {server.id} · [{provider_name}] {server.name} — "
                    + ", ".join(details)
                )
                buttons.append(
                    [
                        InlineKeyboardButton(
                            text="📅 Дата",
                            callback_data=f"srv:date:{server.id}",
                        ),
                        InlineKeyboardButton(
                            text="➖ Списание",
                            callback_data=f"srv:charge:{server.id}",
                        ),
                    ]
                )
        await message.answer(
            "\n".join(lines),
            reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
        )
    except Exception as exc:
        logger.warning("Command servers failed: %s", type(exc).__name__)
        await message.answer(f"Ошибка: {_safe_error(exc)}")


@dp.message(Command("upcoming"))
async def cmd_upcoming(message: Message) -> None:
    if not await _guard_message(message):
        return
    from app.db import async_session_maker

    try:
        now = utcnow()
        lines: list[str] = []
        async with async_session_maker() as session:
            server_rows = (
                await session.execute(
                    select(Server, Account.name, Provider.name)
                    .join(Account, Server.account_id == Account.id)
                    .join(Provider, Account.provider_id == Provider.id)
                    .where(
                        Server.archived.is_(False),
                        Account.archived.is_(False),
                        Server.next_charge_at.is_not(None),
                    )
                    .order_by(Server.next_charge_at.asc(), Server.id)
                    .limit(UPCOMING_SERVER_LIMIT)
                )
            ).all()
            for server, _account_name, _provider_name in server_rows:
                charge_at = _ensure_utc(server.next_charge_at)
                days = _days_until(charge_at, now)
                lines.append(
                    f"📅 {server.name} — {charge_at.strftime('%d.%m.%Y')} "
                    f"({_timing_text(days)})"
                )

            account_rows = (
                await session.execute(
                    select(Account, Provider.name)
                    .join(Provider, Account.provider_id == Provider.id)
                    .where(Account.archived.is_(False))
                    .order_by(Account.id)
                )
            ).all()
            for account, provider_name in account_rows:
                forecast = await compute_forecast(session, account.id)
                if forecast.days_left is None or forecast.days_left > 7:
                    continue
                if forecast.balance is not None:
                    balance_text = _format_money(forecast.balance, forecast.currency)
                else:
                    balance_text = "нет данных"
                lines.append(
                    f"⚠️ {provider_name} · {account.name}: баланс {balance_text}, "
                    f"хватит на {_format_days(forecast.days_left)} дн."
                )

        if not lines:
            await message.answer("Нет ближайших списаний.")
            return
        await message.answer("\n".join(lines))
    except Exception as exc:
        logger.warning("Command upcoming failed: %s", type(exc).__name__)
        await message.answer(f"Ошибка: {_safe_error(exc)}")


@dp.message(Command("sync"))
async def cmd_sync(message: Message) -> None:
    if not await _guard_message(message):
        return
    from app.db import async_session_maker

    try:
        async with async_session_maker() as session:
            results = await sync_all_service(session)
            if not results:
                await message.answer("Аккаунты не добавлены.")
                return
            account_ids = [result.account_id for result in results]
            meta_rows = (
                await session.execute(
                    select(Account.id, Account.name, Provider.name)
                    .join(Provider, Account.provider_id == Provider.id)
                    .where(Account.id.in_(account_ids))
                )
            ).all()
            meta = {
                account_id: (provider_name, account_name)
                for account_id, account_name, provider_name in meta_rows
            }
        lines: list[str] = []
        for result in results:
            provider_name, account_name = meta.get(
                result.account_id, ("", f"#{result.account_id}")
            )
            lines.append(_format_sync_result(result, provider_name, account_name))
        await message.answer("\n".join(lines))
    except Exception as exc:
        logger.warning("Command sync failed: %s", type(exc).__name__)
        await message.answer(f"Ошибка: {_safe_error(exc)}")


async def _perform_topup(session, account: Account, amount: Decimal) -> str:
    tx = Transaction(
        account_id=account.id,
        kind=TransactionKind.topup,
        amount=amount,
        currency=account.currency,
        happened_at=utcnow(),
        source=TransactionSource.manual,
    )
    session.add(tx)
    await session.commit()
    return f"➕ Пополнение: {_format_amount(amount, account.currency)} → {account.name}"


async def _perform_charge(
    session, account: Account, amount: Decimal, server: Server | None
) -> str:
    happened_at = utcnow()
    tx = Transaction(
        account_id=account.id,
        server_id=server.id if server is not None else None,
        kind=TransactionKind.charge,
        amount=amount,
        currency=account.currency,
        happened_at=happened_at,
        source=TransactionSource.manual,
    )
    session.add(tx)
    if server is not None:
        _advance_server_charge(server, happened_at)
    await session.commit()
    server_part = f" ({server.name})" if server is not None else ""
    return (
        f"➖ Списание: {_format_amount(amount, account.currency)} → "
        f"{account.name}{server_part}"
    )


async def _perform_snapshot(session, account: Account, amount: Decimal) -> str:
    snapshot = BalanceSnapshot(
        account_id=account.id,
        value=amount,
        currency=account.currency,
        taken_at=utcnow(),
        source=SnapshotSource.manual,
    )
    session.add(snapshot)
    await session.commit()
    return f"💰 Снимок: {_format_amount(amount, account.currency)} → {account.name}"


async def _perform_setnext(session, server: Server, charge_at: datetime) -> str:
    server.next_charge_at = charge_at
    await session.commit()
    return f"📅 Дата списания для «{server.name}»: {charge_at.strftime('%d.%m.%Y')}"


def _parse_account_and_amount(
    args: list[str], allow_omit_single: bool, active_account_count: int
) -> tuple[int | None, Decimal | None, bool]:
    """Return (account_id, amount, needs_default_account)."""
    if len(args) == 1:
        if not allow_omit_single:
            return None, None, False
        if active_account_count != 1:
            return None, None, False
        return None, _parse_amount(args[0]), True
    if len(args) >= 2:
        account_id = _parse_int(args[0])
        amount = _parse_amount(args[1])
        if account_id is None or amount is None:
            return None, None, False
        return account_id, amount, False
    return None, None, False


@dp.message(Command("topup"))
async def cmd_topup(message: Message, state: FSMContext) -> None:
    if not await _guard_message(message):
        return
    from app.db import async_session_maker

    try:
        args = _split_args(message)
        async with async_session_maker() as session:
            active_ids = await _active_account_ids(session)
            account_id, amount, needs_default = _parse_account_and_amount(
                args, True, len(active_ids)
            )
            if amount is None or (account_id is None and not needs_default):
                await message.answer(
                    "Формат: /topup <id аккаунта> <сумма> "
                    "(при одном аккаунте можно /topup <сумма>)"
                )
                return
            if needs_default:
                account_id = active_ids[0]
            account = await session.get(Account, account_id)
            if account is None:
                await message.answer(f"Аккаунт {account_id} не найден")
                return
            reply = await _perform_topup(session, account, amount)
        await state.clear()
        await message.answer(reply)
    except Exception as exc:
        logger.warning("Command topup failed: %s", type(exc).__name__)
        await message.answer(f"Ошибка: {_safe_error(exc)}")


@dp.message(Command("snapshot"))
async def cmd_snapshot(message: Message, state: FSMContext) -> None:
    if not await _guard_message(message):
        return
    from app.db import async_session_maker

    try:
        args = _split_args(message)
        async with async_session_maker() as session:
            active_ids = await _active_account_ids(session)
            account_id, amount, needs_default = _parse_account_and_amount(
                args, True, len(active_ids)
            )
            if amount is None or (account_id is None and not needs_default):
                await message.answer(
                    "Формат: /snapshot <id аккаунта> <сумма> "
                    "(при одном аккаунте можно /snapshot <сумма>)"
                )
                return
            if needs_default:
                account_id = active_ids[0]
            account = await session.get(Account, account_id)
            if account is None:
                await message.answer(f"Аккаунт {account_id} не найден")
                return
            reply = await _perform_snapshot(session, account, amount)
        await state.clear()
        await message.answer(reply)
    except Exception as exc:
        logger.warning("Command snapshot failed: %s", type(exc).__name__)
        await message.answer(f"Ошибка: {_safe_error(exc)}")


@dp.message(Command("charge"))
async def cmd_charge(message: Message, state: FSMContext) -> None:
    if not await _guard_message(message):
        return
    from app.db import async_session_maker

    try:
        args = _split_args(message)
        if len(args) not in (2, 3):
            await message.answer("Формат: /charge <id аккаунта> <сумма> [id сервера]")
            return
        account_id = _parse_int(args[0])
        amount = _parse_amount(args[1])
        server_id: int | None = None
        if len(args) == 3:
            server_id = _parse_int(args[2])
            if server_id is None:
                await message.answer("Не понял id сервера")
                return
        if account_id is None or amount is None:
            await message.answer("Формат: /charge <id аккаунта> <сумма> [id сервера]")
            return

        async with async_session_maker() as session:
            account = await session.get(Account, account_id)
            if account is None:
                await message.answer(f"Аккаунт {account_id} не найден")
                return
            server: Server | None = None
            if server_id is not None:
                server = await session.get(Server, server_id)
                if server is None:
                    await message.answer(f"Сервер {server_id} не найден")
                    return
            reply = await _perform_charge(session, account, amount, server)
        await state.clear()
        await message.answer(reply)
    except Exception as exc:
        logger.warning("Command charge failed: %s", type(exc).__name__)
        await message.answer(f"Ошибка: {_safe_error(exc)}")


@dp.message(Command("setnext"))
async def cmd_setnext(message: Message, state: FSMContext) -> None:
    if not await _guard_message(message):
        return
    from app.db import async_session_maker

    try:
        args = _split_args(message)
        if len(args) != 2:
            await message.answer("Формат: /setnext <id сервера> <ДД.ММ.ГГГГ>")
            return
        server_id = _parse_int(args[0])
        if server_id is None:
            await message.answer("Не понял id сервера")
            return
        charge_at = _parse_date(args[1])
        if charge_at is None:
            await message.answer("Не понял дату. Формат: ДД.ММ.ГГГГ (или ДД.ММ.ГГ)")
            return

        async with async_session_maker() as session:
            server = await session.get(Server, server_id)
            if server is None:
                await message.answer(f"Сервер {server_id} не найден")
                return
            reply = await _perform_setnext(session, server, charge_at)
        await state.clear()
        await message.answer(reply)
    except Exception as exc:
        logger.warning("Command setnext failed: %s", type(exc).__name__)
        await message.answer(f"Ошибка: {_safe_error(exc)}")


async def _callback_sync(query: CallbackQuery, account_id: int) -> None:
    from app.db import async_session_maker

    if query.message is None:
        return
    try:
        async with async_session_maker() as session:
            account = await session.get(Account, account_id)
            if account is None:
                await query.message.answer(f"Аккаунт {account_id} не найден")
                return
            provider_name = (
                await session.scalar(
                    select(Provider.name).where(Provider.id == account.provider_id)
                )
                or ""
            )
            account_name = account.name
            result = await sync_account_service(session, account)
        await query.message.answer(
            _format_sync_result(result, provider_name, account_name)
        )
    except Exception as exc:
        logger.warning("Callback sync failed: %s", type(exc).__name__)
        await query.message.answer(f"Ошибка: {_safe_error(exc)}")


async def _callback_account_flow(
    query: CallbackQuery, state: FSMContext, action: str, account_id: int
) -> None:
    from app.db import async_session_maker

    if query.message is None:
        return
    try:
        async with async_session_maker() as session:
            account = await session.get(Account, account_id)
            if account is None:
                await query.message.answer(f"Аккаунт {account_id} не найден")
                return
        if action == "snap":
            await state.set_state(SnapFlow.amount)
        elif action == "topup":
            await state.set_state(TopupFlow.amount)
        elif action == "charge":
            await state.set_state(ChargeFlow.amount)
        else:
            return
        await state.set_data({"account_id": account_id})
        await query.message.answer(ASK_AMOUNT_TEXT)
    except Exception as exc:
        logger.warning("Callback account flow failed: %s", type(exc).__name__)
        await query.message.answer(f"Ошибка: {_safe_error(exc)}")


async def _callback_server_date(
    query: CallbackQuery, state: FSMContext, server_id: int
) -> None:
    from app.db import async_session_maker

    if query.message is None:
        return
    try:
        async with async_session_maker() as session:
            server = await session.get(Server, server_id)
            if server is None:
                await query.message.answer(f"Сервер {server_id} не найден")
                return
        await state.set_state(DateFlow.date_text)
        await state.set_data({"server_id": server_id})
        await query.message.answer(ASK_DATE_TEXT)
    except Exception as exc:
        logger.warning("Callback server date failed: %s", type(exc).__name__)
        await query.message.answer(f"Ошибка: {_safe_error(exc)}")


async def _callback_server_charge(
    query: CallbackQuery, state: FSMContext, server_id: int
) -> None:
    from app.db import async_session_maker

    if query.message is None:
        return
    try:
        async with async_session_maker() as session:
            server = await session.get(Server, server_id)
            if server is None:
                await query.message.answer(f"Сервер {server_id} не найден")
                return
            account = await session.get(Account, server.account_id)
            if account is None:
                await query.message.answer(f"Аккаунт {server.account_id} не найден")
                return
            account_id = account.id
        await state.set_state(ChargeFlow.amount)
        await state.set_data({"account_id": account_id, "server_id": server_id})
        await query.message.answer(ASK_AMOUNT_TEXT)
    except Exception as exc:
        logger.warning("Callback server charge failed: %s", type(exc).__name__)
        await query.message.answer(f"Ошибка: {_safe_error(exc)}")


@dp.callback_query()
async def handle_callback(query: CallbackQuery, state: FSMContext) -> None:
    if not await _guard_callback(query):
        return
    parts = (query.data or "").split(":")
    if len(parts) != 3:
        await query.answer()
        return
    scope, action, raw_id = parts
    target_id = _parse_int(raw_id)
    if target_id is None:
        await query.answer()
        return

    await query.answer()
    if scope == "acc":
        if action == "sync":
            await _callback_sync(query, target_id)
        elif action in ("snap", "topup", "charge"):
            await _callback_account_flow(query, state, action, target_id)
    elif scope == "srv":
        if action == "date":
            await _callback_server_date(query, state, target_id)
        elif action == "charge":
            await _callback_server_charge(query, state, target_id)


@dp.message(StateFilter(TopupFlow.amount))
async def flow_topup_amount(message: Message, state: FSMContext) -> None:
    if not await _guard_message(message):
        return
    from app.db import async_session_maker

    amount = _parse_amount(message.text or "")
    if amount is None:
        await message.answer(INVALID_INPUT_TEXT)
        return
    data = await state.get_data()
    account_id = data.get("account_id")
    if not isinstance(account_id, int):
        await state.clear()
        await message.answer("Аккаунт не выбран. Начните с /accounts")
        return
    try:
        async with async_session_maker() as session:
            account = await session.get(Account, account_id)
            if account is None:
                await message.answer(f"Аккаунт {account_id} не найден")
                await state.clear()
                return
            reply = await _perform_topup(session, account, amount)
        await state.clear()
        await message.answer(reply)
    except Exception as exc:
        logger.warning("Topup flow failed: %s", type(exc).__name__)
        await state.clear()
        await message.answer(f"Ошибка: {_safe_error(exc)}")


@dp.message(StateFilter(ChargeFlow.amount))
async def flow_charge_amount(message: Message, state: FSMContext) -> None:
    if not await _guard_message(message):
        return
    from app.db import async_session_maker

    amount = _parse_amount(message.text or "")
    if amount is None:
        await message.answer(INVALID_INPUT_TEXT)
        return
    data = await state.get_data()
    account_id = data.get("account_id")
    server_id = data.get("server_id")
    if not isinstance(account_id, int):
        await state.clear()
        await message.answer("Аккаунт не выбран. Начните с /accounts")
        return
    try:
        async with async_session_maker() as session:
            account = await session.get(Account, account_id)
            if account is None:
                await message.answer(f"Аккаунт {account_id} не найден")
                await state.clear()
                return
            server: Server | None = None
            if isinstance(server_id, int):
                server = await session.get(Server, server_id)
                if server is None:
                    await message.answer(f"Сервер {server_id} не найден")
                    await state.clear()
                    return
            reply = await _perform_charge(session, account, amount, server)
        await state.clear()
        await message.answer(reply)
    except Exception as exc:
        logger.warning("Charge flow failed: %s", type(exc).__name__)
        await state.clear()
        await message.answer(f"Ошибка: {_safe_error(exc)}")


@dp.message(StateFilter(SnapFlow.amount))
async def flow_snap_amount(message: Message, state: FSMContext) -> None:
    if not await _guard_message(message):
        return
    from app.db import async_session_maker

    amount = _parse_amount(message.text or "")
    if amount is None:
        await message.answer(INVALID_INPUT_TEXT)
        return
    data = await state.get_data()
    account_id = data.get("account_id")
    if not isinstance(account_id, int):
        await state.clear()
        await message.answer("Аккаунт не выбран. Начните с /accounts")
        return
    try:
        async with async_session_maker() as session:
            account = await session.get(Account, account_id)
            if account is None:
                await message.answer(f"Аккаунт {account_id} не найден")
                await state.clear()
                return
            reply = await _perform_snapshot(session, account, amount)
        await state.clear()
        await message.answer(reply)
    except Exception as exc:
        logger.warning("Snapshot flow failed: %s", type(exc).__name__)
        await state.clear()
        await message.answer(f"Ошибка: {_safe_error(exc)}")


@dp.message(StateFilter(DateFlow.date_text))
async def flow_date_text(message: Message, state: FSMContext) -> None:
    if not await _guard_message(message):
        return
    from app.db import async_session_maker

    charge_at = _parse_date(message.text or "")
    if charge_at is None:
        await message.answer(INVALID_INPUT_TEXT)
        return
    data = await state.get_data()
    server_id = data.get("server_id")
    if not isinstance(server_id, int):
        await state.clear()
        await message.answer("Сервер не выбран. Начните с /servers")
        return
    try:
        async with async_session_maker() as session:
            server = await session.get(Server, server_id)
            if server is None:
                await message.answer(f"Сервер {server_id} не найден")
                await state.clear()
                return
            reply = await _perform_setnext(session, server, charge_at)
        await state.clear()
        await message.answer(reply)
    except Exception as exc:
        logger.warning("Date flow failed: %s", type(exc).__name__)
        await state.clear()
        await message.answer(f"Ошибка: {_safe_error(exc)}")


async def main() -> None:
    token = settings.TELEGRAM_BOT_TOKEN
    if not token:
        logger.info("TELEGRAM_BOT_TOKEN not set, bot disabled")
        await asyncio.Event().wait()
        return

    bot = Bot(token=token)
    try:
        await bot.set_my_commands(BOT_COMMANDS)
        await dp.start_polling(bot)
    finally:
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
