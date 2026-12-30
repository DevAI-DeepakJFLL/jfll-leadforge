"""Integration and unit tests for Phase 2 Lead Status Tracker REST API.

Tests:
1. Seeder cold start hydration (14 records from Phase2/Lead_Tracker.xlsx).
2. KPI calculations (total, active, quoted, won, overdue).
3. Single-pass filtering by branch (Mumbai, Gujarat, South India), rep (Edward, Tasneem, Sidhart Ji), and overdue_only.
4. Search across company name, contact, notes, and actions.
5. Create new tracked lead with auto ID and sales rep email resolution.
6. Patch updates (status, feedback notes, follow-up reschedule, reassignment).
7. Append activity / touchpoint timeline logging.
8. Delete lead with 404 verification.
9. RBAC authorization (unauthenticated rejected, Deepak & Tyra accepted, invalid tokens and unauthorized roles rejected).
10. Sorting behavior (by updated_at and next_followup_date).
"""

from datetime import date

import pytest
from fastapi.testclient import TestClient

from src.api.access_control import add_to_allowlist
from src.api.auth import create_token
from src.api.lead_tracker_db import seed_from_excel_if_empty
from src.api.lead_tracker_routes import (
    reset_tracker_cache,
)
from src.api.main import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def clean_tracker_store(request, tmp_path, monkeypatch):
    """Isolate lead tracker storage in a temporary directory for each test run."""
    test_store = tmp_path / "test_lead_tracker.json"
    monkeypatch.setenv("LEAD_TRACKER_PATH", str(test_store))
    reset_tracker_cache()
    # Unless testing unseeded cold-start behavior, seed the test store with the 14 records
    # so filter/KPI/search integration tests have valid baseline fixture data.
    if "unseeded" not in request.node.name and "cold_start" not in request.node.name:
        seed_from_excel_if_empty(db_path=test_store.with_suffix(".db"))
    yield test_store
    reset_tracker_cache()


def _auth_header(
    email: str = "deepak@jfll.com",
    name: str = "Deepak Naidu",
    role: str = "Tech Lead",
) -> dict[str, str]:
    """Generates standard RFC 7519 JWT authorization header with valid user agent."""
    token, _ = create_token({"sub": email, "name": name, "role": role})
    return {"Authorization": f"Bearer {token}", "User-Agent": "Mozilla/5.0"}


# ---------------------------------------------------------------------------
# 1. Cold Start & Seeder Hydration
# ---------------------------------------------------------------------------

def test_cold_start_unseeded_store_serves_zero_records():
    """Verifies that an uninitialized store cold-starts clean with 0 records (no Excel auto-seeding)."""
    headers = _auth_header()
    res = client.get("/api/v1/lead-tracker", headers=headers)
    assert res.status_code == 200
    leads = res.json()
    assert len(leads) == 0
    assert leads == []


def test_unseeded_seed_from_excel_utility_populates_14_records(clean_tracker_store):
    """Verifies that seed_from_excel_if_empty populates 14 records when explicitly invoked."""
    db_file = clean_tracker_store.with_suffix(".db")
    count = seed_from_excel_if_empty(db_path=db_file)
    assert count == 14

    headers = _auth_header()
    res = client.get("/api/v1/lead-tracker", headers=headers)
    assert res.status_code == 200
    leads = res.json()
    assert len(leads) == 14

    company_names = {lead["company_name"] for lead in leads}
    assert "Royal Arc" in company_names
    assert "SIMSON PHARMA LIMITED" in company_names
    assert "CLEARSYNTH LABS LIMITED" in company_names
    assert "Himedia labs" in company_names
    assert "Pooja Foods" in company_names
    assert "MEGA FINE PHARMA PRIVATE LIMITED" in company_names

    # Check that each item has a valid trk_ prefix and history
    for item in leads:
        assert item["id"].startswith("trk_")
        assert len(item["history"]) >= 1


# ---------------------------------------------------------------------------
# 2. Executive KPIs Calculation
# ---------------------------------------------------------------------------

def test_kpis_calculation():
    """Verifies single-pass KPI calculations against the baseline 14 records."""
    headers = _auth_header()
    res = client.get("/api/v1/lead-tracker/kpis", headers=headers)
    assert res.status_code == 200
    kpis = res.json()

    assert kpis["total_leads"] == 14
    assert kpis["active_leads"] == 14  # None in Won or Closed / Lost
    assert kpis["quoted_leads"] == 1   # Royal Arc
    assert kpis["won_leads"] == 0
    assert kpis["overdue_leads"] == 13  # 13 have past follow-up dates (< 2026-11-10); Mega Fine has None


# ---------------------------------------------------------------------------
# 3. Filtering: Branch, Sales Rep, Overdue Only
# ---------------------------------------------------------------------------

def test_filter_by_branch_mumbai_and_gujarat():
    """Filters leads by branch location."""
    headers = _auth_header()

    # Mumbai (10 leads)
    res_mumbai = client.get("/api/v1/lead-tracker?branch=Mumbai", headers=headers)
    assert res_mumbai.status_code == 200
    mumbai_leads = res_mumbai.json()
    assert len(mumbai_leads) == 10
    assert all(l["branch"] == "Mumbai" for l in mumbai_leads)

    # Gujarat (3 leads: Veer Internatinal, Pooja Foods, Kirti Foods)
    res_gujarat = client.get("/api/v1/lead-tracker?branch=Gujarat", headers=headers)
    assert res_gujarat.status_code == 200
    gujarat_leads = res_gujarat.json()
    assert len(gujarat_leads) == 3
    assert all(l["branch"] == "Gujarat" for l in gujarat_leads)
    gujarat_companies = {l["company_name"] for l in gujarat_leads}
    assert "Veer Internatinal" in gujarat_companies
    assert "Pooja Foods" in gujarat_companies
    assert "Kirti Foods" in gujarat_companies

    # South India (1 lead: Sun Bio)
    res_south = client.get("/api/v1/lead-tracker?branch=South%20India", headers=headers)
    assert res_south.status_code == 200
    south_leads = res_south.json()
    assert len(south_leads) == 1
    assert south_leads[0]["company_name"] == "Sun Bio"


def test_filter_by_assigned_sales_rep():
    """Filters leads by assigned sales coordinator."""
    headers = _auth_header()

    # Edward (Royal Arc, CLEARSYNTH LABS LIMITED)
    res_edward = client.get("/api/v1/lead-tracker?assigned_to=Edward", headers=headers)
    assert res_edward.status_code == 200
    edward_leads = res_edward.json()
    assert len(edward_leads) == 2
    assert all("Edward" in l["assigned_to"] for l in edward_leads)

    # Tasneem (VEA IMPEX, Himedia labs)
    res_tasneem = client.get("/api/v1/lead-tracker?assigned_to=Tasneem", headers=headers)
    assert res_tasneem.status_code == 200
    tasneem_leads = res_tasneem.json()
    assert len(tasneem_leads) == 2
    assert all("Tasneem" in l["assigned_to"] for l in tasneem_leads)

    # Sidhart Ji (Veer Internatinal, Pooja Foods, Kirti Foods)
    res_sidhart = client.get("/api/v1/lead-tracker?assigned_to=Sidhart%20Ji", headers=headers)
    assert res_sidhart.status_code == 200
    sidhart_leads = res_sidhart.json()
    assert len(sidhart_leads) == 3
    assert all("Sidhart" in l["assigned_to"] for l in sidhart_leads)


