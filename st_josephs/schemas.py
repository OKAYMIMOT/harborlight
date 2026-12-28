"""Pydantic request schemas for St. Joseph's Food Pantry operations."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class RoleAssignRequest(BaseModel):
    user_email: str
    role: str


class HouseholdCreateRequest(BaseModel):
    primary_contact: str
    county: str
    zip_code: str
    contact_info: str = ""
    household_size: int = Field(default=1, ge=1)
    intake_date: Optional[str] = None
    notes: str = ""
    allow_duplicate: bool = False


class HouseholdUpdateRequest(BaseModel):
    household_size: Optional[int] = Field(default=None, ge=1)
    county: Optional[str] = None
    zip_code: Optional[str] = None
    contact_info: Optional[str] = None
    notes: Optional[str] = None


class VisitCreateRequest(BaseModel):
    household_id: int
    visit_date: Optional[str] = None
    individuals_served: Optional[int] = Field(default=None, ge=1)
    package_type: str = "Standard Household Bag"
    package_quantity: int = Field(default=1, ge=1)
    service_method: str = "in_person"
    holiday_event_id: Optional[int] = None


class EligibilityReviewRequest(BaseModel):
    household_id: int
    status: str = "awaiting_review"
    income_details: str = ""
    document_ref: str = ""
    renewal_date: str = ""
    notes: str = ""
    ai_decided: bool = False


class NeighborAuthRequest(BaseModel):
    household_id: int
    representative_name: str
    authorization_details: str = ""
    expires_on: str = ""


class NeighborPickupRequest(BaseModel):
    authorization_id: int
    package_type: str = "Standard Household Bag"
    package_quantity: int = Field(default=1, ge=1)
    visit_date: Optional[str] = None
    idempotency_key: Optional[str] = None


class DeliveryCreateRequest(BaseModel):
    request_id: Optional[int] = Field(default=None, gt=0)
    household_id: int = Field(default=0, ge=0)
    delivery_address: str
    delivery_instructions: str = ""
    assigned_volunteer: str = ""
    assigned_driver_user_id: Optional[int] = None
    package_type: str = "Standard Household Bag"
    package_quantity: int = Field(default=1, ge=1)


class DeliveryStatusUpdateRequest(BaseModel):
    status: str
    assigned_volunteer: Optional[str] = None
    assigned_driver_user_id: Optional[int] = None
    issue_note: str = ""
    idempotency_key: Optional[str] = None


class InventoryReceiveRequest(BaseModel):
    source_type: str = "donated"
    donor_or_vendor: str
    item_name: str
    category: str = "General"
    quantity: float = Field(gt=0)
    unit: str = "units"
    lot_number: str = ""
    storage_location: str = "Main Pantry"
    best_by_date: str = ""
    sell_by_date: str = ""
    use_by_date: str = ""
    received_date: Optional[str] = None
    inspection_status: str = "accepted"
    idempotency_key: Optional[str] = None


class InventoryAllocateRequest(BaseModel):
    lot_id: int
    quantity: float = Field(gt=0)
    destination: str = "general_household_bags"


class PackageTemplateRequest(BaseModel):
    name: str
    description: str = ""


class PackageBatchRequest(BaseModel):
    package_type: str = "Standard Household Bag"
    prepared_qty: int = Field(ge=1)
    prepared_date: Optional[str] = None
    holiday_event_id: Optional[int] = None


class PantryNeedRequest(BaseModel):
    item_name: str
    target_quantity: float = Field(ge=0)
    priority: str = "medium"


class HolidayEventRequest(BaseModel):
    template_type: str
    name: str
    event_date: str
    package_type: str
    planned_packages: int = Field(ge=1)


class LotWriteOffRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=300)


class ExpenseCreateRequest(BaseModel):
    purchase_date: Optional[str] = None
    vendor: str
    amount: float = Field(gt=0)
    category: str
    purpose: str = ""
    funding_source: str = ""
    receipt_ref: str = ""
    receipt_image_data: str = ""
    no_receipt_reason: str = ""
    review_status: str = "recorded"
    inventory_lot_id: Optional[int] = None
    inventory_item_name: str = ""
    inventory_quantity: int = 0
    inventory_unit: str = "items"
    idempotency_key: Optional[str] = None


class LotStatusUpdateRequest(BaseModel):
    inspection_status: str = Field(pattern="^(accepted|quarantined|recalled|rejected|pending)$")
    reason: str = Field(default="", max_length=300)


class VoidRecordRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=400)
    correction: Optional[Dict[str, Any]] = None


class ExpenseChangeRequestIn(BaseModel):
    proposed_vendor: Optional[str] = None
    proposed_amount: Optional[float] = Field(default=None, gt=0)
    proposed_category: Optional[str] = None
    proposed_purpose: Optional[str] = None
    reason: str = Field(min_length=3, max_length=400)


class ExpenseChangeDecisionIn(BaseModel):
    decision: str = Field(pattern="^(approve|reject)$")
    decision_note: str = Field(default="", max_length=400)


class SafeguardSettingsUpdate(BaseModel):
    simple_mode_locked: Optional[bool] = None
    external_ai_vendor_approved: Optional[bool] = None
    external_ai_vendor_name: Optional[str] = Field(default=None, max_length=120)
    speech_third_party_consent_required: Optional[bool] = None


class PhysicalStockCount(BaseModel):
    item_id: int = Field(gt=0)
    opening_quantity: int = Field(ge=0)
    closing_quantity: int = Field(ge=0)


class EodCloseoutIn(BaseModel):
    counts: List[PhysicalStockCount]
    closeout_date: Optional[str] = None
    notes: str = Field(default="", max_length=1000)
