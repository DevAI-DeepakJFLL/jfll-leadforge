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
    monkeypatch.setenv("LEAD_TRACKER_DB_PATH", str(tmp_path / "tracker_hot_leads.db"))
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


def test_transient_s3_error_never_overwrites_s3_with_empty_store(tmp_path, monkeypatch):
    """Non-404 S3 errors on Lambda cold start must never overwrite S3 with an empty JSON store."""
    import sys
    from unittest.mock import MagicMock

    import src.api.approach_routes as ar
    from src.api.config import settings

    target_file = tmp_path / "cold_start_approach.json"
    monkeypatch.setenv("APPROACH_LOGS_PATH", str(target_file))
    monkeypatch.setenv("AWS_LAMBDA_FUNCTION_NAME", "leadforge-api-prod")
    monkeypatch.setattr(settings, "env", "production")

    class TransientS3Error(Exception):
        def __init__(self):
            super().__init__("ServiceUnavailable")
            self.response = {"Error": {"Code": "ServiceUnavailable"}, "ResponseMetadata": {"HTTPStatusCode": 503}}

    mock_s3 = MagicMock()
    mock_s3.download_file.side_effect = TransientS3Error()
    mock_boto3 = MagicMock()
    mock_boto3.client.return_value = mock_s3
    monkeypatch.setitem(sys.modules, "boto3", mock_boto3)

    if target_file.exists():
        target_file.unlink()
    ar._CACHED_DATA = None
    ar._CACHED_MTIME = None
    ar._CACHED_STORAGE_KEY = None
    ar._LAST_S3_SYNC = 0.0

    data = ar.load_approach_data()
    assert data["entities"] == {}
    mock_s3.upload_file.assert_not_called()

    # 404 / NoSuchKey DOES allow initial seed upload
    class NotFoundS3Error(Exception):
        def __init__(self):
            super().__init__("NoSuchKey")
            self.response = {"Error": {"Code": "NoSuchKey"}, "ResponseMetadata": {"HTTPStatusCode": 404}}

    if target_file.exists():
        target_file.unlink()
    ar._CACHED_DATA = None
    ar._CACHED_MTIME = None
    ar._LAST_S3_SYNC = 0.0
    mock_s3.download_file.side_effect = NotFoundS3Error()
    mock_s3.upload_file.reset_mock()

    ar.load_approach_data()
    mock_s3.upload_file.assert_called_once()