def test_filter_overdue_only():
    """Filters only active leads that have next_followup_date < today."""
    headers = _auth_header()
    res = client.get("/api/v1/lead-tracker?overdue_only=true", headers=headers)
    assert res.status_code == 200
    overdue_leads = res.json()
    assert len(overdue_leads) == 13

    today_str = date.today().isoformat()
    for l in overdue_leads:
        assert l["next_followup_date"] is not None
        assert l["next_followup_date"] < today_str
        assert l["status"] not in ("Won", "Closed / Lost")

    # MEGA FINE PHARMA has next_followup_date = None, so it must not be in overdue results
    overdue_companies = {l["company_name"] for l in overdue_leads}
    assert "MEGA FINE PHARMA PRIVATE LIMITED" not in overdue_companies


def test_search_filtering():
    """Tests free-text search across company name, notes, and actions."""
    headers = _auth_header()

    # Search by company name
    res = client.get("/api/v1/lead-tracker?search=Simson", headers=headers)
    assert res.status_code == 200
    leads = res.json()
    assert len(leads) == 1
    assert "SIMSON PHARMA LIMITED" in leads[0]["company_name"]

    # Search by keyword in feedback notes ("temperature" or "cold")
    res_notes = client.get("/api/v1/lead-tracker?search=temperature", headers=headers)
    assert res_notes.status_code == 200
    notes_leads = res_notes.json()
    assert len(notes_leads) >= 1
    assert any("temperature" in (l.get("feedback_notes") or "").lower() for l in notes_leads)


# ---------------------------------------------------------------------------
# 4. CRUD Operations: Create, Read, Update, Activity Log, Delete
# ---------------------------------------------------------------------------

def test_create_new_tracked_lead():
    """Creates a new lead entry and checks rep email lookup and initial history."""
    headers = _auth_header(name="Tyra Theknath", email="tyra@jfll.com")
    payload = {
        "company_name": "Bharat Serums and Vaccines Ltd",
        "contact_person": "Dr. Rajesh Sharma",
        "contact_phone": "+91 98200 12345",
        "contact_email": "r.sharma@bharatserums.com",
        "branch": "Mumbai",
        "assigned_to": "Edward",
        "assigned_by": "Tyra Theknath",
        "assigned_date": "2026-11-10",
        "status": "Assigned",
        "transport_mode": "Air Freight",
        "routing_type": "Freehand",
        "feedback_notes": "Urgent cold chain requirement (+2C to +8C).",
        "next_followup_date": "2026-11-15",
        "next_action": "Send cold chain rate proposal for BOM to FRA",
    }

    res = client.post("/api/v1/lead-tracker", json=payload, headers=headers)
    assert res.status_code == 201
    lead = res.json()

    assert lead["id"].startswith("trk_")
    assert lead["company_name"] == "Bharat Serums and Vaccines Ltd"
    assert lead["assigned_to"] == "Edward"
    assert lead["assigned_to_email"] == "edward@jfll.com"  # Auto-resolved
    assert lead["transport_mode"] == "Air Freight"
    assert lead["routing_type"] == "Freehand"
    assert len(lead["history"]) == 1
    assert lead["history"][0]["action"] == "Lead Created / Assigned"

    # Verify lead count increases from 14 to 15
    res_list = client.get("/api/v1/lead-tracker", headers=headers)
    assert len(res_list.json()) == 15


def test_update_lead_status_and_feedback():
    """Updates lead attributes and records automatic status transition logs."""
    headers = _auth_header()

    # Get first lead
    res_all = client.get("/api/v1/lead-tracker", headers=headers)
    target_id = res_all.json()[0]["id"]

    update_payload = {
        "status": "Quoted",
        "feedback_notes": "Offered $2.10/kg BOM to DXB on EK. Waiting for customer sign-off.",
        "next_followup_date": "2026-11-18",
    }

    res_patch = client.patch(f"/api/v1/lead-tracker/{target_id}", json=update_payload, headers=headers)
    assert res_patch.status_code == 200
    updated = res_patch.json()

    assert updated["id"] == target_id
    assert updated["status"] == "Quoted"
    assert "Offered $2.10/kg" in updated["feedback_notes"]
    assert updated["next_followup_date"] == "2026-11-18"

    # Verify history entry created
    history_actions = [h["action"] for h in updated["history"]]
    assert "Status Change" in history_actions


def test_reassign_lead():
    """Reassigns a lead to another sales coordinator and checks email resolution and history log."""
    headers = _auth_header()
    res_all = client.get("/api/v1/lead-tracker", headers=headers)
    target_id = res_all.json()[0]["id"]

    res_patch = client.patch(
        f"/api/v1/lead-tracker/{target_id}",
        json={"assigned_to": "Tasneem"},
        headers=headers,
    )
    assert res_patch.status_code == 200
    updated = res_patch.json()
    assert updated["assigned_to"] == "Tasneem"
    assert updated["assigned_to_email"] == "tasneem@jfll.com"

    history_actions = [h["action"] for h in updated["history"]]
    assert "Reassignment" in history_actions


def test_append_tracker_activity_history():
    """Appends an interaction log entry to a lead's chronological timeline."""
    headers = _auth_header(name="Deepak Naidu", email="deepak@jfll.com")
    res_all = client.get("/api/v1/lead-tracker", headers=headers)
    target_id = res_all.json()[0]["id"]
    prev_history_len = len(res_all.json()[0]["history"])

    activity_payload = {
        "action": "Shipper Warehouse Visit",
        "notes": "Met shipping head. Verified pallet dimensions and cold packaging requirements.",
        "status": "Trial Shipment",
        "next_followup_date": "2026-11-20",
    }

    res_act = client.post(
        f"/api/v1/lead-tracker/{target_id}/activity",
        json=activity_payload,
        headers=headers,
    )
    assert res_act.status_code == 200
    updated = res_act.json()

    assert updated["status"] == "Trial Shipment"
    assert updated["next_followup_date"] == "2026-11-20"
    assert len(updated["history"]) == prev_history_len + 1

    latest_entry = updated["history"][-1]
    assert latest_entry["action"] == "Shipper Warehouse Visit"
    assert "pallet dimensions" in latest_entry["notes"]
    assert latest_entry["author_name"] == "Deepak Naidu"
    assert latest_entry["author_email"] == "deepak@jfll.com"


