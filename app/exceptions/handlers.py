# app/exceptions/handlers.py
from fastapi import Request
from fastapi.responses import JSONResponse
from app.exceptions.base import ApiException


async def api_exception_handler(request: Request, exc: ApiException) -> JSONResponse:
    """
    Catches all child exceptions under the ApiException class.
    Outputs status and message in camelCase to client components.
    """
    return JSONResponse(
        status_code=exc.status_code,
        content={"status": exc.status_code, "message": exc.message, "data": None},
    )
