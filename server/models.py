"""Core Harborlight Pydantic request schemas (re-exported by main.py)."""
from __future__ import annotations

from pydantic import BaseModel, Field


class Intake(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    need: str = Field(min_length=1, max_length=200)
    household: int = Field(default=1, ge=1, le=30)
    phone: str = ""
    email: str = ""
    urgency: str = "Standard"
    notes: str = ""
    children_count: int = Field(default=0, ge=0, le=30)
    adults_count: int = Field(default=0, ge=0, le=30)
    seniors_count: int = Field(default=0, ge=0, le=30)
    dietary_flags: list[str] = Field(default_factory=list)
    allow_duplicate: bool = False


class PublicIntake(BaseModel):
    name: str = Field(min_length=2, max_length=160)
    need: str = Field(min_length=2, max_length=120)
    household: int = Field(default=1, ge=1, le=30)
    phone: str = Field(default="", max_length=40)
    email: str = Field(default="", max_length=254)
    urgency: str = Field(default="Standard", max_length=30)
    notes: str = Field(default="", max_length=2000)
    privacy_acknowledged: bool
    website: str = Field(default="", max_length=200)


class Donation(BaseModel):
    donation_type: str = Field(default="Monetary", max_length=20)
    amount: float = Field(default=0, ge=0, le=100000000)
    currency: str = Field(default="USD", min_length=3, max_length=3)
    payment_method: str = Field(default="Other", max_length=30)
    received_at: str = Field(min_length=10, max_length=10)
    restricted_purpose: str = Field(default="", max_length=200)
    in_kind_description: str = Field(default="", max_length=1000)
    notes: str = Field(default="", max_length=2000)


class Item(BaseModel):
    name: str
    category: str
    quantity: int = Field(ge=0)
    unit: str = "items"
    reorder_at: int = Field(default=10, ge=0)
    location: str = "Pantry"


class Movement(BaseModel):
    delta: int
    reason: str = Field(min_length=1, max_length=100)
    note: str = ""


class Person(BaseModel):
    name: str
    role: str
    email: str = ""
    phone: str = ""
    availability: str = ""
    skills: str = ""


class Shift(BaseModel):
    person_id: int | None = None
    title: str
    shift_date: str
    start_time: str = "09:00"
    end_time: str = "12:00"
    location: str = "Main pantry"
    capacity: int = Field(default=1, ge=1, le=100)
    required_skills: str = Field(default="", max_length=300)


class Draft(BaseModel):
    kind: str = "General"
    recipient: str = ""
    subject: str = ""
    body: str = Field(min_length=1, max_length=10000)