def test_append_activity_syncs_notes_and_status():
    """Verifies that appending an activity to a tracked lead updates item.feedback_notes (trimmed), status, and next_followup_date."""
    headers = _auth_header(name="Deepak Naidu", email="deepak@jfll.com")
    res_all = client.get("/api/v1/lead-tracker", headers=headers)
    target = res_all.json()[0]
    target_id = target["id"]

    activity_payload = {
        "action": "Rate Discussion",
        "notes": "  Discussed Q1 contract rates for export freight.  ",
        "status": "Quoted",
        "next_followup_date": "2026-12-01",
    }

    res_act = client.post(
        f"/api/v1/lead-tracker/{target_id}/activity",
        json=activity_payload,
        headers=headers,
    )
    assert res_act.status_code == 200
    item = res_act.json()

    # feedback_notes must be synced and trimmed
    assert item["feedback_notes"] == "Discussed Q1 contract rates for export freight."
    assert item["status"] == "Quoted"
    assert item["next_followup_date"] == "2026-12-01"

    # Direct fetch from persistence must also reflect the synced feedback_notes
    res_get = client.get(f"/api/v1/lead-tracker/{target_id}", headers=headers)
    assert res_get.status_code == 200
    fetched = res_get.json()
    assert fetched["feedback_notes"] == "Discussed Q1 contract rates for export freight."
    assert fetched["status"] == "Quoted"
    assert fetched["next_followup_date"] == "2026-12-01"


def test_delete_tracked_lead():
    """Deletes a tracked lead and confirms it cannot be retrieved subsequently."""
    headers = _auth_header()
    res_all = client.get("/api/v1/lead-tracker", headers=headers)
    target_id = res_all.json()[0]["id"]

    res_del = client.delete(f"/api/v1/lead-tracker/{target_id}", headers=headers)
    assert res_del.status_code == 200
    assert res_del.json()["success"] is True
    assert res_del.json()["deleted_id"] == target_id

    # 404 on direct fetch
    res_get = client.get(f"/api/v1/lead-tracker/{target_id}", headers=headers)
    assert res_get.status_code == 404

    # Lead count reduced by 1
    res_remaining = client.get("/api/v1/lead-tracker", headers=headers)
    assert len(res_remaining.json()) == 13


def test_lead_not_found_handling():
    """Non-existent lead IDs return 404 for GET, PATCH, POST activity, and DELETE."""
    headers = _auth_header()
    non_existent = "trk_000000000000"

    assert client.get(f"/api/v1/lead-tracker/{non_existent}", headers=headers).status_code == 404
    assert client.patch(f"/api/v1/lead-tracker/{non_existent}", json={"status": "Won"}, headers=headers).status_code == 404
    assert client.post(f"/api/v1/lead-tracker/{non_existent}/activity", json={"action": "Call"}, headers=headers).status_code == 404
    assert client.delete(f"/api/v1/lead-tracker/{non_existent}", headers=headers).status_code == 404


# ---------------------------------------------------------------------------
# 5. Authorization & RBAC Checks
# ---------------------------------------------------------------------------

def test_unauthenticated_requests_rejected():
    """Unauthenticated requests without Authorization header return 401."""
    assert client.get("/api/v1/lead-tracker").status_code == 401
    assert client.get("/api/v1/lead-tracker/kpis").status_code == 401
    assert client.post("/api/v1/lead-tracker", json={"company_name": "Test", "assigned_to": "Edward"}).status_code == 401
    assert client.patch("/api/v1/lead-tracker/trk_123", json={"status": "Won"}).status_code == 401
    assert client.delete("/api/v1/lead-tracker/trk_123").status_code == 401


def test_invalid_bearer_token_rejected():
    """Malformed or invalid Bearer token returns 401."""
    bad_headers = {"Authorization": "Bearer invalid.signed.jwt.token", "User-Agent": "Mozilla/5.0"}
    res = client.get("/api/v1/lead-tracker", headers=bad_headers)
    assert res.status_code == 401


def test_deepak_and_tyra_authorized():
    """Root admins Deepak and Tyra (both email formats) have full access."""
    # Deepak
    h_deepak = _auth_header(email="deepak@jfll.com", name="Deepak Naidu", role="Tech Lead")
    assert client.get("/api/v1/lead-tracker/kpis", headers=h_deepak).status_code == 200

    # Tyra (tyra.theknath@jfll.com)
    h_tyra1 = _auth_header(email="tyra.theknath@jfll.com", name="Tyra Theknath", role="Leadership")
    assert client.get("/api/v1/lead-tracker/kpis", headers=h_tyra1).status_code == 200

    # Tyra alternate (tyra@jfll.com)
    h_tyra2 = _auth_header(email="tyra@jfll.com", name="Tyra Theknath", role="Leadership")
    assert client.get("/api/v1/lead-tracker/kpis", headers=h_tyra2).status_code == 200


def test_unauthorized_role_rejected():
    """User with unauthorized role (e.g. Viewer) is rejected with 403 Forbidden."""
    # Seed viewer user to allowlist so session/email active check passes
    try:
        add_to_allowlist(email="test.viewer@jfll.com", name="Test Viewer", role="Viewer", added_by="system_test")
    except ValueError:
        pass

    h_viewer = _auth_header(email="test.viewer@jfll.com", name="Test Viewer", role="Viewer")
    res = client.get("/api/v1/lead-tracker", headers=h_viewer)
    assert res.status_code == 403
    assert "PERMISSION_DENIED" in res.json()["detail"]


# ---------------------------------------------------------------------------
# 6. Sorting Behavior
# ---------------------------------------------------------------------------

def test_sorting_by_updated_at_and_next_followup_date():
    """Verifies sorting by updated_at descending and next_followup_date ascending."""
    headers = _auth_header()

    # Default sort: updated_at descending
    res_desc = client.get("/api/v1/lead-tracker?sort_by=updated_at&order=desc", headers=headers)
    assert res_desc.status_code == 200
    leads_desc = res_desc.json()
    for i in range(len(leads_desc) - 1):
        assert leads_desc[i]["updated_at"] >= leads_desc[i + 1]["updated_at"]

    # Sort: next_followup_date ascending (None sorts last)
    res_date = client.get("/api/v1/lead-tracker?sort_by=next_followup_date&order=asc", headers=headers)
    assert res_date.status_code == 200
    leads_date = res_date.json()
    # Mega Fine (next_followup_date is None) should be at the end
    assert leads_date[-1]["next_followup_date"] is None


# ---------------------------------------------------------------------------
# 7. Team Collaboration & Sales Representative Permissions
# ---------------------------------------------------------------------------

