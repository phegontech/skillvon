# app/schemas/auth.py
from datetime import datetime
from typing import List, Literal
from pydantic import EmailStr, Field
from app.schemas.base import CamelBaseModel  # Assuming your generic blocks live here
from app.enums.enum import UserRole, AuthProvider, SocialLinkType


class UserSocialLinkSchema(CamelBaseModel):
    social_link_type: SocialLinkType
    url: str | None = ""  # Allows "" or null to trigger link deletion


class UserSocialLinksUpdateRequest(CamelBaseModel):
    user_links: List[UserSocialLinkSchema]


class UserBase(CamelBaseModel):
    first_name: str | None = Field(None, max_length=100)
    last_name: str | None = Field(None, max_length=100)
    email: EmailStr
    phone_number: str | None = None
    country: str | None = None
    currency_prefix: str | None = None
    profile_url: str | None = None
    about: str | None = Field(None, max_length=1000)


class UserCreate(UserBase):
    password: str
    roles: list[UserRole] | None = None


class LoginRequest(CamelBaseModel):
    email: EmailStr
    password: str


class LoginResponse(CamelBaseModel):
    token: str
    id: int
    currency_prefix: str
    country: str
    roles: list[UserRole]


class UserUpdate(CamelBaseModel):
    first_name: str | None = None
    last_name: str | None = None
    phone_number: str | None = None
    profile_url: str | None = None
    about: str | None = None


class UserResponse(UserBase):
    id: int
    is_active: bool
    auth_provider: AuthProvider
    roles: list[UserRole]
    user_links: list[UserSocialLinkSchema] = []
    bank_name: str | None = None
    account_number: str | None = None
    account_name: str | None = None
    payout_currency: str = "NGN"
    created_at: datetime
    updated_at: datetime



class PasswordUpdate(CamelBaseModel):
    old_password: str | None = None
    new_password: str


class PasswordResetRequest(CamelBaseModel):
    email: EmailStr


class PasswordResetConfirm(CamelBaseModel):
    code: str
    new_password: str


class InstructorBankingUpdateRequest(CamelBaseModel):
    bank_name: str
    account_number: str
    account_name: str 


class AdminUpdateUserRoleRequest(CamelBaseModel):
    user_id: int = Field(..., alias="userId")
    role: UserRole
    action: Literal["ADD", "REMOVE"]