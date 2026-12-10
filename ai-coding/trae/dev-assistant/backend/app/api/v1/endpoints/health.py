from typing import Annotated

from fastapi import APIRouter, Depends

from app.core.config import Settings, get_settings
from app.schemas.common import ApiResponse
from app.schemas.health import HealthData

router = APIRouter()


@router.get("/health", response_model=ApiResponse[HealthData])
def health(
    settings: Annotated[Settings, Depends(get_settings)],
) -> ApiResponse[HealthData]:
    return ApiResponse(
        data=HealthData(service=settings.name, version=settings.version)
    )