def test_standard_sales_rep_can_view_leads_and_append_activity():
    """Standard sales rep (e.g. Snehal Birje) can view their own assigned leads and append interaction logs with attribution integrity."""
    h_admin = _auth_header(email="deepak@jfll.com", name="Deepak", role="Root Admin")
    h_rep = _auth_header(
        email="snehal.birje@jfll.com",
        name="Snehal Birje",
        role="Sales Representative",
    )

    # Admin assigns a lead to Snehal
    res_create = client.post(
        "/api/v1/lead-tracker",
        json={"company_name": "Snehal Owned Exports", "assigned_to": "Snehal Birje"},
        headers=h_admin,
    )
    assert res_create.status_code == 201
    lead_id = res_create.json()["id"]

    # 1. Rep can fetch their own assigned leads list
    res = client.get("/api/v1/lead-tracker", headers=h_rep)
    assert res.status_code == 200
    leads = res.json()
    assert any(l["id"] == lead_id for l in leads)

    # 2. Rep can view KPIs and their own lead details
    res_kpis = client.get("/api/v1/lead-tracker/kpis", headers=h_rep)
    assert res_kpis.status_code == 200
    res_detail = client.get(f"/api/v1/lead-tracker/{lead_id}", headers=h_rep)
    assert res_detail.status_code == 200

    # 3. Rep can append activity with audit attribution integrity
    payload = {
        "action": "Client Meeting",
        "notes": "Discussed 20TEU ocean cargo allocation for next month.",
        "status": "Feedback Received",
        "next_followup_date": "2026-12-15",
        # Attempt to spoof attribution:
        "author_email": "spoofed.admin@jfll.com",
        "author_name": "Spoofed Admin",
    }
    res_act = client.post(f"/api/v1/lead-tracker/{lead_id}/activity", json=payload, headers=h_rep)
    assert res_act.status_code == 200
    updated = res_act.json()
    assert updated["status"] == "Feedback Received"
    assert updated["next_followup_date"] == "2026-12-15"
    assert len(updated["history"]) >= 1

    # Verify audit attribution integrity: strictly bound to session identity
    latest_log = updated["history"][-1]
    assert latest_log["author_email"] == "snehal.birje@jfll.com"
    assert latest_log["author_name"] == "Snehal Birje"
    assert latest_log["action"] == "Client Meeting"


def test_standard_sales_rep_cannot_reassign_or_delete_lead():
    """Standard sales reps cannot reassign leads or delete/archive them, but can update operational fields on their own leads."""
    h_admin = _auth_header(email="deepak@jfll.com", name="Deepak", role="Root Admin")
    h_rep = _auth_header(
        email="snehal.birje@jfll.com",
        name="Snehal Birje",
        role="Sales Representative",
    )

    res_create = client.post(
        "/api/v1/lead-tracker",
        json={"company_name": "Snehal Editable Logistics", "assigned_to": "Snehal Birje"},
        headers=h_admin,
    )
    assert res_create.status_code == 201
    lead_id = res_create.json()["id"]
    original_assigned_to = res_create.json()["assigned_to"]

    # 1. Attempt to reassign lead -> 403 Forbidden
    res_reassign = client.patch(
        f"/api/v1/lead-tracker/{lead_id}",
        json={"assigned_to": "Another Sales Coordinator"},
        headers=h_rep,
    )
    assert res_reassign.status_code == 403
    assert "Only administrators can reassign leads" in res_reassign.json()["detail"]

    # 2. Operational updates (status, feedback_notes, next_action) are permitted on own lead
    res_update = client.patch(
        f"/api/v1/lead-tracker/{lead_id}",
        json={"feedback_notes": "Valid update from sales rep", "next_action": "Send updated tariff schedule"},
        headers=h_rep,
    )
    assert res_update.status_code == 200
    assert res_update.json()["feedback_notes"] == "Valid update from sales rep"
    assert res_update.json()["assigned_to"] == original_assigned_to

    # 3. Attempt to delete lead -> 403 Forbidden
    res_del = client.delete(f"/api/v1/lead-tracker/{lead_id}", headers=h_rep)
    assert res_del.status_code == 403
    assert "administrators" in res_del.json()["detail"]


def test_standard_sales_rep_can_create_lead_with_jwt_self_assignment():
    """Salespeople can add new leads directly; ownership & audit email lock to JWT caller while Viewer is denied."""
    h_rep = _auth_header(
        email="snehal.birje@jfll.com",
        name="Snehal Birje",
        role="Commercial",
    )

    res_create = client.post(
        "/api/v1/lead-tracker",
        json={
            "company_name": "Bosphorus Freight Importers",
            "contact_person": "Mehmet Kaya",
            "contact_phone": "+90 532 111 2233",
            "contact_email": "mehmet@bosphorus.tr",
            "branch": "Delhi NCR",
            "lead_source": "Cold Call",
            "transport_mode": "Ocean FCL",
            "routing_type": "Not Specified",
            "status": "Contacted",
            "feedback_notes": "2x40HC monthly Hazira -> Ambarli",
            "next_followup_date": "2026-12-20",
            # Attempted assignment override to peer should be ignored for standard salesperson:
            "assigned_to": "Edward",
        },
        headers=h_rep,
    )
    assert res_create.status_code == 201
    created = res_create.json()
    assert created["company_name"] == "Bosphorus Freight Importers"
    assert created["assigned_to"] == "Snehal Birje"
    assert created["assigned_to_email"] == "snehal.birje@jfll.com"
    assert created["created_by"] == "Snehal Birje"
    assert created["created_by_email"] == "snehal.birje@jfll.com"
    assert created["lead_source"] == "Cold Call"
    assert created["linked_entity_type"] == "custom"
    assert created["history"][0]["author_email"] == "snehal.birje@jfll.com"

    # Viewer cannot create or access check-duplicate
    try:
        add_to_allowlist(email="test.viewer@jfll.com", name="Test Viewer", role="Viewer", added_by="system_test")
    except ValueError:
        pass
    h_viewer = _auth_header(email="test.viewer@jfll.com", name="Test Viewer", role="Viewer")
    res_viewer = client.post("/api/v1/lead-tracker", json={"company_name": "Viewer Fail Co"}, headers=h_viewer)
    assert res_viewer.status_code == 403


def test_duplicate_check_and_assignable_reps_endpoints():
    """Duplicate pre-check surfaces existing company owners and /reps lists active team members."""
    headers = _auth_header(email="snehal.birje@jfll.com", name="Snehal Birje", role="Commercial")

    res_dup = client.get("/api/v1/lead-tracker/check-duplicate?company_name=Royal%20Arc", headers=headers)
    assert res_dup.status_code == 200
    dup_body = res_dup.json()
    assert dup_body["has_duplicates"] is True
    assert any("Royal Arc" in m["company_name"] for m in dup_body["matches"])

    res_none = client.get("/api/v1/lead-tracker/check-duplicate?company_name=NonExistentZZZCorp", headers=headers)
    assert res_none.status_code == 200
    assert res_none.json()["has_duplicates"] is False

    res_reps = client.get("/api/v1/lead-tracker/reps", headers=headers)
    assert res_reps.status_code == 200
    reps = res_reps.json()
    assert len(reps) >= 5
    assert all(r.get("role", "").lower() != "viewer" for r in reps)


