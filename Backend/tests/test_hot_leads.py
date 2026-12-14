import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

backend_dir = Path(__file__).resolve().parent.parent
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))

from src.api.config import settings
from src.api.database import get_cached_parquet_path
from src.api.main import app

client = TestClient(app)

@pytest.fixture(autouse=True)
def clean_hot_lead_contacts():
    """Ensure test isolation by clearing hot_lead_contacts table before and after each test."""
    from src.api.lead_tracker_db import _DB_LOCK, get_db_connection
    with _DB_LOCK:
        conn = get_db_connection()
        try:
            with conn:
                conn.execute("""
                    CREATE TABLE IF NOT EXISTS hot_lead_contacts (
                        sr_no INTEGER PRIMARY KEY,
                        customer_name TEXT,
                        gstin TEXT,
                        phone TEXT,
                        contact_person TEXT,
                        email TEXT,
                        notes TEXT,
                        updated_at TEXT NOT NULL,
                        updated_by TEXT
                    );
                """)
                conn.execute("DELETE FROM hot_lead_contacts")
        finally:
            conn.close()
    yield
    with _DB_LOCK:
        conn = get_db_connection()
        try:
            with conn:
                conn.execute("DELETE FROM hot_lead_contacts")
        finally:
            conn.close()


def test_hot_leads_config_and_parquet_resolution():
    """Verify that client_tax_cross_reference is registered in config and resolves to valid parquet."""
    assert "client_tax_cross_reference" in settings.DATASET_FILES
    assert settings.DATASET_FILES["client_tax_cross_reference"] == "client_tax_cross_reference_zstd.parquet"
    path = get_cached_parquet_path("client_tax_cross_reference")
    assert path.exists()
    assert path.name == "client_tax_cross_reference_zstd.parquet"

def test_list_hot_leads_default():
    """Verify default query returns 50 of 59 records (Rahat Cargo excluded), metrics, and default turnover descending."""
    response = client.get("/api/v1/hot-leads")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_records"] == 59
    assert len(payload["data"]) == 50
    assert payload["has_next"] is True
    assert payload["page"] == 1
    assert all(row["customer_name"] != "RAHAT CARGO PRIVATE LIMITED" for row in payload["data"])

    # Verify metrics
    metrics = payload["metrics"]
    assert metrics["total_count"] == 59
    assert metrics["total_turnover"] == 468634460
    assert metrics["prospects_count"] == 37
    assert metrics["reactivations_count"] == 8
    assert metrics["active_count"] == 14
    assert metrics["decision_makers_count"] == 39

    # Verify descending turnover sort
    first = payload["data"][0]
    assert first["taxable_turnover_inr"] >= payload["data"][1]["taxable_turnover_inr"]
    assert first["customer_name"] == "EMO TRANS LOGISTICS INDIA PRIVATE LIMITED)"
    assert first["taxable_turnover_inr"] == 61177562

def test_list_hot_leads_segment_prospects():
    """Verify segment=prospects filters exactly to 37 accounts."""
    response = client.get("/api/v1/hot-leads?segment=prospects&page_size=100")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_records"] == 37
    assert len(payload["data"]) == 37
    for item in payload["data"]:
        assert item["jfll_crm_status"] == "Prospect (Not in JFLL)"

def test_list_hot_leads_segment_reactivations():
    """Verify segment=reactivations filters exactly to 8 accounts."""
    response = client.get("/api/v1/hot-leads?segment=reactivations&page_size=100")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_records"] == 8
    assert len(payload["data"]) == 8
    for item in payload["data"]:
        assert item["jfll_crm_status"] == "Not Active Customer"

