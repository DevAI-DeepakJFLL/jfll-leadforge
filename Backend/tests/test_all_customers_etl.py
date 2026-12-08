import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

# Ensure Backend directory is in sys.path for scripts import
backend_dir = Path(__file__).resolve().parent.parent
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))

from scripts.process_all_jfll_customers import normalize_company
from src.api.auth import create_token
from src.api.config import settings
from src.api.database import get_cached_parquet_path
from src.api.main import app

client = TestClient(app)


def _admin_headers() -> dict[str, str]:
    token, _ = create_token({"sub": "deepak@jfll.com", "name": "Deepak Naidu", "role": "Tech Lead"})
    return {"Authorization": f"Bearer {token}", "User-Agent": "Mozilla/5.0"}


def test_all_customers_config_and_caching():
    """Verify that all_customers dataset is registered in config and resolves to cached parquet."""
    assert "all_customers" in settings.DATASET_FILES
    assert settings.DATASET_FILES["all_customers"] == "all_customers_leads_zstd.parquet"
    path = get_cached_parquet_path("all_customers")
    assert path.exists()
    assert path.name == "all_customers_leads_zstd.parquet"


def test_list_leads_all_customers_pagination():
    """Verify status=All returns 2,185 total unique records with total_business_till_date field."""
    response = client.get("/api/v1/leads?page=1&page_size=25&status=All", headers=_admin_headers())
    assert response.status_code == 200
    payload = response.json()
    assert payload["page"] == 1
    assert payload["page_size"] == 25
    assert payload["total_records"] == 2185
    assert len(payload["data"]) == 25
    assert payload["has_next"] is True
    assert payload["audience_counts"]["all"] == 2185

    # Verify model fields include total_business_till_date
    first = payload["data"][0]
    assert "total_business_till_date" in first
    assert "credit_status" in first
    assert "sales_person" in first


def test_list_leads_all_customers_sorting_total_business():
    """Verify sorting by totalBusinessTillDate descending returns highest total business first."""
    response = client.get("/api/v1/leads?status=All&sort_by=totalBusinessTillDate&sort_order=desc&page_size=10", headers=_admin_headers())
    assert response.status_code == 200
    payload = response.json()
    data = payload["data"]
    assert len(data) == 10
    assert data[0]["total_business_till_date"] is not None
    # Verify non-increasing order
    for i in range(len(data) - 1):
        if data[i]["total_business_till_date"] is not None and data[i+1]["total_business_till_date"] is not None:
            assert data[i]["total_business_till_date"] >= data[i+1]["total_business_till_date"]


def test_list_leads_all_customers_revenue_range_filter():
    """Verify revenue filtering on status=All applies against total_business_till_date."""
    # Enterprise range (₹1 Crore+) in total business
    res_1cr = client.get("/api/v1/leads?status=All&revenue_ranges=1cr_plus", headers=_admin_headers())
    assert res_1cr.status_code == 200
    payload_1cr = res_1cr.json()
    assert payload_1cr["total_records"] > 0
    for item in payload_1cr["data"]:
        assert item["total_business_till_date"] is not None
        assert item["total_business_till_date"] >= 10000000


def test_list_leads_all_customers_case_insensitive_status():
    """Verify that lowercase status=all works identically."""
    response = client.get("/api/v1/leads?status=all&page_size=5", headers=_admin_headers())
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_records"] == 2185


def test_list_leads_all_customers_linked_duplicate_clusters():
    """Verify Unified Golden Master consolidation with 0 duplicate rows."""
    res = client.get("/api/v1/leads?status=All&search=Cargosol", headers=_admin_headers())
    assert res.status_code == 200
    payload = res.json()
    cargosol_records = [r for r in payload["data"] if "CARGOSOL" in r["full_name"].upper()]
    # Strictly 1 unified Golden Master record for Cargosol
    assert len(cargosol_records) == 1
    
    master = cargosol_records[0]
    assert master["id"] == "jfll-2212"
    assert master["merged_count"] == 2
    assert master["total_business_till_date"] >= 190000000.0  # ₹19.3 Cr combined
    assert master["merged_aliases"] is not None
    assert "jfll-1679" in master["merged_aliases"]