def test_lead_tracker_multi_tab_same_device_fingerprint_works_across_all_routes(tmp_path, monkeypatch):
    """Tab 1 remains authorized across all 11 Lead Tracker routes after Tab 2 logs in on the same device."""
    from unittest.mock import patch

    from src.api.access_control import DEFAULT_INITIAL_PASSWORD
    from src.api.session_store import clear_all_sessions

    monkeypatch.setenv("ACCESS_CONTROL_PATH", str(tmp_path / "tracker_tab_access.json"))
    clear_all_sessions()
    fp = "fp-tracker-multi-tab"

    res1 = client.post(
        "/api/v1/auth/login",
        json={"email": "deepak@jfll.com", "password": DEFAULT_INITIAL_PASSWORD},
        headers={"User-Agent": "Mozilla/5.0", "X-Device-Fingerprint": fp},
    )
    assert res1.status_code == 200
    token_1 = res1.json()["token"]

    res2 = client.post(
        "/api/v1/auth/login",
        json={"email": "deepak@jfll.com", "password": DEFAULT_INITIAL_PASSWORD},
        headers={"User-Agent": "Mozilla/5.0", "X-Device-Fingerprint": fp},
    )
    assert res2.status_code == 200
    token_2 = res2.json()["token"]
    assert token_1 != token_2

    tab1_headers = {
        "Authorization": f"Bearer {token_1}",
        "User-Agent": "Mozilla/5.0",
        "X-Device-Fingerprint": fp,
    }

    assert client.get("/api/v1/lead-tracker/kpis", headers=tab1_headers).status_code == 200
    assert client.get("/api/v1/lead-tracker/reps", headers=tab1_headers).status_code == 200
    assert client.get("/api/v1/lead-tracker/check-duplicate?company_name=Royal", headers=tab1_headers).status_code == 200
    assert client.get("/api/v1/lead-tracker", headers=tab1_headers).status_code == 200

    create_res = client.post(
        "/api/v1/lead-tracker",
        json={"company_name": "MultiTab Freight Co", "assigned_to": "Deepak Naidu"},
        headers=tab1_headers,
    )
    assert create_res.status_code == 201
    lead_id = create_res.json()["id"]

    assert client.get(f"/api/v1/lead-tracker/{lead_id}", headers=tab1_headers).status_code == 200
    assert (
        client.patch(
            f"/api/v1/lead-tracker/{lead_id}",
            json={"feedback_notes": "Multi-tab update"},
            headers=tab1_headers,
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/v1/lead-tracker/{lead_id}/activity",
            json={"action": "Call", "notes": "Multi-tab call"},
            headers=tab1_headers,
        ).status_code
        == 200
    )

    with (
        patch("src.api.lead_tracker_routes.backup_db_to_s3", return_value=False),
        patch("src.api.lead_tracker_routes.restore_db_from_s3", return_value=False),
    ):
        assert client.post("/api/v1/lead-tracker/sync-s3", headers=tab1_headers).status_code == 200
        assert client.post("/api/v1/lead-tracker/restore-s3", headers=tab1_headers).status_code == 200

    assert client.delete(f"/api/v1/lead-tracker/{lead_id}", headers=tab1_headers).status_code == 200

    # Wrong device fingerprint on Lead Tracker route must be rejected
    bad_res = client.get(
        "/api/v1/lead-tracker/kpis",
        headers={
            "Authorization": f"Bearer {token_2}",
            "User-Agent": "Mozilla/5.0",
            "X-Device-Fingerprint": "fp-wrong-tracker-device",
        },
    )
    assert bad_res.status_code == 401
    assert "SESSION_SUPERSEDED" in bad_res.json()["detail"]


def test_lambda_sqlite_backup_failure_returns_503_and_vacuum_quotes_paths(tmp_path, monkeypatch):
    """On Lambda SQLite fallback, backup_db_to_s3 returning False must surface HTTP 503, and VACUUM INTO escapes single quotes."""
    import sys
    from unittest.mock import MagicMock, patch

    from src.api.lead_tracker_db import backup_db_to_s3, create_lead, init_db

    # 1. VACUUM INTO safely handles single quotes in path
    quoted_dir = tmp_path / "O'Brien Logistics"
    quoted_dir.mkdir(parents=True)
    quoted_db = quoted_dir / "lead's_tracker.db"
    init_db(quoted_db)
    create_lead({"company_name": "Quote Escape Co", "assigned_to": "Edward"}, db_path=quoted_db)

    mock_s3 = MagicMock()
    mock_boto3 = MagicMock()
    mock_boto3.client.return_value = mock_s3
    monkeypatch.setitem(sys.modules, "boto3", mock_boto3)

    assert backup_db_to_s3(quoted_db) is True
    mock_s3.upload_file.assert_called_once()

    # 2. On Lambda SQLite fallback, S3 backup returning False must surface 503 on writes
    monkeypatch.setenv("AWS_LAMBDA_FUNCTION_NAME", "leadforge-api-prod")
    headers = _auth_header(email="deepak@jfll.com", name="Deepak Naidu", role="Tech Lead")

    with patch("src.api.lead_tracker_routes.backup_db_to_s3", return_value=False):
        res_create = client.post(
            "/api/v1/lead-tracker",
            json={"company_name": "S3 Fail Co", "assigned_to": "Edward"},
            headers=headers,
        )
        assert res_create.status_code == 503


