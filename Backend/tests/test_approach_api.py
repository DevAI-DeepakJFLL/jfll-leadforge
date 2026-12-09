"""Unit and integration tests for Sales Approach Logs and Active Conversion API."""

import pytest
from fastapi.testclient import TestClient

from src.api.approach_routes import save_approach_data
from src.api.auth import create_token
from src.api.main import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def clean_approach_store(tmp_path, monkeypatch):
    """Isolate approach log persistence file for each test."""
    test_store = tmp_path / "test_approach_logs.json"
    monkeypatch.setenv("APPROACH_LOGS_PATH", str(test_store))
    save_approach_data({"version": 1, "entities": {}})
    yield test_store


def _auth_header(email: str = "deepak@jfll.com", name: str = "Deepak Naidu", role: str = "Tech Lead") -> dict[str, str]:
    token, _ = create_token({"sub": email, "name": name, "role": role})
    return {"Authorization": f"Bearer {token}"}


def test_approach_history_defaults_to_not_contacted():
    """Uncontacted customer or lead returns Not Contacted and empty timeline."""
    headers = _auth_header()
    res = client.get("/api/v1/approach-logs/jfll_customer/cust_999", headers=headers)
    assert res.status_code == 200
    data = res.json()
    assert data["entity_type"] == "jfll_customer"
    assert data["entity_id"] == "cust_999"
    assert data["current_status"] == "Not Contacted"
    assert data["is_active_converted"] is False
    assert len(data["logs"]) == 0


def test_log_forward_approach_without_note_succeeds():
    """Forward status change (Not Contacted -> Contacted) allows optional note."""
    headers = _auth_header(email="deepak@jfll.com", name="Deepak Naidu")
    payload = {
        "action": "Called customer",
        "status": "Contacted",
        "note": None,
    }
    res = client.post("/api/v1/approach-logs/jfll_customer/cust_001", json=payload, headers=headers)
    assert res.status_code == 200
    data = res.json()
    assert data["current_status"] == "Contacted"
    assert len(data["logs"]) == 1
    log = data["logs"][0]
    assert log["action"] == "Called customer"
    assert log["previous_status"] == "Not Contacted"
    assert log["status"] == "Contacted"
    assert log["salesperson_name"] == "Deepak Naidu"
    assert log["salesperson_email"] == "deepak@jfll.com"


def test_log_mandatory_note_for_hold_no_response_uninterested():
    """On Hold, No Response, and Not Interested strictly require an explanatory note."""
    headers = _auth_header()

    for target_status in ["On Hold", "No Response", "Not Interested"]:
        # Without note -> 422 Unprocessable Entity
        res_fail = client.post(
            "/api/v1/approach-logs/datamyne/dm_101",
            json={"action": "Sent email", "status": target_status, "note": "   "},
            headers=headers,
        )
        assert res_fail.status_code == 422
        assert "requires an explanatory note" in res_fail.json()["detail"]

        # With note -> 200 OK
        res_ok = client.post(
            "/api/v1/approach-logs/datamyne/dm_101",
            json={"action": "Sent email", "status": target_status, "note": f"Explaining why {target_status}"},
            headers=headers,
        )
        assert res_ok.status_code == 200
        assert res_ok.json()["current_status"] == target_status


def test_backward_status_movement_requires_note():
    """Moving backward in the funnel strictly requires an explanatory note."""
    headers = _auth_header()

    # Step 1: Advance to In Progress (Rank 4)
    res1 = client.post(
        "/api/v1/approach-logs/jfll_customer/cust_002",
        json={"action": "Held meeting", "status": "In Progress", "note": "Meeting done"},
        headers=headers,
    )
    assert res1.status_code == 200
    assert res1.json()["current_status"] == "In Progress"

    # Step 2: Attempt backward move to Contacted (Rank 1) without note -> 422
    res_bad = client.post(
        "/api/v1/approach-logs/jfll_customer/cust_002",
        json={"action": "Called customer", "status": "Contacted", "note": None},
        headers=headers,
    )
    assert res_bad.status_code == 422
    assert "Moving status backward" in res_bad.json()["detail"]

    # Step 3: Backward move with valid note -> 200 OK
    res_good = client.post(
        "/api/v1/approach-logs/jfll_customer/cust_002",
        json={"action": "Called customer", "status": "Contacted", "note": "Resetting deal scope after restructuring"},
        headers=headers,
    )
    assert res_good.status_code == 200
    assert res_good.json()["current_status"] == "Contacted"
    assert len(res_good.json()["logs"]) == 2


