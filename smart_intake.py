"""Harborlight Phase 2: Zero-friction, trauma-informed structured intake parser."""
import re
from fastapi import APIRouter
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/intake", tags=["intake"])


class RawIntakeIn(BaseModel):
    raw_text: str = Field(min_length=3, max_length=3000)
    language: str = Field(default="en", max_length=16)


_NEED_KEYWORDS = {
    "Baby": ("formula", "diaper", "diapers", "infant", "baby", "wipes", "pañales", "bebe", "bebé", "fórmula"),
    "Food": ("food", "hungry", "groceries", "produce", "milk", "bread", "meal", "pantry", "comida", "leche", "pan", "despensa", "hambre"),
    "Hygiene": ("hygiene", "soap", "toothpaste", "toothbrush", "shampoo", "sanitary", "pads", "higiene", "jabón", "jabon", "pasta"),
    "Housing": ("rent", "eviction", "shelter", "housing", "hotel", "renta", "desalojo", "vivienda"),
    "Utilities": ("electric", "electricity", "gas", "water", "utility", "heat", "luz", "agua", "calefacción"),
}

_URGENT_KEYWORDS = ("urgent", "today", "tonight", "out of", "no food", "eviction", "shutoff", "emergency", "infant", "urgente", "hoy", "esta noche", "emergencia", "sin comida")
_FLAG_KEYWORDS = ("allergy", "allergies", "gluten", "halal", "kosher", "vegan", "vegetarian", "diabetic", "lactose", "infant", "alergia", "alergias", "diabético", "lactosa")


@router.post("/parse")
def parse_raw_intake(payload: RawIntakeIn):
    """Extract structured intake fields from messy free-text or voice notes for staff review."""
    text = payload.raw_text.strip()
    lower = text.lower()

    # Household size extraction (e.g. "family of 4", "3 kids", "household 5")
    household_size = None
    m = re.search(r"(?:family of|household of|household|people|persons)\s*(\d+)", lower)
    if m:
        household_size = int(m.group(1))

    # Primary need classification
    primary_need = "Other"
    for need, kws in _NEED_KEYWORDS.items():
        if any(kw in lower for kw in kws):
            primary_need = need
            break

    # Urgency detection
    urgency = "Urgent" if any(kw in lower for kw in _URGENT_KEYWORDS) else "Normal"

    # Dietary / allergy / special flags
    flags = [kw for kw in _FLAG_KEYWORDS if kw in lower]

    # Missing details check
    missing = []
    if household_size is None:
        missing.append("household_size")
    if not re.search(r"(\d{3}[-.\s]?\d{3}[-.\s]?\d{4}|@)", text):
        missing.append("contact_method")

    return {
        "requires_staff_review": True,
        "language": payload.language,
        "extracted": {
            "household_size": household_size,
            "primary_need": primary_need,
            "urgency": urgency,
            "dietary_or_allergy_flags": flags,
            "notes_summary": text[:300],
        },
        "missing_details": missing,
    }
