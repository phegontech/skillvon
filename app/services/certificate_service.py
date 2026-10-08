# app/services/certificate_service.py
import io
import re
import secrets
import uuid
from datetime import datetime, timezone
from typing import List
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.colors import HexColor
from reportlab.pdfgen import canvas
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession
from fastapi import UploadFile
from app.exceptions.base import NotFoundException
from app.models.user import User
from app.models.course import Course
from app.models.enrollment import Certificate
from app.schemas.certificate import CertificateDTO, ManualCertificateRequest
from app.services.storage_service import upload_file_to_r2
import pypdfium2 as pdfium


CERT_NUMBER_LENGTH = 10
CHARACTERS = "0123456789"


async def _generate_unique_certificate_number(db: AsyncSession) -> str:
    """Generates a unique Launchpad certificate string with an 'LP' prefix."""
    while True:
        raw_num = "".join(secrets.choice(CHARACTERS) for _ in range(CERT_NUMBER_LENGTH))
        cert_num = f"LP{raw_num}"

        stmt = (
            select(func.count())
            .select_from(Certificate)
            .where(Certificate.certificate_number == cert_num)
        )
        exists = await db.scalar(stmt)
        if not exists:
            return cert_num


def _draw_vector_signature(c: canvas.Canvas, x: float, y: float):
    """
    Draws a compact, vector-traced 'Dennis' signature using a realistic
    dark blue biro ink (#1E3A8A) with scaled-down proportions.
    """
    c.saveState()

    # Dark blue ballpoint pen ink
    c.setStrokeColor(HexColor("#1E3A8A"))
    c.setLineWidth(1.4)

    # 1. Main Continuous Path (Scaled down spikes + right loop + tail sweep)
    path = c.beginPath()

    # Left entry stroke shooting up to Peak 1
    path.moveTo(x - 10, y - 6)
    path.lineTo(x + 8, y + 28)  # Peak 1 (Medium spike)
    path.lineTo(x + 12, y - 5)  # Bottom sharp turn

    # Up to Peak 2 (Tallest central spike)
    path.lineTo(x + 16, y + 54)  # Peak 2 (Tallest spike, scaled down)
    path.lineTo(x + 20, y - 12)  # Plunge down below baseline

    # Zigzag transition moving right
    path.lineTo(x + 30, y + 10)
    path.lineTo(x + 34, y - 3)
    path.lineTo(x + 42, y + 8)

    # Rightmost horizontal loop
    path.curveTo(x + 60, y + 14, x + 85, y + 12, x + 80, y + 8)
    path.curveTo(x + 68, y + 4, x + 52, y + 3, x + 38, y + 2)

    # Long bottom baseline sweep to far right
    path.lineTo(x - 20, y - 8)
    path.curveTo(x + 20, y - 7, x + 70, y - 5, x + 115, y - 4)

    c.drawPath(path, stroke=1, fill=0)

    # 2. Piercing Horizontal Cross-Slashes (Scaled down)
    # Slash 1: Top-left high diagonal slash
    slash1 = c.beginPath()
    slash1.moveTo(x - 18, y + 26)
    slash1.lineTo(x + 60, y + 8)
    c.drawPath(slash1, stroke=1, fill=0)

    # Slash 2: Middle long horizontal piercing line
    slash2 = c.beginPath()
    slash2.moveTo(x - 30, y + 8)
    slash2.lineTo(x + 78, y + 7)
    c.drawPath(slash2, stroke=1, fill=0)

    c.restoreState()


