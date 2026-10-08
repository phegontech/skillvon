from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_role
from app.db.database import get_db
from app.models.user import User
from app.enums.enum import UserRole
from app.schemas.base import ApiResponse
from app.schemas.statistics import PlatformStatisticsResponse
from app.services import statistics_service

router = APIRouter(prefix="/statistics", tags=["Statistics"])


@router.get("/all-time", status_code=status.HTTP_200_OK)
async def get_all_time_statistics(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_role(UserRole.ADMIN)),
) -> ApiResponse[PlatformStatisticsResponse]:
    data = await statistics_service.get_all_time_statistics(db)
    return ApiResponse[PlatformStatisticsResponse](
        status=status.HTTP_200_OK,
        message="All-time platform statistics fetched successfully",
        data=data,
    )
