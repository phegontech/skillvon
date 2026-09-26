# app/schemas/certificate.py
from datetime import datetime
from pydantic import EmailStr
from app.schemas.base import CamelBaseModel


class CertificateDTO(CamelBaseModel):
    id: int
    user_id: int
    course_id: int
    recipient_name: str
    certificate_number: str
    image_url: str | None = None
    pdf_url: str | None = None
    issued_at: datetime | None = None


class ManualCertificateRequest(CamelBaseModel):
    email: EmailStr
    course_title: str