def test_standard_endpoint_rejects_converted_to_active_selection():
    """Attempting to select 'Converted to Active' from standard approach form is rejected with 400."""
    headers = _auth_header()
    res = client.post(
        "/api/v1/approach-logs/jfll_customer/cust_003",
        json={"action": "Sent quote", "status": "Converted to Active", "note": "Trying to shortcut"},
        headers=headers,
    )
    assert res.status_code == 400
    assert "Cannot select 'Converted to Active' directly" in res.json()["detail"]


def test_convert_to_active_workflow():
    """Dedicated conversion endpoint records start date, transitions status, and appends milestone log."""
    headers = _auth_header(email="deepak@jfll.com", name="Deepak Naidu")

    # Invalid date format -> 422
    res_bad_date = client.post(
        "/api/v1/approach-logs/jfll_customer/cust_004/convert-to-active",
        json={"start_date": "30-10-2026", "note": "Bad date format"},
        headers=headers,
    )
    assert res_bad_date.status_code == 422

    # Valid conversion
    payload = {
        "start_date": "2026-11-01",
        "note": "Signed 1-year freight contract.",
    }
    res = client.post(
        "/api/v1/approach-logs/jfll_customer/cust_004/convert-to-active",
        json=payload,
        headers=headers,
    )
    assert res.status_code == 200
    data = res.json()
    assert data["current_status"] == "Converted to Active"
    assert data["is_active_converted"] is True
    assert data["conversion_start_date"] == "2026-11-01"
    assert data["converted_at"] is not None

    assert len(data["logs"]) == 1
    log = data["logs"][0]
    assert log["status"] == "Converted to Active"
    assert "Effective start date: 2026-11-01" in log["note"]
    assert "Signed 1-year freight contract." in log["note"]
    assert log["salesperson_email"] == "deepak@jfll.com"


def test_bulk_statuses_endpoint():
    """Bulk status endpoint provides quick dictionary for fast table column hydration."""
    headers = _auth_header()

    # Log approach for two customers
    client.post(
        "/api/v1/approach-logs/jfll_customer/cust_10",
        json={"action": "Called customer", "status": "Contacted"},
        headers=headers,
    )
    client.post(
        "/api/v1/approach-logs/jfll_customer/cust_20",
        json={"action": "Sent quote", "status": "Working on It"},
        headers=headers,
    )

    bulk_res = client.get("/api/v1/approach-logs/bulk-statuses?entity_type=jfll_customer", headers=headers)
    assert bulk_res.status_code == 200
    data = bulk_res.json()
    assert data["entity_type"] == "jfll_customer"
    assert data["total_tracked"] >= 2
    assert data["statuses"]["cust_10"] == "Contacted"
    assert data["statuses"]["cust_20"] == "Working on It"


def test_approach_s3_restore_and_backup(tmp_path, monkeypatch):
    """Verifies that approach logs restore from S3 when missing and backup to S3 on save."""
    import sys
    from unittest.mock import MagicMock

    from src.api.approach_routes import _backup_to_s3, _restore_from_s3, load_approach_data

    mock_boto3 = MagicMock()
    mock_s3 = MagicMock()
    mock_boto3.client.return_value = mock_s3
    monkeypatch.setitem(sys.modules, "boto3", mock_boto3)

    target_file = tmp_path / "s3_test_approach.json"
    monkeypatch.setenv("APPROACH_LOGS_PATH", str(target_file))

    # Test _restore_from_s3 call
    assert _restore_from_s3(target_file) is True
    mock_s3.download_file.assert_called_once()

    # Test _backup_to_s3 call
    target_file.write_text('{"version": 1, "entities": {}}')
    _backup_to_s3(target_file)
    mock_s3.upload_file.assert_called_once()

    # Test load_approach_data triggers restore when file doesn't exist
    missing_file = tmp_path / "non_existent_approach.json"
    monkeypatch.setenv("APPROACH_LOGS_PATH", str(missing_file))
    data = load_approach_data()
    assert "entities" in data


