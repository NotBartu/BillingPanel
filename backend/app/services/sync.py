import logging
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models import (
    Account,
    BalanceSnapshot,
    Provider,
    Server,
    ServerCycle,
    SnapshotSource,
    Transaction,
    TransactionKind,
    TransactionSource,
    utcnow,
)
from app.providers.base import ProviderError, to_utc_aware
from app.providers.registry import get_adapter
from app.services.alerts import notify

logger = logging.getLogger(__name__)

EXISTING_IDS_CHUNK_SIZE = 500


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


async def _send_sync_failure_alert(
    session: AsyncSession,
    account: Account,
    provider_name: str,
    streak: int,
    error: str,
    now: datetime,
) -> None:
    if streak < settings.SYNC_FAIL_ALERT_THRESHOLD:
        return
    if account.sync_alert_sent_at is not None:
        elapsed = now - _utc(account.sync_alert_sent_at)
        if elapsed < timedelta(hours=settings.SYNC_FAIL_ALERT_COOLDOWN_HOURS):
            return
    text = (
        f"🔴 Синк не работает: {provider_name} · {account.name}\n"
        f"{error}\n(сбоев подряд: {streak})"
    )
    try:
        if await notify(session, text):
            account.sync_alert_sent_at = now
    except Exception as exc:
        logger.warning(
            "Failed to send sync failure alert for account %d: %s",
            account.id,
            type(exc).__name__,
        )


async def _send_sync_recovery_notice(
    session: AsyncSession, account: Account, provider_name: str
) -> None:
    text = f"✅ Синк {provider_name} · {account.name} восстановлен"
    try:
        await notify(session, text)
    except Exception as exc:
        logger.warning(
            "Failed to send sync recovery notice for account %d: %s",
            account.id,
            type(exc).__name__,
        )


def _format_topup_notification(
    provider_name: str, account: Account, topups: list[Transaction]
) -> str:
    total = sum((Decimal(tx.amount) for tx in topups), Decimal("0"))
    lines = [
        f"➕ {provider_name} · {account.name}: зачислено {total:.2f} {account.currency}"
    ]
    for tx in topups[:5]:
        note = tx.note or "пополнение"
        lines.append(f"  +{Decimal(tx.amount):.2f} {tx.currency} ({note})")
    if len(topups) > 5:
        lines.append(f"… ещё {len(topups) - 5}")
    return "\n".join(lines)


@dataclass
class SyncResult:
    account_id: int
    balance: float | None = None
    snapshots_added: int = 0
    transactions_added: int = 0
    error: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)


def _safe_error(exc: Exception) -> str:
    if isinstance(exc, ProviderError):
        return str(exc)
    if isinstance(exc, httpx.HTTPError):
        return f"Network error ({type(exc).__name__})"
    message = str(exc) or type(exc).__name__
    for secret in (
        settings.SELECTEL_API_TOKEN,
        settings.SELECTEL_SERVICE_PASSWORD,
        settings.CLOUD_RU_SECRET_ID,
        settings.FIRST_VDS_PASSWORD,
    ):
        if secret:
            message = message.replace(secret, "***")
    return message


async def _existing_external_ids(
    session: AsyncSession, account_id: int, external_ids: list[str]
) -> set[str]:
    existing: set[str] = set()
    for start in range(0, len(external_ids), EXISTING_IDS_CHUNK_SIZE):
        chunk = external_ids[start : start + EXISTING_IDS_CHUNK_SIZE]
        if not chunk:
            continue
        rows = (
            (
                await session.execute(
                    select(Transaction.external_id).where(
                        Transaction.account_id == account_id,
                        Transaction.external_id.in_(chunk),
                    )
                )
            )
            .scalars()
            .all()
        )
        existing.update(row for row in rows if row is not None)
    return existing


