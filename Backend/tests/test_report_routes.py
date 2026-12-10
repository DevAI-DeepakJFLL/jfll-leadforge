from fastapi.testclient import TestClient

from src.api.main import app

client = TestClient(app)

def test_get_report_companies_autocomplete():
    response = client.get("/api/v1/reports/companies?q=Titan")
    assert response.status_code == 200
    data = response.json()
    assert isinstance(data, list)
    assert len(data) > 0
    assert any("TITAN LABORATORIES" in item["company_name"] for item in data)

def test_post_generate_report():
    response = client.post(
        "/api/v1/reports/generate",
        json={
            "company_name_or_id": "Titan Laboratories",
            "prepared_for": "Mumbai Sales Branch",
            "prepared_by": "Tyra Theknath",
        },
    )
    assert response.status_code == 200
    report = response.json()
    assert "TITAN LABORATORIES" in report["header"]["company_name"]
    assert report["section_2_trade_lane"]["total_shipments"] == 130
    assert len(report["section_4_contacts"]) >= 1

def test_post_export_docx_stream_and_sanitized_filename():
    # 1. Generate report data
    gen_resp = client.post(
        "/api/v1/reports/generate",
        json={"company_name_or_id": "Titan Laboratories"},
    )
    assert gen_resp.status_code == 200
    report_data = gen_resp.json()
    # Test date with slashes
    report_data["header"]["date"] = "07/11/2026"

    # 2. Export docx
    doc_resp = client.post("/api/v1/reports/export-docx", json=report_data)
    assert doc_resp.status_code == 200
    assert doc_resp.headers["content-type"] == "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    
    cd_header = doc_resp.headers.get("content-disposition", "")
    assert "attachment; filename=" in cd_header
    assert "07_11_2026" in cd_header
    assert "/" not in cd_header.split("filename=")[1]
    
    # Check binary buffer starts with PK zip header (0x50, 0x4B)
    assert doc_resp.content[:2] == b"PK"
    assert len(doc_resp.content) > 1000

def test_post_export_docx_crlf_header_injection_defense():
    """Verify CWE-113 defense: CRLF injection in company_name is sanitized and cannot split headers."""
    gen_resp = client.post(
        "/api/v1/reports/generate",
        json={"company_name_or_id": "Titan Laboratories"},
    )
    assert gen_resp.status_code == 200
    report_data = gen_resp.json()
    report_data["header"]["company_name"] = "Titan Laboratories\r\nInjected-Header: evil\r\n"

    doc_resp = client.post("/api/v1/reports/export-docx", json=report_data)
    assert doc_resp.status_code == 200
    cd_header = doc_resp.headers.get("content-disposition", "")
    assert "\r" not in cd_header
    assert "\n" not in cd_header
    assert "Injected-Header" in cd_header
    assert doc_resp.content[:2] == b"PK"

def test_report_production_auth_enforcement(monkeypatch):
    """Verify CWE-306 defense: Report endpoints enforce authentication when in production environment."""
    gen_resp_local = client.post("/api/v1/reports/generate", json={"company_name_or_id": "Titan"})
    valid_report_data = gen_resp_local.json()

    from src.api.config import settings
    monkeypatch.setattr(settings, "env", "production")

    resp_comp = client.get("/api/v1/reports/companies?q=Titan")
    assert resp_comp.status_code == 401
    assert "Authentication required" in resp_comp.json()["detail"]

    resp_gen = client.post("/api/v1/reports/generate", json={"company_name_or_id": "Titan"})
    assert resp_gen.status_code == 401

    resp_exp = client.post("/api/v1/reports/export-docx", json=valid_report_data)
    assert resp_exp.status_code == 401

    resp_enrich = client.post("/api/v1/reports/enrich-web", json=valid_report_data)
    assert resp_enrich.status_code == 401

def test_post_enrich_web_endpoint():
    gen_resp = client.post("/api/v1/reports/generate", json={"company_name_or_id": "Titan Laboratories"})
    assert gen_resp.status_code == 200
    report_data = gen_resp.json()

    enrich_resp = client.post("/api/v1/reports/enrich-web", json=report_data)
    assert enrich_resp.status_code == 200
    enriched = enrich_resp.json()
    assert enriched["header"]["company_name"] == report_data["header"]["company_name"]
    # Check that trade lane numbers are strictly preserved
    assert enriched["section_2_trade_lane"]["total_shipments"] == report_data["section_2_trade_lane"]["total_shipments"]