@pytest.mark.parametrize(
    "raw_name_1,raw_name_2,expected_normalized",
    [
        # (I) vs (INDIA) vs (IND)
        ("FAIR EXPORTS (I) PVT LTD.", "FAIR EXPORTS (INDIA) PVT LTD.", "FAIREXPORTSINDIAPRIVATELIMITED"),
        (
            "TANDEM GLOBAL LOGISTICS (I) P.LTD.",
            "TANDEM GLOBAL LOGISTICS (INDIA) PVT. LTD.",
            "TANDEMGLOBALLOGISTICSINDIAPRIVATELIMITED",
        ),
        ("SAFE WATER LINES - INDIA PVT LTD", "SAFE WATER LINES (I) PVT. LTD.", "SAFEWATERLINESINDIAPRIVATELIMITED"),
        # Stripping of division / transfer tags
        (
            "FAIR EXPORTS (INDIA) PVT LTD. (DOMESTIC DIVISION)",
            "FAIR EXPORTS (INDIA) PVT LTD.",
            "FAIREXPORTSINDIAPRIVATELIMITED",
        ),
        ("ABC EXPORTS (TRANSFER FROM AIR)", "ABC EXPORTS", "ABCEXPORTS"),
        ("XYZ INDUSTRIES (100% EOU UNIT)", "XYZ INDUSTRIES", "XYZINDUSTRIES"),
        ("GLOBAL CARGO (SEZ)", "GLOBAL CARGO", "GLOBALCARGO"),
        ("SHREE TRADERS (PROP. RAMESH)", "SHREE TRADERS", "SHREETRADERS"),
    ],
)
def test_normalize_company_deduplication_cases(raw_name_1: str, raw_name_2: str, expected_normalized: str):
    """Verify normalize_company produces identical canonical stems across country notations and business division tags."""
    norm_1 = normalize_company(raw_name_1)
    norm_2 = normalize_company(raw_name_2)
    assert norm_1 == norm_2
    assert norm_1 == expected_normalized


def test_list_leads_all_customers_synthesizes_when_combined_parquet_missing(tmp_path, monkeypatch):
    """Verify /api/v1/leads and /leads/facets fall back to active+inactive if all_customers parquet is absent."""
    from src.api.routes import get_data_source as orig_get_data_source

    missing_path = str(tmp_path / "missing_all_customers.parquet")

    def _patched_source(con=None, dataset="active"):
        if dataset == "all_customers":
            return missing_path
        return orig_get_data_source(con, dataset=dataset)

    monkeypatch.setattr("src.api.routes.get_data_source", _patched_source)

    resp = client.get("/api/v1/leads?status=All&page_size=5", headers=_admin_headers())
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["total_records"] == 2185
    assert payload["audience_counts"]["all_total"] == 2185
    assert len(payload["data"]) == 5

    facets_resp = client.get("/api/v1/leads/facets?status=All", headers=_admin_headers())
    assert facets_resp.status_code == 200
    assert facets_resp.json()["all_total"] == 2185


def test_list_leads_handles_older_parquet_missing_optional_columns(tmp_path, monkeypatch):
    """Verify older parquet files lacking merged_count/co_reps/group_total_business still return 200 OK."""
    import duckdb

    minimal_parquet = str(tmp_path / "legacy_active.parquet")
    con = duckdb.connect(":memory:")
    con.execute(
        f"""
        COPY (
            SELECT
                'jfll-1' AS id,
                'LEGACY CARGO PVT LTD' AS "Full Name",
                'Mumbai' AS "Territory",
                'Ravi Kumar' AS "Contact Person Name",
                '+91 98200 11111' AS "Mobile Number",
                'ravi@legacy.com' AS "Email",
                'Active' AS "Status",
                'Shipper / Consignee' AS "Customer Group",
                'Private Limited' AS "Type",
                'approved' AS "Credit Status",
                'Snehal' AS "Sales Person",
                125000.0 AS "Total Business Received From Cusomer In Last 3 Month",
                500000.0 AS "Total Business from 1.04.2024 till date"
        ) TO '{minimal_parquet}' (FORMAT PARQUET)
        """
    )
    con.close()

    monkeypatch.setattr("src.api.routes.get_data_source", lambda con=None, dataset="active": minimal_parquet)

    resp = client.get("/api/v1/leads?status=Active&page_size=10", headers=_admin_headers())
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert len(data) == 1
    assert data[0]["full_name"] == "LEGACY CARGO PVT LTD"
    assert data[0]["merged_count"] == 1