def _draw_verified_badge(c: canvas.Canvas, center_x: float, center_y: float):
    """Draws a crisp gold verification badge using vector shapes."""
    c.saveState()
    gold_main = HexColor("#D4A017")
    gold_light = HexColor("#F5D05C")
    dark_text = HexColor("#1E293B")

    # Ribbon Tails
    c.setFillColor(gold_main)
    path_l = c.beginPath()
    path_l.moveTo(center_x - 15, center_y - 15)
    path_l.lineTo(center_x - 30, center_y - 50)
    path_l.lineTo(center_x - 10, center_y - 42)
    path_l.lineTo(center_x - 5, center_y - 50)
    c.drawPath(path_l, fill=1, stroke=0)

    path_r = c.beginPath()
    path_r.moveTo(center_x + 15, center_y - 15)
    path_r.lineTo(center_x + 30, center_y - 50)
    path_r.lineTo(center_x + 10, center_y - 42)
    path_r.lineTo(center_x + 5, center_y - 50)
    c.drawPath(path_r, fill=1, stroke=0)

    # Outer Gold Circle
    c.setFillColor(gold_main)
    c.circle(center_x, center_y, 32, fill=1, stroke=0)

    # Inner Light Gold Circle
    c.setFillColor(gold_light)
    c.circle(center_x, center_y, 27, fill=1, stroke=0)

    # Text Inside Badge
    c.setFillColor(dark_text)
    c.setFont("Helvetica-Bold", 7)
    c.drawCentredString(center_x, center_y + 4, "VERIFIED")
    c.setFont("Helvetica-Bold", 6)
    c.drawCentredString(center_x, center_y - 5, "CERTIFICATE")

    c.restoreState()


def _generate_certificate_pdf_bytes(
    recipient_name: str, raw_course_title: str, certificate_number: str
) -> bytes:
    """Generates an ultra-crisp vector PDF certificate using ReportLab."""
    buffer = io.BytesIO()

    # A4 Landscape Page Setup (841.89 x 595.27 pt)
    page_width, page_height = landscape(A4)
    c = canvas.Canvas(buffer, pagesize=(page_width, page_height))

    # Color Scheme
    navy_dark = HexColor("#0F172A")
    navy_primary = HexColor("#1E3A8A")
    slate_gray = HexColor("#475569")
    gold_accent = HexColor("#D4A017")
    bg_color = HexColor("#FAFAFA")

    # 1. Background Fill
    c.setFillColor(bg_color)
    c.rect(0, 0, page_width, page_height, fill=1, stroke=0)

    # 2. Centered Outer Framing Borders (Left bar removed)
    margin = 35
    c.setStrokeColor(navy_primary)
    c.setLineWidth(2)
    c.rect(margin, margin, page_width - (margin * 2), page_height - (margin * 2))

    c.setStrokeColor(gold_accent)
    c.setLineWidth(0.8)
    c.rect(
        margin + 5,
        margin + 5,
        page_width - (margin * 2) - 10,
        page_height - (margin * 2) - 10,
    )

    # 3. Header: Brand Logo & Certificate Title
    c.setFillColor(navy_dark)
    c.setFont("Helvetica-Bold", 26)
    c.drawString(70, page_height - 85, "SKILLVON")

    c.setFillColor(navy_primary)
    c.setFont("Helvetica-Bold", 22)
    c.drawRightString(page_width - 70, page_height - 85, "CERTIFICATE OF COMPLETION")

    # Separator Line
    c.setStrokeColor(HexColor("#E2E8F0"))
    c.setLineWidth(1)
    c.line(70, page_height - 105, page_width - 70, page_height - 105)

    # 4. Body Text
    c.setFillColor(slate_gray)
    c.setFont("Helvetica", 14)
    c.drawCentredString(page_width / 2, page_height - 160, "This is to certify that")

    # Recipient Name
    c.setFillColor(navy_dark)
    c.setFont("Times-Bold", 38)
    c.drawCentredString(page_width / 2, page_height - 215, recipient_name)

    # Gold Accent Underline for Name
    name_width = c.stringWidth(recipient_name, "Times-Bold", 38)
    c.setStrokeColor(gold_accent)
    c.setLineWidth(2)
    c.line(
        (page_width / 2) - (name_width / 2) - 15,
        page_height - 225,
        (page_width / 2) + (name_width / 2) + 15,
        page_height - 225,
    )

    c.setFillColor(slate_gray)
    c.setFont("Helvetica", 13)
    c.drawCentredString(
        page_width / 2,
        page_height - 265,
        "has successfully completed the course",
    )

    # Course Title
    formatted_title = " ".join(
        word.capitalize() for word in re.sub(r"\s\d+$", "", raw_course_title).split()
    )
    c.setFillColor(navy_primary)
    c.setFont("Helvetica-Bold", 24)
    c.drawCentredString(page_width / 2, page_height - 310, formatted_title)

    c.setFillColor(slate_gray)
    c.setFont("Helvetica", 12)
    c.drawCentredString(
        page_width / 2,
        page_height - 345,
        "Issued by Skillvon",
    )

    # 5. Gold Badge (Bottom Left)
    _draw_verified_badge(c, center_x=120, center_y=100)

    # 6. Metadata Column (Bottom Center-Left)
    meta_x = 190
    date_str = datetime.now().strftime("%B %d, %Y")

    c.setFillColor(navy_dark)
    c.setFont("Helvetica-Bold", 10)
    c.drawString(meta_x, 110, "Date Issued:")
    c.setFillColor(slate_gray)
    c.setFont("Helvetica", 10)
    c.drawString(meta_x + 75, 110, date_str)

    c.setFillColor(navy_dark)
    c.setFont("Helvetica-Bold", 10)
    c.drawString(meta_x, 90, "Certificate No:")
    c.setFillColor(slate_gray)
    c.setFont("Helvetica", 10)
    c.drawString(meta_x + 85, 90, certificate_number)

    # 7. Vector Signature Section (Bottom Right - Centered over Name)
    sig_center_x = page_width - 200
    sig_y = 105

    # Position signature so its 100pt width centers precisely over the name line
    # Position scaled signature centered over the name line
    _draw_vector_signature(c, sig_center_x - 20, sig_y + 12)

    # Signature Base Line & Subtext
    c.setStrokeColor(navy_dark)
    c.setLineWidth(1)
    c.line(sig_center_x - 100, sig_y, sig_center_x + 100, sig_y)

    c.setFillColor(navy_dark)
    c.setFont("Helvetica-Bold", 11)
    c.drawCentredString(sig_center_x, sig_y - 16, "Dennis Iluma")

    c.setFillColor(slate_gray)
    c.setFont("Helvetica", 9)
    c.drawCentredString(sig_center_x, sig_y - 30, "Head of Instruction, Launchpad")

    c.showPage()
    c.save()

    pdf_bytes = buffer.getvalue()
    buffer.close()
    return pdf_bytes