def test_convert_to_active_unauthorized_role_rejected(tmp_path, monkeypatch):
    """Users without commercial or leadership clearance cannot convert leads to active."""
    from src.api.access_control import add_to_allowlist

    monkeypatch.setenv("ACCESS_CONTROL_PATH", str(tmp_path / "approach_viewer_access.json"))
    add_to_allowlist(email="viewer.convert@jfll.com", name="Viewer Convert", role="Viewer", added_by="test")
    headers = _auth_header(email="viewer.convert@jfll.com", name="Viewer Convert", role="Viewer")
    payload = {
        "start_date": "2026-11-01",
        "note": "Attempted conversion by viewer role.",
    }
    res = client.post(
        "/api/v1/approach-logs/jfll_customer/cust_999/convert-to-active",
        json=payload,
        headers=headers,
    )
    assert res.status_code == 403
    detail = res.json()["detail"]
    assert "PERMISSION_DENIED" in detail or "FORBIDDEN_CONVERSION" in detail


def test_lambda_warm_container_s3_periodic_refresh(tmp_path, monkeypatch):
    """Warm Lambda container periodically checks S3 when TTL expires."""
    import sys
    import time
    from unittest.mock import MagicMock

    import src.api.approach_routes as ar

    mock_boto3 = MagicMock()
    mock_s3 = MagicMock()
    mock_boto3.client.return_value = mock_s3
    monkeypatch.setitem(sys.modules, "boto3", mock_boto3)

    target_file = tmp_path / "warm_lambda_approach.json"
    target_file.write_text('{"version": 1, "entities": {}}')
    monkeypatch.setenv("APPROACH_LOGS_PATH", str(target_file))
    monkeypatch.setenv("AWS_LAMBDA_FUNCTION_NAME", "leadforge-api-prod")

    # Set last sync to 20 seconds ago to expire TTL
    ar._LAST_S3_SYNC = time.time() - 20.0
    mock_s3.download_file.reset_mock()

    ar.load_approach_data()
    mock_s3.download_file.assert_called_once()


def test_approach_log_syncs_to_lead_tracker(clean_approach_store):
    """Verifies logging approach activity on a DataMyne lead creates/syncs a record in SQLite Lead Tracker."""
    from src.api.lead_tracker_db import get_db_connection

    headers = _auth_header(email="snehal.birje@jfll.com", name="Snehal Birje", role="Commercial")
    response = client.post(
        "/api/v1/approach-logs/datamyne/lead_jsw_101",
        headers=headers,
        json={
            "action": "Called customer",
            "status": "Contacted",
            "note": "Spoke with logistics team regarding ocean rates",
            "company_name": "JSW STEEL LIMITED",
        },
    )
    assert response.status_code == 200

    conn = get_db_connection()
    try:
        cur = conn.execute(
            "SELECT * FROM lead_tracker_items WHERE company_name = 'JSW STEEL LIMITED'"
        )
        lead = cur.fetchone()
        assert lead is not None
        assert lead["assigned_to"] == "Snehal Birje"
        assert lead["status"] == "Contacted"
        assert lead["linked_entity_type"] == "datamyne"

        cur_act = conn.execute(
            "SELECT * FROM lead_tracker_activities WHERE lead_id = ?", (lead["id"],)
        )
        activities = cur_act.fetchall()
        assert len(activities) >= 1
        assert any("Spoke with logistics team" in (a["notes"] or "") for a in activities)
    finally:
        conn.close()


def test_bulk_statuses_and_company_matching(clean_approach_store):
    """Verifies that bulk-statuses returns company_statuses and notes, and history matches by company_name."""
    headers = _auth_header(email="snehal.birje@jfll.com", name="Snehal Birje", role="Commercial")
    post_res = client.post(
        "/api/v1/approach-logs/datamyne/dm-bra-00006",
        headers=headers,
        json={
            "action": "Called customer",
            "status": "Contacted",
            "note": "Snehal spoke with procurement team regarding rates.",
            "company_name": "JSW STEEL LIMITED",
        },
    )
    assert post_res.status_code == 200

    # Test bulk-statuses returns both raw ID and company-level mapping
    bulk_res = client.get("/api/v1/approach-logs/bulk-statuses?entity_type=datamyne", headers=headers)
    assert bulk_res.status_code == 200
    bulk_data = bulk_res.json()
    assert bulk_data["statuses"]["dm-bra-00006"] == "Contacted"
    assert bulk_data["notes"]["dm-bra-00006"] == "Snehal spoke with procurement team regarding rates."
    assert bulk_data["company_statuses"]["jsw steel limited"] == "Contacted"
    assert bulk_data["company_notes"]["jsw steel limited"] == "Snehal spoke with procurement team regarding rates."

    # Test cross-entity ID resolution by company_name query parameter
    history_res = client.get(
        "/api/v1/approach-logs/datamyne/dm-val-07613?company_name=JSW%20STEEL%20LIMITED",
        headers=headers,
    )
    assert history_res.status_code == 200
    hist_data = history_res.json()
    assert hist_data["current_status"] == "Contacted"
    assert len(hist_data["logs"]) >= 1
    assert hist_data["logs"][0]["salesperson_name"] == "Snehal Birje"


