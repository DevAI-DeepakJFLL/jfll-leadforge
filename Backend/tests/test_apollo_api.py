from fastapi.testclient import TestClient

from src.api.main import app

client = TestClient(app)


def test_apollo_leads_pagination():
    response = client.get("/api/v1/apollo/leads?page=1&page_size=5")
    assert response.status_code == 200
    data = response.json()
    assert data["page"] == 1
    assert data["page_size"] == 5
    assert data["total_records"] == 684669
    assert len(data["data"]) == 5
    assert data["audience_counts"] is not None
    assert data["audience_counts"]["all"] == 684669
    first_lead = data["data"][0]
    assert "organization_name" in first_lead
    assert "industry" in first_lead
    assert "phone" in first_lead


def test_apollo_leads_industry_filter():
    response = client.get("/api/v1/apollo/leads?industry=automotive&page_size=5")
    assert response.status_code == 200
    data = response.json()
    assert data["total_records"] == 39760
    assert len(data["data"]) == 5
    for lead in data["data"]:
        assert lead["industry"].lower() == "automotive"


def test_apollo_leads_search():
    response = client.get("/api/v1/apollo/leads?search=logistics&page_size=3")
    assert response.status_code == 200
    data = response.json()
    assert data["total_records"] > 0
    assert len(data["data"]) <= 3


def test_apollo_leads_dynamic_audience_counts():
    # Baseline apollo leads count
    res_base = client.get("/api/v1/apollo/leads?page_size=5")
    assert res_base.status_code == 200
    base_counts = res_base.json()["audience_counts"]
    assert base_counts["all"] == 684669

    # Filter by industry
    res_ind = client.get("/api/v1/apollo/leads?industry=automotive&page_size=5")
    assert res_ind.status_code == 200
    ind_payload = res_ind.json()
    ind_counts = ind_payload["audience_counts"]
    assert ind_payload["total_records"] == 39760
    assert ind_counts["all"] == 39760
    assert ind_counts["top_cargo_verticals"] == 39760
    assert ind_counts["all"] < base_counts["all"]

    # Filter by search
    res_search = client.get("/api/v1/apollo/leads?search=boeing&page_size=5")
    assert res_search.status_code == 200
    search_payload = res_search.json()
    search_counts = search_payload["audience_counts"]
    assert search_counts["all"] == search_payload["total_records"]
    assert search_counts["all"] < base_counts["all"]


def test_apollo_leads_tab_filter():
    response = client.get("/api/v1/apollo/leads?tab=high_headcount&page_size=5")
    assert response.status_code == 200
    data = response.json()
    for lead in data["data"]:
        if lead["employee_count"] is not None:
            assert lead["employee_count"] >= 100


def test_apollo_stats_endpoint():
    response = client.get("/api/v1/apollo/stats")
    assert response.status_code == 200
    data = response.json()
    assert data["total_records"] == 684669
    assert len(data["top_industries"]) > 0
    assert data["top_industries"][0]["industry"] == "construction"
    assert data["top_industries"][0]["count"] == 91646


def test_apollo_stats_unauthorized():
    from src.api.config import settings

    # 1. Invalid Bearer token
    res = client.get("/api/v1/apollo/stats", headers={"Authorization": "Bearer invalid.token"})
    assert res.status_code == 401
    assert "Invalid or expired session token" in res.json()["detail"]

    # 2. Production env without auth
    orig_env = settings.env
    try:
        settings.env = "production"
        res_prod = client.get("/api/v1/apollo/stats")
        assert res_prod.status_code == 401
        assert "Authentication required to access Apollo stats" in res_prod.json()["detail"]
    finally:
        settings.env = orig_env


