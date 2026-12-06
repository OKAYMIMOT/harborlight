"""External provider directory and referral lifecycle for Harborlight.

All records are organization-scoped. Referrals are manually coordinated:
Harborlight does not transmit beneficiary information to providers or claim
that a referral was received without staff verification.
"""
from datetime import date
from fastapi import APIRouter, HTTPException, Request

from main import AUTH_DISABLED, DEFAULT_ORG_ID, _current_org_id, connect, one, query, run, stamp, _record_fulfillment_event, _normalize_email_recipient, _recipient_hash

router = APIRouter()


def _actor(request):
    return (getattr(request.state, "user", None) or {}).get("email", "local-development")


def _org_id():
    return _current_org_id.get() or DEFAULT_ORG_ID


def _clean(payload, key, limit, required=False):
    value = str(payload.get(key, "") or "").strip()
    if required and not value:
        raise HTTPException(400, f"{key.replace('_', ' ').capitalize()} is required.")
    if len(value) > limit:
        raise HTTPException(400, f"{key.replace('_', ' ').capitalize()} must be {limit} characters or fewer.")
    return value


@router.get("/api/providers")
def list_providers(active_only: bool = False):
    where = "WHERE active=1" if active_only else ""
    return query("SELECT * FROM providers " + where + " ORDER BY name")


@router.post("/api/providers")
def create_provider(payload: dict, request: Request):
    name = _clean(payload, "name", 160, True)
    services = _clean(payload, "services", 1000, True)
    values = (
        name, _clean(payload, "contact_name", 160), _clean(payload, "contact_email", 254),
        _clean(payload, "phone", 80), _clean(payload, "website", 500), services,
        _clean(payload, "service_areas", 1000), _clean(payload, "eligibility", 2000),
        _clean(payload, "referral_instructions", 2000), stamp(), stamp(), _org_id()
    )
    with connect() as c:
        row = c.execute(
            """INSERT INTO providers(name,contact_name,contact_email,phone,website,services,
               service_areas,eligibility,referral_instructions,created_at,updated_at,org_id)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?) RETURNING id""", values
        ).fetchone()
        provider_id = row["id"]
    return one("SELECT * FROM providers WHERE id=?", (provider_id,))


@router.patch("/api/providers/{provider_id}")
def update_provider(provider_id: int, payload: dict):
    allowed = {"name": 160, "contact_name": 160, "contact_email": 254, "phone": 80,
               "website": 500, "services": 1000, "service_areas": 1000,
               "eligibility": 2000, "referral_instructions": 2000}
    changes = {}
    for key, limit in allowed.items():
        if key in payload:
            changes[key] = _clean(payload, key, limit, key in ("name", "services"))
    if "active" in payload:
        if not isinstance(payload["active"], bool):
            raise HTTPException(400, "active must be a boolean.")
        changes["active"] = int(payload["active"])
    if not changes:
        raise HTTPException(400, "No provider fields supplied.")
    if not one("SELECT id FROM providers WHERE id=?", (provider_id,)):
        raise HTTPException(404, "Provider not found.")
    changes["updated_at"] = stamp()
    with connect() as c:
        c.execute("UPDATE providers SET " + ",".join(k + "=?" for k in changes) + " WHERE id=?",
                  (*changes.values(), provider_id))
    return one("SELECT * FROM providers WHERE id=?", (provider_id,))


@router.get("/api/providers/match/{request_id}")
def match_providers(request_id: int):
    case = one("SELECT id,need,urgency,status FROM requests WHERE id=?", (request_id,))
    if not case:
        raise HTTPException(404, "Assistance request not found.")
    terms = {part for part in case["need"].lower().replace("/", " ").replace("-", " ").split() if len(part) > 2}
    candidates = query("SELECT * FROM providers WHERE active=1 ORDER BY name")
    ranked = []
    for provider in candidates:
        service_terms = {part for part in provider["services"].lower().replace("/", " ").replace("-", " ").split() if len(part) > 2}
        overlap = sorted(terms & service_terms)
        if overlap:
            ranked.append({"provider": provider, "matched_terms": overlap, "match_basis": "keyword overlap only"})
    ranked.sort(key=lambda item: (-len(item["matched_terms"]), item["provider"]["name"].lower()))
    return {"request_id": request_id, "need": case["need"], "matches": ranked,
            "limitations": "Suggestions are keyword-based, not eligibility decisions. Staff must verify service area, eligibility, availability, current contact details, and suitability before referral."}


