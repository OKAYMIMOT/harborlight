"""Populate and verify a running Harborlight Live Demo with the canonical
zero-duplicate St. Joseph's Food Pantry (Big Bear) walkthrough replica:
- 200 unique fictional households (General Household Bags only)
- 12 unique fictional volunteers & staff + 5 shifts with assignments
- Realistic St. Joseph's inventory, expiration lots, and Bag Station batch
- 8 Big Bear donors & community contacts, $2,500 budget + 4 expenses,
  4 home deliveries, 3 holiday campaigns, and 4 pantry needs
- 2-role test accounts (Admin & Volunteer)
"""
from __future__ import annotations

import sys
import httpx

BASE_URL = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"


def main() -> None:
    c = httpx.Client(base_url=BASE_URL, timeout=30.0, headers={"Origin": BASE_URL}, trust_env=False)
    # Triggering /api/auth/demo-login automatically runs seed_st_josephs_demo_replica()
    r = c.post("/api/auth/demo-login", json={})
    r.raise_for_status()
    me = c.get("/api/auth/me").json()
    csrf = me["csrf_token"]
    h = {"X-CSRF-Token": csrf}

    # Ensure Volunteer test account exists (2-role model: Admin + Volunteer)
    c.post(
        "/api/admin/users",
        headers=h,
        json={"email": "volunteer@harborlight.local", "password": "Volunteer-2026!", "role": "staff"},
    )
    c.post(
        "/api/st-josephs/roles",
        headers=h,
        json={"user_email": "volunteer@harborlight.local", "role": "intake_staff"},
    )

    reqs = c.get("/api/requests").json()
    people = c.get("/api/people").json()
    inv = c.get("/api/inventory").json()

    req_names = [str(x.get("name") or "").strip().lower() for x in reqs]
    req_phones = [str(x.get("phone") or "").strip() for x in reqs if x.get("phone")]
    req_emails = [str(x.get("email") or "").strip().lower() for x in reqs if x.get("email")]
    vol_names = [str(x.get("name") or "").strip().lower() for x in people]
    inv_names = [str(x.get("name") or "").strip().lower() for x in inv]

    assert len(req_names) == len(set(req_names)), "Duplicate household names detected!"
    assert len(req_phones) == len(set(req_phones)), "Duplicate household phones detected!"
    assert len(req_emails) == len(set(req_emails)), "Duplicate household emails detected!"
    assert len(vol_names) == len(set(vol_names)), "Duplicate volunteer names detected!"
    assert len(inv_names) == len(set(inv_names)), "Duplicate inventory item names detected!"
    assert set(req_names).isdisjoint(set(vol_names)), "Overlap between household and volunteer names!"

    total_people_served = sum(int(x.get("household") or 1) for x in reqs)
    print(
        f"DEMO_SEED_VERIFIED: households={len(reqs)}, individuals={total_people_served}, "
        f"volunteers={len(people)}, inventory_items={len(inv)}, duplicates=0",
        flush=True,
    )


if __name__ == "__main__":
    main()