def test_company_contacts_endpoint():
    # Boeing organization_id: 54a1229169702d9a8b695403
    response = client.get("/api/v1/apollo/companies/54a1229169702d9a8b695403/contacts?page=1&page_size=5")
    assert response.status_code == 200
    data = response.json()
    assert data["page"] == 1
    assert data["page_size"] == 5
    assert data["total_records"] > 0
    assert len(data["data"]) == 5
    first_contact = data["data"][0]
    assert "person_name" in first_contact
    assert "job_title" in first_contact
    assert first_contact["organization_id"] == "54a1229169702d9a8b695403"


def test_company_contacts_sister_resolution_fallback():
    # Organization with sister branch resolution (e.g. General Motors)
    response = client.get("/api/v1/apollo/companies/nonexistent_org_id_123/contacts?company=General+Motors&page=1&page_size=5")
    assert response.status_code == 200
    data = response.json()
    assert data["total_records"] > 0
    assert len(data["data"]) > 0


def test_apollo_contacts_global_search():
    response = client.get("/api/v1/apollo/contacts?search=logistics&logistics_only=true&page_size=5")
    assert response.status_code == 200
    data = response.json()
    assert data["page"] == 1
    assert data["total_records"] > 0
    assert len(data["data"]) == 5
    for contact in data["data"]:
        assert contact["is_logistics_role"] is True


def test_apollo_contacts_search_company_streaming():
    response = client.get("/api/v1/apollo/contacts?search=The+Boeing+Company&logistics_only=true&page_size=3")
    assert response.status_code == 200
    data = response.json()
    assert data["page"] == 1
    assert data["total_records"] > 0
    assert len(data["data"]) > 0


def test_apollo_contacts_by_organization_id():
    response = client.get("/api/v1/apollo/contacts?organization_id=54a1229169702d9a8b695403&page_size=3")
    assert response.status_code == 200
    data = response.json()
    assert data["page"] == 1
    assert data["total_records"] > 0
    assert len(data["data"]) > 0
    for contact in data["data"]:
        assert contact["organization_id"] == "54a1229169702d9a8b695403"


def test_apollo_contacts_by_company_lnt_two_stage():
    response = client.get("/api/v1/apollo/contacts?company=LARSEN+AND+TOUBRO+LIMITED&page_size=5")
    assert response.status_code == 200
    data = response.json()
    assert data["page"] == 1
    assert data["total_records"] > 0
    assert len(data["data"]) > 0


def test_apollo_contacts_by_company_sanofi_two_stage():
    response = client.get("/api/v1/apollo/contacts?company=SANOFI+INDIA+LIMITED&page_size=5")
    assert response.status_code == 200
    data = response.json()
    assert data["page"] == 1
    assert data["total_records"] > 0
    assert len(data["data"]) > 0


def test_apollo_contacts_nonexistent_company():
    response = client.get("/api/v1/apollo/contacts?company=NONEXISTENT_COMPANY_XYZ_99999&page_size=5")
    assert response.status_code == 200
    data = response.json()
    assert data["total_records"] == 0
    assert len(data["data"]) == 0


def test_search_apollo_contacts_with_two_stage_org_id_fallback():
    """
    Verifies two-stage ID fallback: when an organization_id with 0 direct contacts
    is passed alongside a valid company name, the endpoint resolves sister IDs
    and returns verified contacts instead of an empty result set.
    """
    response = client.get(
        "/api/v1/apollo/contacts?organization_id=nonexistent_dummy_org_99999&company=Boeing&page_size=5"
    )
    assert response.status_code == 200
    data = response.json()
    assert data["total_records"] > 0
    assert len(data["data"]) > 0
    for contact in data["data"]:
        assert contact["person_id"] is not None


