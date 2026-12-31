import logging
from datetime import date
from decimal import Decimal

import httpx
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import CurrencyRate

logger = logging.getLogger(__name__)

RATES_URL = "https://www.cbr-xml-daily.ru/daily_json.js"


async def fetch_cbr_rates_job() -> None:
    from app.db import async_session_maker

    try:
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.get(RATES_URL)
            response.raise_for_status()
            payload = response.json()

        rate_date = date.fromisoformat(str(payload["Date"])[:10])
        valute = payload.get("Valute") or {}
        rows: list[dict] = [
            {"code": "RUB", "rate_to_rub": Decimal("1"), "date": rate_date}
        ]
        for code, item in valute.items():
            if not isinstance(item, dict) or item.get("Value") is None:
                continue
            rows.append(
                {
                    "code": str(code)[:8],
                    "rate_to_rub": Decimal(str(item["Value"])),
                    "date": rate_date,
                }
            )

        async with async_session_maker() as session:
            stmt = (
                pg_insert(CurrencyRate)
                .values(rows)
                .on_conflict_do_nothing(constraint="uq_currency_rates_date_code")
            )
            await session.execute(stmt)
            await session.commit()
        logger.info("Currency rates updated: date=%s codes=%d", rate_date, len(rows))
    except Exception as exc:
        logger.warning("Failed to fetch currency rates: %s", type(exc).__name__)


async def get_rate(session: AsyncSession, code: str) -> Decimal | None:
    rate = await session.scalar(
        select(CurrencyRate.rate_to_rub)
        .where(CurrencyRate.code == code)
        .order_by(CurrencyRate.date.desc())
        .limit(1)
    )
    return Decimal(rate) if rate is not None else None


async def convert_to_rub(session: AsyncSession, amount: Decimal, code: str) -> Decimal:
    if code == "RUB":
        return amount
    rate = await get_rate(session, code)
    if rate is None:
        logger.debug("no rate for %s", code)
        return amount
    return amount * rate
