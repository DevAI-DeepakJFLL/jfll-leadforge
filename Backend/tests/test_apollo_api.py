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





