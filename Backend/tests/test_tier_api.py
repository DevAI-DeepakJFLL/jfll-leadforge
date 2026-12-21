"""Tests for the isolated Tier A / Tier B API router (/api/v1/tiers)."""
from fastapi.testclient import TestClient

from src.api.auth import create_token
from src.api.config import settings
from src.api.main import app

client = TestClient(app)


def _get_auth_headers() -> dict[str, str]:
    token, _ = create_token({"sub": "deepak@jfll.com", "name": "Deepak Naidu", "role": "Tech Lead"})
    return {"Authorization": f"Bearer {token}"}


def test_get_tier_counts():
    """Verify tier summary counts endpoint."""
    headers = _get_auth_headers()
    response = client.get("/api/v1/tiers/counts", headers=headers)
    assert response.status_code == 200
    data = response.json()
    assert "tier_a" in data
    assert "tier_b" in data
    assert "parked" in data
    assert "excluded" in data
    assert "unscored" in data
    assert "all" in data
    assert data["tier_a"] > 0
    assert data["all"] == 39412


def test_get_tier_leads_pagination():
    """Verify paginated listing for Tier A leads."""
    headers = _get_auth_headers()
    response = client.get("/api/v1/tiers/leads?status=Tier A&page=1&page_size=10", headers=headers)
    assert response.status_code == 200
    data = response.json()
    assert "items" in data
    assert "total" in data
    assert "page" in data
    assert data["page"] == 1
    assert len(data["items"]) == 10
    first = data["items"][0]
    assert first["segment_status"] == "Tier A"
    assert "total_score" in first
    assert first["total_score"] >= 60  # Minimum for Tier A (normal cutoff 70, strategic override 60)
    assert "score_breakdown" in first


def test_get_tier_lead_single_breakdown():
    """Verify single lead breakdown lookup."""
    headers = _get_auth_headers()
    # First get a lead id
    list_res = client.get("/api/v1/tiers/leads?status=Tier A&page_size=1", headers=headers)
    assert list_res.status_code == 200
    lead_id = list_res.json()["items"][0]["id"]

    response = client.get(f"/api/v1/tiers/{lead_id}/breakdown", headers=headers)
    assert response.status_code == 200
    breakdown = response.json()
    assert breakdown["id"] == lead_id
    assert "score_breakdown" in breakdown
    assert "frequency_score" in breakdown["score_breakdown"]
    assert "mode_score" in breakdown["score_breakdown"]


def test_tier_endpoints_unauthorized_or_invalid_token():
    """Verify that invalid/expired token or production unauthenticated request returns 401."""
    # 1. Invalid Bearer token
    invalid_headers = {"Authorization": "Bearer invalid.expired.token"}
    res1 = client.get("/api/v1/tiers/counts", headers=invalid_headers)
    assert res1.status_code == 401
    assert "Invalid or expired session token" in res1.json()["detail"]

    res2 = client.get("/api/v1/tiers/leads", headers=invalid_headers)
    assert res2.status_code == 401
    assert "Invalid or expired session token" in res2.json()["detail"]

    res3 = client.get("/api/v1/tiers/some-lead-id/breakdown", headers=invalid_headers)
    assert res3.status_code == 401
    assert "Invalid or expired session token" in res3.json()["detail"]

    # 2. Production environment without auth
    orig_env = settings.env
    try:
        settings.env = "production"
        res_prod_counts = client.get("/api/v1/tiers/counts")
        assert res_prod_counts.status_code == 401
        assert "Authentication required to access tiered leads" in res_prod_counts.json()["detail"]

        res_prod_leads = client.get("/api/v1/tiers/leads")
        assert res_prod_leads.status_code == 401
        assert "Authentication required to access tiered leads" in res_prod_leads.json()["detail"]

        res_prod_breakdown = client.get("/api/v1/tiers/some-lead-id/breakdown")
        assert res_prod_breakdown.status_code == 401
        assert "Authentication required to access tiered leads" in res_prod_breakdown.json()["detail"]
    finally:
        settings.env = orig_env


