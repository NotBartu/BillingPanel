from datetime import datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import require_user
from app.db import get_session
from app.models import (
    Account,
    Provider,
    Server,
    Transaction,
    TransactionKind,
    TransactionSource,
    utcnow,
)
from app.schemas import (
    TransactionCreate,
    TransactionOut,
    TransactionUpdate,
    ensure_utc,
)

router = APIRouter(
    prefix="/transactions", tags=["transactions"], dependencies=[Depends(require_user)]
)

CHARGE_CYCLE_DAYS = {
    "monthly": 30,
    "quarterly": 91,
    "semiannual": 182,
    "annual": 365,
}


def _transaction_select():
    return (
        select(Transaction, Account.name, Provider.slug, Server.name)
        .join(Account, Transaction.account_id == Account.id)
        .join(Provider, Account.provider_id == Provider.id)
        .outerjoin(Server, Transaction.server_id == Server.id)
    )


def _to_transaction_out(
    tx: Transaction,
    account_name: str,
    provider_slug: str,
    server_name: str | None,
) -> TransactionOut:
    return TransactionOut(
        id=tx.id,
        account_id=tx.account_id,
        account_name=account_name,
        provider_slug=provider_slug,
        server_id=tx.server_id,
        server_name=server_name,
        kind=tx.kind.value,
        amount=float(tx.amount),
        currency=tx.currency,
        happened_at=tx.happened_at,
        source=tx.source.value,
        external_id=tx.external_id,
        note=tx.note,
    )


async def list_transaction_dtos(
    session: AsyncSession,
    *,
    account_id: int | None = None,
    server_id: int | None = None,
    kind: str | None = None,
    source: str | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    limit: int = 200,
) -> list[TransactionOut]:
    stmt = _transaction_select()
    if account_id is not None:
        stmt = stmt.where(Transaction.account_id == account_id)
    if server_id is not None:
        stmt = stmt.where(Transaction.server_id == server_id)
    if kind is not None:
        stmt = stmt.where(Transaction.kind == TransactionKind(kind))
    if source is not None:
        stmt = stmt.where(Transaction.source == TransactionSource(source))
    if date_from is not None:
        stmt = stmt.where(Transaction.happened_at >= ensure_utc(date_from))
    if date_to is not None:
        stmt = stmt.where(Transaction.happened_at <= ensure_utc(date_to))
    stmt = stmt.order_by(Transaction.happened_at.desc(), Transaction.id.desc()).limit(
        limit
    )
    rows = (await session.execute(stmt)).all()
    return [
        _to_transaction_out(tx, account_name, provider_slug, server_name)
        for tx, account_name, provider_slug, server_name in rows
    ]


async def _fetch_transaction_dto(
    session: AsyncSession, transaction_id: int
) -> TransactionOut:
    stmt = _transaction_select().where(Transaction.id == transaction_id)
    row = (await session.execute(stmt)).first()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Transaction not found"
        )
    tx, account_name, provider_slug, server_name = row
    return _to_transaction_out(tx, account_name, provider_slug, server_name)


async def _get_transaction_or_404(
    session: AsyncSession, transaction_id: int
) -> Transaction:
    tx = await session.get(Transaction, transaction_id)
    if tx is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Transaction not found"
        )
    return tx


@router.get("", response_model=list[TransactionOut])
async def list_transactions(
    account_id: int | None = Query(default=None),
    server_id: int | None = Query(default=None),
    kind: Literal["topup", "charge"] | None = Query(default=None),
    source: Literal["manual", "api", "email"] | None = Query(default=None),
    from_: datetime | None = Query(default=None, alias="from"),
    to_: datetime | None = Query(default=None, alias="to"),
    limit: int = Query(200, ge=1, le=1000),
    session: AsyncSession = Depends(get_session),
) -> list[TransactionOut]:
    return await list_transaction_dtos(
        session,
        account_id=account_id,
        server_id=server_id,
        kind=kind,
        source=source,
        date_from=from_,
        date_to=to_,
        limit=limit,
    )


@router.post("", response_model=TransactionOut, status_code=status.HTTP_201_CREATED)
async def create_transaction(
    payload: TransactionCreate, session: AsyncSession = Depends(get_session)
) -> TransactionOut:
    account = await session.get(Account, payload.account_id)
    if account is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Account not found"
        )
    if payload.server_id is not None:
        server = await session.get(Server, payload.server_id)
        if server is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Server not found"
            )

    tx = Transaction(
        account_id=payload.account_id,
        server_id=payload.server_id,
        kind=TransactionKind(payload.kind),
        amount=payload.amount,
        currency=payload.currency,
        happened_at=payload.happened_at or utcnow(),
        source=TransactionSource(payload.source),
        external_id=payload.external_id,
        note=payload.note,
    )
    session.add(tx)
    if tx.kind == TransactionKind.charge and tx.server_id is not None:
        linked_server = await session.get(Server, tx.server_id)
        if linked_server is not None:
            cycle_days = CHARGE_CYCLE_DAYS.get(linked_server.cycle.value)
            if cycle_days is not None and linked_server.next_charge_at is not None:
                next_charge = ensure_utc(linked_server.next_charge_at)
                happened_at = ensure_utc(tx.happened_at)
                while next_charge <= happened_at:
                    next_charge += timedelta(days=cycle_days)
                linked_server.next_charge_at = next_charge
    try:
        await session.flush()
    except IntegrityError:
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="duplicate external_id"
        )
    dto = await _fetch_transaction_dto(session, tx.id)
    await session.commit()
    return dto


@router.patch("/{transaction_id}", response_model=TransactionOut)
async def update_transaction(
    transaction_id: int,
    payload: TransactionUpdate,
    session: AsyncSession = Depends(get_session),
) -> TransactionOut:
    tx = await _get_transaction_or_404(session, transaction_id)
    fields = payload.model_fields_set
    if "server_id" in fields:
        if payload.server_id is not None:
            server = await session.get(Server, payload.server_id)
            if server is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND, detail="Server not found"
                )
        tx.server_id = payload.server_id
    if "kind" in fields:
        tx.kind = TransactionKind(payload.kind)
    if "amount" in fields:
        tx.amount = payload.amount
    if "currency" in fields:
        tx.currency = payload.currency
    if "happened_at" in fields:
        tx.happened_at = payload.happened_at
    if "note" in fields:
        tx.note = payload.note
    await session.flush()
    dto = await _fetch_transaction_dto(session, tx.id)
    await session.commit()
    return dto


@router.delete("/{transaction_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_transaction(
    transaction_id: int, session: AsyncSession = Depends(get_session)
) -> Response:
    tx = await _get_transaction_or_404(session, transaction_id)
    await session.delete(tx)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
