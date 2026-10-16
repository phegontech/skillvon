# app/api/contact.py
from fastapi import APIRouter, BackgroundTasks, status
from app.schemas.base import ApiResponse
from app.schemas.contact import ContactRequest
from app.services import contact_service

router = APIRouter(prefix="/contact", tags=["Contact"])

@router.post("", status_code=status.HTTP_200_OK)
async def contact_support(
    payload: ContactRequest,
    background_tasks: BackgroundTasks,
) -> ApiResponse[None]:
    """Public endpoint to submit a support message."""
    await contact_service.submit_contact_message(payload, background_tasks)
    
    return ApiResponse(
        status=status.HTTP_200_OK,
        message="Your message has been sent successfully. We will get back to you soon.",
        data=None,
    )