def test_list_hot_leads_segment_decision_makers():
    """Verify segment=with-decision-makers filters exactly to 39 accounts with contact info."""
    response = client.get("/api/v1/hot-leads?segment=with-decision-makers&page_size=100")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_records"] == 39
    assert len(payload["data"]) == 39
    for item in payload["data"]:
        has_contact = (
            (item.get("apollo_decision_maker") not in ("-", "", None)) or
            (item.get("jfll_direct_phone") not in ("-", "", None)) or
            (item.get("jfll_direct_email") not in ("-", "", None)) or
            (item.get("decision_maker_direct_email") not in ("-", "", None)) or
            (item.get("jfll_contact_person") not in ("-", "", None))
        )
        assert has_contact

def test_list_hot_leads_search():
    """Verify search by company name, GSTIN, and sales rep."""
    # Search by company name
    res = client.get("/api/v1/hot-leads?search=RICO")
    assert res.status_code == 200
    data = res.json()["data"]
    assert any("RICO" in item["customer_name"].upper() for item in data)

    # Search by GSTIN
    res_gstin = client.get("/api/v1/hot-leads?search=07AAHCE5990P1ZT")
    assert res_gstin.status_code == 200
    assert res_gstin.json()["total_records"] == 1
    assert "EMO TRANS" in res_gstin.json()["data"][0]["customer_name"]


def test_list_hot_leads_new_taxonomy_and_contact_splits():
    """Verify new taxonomy (JFLL Active, JFLL Inactive, Fresh Data) split by With/Without Contacts."""
    # Fresh Data (37 total: 21 with contacts, 16 without)
    res_fresh = client.get("/api/v1/hot-leads?segment=fresh&page_size=100")
    assert res_fresh.status_code == 200
    assert res_fresh.json()["total_records"] == 37

    res_fresh_wc = client.get("/api/v1/hot-leads?segment=fresh-with-contacts&page_size=100")
    assert res_fresh_wc.status_code == 200
    assert res_fresh_wc.json()["total_records"] == 21

    res_fresh_woc = client.get("/api/v1/hot-leads?segment=fresh-without-contacts&page_size=100")
    assert res_fresh_woc.status_code == 200
    assert res_fresh_woc.json()["total_records"] == 16

    # JFLL Active (14 total: 12 with contacts, 2 without)
    res_active = client.get("/api/v1/hot-leads?segment=active&page_size=100")
    assert res_active.status_code == 200
    assert res_active.json()["total_records"] == 14

    res_active_wc = client.get("/api/v1/hot-leads?segment=active-with-contacts&page_size=100")
    assert res_active_wc.status_code == 200
    assert res_active_wc.json()["total_records"] == 12

    res_active_woc = client.get("/api/v1/hot-leads?segment=active-without-contacts&page_size=100")
    assert res_active_woc.status_code == 200
    assert res_active_woc.json()["total_records"] == 2

    # JFLL Inactive (8 total: 6 with contacts, 2 without)
    res_inactive = client.get("/api/v1/hot-leads?segment=inactive&page_size=100")
    assert res_inactive.status_code == 200
    assert res_inactive.json()["total_records"] == 8

    res_inactive_wc = client.get("/api/v1/hot-leads?segment=inactive-with-contacts&page_size=100")
    assert res_inactive_wc.status_code == 200
    assert res_inactive_wc.json()["total_records"] == 6

    # Verify LINKERS (sr_no 31) and FARTHEST (sr_no 34) are included in inactive-with-contacts
    inactive_wc_sr_nos = [x["sr_no"] for x in res_inactive_wc.json()["data"]]
    assert 31 in inactive_wc_sr_nos
    assert 34 in inactive_wc_sr_nos

    res_inactive_woc = client.get("/api/v1/hot-leads?segment=inactive-without-contacts&page_size=100")
    assert res_inactive_woc.status_code == 200
    assert res_inactive_woc.json()["total_records"] == 2

    # With Contacts (39) and Without Contacts (20) across entire dataset
    res_wc = client.get("/api/v1/hot-leads?segment=with-contacts&page_size=100")
    assert res_wc.status_code == 200
    assert res_wc.json()["total_records"] == 39

    res_woc = client.get("/api/v1/hot-leads?segment=without-contacts&page_size=100")
    assert res_woc.status_code == 200
    assert res_woc.json()["total_records"] == 20

    # Verify metrics fields in response
    m = res_fresh.json()["metrics"]
    assert m["fresh_count"] == 37
    assert m["fresh_with_contacts_count"] == 21
    assert m["fresh_without_contacts_count"] == 16
    assert m["active_count"] == 14
    assert m["active_with_contacts_count"] == 12
    assert m["active_without_contacts_count"] == 2
    assert m["inactive_count"] == 8
    assert m["inactive_with_contacts_count"] == 6
    assert m["inactive_without_contacts_count"] == 2
    assert m["with_contacts_count"] == 39
    assert m["without_contacts_count"] == 20