def test_apollo_multi_tab_same_device_fingerprint_works_across_apollo_routes(tmp_path, monkeypatch):
    """Tab 1 remains authorized across all 4 Apollo endpoints when Tab 2 logs in on the same device."""
    from src.api.access_control import DEFAULT_INITIAL_PASSWORD
    from src.api.session_store import clear_all_sessions

    monkeypatch.setenv("ACCESS_CONTROL_PATH", str(tmp_path / "apollo_tab_access.json"))
    clear_all_sessions()
    fp = "fp-apollo-multi-tab"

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

    assert client.get("/api/v1/apollo/leads?page=1&page_size=2", headers=tab1_headers).status_code == 200
    assert client.get("/api/v1/apollo/stats", headers=tab1_headers).status_code == 200
    assert (
        client.get(
            "/api/v1/apollo/companies/54a1229169702d9a8b695403/contacts?page=1&page_size=2",
            headers=tab1_headers,
        ).status_code
        == 200
    )
    assert (
        client.get(
            "/api/v1/apollo/contacts?organization_id=54a1229169702d9a8b695403&page_size=2",
            headers=tab1_headers,
        ).status_code
        == 200
    )

    # Wrong device fingerprint on Apollo endpoint is rejected
    bad_res = client.get(
        "/api/v1/apollo/stats",
        headers={
            "Authorization": f"Bearer {token_2}",
            "User-Agent": "Mozilla/5.0",
            "X-Device-Fingerprint": "fp-wrong-device",
        },
    )
    assert bad_res.status_code == 401
    assert "SESSION_SUPERSEDED" in bad_res.json()["detail"]


def test_apollo_contacts_filters_by_company_and_search_together():
    """Passing both company and search filters contacts within that company by the search query."""
    res_all = client.get("/api/v1/apollo/contacts?company=Boeing&page_size=20")
    assert res_all.status_code == 200
    all_items = res_all.json()["data"]
    assert len(all_items) > 0
    assert any("avionics" not in (c.get("job_title") or "").lower() for c in all_items)

    res_filtered = client.get("/api/v1/apollo/contacts?company=Boeing&search=Avionics&page_size=20")
    assert res_filtered.status_code == 200
    filtered_data = res_filtered.json()
    assert filtered_data["total_records"] > 0
    assert len(filtered_data["data"]) > 0
    for contact in filtered_data["data"]:
        haystack = " ".join(
            [
                contact.get("person_name") or "",
                contact.get("job_title") or "",
                contact.get("email") or "",
            ]
        ).lower()
        assert "avionics" in haystack, f"Contact {contact} did not match search='Avionics'"
        assert "boeing" in (contact.get("employer_name") or "").lower() or "boeing" in (contact.get("email") or "").lower()


