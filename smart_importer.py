"""PR-D1: 1-Click Smart CSV / Spreadsheet Importer for Harborlight.

Migrates existing pantry spreadsheets (Households, Inventory, Donors, Organization Contacts)
with automatic column-name matching, composite duplicate detection with explicit exception
pathway (never auto-merges), international postal validation, strict numeric validation
(no silent stripping/clamping), preview-to-commit consistency token, and Admin rollback.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import secrets
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/import", tags=["smart-import"])

INTL_POSTAL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9\s-]{1,14}$")

COLUMN_ALIASES: dict[str, dict[str, list[str]]] = {
    "households": {
        "name": ["name", "household", "household name", "family", "family name", "client", "primary contact", "recipient"],
        "household": ["size", "household size", "people", "members", "individuals", "count", "family size"],
        "need": ["need", "food need", "assistance", "request", "package"],
        "phone": ["phone", "telephone", "phone number", "mobile", "cell"],
        "email": ["email", "e-mail", "email address"],
        "county": ["county"],
        "zip_code": ["zip", "zip code", "zipcode", "postal", "postal code", "postcode"],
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
    allow_duplicate_rows: list[int] = Field(default_factory=list)
    preview_token: str | None = None


def _m():
    import main as m
    return m


def _require_admin(request: Request) -> tuple[dict | None, int, str]:
    """Restrict all CSV import preview, commit, and rollback operations strictly to Admins."""
    m = _m()
    user = getattr(request.state, "user", None)
    if not m.AUTH_DISABLED and (not user or str(user.get("role") or "").lower() != "admin"):
        raise HTTPException(403, "Administrator access required for CSV spreadsheet imports.")
    org_id = int((user or {}).get("org_id") or m._current_org_id.get() or m.DEFAULT_ORG_ID)
    actor = (user or {}).get("email", "local-development")
    return user, org_id, actor


def _require_import_target(target: str, user: dict | None) -> None:
    """All CSV spreadsheet import targets are restricted strictly to Administrators."""
    if not _m().AUTH_DISABLED and (not user or str(user.get("role") or "").lower() != "admin"):
        raise HTTPException(403, f"Administrator access required to import {target}.")


def _ensure_import_batches_table(c) -> None:
    m = _m()
    if m.APP_ENV == "production" or m.DATABASE_URL:
        return
    c.execute(
        """CREATE TABLE IF NOT EXISTS csv_import_batches (
            id TEXT PRIMARY KEY,
            org_id INTEGER NOT NULL,
            target TEXT NOT NULL,
            preview_token TEXT NOT NULL,
            imported_ids_json TEXT NOT NULL DEFAULT '[]',
            imported_count INTEGER NOT NULL DEFAULT 0,
            actor TEXT NOT NULL,
            created_at TEXT NOT NULL,
            rolled_back_at TEXT,
            rolled_back_by TEXT
        )"""
    )


def _preview_token(org_id: int, target: str, csv_text: str) -> str:
    payload = f"{org_id}:{target}:{csv_text.strip()}".encode("utf-8")
    return hashlib.sha256(payload).hexdigest()[:24]


def _norm_header(h: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(h or "").strip().lower()).strip()


def _norm_phone(p: str) -> str:
    return re.sub(r"[^\d+]", "", str(p or "").strip())


def _parse_strict_int(raw: str, field_label: str, *, default: int | None, min_val: int, max_val: int) -> tuple[int | None, str | None]:
    txt = str(raw or "").strip()
    if txt == "":
        return default, None
    # Allow thousands commas in clean numbers like "1,200" but reject signs/letters/garbage
    cleaned = txt.replace(",", "")
    if not re.fullmatch(r"-?\d+", cleaned):
        return None, f"Invalid {field_label} '{txt}' (must be a whole number between {min_val} and {max_val})"
    val = int(cleaned)
    if val < min_val or val > max_val:
        return None, f"Out-of-range {field_label} '{txt}' (must be between {min_val} and {max_val})"
    return val, None


def _parse_strict_amount(raw: str) -> tuple[float | None, str | None]:
    txt = str(raw or "").strip()
    if txt == "":
        return 0.0, None
    # Strip optional leading currency symbol and thousands commas only
    cleaned = re.sub(r"^[\$€£]", "", txt).replace(",", "").strip()
    if not re.fullmatch(r"-?\d+(?:\.\d{1,2})?", cleaned):
        return None, f"Invalid amount '{txt}' (must be a valid non-negative currency value)"
    val = float(cleaned)
    if val < 0 or val > 100_000_000:
        return None, f"Out-of-range amount '{txt}' (cannot be negative)"
    return round(val, 2), None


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


def _household_composite_key(name: str, phone: str, email: str, zip_code: str) -> tuple[str, str]:
    n = name.strip().lower()
    contact = _norm_phone(phone) or email.strip().lower() or zip_code.strip().lower()
    return (n, contact)


def _parse_rows(target: str, csv_text: str, org_id: int, allow_duplicate_rows: list[int] | None = None) -> dict[str, Any]:
    m = _m()
    reader = csv.DictReader(io.StringIO(csv_text.strip()))
    headers = [h for h in (reader.fieldnames or []) if h is not None]
    if not headers:
        raise HTTPException(400, "CSV file has no header row.")
    col_map = _map_columns(headers, target)
    allowed_dups = set(int(r) for r in (allow_duplicate_rows or []))

    # Load existing records for duplicate detection
    existing_keys: set[Any] = set()
    existing_names_only: set[str] = set()
    if target == "households":
        for r in m.query("SELECT name, phone, email, notes FROM requests WHERE org_id=?", (org_id,)):
            nm = str(r["name"] or "").strip().lower()
            existing_names_only.add(nm)
            zip_match = re.search(r"ZIP:\s*([A-Za-z0-9\s-]{2,15})", str(r.get("notes") or ""))
            z = zip_match.group(1).strip() if zip_match else ""
            existing_keys.add(_household_composite_key(nm, str(r.get("phone") or ""), str(r.get("email") or ""), z))
    elif target == "inventory":
        existing_keys = {str(r["name"]).strip().lower() for r in m.query("SELECT name FROM inventory WHERE org_id=?", (org_id,))}
    elif target == "donors":
        existing_keys = {str(r["name"]).strip().lower() for r in m.query("SELECT name FROM donors WHERE org_id=?", (org_id,))}
    elif target == "contacts":
        try:
            import st_josephs_ops as sj
            sj.ensure_st_josephs_tables()
            existing_keys = {str(r["organization_name"]).strip().lower() for r in m.query("SELECT organization_name FROM sj_contacts WHERE org_id=?", (org_id,))}
        except Exception:
            existing_keys = set()

    parsed: list[dict[str, Any]] = []
    seen_in_file: set[Any] = set()
    seen_names_in_file: set[str] = set()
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
        row_warnings: list[str] = []
        if len(primary_val) < 2:
            row_errors.append(f"Missing {key_field.replace('_', ' ')}")

        if target == "households":
            hh_val, hh_err = _parse_strict_int(rec.get("household", ""), "household size", default=1, min_val=1, max_val=50)
            if hh_err:
                row_errors.append(hh_err)
            else:
                rec["household"] = hh_val
            rec["need"] = rec.get("need") or "Food pantry box"
            if rec.get("zip_code") and not INTL_POSTAL_RE.fullmatch(rec["zip_code"]):
                row_errors.append(f"Invalid postal/ZIP code '{rec['zip_code']}'")
        elif target == "inventory":
            q_val, q_err = _parse_strict_int(rec.get("quantity", ""), "quantity", default=0, min_val=0, max_val=1_000_000)
            if q_err:
                row_errors.append(q_err)
            else:
                rec["quantity"] = q_val
            r_val, r_err = _parse_strict_int(rec.get("reorder_at", ""), "reorder level", default=10, min_val=0, max_val=1_000_000)
            if r_err:
                row_errors.append(r_err)
            else:
                rec["reorder_at"] = r_val
            rec["category"] = rec.get("category") or "Food"
            rec["unit"] = rec.get("unit") or "items"
            rec["location"] = rec.get("location") or "Pantry"
        elif target == "donors":
            rec["donor_type"] = rec.get("donor_type") or "Individual"
            amt_val, amt_err = _parse_strict_amount(rec.get("amount", ""))
            if amt_err:
                row_errors.append(amt_err)
            else:
                rec["amount"] = amt_val
        elif target == "contacts":
            rec["category"] = rec.get("category") or "partner"

        norm_name = primary_val.lower()
        is_dup = False
        if target == "households":
            comp_key = _household_composite_key(norm_name, rec.get("phone", ""), rec.get("email", ""), rec.get("zip_code", ""))
            if comp_key[0]:
                # Exact match on composite key (name + contact/postal), OR both lack contact/postal
                if comp_key in existing_keys or comp_key in seen_in_file:
                    is_dup = True
                elif norm_name in existing_names_only or norm_name in seen_names_in_file:
                    # Same name but distinct phone/email/postal -> legitimate same-name household allowed with warning
                    row_warnings.append("Same household name with different contact/postal info — verify not a duplicate.")
                seen_in_file.add(comp_key)
                seen_names_in_file.add(norm_name)
        else:
            if norm_name and (norm_name in existing_keys or norm_name in seen_in_file):
                is_dup = True
            if norm_name:
                seen_in_file.add(norm_name)

        if row_errors:
            invalid_count += 1
            status = "invalid"
        elif is_dup and idx not in allowed_dups:
            duplicate_count += 1
            status = "duplicate"
        else:
            if is_dup and idx in allowed_dups:
                row_warnings.append("Duplicate exception explicitly approved by Administrator.")
            valid_count += 1
            status = "ready"

        parsed.append({"row": idx, "status": status, "errors": row_errors, "warnings": row_warnings, "data": rec})
        if len(parsed) >= 500:
            break

    return {
        "target": target,
        "preview_token": _preview_token(org_id, target, csv_text),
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
    _, org_id, _ = _require_admin(request)
    res = _parse_rows(payload.target, payload.csv_text, org_id, payload.allow_duplicate_rows)
    res.pop("all_rows", None)
    return res


@router.post("/commit")
def commit_csv_import(payload: ImportRequest, request: Request):
    m = _m()
    user, org_id, actor = _require_admin(request)
    expected_token = _preview_token(org_id, payload.target, payload.csv_text)
    if payload.preview_token and payload.preview_token.strip() != expected_token:
        raise HTTPException(409, "CSV content changed since preview. Re-run preview before committing.")
    parsed = _parse_rows(payload.target, payload.csv_text, org_id, payload.allow_duplicate_rows)
    now = m.stamp()
    today_str = now[:10]
    imported = 0
    skipped_duplicates = 0
    skipped_invalid = 0
    imported_ids: list[int] = []
    batch_id = f"IMP-{secrets.token_hex(6).upper()}"

    if payload.target == "contacts":
        import st_josephs_ops as sj
        sj.ensure_st_josephs_tables()

    with m.connect() as c:
        _ensure_import_batches_table(c)
        for item in parsed["all_rows"]:
            if item["status"] == "invalid":
                skipped_invalid += 1
                continue
            if item["status"] == "duplicate" and payload.skip_duplicates:
                skipped_duplicates += 1
                continue
            d = item["data"]
            if payload.target == "households":
                ref = f"HL-IMP-{secrets.token_hex(3).upper()}"
                note_parts = [d.get("notes", "")]
                if d.get("county"):
                    note_parts.append(f"County: {d['county']}")
                if d.get("zip_code"):
                    note_parts.append(f"ZIP: {d['zip_code']}")
                notes_str = " · ".join(p for p in note_parts if p)
                row = c.execute(
                    """INSERT INTO requests(ref,name,phone,email,household,need,urgency,notes,status,created_at,updated_at,org_id)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?) RETURNING id""",
                    (ref, d["name"], d.get("phone", ""), d.get("email", ""), int(d.get("household", 1)), d.get("need", "Food pantry box"), "Standard", notes_str, "New", now, now, org_id),
                ).fetchone()
                if row:
                    imported_ids.append(int(row["id"]))
                imported += 1
            elif payload.target == "inventory":
                row = c.execute(
                    """INSERT INTO inventory(name,category,quantity,unit,reorder_at,location,updated_at,org_id)
                       VALUES(?,?,?,?,?,?,?,?) RETURNING id""",
                    (d["name"], d.get("category", "Food"), int(d.get("quantity", 0)), d.get("unit", "items"), int(d.get("reorder_at", 10)), d.get("location", "Pantry"), now, org_id),
                ).fetchone()
                if row:
                    imported_ids.append(int(row["id"]))
                imported += 1
            elif payload.target == "donors":
                row = c.execute(
                    """INSERT INTO donors(name,donor_type,email,phone,contribution,amount,last_gift,notes,org_id)
                       VALUES(?,?,?,?,?,?,?,?,?) RETURNING id""",
                    (d["name"], d.get("donor_type", "Individual"), d.get("email", ""), d.get("phone", ""), d.get("contribution", ""), float(d.get("amount", 0)), today_str, "Imported from CSV", org_id),
                ).fetchone()
                if row:
                    imported_ids.append(int(row["id"]))
                imported += 1
            elif payload.target == "contacts":
                row = c.execute(
                    """INSERT INTO sj_contacts(org_id,organization_name,contact_name,contact_position,email,phone,address,website,category,notes,preferred_contact_method,active,created_at,updated_at)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?) RETURNING id""",
                    (org_id, d["organization_name"], d.get("contact_name", ""), d.get("contact_position", ""), d.get("email", ""), d.get("phone", ""), "", "", d.get("category", "partner"), d.get("notes", ""), "email", 1, now, now),
                ).fetchone()
                if row:
                    imported_ids.append(int(row["id"]))
                imported += 1
        batches_ready = True
        if getattr(m, "DATABASE_URL", ""):
            batches_ready = bool(
                c.execute("SELECT to_regclass('public.csv_import_batches') IS NOT NULL AS ready").fetchone()["ready"]
            )
        if batches_ready:
            c.execute(
                """INSERT INTO csv_import_batches(id,org_id,target,preview_token,imported_ids_json,imported_count,actor,created_at)
                   VALUES(?,?,?,?,?,?,?,?)""",
                (batch_id, org_id, payload.target, expected_token, json.dumps(imported_ids), imported, actor, now),
            )
        m.append_audit_event(
            c,
            (user or {}).get("uid") or (user or {}).get("id"),
            "CSV_IMPORT_COMMITTED",
            f"batch_id={batch_id}; target={payload.target}; imported={imported}; skipped_duplicates={skipped_duplicates}; skipped_invalid={skipped_invalid}",
            now,
            org_id,
        )

    return {
        "ok": True,
        "batch_id": batch_id,
        "preview_token": expected_token,
        "target": payload.target,
        "imported": imported,
        "skipped_duplicates": skipped_duplicates,
        "skipped_invalid": skipped_invalid,
    }


@router.post("/rollback/{batch_id}")
def rollback_csv_import(batch_id: str, request: Request):
    m = _m()
    user, org_id, actor = _require_admin(request)
    now = m.stamp()
    table_map = {
        "households": "requests",
        "inventory": "inventory",
        "donors": "donors",
        "contacts": "sj_contacts",
    }
    with m.connect() as c:
        _ensure_import_batches_table(c)
        batch = c.execute(
            "SELECT * FROM csv_import_batches WHERE id=? AND org_id=?",
            (batch_id, org_id),
        ).fetchone()
        if not batch:
            raise HTTPException(404, "Import batch not found.")
        if batch["rolled_back_at"]:
            raise HTTPException(409, "This import batch has already been rolled back.")
        target = str(batch["target"])
        tbl = table_map.get(target)
        if not tbl:
            raise HTTPException(400, "Unsupported import target for rollback.")
        ids = json.loads(batch["imported_ids_json"] or "[]")
        deleted = 0
        for rec_id in ids:
            res = c.execute(f"DELETE FROM {tbl} WHERE id=? AND org_id=?", (int(rec_id), org_id))
            deleted += int(res.rowcount or 0)
        c.execute(
            "UPDATE csv_import_batches SET rolled_back_at=?, rolled_back_by=? WHERE id=? AND org_id=?",
            (now, actor, batch_id, org_id),
        )
        m.append_audit_event(
            c,
            (user or {}).get("uid") or (user or {}).get("id"),
            "CSV_IMPORT_ROLLED_BACK",
            f"batch_id={batch_id}; target={target}; deleted={deleted}",
            now,
            org_id,
        )
    return {"ok": True, "batch_id": batch_id, "target": target, "rolled_back_count": deleted}
