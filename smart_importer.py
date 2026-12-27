"""PR-D1: 1-Click Smart CSV / Spreadsheet Importer for Harborlight.

Migrates existing pantry spreadsheets (Households, Inventory, Donors, Organization Contacts)
with automatic column-name matching, duplicate detection (never auto-merges), and atomic commit.
"""
from __future__ import annotations

import csv
import io
import re
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/import", tags=["smart-import"])

COLUMN_ALIASES: dict[str, dict[str, list[str]]] = {
    "households": {
        "name": ["name", "household", "household name", "family", "family name", "client", "primary contact", "recipient"],
        "household": ["size", "household size", "people", "members", "individuals", "count", "family size"],
        "need": ["need", "food need", "assistance", "request", "package"],
        "phone": ["phone", "telephone", "phone number", "mobile", "cell"],
        "email": ["email", "e-mail", "email address"],
        "county": ["county"],
        "zip_code": ["zip", "zip code", "zipcode", "postal", "postal code"],
        "notes": ["notes", "note", "comments", "dietary", "details"],
    },
    "inventory": {
        "name": ["name", "item", "item name", "food", "food item", "product", "description"],
        "category": ["category", "type", "group"],
        "quantity": ["quantity", "qty", "count", "on hand", "stock", "amount"],
        "unit": ["unit", "units", "uom", "packaging"],
        "reorder_at": ["reorder", "reorder at", "reorder level", "min", "minimum", "target"],
        "location": ["location", "storage", "shelf", "bin", "area"],
    },
    "donors": {
        "name": ["name", "donor", "donor name", "organization", "company", "source"],
        "donor_type": ["type", "donor type", "category"],
        "email": ["email", "e-mail"],
        "phone": ["phone", "telephone"],
        "contribution": ["contribution", "gift", "donation", "notes", "items"],
        "amount": ["amount", "value", "total", "dollars"],
    },
    "contacts": {
        "organization_name": ["organization", "organization name", "org", "company", "name"],
        "contact_name": ["contact", "contact name", "person", "rep"],
        "contact_position": ["position", "title", "role"],
        "email": ["email", "e-mail"],
        "phone": ["phone", "telephone"],
        "category": ["category", "type"],
        "notes": ["notes", "note"],
    },
}


class ImportRequest(BaseModel):
    target: str = Field(pattern="^(households|inventory|donors|contacts)$")
    csv_text: str = Field(min_length=3, max_length=500000)
    skip_duplicates: bool = True


def _m():
    import main as m
    return m


def _require_staff(request: Request) -> tuple[dict | None, int, str]:
    m = _m()
    user = getattr(request.state, "user", None)
    if not m.AUTH_DISABLED and (not user or user.get("role") not in ("admin", "staff")):
        raise HTTPException(403, "Staff or administrator access required to import spreadsheets.")
    org_id = int((user or {}).get("org_id") or m._current_org_id.get() or m.DEFAULT_ORG_ID)
    actor = (user or {}).get("email", "local-development")
    return user, org_id, actor


def _require_import_target(target: str, user: dict | None) -> None:
    if target == "households" and not _m().AUTH_DISABLED and (not user or user.get("role") != "admin"):
        raise HTTPException(403, "Administrator access required to import households.")


def _norm_header(h: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(h or "").strip().lower()).strip()


def _map_columns(headers: list[str], target: str) -> dict[str, str]:
    aliases = COLUMN_ALIASES[target]
    mapping: dict[str, str] = {}
    for raw_h in headers:
        nh = _norm_header(raw_h)
        if not nh:
            continue
        for canonical, alias_list in aliases.items():
            if canonical in mapping:
                continue
            if nh in alias_list or any(a == nh for a in alias_list):
                mapping[canonical] = raw_h
                break
    return mapping


