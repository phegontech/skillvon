# app/api/certificate.py
from typing import List
from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, require_role
from app.db.database import get_db
from app.models.user import User
from app.enums.enum import UserRole
from app.schemas.base import ApiResponse
from app.schemas.certificate import CertificateDTO, ManualCertificateRequest
from app.services import certificate_service

router = APIRouter(prefix="/certificates", tags=["Certificates"])


@router.get("/my-certificates", status_code=status.HTTP_200_OK)
async def get_my_certificates(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ApiResponse[List[CertificateDTO]]:
    certificates = await certificate_service.get_my_certificates(db, current_user)
    return ApiResponse[List[CertificateDTO]](
        status=status.HTTP_200_OK,
        message=(
            "Certificates retrieved successfully."
            if certificates
            else "No certificates found"
        ),
        data=certificates,
    )


@router.get("/verify", status_code=status.HTTP_200_OK)
async def verify_certificate(
    number: str = Query(..., alias="number"),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[CertificateDTO |  None]:
    certificate = await certificate_service.verify_certificate(db, number)
    return ApiResponse[CertificateDTO |  None](
        status=status.HTTP_200_OK,
        message=(
            "Certificate found."
            if certificate
            else f"Certificate with number '{number}' not found."
        ),
        data=certificate,
    )


# -------------------------------------------------------------------
# TESTING ENDPOINT (Direct generation without course completion)
# -------------------------------------------------------------------
@router.post("/test-generate", status_code=status.HTTP_200_OK)
async def test_generate_certificate(
    email: str = Query(..., description="Target user email"),
    course_id: int = Query(..., description="Target course ID"),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[CertificateDTO]:
    """Test endpoint to bypass course completion checks and generate a certificate directly."""
    certificate = await certificate_service.test_generate_certificate_by_email(
        db, email, course_id
    )
    return ApiResponse[CertificateDTO](
        status=status.HTTP_200_OK,
        message="Test certificate generated and uploaded to R2 successfully",
        data=certificate,
    )


@router.post("/generate-certificate", status_code=status.HTTP_200_OK)
async def generate_and_save_certificate_manual(
    payload: ManualCertificateRequest,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_role(UserRole.ADMIN)),
) -> ApiResponse[CertificateDTO]:
    certificate = await certificate_service.generate_manual_certificate(db, payload)
    return ApiResponse[CertificateDTO](
        status=status.HTTP_200_OK,
        message="Certificate generated successfully",
        data=certificate,
    )