def _convert_pdf_bytes_to_png(pdf_bytes: bytes) -> bytes:
    """Renders high-DPI PNG image directly from PDF bytes without requiring poppler."""
    pdf = pdfium.PdfDocument(pdf_bytes)
    page = pdf[0]

    # Render at 2x scale (equivalent to ~144 DPI / crisp rendering)
    image = page.render(scale=2).to_pil()

    img_byte_arr = io.BytesIO()
    image.save(img_byte_arr, format="PNG")
    return img_byte_arr.getvalue()


async def generate_and_save_certificate(
    db: AsyncSession, student: User, course: Course
) -> Certificate:
    """Core function to render certificate, upload to R2 via UploadFile, and save to DB."""
    if course.is_free:
        raise NotFoundException("Free courses are not eligible for certificates.")

    stmt = select(Certificate).where(
        Certificate.user_id == student.id, Certificate.course_id == course.id
    )
    existing = (await db.execute(stmt)).scalar_one_or_none()
    if existing:
        return existing

    cert_number = await _generate_unique_certificate_number(db)
    recipient_name = (
        f"{student.first_name or ''} {student.last_name or ''}".strip() or "Student"
    )
    

    # Render vector PDF and derive crisp PNG preview image
    pdf_bytes = _generate_certificate_pdf_bytes(
        recipient_name, course.title, cert_number
    )
    img_bytes = _convert_pdf_bytes_to_png(pdf_bytes)

    # File keys
    uuid_short = str(uuid.uuid4())[:5]
    base_file_name = (
        f"certificate_{student.first_name}_{uuid_short}_{course.id}_{student.id}"
    )
    img_key = f"certificates/{base_file_name}.png"
    pdf_key = f"certificates/{base_file_name}.pdf"

    img_upload_file = UploadFile(
        filename=f"{base_file_name}.png",
        file=io.BytesIO(img_bytes),
        headers={"content-type": "image/png"},
    )
    pdf_upload_file = UploadFile(
        filename=f"{base_file_name}.pdf",
        file=io.BytesIO(pdf_bytes),
        headers={"content-type": "application/pdf"},
    )

    # Upload to R2
    image_url = await upload_file_to_r2(img_key, img_upload_file)
    pdf_url = await upload_file_to_r2(pdf_key, pdf_upload_file)

    # Save to database
    certificate = Certificate(
        user_id=student.id,
        course_id=course.id,
        recipient_name=recipient_name,
        certificate_number=cert_number,
        image_url=image_url,
        pdf_url=pdf_url,
        issued_at=datetime.now(timezone.utc), 
    )
    db.add(certificate)
    await db.commit()
    await db.refresh(certificate)
    return certificate