@router.get("/api/requests/{request_id}/referrals")
def list_request_referrals(request_id: int):
    if not one("SELECT id FROM requests WHERE id=?", (request_id,)):
        raise HTTPException(404, "Assistance request not found.")
    return query("""SELECT r.*,p.name provider_name,p.contact_email provider_email,p.phone provider_phone
                    FROM referrals r JOIN providers p ON p.id=r.provider_id
                    WHERE r.request_id=? ORDER BY r.id DESC""", (request_id,))


@router.post("/api/requests/{request_id}/referrals")
def create_referral(request_id: int, payload: dict, request: Request):
    try:
        provider_id = int(payload.get("provider_id"))
    except (TypeError, ValueError):
        raise HTTPException(400, "A valid provider_id is required.")
    follow_up = _clean(payload, "follow_up_at", 10)
    if follow_up:
        try:
            date.fromisoformat(follow_up)
        except ValueError:
            raise HTTPException(400, "follow_up_at must use YYYY-MM-DD.")
    notes = _clean(payload, "notes", 2000)
    actor, org = _actor(request), _org_id()
    with connect() as c:
        case = c.execute("SELECT id,ref,status FROM requests WHERE id=?", (request_id,)).fetchone()
        if not case:
            raise HTTPException(404, "Assistance request not found.")
        if case["status"] in ("Fulfilled", "Cancelled"):
            raise HTTPException(409, "Closed requests cannot receive new referrals.")
        provider = c.execute("SELECT id,name,active FROM providers WHERE id=?", (provider_id,)).fetchone()
        if not provider or not provider["active"]:
            raise HTTPException(400, "Choose an active provider.")
        row = c.execute(
            """INSERT INTO referrals(request_id,provider_id,status,follow_up_at,notes,created_by,
               created_at,updated_at,org_id) VALUES(?,?,'Draft',?,?,?,?,?,?) RETURNING id""",
            (request_id, provider_id, follow_up, notes, actor, stamp(), stamp(), org)
        ).fetchone()
        referral_id = row["id"]
        _record_fulfillment_event(c, request_id, "External referral drafted",
            f"Referral {referral_id} prepared for provider {provider['name']}.", actor, org)
    return one("SELECT * FROM referrals WHERE id=?", (referral_id,))


@router.patch("/api/referrals/{referral_id}")
def update_referral(referral_id: int, payload: dict, request: Request):
    allowed = {"Draft": {"Sent", "Cancelled"}, "Sent": {"Accepted", "Declined", "Cancelled"},
               "Accepted": {"Completed", "Cancelled"}, "Declined": set(),
               "Completed": set(), "Cancelled": set()}
    actor, org = _actor(request), _org_id()
    with connect() as c:
        current = c.execute(
            """SELECT r.*,p.name provider_name FROM referrals r
               JOIN providers p ON p.id=r.provider_id WHERE r.id=?""", (referral_id,)
        ).fetchone()
        if not current:
            raise HTTPException(404, "Referral not found.")
        changes = {}
        for key, limit in (("notes", 2000), ("outcome_note", 2000)):
            if key in payload:
                changes[key] = _clean(payload, key, limit)
        if "follow_up_at" in payload:
            value = _clean(payload, "follow_up_at", 10)
            if value:
                try:
                    date.fromisoformat(value)
                except ValueError:
                    raise HTTPException(400, "follow_up_at must use YYYY-MM-DD.")
            changes["follow_up_at"] = value
        if "status" in payload:
            target = str(payload["status"]).strip()
            if target not in allowed or target not in allowed[current["status"]]:
                raise HTTPException(409, f"Referral cannot move from {current['status']} to {target}.")
            if target == "Sent":
                method = _clean(payload, "referral_method", 40, True)
                if method not in ("Phone", "Email", "Portal", "In person", "Other"):
                    raise HTTPException(400, "Choose a supported referral_method.")
                changes["referral_method"] = method
                changes["sent_at"] = stamp()
            if target in ("Accepted", "Declined"):
                changes["responded_at"] = stamp()
            if target == "Completed":
                verified = payload.get("assistance_verified")
                outcome = _clean(payload, "outcome_note", 2000, True)
                if verified is not True:
                    raise HTTPException(400, "Confirm assistance was received before completing the referral.")
                changes["outcome_note"] = outcome
                changes["completed_at"] = stamp()
            changes["status"] = target
        if not changes:
            raise HTTPException(400, "No referral updates supplied.")
        changes["updated_at"] = stamp()
        c.execute("UPDATE referrals SET " + ",".join(k + "=?" for k in changes) + " WHERE id=?",
                  (*changes.values(), referral_id))
        if "status" in changes:
            note = f"Referral {referral_id} with {current['provider_name']}: {changes['status']}."
            if changes["status"] == "Completed":
                note += " Staff verified assistance receipt: " + changes["outcome_note"]
            _record_fulfillment_event(c, current["request_id"], "External referral " + changes["status"].lower(),
                                      note, actor, org)
    return one("SELECT * FROM referrals WHERE id=?", (referral_id,))


