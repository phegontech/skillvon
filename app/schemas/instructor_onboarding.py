# app/schemas/instructor_onboarding.py
from pydantic import Field

from app.schemas.base import CamelBaseModel


class InstructorOnboardingSubmitRequest(CamelBaseModel):
    expertise_domain: str = Field(
        ...,
        min_length=2,
        max_length=255,
        description="Primary tech stack or domain (e.g., Python Backend, Vue.js)",
    )
    experience_summary: str = Field(
        ...,
        min_length=10,
        max_length=2000,
        description="Brief overview of software development or teaching experience",
    )
    sample_content_link: str | None = Field(
        None,
        max_length=500,
        description="GitHub repository, portfolio, or sample video URL",
    )
    teaching_motivation: str = Field(
        ...,
        min_length=10,
        max_length=1000,
        description="Why do you want to teach on Skillvon?",
    )


class AdminAssignInstructorRoleRequest(CamelBaseModel):
    user_id: int = Field(..., description="Target user ID to promote to instructor")
    application_id: int | None = Field(
        None, description="Associated onboarding application ID to mark approved"
    )
