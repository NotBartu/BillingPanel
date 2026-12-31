from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Account,
    BalanceSnapshot,
    Transaction,
    TransactionKind,
    utcnow,
)
from app.services.currency import convert_to_rub


@dataclass
class AccountForecast:
    account_id: int
    avg_daily_charge: float | None
    days_left: float | None
    depletion_date: datetime | None
    recommended_topup_30d: float | None
    currency: str
    balance: float | None


def _ensure_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


async def compute_forecast(
    session: AsyncSession, account_id: int, window_days: int = 14
) -> AccountForecast:
    account = await session.get(Account, account_id)
    account_currency = account.currency if account is not None else "RUB"

    snapshot = await session.scalar(
        select(BalanceSnapshot)
        .where(BalanceSnapshot.account_id == account_id)
        .order_by(BalanceSnapshot.taken_at.desc(), BalanceSnapshot.id.desc())
        .limit(1)
    )
    if snapshot is None:
        return AccountForecast(
            account_id=account_id,
            avg_daily_charge=None,
            days_left=None,
            depletion_date=None,
            recommended_topup_30d=None,
            currency=account_currency,
            balance=None,
        )

    balance = Decimal(snapshot.value)
    currency = snapshot.currency
    now = utcnow()
    window_start = now - timedelta(days=window_days)

    charge_sum, earliest_charge = (
        await session.execute(
            select(
                func.coalesce(func.sum(Transaction.amount), Decimal("0")),
                func.min(Transaction.happened_at),
            ).where(
                Transaction.account_id == account_id,
                Transaction.kind == TransactionKind.charge,
                Transaction.happened_at >= window_start,
            )
        )
    ).one()
    charge_sum = Decimal(charge_sum) if charge_sum is not None else Decimal("0")

    if earliest_charge is None:
        return AccountForecast(
            account_id=account_id,
            avg_daily_charge=0.0,
            days_left=None,
            depletion_date=None,
            recommended_topup_30d=None,
            currency=currency,
            balance=float(balance),
        )

    earliest_utc = _ensure_utc(earliest_charge)
    span_days = max(1, (now - earliest_utc).days + 1)
    span_days = min(span_days, max(1, window_days))
    # avg_ccy is in the account/snapshot currency; avg_rub is always rubles.
    avg_ccy = (charge_sum / Decimal(span_days)).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    if currency != "RUB":
        charge_sum_rub = await convert_to_rub(session, charge_sum, currency)
    else:
        charge_sum_rub = charge_sum
    avg_rub = (charge_sum_rub / Decimal(span_days)).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )

    days_left: Decimal | None = None
    depletion_date: datetime | None = None
    if avg_ccy > 0:
        if balance < 0:
            days_left = Decimal("0")
        else:
            days_left = (balance / avg_ccy).quantize(
                Decimal("0.1"), rounding=ROUND_HALF_UP
            )
        depletion_date = now + timedelta(days=float(days_left))

    recommended: Decimal | None = None
    if avg_ccy > 0:
        # Keep the recommended top-up in the account currency.
        raw_topup = avg_ccy * Decimal("30") - balance
        recommended = max(
            Decimal("0"),
            raw_topup.quantize(Decimal("0.01"), rounding=ROUND_CEILING),
        )

    return AccountForecast(
        account_id=account_id,
        avg_daily_charge=float(avg_rub),
        days_left=float(days_left) if days_left is not None else None,
        depletion_date=depletion_date,
        recommended_topup_30d=float(recommended) if recommended is not None else None,
        currency=currency,
        balance=float(balance),
    )