def test_tier_leads_faceted_filtering_perishables_and_mumbai():
    """Verify multi-faceted filtering for SOP Tier A with Category, City, Mode, and Role."""
    headers = _get_auth_headers()

    # 1. Tier A + Perishables
    res_perishables = client.get("/api/v1/tiers/leads?status=Tier A&categories=Perishables&page_size=10", headers=headers)
    assert res_perishables.status_code == 200
    data_p = res_perishables.json()
    assert data_p["total"] == 250
    assert all(item["category"] == "Perishables" for item in data_p["items"])
    assert all(item["segment_status"] == "Tier A" for item in data_p["items"])

    # 2. Tier A + Perishables + Mumbai (verifying the exact user reported test case)
    res_mumbai = client.get("/api/v1/tiers/leads?status=Tier A&categories=Perishables&cities=MUMBAI&page_size=100", headers=headers)
    assert res_mumbai.status_code == 200
    data_m = res_mumbai.json()
    assert data_m["total"] == 60
    assert len(data_m["items"]) == 60
    assert all("mumbai" in item["city"].lower() for item in data_m["items"])
    assert all(item["category"] == "Perishables" for item in data_m["items"])

    # 3. Tier A + Perishables + Mumbai + Transport Mode Air
    res_air = client.get("/api/v1/tiers/leads?status=Tier A&categories=Perishables&cities=MUMBAI&transport_modes=Air", headers=headers)
    assert res_air.status_code == 200
    data_air = res_air.json()
    assert data_air["total"] == 56
    assert all(item["transport_mode"] == "Air" for item in data_air["items"])

    # 4. Tier A + Pharma & Healthcare + Hyderabad (with URL encoded &)
    res_pharma = client.get("/api/v1/tiers/leads?status=Tier A&categories=Pharma%20%26%20Healthcare&cities=HYDERABAD", headers=headers)
    assert res_pharma.status_code == 200
    assert res_pharma.json()["total"] == 95

    # 5. Filtered Tier Counts
    res_counts = client.get("/api/v1/tiers/counts?categories=Perishables&cities=MUMBAI", headers=headers)
    assert res_counts.status_code == 200
    counts = res_counts.json()
    assert counts["tier_a"] == 60


def test_tier_leads_hs_code_filtering():
    """Verify HS Code filtering on both /leads and /counts with normalization."""
    headers = _get_auth_headers()

    # 1. 4-digit Heading Search (e.g. 2709 Crude Petroleum)
    res_2709 = client.get("/api/v1/tiers/leads?hs_code=2709&page_size=20", headers=headers)
    assert res_2709.status_code == 200
    data_2709 = res_2709.json()
    assert data_2709["total"] > 0
    assert all("2709" in item["top_hs_codes"] for item in data_2709["items"])

    # 2. Punctuation normalization (e.g. '2709.00' should clean to '270900')
    res_punct = client.get("/api/v1/tiers/leads?hs_code=2709.00&page_size=20", headers=headers)
    assert res_punct.status_code == 200
    data_punct = res_punct.json()
    assert data_punct["total"] > 0
    assert all("270900" in item["top_hs_codes"] for item in data_punct["items"])

    # 3. HS Code with Tier A filter
    res_tier_a = client.get("/api/v1/tiers/leads?hs_code=2709&status=Tier A", headers=headers)
    assert res_tier_a.status_code == 200
    data_tier_a = res_tier_a.json()
    assert all(item["segment_status"] == "Tier A" for item in data_tier_a["items"])
    assert all("2709" in item["top_hs_codes"] for item in data_tier_a["items"])

    # 4. Tier Counts with HS Code
    res_counts = client.get("/api/v1/tiers/counts?hs_code=2709", headers=headers)
    assert res_counts.status_code == 200
    counts = res_counts.json()
    assert counts["all"] == data_2709["total"]
    assert counts["tier_a"] == data_tier_a["total"]