@router.get("/api/referrals/follow-ups/overdue")
def overdue_referral_followups():
    today = date.today().isoformat()
    return query("""SELECT r.id referral_id,r.request_id,q.ref,p.name provider_name,r.status,
                    r.follow_up_at,r.notes FROM referrals r
                    JOIN requests q ON q.id=r.request_id JOIN providers p ON p.id=r.provider_id
                    WHERE r.status IN ('Sent','Accepted') AND r.follow_up_at<>'' AND r.follow_up_at<?
                    ORDER BY r.follow_up_at,r.id""", (today,))


@router.get("/api/provider-followups")
def list_provider_followups(status: str = "open"):
    today = date.today().isoformat()
    if status == "open":
        return query("""SELECT t.*,r.status referral_status,r.request_id,q.ref,p.name provider_name
                        FROM provider_followup_tasks t
                        JOIN referrals r ON r.id=t.referral_id
                        JOIN requests q ON q.id=r.request_id
                        JOIN providers p ON p.id=r.provider_id
                        WHERE t.status='Scheduled'
                        ORDER BY CASE WHEN t.follow_up_at<? THEN 0 ELSE 1 END,t.follow_up_at,t.id""",
                     (today,))
    if status not in ("Scheduled", "Completed", "Cancelled"):
        raise HTTPException(400, "status must be open, Scheduled, Completed, or Cancelled.")
    return query("""SELECT t.*,r.status referral_status,r.request_id,q.ref,p.name provider_name
                    FROM provider_followup_tasks t
                    JOIN referrals r ON r.id=t.referral_id
                    JOIN requests q ON q.id=r.request_id
                    JOIN providers p ON p.id=r.provider_id
                    WHERE t.status=? ORDER BY t.follow_up_at,t.id""", (status,))


@router.post("/api/referrals/{referral_id}/follow-ups")
def create_provider_followup(referral_id: int, payload: dict, request: Request):
    due = _clean(payload, "follow_up_at", 10, True)
    try:
        date.fromisoformat(due)
    except ValueError:
        raise HTTPException(400, "follow_up_at must use YYYY-MM-DD.")
    channel = _clean(payload, "channel", 20, True)
    if channel not in ("Email", "Phone", "Portal", "In person", "Other"):
        raise HTTPException(400, "Choose a supported follow-up channel.")
    notes = _clean(payload, "notes", 1000)
    actor, org = _actor(request), _org_id()
    with connect() as c:
        referral = c.execute(
            """SELECT r.id,r.request_id,r.status,p.name provider_name
               FROM referrals r JOIN providers p ON p.id=r.provider_id WHERE r.id=?""",
            (referral_id,)
        ).fetchone()
        if not referral:
            raise HTTPException(404, "Referral not found.")
        if referral["status"] not in ("Sent", "Accepted"):
            raise HTTPException(409, "Follow-ups can only be scheduled for sent or accepted referrals.")
        row = c.execute(
            """INSERT INTO provider_followup_tasks(referral_id,follow_up_at,channel,status,notes,
               created_by,created_at,org_id) VALUES(?,?,?,'Scheduled',?,?,?,?) RETURNING id""",
            (referral_id, due, channel, notes, actor, stamp(), org)
        ).fetchone()
        task_id = row["id"]
        _record_fulfillment_event(c, referral["request_id"], "Provider follow-up scheduled",
            f"Follow-up {task_id} scheduled with {referral['provider_name']} via {channel} for {due}.",
            actor, org)
    return one("SELECT * FROM provider_followup_tasks WHERE id=?", (task_id,))