def test_list_hot_leads_multi_region_support():
    """Verify multi-region queries: Delhi NCR returns live 60 records with region tags, upcoming returns empty state cleanly."""
    # 1. Default query includes region metadata
    res_default = client.get("/api/v1/hot-leads?page_size=10")
    assert res_default.status_code == 200
    first_item = res_default.json()["data"][0]
    assert first_item["region"] == "Delhi NCR"
    assert first_item["region_id"] == "delhi"
    assert res_default.json()["metrics"]["region"] == "all"

    # 2. Explicit region=delhi
    res_delhi = client.get("/api/v1/hot-leads?region=delhi&page_size=100")
    assert res_delhi.status_code == 200
    assert res_delhi.json()["total_records"] == 59
    assert len(res_delhi.json()["data"]) == 59
    assert all(item["region_id"] == "delhi" for item in res_delhi.json()["data"])
    assert res_delhi.json()["metrics"]["region"] == "delhi"

    # 3. Explicit region=all
    res_all = client.get("/api/v1/hot-leads?region=all&page_size=100")
    assert res_all.status_code == 200
    assert res_all.json()["total_records"] == 59

    # 4. Upcoming region (e.g., mumbai, gujarat, south, east)
    res_mumbai = client.get("/api/v1/hot-leads?region=mumbai")
    assert res_mumbai.status_code == 200
    payload_mumbai = res_mumbai.json()
    assert payload_mumbai["total_records"] == 0
    assert payload_mumbai["data"] == []
    assert payload_mumbai["metrics"]["total_count"] == 0
    assert payload_mumbai["metrics"]["total_turnover"] == 0
    assert payload_mumbai["metrics"]["region"] == "mumbai"


def test_hot_leads_contact_inline_update_and_persistence():
    """Verify sales coordinator inline contact editing persists to SQLite database and updates DuckDB query."""
    # Find a record with NO initial contact (e.g. sr_no 17 or any without-contacts)
    res_woc = client.get("/api/v1/hot-leads?segment=without-contacts&page_size=5")
    assert res_woc.status_code == 200
    woc_items = res_woc.json()["data"]
    assert len(woc_items) > 0
    target_lead = woc_items[0]
    target_sr_no = target_lead["sr_no"]

    # 1. Update contact number and person via PATCH endpoint
    test_phone = "+91 98765 43210"
    test_contact = "Rajesh Sharma (Logistics Head)"
    test_email = "rajesh.sharma@enterprise.com"

    update_res = client.patch(
        f"/api/v1/hot-leads/{target_sr_no}/contact",
        json={
            "phone": test_phone,
            "contact_person": test_contact,
            "email": test_email,
            "notes": "Verified via WhatsApp by coordinator",
        },
    )
    assert update_res.status_code == 200
    update_data = update_res.json()
    assert update_data["success"] is True
    assert update_data["sr_no"] == target_sr_no
    assert update_data["phone"] == test_phone
    assert update_data["contact_person"] == test_contact
    assert update_data["email"] == test_email
    assert "updated_at" in update_data

    # 2. Verify GET /api/v1/hot-leads/{sr_no}/contact
    get_contact_res = client.get(f"/api/v1/hot-leads/{target_sr_no}/contact")
    assert get_contact_res.status_code == 200
    contact_data = get_contact_res.json()
    assert contact_data["phone"] == test_phone
    assert contact_data["contact_person"] == test_contact
    assert contact_data["email"] == test_email

    # 3. Verify GET /api/v1/hot-leads now reflects the persisted database update
    res_updated = client.get(f"/api/v1/hot-leads?search={target_lead['customer_name']}")
    assert res_updated.status_code == 200
    updated_items = res_updated.json()["data"]
    match = next(x for x in updated_items if x["sr_no"] == target_sr_no)
    assert match["jfll_direct_phone"] == test_phone
    assert match["jfll_contact_person"] == test_contact
    assert match["jfll_direct_email"] == test_email
    assert match["is_custom_contact"] is True
    assert match["contact_updated_at"] is not None

    # 4. Verify 404 for nonexistent sr_no
    res_404 = client.patch("/api/v1/hot-leads/9999/contact", json={"phone": "+91 99999 99999"})
    assert res_404.status_code == 404