def test_dsql_mutations_atomic_and_routes_avoid_double_update_and_batch_in(tmp_path, monkeypatch):
    """Multi-step DSQL mutations execute in one transaction, routes avoid double update_lead, and get_all_leads chunks IN params."""
    import sqlite3
    from unittest.mock import patch

    from src.api import dsql_client
    from src.api.dsql_schema import init_dsql_tables
    from src.api.lead_tracker_db import create_lead, get_all_leads, init_db

    # 1. Routes avoid redundant double update_lead inside append_tracker_activity and update_tracked_lead
    headers = _auth_header(email="deepak@jfll.com", name="Deepak Naidu", role="Tech Lead")
    res_list = client.get("/api/v1/lead-tracker", headers=headers)
    target_id = res_list.json()[0]["id"]

    with patch("src.api.lead_tracker_routes.update_lead") as spy_update:
        act_res = client.post(
            f"/api/v1/lead-tracker/{target_id}/activity",
            json={"action": "Call", "notes": "  Single update check  ", "status": "Quoted"},
            headers=headers,
        )
        assert act_res.status_code == 200
        assert act_res.json()["feedback_notes"] == "Single update check"
        spy_update.assert_not_called()

    # PATCH with reassignment + status change must NOT issue separate add_activity + update_lead writes on parent row
    with patch("src.api.lead_tracker_routes.add_activity") as spy_add_act:
        patch_res = client.patch(
            f"/api/v1/lead-tracker/{target_id}",
            json={"assigned_to": "Tasneem", "status": "Won", "feedback_notes": "Closed deal"},
            headers=headers,
        )
        assert patch_res.status_code == 200
        patch_body = patch_res.json()
        assert patch_body["assigned_to"] == "Tasneem"
        assert patch_body["status"] == "Won"
        actions = [h["action"] for h in patch_body["history"]]
        assert "Reassignment" in actions
        assert "Status Change" in actions
        spy_add_act.assert_not_called()

    # 2. get_all_leads chunks activity IN clauses for >500 leads without exceeding SQLite bind limits
    big_db = tmp_path / "big_tracker.db"
    init_db(big_db)
    conn_big = sqlite3.connect(str(big_db))
    for i in range(600):
        conn_big.execute(
            """
            INSERT INTO lead_tracker_items (
                id, company_name, branch, assigned_to, assigned_date, status, transport_mode, routing_type,
                created_at, updated_at, is_archived
            ) VALUES (?, ?, 'Mumbai', 'Edward', '2026-12-01', 'Assigned', 'Air Freight', 'Freehand', '2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z', 0)
            """,
            (f"trk_big_{i:04d}", f"Big Co {i}"),
        )
    conn_big.commit()
    conn_big.close()

    all_big = get_all_leads(db_path=big_db)
    assert len(all_big) == 600

    # 3. DSQL create_lead rolls back & retries whole transaction on OCC 40001 during activity insert (no orphan lead)
    dsql_file = tmp_path / "tx_dsql.db"
    dsql_conn = sqlite3.connect(str(dsql_file), check_same_thread=False)
    dsql_conn.row_factory = sqlite3.Row
    init_dsql_tables(dsql_conn)

    monkeypatch.delenv("LEAD_TRACKER_PATH", raising=False)
    monkeypatch.delenv("LEAD_TRACKER_DB_PATH", raising=False)
    monkeypatch.setattr(dsql_client, "is_dsql_enabled", lambda: True)
    monkeypatch.setattr(dsql_client, "get_connection", lambda: dsql_conn)

    tx_calls = {"count": 0}
    orig_run_tx = dsql_client.run_dsql_transaction

    class OccConflict(Exception):
        sqlstate = "40001"

    def occ_once_run_tx(fn, max_retries=3):
        tx_calls["count"] += 1
        injected = {"done": False}

        def wrapped(tx):
            orig_tx_exec = tx.execute

            def flaky_exec(sql, params=None, fetch_all=True):
                if not injected["done"] and "INSERT INTO lead_tracker_activities" in sql:
                    injected["done"] = True
                    raise OccConflict("could not serialize access")
                return orig_tx_exec(sql, params=params, fetch_all=fetch_all)

            tx.execute = flaky_exec
            return fn(tx)

        return orig_run_tx(wrapped, max_retries=max_retries)

    with (
        patch("src.api.dsql_client.run_dsql_transaction", side_effect=occ_once_run_tx),
        patch("src.api.dsql_client.time.sleep"),
    ):
        created = create_lead({"company_name": "Atomic TX Co", "assigned_to": "Edward"}, db_path=None)

    assert tx_calls["count"] == 1
    assert created["company_name"] == "Atomic TX Co"
    assert len(created["history"]) == 1
    dsql_conn.close()