def test_report_contacts_max_length_validation():
    """Verify CWE-770 defense: Pydantic rejects oversized contacts collections (>100 items)."""
    gen_resp = client.post(
        "/api/v1/reports/generate",
        json={"company_name_or_id": "Titan Laboratories"},
    )
    report_data = gen_resp.json()
    # Inject 105 contact items
    report_data["section_4_contacts"] = [
        {"name": f"User {i}", "designation": "Manager", "contact_info": "u@test.com", "notes": "Test"}
        for i in range(105)
    ]
    doc_resp = client.post("/api/v1/reports/export-docx", json=report_data)
    assert doc_resp.status_code == 422


def test_post_generate_report_with_lead_id_and_source_disambiguation():
    """Verify endpoint correctly uses lead_id and source to disambiguate Apollo accounts."""
    resp = client.post(
        "/api/v1/reports/generate",
        json={
            "company_name_or_id": "Baumer",
            "lead_id": "556997827369642521126300",
            "source": "apollo",
            "prepared_for": "Global Accounts",
            "prepared_by": "Tester",
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["lead_id"] == "556997827369642521126300"
    assert "Baumer s.r.l." in data["header"]["company_name"]
    assert "Verified International Account" in data["header"]["subtitle"]


def test_post_export_docx_turkish_filename_is_ascii_safe():
    """Verify Turkish diacritics in company_name transliterate cleanly to ASCII Content-Disposition filename."""
    gen_resp = client.post(
        "/api/v1/reports/generate",
        json={"company_name_or_id": "Titan Laboratories"},
    )
    assert gen_resp.status_code == 200
    report_data = gen_resp.json()
    report_data["header"]["company_name"] = "İstanbul Lojistik A.Ş."

    doc_resp = client.post("/api/v1/reports/export-docx", json=report_data)
    assert doc_resp.status_code == 200
    cd_header = doc_resp.headers.get("content-disposition", "")
    assert cd_header.isascii()
    assert "Istanbul" in cd_header


def test_post_generate_report_duckdb_down_falls_back_gracefully(monkeypatch):
    """Verify report generation returns a valid fallback brief instead of HTTP 500 when DuckDB/S3 fails."""
    def _boom():
        raise RuntimeError("DuckDB unavailable")

    monkeypatch.setattr("src.services.report_service._get_duckdb_cursor", _boom)

    resp = client.post(
        "/api/v1/reports/generate",
        json={"company_name_or_id": "Acme Logistics Pvt Ltd"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["header"]["company_name"] == "Acme Logistics Pvt Ltd"
    assert data["section_4_contacts"] == []


def test_post_generate_report_fallback_lookup_failure_returns_200(monkeypatch):
    """Verify emergency fallback succeeds even when both primary report generation and lookups fail."""
    def _primary_boom(*_args, **_kwargs):
        raise RuntimeError("Primary report generation failed")

    def _lookup_boom(*_args, **_kwargs):
        raise RuntimeError("Lookup store down")

    monkeypatch.setattr("src.api.report_routes.generate_client_report_data", _primary_boom)
    monkeypatch.setattr("src.services.report_service._find_apollo_contacts", _lookup_boom)
    monkeypatch.setattr("src.services.report_service._find_historical_approach_feedback", _lookup_boom)

    resp = client.post(
        "/api/v1/reports/generate",
        json={"company_name_or_id": "Resilient Exports"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["header"]["company_name"] == "Resilient Exports"
    assert data["section_4_contacts"] == []


def test_post_generate_report_dsql_failure_falls_back_cleanly(monkeypatch):
    """Verify report generation succeeds cleanly when Aurora DSQL queries raise."""
    monkeypatch.setattr("src.api.dsql_client.is_dsql_enabled", lambda: True)

    def _dsql_boom(*_args, **_kwargs):
        raise RuntimeError("DSQL unavailable")

    monkeypatch.setattr("src.api.dsql_client.execute_dsql_query", _dsql_boom)

    resp = client.post(
        "/api/v1/reports/generate",
        json={"company_name_or_id": "1", "lead_id": "1", "source": "hot_leads"},
    )
    assert resp.status_code == 200
    assert resp.json()["lead_id"] == "hot-1"


def test_post_generate_report_long_apollo_specialties_does_not_fail():
    """Verify Apollo leads with >1000-char specialties synthesize cleanly without Pydantic ValidationError."""
    resp = client.post(
        "/api/v1/reports/generate",
        json={
            "company_name_or_id": "Skylark Construction Equipments",
            "lead_id": "55ea5435f3e5bb59580026df",
            "source": "apollo",
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["lead_id"] == "55ea5435f3e5bb59580026df"
    assert len(data["section_2_trade_lane"]["commodity"]) <= 1000


def test_find_apollo_contacts_s3_stops_after_exact_org_hit(monkeypatch):
    """Verify remote S3 contact lookup skips redundant full-dataset scans once exact org_id resolves contacts."""
    from src.services.report_service import _find_apollo_contacts

    executed_sql: list[str] = []

    class FakeCursor:
        def execute(self, sql, params=None):
            executed_sql.append(sql)
            return self

        def fetchall(self):
            return [("Jane Doe", "VP Supply Chain", "jane@example.com", "https://linkedin.com/in/jane", "vp", True)]

        def close(self):
            pass

    monkeypatch.setattr("src.services.report_service._get_duckdb_cursor", lambda: FakeCursor())
    monkeypatch.setattr("src.services.report_service._get_apollo_leads_source", lambda: "s3://bucket/apollo.parquet")
    monkeypatch.setattr("src.services.report_service._get_apollo_contacts_source", lambda: "s3://bucket/contacts_profile.parquet")
    monkeypatch.setattr("src.services.report_service._get_apollo_unprofiled_source", lambda: "s3://bucket/contacts_unprofiled.parquet")

    contacts = _find_apollo_contacts("Example Corp", org_id="abc123def456", limit=10)
    assert len(contacts) == 1
    assert contacts[0].name == "Jane Doe"
    assert len(executed_sql) == 1
    assert "organization_id = ?" in executed_sql[0]


def test_post_export_docx_sanitizes_xml_control_chars():
    """Verify XML-incompatible control characters do not crash python-docx generation with 500."""
    gen_resp = client.post(
        "/api/v1/reports/generate",
        json={"company_name_or_id": "Titan Laboratories"},
    )
    assert gen_resp.status_code == 200
    report_data = gen_resp.json()
    report_data["header"]["subtitle"] = "Specialty\x0bChemicals\x00Export"
    report_data["section_1_background"]["what_they_do"] = "APIs\x01 and\x0c intermediates"

    doc_resp = client.post("/api/v1/reports/export-docx", json=report_data)
    assert doc_resp.status_code == 200
    assert doc_resp.content[:2] == b"PK"


def test_find_apollo_contacts_s3_wall_timeout_returns_empty_without_blocking(monkeypatch):
    """Verify slow remote S3 lookups abort within wall-clock timeout so report endpoint never hangs Lambda."""
    import time as time_mod

    import src.services.report_service as rs

    def _slow_sync(*_args, **_kwargs):
        time_mod.sleep(0.35)
        return []

    monkeypatch.setattr(rs, "_APOLLO_S3_WALL_TIMEOUT_SECONDS", 0.05)
    monkeypatch.setattr(rs, "_get_apollo_contacts_source", lambda: "s3://bucket/contacts_profile.parquet")
    monkeypatch.setattr(rs, "_find_apollo_contacts_sync", _slow_sync)

    t0 = time_mod.monotonic()
    contacts = rs._find_apollo_contacts("Reliance Industries", limit=10)
    elapsed = time_mod.monotonic() - t0
    assert contacts == []
    assert elapsed < 0.25


def test_docx_skips_non_numeric_placeholder_in_phone_column():
    """Verify DOCX contact table renders '—' instead of non-numeric placeholders or LinkedIn URLs in the Phone column."""
    import docx

    from src.api.report_models import (
        ClientReportData,
        ContactItem,
        ReportHeader,
    )
    from src.services.report_docx_generator import generate_docx_stream

    report = ClientReportData(
        header=ReportHeader(
            company_name="Placeholder Check Corp",
            subtitle="Test Prospect",
            date="09-12-2026",
        ),
        section_4_contacts=[
            ContactItem(
                name="Placeholder Row",
                designation="Supply Chain Manager",
                contact_info="[Enter email / phone]",
                notes="Placeholder",
            ),
            ContactItem(
                name="Apollo Verified Row",
                designation="VP Logistics",
                contact_info="Apollo Verified",
                notes="Apollo",
            ),
            ContactItem(
                name="LinkedIn URL Row",
                designation="Logistics Lead",
                contact_info="https://www.linkedin.com/in/jane-doe-12345",
                notes="LinkedIn",
            ),
            ContactItem(
                name="Real Phone Row",
                designation="Director",
                contact_info="+91 98200 54321",
                notes="Direct",
            ),
        ],
    )

    stream = generate_docx_stream(report)
    doc = docx.Document(stream)
    contact_tables = [t for t in doc.tables if any("Email ID" in c.text for r in t.rows for c in r.cells)]
    assert len(contact_tables) == 1
    c_tbl = contact_tables[0]

    rows_by_name = {row.cells[0].text.strip(): [cell.text.strip() for cell in row.cells] for row in c_tbl.rows[1:]}
    assert rows_by_name["Placeholder Row"][2] == "—"
    assert rows_by_name["Apollo Verified Row"][2] == "—"
    assert rows_by_name["LinkedIn URL Row"][2] == "—"
    assert rows_by_name["Real Phone Row"][2] == "+91 98200 54321"





