from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import require_user
from app.db import get_session
from app.models import (
    Account,
    BalanceSnapshot,
    Provider,
    Server,
    SnapshotSource,
    Transaction,
    utcnow,
)
from app.schemas import (
    AccountCreate,
    AccountOut,
    AccountUpdate,
    SnapshotCreate,
    SnapshotOut,
    SyncResultOut,
)
from app.services.sync import sync_account as sync_account_service

router = APIRouter(
    prefix="/accounts", tags=["accounts"], dependencies=[Depends(require_user)]
)


def _latest_snapshot_subquery():
    return (
        select(
            BalanceSnapshot.account_id.label("account_id"),
            BalanceSnapshot.value.label("value"),
            BalanceSnapshot.taken_at.label("taken_at"),
        )
        .distinct(BalanceSnapshot.account_id)
        .order_by(
            BalanceSnapshot.account_id,
            BalanceSnapshot.taken_at.desc(),
            BalanceSnapshot.id.desc(),
        )
        .subquery()
    )


def _to_account_out(
    account: Account,
    provider: Provider,
    last_value,
    last_taken_at,
) -> AccountOut:
    return AccountOut(
        id=account.id,
        provider_id=account.provider_id,
        provider_slug=provider.slug,
        provider_name=provider.name,
        name=account.name,
        note=account.note,
        currency=account.currency,
        archived=account.archived,
        created_at=account.created_at,
        last_balance=float(last_value) if last_value is not None else None,
        last_balance_at=last_taken_at,
        last_sync_at=account.last_sync_at,
        last_sync_error=account.last_sync_error,
        alert_balance_rub=float(account.alert_balance_rub)
        if account.alert_balance_rub is not None
        else None,
        alert_days_left=float(account.alert_days_left)
        if account.alert_days_left is not None
        else None,
    )


def _to_snapshot_out(snapshot: BalanceSnapshot) -> SnapshotOut:
    return SnapshotOut(
        id=snapshot.id,
        account_id=snapshot.account_id,
        value=float(snapshot.value),
        currency=snapshot.currency,
        taken_at=snapshot.taken_at,
        source=snapshot.source.value,
    )


async def list_account_dtos(session: AsyncSession) -> list[AccountOut]:
    latest = _latest_snapshot_subquery()
    stmt = (
        select(Account, Provider, latest.c.value, latest.c.taken_at)
        .join(Provider, Account.provider_id == Provider.id)
        .outerjoin(latest, latest.c.account_id == Account.id)
        .order_by(Account.id)
    )
    rows = (await session.execute(stmt)).all()
    return [
        _to_account_out(account, provider, value, taken_at)
        for account, provider, value, taken_at in rows
    ]


async def _fetch_account_dto(session: AsyncSession, account_id: int) -> AccountOut:
    latest = _latest_snapshot_subquery()
    stmt = (
        select(Account, Provider, latest.c.value, latest.c.taken_at)
        .join(Provider, Account.provider_id == Provider.id)
        .outerjoin(latest, latest.c.account_id == Account.id)
        .where(Account.id == account_id)
    )
    row = (await session.execute(stmt)).first()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Account not found"
        )
    account, provider, value, taken_at = row
    return _to_account_out(account, provider, value, taken_at)


async def _get_account_or_404(session: AsyncSession, account_id: int) -> Account:
    account = await session.get(Account, account_id)
    if account is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Account not found"
        )
    return account


@router.get("", response_model=list[AccountOut])
async def list_accounts(
    session: AsyncSession = Depends(get_session),
) -> list[AccountOut]:
    return await list_account_dtos(session)


@router.post("", response_model=AccountOut, status_code=status.HTTP_201_CREATED)
async def create_account(
    payload: AccountCreate, session: AsyncSession = Depends(get_session)
) -> AccountOut:
    provider = await session.get(Provider, payload.provider_id)
    if provider is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Provider not found"
        )

    account = Account(
        provider_id=payload.provider_id,
        name=payload.name,
        note=payload.note,
        currency=payload.currency,
    )
    session.add(account)
    await session.flush()
    dto = await _fetch_account_dto(session, account.id)
    await session.commit()
    return dto


@router.patch("/{account_id}", response_model=AccountOut)
async def update_account(
    account_id: int,
    payload: AccountUpdate,
    session: AsyncSession = Depends(get_session),
) -> AccountOut:
    account = await _get_account_or_404(session, account_id)
    fields = payload.model_fields_set
    if "name" in fields:
        account.name = payload.name
    if "note" in fields:
        account.note = payload.note
    if "archived" in fields:
        account.archived = payload.archived
    if "alert_balance_rub" in fields:
        account.alert_balance_rub = payload.alert_balance_rub
    if "alert_days_left" in fields:
        account.alert_days_left = payload.alert_days_left
    await session.flush()
    dto = await _fetch_account_dto(session, account.id)
    await session.commit()
    return dto


@router.delete("/{account_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_account(
    account_id: int, session: AsyncSession = Depends(get_session)
) -> Response:
    account = await _get_account_or_404(session, account_id)
    servers = await session.scalar(
        select(func.count()).select_from(Server).where(Server.account_id == account_id)
    )
    transactions = await session.scalar(
        select(func.count())
        .select_from(Transaction)
        .where(Transaction.account_id == account_id)
    )
    snapshots = await session.scalar(
        select(func.count())
        .select_from(BalanceSnapshot)
        .where(BalanceSnapshot.account_id == account_id)
    )
    if servers or transactions or snapshots:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="has dependent servers/transactions/snapshots",
        )
    await session.delete(account)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{account_id}/sync", response_model=SyncResultOut)
async def sync_account(
    account_id: int,
    session: AsyncSession = Depends(get_session),
) -> SyncResultOut:
    account = await _get_account_or_404(session, account_id)
    result = await sync_account_service(session, account)
    return SyncResultOut(**result.to_dict())


@router.get("/{account_id}/snapshots", response_model=list[SnapshotOut])
async def list_snapshots(
    account_id: int,
    limit: int = Query(100, ge=1, le=1000),
    session: AsyncSession = Depends(get_session),
) -> list[SnapshotOut]:
    await _get_account_or_404(session, account_id)
    stmt = (
        select(BalanceSnapshot)
        .where(BalanceSnapshot.account_id == account_id)
        .order_by(BalanceSnapshot.taken_at.desc(), BalanceSnapshot.id.desc())
        .limit(limit)
    )
    snapshots = (await session.execute(stmt)).scalars().all()
    return [_to_snapshot_out(snapshot) for snapshot in snapshots]


@router.post(
    "/{account_id}/snapshots",
    response_model=SnapshotOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_snapshot(
    account_id: int,
    payload: SnapshotCreate,
    session: AsyncSession = Depends(get_session),
) -> SnapshotOut:
    await _get_account_or_404(session, account_id)
    snapshot = BalanceSnapshot(
        account_id=account_id,
        value=payload.value,
        currency=payload.currency,
        taken_at=payload.taken_at or utcnow(),
        source=SnapshotSource(payload.source),
    )
    session.add(snapshot)
    await session.flush()
    dto = _to_snapshot_out(snapshot)
    await session.commit()
    return dto
