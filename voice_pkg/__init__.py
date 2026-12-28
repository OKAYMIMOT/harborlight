"""Modular voice accessibility package (Phase 3 facade extraction)."""

from voice_pkg.schemas import (
    CountingLinePatchRequest,
    CountingSessionConfirmRequest,
    CountingSessionUtteranceRequest,
    VocabularyAliasCreateRequest,
    VoiceDraftConfirmRequest,
    VoiceDraftCreateRequest,
    VoiceDraftPatchRequest,
    VoiceFlagsUpdateRequest,
    VoicePreferencesUpdateRequest,
    VoiceTelemetryRequest,
)

__all__ = [
    "CountingLinePatchRequest",
    "CountingSessionConfirmRequest",
    "CountingSessionUtteranceRequest",
    "VocabularyAliasCreateRequest",
    "VoiceDraftConfirmRequest",
    "VoiceDraftCreateRequest",
    "VoiceDraftPatchRequest",
    "VoiceFlagsUpdateRequest",
    "VoicePreferencesUpdateRequest",
    "VoiceTelemetryRequest",
]
