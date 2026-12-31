import logging
from dataclasses import asdict, dataclass
from datetime import timedelta

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models import (
    Account,
    BalanceSnapshot,
    Provider,
    SnapshotSource,
    Transaction,
    TransactionKind,
    TransactionSource,
    utcnow,
)
from app.providers.base import ProviderError, to_utc_aware
from app.providers.registry import get_adapter

logger = logging.getLogger(__name__)

EXISTING_IDS_CHUNK_SIZE = 500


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
    provider_slug = await session.scalar(
        select(Provider.slug).where(Provider.id == account.provider_id)
    )
    if provider_slug is None:
        result.error = "Provider not found"
        return result

    try:
        adapter = get_adapter(provider_slug)
    except ProviderError as exc:
        now = utcnow()
        result.error = str(exc)
        account.last_sync_at = now
        account.last_sync_error = result.error
        await session.commit()
        return result

    if adapter is None:
        result.error = "Provider does not support API sync"
        return result

    now = utcnow()
    errors: list[str] = []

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
            new_transactions.append(
                Transaction(
                    account_id=account.id,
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
    except Exception as exc:
        errors.append(_safe_error(exc))

    unique_errors = list(dict.fromkeys(errors))
    result.error = "; ".join(unique_errors) if unique_errors else None
    account.last_sync_at = now
    account.last_sync_error = result.error
    try:
        await session.commit()
    except Exception as exc:
        await session.rollback()
        result.balance = None
        result.snapshots_added = 0
        result.transactions_added = 0
        result.error = f"Database error: {_safe_error(exc)}"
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