@router.patch("/api/provider-followups/{task_id}")
def update_provider_followup(task_id: int, payload: dict, request: Request):
    target = _clean(payload, "status", 20, True)
    if target not in ("Completed", "Cancelled"):
        raise HTTPException(400, "A follow-up can only be marked Completed or Cancelled.")
    outcome = _clean(payload, "outcome", 1000, target == "Completed")
    actor, org = _actor(request), _org_id()
    with connect() as c:
        task = c.execute(
            """SELECT t.*,r.request_id,p.name provider_name FROM provider_followup_tasks t
               JOIN referrals r ON r.id=t.referral_id JOIN providers p ON p.id=r.provider_id
               WHERE t.id=?""", (task_id,)
        ).fetchone()
        if not task:
            raise HTTPException(404, "Follow-up task not found.")
        if task["status"] != "Scheduled":
            raise HTTPException(409, "Only scheduled follow-ups can be updated.")
        c.execute("UPDATE provider_followup_tasks SET status=?,outcome=?,completed_at=? WHERE id=?",
                  (target, outcome, stamp(), task_id))
        _record_fulfillment_event(c, task["request_id"], "Provider follow-up " + target.lower(),
            f"Follow-up {task_id} with {task['provider_name']} marked {target.lower()}. " + outcome,
            actor, org)
    return one("SELECT * FROM provider_followup_tasks WHERE id=?", (task_id,))


@router.post("/api/referrals/{referral_id}/communications/draft")
def draft_provider_communication(referral_id: int, payload: dict, request: Request):
    """Create a human-reviewed provider email draft; never sends automatically."""
    actor, org = _actor(request), _org_id()
    with connect() as c:
        referral = c.execute(
            """SELECT r.id,r.request_id,r.status,p.name provider_name,p.contact_email
               FROM referrals r JOIN providers p ON p.id=r.provider_id WHERE r.id=?""",
            (referral_id,)
        ).fetchone()
        if not referral:
            raise HTTPException(404, "Referral not found.")
        if referral["status"] not in ("Sent", "Accepted"):
            raise HTTPException(409, "Provider follow-up drafts require a sent or accepted referral.")
        address = _normalize_email_recipient(referral["contact_email"])
        subject = "Follow-up regarding a referral"
        body = (
            f"Hello {referral['provider_name']} team,\n\n"
            "We are following up regarding a referral previously sent to your organization. "
            "Please use the established referral channel to confirm receipt and provide a status update.\n\n"
            "For privacy, this message intentionally excludes beneficiary names, contact details, "
            "and case-specific personal information. Please do not reply with sensitive information "
            "unless an approved secure channel is in place.\n\n"
            "Regards,\nHarborlight Team"
        )
        message_row = c.execute(
            "INSERT INTO messages(kind,recipient,subject,body,status,created_at,org_id) VALUES(?,?,?,?,?,?,?) RETURNING id",
            ("email", address, subject, body, "Draft", stamp(), org)
        ).fetchone()
        message_id = message_row["id"]
        digest = _recipient_hash("email", address)
        c.execute(
            """INSERT INTO provider_communication_logs(referral_id,message_id,recipient_hash,
               created_by,created_at,org_id) VALUES(?,?,?,?,?,?)""",
            (referral_id, message_id, digest, actor, stamp(), org)
        )
        _record_fulfillment_event(c, referral["request_id"], "Provider communication draft created",
            f"An email draft was prepared for {referral['provider_name']}; it requires consent verification, approval, and manual sending.",
            actor, org)
    return {"ok": True, "message_id": message_id, "status": "Draft",
            "recipient": address, "requires_consent_and_approval": True,
            "message": "Draft created only. It was not sent."}


@router.get("/api/referrals/{referral_id}/communications")
def list_provider_communications(referral_id: int):
    if not one("SELECT id FROM referrals WHERE id=?", (referral_id,)):
        raise HTTPException(404, "Referral not found.")
    return query(
        """SELECT l.id,l.referral_id,l.message_id,l.created_by,l.created_at,
                  m.status message_status,
                  (SELECT d.status FROM message_delivery_attempts d WHERE d.message_id=m.id ORDER BY d.id DESC LIMIT 1) delivery_status
           FROM provider_communication_logs l JOIN messages m ON m.id=l.message_id
           WHERE l.referral_id=? ORDER BY l.id DESC""", (referral_id,)
    )
