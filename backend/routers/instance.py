"""Instance-level configuration endpoint (read-only over the network).

This endpoint only READS the instance company (any authenticated user, for the app
header). The company is SET either by the host CLI (`manage create-root` /
`set-company`) or by root from the Settings surface (`PUT /settings/company`) —
both write the same singleton config row through the same validating service.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from database import get_db
from dependencies import get_current_user
from models.user import User
from schemas.instance_config import InstanceConfigRead
from services import instance_config

router = APIRouter(prefix="/instance", tags=["instance"])


@router.get("", response_model=InstanceConfigRead)
async def read_instance(
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> InstanceConfigRead:
    return InstanceConfigRead(company=await instance_config.get_company(db))
