# app/schemas/contact.py
from pydantic import BaseModel, EmailStr, Field

class ContactRequest(BaseModel):
    name: str | None = Field(None, description="Optional user name")
    email: EmailStr = Field(..., description="User email address for support reply")
    message: str = Field(..., min_length=5, max_length=5000)