def test_tier_lead_breakdown_includes_enriched_fields():
    """Verify single lead breakdown includes country, website, total_weight_kg, and linked_partners."""
    headers = _get_auth_headers()
    response = client.get("/api/v1/tiers/dm-val-01111/breakdown", headers=headers)
    assert response.status_code == 200
    data = response.json()
    assert data["id"] == "dm-val-01111"
    assert data["country"] == "India"
    assert data["website"] == "https://www.meron.com"
    assert data["total_weight_kg"] == 3360.0
    assert "BEE BIOTECH" in data["linked_partners"]


def test_tier_leads_case_insensitive_country_diacritics_and_enriched_search():
    """Verify case-insensitive country filter, Turkish diacritic city matching, and website/linked_partners search."""
    headers = _get_auth_headers()

    # 1. Case-insensitive country filter
    res_tur = client.get("/api/v1/tiers/leads?countries=turkey&page_size=100", headers=headers)
    assert res_tur.status_code == 200
    tur_data = res_tur.json()
    assert tur_data["total"] == 55
    assert all(item["country"] == "Turkey" for item in tur_data["items"])

    # 2. Turkish diacritics in city filter (İstanbul / Tekirdağ / İzmir)
    res_ist = client.get("/api/v1/tiers/leads?cities=İstanbul&page_size=50", headers=headers)
    assert res_ist.status_code == 200
    assert res_ist.json()["total"] == 25

    res_tek = client.get("/api/v1/tiers/leads?cities=Tekirdağ&page_size=10", headers=headers)
    assert res_tek.status_code == 200
    assert res_tek.json()["total"] == 1
    assert "Tekirdag" in res_tek.json()["items"][0]["city"]

    # 3. Search matches website and linked_partners
    res_web = client.get("/api/v1/tiers/leads?search=meron.com&page_size=10", headers=headers)
    assert res_web.status_code == 200
    assert any(item["id"] == "dm-val-01111" for item in res_web.json()["items"])

    res_partner = client.get("/api/v1/tiers/leads?search=TAIYO%20KAGAKU&page_size=10", headers=headers)
    assert res_partner.status_code == 200
    assert any(item["id"] == "dm-tur-00001" for item in res_partner.json()["items"])


def test_tier_leads_column_safe_legacy_parquet_fallback(tmp_path, monkeypatch):
    """Verify tier endpoints safely fallback to NULL when run against older Parquets lacking optional columns."""
    import duckdb

    legacy_dm = tmp_path / "legacy_dm.parquet"
    legacy_tiers = tmp_path / "legacy_tiers.parquet"
    con = duckdb.connect(":memory:")
    con.execute(
        f"""
        COPY (
            SELECT
                'dm-leg-00001' AS id,
                'LEGACY PHARMA PVT LTD' AS company_name,
                'Exporter' AS role,
                'Air' AS transport_mode,
                'Pharma & Healthcare' AS category,
                'APIs' AS subcategory,
                'Both Phone & Email' AS contact_type,
                '022-12345678' AS phone,
                'info@legacy.example' AS email,
                '0123456789' AS tax_id,
                'MUMBAI' AS city,
                'Andheri East, Mumbai' AS address,
                '400069' AS pin_code,
                '' AS directors,
                'Mumbai -> EU' AS trade_lanes,
                '300490' AS top_hs_codes,
                CAST(50 AS BIGINT) AS total_shipments,
                CAST(500000.0 AS DOUBLE) AS total_value_usd,
                '2026-01-01' AS latest_activity_date,
                'valid' AS dataset_type
        ) TO '{legacy_dm}' (FORMAT PARQUET, COMPRESSION ZSTD)
        """
    )
    con.execute(
        f"""
        COPY (
            SELECT
                'dm-leg-00001' AS id,
                'LEGACY PHARMA PVT LTD' AS company_name,
                'Tier A' AS segment_status,
                'High score' AS tier_reason,
                80 AS total_score,
                65 AS base_score,
                15 AS bonus_points,
                20 AS frequency_score,
                15 AS freight_control_score,
                10 AS lane_score,
                10 AS commodity_score,
                10 AS mode_score,
                0 AS volume_trend_score,
                0 AS recency_score,
                10 AS regulated_plant_bonus,
                5 AS cluster_bonus,
                '' AS missing_fields,
                '2026-01-01T00:00:00Z' AS scored_at,
                'v1' AS rules_version
        ) TO '{legacy_tiers}' (FORMAT PARQUET, COMPRESSION ZSTD)
        """
    )
    con.close()

    def _fake_parquet_path(dataset: str = "active"):
        if dataset == "datamyne_tiers":
            return legacy_tiers
        return legacy_dm

    monkeypatch.setattr("src.api.tier_routes.get_cached_parquet_path", _fake_parquet_path)

    headers = _get_auth_headers()
    res_leads = client.get("/api/v1/tiers/leads?search=LEGACY&countries=india", headers=headers)
    assert res_leads.status_code == 200
    items = res_leads.json()["items"]
    assert len(items) == 1
    assert items[0]["id"] == "dm-leg-00001"
    assert items[0]["website"] is None
    assert items[0]["total_weight_kg"] is None
    assert items[0]["linked_partners"] is None

    res_counts = client.get("/api/v1/tiers/counts?search=LEGACY", headers=headers)
    assert res_counts.status_code == 200
    assert res_counts.json()["tier_a"] == 1

    res_breakdown = client.get("/api/v1/tiers/dm-leg-00001/breakdown", headers=headers)
    assert res_breakdown.status_code == 200
    bd = res_breakdown.json()
    assert bd["website"] is None
    assert bd["total_weight_kg"] is None
    assert bd["linked_partners"] is None