def test_sqlite_fallback_resolves_activities_without_column_crash(tmp_path, monkeypatch):
    """Verifies SQLite lead_tracker fallback correctly retrieves activities and status without crashing on column names."""
    from src.api.lead_tracker_db import get_db_connection, init_db

    test_db = tmp_path / "test_fallback_tracker.db"
    monkeypatch.setenv("LEAD_TRACKER_DB_PATH", str(test_db))
    init_db(test_db)

    conn = get_db_connection(test_db)
    try:
        conn.execute(
            """
            INSERT INTO lead_tracker_items (
                id, company_name, branch, assigned_to, assigned_date, status, transport_mode, routing_type, linked_entity_type, linked_entity_id, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "lead_fallback_1",
                "Acme Global Logistics",
                "Mumbai",
                "Deepak Naidu",
                "2026-11-01",
                "Contacted",
                "Air",
                "Export",
                "datamyne",
                "dm_acme_101",
                "2026-11-01T09:00:00Z",
                "2026-11-02T10:30:00Z",
            ),
        )
        conn.execute(
            """
            INSERT INTO lead_tracker_activities (
                id, lead_id, timestamp, author_name, author_email, action, old_status, new_status, notes
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "act_fallback_1",
                "lead_fallback_1",
                "2026-11-02T10:30:00Z",
                "Deepak Naidu",
                "deepak@jfll.com",
                "Called customer",
                "Not Contacted",
                "Contacted",
                "Discussed freight forwarding contract",
            ),
        )
        conn.commit()
    finally:
        conn.close()

    headers = _auth_header()
    res = client.get(
        "/api/v1/approach-logs/datamyne/dm_acme_101?company_name=Acme%20Global%20Logistics",
        headers=headers,
    )
    assert res.status_code == 200
    data = res.json()
    assert data["current_status"] == "Contacted"
    assert len(data["logs"]) == 1
    assert data["logs"][0]["action"] == "Called customer"
    assert data["logs"][0]["salesperson_name"] == "Deepak Naidu"
    assert data["logs"][0]["note"] == "Discussed freight forwarding contract"
    assert data["logs"][0]["created_at"] == "2026-11-02T10:30:00Z"


def test_log_approach_auto_syncs_to_lead_tracker(tmp_path, monkeypatch):
    """Verifies logging outreach auto-creates/syncs lead in lead_tracker_items."""
    test_db = tmp_path / "test_tracker.db"
    monkeypatch.setenv("LEAD_TRACKER_DB_PATH", str(test_db))
    from src.api.lead_tracker_db import get_all_leads, init_db
    init_db(test_db)

    headers = _auth_header(email="snehal.birje@jfll.com", name="Snehal Birje")
    payload = {
        "action": "Called customer",
        "status": "Contacted",
        "note": "Reefer container trial discussed",
        "company_name": "Fazlani Perishables",
    }
    res = client.post("/api/v1/approach-logs/datamyne/dm_fazlani_01", json=payload, headers=headers)
    assert res.status_code == 200

    leads = get_all_leads(db_path=test_db)
    matching = [l for l in leads if l["company_name"] == "Fazlani Perishables"]
    assert len(matching) == 1
    lead = matching[0]
    assert lead["status"] == "Contacted"
    assert lead["assigned_to"] == "Snehal Birje"
    assert lead["feedback_notes"] == "Reefer container trial discussed"