async def sync_account(session: AsyncSession, account: Account) -> SyncResult:
    result = SyncResult(account_id=account.id)
    was_failing = account.sync_fail_streak
    provider_row = (
        await session.execute(
            select(Provider.slug, Provider.name).where(
                Provider.id == account.provider_id
            )
        )
    ).first()
    if provider_row is None:
        result.error = "Provider not found"
        return result
    provider_slug, provider_name = provider_row

    try:
        adapter = get_adapter(provider_slug)
    except ProviderError as exc:
        now = utcnow()
        result.error = str(exc)
        account.last_sync_at = now
        account.last_sync_error = result.error
        streak = was_failing + 1
        account.sync_fail_streak = streak
        await _send_sync_failure_alert(
            session, account, provider_name, streak, result.error, now
        )
        await session.commit()
        return result

    if adapter is None:
        result.error = "Provider does not support API sync"
        return result

    now = utcnow()
    errors: list[str] = []
    new_topups: list[Transaction] = []

    try:
        balance = await adapter.fetch_balance()
        snapshot = BalanceSnapshot(
            account_id=account.id,
            value=balance.value,
            currency=balance.currency,
            taken_at=now,
            source=SnapshotSource.api,
        )
        session.add(snapshot)
        result.snapshots_added = 1
        result.balance = float(balance.value)
    except Exception as exc:
        errors.append(_safe_error(exc))

    server_cache: dict[str, Server | None] = {}

    # Services are fetched before transactions so new transactions can be linked
    # to the servers imported in the same sync run.
    try:
        services = await adapter.fetch_services()
        for record in services:
            if not record.external_id:
                continue
            if record.external_id in server_cache:
                server = server_cache[record.external_id]
            else:
                server = await session.scalar(
                    select(Server).where(
                        Server.account_id == account.id,
                        Server.external_id == record.external_id,
                    )
                )
                server_cache[record.external_id] = server
            if server is not None:
                if server.name != record.name:
                    server.name = record.name
                if server.plan != record.plan:
                    server.plan = record.plan
                if server.ip != record.ip:
                    server.ip = record.ip
                if server.note != record.note:
                    server.note = record.note
            else:
                server = Server(
                    account_id=account.id,
                    external_id=record.external_id,
                    name=record.name,
                    plan=record.plan,
                    ip=record.ip,
                    note=record.note,
                    cycle=ServerCycle.balance,
                    currency=account.currency,
                    price=None,
                )
                session.add(server)
                server_cache[record.external_id] = server
        if services:
            await session.flush()
    except Exception as exc:
        errors.append(_safe_error(exc))

    try:
        since = now - timedelta(days=settings.SYNC_LOOKBACK_DAYS)
        records = await adapter.fetch_transactions(since)
        candidate_ids = [record.external_id for record in records if record.external_id]
        existing = await _existing_external_ids(session, account.id, candidate_ids)
        seen = set(existing)
        new_transactions: list[Transaction] = []
        for record in records:
            if not record.external_id or record.external_id in seen:
                continue
            seen.add(record.external_id)
            server_id: int | None = None
            if record.server_external_id:
                if record.server_external_id in server_cache:
                    server = server_cache[record.server_external_id]
                else:
                    server = await session.scalar(
                        select(Server).where(
                            Server.account_id == account.id,
                            Server.external_id == record.server_external_id,
                        )
                    )
                    server_cache[record.server_external_id] = server
                if server is not None and server.id is not None:
                    server_id = server.id
            new_transactions.append(
                Transaction(
                    account_id=account.id,
                    server_id=server_id,
                    kind=TransactionKind(record.kind),
                    amount=record.amount,
                    currency=record.currency,
                    happened_at=to_utc_aware(record.happened_at),
                    source=TransactionSource.api,
                    external_id=record.external_id,
                    note=record.note,
                )
            )
        if new_transactions:
            session.add_all(new_transactions)
            result.transactions_added = len(new_transactions)
            new_topups = [
                tx for tx in new_transactions if tx.kind == TransactionKind.topup
            ]
    except Exception as exc:
        errors.append(_safe_error(exc))

    unique_errors = list(dict.fromkeys(errors))
    result.error = "; ".join(unique_errors) if unique_errors else None
    account.last_sync_at = now
    account.last_sync_error = result.error
    if result.error is None:
        streak = 0
    else:
        streak = was_failing + 1
    account.sync_fail_streak = streak
    if result.error is not None:
        await _send_sync_failure_alert(
            session, account, provider_name, streak, result.error, now
        )
    elif was_failing >= settings.SYNC_FAIL_ALERT_THRESHOLD:
        await _send_sync_recovery_notice(session, account, provider_name)
    committed = False
    try:
        await session.commit()
        committed = True
    except Exception as exc:
        await session.rollback()
        result.balance = None
        result.snapshots_added = 0
        result.transactions_added = 0
        result.error = f"Database error: {_safe_error(exc)}"
        new_topups = []
    if committed and settings.NOTIFY_TOPUPS and new_topups:
        try:
            await notify(
                session,
                _format_topup_notification(provider_name, account, new_topups),
            )
        except Exception as exc:
            logger.warning(
                "Failed to send top-up notification for account %d: %s",
                account.id,
                type(exc).__name__,
            )
    return result


async def sync_all(session: AsyncSession) -> list[SyncResult]:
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
    results: list[SyncResult] = []
    for account_id in account_ids:
        account = await session.get(Account, account_id)
        if account is None:
            continue
        try:
            result = await sync_account(session, account)
        except Exception as exc:
            await session.rollback()
            result = SyncResult(account_id=account_id, error=_safe_error(exc))
        results.append(result)
    return results


async def run_sync_all_job() -> None:
    from app.db import async_session_maker

    async with async_session_maker() as session:
        results = await sync_all(session)
    errors = sum(1 for result in results if result.error)
    logger.info("Provider sync finished: accounts=%d errors=%d", len(results), errors)
