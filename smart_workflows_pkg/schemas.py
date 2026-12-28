"""Pydantic request schemas for Smart Workflows endpoints."""

from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class RuleUpdateIn(BaseModel):
    enabled: Optional[bool] = None
    shadow_mode: Optional[bool] = None


class SuggestionFeedbackIn(BaseModel):
    taps: int = Field(default=0, ge=0, le=200)
    duration_ms: int = Field(default=0, ge=0, le=3600000)
    override_reason: str = Field(default="", max_length=120)


class TelemetryIn(BaseModel):
    flow_name: str = Field(min_length=2, max_length=64)
    taps: int = Field(ge=0, le=200)
    duration_ms: int = Field(ge=0, le=3600000)
    completed: bool = True
    practiced: bool = False
    help_used: bool = False
    screen_name: str = Field(default="", max_length=64)


class ItemAliasIn(BaseModel):
    barcode_or_alias: str = Field(min_length=1, max_length=120)
    item_name: str = Field(min_length=1, max_length=120)
    category: str = Field(default="General", max_length=80)
    default_shelf_life_days: Optional[int] = Field(default=None, ge=1, le=3650)


class ReceiptSuggestIn(BaseModel):
    vendor_name: str = Field(default="", max_length=120)
    amount: float = Field(default=0.0, ge=0)
    expense_date: Optional[str] = None
    category: str = Field(default="", max_length=80)


class TargetOverrideIn(BaseModel):
    item_name: str = Field(min_length=1, max_length=120)
    weeks_of_cover: Optional[float] = Field(default=None, ge=0.5, le=26)
    override_target: Optional[float] = Field(default=None, ge=0, le=100000)


class UndoRegisterIn(BaseModel):
    target_table: str = Field(min_length=2, max_length=64)
    target_id: str = Field(min_length=1, max_length=64)
    undo_action: str = Field(default="delete", max_length=32)
    previous_state: Dict[str, Any] = Field(default_factory=dict)


class PasteCodesIn(BaseModel):
    donor_name: str = Field(default="Stater Bros.", max_length=120)
    raw_codes: str = Field(min_length=1, max_length=20000)


class CommitCodesItem(BaseModel):
    code: str = Field(default="", max_length=120)
    item_name: str = Field(min_length=1, max_length=120)
    category: str = Field(default="General", max_length=80)
    quantity: float = Field(default=1, gt=0)
    unit: str = Field(default="units", max_length=40)
    storage_location: str = Field(default="Main Pantry", max_length=80)


class CommitCodesIn(BaseModel):
    donor_name: str = Field(default="Stater Bros.", max_length=120)
    items: List[CommitCodesItem] = Field(min_length=1)


class MonthlyOrderConfirmIn(BaseModel):
    vendor_name: str = Field(default="Stater Bros. / Vons", max_length=120)
    order_month: Optional[str] = None
    items: List[Dict[str, Any]] = Field(default_factory=list)