def test_hot_leads_partial_update_preserves_other_fields():
    """Verify that updating a single field does not overwrite previously saved fields."""
    target_sr_no = 1

    # Step 1: Set phone, contact_person, and email
    res1 = client.patch(
        f"/api/v1/hot-leads/{target_sr_no}/contact",
        json={
            "phone": "+91 99999 11111",
            "contact_person": "Jane Doe",
            "email": "jane@example.com",
            "notes": "Initial contact notes",
        },
    )
    assert res1.status_code == 200
    d1 = res1.json()
    assert d1["phone"] == "+91 99999 11111"
    assert d1["contact_person"] == "Jane Doe"
    assert d1["email"] == "jane@example.com"

    # Step 2: Partial update - change ONLY phone
    res2 = client.patch(
        f"/api/v1/hot-leads/{target_sr_no}/contact",
        json={"phone": "+91 99999 22222"},
    )
    assert res2.status_code == 200
    d2 = res2.json()
    assert d2["phone"] == "+91 99999 22222"
    assert d2["contact_person"] == "Jane Doe", "contact_person should be preserved"
    assert d2["email"] == "jane@example.com", "email should be preserved"
    assert d2["notes"] == "Initial contact notes", "notes should be preserved"

    # Step 3: Partial update - change ONLY contact_person
    res3 = client.patch(
        f"/api/v1/hot-leads/{target_sr_no}/contact",
        json={"contact_person": "Jane Smith"},
    )
    assert res3.status_code == 200
    d3 = res3.json()
    assert d3["phone"] == "+91 99999 22222", "phone should remain preserved"
    assert d3["contact_person"] == "Jane Smith"
    assert d3["email"] == "jane@example.com", "email should remain preserved"


def test_hot_leads_user_attribution_with_auth_token_and_fingerprint():
    """Verify that authenticated requests record user identity and pass fingerprint checks."""
    from src.api.auth import create_token
    from src.api.session_store import clear_all_sessions

    clear_all_sessions()
    email = "deepak@jfll.com"
    name = "Deepak Naidu"
    device_fp = "fp_macbook_edge_test"
    sess_id = "sess_hot_leads_attribution"

    token, _ = create_token(
        {
            "sub": email,
            "name": name,
            "email": email,
            "role": "Tech Lead",
            "session_id": sess_id,
            "device_fingerprint": device_fp,
        }
    )

    headers = {
        "Authorization": f"Bearer {token}",
        "X-Device-Fingerprint": device_fp,
    }

    target_sr_no = 2
    res = client.patch(
        f"/api/v1/hot-leads/{target_sr_no}/contact",
        json={
            "phone": "+91 98200 12345",
            "contact_person": "Deepak Contact",
            "email": "contact@deepak.com",
        },
        headers=headers,
    )
    assert res.status_code == 200
    data = res.json()
    assert data["updated_by"] == name

    # Verify attribution reflected in contact GET
    res_get = client.get(f"/api/v1/hot-leads/{target_sr_no}/contact", headers=headers)
    assert res_get.status_code == 200
    assert res_get.json()["updated_by"] == name