def test_get_available_columns_is_ttl_memoized(monkeypatch):
    """_get_available_columns caches DESCRIBE results per path until TTL expiry."""
    import time

    import src.api.tier_routes as tr
    from src.api.database import get_cached_parquet_path, get_db_connection

    if hasattr(tr, "clear_available_columns_cache"):
        tr.clear_available_columns_cache()

    now = [2000.0]
    monkeypatch.setattr(time, "time", lambda: now[0])

    dm_path = get_cached_parquet_path("datamyne")
    exec_calls = {"count": 0}

    class SpyConn:
        def __init__(self, real):
            self._real = real

        def execute(self, sql, *args, **kwargs):
            if "DESCRIBE" in sql:
                exec_calls["count"] += 1
            return self._real.execute(sql, *args, **kwargs)

    con = get_db_connection()
    spy = SpyConn(con)
    try:
        cols1 = tr._get_available_columns(spy, dm_path)
        cols2 = tr._get_available_columns(spy, dm_path)
        assert cols1 is not None
        assert cols1 == cols2
        assert exec_calls["count"] == 1

        # Advance past TTL -> cache entry expires and DESCRIBE executes again
        now[0] = 2400.0
        cols3 = tr._get_available_columns(spy, dm_path)
        assert cols3 == cols1
        assert exec_calls["count"] == 2
    finally:
        con.close()


def test_tier_multi_tab_same_device_fingerprint_allowed_and_wrong_fp_rejected(tmp_path, monkeypatch):
    """Tab 1 remains authorized on all tier endpoints when Tab 2 logs in on the same device."""
    from src.api.access_control import DEFAULT_INITIAL_PASSWORD
    from src.api.session_store import clear_all_sessions

    monkeypatch.setenv("ACCESS_CONTROL_PATH", str(tmp_path / "tier_tab_access.json"))
    clear_all_sessions()
    fp = "fp-tier-multi-tab"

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
    assert client.get("/api/v1/tiers/counts", headers=tab1_headers).status_code == 200
    leads_res = client.get("/api/v1/tiers/leads?page=1&page_size=2", headers=tab1_headers)
    assert leads_res.status_code == 200
    lead_id = leads_res.json()["items"][0]["id"]
    assert client.get(f"/api/v1/tiers/{lead_id}/breakdown", headers=tab1_headers).status_code == 200

    bad_res = client.get(
        "/api/v1/tiers/counts",
        headers={
            "Authorization": f"Bearer {token_2}",
            "User-Agent": "Mozilla/5.0",
            "X-Device-Fingerprint": "fp-wrong-device",
        },
    )
    assert bad_res.status_code == 401
    assert "SESSION_SUPERSEDED" in bad_res.json()["detail"]


