"""Pydantic request schemas for Voice Accessibility endpoints."""

from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class VoiceFlagsUpdateRequest(BaseModel):
    voice_enabled: Optional[bool] = None
    external_speech_provider_enabled: Optional[bool] = None
    external_llm_enabled: Optional[bool] = None
    approved_speech_provider: Optional[str] = None
    approved_data_classes: Optional[List[str]] = None
    allowed_workflows: Optional[List[str]] = None


class VoicePreferencesUpdateRequest(BaseModel):
    guidance_level: Optional[str] = None
    text_size: Optional[str] = None
    spoken_readback_enabled: Optional[bool] = None
    private_readback_allowed: Optional[bool] = None
    language: Optional[str] = None
    reduced_motion: Optional[bool] = None
    voice_enabled: Optional[bool] = None
    pause_tolerance_ms: Optional[int] = Field(default=None, ge=1000, le=8000)
    contextual_help_enabled: Optional[bool] = None
    difficulty_prompts_enabled: Optional[bool] = None
    consent_version: Optional[str] = None


class VoiceDraftCreateRequest(BaseModel):
    transcript: str = Field(..., min_length=1, max_length=1200)
    alternatives: List[str] = Field(default_factory=list, max_length=5)
    workflow_id: Optional[str] = None
    current_view: Optional[str] = None
    source_mode: str = "voice"
    locale: str = "en-US"


class VoiceDraftPatchRequest(BaseModel):
    revision: int = Field(..., ge=1)
    field_updates: Dict[str, Any] = Field(default_factory=dict)
    spoken_correction: Optional[str] = None


class VoiceDraftConfirmRequest(BaseModel):
    confirmed: bool = False
    revision: int = Field(..., ge=1)
    idempotency_key: str = Field(default="", max_length=120)


class CountingSessionUtteranceRequest(BaseModel):
    transcript: str = Field(..., min_length=1, max_length=1200)
    event_id: str = Field(..., min_length=1, max_length=120)
    locale: str = "en-US"
    confirm_clear: bool = False


class CountingLinePatchRequest(BaseModel):
    item_name: Optional[str] = None
    quantity: Optional[float] = Field(default=None, gt=0)
    unit: Optional[str] = None
    date_label_type: Optional[str] = None
    date_value: Optional[str] = None
    date_precision: Optional[str] = None
    storage_location: Optional[str] = None


class CountingSessionConfirmRequest(BaseModel):
    confirmed: bool = False
    revision: int = Field(..., ge=1)
    idempotency_key: str = Field(default="", max_length=120)


class VocabularyAliasCreateRequest(BaseModel):
    alias_type: str  # product | donor | unit | case_size
    spoken_term: str = Field(..., min_length=1, max_length=120)
    canonical_value: str = Field(..., min_length=1, max_length=160)
    metadata: Dict[str, Any] = Field(default_factory=dict)


class VoiceTelemetryRequest(BaseModel):
    workflow_id: str
    input_mode: str = "voice"  # voice | manual | mixed
    outcome: str = "completed"  # completed | cancelled | fallback_manual | error
    duration_ms: int = Field(default=0, ge=0, le=3600000)
    error_code: str = Field(default="", max_length=64)
