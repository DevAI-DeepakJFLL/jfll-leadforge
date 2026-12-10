from fastapi.testclient import TestClient

from src.api.cache import clear_company_cache, resolve_company_ids_cached
from src.api.database import get_db_connection
from src.api.main import app
from src.api.routes import get_data_source


def test_duckdb_persistent_connection_and_pragmas():
    con1 = get_db_connection()
    con2 = get_db_connection()
    
    # Connections should share the same underlying database instance
    res_mem = con1.execute("SELECT current_setting('max_memory')").fetchone()[0]
    assert "380" in str(res_mem) or "380MB" in str(res_mem) or "380.0" in str(res_mem) or "362" in str(res_mem)
    
    res_threads = con1.execute("SELECT current_setting('threads')").fetchone()[0]
    assert int(res_threads) <= 2

    # Verify serverless PRAGMAs
    res_order = con1.execute("SELECT current_setting('preserve_insertion_order')").fetchone()[0]
    assert str(res_order).lower() == "false"

    res_meta_cache = con1.execute("SELECT current_setting('enable_http_metadata_cache')").fetchone()[0]
    assert str(res_meta_cache).lower() == "true"

    res_keep_alive = con1.execute("SELECT current_setting('http_keep_alive')").fetchone()[0]
    assert str(res_keep_alive).lower() == "true"

    # Verify shared database instance across cursors
    con1.execute("CREATE TABLE IF NOT EXISTS _test_persistent_shared (id INTEGER);")
    con1.execute("INSERT INTO _test_persistent_shared VALUES (100);")
    shared_val = con2.execute("SELECT id FROM _test_persistent_shared;").fetchone()[0]
    assert shared_val == 100
    con1.execute("DROP TABLE _test_persistent_shared;")


def test_company_resolution_lru_cache():
    clear_company_cache()
    con = get_db_connection()
    apollo_source = get_data_source(con, dataset="apollo")
    
    # First call - queries DB and caches
    ids1 = resolve_company_ids_cached("sanofi", apollo_source)
    # Second call - returns from in-memory cache instantly
    ids2 = resolve_company_ids_cached("sanofi", apollo_source)
    assert ids1 == ids2
    assert len(ids1) > 0
    
    # Test whitespace and case normalization
    ids_upper = resolve_company_ids_cached("  SANOFI  ", apollo_source)
    assert ids_upper == ids1

    # Test empty query
    assert resolve_company_ids_cached("", apollo_source) == []
    assert resolve_company_ids_cached(None, apollo_source) == []


def test_company_contacts_peek_pagination():
    client = TestClient(app)
    # Boeing org id: 54a1229169702d9a8b695403
    resp = client.get("/api/v1/apollo/companies/54a1229169702d9a8b695403/contacts?page=1&page_size=5")
    assert resp.status_code == 200
    data = resp.json()
    assert "data" in data
    assert "has_next" in data
    assert len(data["data"]) == 5
    assert data["page"] == 1
    assert data["page_size"] == 5
    assert data["has_next"] is True
    # Peek pagination: total_records should be offset + page_size + 1 = 6, total_pages = 2
    assert data["total_records"] == 6
    assert data["total_pages"] == 2

    # Nonexistent company test
    resp_empty = client.get("/api/v1/apollo/companies/nonexistent_org_id_99999/contacts?page=1&page_size=5")
    assert resp_empty.status_code == 200
    data_empty = resp_empty.json()
    assert data_empty["has_next"] is False
    assert data_empty["total_records"] == 0
    assert data_empty["total_pages"] == 0
    assert len(data_empty["data"]) == 0


def test_search_apollo_contacts_peek_pagination_and_no_join():
    client = TestClient(app)

    # 1. Organization ID search: verify peek pagination and resolved employer_name without join
    resp_org = client.get("/api/v1/apollo/contacts?organization_id=54a1229169702d9a8b695403&page=1&page_size=5")
    assert resp_org.status_code == 200
    data_org = resp_org.json()
    assert data_org["page"] == 1
    assert data_org["page_size"] == 5
    assert len(data_org["data"]) == 5
    assert data_org["has_next"] is True
    # Peek pagination: total_records must be offset (0) + page_size (5) + 1 = 6 (not full count scan 56068)
    assert data_org["total_records"] == 6
    assert data_org["total_pages"] == 2
    # Verify employer_name is resolved
    assert data_org["data"][0]["employer_name"] == "Boeing"
    assert data_org["data"][0]["organization_id"] == "54a1229169702d9a8b695403"

    # 2. Page 2 pagination check
    resp_p2 = client.get("/api/v1/apollo/contacts?organization_id=54a1229169702d9a8b695403&page=2&page_size=5")
    assert resp_p2.status_code == 200
    data_p2 = resp_p2.json()
    assert data_p2["page"] == 2
    assert data_p2["page_size"] == 5
    assert len(data_p2["data"]) == 5
    assert data_p2["has_next"] is True
    # Peek pagination: total_records must be offset (5) + page_size (5) + 1 = 11
    assert data_p2["total_records"] == 11
    assert data_p2["total_pages"] == 3

    # 3. Company parameter search: verify peek pagination and employer_name default
    resp_comp = client.get("/api/v1/apollo/contacts?company=Boeing&page=1&page_size=5")
    assert resp_comp.status_code == 200
    data_comp = resp_comp.json()
    assert data_comp["page"] == 1
    assert data_comp["page_size"] == 5
    assert len(data_comp["data"]) == 5
    assert data_comp["has_next"] is True
    # Peek pagination: total_records must be offset (0) + page_size (5) + 1 = 6 (not full count scan 58642)
    assert data_comp["total_records"] == 6
    assert data_comp["total_pages"] == 2
    assert data_comp["data"][0]["employer_name"] == "Boeing"

    # 4. Nonexistent company: zero records
    resp_empty = client.get("/api/v1/apollo/contacts?company=NONEXISTENT_COMPANY_XYZ_99999&page=1&page_size=5")
    assert resp_empty.status_code == 200
    data_empty = resp_empty.json()
    assert data_empty["has_next"] is False
    assert data_empty["total_records"] == 0
    assert data_empty["total_pages"] == 0
    assert len(data_empty["data"]) == 0


