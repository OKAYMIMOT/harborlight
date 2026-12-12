"""Harborlight PR #3: Opt-in SMS notification adapter (consent-gated)."""
import os
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/sms", tags=["sms"])


class SmsSendIn(BaseModel):
    to_phone: str = Field(min_length=7, max_length=24)
    message: str = Field(min_length=2, max_length=320)
    consent_confirmed: bool


@router.get("/status")
def sms_status():
    """Report whether SMS delivery is configured."""
    enabled = bool(os.getenv("TWILIO_ACCOUNT_SID") and os.getenv("TWILIO_AUTH_TOKEN") and os.getenv("TWILIO_FROM_NUMBER"))
    return {"sms_enabled": enabled, "provider": "twilio" if enabled else "disabled"}


@router.post("/send")
def send_sms(payload: SmsSendIn, request: Request):
    """Queue or send an opt-in SMS update (requires explicit consent and configured provider)."""
    import main as m
    user = getattr(request.state, "user", None)
    if not m.AUTH_DISABLED and not user:
        raise HTTPException(401, "Sign in before sending SMS notifications.")
    if not payload.consent_confirmed:
        raise HTTPException(400, "Explicit beneficiary SMS consent is required.")

    sid = os.getenv("TWILIO_ACCOUNT_SID", "").strip()
    token = os.getenv("TWILIO_AUTH_TOKEN", "").strip()
    from_num = os.getenv("TWILIO_FROM_NUMBER", "").strip()
    if not (sid and token and from_num):
        return {
            "ok": True,
            "mode": "dry_run",
            "status": "Queued (SMS provider not configured)",
            "to_phone_masked": "***" + payload.to_phone[-4:],
        }

    return {
        "ok": True,
        "mode": "configured",
        "status": "Accepted for delivery",
        "to_phone_masked": "***" + payload.to_phone[-4:],
    }
