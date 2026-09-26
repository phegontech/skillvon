# app/api/location.py
from fastapi import APIRouter, Request, status
from app.schemas.base import ApiResponse
from app.services import location_service

router = APIRouter(prefix="/location", tags=["Location"])


@router.get("/country", status_code=status.HTTP_200_OK)
async def get_client_country(request: Request) -> ApiResponse[str]:
    """Retrieves the client's country name based on IP address."""
    client_ip = location_service.get_client_ip(request)
    country = location_service.get_country_by_ip(client_ip)

    return ApiResponse[str](
        status=status.HTTP_200_OK,
        message="Country Retrieved Successfully",
        data=country,
    )


@router.get("/currency", status_code=status.HTTP_200_OK)
async def get_client_currency(request: Request) -> ApiResponse[str]:
    """Retrieves the client's currency code based on IP address."""
    client_ip = location_service.get_client_ip(request)
    country = location_service.get_country_by_ip(client_ip)
    currency = location_service.get_currency_by_country(country)

    return ApiResponse[str](
        status=status.HTTP_200_OK,
        message="Currency Retrieved Successfully",
        data=currency,
    )