async def test_generate_certificate_by_email(
    db: AsyncSession, email: str, course_id: int
) -> CertificateDTO:
    """Testing helper: Generates a certificate by email and course ID bypassing completion logic."""
    stmt_user = select(User).where(User.email == email)
    student = (await db.execute(stmt_user)).scalar_one_or_none()
    if not student:
        raise NotFoundException(f"User not found with email: {email}")

    stmt_course = select(Course).where(Course.id == course_id)
    course = (await db.execute(stmt_course)).scalar_one_or_none()
    if not course:
        raise NotFoundException(f"Course not found with id: {course_id}")

    certificate = await generate_and_save_certificate(db, student, course)
    return CertificateDTO.model_validate(certificate)


async def get_my_certificates(
    db: AsyncSession, current_user: User
) -> List[CertificateDTO]:
    """Retrieves all certificates owned by the current logged-in user."""
    stmt = (
        select(Certificate)
        .where(Certificate.user_id == current_user.id)
        .order_by(Certificate.issued_at.desc())
    )
    results = (await db.execute(stmt)).scalars().all()
    return [CertificateDTO.model_validate(c) for c in results]


async def verify_certificate(
    db: AsyncSession, cert_number: str
) -> CertificateDTO | None:
    """Verifies a certificate by its unique code, accepting inputs with or without the 'LP' prefix."""
    if not cert_number:
        return None

    # Clean whitespace and normalize case
    clean_number = cert_number.strip().upper()

    # Automatically prepend 'LP' if missing
    if not clean_number.startswith("LP"):
        clean_number = f"LP{clean_number}"

    stmt = select(Certificate).where(Certificate.certificate_number == clean_number)
    certificate = (await db.execute(stmt)).scalar_one_or_none()

    if not certificate:
        return None

    return CertificateDTO.model_validate(certificate)


async def generate_manual_certificate(
    db: AsyncSession, payload: ManualCertificateRequest
) -> CertificateDTO:
    """Admin endpoint feature to manually issue a certificate."""
    stmt_user = select(User).where(User.email == payload.email)
    student = (await db.execute(stmt_user)).scalar_one_or_none()
    if not student:
        raise NotFoundException(f"User not found with email: {payload.email}")

    stmt_course = select(Course).where(
        func.lower(Course.title) == payload.course_title.lower()
    )
    course = (await db.execute(stmt_course)).scalar_one_or_none()
    if not course:
        raise NotFoundException(f"Course not found with title: {payload.course_title}")

    certificate = await generate_and_save_certificate(db, student, course)
    return CertificateDTO.model_validate(certificate)