def test_tier_city_aliases_and_placeholder_directors_filter(tmp_path, monkeypatch):
    """BENGALURU matches BANGALORE, NEW DELHI matches DELHI, and has_directors excludes placeholder strings."""
    import duckdb

    dm_path = tmp_path / "dm_alias.parquet"
    tiers_path = tmp_path / "tiers_alias.parquet"
    con = duckdb.connect(":memory:")
    con.execute(
        f"""
        COPY (
            SELECT 'dm-1' AS id, 'BLR CO' AS company_name, 'India' AS country, 'Exporter' AS role,
                   'Air' AS transport_mode, 'Perishables' AS category, 'Produce' AS subcategory,
                   'Both Phone & Email' AS contact_type, '123' AS phone, 'a@b.com' AS email,
                   '1' AS tax_id, 'BANGALORE' AS city, '' AS address, '' AS pin_code,
                   'Real Director' AS directors, 'PER/AIR' AS trade_lanes, '0806' AS top_hs_codes,
                   10 AS total_shipments, 1000.0 AS total_value_usd, '2026-01-01' AS latest_activity_date, 'valid' AS dataset_type
            UNION ALL
            SELECT 'dm-2', 'DEL CO', 'India', 'Exporter', 'Air', 'Perishables', 'Produce',
                   'Both Phone & Email', '123', 'a@b.com', '2', 'DELHI', '', '',
                   'Corporate (Corporate)', 'PER/AIR', '0806', 10, 1000.0, '2026-01-01', 'valid'
            UNION ALL
            SELECT 'dm-3', 'BRA CO', 'Brazil', 'Importer', 'Air', 'Chemicals & Materials', 'APIs',
                   'Both Phone & Email', '123', 'a@b.com', '', 'São Paulo', '', '',
                   'nan (nan)', 'India-Brazil/Air', '2934', 4, 2000.0, '2026-01-01', 'valid'
        ) TO '{dm_path}' (FORMAT PARQUET, COMPRESSION ZSTD)
        """
    )
    con.execute(
        f"""
        COPY (
            SELECT 'dm-1' AS id, 'BLR CO' AS company_name, 'Tier A' AS segment_status, 'score' AS tier_reason,
                   80 AS total_score, 70 AS base_score, 10 AS bonus_points, 20 AS frequency_score,
                   15 AS freight_control_score, 10 AS lane_score, 10 AS commodity_score, 15 AS mode_score,
                   0 AS volume_trend_score, 0 AS recency_score, 10 AS regulated_plant_bonus, 0 AS cluster_bonus,
                   '' AS missing_fields, '2026-01-01' AS scored_at, 'v1' AS rules_version
            UNION ALL
            SELECT 'dm-2', 'DEL CO', 'Tier A', 'score', 80, 70, 10, 20, 15, 10, 10, 15, 0, 0, 10, 0, '', '2026-01-01', 'v1'
            UNION ALL
            SELECT 'dm-3', 'BRA CO', 'Tier B', 'score', 60, 60, 0, 10, 10, 10, 10, 20, 0, 0, 0, 0, '', '2026-01-01', 'v1'
        ) TO '{tiers_path}' (FORMAT PARQUET, COMPRESSION ZSTD)
        """
    )
    con.close()

    monkeypatch.setattr(
        "src.api.tier_routes.get_cached_parquet_path",
        lambda ds="active": tiers_path if ds == "datamyne_tiers" else dm_path,
    )
    headers = _get_auth_headers()

    blr = client.get("/api/v1/tiers/leads?cities=BENGALURU", headers=headers)
    assert blr.status_code == 200
    assert [i["id"] for i in blr.json()["items"]] == ["dm-1"]

    del_res = client.get("/api/v1/tiers/leads?cities=NEW%20DELHI", headers=headers)
    assert del_res.status_code == 200
    assert [i["id"] for i in del_res.json()["items"]] == ["dm-2"]

    dir_res = client.get("/api/v1/tiers/leads?has_directors=true", headers=headers)
    assert dir_res.status_code == 200
    assert [i["id"] for i in dir_res.json()["items"]] == ["dm-1"]


