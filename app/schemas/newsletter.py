# app/schemas/newsletter.py
from datetime import datetime
from pydantic import BaseModel, EmailStr, Field


class NewsletterSubscribeRequest(BaseModel):
    email: EmailStr


class NewsletterBroadcastRequest(BaseModel):
    subject: str = Field(..., min_length=3, max_length=200)
    body_html: str = Field(..., min_length=10)


class NewsletterSubscriberResponse(BaseModel):
    id: int
    email: EmailStr
    is_active: bool
    subscribed_at: datetime

    class Config:
        from_attributes = True


class BroadcastResultResponse(BaseModel):
    total_subscribers: int
    sent_count: int
    failed_count: int