def test_execute_dsql_query_single_row_fetch_bug_fixed():
    """Verify bug fix: execute_dsql_query with fetch_all=False returns the single row cleanly."""
    from src.api.dsql_client import execute_dsql_query
    from src.api.hot_leads_db import init_hot_leads_db

    init_hot_leads_db()
    # Insert a test contact into SQLite
    execute_dsql_query(
        """
        INSERT INTO hot_lead_contacts (sr_no, customer_name, phone, updated_at, updated_by)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(sr_no) DO UPDATE SET phone = excluded.phone
        """,
        (999, "Test Co", "+91 12345 67890", "2026-11-30T10:00:00Z", "Tester"),
    )

    # fetch_all=False must return exactly 1 row (previously returned [] due to double cur.fetchone())
    rows = execute_dsql_query(
        "SELECT sr_no, customer_name, phone FROM hot_lead_contacts WHERE sr_no = ?",
        (999,),
        fetch_all=False,
    )
    assert len(rows) == 1, f"Expected 1 row, got {rows}"
    assert rows[0]["sr_no"] == 999
    assert rows[0]["phone"] == "+91 12345 67890"


def test_hot_leads_simulated_container_wipe_dsql_recovery(monkeypatch):
    """Verify that on a fresh/wiped container, get_all_hot_lead_contacts reads from Aurora DSQL."""
    from src.api.hot_leads_db import get_all_hot_lead_contacts, get_hot_lead_contact
    from src.api.lead_tracker_db import _DB_LOCK, get_db_connection

    # Mock Aurora DSQL as enabled with pre-existing persistent contact records
    dsql_records = [
        {
            "sr_no": 101,
            "customer_name": "Persistent Corp",
            "gstin": "07AAAAA0000A1Z5",
            "phone": "+91 98888 77777",
            "contact_person": "Persistent Person",
            "email": "persistent@corp.com",
            "notes": "Aurora DSQL persistent note",
            "updated_at": "2026-11-30T10:00:00Z",
            "updated_by": "Akash",
        }
    ]

    monkeypatch.setattr("src.api.dsql_client.is_dsql_enabled", lambda: True)

    def mock_execute_dsql(sql, params=None, fetch_all=True):
        if "WHERE sr_no = ?" in sql:
            sr = params[0] if params else None
            return [r for r in dsql_records if r["sr_no"] == sr]
        return dsql_records

    monkeypatch.setattr("src.api.dsql_client.execute_dsql_query", mock_execute_dsql)

    # Simulate fresh container: SQLite hot_lead_contacts is empty
    with _DB_LOCK:
        conn = get_db_connection()
        try:
            with conn:
                conn.execute("DELETE FROM hot_lead_contacts")
        finally:
            conn.close()

    # 1. get_all_hot_lead_contacts must return records from Aurora DSQL
    contacts = get_all_hot_lead_contacts()
    assert 101 in contacts
    assert contacts[101]["customer_name"] == "Persistent Corp"
    assert contacts[101]["phone"] == "+91 98888 77777"
    assert contacts[101]["updated_by"] == "Akash"

    # 2. get_hot_lead_contact(101) must return record from Aurora DSQL
    contact = get_hot_lead_contact(101)
    assert contact is not None
    assert contact["sr_no"] == 101
    assert contact["phone"] == "+91 98888 77777"