def test_admin_assigns_leads_and_users_see_only_their_assigned_leads():
    """Admins (Tyra, Deepak) assign leads to users; standard users (Snehal, Akash) see and mutate only their own leads."""
    h_tyra = _auth_header(email="tyra.theknath@jfll.com", name="Tyra Theknath", role="Leadership")
    h_deepak = _auth_header(email="deepak@jfll.com", name="Deepak", role="Root Admin")
    h_snehal = _auth_header(email="snehal.birje@jfll.com", name="Snehal Birje", role="Sales Representative")
    h_akash = _auth_header(email="akash.dhara@jfll.com", name="Akash Dhara", role="Commercial")

    # 1. Tyra assigns Lead A to Snehal (only name provided -> email auto-resolved)
    res_a = client.post(
        "/api/v1/lead-tracker",
        json={"company_name": "Snehal Exclusives Pvt Ltd", "assigned_to": "Snehal Birje", "status": "Assigned"},
        headers=h_tyra,
    )
    assert res_a.status_code == 201
    lead_a = res_a.json()
    assert lead_a["assigned_to"] == "Snehal Birje"
    assert lead_a["assigned_to_email"] == "snehal.birje@jfll.com"
    assert lead_a["assigned_by"] == "Tyra Theknath"

    # 2. Deepak assigns Lead B to Akash with Won status
    res_b = client.post(
        "/api/v1/lead-tracker",
        json={"company_name": "Akash Global Freight", "assigned_to": "Akash Dhara", "status": "Won"},
        headers=h_deepak,
    )
    assert res_b.status_code == 201
    lead_b = res_b.json()
    assert lead_b["assigned_to"] == "Akash Dhara"
    assert lead_b["assigned_to_email"] == "akash.dhara@jfll.com"

    # 3. Admin sees both Lead A & Lead B
    res_admin_list = client.get("/api/v1/lead-tracker", headers=h_deepak)
    assert res_admin_list.status_code == 200
    admin_ids = {l["id"] for l in res_admin_list.json()}
    assert {lead_a["id"], lead_b["id"]}.issubset(admin_ids)

    # 5. Snehal sees ONLY Snehal's leads and Snehal-scoped KPIs (won_leads excludes Akash's Won lead)
    res_snehal_list = client.get("/api/v1/lead-tracker", headers=h_snehal)
    assert res_snehal_list.status_code == 200
    snehal_leads = res_snehal_list.json()
    assert all(
        (l.get("assigned_to_email") or "").lower() == "snehal.birje@jfll.com"
        or l["assigned_to"].lower() == "snehal birje"
        for l in snehal_leads
    )
    assert any(l["id"] == lead_a["id"] for l in snehal_leads)
    assert all(l["id"] != lead_b["id"] for l in snehal_leads)

    res_snehal_kpis = client.get("/api/v1/lead-tracker/kpis", headers=h_snehal)
    assert res_snehal_kpis.status_code == 200
    assert res_snehal_kpis.json()["won_leads"] == 0

    # 6. Akash sees ONLY Akash's leads and Akash-scoped KPIs
    res_akash_list = client.get("/api/v1/lead-tracker", headers=h_akash)
    assert res_akash_list.status_code == 200
    akash_ids = {l["id"] for l in res_akash_list.json()}
    assert lead_b["id"] in akash_ids
    assert lead_a["id"] not in akash_ids

    res_akash_kpis = client.get("/api/v1/lead-tracker/kpis", headers=h_akash)
    assert res_akash_kpis.status_code == 200
    assert res_akash_kpis.json()["won_leads"] >= 1

    # 7. Snehal is denied (403) accessing, updating, or logging activity on Akash's Lead B
    assert client.get(f"/api/v1/lead-tracker/{lead_b['id']}", headers=h_snehal).status_code == 403
    assert (
        client.patch(
            f"/api/v1/lead-tracker/{lead_b['id']}",
            json={"feedback_notes": "Unauthorized edit"},
            headers=h_snehal,
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/lead-tracker/{lead_b['id']}/activity",
            json={"action": "Call", "notes": "Unauthorized log"},
            headers=h_snehal,
        ).status_code
        == 403
    )

    # 8. Admin can reassign Lead A to Akash (email auto-resolved), after which Snehal loses access
    res_reassign = client.patch(
        f"/api/v1/lead-tracker/{lead_a['id']}",
        json={"assigned_to": "Akash Dhara"},
        headers=h_deepak,
    )
    assert res_reassign.status_code == 200
    assert res_reassign.json()["assigned_to_email"] == "akash.dhara@jfll.com"
    assert client.get(f"/api/v1/lead-tracker/{lead_a['id']}", headers=h_snehal).status_code == 403

    # 9. Legacy fallback: lead with blank assigned_to_email and assigned_to='Snehal Birje' is visible to Snehal
    from src.api.lead_tracker_db import create_lead

    legacy = create_lead({"company_name": "Legacy Snehal Row", "assigned_to": "Snehal Birje", "assigned_to_email": None})
    res_snehal_after = client.get("/api/v1/lead-tracker", headers=h_snehal)
    assert any(l["id"] == legacy["id"] for l in res_snehal_after.json())

    # 10. Non-admin Sales Coordinator cannot assign to another user on POST; forced to self
    h_coord = _auth_header(email="snehal.birje@jfll.com", name="Snehal Birje", role="Sales Coordinator")
    res_coord = client.post(
        "/api/v1/lead-tracker",
        json={"company_name": "Coord Self Lead", "assigned_to": "Akash Dhara"},
        headers=h_coord,
    )
    assert res_coord.status_code == 201
    assert res_coord.json()["assigned_to"] == "Snehal Birje"
    assert res_coord.json()["assigned_to_email"] == "snehal.birje@jfll.com"

    # 11. Allowlist dict lookup resolves email for users not in SALES_REP_EMAILS
    from unittest.mock import patch

    with patch(
        "src.api.lead_tracker_routes.get_allowlist",
        return_value=[{"name": "Meera Nair", "email": "meera.nair@jfll.com", "role": "Commercial", "status": "active"}],
    ):
        res_allowlist = client.post(
            "/api/v1/lead-tracker",
            json={"company_name": "Allowlist Only Logistics", "assigned_to": "Meera Nair"},
            headers=h_deepak,
        )
    assert res_allowlist.status_code == 201
    assert res_allowlist.json()["assigned_to_email"] == "meera.nair@jfll.com"

    # 12. Security CSP header, search max_length=200 bound, and pagination limit
    assert "default-src 'self'" in res_allowlist.headers.get("Content-Security-Policy", "")
    res_too_long = client.get(f"/api/v1/lead-tracker?search={'x' * 201}", headers=h_deepak)
    assert res_too_long.status_code == 422
    res_limited = client.get("/api/v1/lead-tracker?limit=1&offset=0", headers=h_deepak)
    assert res_limited.status_code == 200
    assert len(res_limited.json()) == 1


def test_lead_tracker_country_and_report_sent_fields_and_backfill(tmp_path, monkeypatch):
    """Lead Tracker persists country, report_sent_to, report_sent_branch, resolves/backfills country, and sorts by country."""
    from src.api.lead_tracker_db import backfill_missing_lead_countries, create_lead, get_lead_by_id, init_db

    db_file = tmp_path / "tracker_country.db"
    init_db(db_file)
    monkeypatch.setattr("src.api.lead_tracker_routes._ensure_db_initialized", lambda: db_file)

    h_snehal = _auth_header(email="snehal.birje@jfll.com", name="Snehal Birje", role="Commercial")
    h_deepak = _auth_header(email="deepak@jfll.com", name="Deepak Naidu", role="Tech Lead")

    # 1. Custom lead with explicit country + Report Sent recipient & branch
    res_custom = client.post(
        "/api/v1/lead-tracker",
        json={
            "company_name": "Euro Pharma Logistics GmbH",
            "country": "Germany",
            "status": "Report Sent",
            "report_sent_to": "Hans Muller",
            "report_sent_branch": "Mumbai",
            "linked_entity_type": "custom",
        },
        headers=h_snehal,
    )
    assert res_custom.status_code == 201
    custom_body = res_custom.json()
    assert custom_body["country"] == "Germany"
    assert custom_body["report_sent_to"] == "Hans Muller"
    assert custom_body["report_sent_branch"] == "Mumbai Branch"

    # 2. DataMyne Brazil lead resolves country='Brazil' server-side even when country is omitted
    res_bra = client.post(
        "/api/v1/lead-tracker",
        json={
            "company_name": "ALTHAIA INDUSTRIA FARMACEUTICA",
            "linked_entity_type": "datamyne",
            "linked_entity_id": "dm-bra-00292",
            "status": "Contacted",
        },
        headers=h_snehal,
    )
    assert res_bra.status_code == 201
    assert res_bra.json()["country"] == "Brazil"

    # 3. Sort by country ascending & filter by report_sent_branch
    res_sorted = client.get("/api/v1/lead-tracker?sort_by=country&order=asc", headers=h_deepak)
    assert res_sorted.status_code == 200
    countries = [r["country"] for r in res_sorted.json() if r.get("country")]
    assert countries == sorted(countries, key=lambda s: s.lower())

    res_branch = client.get("/api/v1/lead-tracker?report_sent_branch=Mumbai", headers=h_deepak)
    assert res_branch.status_code == 200
    branch_rows = res_branch.json()
    assert len(branch_rows) == 1
    assert branch_rows[0]["company_name"] == "Euro Pharma Logistics GmbH"
    assert branch_rows[0]["report_sent_branch"] == "Mumbai Branch"

    # 4. Idempotent country backfill populates existing blank rows
    legacy_hot = create_lead(
        {
            "company_name": "Legacy Hot Lead",
            "assigned_to": "Snehal Birje",
            "assigned_to_email": "snehal.birje@jfll.com",
            "linked_entity_type": "hot_leads",
            "linked_entity_id": "10",
            "country": None,
        },
        db_path=db_file,
    )
    updated_count = backfill_missing_lead_countries(db_path=db_file)
    assert updated_count >= 1
    assert get_lead_by_id(legacy_hot["id"], db_path=db_file)["country"] == "India"
    assert backfill_missing_lead_countries(db_path=db_file) == 0