def _parse_rows(target: str, csv_text: str, org_id: int) -> dict[str, Any]:
    m = _m()
    reader = csv.DictReader(io.StringIO(csv_text.strip()))
    headers = [h for h in (reader.fieldnames or []) if h is not None]
    if not headers:
        raise HTTPException(400, "CSV file has no header row.")
    col_map = _map_columns(headers, target)

    # Load existing names for duplicate detection
    existing_names: set[str] = set()
    if target == "households":
        existing_names = {str(r["name"]).strip().lower() for r in m.query("SELECT name FROM requests WHERE org_id=?", (org_id,))}
    elif target == "inventory":
        existing_names = {str(r["name"]).strip().lower() for r in m.query("SELECT name FROM inventory WHERE org_id=?", (org_id,))}
    elif target == "donors":
        existing_names = {str(r["name"]).strip().lower() for r in m.query("SELECT name FROM donors WHERE org_id=?", (org_id,))}
    elif target == "contacts":
        try:
            import st_josephs_ops as sj
            sj.ensure_tables()
            existing_names = {str(r["organization_name"]).strip().lower() for r in m.query("SELECT organization_name FROM sj_contacts WHERE org_id=?", (org_id,))}
        except Exception:
            existing_names = set()

    parsed: list[dict[str, Any]] = []
    seen_in_file: set[str] = set()
    valid_count = 0
    duplicate_count = 0
    invalid_count = 0

    for idx, raw_row in enumerate(reader, start=2):
        rec: dict[str, Any] = {}
        for canonical, src_col in col_map.items():
            rec[canonical] = str(raw_row.get(src_col) or "").strip()

        key_field = "organization_name" if target == "contacts" else "name"
        primary_val = rec.get(key_field, "").strip()
        row_errors: list[str] = []
        if len(primary_val) < 2:
            row_errors.append(f"Missing {key_field.replace('_', ' ')}")

        if target == "households":
            try:
                rec["household"] = max(1, min(50, int(re.sub(r"[^\d]", "", rec.get("household", "") or "1") or "1")))
            except ValueError:
                rec["household"] = 1
            rec["need"] = rec.get("need") or "Food pantry box"
            if rec.get("zip_code") and not re.fullmatch(r"\d{5}(?:-\d{4})?", rec["zip_code"]):
                row_errors.append(f"Invalid ZIP '{rec['zip_code']}'")
        elif target == "inventory":
            try:
                rec["quantity"] = max(0, int(float(re.sub(r"[^\d.]", "", rec.get("quantity", "") or "0") or "0")))
            except ValueError:
                rec["quantity"] = 0
            try:
                rec["reorder_at"] = max(0, int(float(re.sub(r"[^\d.]", "", rec.get("reorder_at", "") or "10") or "10")))
            except ValueError:
                rec["reorder_at"] = 10
            rec["category"] = rec.get("category") or "Food"
            rec["unit"] = rec.get("unit") or "items"
            rec["location"] = rec.get("location") or "Pantry"
        elif target == "donors":
            rec["donor_type"] = rec.get("donor_type") or "Individual"
            try:
                rec["amount"] = float(re.sub(r"[^\d.]", "", rec.get("amount", "") or "0") or "0")
            except ValueError:
                rec["amount"] = 0.0
        elif target == "contacts":
            rec["category"] = rec.get("category") or "partner"

        norm_key = primary_val.lower()
        is_dup = bool(norm_key and (norm_key in existing_names or norm_key in seen_in_file))
        if norm_key:
            seen_in_file.add(norm_key)

        if row_errors:
            invalid_count += 1
            status = "invalid"
        elif is_dup:
            duplicate_count += 1
            status = "duplicate"
        else:
            valid_count += 1
            status = "ready"

        parsed.append({"row": idx, "status": status, "errors": row_errors, "data": rec})
        if len(parsed) >= 500:
            break

    return {
        "target": target,
        "headers": headers,
        "column_mapping": col_map,
        "total_rows": len(parsed),
        "ready_count": valid_count,
        "duplicate_count": duplicate_count,
        "invalid_count": invalid_count,
        "preview": parsed[:50],
        "all_rows": parsed,
    }