def test_hot_leads_ddl_runs_once_per_target_and_coalesce_upsert_skips_sqlite_in_dsql(tmp_path, monkeypatch):
    """Schema init runs once per target (re-initializing new tmp_path DBs) and DSQL upsert uses SQL COALESCE without /tmp SQLite or S3."""
    import sqlite3
    from unittest.mock import patch

    from src.api import dsql_client
    from src.api.dsql_schema import init_dsql_tables
    from src.api.hot_leads_db import get_hot_lead_contact, init_hot_leads_db, upsert_hot_lead_contact

    # 1. Passing distinct tmp_path SQLite files initializes each fresh SQLite file cleanly
    db_a = tmp_path / "hot_a.db"
    db_b = tmp_path / "hot_b.db"
    upsert_hot_lead_contact(sr_no=10, phone="+91 111", db_path=db_a)
    upsert_hot_lead_contact(sr_no=11, email="b@test.com", db_path=db_b)
    assert get_hot_lead_contact(10, db_path=db_a)["phone"] == "+91 111"
    assert get_hot_lead_contact(11, db_path=db_b)["email"] == "b@test.com"

    # 2. In DSQL authoritative mode, init_dsql_schema executes only once across multiple calls,
    #    /tmp SQLite & S3 backup are skipped, and SQL COALESCE merges partial updates atomically.
    dsql_file = tmp_path / "dsql_hot_leads.db"
    conn = sqlite3.connect(str(dsql_file), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    init_dsql_tables(conn)

    monkeypatch.delenv("LEAD_TRACKER_DB_PATH", raising=False)
    monkeypatch.delenv("LEAD_TRACKER_PATH", raising=False)
    monkeypatch.setenv("AWS_LAMBDA_FUNCTION_NAME", "leadforge-api-prod")
    monkeypatch.setattr(dsql_client, "is_dsql_enabled", lambda: True)
    monkeypatch.setattr(dsql_client, "get_connection", lambda: conn)
    dsql_client.reset_connection_manager()

    init_calls = {"count": 0}
    orig_init_dsql = dsql_client.init_dsql_schema

    def counting_init():
        init_calls["count"] += 1
        return orig_init_dsql()

    captured_sqls: list[str] = []
    orig_exec = dsql_client.execute_dsql_query

    def spy_exec(sql, params=None, fetch_all=True, max_retries=3):
        captured_sqls.append(sql)
        return orig_exec(sql, params=params, fetch_all=fetch_all, max_retries=max_retries)

    monkeypatch.setattr(dsql_client, "init_dsql_schema", counting_init)
    monkeypatch.setattr(dsql_client, "execute_dsql_query", spy_exec)

    with patch("src.api.lead_tracker_db.backup_db_to_s3") as mock_s3_backup:
        first = upsert_hot_lead_contact(
            sr_no=77,
            customer_name="Coalesce Freight Ltd",
            phone="+91 90000 11111",
            contact_person="Anita",
            db_path=None,
        )
        second = upsert_hot_lead_contact(
            sr_no=77,
            email="anita@coalesce.in",
            db_path=None,
        )
        fetched = get_hot_lead_contact(77, db_path=None)

    mock_s3_backup.assert_not_called()
    assert init_calls["count"] == 1
    assert first["phone"] == "+91 90000 11111"
    assert second["phone"] == "+91 90000 11111"
    assert second["contact_person"] == "Anita"
    assert second["email"] == "anita@coalesce.in"
    assert fetched["phone"] == "+91 90000 11111"
    assert fetched["email"] == "anita@coalesce.in"
    assert any("COALESCE(?, hot_lead_contacts.phone)" in s for s in captured_sqls)

    # reset_connection_manager resets schema init guard so next call re-initializes
    dsql_client.reset_connection_manager()
    init_hot_leads_db(None)
    assert init_calls["count"] == 2
    conn.close()


def test_list_hot_leads_empty_search_returns_zero_total_pages():
    """Empty hot-leads search results must report total_pages=0, matching total_records=0."""
    res = client.get("/api/v1/hot-leads?search=NONEXISTENT_HOT_LEAD_XYZ_999")
    assert res.status_code == 200
    payload = res.json()
    assert payload["total_records"] == 0
    assert payload["total_pages"] == 0
    assert payload["has_next"] is False
    assert payload["data"] == []


def test_update_hot_lead_contact_handles_persistence_runtime_error_with_503(monkeypatch):
    """Lambda S3 backup RuntimeError in upsert_hot_lead_contact must return 503 without leaking internal details."""
    def _boom(**kwargs):
        raise RuntimeError("Hot Leads: Failed to persist SQLite backup to S3 on Lambda. /internal/secret/path")

    monkeypatch.setattr("src.api.routes.upsert_hot_lead_contact", _boom)

    res = client.patch(
        "/api/v1/hot-leads/1/contact",
        json={"phone": "+91 98765 43210"},
    )
    assert res.status_code == 503
    detail = res.json()["detail"]
    assert "/internal/secret/path" not in detail
    assert "persist" in detail.lower()


def test_hot_leads_dsql_init_failure_falls_back_on_reads_and_fails_closed_on_writes(tmp_path, monkeypatch):
    """When DSQL is enabled but init_dsql_schema() raises, reads fall back to SQLite while writes fail closed."""
    from src.api import dsql_client
    from src.api.hot_leads_db import (
        get_all_hot_lead_contacts,
        get_hot_lead_contact,
        reset_hot_leads_schema_cache,
        upsert_hot_lead_contact,
    )

    sqlite_db = tmp_path / "fallback_hot_leads.db"
    monkeypatch.delenv("LEAD_TRACKER_DB_PATH", raising=False)
    monkeypatch.delenv("LEAD_TRACKER_PATH", raising=False)
    monkeypatch.setattr("src.api.lead_tracker_db.get_storage_path", lambda: sqlite_db)
    monkeypatch.setattr("src.api.hot_leads_db.get_storage_path", lambda: sqlite_db)
    reset_hot_leads_schema_cache()

    # Seed a fallback record in SQLite while DSQL is disabled
    monkeypatch.setattr(dsql_client, "is_dsql_enabled", lambda: False)
    upsert_hot_lead_contact(
        sr_no=88,
        customer_name="Fallback Logistics Pvt Ltd",
        phone="+91 99999 88888",
        contact_person="Ravi",
        db_path=None,
    )

    # Now enable DSQL and simulate cold-start DSQL unavailability
    reset_hot_leads_schema_cache()
    dsql_client.reset_connection_manager()
    monkeypatch.setattr(dsql_client, "is_dsql_enabled", lambda: True)

    def _boom_init():
        raise RuntimeError("DSQL unavailable")

    def _boom_query(*args, **kwargs):
        raise RuntimeError("DSQL unavailable")

    monkeypatch.setattr(dsql_client, "init_dsql_schema", _boom_init)
    monkeypatch.setattr(dsql_client, "execute_dsql_query", _boom_query)

    # Reads must initialize SQLite cleanly and return fallback records instead of raising
    all_contacts = get_all_hot_lead_contacts(db_path=None)
    assert 88 in all_contacts
    assert all_contacts[88]["phone"] == "+91 99999 88888"

    one_contact = get_hot_lead_contact(88, db_path=None)
    assert one_contact is not None
    assert one_contact["contact_person"] == "Ravi"

    # Writes must still fail closed on DSQL init/write errors
    with pytest.raises(RuntimeError, match="DSQL unavailable"):
        upsert_hot_lead_contact(
            sr_no=89,
            phone="+91 77777 66666",
            db_path=None,
        )

    # Cold start with no pre-existing SQLite file must also initialize SQLite cleanly on reads
    fresh_sqlite_db = tmp_path / "cold_start_hot_leads.db"
    monkeypatch.setattr("src.api.lead_tracker_db.get_storage_path", lambda: fresh_sqlite_db)
    monkeypatch.setattr("src.api.hot_leads_db.get_storage_path", lambda: fresh_sqlite_db)
    reset_hot_leads_schema_cache()
    assert get_all_hot_lead_contacts(db_path=None) == {}
    assert get_hot_lead_contact(88, db_path=None) is None
    assert fresh_sqlite_db.exists()