def test_datamyne_country_index_recovers_after_transient_failure_and_uses_split_parquets(monkeypatch):
    """DataMyne country resolution must not cache empty maps on error, and must fall back across split Parquets."""
    from pathlib import Path
    from src.api.database import get_cached_parquet_path as real_get_cached_parquet_path
    from src.api.lead_tracker_db import clear_entity_country_cache, resolve_entity_country

    clear_entity_country_cache()
    try:
        # 1. Transient S3/cache failure during cold start: dm-val-* still resolves India safely,
        #    and dm-bra-* does NOT poison the in-memory cache with empty maps.
        monkeypatch.setattr(
            "src.api.database.get_cached_parquet_path",
            lambda _dataset="active": (_ for _ in ()).throw(RuntimeError("transient s3 outage")),
        )
        assert resolve_entity_country("datamyne", "dm-val-00228", None) == "India"
        assert resolve_entity_country("datamyne", "dm-bra-00292", None) is None

        # 2. Recovery when unified 'datamyne' is absent but split datasets exist
        def _split_only(dataset: str = "active") -> Path:
            if dataset == "datamyne":
                raise FileNotFoundError("unified datamyne missing")
            return real_get_cached_parquet_path(dataset)

        monkeypatch.setattr("src.api.database.get_cached_parquet_path", _split_only)
        assert resolve_entity_country("datamyne", "dm-bra-00292", None) == "Brazil"
        assert resolve_entity_country("datamyne", "dm-val-00228", None) == "India"
    finally:
        clear_entity_country_cache()


def test_deduplicate_per_user_tracker_rows_and_preserve_other_reps(tmp_path):
    """Deduplication removes same-user duplicate company rows while keeping peer reps' rows intact."""
    from src.api.lead_tracker_db import (
        create_lead,
        deduplicate_per_user_tracker_rows,
        get_all_leads,
        init_db,
    )

    db_file = tmp_path / "tracker_dedup.db"
    init_db(db_file)

    # Duplicate Won rows for Snehal Birje (one older with country, one newer without country)
    create_lead(
        {
            "company_name": "R.S. ENTERPRISES",
            "assigned_to": "Snehal Birje",
            "assigned_to_email": "snehal.birje@jfll.com",
            "status": "Won",
            "linked_entity_type": "datamyne",
            "linked_entity_id": "dm-val-00326",
            "country": "India",
            "report_sent_to": "Rajesh Shah",
            "report_sent_branch": "Mumbai",
            "updated_at": "2026-12-21T05:40:00+00:00",
        },
        db_path=db_file,
    )
    create_lead(
        {
            "company_name": "R.S. ENTERPRISES",
            "assigned_to": "Snehal Birje",
            "assigned_to_email": "",
            "status": "Won",
            "linked_entity_type": "datamyne",
            "linked_entity_id": "dm-val-00326",
            "country": None,
            "updated_at": "2026-12-28T10:00:00+00:00",
        },
        db_path=db_file,
    )
    # Peer rep's row for the same company must NOT be removed
    create_lead(
        {
            "company_name": "R.S. ENTERPRISES",
            "assigned_to": "Akash Dhara",
            "assigned_to_email": "akash.dhara@jfll.com",
            "status": "Quoted",
            "linked_entity_type": "datamyne",
            "linked_entity_id": "dm-val-00326",
            "country": "India",
        },
        db_path=db_file,
    )

    archived_count = deduplicate_per_user_tracker_rows(db_path=db_file)
    assert archived_count == 1
    assert deduplicate_per_user_tracker_rows(db_path=db_file) == 0

    all_rows = get_all_leads(db_path=db_file)
    snehal_rows = [r for r in all_rows if r["assigned_to_email"] == "snehal.birje@jfll.com"]
    akash_rows = [r for r in all_rows if r["assigned_to_email"] == "akash.dhara@jfll.com"]
    assert len(snehal_rows) == 1
    assert len(akash_rows) == 1
    assert snehal_rows[0]["country"] == "India"
    assert snehal_rows[0]["report_sent_to"] == "Rajesh Shah"
    assert snehal_rows[0]["report_sent_branch"] == "Mumbai Branch - Perishables"


def test_pipeline_status_and_remarks_persist_via_create_and_patch(tmp_path, monkeypatch):
    """Creating and updating a tracked lead persists explicit pipeline_status and pipeline_remarks across SQLite & DSQL schemas."""
    import sqlite3

    from fastapi.testclient import TestClient

    from src.api.auth import create_token
    from src.api.dsql_schema import init_dsql_tables
    from src.api.lead_tracker_db import init_db
    from src.api.main import app

    db_file = tmp_path / "tracker_pipeline_fields.db"
    init_db(db_file)
    monkeypatch.setenv("LEAD_TRACKER_DB_PATH", str(db_file))

    tok, _ = create_token({"sub": "snehal.birje@jfll.com", "name": "Snehal Birje", "role": "Commercial"})
    client = TestClient(app)

    create_res = client.post(
        "/api/v1/lead-tracker",
        json={
            "company_name": "ALEMBIC PHARMACEUTICALS LTD",
            "branch": "Gujarat",
            "status": "Report Sent",
            "pipeline_status": "PENDING",
            "pipeline_remarks": "Profile shared with customer",
        },
        headers={"Authorization": f"Bearer {tok}"},
    )
    assert create_res.status_code == 201
    created = create_res.json()
    assert created["pipeline_status"] == "PENDING"
    assert created["pipeline_remarks"] == "Profile shared with customer"

    patch_res = client.patch(
        f"/api/v1/lead-tracker/{created['id']}",
        json={
            "status": "Meeting Scheduled",
            "pipeline_status": "HOT",
            "pipeline_remarks": "Meeting done",
        },
        headers={"Authorization": f"Bearer {tok}"},
    )
    assert patch_res.status_code == 200
    updated = patch_res.json()
    assert updated["pipeline_status"] == "HOT"
    assert updated["pipeline_remarks"] == "Meeting done"

    list_res = client.get(
        "/api/v1/lead-tracker",
        params={"search": "Meeting done"},
        headers={"Authorization": f"Bearer {tok}"},
    )
    assert list_res.status_code == 200
    assert [row["id"] for row in list_res.json()] == [created["id"]]

    # Verify DSQL DDL also creates pipeline_status & pipeline_remarks columns cleanly
    mem_conn = sqlite3.connect(":memory:")
    init_dsql_tables(mem_conn)
    cols = {r[1] for r in mem_conn.execute("PRAGMA table_info(lead_tracker_items)").fetchall()}
    assert "pipeline_status" in cols
    assert "pipeline_remarks" in cols
    mem_conn.close()