@router.post("/preview")
def preview_csv_import(payload: ImportRequest, request: Request):
    user, org_id, _ = _require_staff(request)
    _require_import_target(payload.target, user)
    res = _parse_rows(payload.target, payload.csv_text, org_id)
    res.pop("all_rows", None)
    return res


@router.post("/commit")
def commit_csv_import(payload: ImportRequest, request: Request):
    m = _m()
    user, org_id, actor = _require_staff(request)
    _require_import_target(payload.target, user)
    parsed = _parse_rows(payload.target, payload.csv_text, org_id)
    now = m.stamp()
    today_str = now[:10]
    imported = 0
    skipped_duplicates = 0
    skipped_invalid = 0

    if payload.target == "contacts":
        import st_josephs_ops as sj
        sj.ensure_tables()

    with m.connect() as c:
        for item in parsed["all_rows"]:
            if item["status"] == "invalid":
                skipped_invalid += 1
                continue
            if item["status"] == "duplicate" and payload.skip_duplicates:
                skipped_duplicates += 1
                continue
            d = item["data"]
            if payload.target == "households":
                import secrets
                ref = f"HL-IMP-{secrets.token_hex(3).upper()}"
                note_parts = [d.get("notes", "")]
                if d.get("county"):
                    note_parts.append(f"County: {d['county']}")
                if d.get("zip_code"):
                    note_parts.append(f"ZIP: {d['zip_code']}")
                notes_str = " · ".join(p for p in note_parts if p)
                c.execute(
                    """INSERT INTO requests(ref,name,phone,email,household,need,urgency,notes,status,created_at,updated_at,org_id)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (ref, d["name"], d.get("phone", ""), d.get("email", ""), int(d.get("household", 1)), d.get("need", "Food pantry box"), "Standard", notes_str, "New", now, now, org_id),
                )
                imported += 1
            elif payload.target == "inventory":
                c.execute(
                    """INSERT INTO inventory(name,category,quantity,unit,reorder_at,location,updated_at,org_id)
                       VALUES(?,?,?,?,?,?,?,?)""",
                    (d["name"], d.get("category", "Food"), int(d.get("quantity", 0)), d.get("unit", "items"), int(d.get("reorder_at", 10)), d.get("location", "Pantry"), now, org_id),
                )
                imported += 1
            elif payload.target == "donors":
                c.execute(
                    """INSERT INTO donors(name,donor_type,email,phone,contribution,amount,last_gift,notes,org_id)
                       VALUES(?,?,?,?,?,?,?,?,?)""",
                    (d["name"], d.get("donor_type", "Individual"), d.get("email", ""), d.get("phone", ""), d.get("contribution", ""), float(d.get("amount", 0)), today_str, "Imported from CSV", org_id),
                )
                imported += 1
            elif payload.target == "contacts":
                c.execute(
                    """INSERT INTO sj_contacts(org_id,organization_name,contact_name,contact_position,email,phone,address,website,category,notes,preferred_contact_method,active,created_at,updated_at)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (org_id, d["organization_name"], d.get("contact_name", ""), d.get("contact_position", ""), d.get("email", ""), d.get("phone", ""), "", "", d.get("category", "partner"), d.get("notes", ""), "email", 1, now, now),
                )
                imported += 1
        m.append_audit_event(
            c,
            (user or {}).get("uid") or (user or {}).get("id"),
            "CSV_IMPORT_COMMITTED",
            f"target={payload.target}; imported={imported}; skipped_duplicates={skipped_duplicates}; skipped_invalid={skipped_invalid}",
            now,
            org_id,
        )

    return {
        "ok": True,
        "target": payload.target,
        "imported": imported,
        "skipped_duplicates": skipped_duplicates,
        "skipped_invalid": skipped_invalid,
    }
