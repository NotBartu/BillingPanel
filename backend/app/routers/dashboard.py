from datetime import datetime, timedelta, timezone
from decimal import Decimal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import require_user
from app.db import get_session
from app.models import Server, Transaction, TransactionKind
from app.routers.accounts import list_account_dtos
from app.routers.transactions import list_transaction_dtos
from app.schemas import DailyOut, DailyPointOut, DashboardOut, ForecastOut
from app.services.currency import convert_to_rub
from app.services.forecast import compute_forecast

router = APIRouter(
    prefix="/dashboard", tags=["dashboard"], dependencies=[Depends(require_user)]
)


@router.get("", response_model=DashboardOut)
async def get_dashboard(session: AsyncSession = Depends(get_session)) -> DashboardOut:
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

    servers_count = await session.scalar(select(func.count()).select_from(Server))
    accounts = await list_account_dtos(session)
    for account in accounts:
        if account.archived:
            continue
        forecast = await compute_forecast(session, account.id)
        account.forecast = ForecastOut(
            account_id=forecast.account_id,
            avg_daily_charge=forecast.avg_daily_charge,
            days_left=forecast.days_left,
            depletion_date=forecast.depletion_date,
            recommended_topup_30d=forecast.recommended_topup_30d,
            currency=forecast.currency,
            balance=forecast.balance,
        )
    recent_transactions = await list_transaction_dtos(session, limit=10)

    return DashboardOut(
        month_label=f"{now.year:04d}-{now.month:02d}",
        month_topups=float(topups_value),
        month_charges=float(charges_value),
        month_net=float(topups_value - charges_value),  # topups_rub - charges_rub
        accounts_count=len(accounts),
        servers_count=servers_count or 0,
        accounts=accounts,
        recent_transactions=recent_transactions,
    )


@router.get("/daily", response_model=DailyOut)
async def get_dashboard_daily(
    days: int = Query(default=30),
    session: AsyncSession = Depends(get_session),
) -> DailyOut:
    days = max(7, min(90, days))
    today = datetime.now(timezone.utc).date()
    start_date = today - timedelta(days=days - 1)
    start_dt = datetime(
        start_date.year, start_date.month, start_date.day, tzinfo=timezone.utc
    )
    end_dt = datetime(today.year, today.month, today.day, tzinfo=timezone.utc) + timedelta(
        days=1
    )

    day_expr = func.date(Transaction.happened_at)
    rows = (
        await session.execute(
            select(
                day_expr,
                Transaction.kind,
                Transaction.currency,
                func.sum(Transaction.amount),
            )
            .where(
                and_(
                    Transaction.happened_at >= start_dt,
                    Transaction.happened_at < end_dt,
                )
            )
            .group_by(day_expr, Transaction.kind, Transaction.currency)
        )
    ).all()

    totals: dict[str, dict[str, Decimal]] = {}
    for day_value, kind, currency, total in rows:
        day_key = str(day_value)[:10]
        converted = await convert_to_rub(session, Decimal(total), currency)
        bucket = totals.setdefault(day_key, {"charges": Decimal("0"), "topups": Decimal("0")})
        if kind == TransactionKind.topup:
            bucket["topups"] += converted
        elif kind == TransactionKind.charge:
            bucket["charges"] += converted

    points: list[DailyPointOut] = []
    for offset in range(days):
        current = start_date + timedelta(days=offset)
        key = current.isoformat()
        bucket = totals.get(key, {"charges": Decimal("0"), "topups": Decimal("0")})
        points.append(
            DailyPointOut(
                date=key,
                charges=float(bucket["charges"]),
                topups=float(bucket["topups"]),
            )
        )
    return DailyOut(days=points)