def test_apollo_and_tier_endpoints_always_close_duckdb_cursors(monkeypatch):
    """All DuckDB-backed routes in routes.py and tier_routes.py close cursors on success, cache hit, and error."""
    from src.api.auth import create_token
    from src.api.cache import clear_complex_query_cache
    from src.api.database import get_db_connection as real_get_db_connection

    clear_complex_query_cache()
    token, _ = create_token({"sub": "deepak@jfll.com", "name": "Deepak Naidu", "role": "Tech Lead"})
    headers = {"Authorization": f"Bearer {token}", "User-Agent": "Mozilla/5.0"}

    tracker = {"opened": 0, "closed": 0}

    class TrackedCursor:
        def __init__(self, inner):
            self._inner = inner
            self._closed = False

        def execute(self, *args, **kwargs):
            self._inner.execute(*args, **kwargs)
            return self

        def executemany(self, *args, **kwargs):
            self._inner.executemany(*args, **kwargs)
            return self

        def fetchone(self):
            return self._inner.fetchone()

        def fetchall(self):
            return self._inner.fetchall()

        @property
        def description(self):
            return self._inner.description

        def close(self):
            if not self._closed:
                self._closed = True
                tracker["closed"] += 1
            return self._inner.close()

    def tracked_get_db_connection():
        tracker["opened"] += 1
        return TrackedCursor(real_get_db_connection())

    monkeypatch.setattr("src.api.routes.get_db_connection", tracked_get_db_connection)
    monkeypatch.setattr("src.api.tier_routes.get_db_connection", tracked_get_db_connection)

    assert client.get("/api/v1/apollo/leads?page=1&page_size=2", headers=headers).status_code == 200
    assert tracker["opened"] == tracker["closed"]

    assert client.get("/api/v1/apollo/stats", headers=headers).status_code == 200
    assert tracker["opened"] == tracker["closed"]

    assert (
        client.get(
            "/api/v1/apollo/companies/54a1229169702d9a8b695403/contacts?page=1&page_size=2",
            headers=headers,
        ).status_code
        == 200
    )
    assert tracker["opened"] == tracker["closed"]

    # Call search_apollo_contacts twice: second call hits early cache return and must still close cursor
    contacts_url = "/api/v1/apollo/contacts?organization_id=54a1229169702d9a8b695403&page_size=2"
    assert client.get(contacts_url, headers=headers).status_code == 200
    assert tracker["opened"] == tracker["closed"]
    assert client.get(contacts_url, headers=headers).status_code == 200
    assert tracker["opened"] == tracker["closed"]

    assert client.get("/api/v1/hot-leads?page=1&page_size=2", headers=headers).status_code == 200
    assert tracker["opened"] == tracker["closed"]

    assert (
        client.patch(
            "/api/v1/hot-leads/9999/contact",
            json={"phone": "+91 98765 00000"},
            headers=headers,
        ).status_code
        == 404
    )
    assert tracker["opened"] == tracker["closed"]

    assert client.get("/api/v1/tiers/counts", headers=headers).status_code == 200
    assert tracker["opened"] == tracker["closed"]

    tier_res = client.get("/api/v1/tiers/leads?status=Tier+A&page=1&page_size=2", headers=headers)
    assert tier_res.status_code == 200
    assert tracker["opened"] == tracker["closed"]

    lead_id = tier_res.json()["items"][0]["id"]
    assert client.get(f"/api/v1/tiers/{lead_id}/breakdown", headers=headers).status_code == 200
    assert tracker["opened"] == tracker["closed"]
    assert tracker["opened"] >= 10

    # Also verify cursors close when DuckDB raises mid-query across routes and tier_routes
    class FailingCursor:
        def __init__(self):
            self._closed = False

        def execute(self, *args, **kwargs):
            raise RuntimeError("simulated duckdb execution failure")

        def executemany(self, *args, **kwargs):
            raise RuntimeError("simulated duckdb execution failure")

        def close(self):
            if not self._closed:
                self._closed = True
                tracker["closed"] += 1

    def failing_get_db_connection():
        tracker["opened"] += 1
        return FailingCursor()

    monkeypatch.setattr("src.api.routes.get_db_connection", failing_get_db_connection)
    monkeypatch.setattr("src.api.tier_routes.get_db_connection", failing_get_db_connection)

    assert client.get("/api/v1/apollo/leads?page=1&page_size=2", headers=headers).status_code == 500
    assert tracker["opened"] == tracker["closed"]
    assert client.get("/api/v1/apollo/stats", headers=headers).status_code == 500
    assert tracker["opened"] == tracker["closed"]
    assert client.get("/api/v1/apollo/companies/abc/contacts", headers=headers).status_code == 500
    assert tracker["opened"] == tracker["closed"]
    assert client.get("/api/v1/apollo/contacts?search=x_uncached_err_999", headers=headers).status_code == 500
    assert tracker["opened"] == tracker["closed"]
    assert client.get("/api/v1/hot-leads?page=1&page_size=2", headers=headers).status_code == 500
    assert tracker["opened"] == tracker["closed"]
    assert client.patch("/api/v1/hot-leads/1/contact", json={"phone": "123"}, headers=headers).status_code == 500
    assert tracker["opened"] == tracker["closed"]
    assert client.get("/api/v1/tiers/counts", headers=headers).status_code == 500
    assert tracker["opened"] == tracker["closed"]
    assert client.get("/api/v1/tiers/leads", headers=headers).status_code == 500
    assert tracker["opened"] == tracker["closed"]
    assert client.get("/api/v1/tiers/dm-val-01111/breakdown", headers=headers).status_code == 500
    assert tracker["opened"] == tracker["closed"]


