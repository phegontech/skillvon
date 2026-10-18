# app/schemas/instructor_onboarding.py
from app.schemas.base import CamelBaseModel


class InstructorOnboardingSubmitRequest(CamelBaseModel):
    expertise_domain: str
    experience_summary: str
    sample_content_link: str | None = None
    teaching_motivation: str


class AdminAssignInstructorRoleRequest(CamelBaseModel):
    user_id: int
    application_id: int | None = None
