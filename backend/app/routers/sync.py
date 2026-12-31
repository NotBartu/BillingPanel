from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import require_user
from app.db import get_session
from app.schemas import SyncAllOut, SyncResultOut
from app.services.sync import sync_all

router = APIRouter(tags=["sync"], dependencies=[Depends(require_user)])


@router.post("/sync", response_model=SyncAllOut)
async def sync_all_accounts(
    session: AsyncSession = Depends(get_session),
) -> SyncAllOut:
    results = await sync_all(session)
    return SyncAllOut(results=[SyncResultOut(**result.to_dict()) for result in results])