def test_search_apollo_contacts_supports_page_size_250():
    """Verify that search_apollo_contacts accepts page_size up to 250 without 422 error."""
    client = TestClient(app)
    resp = client.get("/api/v1/apollo/contacts?company=Boeing&page=1&page_size=250")
    assert resp.status_code == 200
    data = resp.json()
    assert data["page"] == 1
    assert data["page_size"] == 250
    assert len(data["data"]) > 0


def test_search_apollo_contacts_exact_organization_id_prioritized():
    """Verify that when organization_id is passed with company, exact organization_id is queried."""
    client = TestClient(app)
    # Verizon Wireless primary organization ID
    resp = client.get(
        "/api/v1/apollo/contacts?organization_id=54a120f269702d8cccfb9302&company=Verizon+Wireless&page=1&page_size=25"
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["page"] == 1
    assert len(data["data"]) > 0
    # Every returned record must match the exact requested organization_id
    for contact in data["data"]:
        assert contact["organization_id"] == "54a120f269702d8cccfb9302"


def test_duckdb_sts_session_token_rotation(monkeypatch):
    """Verify that get_db_connection detects STS session token rotation in AWS environments."""
    from src.api.config import settings

    monkeypatch.setattr(settings, "env", "production")
    monkeypatch.setenv("AWS_SESSION_TOKEN", "initial_sts_token_123")

    con = get_db_connection()
    token_val = con.execute("SELECT current_setting('s3_session_token')").fetchone()[0]
    assert token_val == "initial_sts_token_123"

    # Rotate token
    monkeypatch.setenv("AWS_SESSION_TOKEN", "rotated_sts_token_456")
    con_rotated = get_db_connection()
    new_token_val = con_rotated.execute("SELECT current_setting('s3_session_token')").fetchone()[0]
    assert new_token_val == "rotated_sts_token_456"


def test_duckdb_sets_writable_temp_dir_and_recovers_invalidated_connection(monkeypatch):
    """Verify writable temp_directory PRAGMA and automatic recovery if _SHARED_CONNECTION fails."""
    import src.api.database as db_mod

    con = get_db_connection()
    temp_dir = str(con.execute("SELECT current_setting('temp_directory')").fetchone()[0])
    assert temp_dir != ".tmp"

    class BrokenConn:
        def cursor(self):
            raise RuntimeError("FATAL Error: database has been invalidated")

        def close(self):
            pass

    monkeypatch.setattr(db_mod, "_SHARED_CONNECTION", BrokenConn())
    recovered = get_db_connection()
    assert recovered.execute("SELECT 42").fetchone()[0] == 42


def test_duckdb_credential_rotation_drops_shared_connection_without_closing_active_cursors(monkeypatch):
    """Rotating STS credentials swaps _SHARED_CONNECTION = None without closing active cursors."""
    import src.api.database as db_mod
    from src.api.config import settings

    monkeypatch.setattr(settings, "env", "production")
    monkeypatch.setenv("AWS_SESSION_TOKEN", "sts_token_before_rotation")
    monkeypatch.setattr(db_mod, "_SHARED_CONNECTION", None)
    monkeypatch.setattr(db_mod, "_LAST_AWS_CREDS", None)

    cursor_before = get_db_connection()
    conn_before = db_mod._SHARED_CONNECTION
    assert conn_before is not None

    close_calls = {"count": 0}
    orig_close = conn_before.close

    class CloseSpyWrapper:
        def __init__(self, inner):
            self._inner = inner

        def cursor(self):
            return self._inner.cursor()

        def execute(self, *args, **kwargs):
            return self._inner.execute(*args, **kwargs)

        def close(self):
            close_calls["count"] += 1
            return orig_close()

    spy_conn = CloseSpyWrapper(conn_before)
    monkeypatch.setattr(db_mod, "_SHARED_CONNECTION", spy_conn)

    # Rotate STS session token while cursor_before is still active
    monkeypatch.setenv("AWS_SESSION_TOKEN", "sts_token_after_rotation")
    cursor_after = get_db_connection()

    assert close_calls["count"] == 0, "Shared connection must NOT be closed underneath concurrent cursors"
    assert db_mod._SHARED_CONNECTION is not None
    assert db_mod._SHARED_CONNECTION is not spy_conn
    assert db_mod._SHARED_CONNECTION is not conn_before
    # Active pre-rotation cursor continues executing cleanly
    assert cursor_before.execute("SELECT 7").fetchone()[0] == 7
    assert cursor_after.execute("SELECT current_setting('s3_session_token')").fetchone()[0] == "sts_token_after_rotation"
    cursor_before.close()
    cursor_after.close()