def test_approach_log_written_to_dsql_when_enabled(tmp_path, monkeypatch):
    """When DSQL is enabled via dsql_client, approach logs and conversions are written to prospect_approach_logs."""
    import sqlite3

    from src.api import dsql_client
    from src.api.dsql_schema import init_dsql_tables

    dsql_db = tmp_path / "test_dsql_approach.db"
    conn = sqlite3.connect(str(dsql_db), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    init_dsql_tables(conn)

    monkeypatch.setattr(dsql_client, "is_dsql_enabled", lambda: True)
    monkeypatch.setattr(dsql_client, "get_connection", lambda: conn)

    headers = _auth_header(email="snehal.birje@jfll.com", name="Snehal Birje", role="Commercial")

    # 1. Standard approach activity log
    payload = {
        "action": "Called customer",
        "status": "Contacted",
        "note": "Connected with logistics manager on import rates",
        "company_name": "DSQL Testing Logistics Ltd",
    }
    res = client.post("/api/v1/approach-logs/datamyne/dm_dsql_01", json=payload, headers=headers)
    assert res.status_code == 200

    cur = conn.cursor()
    cur.execute("SELECT * FROM prospect_approach_logs WHERE entity_id = 'dm_dsql_01'")
    row = cur.fetchone()
    assert row is not None
    assert row["entity_type"] == "datamyne"
    assert row["entity_id"] == "dm_dsql_01"
    assert row["company_name"] == "DSQL Testing Logistics Ltd"
    assert row["action"] == "Called customer"
    assert row["status"] == "Contacted"
    assert row["note"] == "Connected with logistics manager on import rates"
    assert row["logged_by"] == "Snehal Birje"
    assert row["logged_by_email"] == "snehal.birje@jfll.com"

    # 2. Convert to active milestone log
    convert_payload = {
        "start_date": "2026-12-01",
        "note": "Signed quarterly freight forwarding SLA",
    }
    res_conv = client.post(
        "/api/v1/approach-logs/datamyne/dm_dsql_01/convert-to-active",
        json=convert_payload,
        headers=headers,
    )
    assert res_conv.status_code == 200

    cur.execute("SELECT * FROM prospect_approach_logs WHERE entity_id = 'dm_dsql_01' AND status = 'Converted to Active'")
    conv_row = cur.fetchone()
    assert conv_row is not None
    assert conv_row["action"] == "Other"
    assert "Converted to Active" in conv_row["note"]
    assert conv_row["logged_by_email"] == "snehal.birje@jfll.com"

    conn.close()


def test_hot_leads_approach_log_and_bulk_status(tmp_path, monkeypatch):
    """Verify Hot Leads approach logs persist, return in bulk-statuses, and sync to Lead Tracker."""
    monkeypatch.setenv("JFLL_LEAD_TRACKER_DB_PATH", str(tmp_path / "tracker_hot_leads.db"))
    headers = _auth_header(email="snehal.birje@jfll.com", name="Snehal Birje", role="Commercial")

    payload = {
        "action": "Called customer",
        "status": "In Progress",
        "note": "Scheduled discovery call for Delhi NCR sea shipments",
        "company_name": "Kundan Care Products Limited",
    }
    res = client.post("/api/v1/approach-logs/hot_leads/1", json=payload, headers=headers)
    assert res.status_code == 200
    body = res.json()
    assert body["entity_type"] == "hot_leads"
    assert body["entity_id"] == "1"
    assert body["current_status"] == "In Progress"
    assert body["logs"][0]["note"] == "Scheduled discovery call for Delhi NCR sea shipments"

    hist_res = client.get("/api/v1/approach-logs/hot_leads/1", headers=headers)
    assert hist_res.status_code == 200
    assert hist_res.json()["current_status"] == "In Progress"

    bulk_res = client.get("/api/v1/approach-logs/bulk-statuses?entity_type=hot_leads", headers=headers)
    assert bulk_res.status_code == 200
    bulk_data = bulk_res.json()
    assert bulk_data["entity_type"] == "hot_leads"
    assert bulk_data["statuses"]["1"] == "In Progress"
    assert bulk_data["notes"]["1"] == "Scheduled discovery call for Delhi NCR sea shipments"
    assert bulk_data["company_statuses"]["kundan care products limited"] == "In Progress"

    from src.api.lead_tracker_db import get_all_leads, get_storage_path

    tracked = get_all_leads(db_path=get_storage_path())
    assert any(
        item["linked_entity_type"] == "hot_leads"
        and item["linked_entity_id"] == "1"
        and item["company_name"] == "Kundan Care Products Limited"
        for item in tracked
    )








