from datetime import timedelta
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import require_user
from app.db import get_session
from app.models import (
    Account,
    Server,
    ServerCycle,
    Transaction,
    TransactionKind,
    utcnow,
)
from app.schemas import ServerCreate, ServerOut, ServerUpdate

router = APIRouter(
    prefix="/servers", tags=["servers"], dependencies=[Depends(require_user)]
)


def _to_server_out(server: Server, spend_30d: Decimal | None = None) -> ServerOut:
    return ServerOut(
        id=server.id,
        account_id=server.account_id,
        name=server.name,
        plan=server.plan,
        ip=server.ip,
        price=float(server.price) if server.price is not None else None,
        currency=server.currency,
        cycle=server.cycle.value,
        discount_pct=float(server.discount_pct)
        if server.discount_pct is not None
        else None,
        note=server.note,
        next_charge_at=server.next_charge_at,
        archived=server.archived,
        created_at=server.created_at,
        spend_30d=float(spend_30d) if spend_30d is not None else None,
    )


async def _spend_map(
    session: AsyncSession, server_ids: list[int]
) -> dict[int, Decimal]:
    if not server_ids:
        return {}
    since = utcnow() - timedelta(days=30)
    rows = (
        await session.execute(
            select(
                Transaction.server_id,
                func.sum(Transaction.amount),
            )
            .where(
                Transaction.kind == TransactionKind.charge,
                Transaction.happened_at >= since,
                Transaction.server_id.in_(server_ids),
            )
            .group_by(Transaction.server_id)
        )
    ).all()
    return {
        server_id: Decimal(total)
        for server_id, total in rows
        if server_id is not None and total is not None
    }


async def _get_server_or_404(session: AsyncSession, server_id: int) -> Server:
    server = await session.get(Server, server_id)
    if server is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Server not found"
        )
    return server


@router.get("", response_model=list[ServerOut])
async def list_servers(
    account_id: int | None = Query(default=None),
    session: AsyncSession = Depends(get_session),
) -> list[ServerOut]:
    stmt = select(Server).order_by(Server.id)
    if account_id is not None:
        stmt = stmt.where(Server.account_id == account_id)
    servers = (await session.execute(stmt)).scalars().all()
    spend_by_server = await _spend_map(session, [server.id for server in servers])
    return [
        _to_server_out(server, spend_by_server.get(server.id)) for server in servers
    ]


@router.post("", response_model=ServerOut, status_code=status.HTTP_201_CREATED)
async def create_server(
    payload: ServerCreate, session: AsyncSession = Depends(get_session)
) -> ServerOut:
    account = await session.get(Account, payload.account_id)
    if account is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Account not found"
        )

    server = Server(
        account_id=payload.account_id,
        name=payload.name,
        plan=payload.plan,
        ip=payload.ip,
        price=payload.price,
        currency=payload.currency,
        cycle=ServerCycle(payload.cycle),
        discount_pct=payload.discount_pct,
        note=payload.note,
        next_charge_at=payload.next_charge_at,
    )
    session.add(server)
    await session.flush()
    spend_by_server = await _spend_map(session, [server.id])
    dto = _to_server_out(server, spend_by_server.get(server.id))
    await session.commit()
    return dto


@router.patch("/{server_id}", response_model=ServerOut)
async def update_server(
    server_id: int,
    payload: ServerUpdate,
    session: AsyncSession = Depends(get_session),
) -> ServerOut:
    server = await _get_server_or_404(session, server_id)
    fields = payload.model_fields_set
    if "name" in fields:
        server.name = payload.name
    if "plan" in fields:
        server.plan = payload.plan
    if "ip" in fields:
        server.ip = payload.ip
    if "price" in fields:
        server.price = payload.price
    if "currency" in fields:
        server.currency = payload.currency
    if "cycle" in fields:
        server.cycle = ServerCycle(payload.cycle)
    if "discount_pct" in fields:
        server.discount_pct = payload.discount_pct
    if "note" in fields:
        server.note = payload.note
    if "next_charge_at" in fields:
        server.next_charge_at = payload.next_charge_at
    if "archived" in fields:
        server.archived = payload.archived
    await session.flush()
    spend_by_server = await _spend_map(session, [server.id])
    dto = _to_server_out(server, spend_by_server.get(server.id))
    await session.commit()
    return dto


@router.delete("/{server_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_server(
    server_id: int, session: AsyncSession = Depends(get_session)
) -> Response:
    server = await _get_server_or_404(session, server_id)
    transactions = await session.scalar(
        select(func.count())
        .select_from(Transaction)
        .where(Transaction.server_id == server_id)
    )
    if transactions:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="has dependent transactions",
        )
    await session.delete(server)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