def test_bulk_statuses_augments_from_lead_tracker_sqlite_and_dsql(tmp_path, monkeypatch):
    """get_bulk_statuses must augment from lead_tracker_items in SQLite and DSQL (is_archived = FALSE) without ImportError."""
    import sqlite3

    from src.api import dsql_client
    from src.api.dsql_schema import init_dsql_tables
    from src.api.lead_tracker_db import create_lead, init_db

    # 1. SQLite mode: lead exists only in lead_tracker_items, NOT in approach_logs.json
    tracker_db = tmp_path / "bulk_sqlite_tracker.db"
    monkeypatch.setenv("LEAD_TRACKER_DB_PATH", str(tracker_db))
    init_db(tracker_db)
    create_lead(
        {
            "company_name": "SQLite Only Freight Co",
            "branch": "Mumbai",
            "assigned_to": "Snehal Birje",
            "assigned_to_email": "snehal.birje@jfll.com",
            "status": "Quoted",
            "feedback_notes": "Quoted BOM-HAM",
            "linked_entity_type": "datamyne",
            "linked_entity_id": "dm_sqlite_only_1",
        },
        db_path=tracker_db,
    )

    headers = _auth_header(email="snehal.birje@jfll.com", name="Snehal Birje", role="Commercial")
    res_sqlite = client.get("/api/v1/approach-logs/bulk-statuses?entity_type=datamyne", headers=headers)
    assert res_sqlite.status_code == 200
    body_sqlite = res_sqlite.json()
    assert body_sqlite["statuses"].get("dm_sqlite_only_1") == "Contacted"
    assert "sqlite only freight co" in body_sqlite["company_statuses"]

    # 2. DSQL mode: uses ROW_NUMBER() latest-per-entity on prospect_approach_logs and is_archived = FALSE on lead_tracker_items
    monkeypatch.delenv("LEAD_TRACKER_DB_PATH", raising=False)
    monkeypatch.delenv("LEAD_TRACKER_PATH", raising=False)
    dsql_db = tmp_path / "bulk_dsql.db"
    conn = sqlite3.connect(str(dsql_db), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    init_dsql_tables(conn)
    from src.api import session_store
    conn.execute(session_store._USER_SESSIONS_DDL)

    conn.execute(
        """
        INSERT INTO prospect_approach_logs (id, entity_type, entity_id, company_name, action, status, note, logged_by, logged_by_email, created_at)
        VALUES
            ('log_old', 'datamyne', 'dm_dsql_bulk', 'DSQL Bulk Co', 'Called customer', 'Contacted', 'Old note', 'Snehal', 'snehal.birje@jfll.com', '2026-12-01T10:00:00Z'),
            ('log_new', 'datamyne', 'dm_dsql_bulk', 'DSQL Bulk Co', 'Sent quote', 'In Progress', 'Latest note', 'Snehal', 'snehal.birje@jfll.com', '2026-12-02T10:00:00Z')
        """
    )
    conn.execute(
        """
        INSERT INTO lead_tracker_items (
            id, company_name, branch, assigned_to, assigned_to_email, assigned_date, status, transport_mode, routing_type,
            feedback_notes, linked_entity_type, linked_entity_id, created_at, updated_at, is_archived
        ) VALUES (
            'trk_dsql_bulk_1', 'DSQL Tracker Co', 'Mumbai', 'Snehal Birje', 'snehal.birje@jfll.com', '2026-12-01', 'Quoted', 'Air Freight', 'Freehand',
            'Tracker quote note', 'datamyne', 'dm_dsql_tracker_only', '2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z', FALSE
        )
        """
    )
    conn.commit()

    captured_sqls: list[str] = []
    orig_exec = dsql_client.execute_dsql_query

    def spy_exec(sql, params=None, fetch_all=True, max_retries=3):
        captured_sqls.append(sql)
        return orig_exec(sql, params=params, fetch_all=fetch_all, max_retries=max_retries)

    monkeypatch.setattr(dsql_client, "is_dsql_enabled", lambda: True)
    monkeypatch.setattr(dsql_client, "get_connection", lambda: conn)
    monkeypatch.setattr(dsql_client, "execute_dsql_query", spy_exec)

    dsql_headers = _auth_header(email="snehal.birje@jfll.com", name="Snehal Birje", role="Commercial")
    res_dsql = client.get("/api/v1/approach-logs/bulk-statuses?entity_type=datamyne", headers=dsql_headers)
    assert res_dsql.status_code == 200
    body_dsql = res_dsql.json()
    assert body_dsql["statuses"]["dm_dsql_bulk"] == "In Progress"
    assert body_dsql["notes"]["dm_dsql_bulk"] == "Latest note"
    assert "dm_dsql_tracker_only" in body_dsql["statuses"]
    assert any("ROW_NUMBER()" in s.upper() for s in captured_sqls)
    assert any("is_archived = FALSE" in s for s in captured_sqls)
    conn.close()


def test_dsql_authoritative_approach_history_funnel_and_write_failure(tmp_path, monkeypatch):
    """When DSQL is enabled, DSQL is authoritative for history/funnel-rank, computes previous_status/converted_at, and fails writes on DSQL error."""
    import sqlite3

    from src.api import dsql_client
    from src.api.approach_routes import save_approach_data
    from src.api.dsql_schema import init_dsql_tables

    dsql_db = tmp_path / "dsql_auth_approach.db"
    conn = sqlite3.connect(str(dsql_db), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    init_dsql_tables(conn)
    from src.api import session_store
    conn.execute(session_store._USER_SESSIONS_DDL)

    # Seed multi-step chronological timeline directly in DSQL (simulating writes from another Lambda)
    conn.execute(
        """
        INSERT INTO prospect_approach_logs (id, entity_type, entity_id, company_name, action, status, note, logged_by, logged_by_email, created_at)
        VALUES
            ('l1', 'datamyne', 'dm_auth_1', 'Auth Corp', 'Called customer', 'Contacted', 'First call', 'Snehal', 'snehal.birje@jfll.com', '2026-12-01T09:00:00+00:00'),
            ('l2', 'datamyne', 'dm_auth_1', 'Auth Corp', 'Held meeting', 'In Progress', 'Met logistics team', 'Snehal', 'snehal.birje@jfll.com', '2026-12-02T10:00:00+00:00')
        """
    )
    conn.commit()

    # Put STALE data in local JSON store to prove DSQL is authoritative
    save_approach_data(
        {
            "version": 1,
            "entities": {
                "datamyne:dm_auth_1": {
                    "entity_type": "datamyne",
                    "entity_id": "dm_auth_1",
                    "current_status": "Not Contacted",
                    "is_active_converted": False,
                    "logs": [],
                }
            },
        }
    )

    monkeypatch.setattr(dsql_client, "is_dsql_enabled", lambda: True)
    monkeypatch.setattr(dsql_client, "get_connection", lambda: conn)
    headers = _auth_header(email="snehal.birje@jfll.com", name="Snehal Birje", role="Commercial")

    # 1. GET history must read DSQL over stale JSON and compute previous_status properly
    hist_res = client.get("/api/v1/approach-logs/datamyne/dm_auth_1", headers=headers)
    assert hist_res.status_code == 200
    hist = hist_res.json()
    assert hist["current_status"] == "In Progress"
    assert len(hist["logs"]) == 2
    assert hist["logs"][0]["status"] == "In Progress"
    assert hist["logs"][0]["previous_status"] == "Contacted"
    assert hist["logs"][1]["status"] == "Contacted"
    assert hist["logs"][1]["previous_status"] == "Not Contacted"

    # 2. Backward funnel transition (In Progress -> Contacted without note) must be rejected using DSQL state
    bad_back = client.post(
        "/api/v1/approach-logs/datamyne/dm_auth_1",
        json={"action": "Called customer", "status": "Contacted", "note": None},
        headers=headers,
    )
    assert bad_back.status_code == 422

    # 3. Convert to active writes to DSQL and returns converted_at + previous_status
    conv_res = client.post(
        "/api/v1/approach-logs/datamyne/dm_auth_1/convert-to-active",
        json={"start_date": "2026-12-15", "note": "Signed SLA"},
        headers=headers,
    )
    assert conv_res.status_code == 200
    conv_body = conv_res.json()
    assert conv_body["is_active_converted"] is True
    assert conv_body["converted_at"] is not None
    assert conv_body["logs"][0]["previous_status"] == "In Progress"

    # Reload from DSQL only -> converted_at remains populated
    hist_after_conv = client.get("/api/v1/approach-logs/datamyne/dm_auth_1", headers=headers)
    assert hist_after_conv.status_code == 200
    assert hist_after_conv.json()["is_active_converted"] is True
    assert hist_after_conv.json()["converted_at"] is not None

    # 4. DSQL write failure must fail the HTTP request (503) instead of succeeding via /tmp JSON
    def broken_dsql_write(*_args, **_kwargs):
        raise RuntimeError("DSQL write failure")

    monkeypatch.setattr("src.api.approach_routes._write_approach_log_to_dsql", broken_dsql_write)
    fail_res = client.post(
        "/api/v1/approach-logs/datamyne/dm_auth_2",
        json={"action": "Called customer", "status": "Contacted", "note": "Should fail"},
        headers=headers,
    )
    assert fail_res.status_code == 503
    conn.close()


def test_bulk_statuses_scopes_tracker_leads_to_owner_and_supports_entity_ids(tmp_path, monkeypatch):
    """Non-admin callers only see their own tracked leads in /bulk-statuses; Admins see all."""
    db_file = tmp_path / "bulk_scope_tracker.db"
    monkeypatch.setenv("LEAD_TRACKER_DB_PATH", str(db_file))
    from src.api.auth import create_token
    from src.api.lead_tracker_db import create_lead, init_db
    from src.api.lead_tracker_routes import reset_tracker_cache

    reset_tracker_cache()
    init_db(db_file)

    create_lead(
        {
            "company_name": "Snehal Bulk Shipper",
            "assigned_to": "Snehal Birje",
            "assigned_to_email": "snehal.birje@jfll.com",
            "linked_entity_type": "datamyne",
            "linked_entity_id": "dm_snehal_only",
            "feedback_notes": "Snehal private note",
        },
        db_path=db_file,
    )
    create_lead(
        {
            "company_name": "Akash Bulk Shipper",
            "assigned_to": "Akash Dhara",
            "assigned_to_email": "akash.dhara@jfll.com",
            "linked_entity_type": "datamyne",
            "linked_entity_id": "dm_akash_only",
            "feedback_notes": "Akash secret note",
        },
        db_path=db_file,
    )

    tok_snehal, _ = create_token({"sub": "snehal.birje@jfll.com", "name": "Snehal Birje", "role": "Sales Representative"})
    tok_admin, _ = create_token({"sub": "deepak@jfll.com", "name": "Deepak", "role": "Root Admin"})

    res_snehal = client.get(
        "/api/v1/approach-logs/bulk-statuses?entity_type=datamyne",
        headers={"Authorization": f"Bearer {tok_snehal}"},
    )
    assert res_snehal.status_code == 200
    body_snehal = res_snehal.json()
    assert "dm_snehal_only" in body_snehal["statuses"]
    assert body_snehal["notes"].get("dm_snehal_only") == "Snehal private note"
    assert "dm_akash_only" not in body_snehal["statuses"]
    assert "dm_akash_only" not in body_snehal["notes"]
    assert "akash bulk shipper" not in body_snehal["company_notes"]

    res_admin = client.get(
        "/api/v1/approach-logs/bulk-statuses?entity_type=datamyne&entity_ids=dm_akash_only",
        headers={"Authorization": f"Bearer {tok_admin}"},
    )
    assert res_admin.status_code == 200
    body_admin = res_admin.json()
    assert "dm_akash_only" in body_admin["statuses"]
    assert body_admin["notes"].get("dm_akash_only") == "Akash secret note"
    assert "dm_snehal_only" not in body_admin["statuses"]


def test_sync_to_lead_tracker_creates_per_user_rows_and_isolates_logs(tmp_path, monkeypatch):
    """Akash and Snehal each get their own tracker row and see only their own approach logs; Admin sees both."""
    from src.api.auth import create_token
    from src.api.lead_tracker_db import get_all_leads, get_lead_by_id, init_db

    db_file = tmp_path / "tracker_per_user.db"
    init_db(db_file)
    monkeypatch.setattr("src.api.lead_tracker_routes._ensure_db_initialized", lambda: db_file)

    tok_akash, _ = create_token({"sub": "akash.dhara@jfll.com", "name": "Akash Dhara", "role": "Operations"})
    tok_snehal, _ = create_token({"sub": "snehal.birje@jfll.com", "name": "Snehal Birje", "role": "Commercial"})
    tok_deepak, _ = create_token({"sub": "deepak@jfll.com", "name": "Deepak Naidu", "role": "Tech Lead"})

    res_a = client.post(
        "/api/v1/approach-logs/hot_leads/401",
        json={
            "action": "Internal work (no customer contact)",
            "status": "Report Generated",
            "note": "Akash prepared deck",
            "company_name": "Overlap Guard Logistics",
        },
        headers={"Authorization": f"Bearer {tok_akash}"},
    )
    assert res_a.status_code == 200

    res_s = client.post(
        "/api/v1/approach-logs/hot_leads/401",
        json={
            "action": "Sent report",
            "status": "Report Sent",
            "note": "Snehal sent report",
            "company_name": "Overlap Guard Logistics",
        },
        headers={"Authorization": f"Bearer {tok_snehal}"},
    )
    assert res_s.status_code == 200

    # Akash sees only Report Generated in both Hot Leads and Lead Status Tracker
    bulk_a = client.get("/api/v1/approach-logs/bulk-statuses?entity_type=hot_leads&entity_ids=401", headers={"Authorization": f"Bearer {tok_akash}"}).json()
    assert bulk_a["statuses"].get("401") == "Report Generated"
    hist_a = client.get("/api/v1/approach-logs/hot_leads/401", headers={"Authorization": f"Bearer {tok_akash}"}).json()
    assert hist_a["current_status"] == "Report Generated"
    assert len(hist_a["logs"]) == 1

    # Snehal sees only Report Sent in both Hot Leads and Lead Status Tracker
    bulk_s = client.get("/api/v1/approach-logs/bulk-statuses?entity_type=hot_leads&entity_ids=401", headers={"Authorization": f"Bearer {tok_snehal}"}).json()
    assert bulk_s["statuses"].get("401") == "Report Sent"
    hist_s = client.get("/api/v1/approach-logs/hot_leads/401", headers={"Authorization": f"Bearer {tok_snehal}"}).json()
    assert hist_s["current_status"] == "Report Sent"
    assert len(hist_s["logs"]) == 1
    assert bulk_a["user_statuses"] == {}
    assert bulk_s["user_statuses"] == {}

    # Admin (Deepak) sees both users' tracker rows, both approach logs, and per-user breakdown in bulk-statuses
    bulk_admin = client.get("/api/v1/approach-logs/bulk-statuses?entity_type=hot_leads&entity_ids=401", headers={"Authorization": f"Bearer {tok_deepak}"}).json()
    per_user = {u["user_email"]: u["status"] for u in bulk_admin["user_statuses"]["401"]}
    assert per_user == {
        "akash.dhara@jfll.com": "Report Generated",
        "snehal.birje@jfll.com": "Report Sent",
    }
    all_rows = get_all_leads(db_path=db_file)
    assert len(all_rows) == 2
    by_email = {r["assigned_to_email"]: r["status"] for r in all_rows}
    assert by_email["akash.dhara@jfll.com"] == "Quoted"
    assert by_email["snehal.birje@jfll.com"] == "Report Sent"


def test_custom_external_company_creation_records_status_in_approach_log(clean_approach_store, tmp_path, monkeypatch):
    """Creating a custom/external company in Lead Tracker also records its status in approach logs."""
    from src.api.auth import create_token
    from src.api.lead_tracker_db import init_db

    db_file = tmp_path / "custom_external.db"
    init_db(db_file)
    monkeypatch.setattr("src.api.lead_tracker_routes._ensure_db_initialized", lambda: db_file)

    tok_snehal, _ = create_token({"sub": "snehal.birje@jfll.com", "name": "Snehal Birje", "role": "Commercial"})
    res = client.post(
        "/api/v1/lead-tracker",
        json={
            "company_name": "External Unlisted Cargo Pvt Ltd",
            "branch": "Mumbai",
            "status": "Report Sent",
            "linked_entity_type": "custom",
            "feedback_notes": "Sent rate sheet directly",
        },
        headers={"Authorization": f"Bearer {tok_snehal}"},
    )
    assert res.status_code == 201
    created = res.json()
    assert created["status"] == "Report Sent"
    assert created["assigned_to_email"] == "snehal.birje@jfll.com"

    hist = client.get(
        f"/api/v1/approach-logs/custom/{created['id']}",
        headers={"Authorization": f"Bearer {tok_snehal}"},
    )
    assert hist.status_code == 200
    body = hist.json()
    assert body["current_status"] == "Report Sent"
    assert len(body["logs"]) == 1
    assert body["logs"][0]["note"] == "Sent rate sheet directly"
    assert body["logs"][0]["salesperson_email"] == "snehal.birje@jfll.com"

    hist_admin = client.get("/api/v1/approach-logs/hot_leads/401", headers={"Authorization": f"Bearer {tok_deepak}"}).json()
    assert len(hist_admin["logs"]) == 2
    assert get_lead_by_id(all_rows[0]["id"], db_path=db_file) is not None


def test_sync_to_lead_tracker_owner_empty_note_preserves_notes_and_maps_report_sent(tmp_path, monkeypatch):
    """Owner logging Report Sent with empty note updates status to 'Report Sent' and keeps existing feedback_notes."""
    from src.api.auth import create_token
    from src.api.lead_tracker_db import create_lead, get_lead_by_id, init_db

    db_file = tmp_path / "tracker_report_sent.db"
    init_db(db_file)
    monkeypatch.setattr("src.api.lead_tracker_routes._ensure_db_initialized", lambda: db_file)

    lead = create_lead(
        {
            "company_name": "Report Sent Shippers",
            "assigned_to": "Akash Dhara",
            "assigned_to_email": "akash.dhara@jfll.com",
            "status": "Quoted",
            "linked_entity_type": "hot_leads",
            "linked_entity_id": "402",
            "feedback_notes": "Existing owner note",
        },
        db_path=db_file,
    )

    tok_akash, _ = create_token({"sub": "akash.dhara@jfll.com", "name": "Akash Dhara", "role": "Operations"})
    res = client.post(
        "/api/v1/approach-logs/hot_leads/402",
        json={
            "action": "Sent report",
            "status": "Report Sent",
            "note": None,
            "company_name": "Report Sent Shippers",
        },
        headers={"Authorization": f"Bearer {tok_akash}"},
    )
    assert res.status_code == 200

    updated = get_lead_by_id(lead["id"], db_path=db_file)
    assert updated is not None
    assert updated["status"] == "Report Sent"
    assert updated["feedback_notes"] == "Existing owner note"


def test_sync_to_lead_tracker_ignores_archived_leads(tmp_path, monkeypatch):
    """Archived tracker rows are ignored during sync so a new active row is created for the caller."""
    from src.api.auth import create_token
    from src.api.lead_tracker_db import create_lead, delete_lead, get_all_leads, get_lead_by_id, init_db

    db_file = tmp_path / "tracker_archived_ignore.db"
    init_db(db_file)
    monkeypatch.setattr("src.api.lead_tracker_routes._ensure_db_initialized", lambda: db_file)

    archived = create_lead(
        {
            "company_name": "Archived Freight Co",
            "assigned_to": "Snehal Birje",
            "assigned_to_email": "snehal.birje@jfll.com",
            "status": "On Hold",
            "linked_entity_type": "hot_leads",
            "linked_entity_id": "403",
        },
        db_path=db_file,
    )
    delete_lead(archived["id"], db_path=db_file)

    tok_akash, _ = create_token({"sub": "akash.dhara@jfll.com", "name": "Akash Dhara", "role": "Operations"})
    res = client.post(
        "/api/v1/approach-logs/hot_leads/403",
        json={
            "action": "Sent report",
            "status": "Report Sent",
            "company_name": "Archived Freight Co",
        },
        headers={"Authorization": f"Bearer {tok_akash}"},
    )
    assert res.status_code == 200

    old_row = get_lead_by_id(archived["id"], db_path=db_file)
    assert old_row is not None and old_row["status"] == "On Hold"

    active_leads = get_all_leads(db_path=db_file)
    assert len(active_leads) == 1
    assert active_leads[0]["assigned_to_email"] == "akash.dhara@jfll.com"
    assert active_leads[0]["status"] == "Report Sent"


def test_dsql_multi_user_approach_isolation(monkeypatch):
    """Non-admin users see only their own DSQL approach logs, statuses, and per-user previous_status."""
    import sqlite3

    from src.api import dsql_client, session_store
    from src.api.dsql_schema import init_dsql_tables

    conn = sqlite3.connect(":memory:", check_same_thread=False)
    conn.row_factory = sqlite3.Row
    init_dsql_tables(conn)
    conn.execute(session_store._USER_SESSIONS_DDL)
    monkeypatch.setattr(dsql_client, "is_dsql_enabled", lambda: True)
    monkeypatch.setattr(dsql_client, "get_connection", lambda: conn)

    try:
        akash_headers = _auth_header(email="akash.dhara@jfll.com", name="Akash Dhara", role="Operations")
        snehal_headers = _auth_header(email="snehal.birje@jfll.com", name="Snehal Birje", role="Commercial")
        admin_headers = _auth_header(email="deepak@jfll.com", name="Deepak Naidu", role="Tech Lead")

        # 1. Akash logs Report Generated
        res_akash = client.post(
            "/api/v1/approach-logs/datamyne/dm_dsql_iso_1",
            json={
                "action": "Internal work (no customer contact)",
                "status": "Report Generated",
                "note": "Akash generated trade report",
                "company_name": "DSQL Isolation Co",
            },
            headers=akash_headers,
        )
        assert res_akash.status_code == 200

        # 2. Snehal logs Report Sent on the same entity
        res_snehal = client.post(
            "/api/v1/approach-logs/datamyne/dm_dsql_iso_1",
            json={
                "action": "Sent report",
                "status": "Report Sent",
                "note": "Snehal sent report to client",
                "company_name": "DSQL Isolation Co",
            },
            headers=snehal_headers,
        )
        assert res_snehal.status_code == 200
        snehal_post = res_snehal.json()
        assert snehal_post["current_status"] == "Report Sent"
        assert len(snehal_post["logs"]) == 1
        assert snehal_post["logs"][0]["salesperson_email"] == "snehal.birje@jfll.com"
        assert snehal_post["logs"][0]["previous_status"] == "Not Contacted"

        # 3. Snehal's GET history contains only Snehal's log with previous_status == 'Not Contacted'
        res_snehal_get = client.get(
            "/api/v1/approach-logs/datamyne/dm_dsql_iso_1",
            headers=snehal_headers,
        )
        assert res_snehal_get.status_code == 200
        snehal_get = res_snehal_get.json()
        assert snehal_get["current_status"] == "Report Sent"
        assert len(snehal_get["logs"]) == 1
        assert snehal_get["logs"][0]["salesperson_email"] == "snehal.birje@jfll.com"
        assert snehal_get["logs"][0]["previous_status"] == "Not Contacted"

        # 4. Akash's GET history and /bulk-statuses show only Report Generated
        res_akash_get = client.get(
            "/api/v1/approach-logs/datamyne/dm_dsql_iso_1",
            headers=akash_headers,
        )
        assert res_akash_get.status_code == 200
        akash_get = res_akash_get.json()
        assert akash_get["current_status"] == "Report Generated"
        assert len(akash_get["logs"]) == 1
        assert akash_get["logs"][0]["salesperson_email"] == "akash.dhara@jfll.com"
        assert akash_get["logs"][0]["previous_status"] == "Not Contacted"

        res_akash_bulk = client.get(
            "/api/v1/approach-logs/bulk-statuses?entity_type=datamyne&entity_ids=dm_dsql_iso_1",
            headers=akash_headers,
        )
        assert res_akash_bulk.status_code == 200
        akash_bulk = res_akash_bulk.json()
        assert akash_bulk["statuses"].get("dm_dsql_iso_1") == "Report Generated"

        # 5. Deepak (Admin) sees both logs in GET history
        res_admin_get = client.get(
            "/api/v1/approach-logs/datamyne/dm_dsql_iso_1",
            headers=admin_headers,
        )
        assert res_admin_get.status_code == 200
        admin_get = res_admin_get.json()
        assert len(admin_get["logs"]) == 2
        emails = {entry["salesperson_email"] for entry in admin_get["logs"]}
        assert emails == {"akash.dhara@jfll.com", "snehal.birje@jfll.com"}
        for entry in admin_get["logs"]:
            assert entry["previous_status"] == "Not Contacted"
    finally:
        conn.close()


def test_backfill_missing_per_user_tracker_rows_is_idempotent(clean_approach_store, tmp_path):
    """Backfills Snehal's historical Report Sent log into Lead Tracker without duplicating Akash's existing row."""
    from src.api.approach_routes import backfill_missing_per_user_tracker_rows, save_approach_data
    from src.api.lead_tracker_db import create_lead, get_all_leads, init_db

    db_file = tmp_path / "backfill_tracker.db"
    init_db(db_file)

    # Akash already has a tracker row for company 501 that was previously overwritten to Report Sent
    create_lead(
        {
            "company_name": "Backfill Cargo Ltd",
            "assigned_to": "Akash Dhara",
            "assigned_to_email": "akash.dhara@jfll.com",
            "status": "Report Sent",
            "linked_entity_type": "hot_leads",
            "linked_entity_id": "501",
        },
        db_path=db_file,
    )

    # Historical approach logs contain both Akash's Report Generated and Snehal's Report Sent
    save_approach_data(
        {
            "version": 1,
            "entities": {
                "hot_leads:501": {
                    "entity_type": "hot_leads",
                    "entity_id": "501",
                    "company_name": "Backfill Cargo Ltd",
                    "current_status": "Report Sent",
                    "logs": [
                        {
                            "id": "b1",
                            "action": "Internal work (no customer contact)",
                            "previous_status": "Not Contacted",
                            "status": "Report Generated",
                            "note": "Akash generated",
                            "company_name": "Backfill Cargo Ltd",
                            "salesperson_name": "Akash Dhara",
                            "salesperson_email": "akash.dhara@jfll.com",
                            "created_at": "2026-12-16T09:00:00Z",
                        },
                        {
                            "id": "b2",
                            "action": "Sent report",
                            "previous_status": "Not Contacted",
                            "status": "Report Sent",
                            "note": "Snehal sent",
                            "company_name": "Backfill Cargo Ltd",
                            "salesperson_name": "Snehal Birje",
                            "salesperson_email": "snehal.birje@jfll.com",
                            "created_at": "2026-12-16T10:00:00Z",
                        },
                    ],
                }
            },
        }
    )

    created_first = backfill_missing_per_user_tracker_rows(db_path=db_file)
    assert created_first == 2

    # Second run is idempotent
    created_second = backfill_missing_per_user_tracker_rows(db_path=db_file)
    assert created_second == 0

    rows = get_all_leads(db_path=db_file)
    assert len(rows) == 2
    by_email = {r["assigned_to_email"]: r for r in rows}
    assert by_email["akash.dhara@jfll.com"]["status"] == "Quoted"
    assert by_email["snehal.birje@jfll.com"]["status"] == "Report Sent"
    assert by_email["snehal.birje@jfll.com"]["feedback_notes"] == "Snehal sent"


def test_backfill_migrates_akash_pre_separation_report_sent_to_report_generated(clean_approach_store, tmp_path):
    """Migrates Akash's pre-78142ce 'Report Sent' (aliased Report Generated) logs to 'Report Generated' / 'Quoted'."""
    from src.api.approach_routes import backfill_missing_per_user_tracker_rows, load_approach_data, save_approach_data
    from src.api.lead_tracker_db import create_lead, get_all_leads, init_db

    db_file = tmp_path / "akash_migrate.db"
    init_db(db_file)

    create_lead(
        {
            "company_name": "EMO TRANS LOGISTICS INDIA PRIVATE LIMITED",
            "assigned_to": "Akash Dhara",
            "assigned_to_email": "akash.dhara@jfll.com",
            "status": "Report Sent",
            "linked_entity_type": "hot_leads",
            "linked_entity_id": "1",
        },
        db_path=db_file,
    )

    save_approach_data(
        {
            "version": 1,
            "entities": {
                "hot_leads:1": {
                    "entity_type": "hot_leads",
                    "entity_id": "1",
                    "company_name": "EMO TRANS LOGISTICS INDIA PRIVATE LIMITED",
                    "current_status": "Report Sent",
                    "logs": [
                        {
                            "id": "old-akash-1",
                            "action": "Sent report",
                            "previous_status": "Not Contacted",
                            "status": "Report Sent",
                            "note": "Akash generated before split",
                            "company_name": "EMO TRANS LOGISTICS INDIA PRIVATE LIMITED",
                            "salesperson_name": "Akash Dhara",
                            "salesperson_email": "akash.dhara@jfll.com",
                            "created_at": "2026-12-16T10:00:00Z",
                        },
                        {
                            "id": "snehal-1",
                            "action": "Sent report",
                            "previous_status": "Not Contacted",
                            "status": "Report Sent",
                            "note": "Snehal sent",
                            "company_name": "EMO TRANS LOGISTICS INDIA PRIVATE LIMITED",
                            "salesperson_name": "Snehal Birje",
                            "salesperson_email": "snehal.birje@jfll.com",
                            "created_at": "2026-12-17T07:00:00Z",
                        },
                    ],
                }
            },
        }
    )

    backfill_missing_per_user_tracker_rows(db_path=db_file)

    data = load_approach_data()
    logs = data["entities"]["hot_leads:1"]["logs"]
    assert logs[0]["status"] == "Report Generated"
    assert logs[1]["status"] == "Report Sent"

    rows = get_all_leads(db_path=db_file)
    by_email = {r["assigned_to_email"]: r["status"] for r in rows}
    assert by_email["akash.dhara@jfll.com"] == "Quoted"
    assert by_email["snehal.birje@jfll.com"] == "Report Sent"


def test_custom_external_company_creation_records_status_in_approach_log(clean_approach_store, tmp_path, monkeypatch):
    """Creating a custom/external company in Lead Tracker also records its status in approach logs."""
    from src.api.auth import create_token
    from src.api.lead_tracker_db import init_db

    db_file = tmp_path / "custom_external.db"
    init_db(db_file)
    monkeypatch.setattr("src.api.lead_tracker_routes._ensure_db_initialized", lambda: db_file)

    tok_snehal, _ = create_token({"sub": "snehal.birje@jfll.com", "name": "Snehal Birje", "role": "Commercial"})
    res = client.post(
        "/api/v1/lead-tracker",
        json={
            "company_name": "External Unlisted Cargo Pvt Ltd",
            "branch": "Mumbai",
            "status": "Report Sent",
            "linked_entity_type": "custom",
            "feedback_notes": "Sent rate sheet directly",
        },
        headers={"Authorization": f"Bearer {tok_snehal}"},
    )
    assert res.status_code == 201
    created = res.json()
    assert created["status"] == "Report Sent"
    assert created["assigned_to_email"] == "snehal.birje@jfll.com"

    hist = client.get(
        f"/api/v1/approach-logs/custom/{created['id']}",
        headers={"Authorization": f"Bearer {tok_snehal}"},
    )
    assert hist.status_code == 200
    body = hist.json()
    assert body["current_status"] == "Report Sent"
    assert len(body["logs"]) == 1
    assert body["logs"][0]["note"] == "Sent rate sheet directly"
    assert body["logs"][0]["salesperson_email"] == "snehal.birje@jfll.com"


def test_seed_snehal_phase2_approach_logs_is_idempotent_in_dsql(monkeypatch):
    """Cold-start DSQL seed inserts all 24 Snehal Phase 2 logs once and skips on repeat runs."""
    import sqlite3

    from src.api import dsql_client
    from src.api.approach_routes import (
        backfill_missing_per_user_tracker_rows,
        seed_snehal_phase2_approach_logs_if_missing,
    )
    from src.api.dsql_schema import init_dsql_tables

    conn = sqlite3.connect(":memory:", check_same_thread=False)
    conn.row_factory = sqlite3.Row
    init_dsql_tables(conn)
    monkeypatch.setattr(dsql_client, "is_dsql_enabled", lambda: True)
    monkeypatch.setattr(dsql_client, "get_connection", lambda: conn)

    try:
        first_seeded = seed_snehal_phase2_approach_logs_if_missing()
        assert first_seeded == 24

        second_seeded = seed_snehal_phase2_approach_logs_if_missing()
        assert second_seeded == 0

        created_tracker = backfill_missing_per_user_tracker_rows(db_path=None)
        assert created_tracker == 24

        # Repeat backfill does not duplicate tracker rows
        assert backfill_missing_per_user_tracker_rows(db_path=None) == 0

        rows = conn.execute(
            "SELECT company_name, status, assigned_to_email FROM lead_tracker_items"
        ).fetchall()
        assert len(rows) == 24
        assert all(r["assigned_to_email"] == "snehal.birje@jfll.com" for r in rows)
        by_name = {r["company_name"]: r["status"] for r in rows}
        assert by_name["R.S. ENTERPRISES"] == "Won"
        assert by_name["NESTLE INDIA LIMITED"] == "Closed / Lost"
        assert by_name["MACLEODS PHARMACEUTICALS LTD"] == "Meeting Scheduled"
        assert by_name["LA RENON HEALTHCARE PRIVATE LIMITED"] == "On Hold"
        assert by_name["MARUDHAR IMPEX"] == "Contacted"
    finally:
        conn.close()


def test_report_sent_recipient_and_branch_persist_and_sync_to_tracker(clean_approach_store, tmp_path, monkeypatch):
    """Logging Report Sent with report_sent_to and report_sent_branch persists in approach log and syncs to tracker."""
    from src.api.auth import create_token
    from src.api.lead_tracker_db import get_all_leads, init_db

    db_file = tmp_path / "tracker_report_meta.db"
    init_db(db_file)
    monkeypatch.setattr("src.api.lead_tracker_routes._ensure_db_initialized", lambda: db_file)

    tok_snehal, _ = create_token({"sub": "snehal.birje@jfll.com", "name": "Snehal Birje", "role": "Commercial"})
    res = client.post(
        "/api/v1/approach-logs/datamyne/dm-bra-00292",
        json={
            "action": "Sent report",
            "status": "Report Sent",
            "note": "Shared quotation + lane brief",
            "company_name": "ALTHAIA INDUSTRIA FARMACEUTICA",
            "report_sent_to": "Maira Carrara",
            "report_sent_branch": "Delhi NCR",
        },
        headers={"Authorization": f"Bearer {tok_snehal}"},
    )
    assert res.status_code == 200
    hist = res.json()
    assert hist["logs"][0]["report_sent_to"] == "Maira Carrara"
    assert hist["logs"][0]["report_sent_branch"] == "New Delhi Branch"

    rows = get_all_leads(db_path=db_file)
    assert len(rows) == 1
    assert rows[0]["report_sent_to"] == "Maira Carrara"
    assert rows[0]["report_sent_branch"] == "New Delhi Branch"
    assert rows[0]["country"] == "Brazil"


def test_backfill_syncs_report_sent_meta_onto_existing_datamyne_tracker_row(clean_approach_store, tmp_path):
    """backfill_missing_per_user_tracker_rows propagates report_sent_to and report_sent_branch onto existing DataMyne rows."""
    import json
    from src.api.approach_routes import backfill_missing_per_user_tracker_rows
    from src.api.lead_tracker_db import create_lead, get_lead_by_id, init_db

    db_file = tmp_path / "tracker_backfill_meta.db"
    init_db(db_file)
    existing = create_lead(
        {
            "company_name": "ALTHAIA INDUSTRIA FARMACEUTICA",
            "assigned_to": "Snehal Birje",
            "assigned_to_email": "snehal.birje@jfll.com",
            "status": "Report Sent",
            "linked_entity_type": "datamyne",
            "linked_entity_id": "dm-bra-00292",
            "report_sent_to": None,
            "report_sent_branch": None,
        },
        db_path=db_file,
    )
    clean_approach_store.write_text(
        json.dumps(
            {
                "entities": {
                    "datamyne:dm-bra-00292": {
                        "entity_type": "datamyne",
                        "entity_id": "dm-bra-00292",
                        "company_name": "ALTHAIA INDUSTRIA FARMACEUTICA",
                        "current_status": "Report Sent",
                        "logs": [
                            {
                                "id": "log-bra-1",
                                "action": "Sent report",
                                "previous_status": "Report Generated",
                                "status": "Report Sent",
                                "note": "Sent report",
                                "report_sent_to": "Maira Carrara",
                                "report_sent_branch": "Mumbai",
                                "salesperson_name": "Snehal Birje",
                                "salesperson_email": "snehal.birje@jfll.com",
                                "created_at": "2026-12-28T12:00:00+00:00",
                            }
                        ],
                    }
                }
            }
        ),
        encoding="utf-8",
    )

    updated_count = backfill_missing_per_user_tracker_rows(db_path=db_file)
    assert updated_count >= 1
    refreshed = get_lead_by_id(existing["id"], db_path=db_file)
    assert refreshed["report_sent_to"] == "Maira Carrara"
    assert refreshed["report_sent_branch"] == "Mumbai Branch"


def test_remove_deepak_emo_trans_test_log_in_dsql(monkeypatch):
    """Idempotently removes Deepak Naidu's EMO Trans test logs/tracker rows in DSQL without touching Akash/Snehal or other companies."""
    import sqlite3

    from src.api import dsql_client
    from src.api.approach_routes import (
        backfill_missing_per_user_tracker_rows,
        remove_deepak_emo_trans_test_log,
    )
    from src.api.dsql_schema import init_dsql_tables

    conn = sqlite3.connect(":memory:", check_same_thread=False)
    conn.row_factory = sqlite3.Row
    init_dsql_tables(conn)
    monkeypatch.setattr(dsql_client, "is_dsql_enabled", lambda: True)
    monkeypatch.setattr(dsql_client, "get_connection", lambda: conn)

    try:
        # 1. Seed prospect_approach_logs: Deepak EMO (2 variants), Akash EMO, Snehal EMO, Deepak ACME
        conn.executemany(
            """
            INSERT INTO prospect_approach_logs (
                id, entity_type, entity_id, company_name, action, status, note,
                report_sent_to, report_sent_branch, logged_by, logged_by_email, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                ("log-dpk-emo-1", "hot_lead", "hl-emo-1", "EMO TRANS LOGISTICS INDIA PRIVATE LIMITED", "Sent report", "Report Sent", "testing feature", "Test Recip", "Mumbai", "Deepak Naidu", "deepak@jfll.com", "2026-12-29T08:00:00+00:00"),
                ("log-dpk-emo-2", "custom", "cust-emo-1", "EMO Trans", "Initial approach", "Contacted", "testing custom", "", "", "Deepak Naidu", "deepak.naidu@jfll.com", "2026-12-29T08:05:00+00:00"),
                ("log-aka-emo-1", "hot_lead", "hl-emo-1", "EMO TRANS LOGISTICS INDIA PRIVATE LIMITED", "Report generated", "Report Generated", "Akash prepared report", "", "", "Akash Dhara", "akash.dhara@jfll.com", "2026-12-16T09:00:00+00:00"),
                ("log-snh-emo-1", "hot_lead", "hl-emo-1", "EMO TRANS LOGISTICS INDIA PRIVATE LIMITED", "Sent report", "Report Sent", "Snehal sent report", "Client A", "Delhi", "Snehal Birje", "snehal.birje@jfll.com", "2026-12-18T10:00:00+00:00"),
                ("log-dpk-acme-1", "datamyne", "dm-acme-1", "ACME PHARMA LTD", "Initial approach", "Contacted", "unrelated company", "", "", "Deepak Naidu", "deepak@jfll.com", "2026-12-28T10:00:00+00:00"),
            ],
        )

        # 2. Seed lead_tracker_items + lead_tracker_activities
        conn.executemany(
            """
            INSERT INTO lead_tracker_items (
                id, company_name, branch, assigned_to, assigned_to_email, status,
                transport_mode, routing_type, linked_entity_type, linked_entity_id,
                created_at, updated_at, is_archived
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                ("trk-dpk-emo-1", "EMO TRANS LOGISTICS INDIA PRIVATE LIMITED", "Mumbai", "Deepak Naidu", "deepak@jfll.com", "Report Sent", "Air", "Import", "hot_lead", "hl-emo-1", "2026-12-29T08:00:00+00:00", "2026-12-29T08:00:00+00:00", False),
                ("trk-dpk-emo-2", "EMO Trans", "Mumbai", "Deepak Naidu", "deepak.naidu@jfll.com", "Contacted", "Air", "Import", "custom", "cust-emo-1", "2026-12-29T08:05:00+00:00", "2026-12-29T08:05:00+00:00", False),
                ("trk-aka-emo-1", "EMO TRANS LOGISTICS INDIA PRIVATE LIMITED", "Mumbai", "Akash Dhara", "akash.dhara@jfll.com", "Report Generated", "Air", "Import", "hot_lead", "hl-emo-1", "2026-12-16T09:00:00+00:00", "2026-12-16T09:00:00+00:00", False),
                ("trk-snh-emo-1", "EMO TRANS LOGISTICS INDIA PRIVATE LIMITED", "Mumbai", "Snehal Birje", "snehal.birje@jfll.com", "Report Sent", "Air", "Import", "hot_lead", "hl-emo-1", "2026-12-18T10:00:00+00:00", "2026-12-18T10:00:00+00:00", False),
                ("trk-dpk-acme-1", "ACME PHARMA LTD", "Mumbai", "Deepak Naidu", "deepak@jfll.com", "Contacted", "Air", "Import", "datamyne", "dm-acme-1", "2026-12-28T10:00:00+00:00", "2026-12-28T10:00:00+00:00", False),
            ],
        )
        conn.executemany(
            """
            INSERT INTO lead_tracker_activities (
                id, lead_id, timestamp, author_name, author_email, action, old_status, new_status, notes
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                ("act-dpk-emo-1", "trk-dpk-emo-1", "2026-12-29T08:00:00+00:00", "Deepak Naidu", "deepak@jfll.com", "Approach Sync", None, "Report Sent", "testing feature"),
                ("act-dpk-shared-1", "trk-snh-emo-1", "2026-12-29T08:02:00+00:00", "Deepak Naidu", "deepak@jfll.com", "Approach Sync", "Report Sent", "Report Sent", "stray test activity"),
                ("act-snh-emo-1", "trk-snh-emo-1", "2026-12-18T10:00:00+00:00", "Snehal Birje", "snehal.birje@jfll.com", "Approach Sync", None, "Report Sent", "Snehal sent report"),
                ("act-dpk-acme-1", "trk-dpk-acme-1", "2026-12-28T10:00:00+00:00", "Deepak Naidu", "deepak@jfll.com", "Approach Sync", None, "Contacted", "unrelated"),
            ],
        )
        conn.commit()

        removed = remove_deepak_emo_trans_test_log(db_path=None)
        assert removed > 0

        # Idempotent repeat run returns 0
        assert remove_deepak_emo_trans_test_log(db_path=None) == 0

        # Backfill afterwards must not recreate Deepak's EMO Trans row
        backfill_missing_per_user_tracker_rows(db_path=None)

        remaining_logs = {
            r["id"]
            for r in conn.execute("SELECT id FROM prospect_approach_logs").fetchall()
        }
        assert remaining_logs == {"log-aka-emo-1", "log-snh-emo-1", "log-dpk-acme-1"}

        remaining_items = {
            r["id"]
            for r in conn.execute("SELECT id FROM lead_tracker_items").fetchall()
        }
        assert remaining_items == {"trk-aka-emo-1", "trk-snh-emo-1", "trk-dpk-acme-1"}

        remaining_acts = {
            r["id"]
            for r in conn.execute("SELECT id FROM lead_tracker_activities").fetchall()
        }
        assert remaining_acts == {"act-snh-emo-1", "act-dpk-acme-1"}
    finally:
        conn.close()


def test_remove_deepak_emo_trans_test_log_in_json_and_sqlite(clean_approach_store, tmp_path):
    """Idempotently removes Deepak Naidu's EMO Trans logs from JSON store and SQLite tracker DB while keeping other reps intact."""
    from src.api.approach_routes import (
        load_approach_data,
        remove_deepak_emo_trans_test_log,
        save_approach_data,
    )
    from src.api.lead_tracker_db import (
        create_lead,
        get_activities_for_lead,
        get_all_leads,
        init_db,
    )

    db_file = tmp_path / "tracker_emo_cleanup.db"
    init_db(db_file)

    save_approach_data(
        {
            "version": 1,
            "entities": {
                "hot_lead:hl-emo-1": {
                    "entity_type": "hot_lead",
                    "entity_id": "hl-emo-1",
                    "company_name": "EMO TRANS LOGISTICS INDIA PRIVATE LIMITED",
                    "current_status": "Rate Quoted",
                    "is_active_converted": False,
                    "logs": [
                        {
                            "id": "log-snh-1",
                            "action": "Sent report",
                            "status": "Report Sent",
                            "note": "Snehal real log",
                            "salesperson_name": "Snehal Birje",
                            "salesperson_email": "snehal.birje@jfll.com",
                            "created_at": "2026-12-18T10:00:00+00:00",
                        },
                        {
                            "id": "log-dpk-1",
                            "action": "Quoted rate",
                            "status": "Rate Quoted",
                            "note": "Deepak test log",
                            "salesperson_name": "Deepak Naidu",
                            "salesperson_email": "deepak@jfll.com",
                            "created_at": "2026-12-29T09:00:00+00:00",
                        },
                    ],
                },
                "custom:cust-emo-only": {
                    "entity_type": "custom",
                    "entity_id": "cust-emo-only",
                    "company_name": "EMO Trans",
                    "current_status": "Contacted",
                    "is_active_converted": False,
                    "logs": [
                        {
                            "id": "log-dpk-only",
                            "action": "Initial approach",
                            "status": "Contacted",
                            "note": "Deepak custom test",
                            "salesperson_name": "Deepak Naidu",
                            "salesperson_email": "deepak@jfll.com",
                            "created_at": "2026-12-29T09:05:00+00:00",
                        }
                    ],
                },
            },
        }
    )

    dpk_emo = create_lead(
        {
            "company_name": "EMO TRANS LOGISTICS INDIA PRIVATE LIMITED",
            "assigned_to": "Deepak Naidu",
            "assigned_to_email": "deepak@jfll.com",
            "status": "Rate Quoted",
            "linked_entity_type": "hot_lead",
            "linked_entity_id": "hl-emo-1",
        },
        db_path=db_file,
    )
    snh_emo = create_lead(
        {
            "company_name": "EMO TRANS LOGISTICS INDIA PRIVATE LIMITED",
            "assigned_to": "Snehal Birje",
            "assigned_to_email": "snehal.birje@jfll.com",
            "status": "Report Sent",
            "linked_entity_type": "hot_lead",
            "linked_entity_id": "hl-emo-1",
        },
        db_path=db_file,
    )
    dpk_other = create_lead(
        {
            "company_name": "ACME PHARMA LTD",
            "assigned_to": "Deepak Naidu",
            "assigned_to_email": "deepak@jfll.com",
            "status": "Contacted",
        },
        db_path=db_file,
    )

    removed = remove_deepak_emo_trans_test_log(db_path=db_file)
    assert removed > 0
    assert remove_deepak_emo_trans_test_log(db_path=db_file) == 0

    store = load_approach_data()
    assert "custom:cust-emo-only" not in store["entities"]
    shared = store["entities"]["hot_lead:hl-emo-1"]
    assert len(shared["logs"]) == 1
    assert shared["logs"][0]["id"] == "log-snh-1"
    assert shared["current_status"] == "Report Sent"

    leads = get_all_leads(db_path=db_file)
    lead_ids = {l["id"] for l in leads}
    assert dpk_emo["id"] not in lead_ids
    assert snh_emo["id"] in lead_ids
    assert dpk_other["id"] in lead_ids
    assert get_activities_for_lead(dpk_emo["id"], db_path=db_file) == []


def test_backfill_branch_from_assignee_and_logs_in_dsql(monkeypatch):
    """Idempotently aligns report_sent_branch and lead branch with assignee/coordinator branch in Aurora DSQL."""
    import sqlite3

    from src.api import dsql_client
    from src.api.approach_routes import backfill_branch_from_assignee_and_logs
    from src.api.dsql_schema import init_dsql_tables

    conn = sqlite3.connect(":memory:", check_same_thread=False)
    conn.row_factory = sqlite3.Row
    init_dsql_tables(conn)
    monkeypatch.setattr(dsql_client, "is_dsql_enabled", lambda: True)
    monkeypatch.setattr(dsql_client, "get_connection", lambda: conn)

    try:
        conn.executemany(
            """
            INSERT INTO prospect_approach_logs (
                id, entity_type, entity_id, company_name, action, status, note,
                report_sent_to, report_sent_branch, logged_by, logged_by_email, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                ("l1", "datamyne", "dm-1", "COMP ONE", "Sent report", "Report Sent", "", "Hetal Shah", "Mumbai", "Snehal Birje", "snehal.birje@jfll.com", "2026-12-28T10:00:00+00:00"),
                ("l2", "datamyne", "dm-2", "COMP TWO", "Sent report", "Report Sent", "", "Alexander", "", "Akash Dhara", "akash.dhara@jfll.com", "2026-12-28T10:05:00+00:00"),
                ("l3", "datamyne", "dm-3", "COMP THREE", "Sent report", "Report Sent", "", "", "Calicut", "Snehal Birje", "snehal.birje@jfll.com", "2026-12-28T10:10:00+00:00"),
                ("l4", "datamyne", "dm-4", "COMP FOUR", "Sent report", "Report Sent", "", "Maira Carrara", "Delhi NCR", "Snehal Birje", "snehal.birje@jfll.com", "2026-12-28T10:15:00+00:00"),
            ],
        )
        conn.executemany(
            """
            INSERT INTO lead_tracker_items (
                id, company_name, branch, assigned_to, assigned_to_email, status,
                transport_mode, routing_type, linked_entity_type, linked_entity_id,
                report_sent_to, report_sent_branch, created_at, updated_at, is_archived
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                ("t1", "COMP ONE", "Mumbai", "Sidhartha Charan Jana", "sidhartha.jana@jfll.com", "Report Sent", "Air Freight", "Freehand", "datamyne", "dm-1", "Hetal Shah", "Mumbai", "2026-12-28T10:00:00+00:00", "2026-12-28T10:00:00+00:00", False),
                ("t2", "COMP TWO", "Brazil Region", "Akash Dhara", "akash.dhara@jfll.com", "Report Sent", "Ocean FCL", "Freehand", "datamyne", "dm-2", "Alexander", "", "2026-12-28T10:05:00+00:00", "2026-12-28T10:05:00+00:00", False),
                ("t3", "COMP THREE", "Mumbai", "Irfan Buran Shaikh", "irfan.shaikh@jfll.com", "Report Sent", "Air Freight", "Freehand", "datamyne", "dm-3", "", "Calicut", "2026-12-28T10:10:00+00:00", "2026-12-28T10:10:00+00:00", False),
                ("t4", "COMP FOUR", "Mumbai", "Snehal Birje", "snehal.birje@jfll.com", "Report Sent", "Air Freight", "Freehand", "datamyne", "dm-4", "Maira Carrara", "Delhi NCR", "2026-12-28T10:15:00+00:00", "2026-12-28T10:15:00+00:00", False),
            ],
        )
        conn.commit()

        updated = backfill_branch_from_assignee_and_logs(db_path=None)
        assert updated > 0
        # Repeat run is strictly idempotent
        assert backfill_branch_from_assignee_and_logs(db_path=None) == 0

        logs_by_id = {
            r["id"]: dict(r)
            for r in conn.execute("SELECT id, report_sent_to, report_sent_branch FROM prospect_approach_logs").fetchall()
        }
        assert logs_by_id["l1"]["report_sent_branch"] == "Ahmedabad Branch"
        assert logs_by_id["l2"]["report_sent_to"] == "Alexandre Veneziani"
        assert logs_by_id["l2"]["report_sent_branch"] == "Brazil"
        assert logs_by_id["l3"]["report_sent_to"] == "Ranjith Kaniyil"
        assert logs_by_id["l3"]["report_sent_branch"] == "Calicut Branch"
        assert logs_by_id["l4"]["report_sent_to"] == "Maira Carrara"
        assert logs_by_id["l4"]["report_sent_branch"] == "New Delhi Branch"

        items_by_id = {
            r["id"]: dict(r)
            for r in conn.execute("SELECT id, branch, report_sent_to, report_sent_branch FROM lead_tracker_items").fetchall()
        }
        assert items_by_id["t1"]["branch"] == "New Delhi Branch"
        assert items_by_id["t1"]["report_sent_branch"] == "Ahmedabad Branch"
        assert items_by_id["t2"]["branch"] == "Brazil"
        assert items_by_id["t2"]["report_sent_to"] == "Alexandre Veneziani"
        assert items_by_id["t2"]["report_sent_branch"] == "Brazil"
        assert items_by_id["t3"]["branch"] == "Mumbai Branch - Perishables"
        assert items_by_id["t3"]["report_sent_to"] == "Ranjith Kaniyil"
        assert items_by_id["t4"]["branch"] == "Mumbai Branch"
        assert items_by_id["t4"]["report_sent_branch"] == "New Delhi Branch"
    finally:
        conn.close()


def test_backfill_branch_from_assignee_and_logs_in_json_and_sqlite(clean_approach_store, tmp_path, monkeypatch):
    """Aligns JSON approach logs, SQLite tracker rows, and new approach sync branch to the assignee's branch."""
    from src.api.approach_models import SalesStatus
    from src.api.approach_routes import (
        _sync_to_lead_tracker,
        backfill_branch_from_assignee_and_logs,
        load_approach_data,
        save_approach_data,
    )
    from src.api.lead_tracker_db import create_lead, get_all_leads, get_lead_by_id, init_db

    db_file = tmp_path / "tracker_branch_sync.db"
    init_db(db_file)

    save_approach_data(
        {
            "version": 1,
            "entities": {
                "datamyne:dm-hetal-1": {
                    "entity_type": "datamyne",
                    "entity_id": "dm-hetal-1",
                    "company_name": "SUN PHARMA",
                    "current_status": "Report Sent",
                    "is_active_converted": False,
                    "logs": [
                        {
                            "id": "log-h1",
                            "action": "Sent report",
                            "status": "Report Sent",
                            "note": "Sent to Hetal",
                            "report_sent_to": "Hetal Shah",
                            "report_sent_branch": "Mumbai",
                            "salesperson_name": "Snehal Birje",
                            "salesperson_email": "snehal.birje@jfll.com",
                            "created_at": "2026-12-28T10:00:00+00:00",
                        }
                    ],
                }
            },
        }
    )

    tyra_lead = create_lead(
        {
            "company_name": "TYRA TEST CORP",
            "assigned_to": "Tyra Theknath",
            "assigned_to_email": "tyra.theknath@jfll.com",
            "branch": "Delhi",
            "status": "Report Sent",
            "report_sent_to": "Sidhartha Charan Jana",
            "report_sent_branch": "Mumbai",
        },
        db_path=db_file,
    )

    updated = backfill_branch_from_assignee_and_logs(db_path=db_file)
    assert updated > 0
    assert backfill_branch_from_assignee_and_logs(db_path=db_file) == 0

    store = load_approach_data()
    assert store["entities"]["datamyne:dm-hetal-1"]["logs"][0]["report_sent_branch"] == "Ahmedabad Branch"

    refreshed = get_lead_by_id(tyra_lead["id"], db_path=db_file)
    assert refreshed["branch"] == "Mumbai Branch"
    assert refreshed["report_sent_branch"] == "New Delhi Branch"

    # New sync for Akash logging a Brazil lead with Alexander/Brazil Region maps both to 'Brazil'
    monkeypatch.setenv("LEAD_TRACKER_DB_PATH", str(db_file))
    _sync_to_lead_tracker(
        entity_type="datamyne",
        entity_id="dm-bra-00292",
        company_name="ALTHAIA INDUSTRIA FARMACEUTICA",
        status=SalesStatus.REPORT_SENT,
        action="Sent report",
        note="Sent to Brazil",
        user_name="Akash Dhara",
        user_email="akash.dhara@jfll.com",
        report_sent_to="Alexander",
        report_sent_branch="Brazil Region",
    )
    leads = get_all_leads(db_path=db_file)
    akash_bra_rows = [l for l in leads if l["company_name"] == "ALTHAIA INDUSTRIA FARMACEUTICA"]
    assert len(akash_bra_rows) == 1
    assert akash_bra_rows[0]["branch"] == "Mumbai Branch"
    assert akash_bra_rows[0]["report_sent_to"] == "Alexandre Veneziani"
    assert akash_bra_rows[0]["report_sent_branch"] == "Brazil"


def test_backfill_normalizes_short_team_names_and_legacy_branches(monkeypatch):
    """Normalizes short employee names, variant spellings, and legacy branch names while leaving client contacts intact."""
    import sqlite3

    from src.api import dsql_client
    from src.api.approach_routes import backfill_branch_from_assignee_and_logs
    from src.api.dsql_schema import init_dsql_tables

    conn = sqlite3.connect(":memory:", check_same_thread=False)
    conn.row_factory = sqlite3.Row
    init_dsql_tables(conn)
    monkeypatch.setattr(dsql_client, "is_dsql_enabled", lambda: True)
    monkeypatch.setattr(dsql_client, "get_connection", lambda: conn)

    try:
        conn.executemany(
            """
            INSERT INTO prospect_approach_logs (
                id, entity_type, entity_id, company_name, action, status, note,
                report_sent_to, report_sent_branch, logged_by, logged_by_email, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                ("va-1", "datamyne", "dm-v1", "COMP V1", "Sent report", "Report Sent", "", "Hetal", "Mumbai", "Snehal Birje", "snehal.birje@jfll.com", "2026-12-28T10:00:00+00:00"),
                ("va-2", "datamyne", "dm-v2", "COMP V2", "Sent report", "Report Sent", "", "Sidharth", "Delhi", "Snehal Birje", "snehal.birje@jfll.com", "2026-12-28T10:05:00+00:00"),
                ("va-3", "datamyne", "dm-v3", "COMP V3", "Sent report", "Report Sent", "", "Irfan", "Mumbai", "Snehal Birje", "snehal.birje@jfll.com", "2026-12-28T10:10:00+00:00"),
                ("va-4", "datamyne", "dm-v4", "COMP V4", "Sent report", "Report Sent", "", "", "Delhi", "Snehal Birje", "snehal.birje@jfll.com", "2026-12-28T10:15:00+00:00"),
                ("va-5", "datamyne", "dm-v5", "COMP V5", "Sent report", "Report Sent", "", "Jay", "Bangalore", "Snehal Birje", "snehal.birje@jfll.com", "2026-12-28T10:20:00+00:00"),
                ("va-6", "datamyne", "dm-v6", "COMP V6", "Sent report", "Report Sent", "", "Maira Carrara", "Delhi", "Snehal Birje", "snehal.birje@jfll.com", "2026-12-28T10:25:00+00:00"),
            ],
        )
        conn.executemany(
            """
            INSERT INTO lead_tracker_items (
                id, company_name, branch, assigned_to, assigned_to_email, status,
                transport_mode, routing_type, linked_entity_type, linked_entity_id,
                report_sent_to, report_sent_branch, created_at, updated_at, is_archived
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                ("tv-1", "COMP V1", "Mumbai", "Hetal", "", "Report Sent", "Air Freight", "Freehand", "datamyne", "dm-v1", "Parag", "Ahmedabad Branch", "2026-12-28T10:00:00+00:00", "2026-12-28T10:00:00+00:00", False),
                ("tv-2", "COMP V2", "Delhi", "Sidhartha", "", "Report Sent", "Air Freight", "Freehand", "datamyne", "dm-v2", "", "Bangalore", "2026-12-28T10:05:00+00:00", "2026-12-28T10:05:00+00:00", False),
                ("tv-3", "COMP V3", "Mumbai", "Snehal Birje", "snehal.birje@jfll.com", "Report Sent", "Air Freight", "Freehand", "datamyne", "dm-v3", "Maira Carrara", "New Delhi", "2026-12-28T10:25:00+00:00", "2026-12-28T10:25:00+00:00", False),
            ],
        )
        conn.commit()

        updated = backfill_branch_from_assignee_and_logs(db_path=None)
        assert updated > 0
        assert backfill_branch_from_assignee_and_logs(db_path=None) == 0

        logs = {
            r["id"]: dict(r)
            for r in conn.execute("SELECT id, report_sent_to, report_sent_branch FROM prospect_approach_logs").fetchall()
        }
        assert logs["va-1"]["report_sent_to"] == "Hetal Shah"
        assert logs["va-1"]["report_sent_branch"] == "Ahmedabad Branch"
        assert logs["va-2"]["report_sent_to"] == "Sidhartha Charan Jana"
        assert logs["va-2"]["report_sent_branch"] == "New Delhi Branch"
        assert logs["va-3"]["report_sent_to"] == "Irfan Buran Shaikh"
        assert logs["va-3"]["report_sent_branch"] == "Mumbai Branch - Perishables"
        assert logs["va-4"]["report_sent_to"] == "Sidhartha Charan Jana"
        assert logs["va-4"]["report_sent_branch"] == "New Delhi Branch"
        assert logs["va-5"]["report_sent_to"] == "Jayanthra Rao LS"
        assert logs["va-5"]["report_sent_branch"] == "Bangalore Branch"
        # External client contact preserved; legacy branch label normalized
        assert logs["va-6"]["report_sent_to"] == "Maira Carrara"
        assert logs["va-6"]["report_sent_branch"] == "New Delhi Branch"

        items = {
            r["id"]: dict(r)
            for r in conn.execute("SELECT id, branch, report_sent_to, report_sent_branch FROM lead_tracker_items").fetchall()
        }
        assert items["tv-1"]["branch"] == "Ahmedabad Branch"
        assert items["tv-1"]["report_sent_to"] == "Edward Dsouza"
        assert items["tv-1"]["report_sent_branch"] == "Mumbai Branch"
        assert items["tv-2"]["branch"] == "New Delhi Branch"
        assert items["tv-2"]["report_sent_branch"] == "Bangalore Branch"
        assert items["tv-3"]["report_sent_to"] == "Maira Carrara"
        assert items["tv-3"]["report_sent_branch"] == "New Delhi Branch"
    finally:
        conn.close()


def test_parag_retired_mumbai_routes_to_edward_and_perishable_routes_to_irfan(clean_approach_store, tmp_path, monkeypatch):
    """Parag is retired to Edward; Mumbai Branch points to Edward; Mumbai + Perishable maps to Mumbai Branch - Perishables & Irfan."""
    from src.api.auth import create_token
    from src.api.lead_tracker_db import get_all_leads, init_db
    from src.api.lead_tracker_seeder import (
        resolve_report_assignee_canonical,
        resolve_report_sent_routing,
    )

    assert resolve_report_assignee_canonical("Parag Mehta") == ("Edward Dsouza", "Mumbai Branch")
    assert resolve_report_assignee_canonical("Parag", commodity_category="Perishables") == (
        "Irfan Buran Shaikh",
        "Mumbai Branch - Perishables",
    )
    assert resolve_report_sent_routing(None, "Mumbai") == ("Edward Dsouza", "Mumbai Branch")
    assert resolve_report_sent_routing(None, "Mumbai Branch", commodity_category="Perishables") == (
        "Irfan Buran Shaikh",
        "Mumbai Branch - Perishables",
    )

    db_file = tmp_path / "tracker_mumbai_perish.db"
    init_db(db_file)
    monkeypatch.setattr("src.api.lead_tracker_routes._ensure_db_initialized", lambda: db_file)

    tok_snehal, _ = create_token({"sub": "snehal.birje@jfll.com", "name": "Snehal Birje", "role": "Commercial"})

    # 1. Perishable Mumbai company logged with Mumbai Branch -> auto-routes to Mumbai Branch - Perishables & Irfan
    r1 = client.post(
        "/api/v1/approach-logs/datamyne/dm-val-00271",
        json={
            "action": "Sent report",
            "status": "Report Sent",
            "note": "Perishables quote sent",
            "company_name": "MACLEODS PHARMACEUTICALS LTD",
            "report_sent_to": "",
            "report_sent_branch": "Mumbai Branch",
        },
        headers={"Authorization": f"Bearer {tok_snehal}"},
    )
    assert r1.status_code == 200
    assert r1.json()["logs"][0]["report_sent_to"] == "Irfan Buran Shaikh"
    assert r1.json()["logs"][0]["report_sent_branch"] == "Mumbai Branch - Perishables"

    # 2. Non-Perishable Mumbai company logged with Mumbai Branch -> points to Edward Dsouza
    r2 = client.post(
        "/api/v1/approach-logs/datamyne/dm-bra-00006",
        json={
            "action": "Sent report",
            "status": "Report Sent",
            "note": "Steel quote sent",
            "company_name": "JSW STEEL LIMITED",
            "report_sent_to": "",
            "report_sent_branch": "Mumbai",
        },
        headers={"Authorization": f"Bearer {tok_snehal}"},
    )
    assert r2.status_code == 200
    assert r2.json()["logs"][0]["report_sent_to"] == "Edward Dsouza"
    assert r2.json()["logs"][0]["report_sent_branch"] == "Mumbai Branch"

    rows = {row["linked_entity_id"]: row for row in get_all_leads(db_path=db_file)}
    assert rows["dm-val-00271"]["branch"] == "Mumbai Branch - Perishables"
    assert rows["dm-val-00271"]["report_sent_to"] == "Irfan Buran Shaikh"
    assert rows["dm-val-00271"]["report_sent_branch"] == "Mumbai Branch - Perishables"
    assert rows["dm-val-00271"]["commodity_category"] == "Perishables"
    assert rows["dm-bra-00006"]["branch"] == "Mumbai Branch"
    assert rows["dm-bra-00006"]["report_sent_to"] == "Edward Dsouza"
    assert rows["dm-bra-00006"]["report_sent_branch"] == "Mumbai Branch"


def test_backfill_overwrites_old_mumbai_team_and_coordinator_recipients(monkeypatch):
    """Backfill overwrites historical Mumbai reps (Mohnish/Narendra/Sweety/Edward/Parag) & coordinators cleanly."""
    import sqlite3

    from src.api import dsql_client
    from src.api.approach_routes import backfill_branch_from_assignee_and_logs

    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(
        """
        CREATE TABLE prospect_approach_logs (
            id TEXT PRIMARY KEY,
            entity_type TEXT,
            entity_id TEXT,
            company_name TEXT,
            action TEXT,
            status TEXT,
            note TEXT,
            report_sent_to TEXT,
            report_sent_branch TEXT,
            logged_by TEXT,
            logged_by_email TEXT,
            created_at TEXT
        );
        CREATE TABLE lead_tracker_items (
            id TEXT PRIMARY KEY,
            company_name TEXT,
            country TEXT,
            branch TEXT,
            assigned_to TEXT,
            assigned_to_email TEXT,
            status TEXT,
            transport_mode TEXT,
            routing_type TEXT,
            linked_entity_type TEXT,
            linked_entity_id TEXT,
            report_sent_to TEXT,
            report_sent_branch TEXT,
            created_at TEXT,
            updated_at TEXT,
            is_archived BOOLEAN
        );
        """
    )

    def _fake_exec(query: str, params: tuple = (), *, fetch_all: bool = True, **_kwargs):
        cur = conn.execute(query, params)
        if query.strip().upper().startswith("SELECT"):
            rows = [dict(r) for r in cur.fetchall()]
            return rows if fetch_all else rows[:1]
        return []

    class _Tx:
        def execute(self, query: str, params: tuple = (), **_kwargs):
            conn.execute(query, params)

    monkeypatch.setattr(dsql_client, "is_dsql_enabled", lambda: True)
    monkeypatch.setattr(dsql_client, "execute_dsql_query", _fake_exec)
    monkeypatch.setattr(dsql_client, "run_dsql_transaction", lambda fn: fn(_Tx()))

    try:
        conn.executemany(
            """
            INSERT INTO prospect_approach_logs (
                id, entity_type, entity_id, company_name, action, status, note,
                report_sent_to, report_sent_branch, logged_by, logged_by_email, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                ("ov-1", "datamyne", "dm-bra-00006", "JSW STEEL LIMITED", "Sent report", "Report Sent", "", "Mohnish Sunil Arora", "Mumbai", "Snehal Birje", "snehal.birje@jfll.com", "2026-12-28T10:00:00+00:00"),
                ("ov-2", "datamyne", "dm-val-00271", "MACLEODS PHARMACEUTICALS LTD", "Sent report", "Report Sent", "", "Sweety", "Mumbai Branch", "Snehal Birje", "snehal.birje@jfll.com", "2026-12-28T10:05:00+00:00"),
                ("ov-3", "datamyne", "dm-bra-00006", "JSW STEEL LIMITED", "Sent report", "Report Sent", "", "Edward", "", "Snehal Birje", "snehal.birje@jfll.com", "2026-12-28T10:10:00+00:00"),
                ("ov-4", "datamyne", "dm-bra-00006", "JSW STEEL LIMITED", "Sent report", "Report Sent", "", "Snehal Birje", "Mumbai Branch", "Snehal Birje", "snehal.birje@jfll.com", "2026-12-28T10:15:00+00:00"),
            ],
        )
        conn.executemany(
            """
            INSERT INTO lead_tracker_items (
                id, company_name, branch, assigned_to, assigned_to_email, status,
                transport_mode, routing_type, linked_entity_type, linked_entity_id,
                report_sent_to, report_sent_branch, created_at, updated_at, is_archived
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                ("tov-1", "JSW STEEL LIMITED", "Mumbai", "Snehal Birje", "snehal.birje@jfll.com", "Report Sent", "Air Freight", "Freehand", "datamyne", "dm-bra-00006", "Narendra Gupta", "Mumbai", "2026-12-28T10:00:00+00:00", "2026-12-28T10:00:00+00:00", False),
                ("tov-2", "MACLEODS PHARMACEUTICALS LTD", "Mumbai", "Snehal Birje", "snehal.birje@jfll.com", "Report Sent", "Air Freight", "Freehand", "datamyne", "dm-val-00271", "Edward", "Mumbai Branch", "2026-12-28T10:05:00+00:00", "2026-12-28T10:05:00+00:00", False),
            ],
        )
        conn.commit()

        updated = backfill_branch_from_assignee_and_logs(db_path=None)
        assert updated == 6
        assert backfill_branch_from_assignee_and_logs(db_path=None) == 0

        logs = {
            r["id"]: dict(r)
            for r in conn.execute("SELECT id, report_sent_to, report_sent_branch FROM prospect_approach_logs").fetchall()
        }
        assert logs["ov-1"] == {"id": "ov-1", "report_sent_to": "Edward Dsouza", "report_sent_branch": "Mumbai Branch"}
        assert logs["ov-2"] == {"id": "ov-2", "report_sent_to": "Irfan Buran Shaikh", "report_sent_branch": "Mumbai Branch - Perishables"}
        assert logs["ov-3"] == {"id": "ov-3", "report_sent_to": "Edward Dsouza", "report_sent_branch": "Mumbai Branch"}
        assert logs["ov-4"] == {"id": "ov-4", "report_sent_to": "Edward Dsouza", "report_sent_branch": "Mumbai Branch"}

        items = {
            r["id"]: dict(r)
            for r in conn.execute("SELECT id, branch, report_sent_to, report_sent_branch FROM lead_tracker_items").fetchall()
        }
        assert items["tov-1"] == {"id": "tov-1", "branch": "Mumbai Branch", "report_sent_to": "Edward Dsouza", "report_sent_branch": "Mumbai Branch"}
        assert items["tov-2"] == {"id": "tov-2", "branch": "Mumbai Branch - Perishables", "report_sent_to": "Irfan Buran Shaikh", "report_sent_branch": "Mumbai Branch - Perishables"}
    finally:
        conn.close()


def test_akash_brazil_logs_replace_alexander_with_only_brazil(monkeypatch):
    """Brazil records logged by Akash replace Alexander/Brazil Region with 'Brazil' while preserving external recipients."""
    import sqlite3

    from src.api import dsql_client
    from src.api.approach_routes import backfill_branch_from_assignee_and_logs

    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(
        """
        CREATE TABLE prospect_approach_logs (
            id TEXT PRIMARY KEY,
            entity_type TEXT,
            entity_id TEXT,
            company_name TEXT,
            action TEXT,
            status TEXT,
            note TEXT,
            report_sent_to TEXT,
            report_sent_branch TEXT,
            logged_by TEXT,
            logged_by_email TEXT,
            created_at TEXT
        );
        CREATE TABLE lead_tracker_items (
            id TEXT PRIMARY KEY,
            company_name TEXT,
            country TEXT,
            branch TEXT,
            assigned_to TEXT,
            assigned_to_email TEXT,
            status TEXT,
            transport_mode TEXT,
            routing_type TEXT,
            linked_entity_type TEXT,
            linked_entity_id TEXT,
            report_sent_to TEXT,
            report_sent_branch TEXT,
            created_at TEXT,
            updated_at TEXT,
            is_archived BOOLEAN
        );
        """
    )

    def _fake_exec(query: str, params: tuple = (), *, fetch_all: bool = True, **_kwargs):
        cur = conn.execute(query, params)
        if query.strip().upper().startswith("SELECT"):
            rows = [dict(r) for r in cur.fetchall()]
            return rows if fetch_all else rows[:1]
        return []

    class _Tx:
        def execute(self, query: str, params: tuple = (), **_kwargs):
            conn.execute(query, params)

    monkeypatch.setattr(dsql_client, "is_dsql_enabled", lambda: True)
    monkeypatch.setattr(dsql_client, "execute_dsql_query", _fake_exec)
    monkeypatch.setattr(dsql_client, "run_dsql_transaction", lambda fn: fn(_Tx()))

    try:
        conn.executemany(
            """
            INSERT INTO prospect_approach_logs (
                id, entity_type, entity_id, company_name, action, status, note,
                report_sent_to, report_sent_branch, logged_by, logged_by_email, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                ("ab-1", "datamyne", "dm-bra-00292", "ALTHAIA INDUSTRIA FARMACEUTICA", "Sent report", "Report Sent", "", "Alexander", "Brazil Region", "Akash Dhara", "akash.dhara@jfll.com", "2026-12-28T10:00:00+00:00"),
                ("ab-2", "datamyne", "dm-bra-00292", "ALTHAIA INDUSTRIA FARMACEUTICA", "Sent report", "Report Sent", "", "Maira Carrara", "Brazil Region", "Akash Dhara", "akash.dhara@jfll.com", "2026-12-28T10:05:00+00:00"),
                ("ab-3", "datamyne", "dm-bra-00006", "JSW STEEL LIMITED", "Sent report", "Report Sent", "", "Brazil sales rep.", "Mumbai", "Akash Dhara", "akash.dhara@jfll.com", "2026-12-28T10:10:00+00:00"),
                ("ab-4", "custom", "cust-bra-1", "BRAZIL CLIENT CO", "Sent report", "Report Sent", "", "Brazil Sales Representative", "", "Akash Dhara", "akash.dhara@jfll.com", "2026-12-28T10:15:00+00:00"),
            ],
        )
        conn.executemany(
            """
            INSERT INTO lead_tracker_items (
                id, company_name, country, branch, assigned_to, assigned_to_email, status,
                transport_mode, routing_type, linked_entity_type, linked_entity_id,
                report_sent_to, report_sent_branch, created_at, updated_at, is_archived
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                ("tab-1", "ALTHAIA INDUSTRIA FARMACEUTICA", "Brazil", "Mumbai", "Akash Dhara", "akash.dhara@jfll.com", "Report Sent", "Air Freight", "Freehand", "datamyne", "dm-bra-00292", "Alexander", "Brazil Region", "2026-12-28T10:00:00+00:00", "2026-12-28T10:00:00+00:00", False),
                ("tab-2", "BRAZIL CLIENT CO", None, "Mumbai", "Akash Dhara", "akash.dhara@jfll.com", "Report Sent", "Air Freight", "Freehand", "custom", "cust-bra-1", "Brazil Sales Rep (Alexander)", "Mumbai Branch", "2026-12-28T10:15:00+00:00", "2026-12-28T10:15:00+00:00", False),
            ],
        )
        conn.commit()

        updated = backfill_branch_from_assignee_and_logs(db_path=None)
        assert updated == 6
        assert backfill_branch_from_assignee_and_logs(db_path=None) == 0

        logs = {
            r["id"]: dict(r)
            for r in conn.execute("SELECT id, report_sent_to, report_sent_branch FROM prospect_approach_logs").fetchall()
        }
        assert logs["ab-1"] == {"id": "ab-1", "report_sent_to": "Alexandre Veneziani", "report_sent_branch": "Brazil"}
        assert logs["ab-2"] == {"id": "ab-2", "report_sent_to": "Maira Carrara", "report_sent_branch": "Brazil"}
        assert logs["ab-3"] == {"id": "ab-3", "report_sent_to": "Alexandre Veneziani", "report_sent_branch": "Brazil"}
        assert logs["ab-4"] == {"id": "ab-4", "report_sent_to": "Alexandre Veneziani", "report_sent_branch": "Brazil"}

        items = {
            r["id"]: dict(r)
            for r in conn.execute("SELECT id, branch, report_sent_to, report_sent_branch FROM lead_tracker_items").fetchall()
        }
        assert items["tab-1"] == {"id": "tab-1", "branch": "Mumbai Branch", "report_sent_to": "Alexandre Veneziani", "report_sent_branch": "Brazil"}
        assert items["tab-2"] == {"id": "tab-2", "branch": "Mumbai Branch", "report_sent_to": "Alexandre Veneziani", "report_sent_branch": "Brazil"}
    finally:
        conn.close()













