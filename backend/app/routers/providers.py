from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import require_user
from app.db import get_session
from app.models import Provider
from app.schemas import ProviderOut

router = APIRouter(
    prefix="/providers", tags=["providers"], dependencies=[Depends(require_user)]
)


@router.get("", response_model=list[ProviderOut])
async def list_providers(
    session: AsyncSession = Depends(get_session),
) -> list[Provider]:
    result = await session.execute(select(Provider).order_by(Provider.id))
    return list(result.scalars().all())
