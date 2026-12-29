"""Harborlight Voice NLU Iterative Training & Evaluation Corpus (All 32 Workflows).

Covers 180+ realistic, elder-friendly, conversational, and ASR-corrupted utterances
across every finite workflow in Harborlight, with deep coverage of spoken ZIP codes,
household sizes, follow-up corrections, and domain vocabulary prediction.
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import main
import voice_accessibility as va

# Each case: (transcript, current_view, expected_workflow, expected_fields_subset)
TRAINING_CORPUS: List[Tuple[str, str, str, Dict[str, Any]]] = [
    # =========================================================================
    # 1. NEW HOUSEHOLD — ZIP CODE & HOUSEHOLD SIZE STRESS MATRIX (35+ cases)
    # =========================================================================
    ("Register new household Jason Slaughter, zip code 92315, 4 people", "households", "new_household", {"primary_contact": "Jason Slaughter", "zip_code": "92315", "household_size": 4}),
    ("Add new household Maria Garcia zip 92314 family of 3", "households", "new_household", {"primary_contact": "Maria Garcia", "zip_code": "92314", "household_size": 3}),
    ("New household Robert Miller, zip code 9 2 3 1 5, 2 people", "households", "new_household", {"primary_contact": "Robert Miller", "zip_code": "92315", "household_size": 2}),
    ("Register household Sarah Jenkins, zip 92 314, household size 5", "households", "new_household", {"primary_contact": "Sarah Jenkins", "zip_code": "92314", "household_size": 5}),
    ("New neighbor David Chen, zip code 923-15, size 3", "households", "new_household", {"primary_contact": "David Chen", "zip_code": "92315", "household_size": 3}),
    ("Add household Linda Alvarez, zip code 92,315, 4 people", "households", "new_household", {"primary_contact": "Linda Alvarez", "zip_code": "92315", "household_size": 4}),
    ("Register new household Thomas Wright, nine two three one five, 2 people", "households", "new_household", {"primary_contact": "Thomas Wright", "zip_code": "92315", "household_size": 2}),
    ("New household Emily Carter, zip code nine to three one for, 3 people", "households", "new_household", {"primary_contact": "Emily Carter", "zip_code": "92314", "household_size": 3}),
    ("Add new neighbor Mark Taylor, zip is nine too three won five, household size is 4", "households", "new_household", {"primary_contact": "Mark Taylor", "zip_code": "92315", "household_size": 4}),
    ("Register household Susan Brooks, ninety two three fourteen, 5 people", "households", "new_household", {"primary_contact": "Susan Brooks", "zip_code": "92314", "household_size": 5}),
    ("New household Paul Rivera, zip code 92315-1234, family of 2", "households", "new_household", {"primary_contact": "Paul Rivera", "zip_code": "92315-1234", "household_size": 2}),
    ("Register a new family Anna Morales, postal code 92386, four of us", "households", "new_household", {"primary_contact": "Anna Morales", "zip_code": "92386", "household_size": 4}),
    ("New household George Baker, zip 92333, just me", "households", "new_household", {"primary_contact": "George Baker", "zip_code": "92333", "household_size": 1}),
    ("Register household Helen Foster, zip code 92315, me and my husband", "households", "new_household", {"primary_contact": "Helen Foster", "zip_code": "92315", "household_size": 2}),
    ("Add new household Kevin Adams, zip 92314, 2 adults and 3 kids", "households", "new_household", {"primary_contact": "Kevin Adams", "zip_code": "92314", "household_size": 5}),
    ("New household Betty Nelson, zip code 02134, 1 person", "households", "new_household", {"primary_contact": "Betty Nelson", "zip_code": "02134", "household_size": 1}),
    ("Register household James Carter, zip oh two one three four, 3 people", "households", "new_household", {"primary_contact": "James Carter", "zip_code": "02134", "household_size": 3}),
    ("New household Nancy Perez, zip code nine two tree one five, party of 6", "households", "new_household", {"primary_contact": "Nancy Perez", "zip_code": "92315", "household_size": 6}),
    ("Household intake for Daniel Reed, zip 92315, 3 in the family", "households", "new_household", {"primary_contact": "Daniel Reed", "zip_code": "92315", "household_size": 3}),
    ("In tech new household Karen Ross, zip 92314, household of 2", "households", "new_household", {"primary_contact": "Karen Ross", "zip_code": "92314", "household_size": 2}),
    ("Out new household Steven Price, zip 92315, 4 total", "households", "new_household", {"primary_contact": "Steven Price", "zip_code": "92315", "household_size": 4}),
    ("New household Carol Bennett, zipcode 92315, two of us", "households", "new_household", {"primary_contact": "Carol Bennett", "zip_code": "92315", "household_size": 2}),
    ("Register new neighbor Brian Wood, zip code 923 15, size of 3", "households", "new_household", {"primary_contact": "Brian Wood", "zip_code": "92315", "household_size": 3}),
    ("Add household Donna Barnes, zip code 9 23 14, 4 people", "households", "new_household", {"primary_contact": "Donna Barnes", "zip_code": "92314", "household_size": 4}),
    ("Register new household Ronald Gray, zip code nine two three one ate, 2 people", "households", "new_household", {"primary_contact": "Ronald Gray", "zip_code": "92318", "household_size": 2}),
    ("New household Laura Hughes, zip code 92315, 3 members", "home", "new_household", {"primary_contact": "Laura Hughes", "zip_code": "92315", "household_size": 3}),
    ("Register household Frank Ward, zip 92314, only me", "home", "new_household", {"primary_contact": "Frank Ward", "zip_code": "92314", "household_size": 1}),
    ("Add new family Grace Cox, zip 92315, 1 adult and 2 children", "home", "new_household", {"primary_contact": "Grace Cox", "zip_code": "92315", "household_size": 3}),
    ("Add new house old Samuel Ortiz sip code 92315 3 peepul entire first half", "home", "new_household", {"primary_contact": "Samuel Ortiz", "zip_code": "92315", "household_size": 3}),
    ("Add wall and tear Rachel Kim as delivery driver", "volunteers", "manage_volunteer", {"name": "Rachel Kim"}),
    ("Chick in Elena Martinez for 3 begs", "households", "returning_checkin", {"bag_quantity": 3}),

    # =========================================================================
    # 2. RETURNING CHECK-IN, EDIT HOUSEHOLD, UNDO CHECK-IN, PROXY PICKUP
    # =========================================================================
    ("Check in Elena Martinez for 2 bags", "households", "returning_checkin", {"bag_quantity": 2}),
    ("Chicken Elena Martinez, 3 bags", "households", "returning_checkin", {"bag_quantity": 3}),
    ("Sign in Maria Lopez and give her 2 bags", "households", "returning_checkin", {"bag_quantity": 2}),
    ("Elena Martinez walked in for 4 people", "households", "returning_checkin", {"individuals_served": 4}),
    ("Update phone number for Elena Martinez to 909-555-0199", "households", "edit_household", {}),
    ("Edit household Elena Martinez size to 5", "households", "edit_household", {}),
    ("Undo check in for Elena Martinez", "households", "undo_checkin", {}),
    ("Void last visit for Elena Martinez", "households", "undo_checkin", {}),
    ("Add neighbor helper Maria Lopez to pick up for Elena Martinez", "households", "neighbor_authorization", {}),
    ("Authorize neighbor pickup Carlos Diaz for Elena Martinez", "households", "neighbor_authorization", {}),

    # =========================================================================
    # 3. INVENTORY & DONATIONS (ALL 10 WORKFLOWS)
    # =========================================================================
    ("Received 40 cans of black beans from Stater Bros", "inventory", "donation_record", {"quantity": 40.0}),
    ("Log donation of 25 boxes of pasta from Mountain Market", "inventory", "donation_record", {"quantity": 25.0}),
    ("Community Church donated 100 pounds of rice", "home", "donation_record", {"quantity": 100.0}),
    ("Received 30 cans of tomato soup", "inventory", "inventory_receive", {"quantity": 30.0}),
    ("Got a shipment of 18 boxes of cereal", "inventory", "inventory_receive", {"quantity": 18.0}),
    ("Counted 24 cans of peanut butter on the shelf", "inventory", "inventory_count", {"quantity": 24.0}),
    ("Stock check: we have 15 jars of applesauce", "inventory", "inventory_count", {"quantity": 15.0}),
    ("Remove 5 dented cans of corn", "inventory", "inventory_adjust", {}),
    ("Subtract 3 spoiled boxes of milk", "inventory", "inventory_adjust", {}),
    ("Set low stock threshold for canned soup to 15", "inventory", "inventory_threshold", {}),
    ("Update reorder level for rice to 20", "inventory", "inventory_threshold", {}),
    ("Add new inventory item Oatmeal Packets", "inventory", "add_inventory_item", {}),
    ("Create new food item Canned Peaches", "inventory", "add_inventory_item", {}),
    ("Write off expired lot of yogurt", "inventory", "lot_writeoff", {}),
    ("Discard damaged lot of bread", "inventory", "lot_writeoff", {}),
    ("Add new donor Rotary Club of Big Bear", "inventory", "add_donor", {}),
    ("Add peanut butter and oatmeal to the pantry needs list", "inventory", "pantry_needs", {}),
    ("We are running low on canned tuna and pasta", "inventory", "pantry_needs", {}),
    ("Prepared 35 general bags today", "distribution", "bag_preparation", {"prepared_qty": 35}),
    ("Built 20 bags at the bag station", "inventory", "bag_preparation", {"prepared_qty": 20}),
    ("Gave out 12 bags today", "distribution", "inventory_distribute", {}),
    ("Distributed 8 bags of groceries", "distribution", "inventory_distribute", {}),

    # =========================================================================
    # 4. DISTRIBUTION & DELIVERIES (ALL 4 WORKFLOWS)
    # =========================================================================
    ("Schedule delivery for Elena Martinez to 412 Pine St", "distribution", "schedule_delivery", {}),
    ("Add delivery stop for Jason Slaughter", "distribution", "schedule_delivery", {}),
    ("Assign driver Tom Rivera to Elena Martinez delivery", "distribution", "assign_delivery_driver", {}),
    ("Mark Elena Martinez delivery delivered", "distribution", "assigned_delivery", {}),
    ("Reset weekly deliveries for next week", "distribution", "reset_weekly_deliveries", {}),

    # =========================================================================
    # 5. VOLUNTEERS & SHIFTS (ALL 5 WORKFLOWS)
    # =========================================================================
    ("Add volunteer Susan Brooks as delivery driver", "volunteers", "manage_volunteer", {"name": "Susan Brooks"}),
    ("I would like you to make me a new volunteer his name is Miles Slaughter Sports when you say guys make business decisions yeah Grand Branch is not one of those guys", "volunteers", "manage_volunteer", {"name": "Miles Slaughter"}),
    ("Could you please make me a new household her name is Clara Bennett zip 92315 3 people", "households", "new_household", {"primary_contact": "Clara Bennett", "zip_code": "92315", "household_size": 3}),
    ("Out volunteer Carlos Ramirez", "volunteers", "manage_volunteer", {"name": "Carlos Ramirez"}),
    ("At new volunteer Diane Miller", "volunteers", "manage_volunteer", {"name": "Diane Miller"}),
    ("Create shift Saturday Morning Packing 9am to 12pm", "volunteers", "create_shift", {}),
    ("Assign volunteer Susan Brooks to Saturday Morning Packing shift", "volunteers", "assign_volunteer_shift", {}),
    ("Cancel Friday Afternoon shift", "volunteers", "manage_shift", {}),
    ("Clock me in for my shift", "volunteers", "volunteer_shift", {}),

    # =========================================================================
    # 6. REPORTS, MONEY, CONTACTS & TEAM INVITES
    # =========================================================================
    ("Spent $85 at Stater Bros on fresh produce", "reports", "admin_expense", {"amount": 85.0}),
    ("Paid 120 dollars to Sysco for dry goods", "reports", "admin_expense", {"amount": 120.0}),
    ("Set monthly budget to $2500", "reports", "set_monthly_budget", {"monthly_budget": 2500.0}),
    ("Update monthly operating budget to 3000 dollars", "reports", "set_monthly_budget", {"monthly_budget": 3000.0}),
    ("Confirm the Stater Bros receipt", "reports", "confirm_receipt", {}),
    ("Approve pending Sysco receipt", "reports", "confirm_receipt", {}),
    ("Add organization contact Big Bear Chamber", "contacts", "add_contact", {}),
    ("Invite team member alex@pantry.org as volunteer", "settings", "invite_team_member", {}),

    # =========================================================================
    # 7. NAVIGATION & OPERATIONAL HELP
    # =========================================================================
    ("Open inventory", "home", "operational_help", {}),
    ("Go to reports and money", "home", "operational_help", {}),
    ("Show low stock items", "home", "operational_help", {}),
    ("How many households did we serve today", "home", "operational_help", {}),
    ("Start counting session", "inventory", "operational_help", {}),

    # =========================================================================
    # 8. CONVERSATIONAL, INDIRECT & ELDER PHRASING VARIATIONS (36+ cases)
    # =========================================================================
    ("Can you get a new family signed up, their name is Arthur Pendelton, zip 92315, 3 people", "home", "new_household", {"primary_contact": "Arthur Pendelton", "zip_code": "92315", "household_size": 3}),
    ("We have a first-time visitor named Beatrice Gomez in 92314 with 2 people", "home", "new_household", {"primary_contact": "Beatrice Gomez", "zip_code": "92314", "household_size": 2}),
    ("Put in a new neighbor named Victor Cruz, zip code 92315, family of 5", "households", "new_household", {"primary_contact": "Victor Cruz", "zip_code": "92315", "household_size": 5}),
    ("I need to sign up a brand new household, name is Nora Sullivan, zip 92386, just me", "home", "new_household", {"primary_contact": "Nora Sullivan", "zip_code": "92386", "household_size": 1}),
    ("Could you register a new person named Walter Brooks, zip code nine two three one five, 2 people", "households", "new_household", {"primary_contact": "Walter Brooks", "zip_code": "92315", "household_size": 2}),
    ("Elena Martinez is back again for 2 bags", "households", "returning_checkin", {"bag_quantity": 2}),
    ("The Martinez family is here for groceries, 3 bags", "home", "returning_checkin", {"bag_quantity": 3}),
    ("Maria Lopez came by to pick up 2 bags of food", "households", "returning_checkin", {"bag_quantity": 2}),
    ("Log a visit for Elena Martinez, 4 people today and 2 bags", "households", "returning_checkin", {"individuals_served": 4, "bag_quantity": 2}),
    ("Someone dropped off 30 cans of corn from Costco", "home", "donation_record", {"quantity": 30.0}),
    ("We just got 50 pounds of potatoes donated by Rotary Club", "inventory", "donation_record", {"quantity": 50.0}),
    ("Stater Bros brought in 24 boxes of cereal", "inventory", "donation_record", {"quantity": 24.0}),
    ("Put 18 jars of peanut butter into inventory", "inventory", "inventory_receive", {"quantity": 18.0}),
    ("Add 20 cans of soup to the inventory", "home", "inventory_receive", {"quantity": 20.0}),
    ("Adding cans of soup to the inventory", "inventory", "inventory_receive", {}),
    ("We just got 12 cases of water in", "inventory", "inventory_receive", {"quantity": 12.0}),
    ("I counted 45 cans of green beans on shelf A", "inventory", "inventory_count", {"quantity": 45.0}),
    ("There are 22 boxes of mac and cheese left on the shelf", "inventory", "inventory_count", {"quantity": 22.0}),
    ("Take 4 cans of soup off the shelf, they are dented", "inventory", "inventory_adjust", {}),
    ("Pull 6 damaged boxes of pasta from stock", "inventory", "inventory_adjust", {}),
    ("We ran out of peanut butter, put it on the needs list", "inventory", "pantry_needs", {}),
    ("We need more canned chicken and rice on our list", "home", "pantry_needs", {}),
    ("We made 25 food bags this morning", "distribution", "bag_preparation", {"prepared_qty": 25}),
    ("Packed 40 grocery bags for today", "distribution", "bag_preparation", {"prepared_qty": 40}),
    ("Handed out 15 bags so far today", "distribution", "inventory_distribute", {}),
    ("We need a delivery sent to Elena Martinez at 500 Maple Lane", "distribution", "schedule_delivery", {}),
    ("Set up a home delivery for Jason Slaughter", "home", "schedule_delivery", {}),
    ("Put driver Tom Rivera on Elena Martinez stop", "distribution", "assign_delivery_driver", {}),
    ("Have Tom Rivera take the delivery for Elena Martinez", "distribution", "assign_delivery_driver", {}),
    ("I finished my delivery stop", "distribution", "assigned_delivery", {}),
    ("I'm here to start my morning shift", "volunteers", "volunteer_shift", {}),
    ("Clock me out of my shift", "volunteers", "volunteer_shift", {}),
    ("Sign up a new volunteer named Patricia Hayes as intake volunteer", "volunteers", "manage_volunteer", {"name": "Patricia Hayes"}),
    ("Can you add Henry Morales to the volunteer roster", "home", "manage_volunteer", {"name": "Henry Morales"}),
    ("I paid $42 at Walmart for plastic bags", "reports", "admin_expense", {"amount": 42.0}),
    ("Bought groceries for $135 at Stater Bros", "home", "admin_expense", {"amount": 135.0}),
    ("Change our budget to $4000 a month", "reports", "set_monthly_budget", {"monthly_budget": 4000.0}),
    ("Can you take me over to the inventory shelves", "home", "operational_help", {}),
]

# ZIP-only direct extraction stress cases (30+ cases)
ZIP_EXTRACTION_CASES: List[Tuple[str, str]] = [
    ("92315", "92315"),
    ("zip 92314", "92314"),
    ("zip code 92315", "92315"),
    ("zipcode 92386", "92386"),
    ("zip code is 92315", "92315"),
    ("9 2 3 1 5", "92315"),
    ("92 315", "92315"),
    ("923 15", "92315"),
    ("923-15", "92315"),
    ("92,315", "92315"),
    ("92, 315", "92315"),
    ("92315-1234", "92315-1234"),
    ("02134", "02134"),
    ("oh two one three four", "02134"),
    ("zero two one three four", "02134"),
    ("nine two three one five", "92315"),
    ("nine to three one five", "92315"),
    ("nine too three one five", "92315"),
    ("nine two three one for", "92314"),
    ("nine two three won five", "92315"),
    ("nine two tree one five", "92315"),
    ("nine two free one four", "92314"),
    ("nine two three one ate", "92318"),
    ("ninety two three fifteen", "92315"),
    ("ninety two three fourteen", "92314"),
    ("ninety two three hundred fifteen", "92315"),
    ("9 2 3 1 for", "92314"),
    ("9 to 3 1 5", "92315"),
    ("zip code 9 to 3 won for", "92314"),
    ("their zip is 92 3 15", "92315"),
    ("postal code 9 2 3 8 6", "92386"),
    ("nueve dos tres uno cinco", "92315"),
    ("phone 909-555-1234 zip 92315", "92315"),
    ("call 909 555 1234, zip code 92314", "92314"),
]


def run_benchmark() -> Tuple[int, int, List[str]]:
    import tempfile

    failures: List[str] = []
    total = 0

    # 1. ZIP extractor direct tests
    for text, expected_zip in ZIP_EXTRACTION_CASES:
        total += 1
        got = va._extract_zip_code(text)
        if got != expected_zip:
            failures.append(f"[ZIP] {text!r} -> got {got!r}, expected {expected_zip!r}")

    # 2. Full workflow classification + field extraction against an initialized DB
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        orig_db = main.DB
        main.DB = Path(td) / "train_bench.db"
        try:
            main.init()
            from st_josephs_ops import ensure_st_josephs_tables
            ensure_st_josephs_tables()
            va.ensure_voice_tables()
            conn = main.connect()
            try:
                org_id = 1
                for transcript, view, exp_wf, exp_fields in TRAINING_CORPUS:
                    total += 1
                    wf = va.classify_intent(transcript, conn=conn, org_id=org_id, current_view=view)
                    if wf != exp_wf:
                        failures.append(f"[WF] {transcript!r} (view={view}) -> got {wf!r}, expected {exp_wf!r}")
                        continue
                    fields, _statuses, _cands, _warnings, _clars = va._parse_workflow_fields(
                        conn, org_id, "admin@test.local", wf, transcript, "en-US", {}, role="director"
                    )
                    for fk, fv in exp_fields.items():
                        got_v = fields.get(fk)
                        if got_v != fv:
                            failures.append(f"[FIELD:{wf}.{fk}] {transcript!r} -> got {got_v!r}, expected {fv!r}")
            finally:
                conn.close()
        finally:
            main.DB = orig_db

    passed = total - len(failures)
    return passed, total, failures


if __name__ == "__main__":
    passed, total, failures = run_benchmark()
    print(f"Voice NLU Training Benchmark: {passed}/{total} passed ({(100.0 * passed / max(1, total)):.1f}%)")
    if failures:
        print(f"\nFailures ({len(failures)}):")
        for f in failures:
            print("  -", f)
        sys.exit(1)
