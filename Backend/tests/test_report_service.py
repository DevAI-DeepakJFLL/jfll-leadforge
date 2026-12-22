import pytest

from src.api.report_models import ClientReportData
from src.services.report_service import (
    _cached_search_report_companies,
    clear_search_report_companies_cache,
    generate_client_report_data,
    search_report_companies,
)


def test_search_report_companies_matches():
    results = search_report_companies("Titan", limit=5)
    assert len(results) > 0
    names = [r["company_name"] for r in results]
    assert any("TITAN LABORATORIES" in n for n in names)

def test_generate_client_report_megafine():
    report = generate_client_report_data(
        company_query="Megafine",
        prepared_for="Mumbai Sales Branch",
        prepared_by="Tyra Theknath",
    )
    assert isinstance(report, ClientReportData)
    assert "MEGA FINE PHARMA" in report.header.company_name
    assert report.header.prepared_for == "Mumbai Sales Branch"
    assert report.header.prepared_by == "Tyra Theknath"
    
    # Section 1
    assert "Organic Chemicals & APIs" in report.section_1_background.what_they_do or "29420090" in report.section_1_background.what_they_do
    assert "MUMBAI" in report.section_1_background.hq_facilities
    assert "SETHNA BUILDING" in report.section_1_background.address or "MUMBAI" in report.section_1_background.address
    
    # Section 2
    assert report.section_2_trade_lane.total_shipments == 237
    assert report.section_2_trade_lane.total_value_usd > 7000000
    assert "DG" in report.section_2_trade_lane.special_handling
    
    # Section 3
    assert "IATA DG" in report.section_3_jfll_fit.cargo_strength or "multimodal" in report.section_3_jfll_fit.cargo_strength.lower()
    
    # Section 4
    assert len(report.section_4_contacts) >= 1
    customs_contact = report.section_4_contacts[0]
    assert "hitesh.gour@megafine.in" in customs_contact.contact_info

def test_generate_client_report_titan():
    report = generate_client_report_data("Titan Laboratories")
    assert isinstance(report, ClientReportData)
    assert "TITAN LABORATORIES" in report.header.company_name
    assert report.section_2_trade_lane.total_shipments == 130
    assert report.section_2_trade_lane.total_value_usd > 8000000
    
    # Verify entity matching correctness: must resolve genuine decision maker Jagdish Bareja
    contact_names = [c.name for c in report.section_4_contacts]
    contact_infos = [c.contact_info for c in report.section_4_contacts]
    
    assert "Jagdish Bareja" in contact_names
    # Must NEVER cross-contaminate with Titan Global or Titan Cranes
    assert "Stan Eisen" not in contact_names
    assert "Simon Gould" not in contact_names
    assert not any("titan-global.com" in info for info in contact_infos)
    assert not any("titancranes.com.au" in info for info in contact_infos)


def test_datamyne_unlisted_company_does_not_falsely_match_prefix():
    """Verify that an unlisted company with a common prefix ('Titan Aerospace') does not match 'Titan Laboratories'."""
    from src.services.report_service import _find_datamyne_lead
    
    lead = _find_datamyne_lead("Titan Aerospace")
    assert lead is None
    
    report = generate_client_report_data("Titan Aerospace")
    assert report.header.company_name == "Titan Aerospace"
    assert "Unpublished SME" in report.header.subtitle


def test_build_company_search_sql_multi_keyword_isolation():
    """Verify that multi-keyword queries require all keywords and do not fall back to loose first-word OR."""
    from src.api.helpers import build_company_search_sql
    
    _sql, params = build_company_search_sql("Titan Laboratories")
    # Must use word boundaries for titan and laboratories
    assert r"\btitan\b" in params
    assert r"\blaboratories\b" in params
    # Must NOT have a bare '%titan%' parameter
    assert "%titan%" not in params

@pytest.mark.parametrize("target_query,expected_part", [
    ("Gemini Exports", "GEMINI EXPORTS"),
    ("Hetero Labs", "HETERO LABS"),
    ("Inventia Healthcare", "INVENTIA HEALTHCARE"),
    ("Nivira Exports", "NIVIRA EXPORTS"),
    ("Simson Pharma", "SIMSON PHARMA"),
    ("Vea Impex", "VEA IMPEX"),
])
def test_generate_client_report_all_reference_leads(target_query, expected_part):
    report = generate_client_report_data(target_query)
    assert isinstance(report, ClientReportData)
    assert expected_part.upper() in report.header.company_name.upper()
    assert report.section_2_trade_lane.total_shipments > 0
    assert report.section_2_trade_lane.total_value_usd > 0
    assert len(report.section_4_contacts) >= 1

def test_generate_client_report_unlisted_fallback():
    report = generate_client_report_data("NonExistentUnknownCo999")
    assert isinstance(report, ClientReportData)
    assert report.header.company_name == "NonExistentUnknownCo999"
    assert report.section_2_trade_lane.total_shipments == 0
    assert len(report.section_4_contacts) == 0


def test_generate_client_report_default_attribution_and_clean_contacts():
    report = generate_client_report_data("NonExistentUnknownCo999")
    assert report.header.prepared_for == "Commercial Sales Division"
    assert report.header.prepared_by == "Jet Freight Sales Team"
    assert len(report.section_4_contacts) == 0

def test_generate_client_report_extracts_apollo_decision_makers():
    """Verify that Apollo 15.5M contact directory is queried for verified logistics decision makers."""
    report = generate_client_report_data("Amphenol")
    assert isinstance(report, ClientReportData)
    assert any("Apollo Verified" in c.notes for c in report.section_4_contacts)
    apollo_contact = next(c for c in report.section_4_contacts if "Apollo Verified" in c.notes)
    assert len(apollo_contact.name) > 2
    assert len(apollo_contact.designation) > 2


def test_generate_client_report_prepopulates_historical_approach_notes():
    """Fix #5: Verify that historical approach log notes pre-populate section_5_feedback."""
    from unittest.mock import patch
    
    mock_logs = {
        "version": 1,
        "entities": {
            "datamyne:dm-val-00001": {
                "logs": [
                    {
                        "timestamp": "2026-11-05T10:00:00Z",
                        "user_name": "Deepak Naidu",
                        "user_email": "deepak@jfll.com",
                        "action": "Held meeting",
                        "status": "In Progress",
                        "note": "Client requests dedicated reefer container for cold chain APIs to Frankfurt.",
                        "next_follow_up": "2026-11-12",
                    }
                ]
            }
        }
    }
    
    with patch("src.api.approach_routes.load_approach_data", return_value=mock_logs):
        report = generate_client_report_data("dm-val-00001")
        assert report.section_5_feedback.meeting_takeaways != ""
        assert "Client requests dedicated reefer container" in report.section_5_feedback.meeting_takeaways
        assert "Deepak Naidu" in report.section_5_feedback.meeting_takeaways
        assert report.section_5_feedback.next_action_followup == "2026-11-12"


def test_generate_client_report_pulls_all_decision_makers_and_directors():
    """Verify that report generation is not artificially capped at 3 contacts and pulls multiple decision makers & directors."""
    # Cipla has multiple MCA directors and multiple Apollo decision makers
    report = generate_client_report_data("Cipla")
    assert len(report.section_4_contacts) > 3, f"Expected more than 3 contacts, got {len(report.section_4_contacts)}"

    # Multiple directors should be present
    director_contacts = [c for c in report.section_4_contacts if "Director / Board Member" in c.designation]
    assert len(director_contacts) >= 2, f"Expected at least 2 directors, got {len(director_contacts)}"

    # Multiple Apollo verified decision makers should be present
    apollo_contacts = [c for c in report.section_4_contacts if "Apollo Verified" in c.notes]
    assert len(apollo_contacts) >= 2, f"Expected at least 2 Apollo contacts, got {len(apollo_contacts)}"


def test_search_report_companies_multi_source_baumer():
    """Verify that searching 'Baumer' returns both DataMyne and Apollo suggestions with source tags."""
    results = search_report_companies("Baumer", limit=10)
    assert len(results) >= 2
    sources = {r.get("source") for r in results}
    assert "datamyne" in sources
    assert "apollo" in sources

    # Ensure DataMyne record is present
    dm_names = [r["company_name"] for r in results if r.get("source") == "datamyne"]
    assert any("BAUMER" in n.upper() for n in dm_names)

    # Ensure Apollo record is present
    apollo_names = [r["company_name"] for r in results if r.get("source") == "apollo"]
    assert any("BAUMER" in n.upper() for n in apollo_names)


def test_generate_client_report_apollo_baumer_disambiguation():
    """Verify that passing Apollo organization_id resolves Baumer s.r.l. and not DataMyne India."""
    report = generate_client_report_data(
        company_query="Baumer s.r.l.",
        lead_id="556997827369642521126300",
        source="apollo",
        prepared_for="International Trade Desk",
        prepared_by="Deepak Naidu",
    )
    assert isinstance(report, ClientReportData)
    assert report.lead_id == "556997827369642521126300"
    assert "Baumer s.r.l." in report.header.company_name
    assert "Verified International Account" in report.header.subtitle
    assert "MULTIMODAL" in report.section_2_trade_lane.primary_mode
    # Total customs shipments must be 0 for enterprise profiles, preserving metrics integrity
    assert report.section_2_trade_lane.total_shipments == 0
    assert any("Apollo Verified" in c.notes for c in report.section_4_contacts)


def test_generate_client_report_datamyne_baumer_disambiguation():
    """Verify that passing DataMyne lead_id resolves Indian customs Baumer."""
    report = generate_client_report_data(
        company_query="BAUMER TECHNOLOGIES INDIA PRIVATE LIMITED",
        lead_id="dm-val-00715",
        source="datamyne",
    )
    assert isinstance(report, ClientReportData)
    assert report.lead_id == "dm-val-00715"
    assert "BAUMER TECHNOLOGIES INDIA" in report.header.company_name
    assert report.section_2_trade_lane.total_shipments == 293
    assert report.section_2_trade_lane.total_value_usd > 200000


def test_generate_client_report_brazil_customs():
    """Verify that Brazil DataMyne manifests generate Brazil-specific gateways and trade lanes."""
    report = generate_client_report_data(
        company_query="PETROBRAS",
        lead_id="dm-bra-00002",
        source="datamyne_brazil",
    )
    assert isinstance(report, ClientReportData)
    assert report.lead_id == "dm-bra-00002"
    assert "Brazil Customs Verified Account" in report.header.subtitle
    assert "Santos (SSZ) Sea" in report.section_1_background.hq_facilities
    assert "BRSSZ" in report.section_2_trade_lane.lading_port


def test_generate_client_report_manifest_multi_channel_phone_parsing():
    """Verify DataMyne raw phone strings are parsed into discrete formatted channels matching the drawer."""
    report = generate_client_report_data(
        company_query="TRENT LIMITED",
        lead_id="dm-val-00001",
        source="datamyne",
    )
    assert isinstance(report, ClientReportData)
    assert len(report.section_4_contacts) >= 2

    # Manifest phone '56657391 / 66657391' with Fort Mumbai city should parse with 022 STD prefix
    phones = [c.phone for c in report.section_4_contacts if c.phone]
    assert "022-56657391" in phones
    assert "022-66657391" in phones

    # Individual decision makers without personal mobile must not duplicate corporate switchboard across every row
    apollo_contacts = [c for c in report.section_4_contacts if "Apollo Verified" in c.notes]
    for ac in apollo_contacts:
        assert ac.phone != "022-56657391", f"Decision maker {ac.name} should not falsely inherit corporate manifest phone"
        assert ac.phone != "022-66657391", f"Decision maker {ac.name} should not falsely inherit corporate manifest phone"


def test_generate_client_report_hot_leads_sv_freight():
    """Verify bug fix: 'S V FREIGHT' from Hot Leads must NEVER switch to 'ST.JOHN FREIGHT SYSTEMS LIMITED'."""
    report = generate_client_report_data(
        company_query="S V FREIGHT",
        lead_id="hot-11",
        source="hot_leads",
    )
    assert isinstance(report, ClientReportData)
    assert report.header.company_name == "S V FREIGHT"
    assert report.header.company_name != "ST.JOHN FREIGHT SYSTEMS LIMITED"
    assert report.lead_id == "hot-11"
    assert "GST Turnover" in report.header.subtitle
    assert "Tax Audit Verified" in report.header.subtitle
    assert "27AAUFS0084N1ZF" in report.section_1_background.scale_credibility
    assert report.section_2_trade_lane.total_value_usd > 100000


def test_generate_client_report_hot_leads_name_only_resolution():
    """Verify bug fix: Name-only query 'S V FREIGHT' resolves to the hot lead and does not switch."""
    report = generate_client_report_data("S V FREIGHT")
    assert report.header.company_name == "S V FREIGHT"
    assert report.header.company_name != "ST.JOHN FREIGHT SYSTEMS LIMITED"
    assert report.lead_id == "hot-11"


def test_generate_client_report_hot_leads_om_trans():
    """Verify bug fix: 'OM TRANS LOGISTICS LIMITED' must not switch to 'ATRANS LOGISTICS'."""
    report = generate_client_report_data(
        company_query="OM TRANS LOGISTICS LIMITED",
        lead_id="hot-18",
        source="hot_leads",
    )
    assert report.header.company_name == "OM TRANS LOGISTICS LIMITED"
    assert report.header.company_name != "ATRANS LOGISTICS"
    assert report.lead_id == "hot-18"


def test_generate_client_report_hot_leads_vw_logistics():
    """Verify bug fix: 'VW LOGISTICS INDIA PRIVATE LIMITED' must not switch to 'PDP LIFE SCIENCE LOGISTICS'."""
    report = generate_client_report_data("VW LOGISTICS INDIA PRIVATE LIMITED")
    assert report.header.company_name == "VW LOGISTICS INDIA PRIVATE LIMITED"
    assert "PDP" not in report.header.company_name
    assert report.lead_id == "hot-41"


def test_generate_client_report_hot_leads_wt_ebooks():
    """Verify bug fix: 'WT E-BOOKS PRIVATE LIMITED' must not switch to 'PAOLINE BOOKS'."""
    report = generate_client_report_data("WT E-BOOKS PRIVATE LIMITED")
    assert report.header.company_name == "WT E-BOOKS PRIVATE LIMITED"
    assert "PAOLINE" not in report.header.company_name
    assert report.lead_id == "hot-42"


def test_generate_client_report_hot_leads_custom_contact_override(tmp_path):
    """Verify custom contact coordinator overrides from SQLite/DSQL are synthesized into report."""
    from unittest.mock import patch

    mock_contact = {
        "sr_no": 11,
        "contact_person": "Rajesh Sharma",
        "phone": "+91 98200 12345",
        "email": "rajesh@svfreight.com",
        "updated_at": "2026-11-30T10:00:00Z",
        "updated_by": "Deepak",
    }
    with patch("src.services.report_service.get_hot_lead_contact", return_value=mock_contact):
        report = generate_client_report_data("S V FREIGHT", lead_id="hot-11", source="hot_leads")
        assert report.header.company_name == "S V FREIGHT"
        assert len(report.section_4_contacts) >= 1
        primary = report.section_4_contacts[0]
        assert primary.name == "Rajesh Sharma"
        assert primary.phone == "+91 98200 12345"
        assert primary.email == "rajesh@svfreight.com"
        assert "Updated by Deepak" in primary.notes


def test_search_report_companies_hot_leads_autocomplete():
    """Verify Hot Leads suggestions appear with source='hot_leads' and rank prominently."""
    results = search_report_companies("s v freight", limit=5)
    assert len(results) >= 1
    top = results[0]
    assert top["company_name"] == "S V FREIGHT"
    assert top["source"] == "hot_leads"
    assert top["id"] == "11"


def test_generate_client_report_does_not_stamp_identical_phone_on_all_rows():
    """Verify bug fix: individual decision makers do not inherit corporate switchboard phone on every row."""
    report = generate_client_report_data(company_query="Rico Auto Industries")
    assert len(report.section_4_contacts) >= 2

    # Collect non-empty phones
    phones = [c.phone for c in report.section_4_contacts if c.phone]
    if phones:
        unique_phones = set(phones)
        assert len(phones) != len(report.section_4_contacts) or len(unique_phones) > 1


def test_clear_search_report_companies_cache():
    """Verify cache clear empties LRU cache entries for company searches."""
    clear_search_report_companies_cache()
    info_before = _cached_search_report_companies.cache_info()
    assert info_before.currsize == 0

    results = search_report_companies("Titan", limit=5)
    assert len(results) > 0
    info_after = _cached_search_report_companies.cache_info()
    assert info_after.currsize > 0

    clear_search_report_companies_cache()
    info_cleared = _cached_search_report_companies.cache_info()
    assert info_cleared.currsize == 0


def test_upsert_hot_lead_contact_invalidates_search_cache(tmp_path):
    """Verify upserting a hot lead contact automatically invalidates report search cache."""
    from src.api.hot_leads_db import upsert_hot_lead_contact

    # Prime the search cache
    search_report_companies("Titan", limit=5)
    assert _cached_search_report_companies.cache_info().currsize > 0

    test_db = tmp_path / "test_hot_leads.db"
    upsert_hot_lead_contact(
        sr_no=999,
        customer_name="Test Cache Corp",
        notes="Testing invalidation",
        db_path=test_db,
    )

    # After upsert, cache should be cleared
    assert _cached_search_report_companies.cache_info().currsize == 0


def test_turkey_config_and_country_code_normalization():
    """Verify Turkey dataset filename config and ISO/Turkish country code normalization."""
    from src.api.config import settings
    from src.api.helpers import COUNTRY_CODE_TO_NAME, normalize_country_names

    assert settings.get_dataset_filename("datamyne_turkey") == "datamyne_turkey_leads_zstd.parquet"
    assert settings.DATASET_FILES["datamyne_turkey"] == "datamyne_turkey_leads_zstd.parquet"
    assert COUNTRY_CODE_TO_NAME["tr"] == "turkey"
    assert COUNTRY_CODE_TO_NAME["tur"] == "turkey"
    assert COUNTRY_CODE_TO_NAME["türkiye"] == "turkey"
    assert COUNTRY_CODE_TO_NAME["turkiye"] == "turkey"
    assert normalize_country_names(["TR", "TUR", "Türkiye"]) == ["turkey"]


def test_turkey_synthesis_branches_and_zero_value_handling():
    """Verify Turkey synthesis produces India-Turkey corridor framing without Mumbai/IEC defaults."""
    from src.services.report_service import (
        _synthesize_company_background,
        _synthesize_jfll_fit,
        _synthesize_subtitle,
        _synthesize_trade_lane,
    )

    turkey_lead = {
        "id": "dm-tur-00001",
        "company_name": "ANADOLU FRESH PRODUCE A.S.",
        "tax_id": "TR-34098122",
        "transport_mode": "Air",
        "category": "Agricultural & Perishables",
        "subcategory": "Fresh Produce & Cold-Chain",
        "city": "Antalya",
        "address": "Organize Sanayi Bolgesi, Antalya",
        "pin_code": "07190",
        "email": "exports@anadolufresh.tr",
        "phone": "+90 242 555 0199",
        "total_shipments": 42,
        "total_value_usd": 0.0,
        "total_weight_kg": 18500.0,
        "linked_partners": "FRESH BAZAAR INDIA PVT LTD",
        "website": "https://anadolufresh.tr",
        "trade_lanes": "Antalya → Mumbai / Delhi",
        "top_hs_codes": "080810",
        "directors": "",
        "country": "Turkey",
        "source": "datamyne_turkey",
    }

    subtitle = _synthesize_subtitle(turkey_lead)
    assert "India–Turkey Corridor Verified Account" in subtitle

    bg = _synthesize_company_background(turkey_lead)
    assert "Istanbul (IST / Ambarlı)" in bg.hq_facilities
    assert "Antalya (AYT)" in bg.hq_facilities
    assert "Izmir (ADB)" in bg.hq_facilities
    assert "India ↔ Turkey" in bg.export_markets
    assert "IEC:" not in bg.scale_credibility
    assert "$0.00 USD (0 shipments)" not in bg.scale_credibility
    assert "18,500.0 kg" in bg.scale_credibility
    assert "42 shipments" in bg.scale_credibility
    assert "FRESH BAZAAR INDIA PVT LTD" in bg.scale_credibility

    lane = _synthesize_trade_lane(turkey_lead)
    assert lane.origin_destination == "Turkey (Antalya) ↔ India"
    assert "TRIST (Istanbul Air/Ambarlı Sea) / TRAYT (Antalya) / INBOM4 (Mumbai)" == lane.lading_port
    assert "Cold-Chain" in lane.special_handling or "Reefer" in lane.special_handling
    assert "INNSA1" not in lane.lading_port

    fit = _synthesize_jfll_fit(turkey_lead)
    assert "BOM/DEL ↔ IST/AYT/ADB" in fit.cargo_strength
    assert "Mersin/Ambarlı ↔ JNPT" in fit.cargo_strength
    assert "Mumbai-local" not in fit.pitch_angle


def test_find_lead_datamyne_turkey_strict_isolation_and_search_resilience(tmp_path, monkeypatch):
    """Verify _find_lead strict isolation for datamyne_turkey using a temporary Parquet file."""
    import duckdb

    from src.services.report_service import _find_lead

    turkey_parquet = tmp_path / "datamyne_turkey_leads_zstd.parquet"
    con = duckdb.connect(":memory:")
    con.execute(
        f"""
        COPY (
            SELECT
                'dm-tur-00001' AS id,
                'BOSPHORUS PHARMA DIS TICARET A.S.' AS company_name,
                'Turkey' AS country,
                'Exporter' AS role,
                'Air' AS transport_mode,
                'Pharmaceuticals' AS category,
                'APIs & Formulations' AS subcategory,
                'Commercial' AS contact_type,
                '+90 212 555 0101' AS phone,
                'trade@bosphoruspharma.com.tr' AS email,
                'TR-IST-88912' AS tax_id,
                'Istanbul' AS city,
                'Maslak Mah, Istanbul' AS address,
                '34485' AS pin_code,
                '' AS directors,
                'Istanbul → Mumbai / Delhi' AS trade_lanes,
                '300490' AS top_hs_codes,
                CAST(19 AS BIGINT) AS total_shipments,
                CAST(0.0 AS DOUBLE) AS total_value_usd,
                'https://bosphoruspharma.com.tr' AS website,
                CAST(6400.5 AS DOUBLE) AS total_weight_kg,
                'MEGA FINE PHARMA PVT LTD' AS linked_partners
        ) TO '{turkey_parquet}' (FORMAT PARQUET, COMPRESSION ZSTD)
        """
    )
    con.close()

    monkeypatch.setattr(
        "src.services.report_service._get_datamyne_turkey_source",
        lambda: str(turkey_parquet),
    )

    # 1. Exact ID lookup with source="datamyne_turkey"
    by_id = _find_lead(query="Bosphorus", lead_id="dm-tur-00001", source="datamyne_turkey")
    assert by_id is not None
    assert by_id["id"] == "dm-tur-00001"
    assert by_id["source"] == "datamyne_turkey"
    assert by_id["country"] == "Turkey"
    assert by_id["website"] == "https://bosphoruspharma.com.tr"
    assert by_id["total_weight_kg"] == pytest.approx(6400.5)
    assert by_id["linked_partners"] == "MEGA FINE PHARMA PVT LTD"

    # 2. Name-only lookup with source="datamyne_turkey"
    by_name = _find_lead(query="Bosphorus Pharma Dis Ticaret", source="datamyne_turkey")
    assert by_name is not None
    assert by_name["id"] == "dm-tur-00001"
    assert by_name["source"] == "datamyne_turkey"

    # 3. Strict isolation: Indian/Brazilian IDs or names must NOT leak into datamyne_turkey
    assert _find_lead(query="TRENT LIMITED", lead_id="dm-val-00001", source="datamyne_turkey") is None
    assert _find_lead(query="Titan Laboratories", source="datamyne_turkey") is None
    assert _find_lead(query="PETROBRAS", lead_id="dm-bra-00002", source="datamyne_turkey") is None

    # 4. End-to-end report generation with source="datamyne_turkey"
    report = generate_client_report_data(
        company_query="BOSPHORUS PHARMA DIS TICARET A.S.",
        lead_id="dm-tur-00001",
        source="datamyne_turkey",
    )
    assert report.lead_id == "dm-tur-00001"
    assert "India–Turkey Corridor Verified Account" in report.header.subtitle
    assert "Istanbul (IST / Ambarlı)" in report.section_1_background.hq_facilities
    assert "TRIST (Istanbul Air/Ambarlı Sea)" in report.section_2_trade_lane.lading_port
    assert "IATA DG" in report.section_2_trade_lane.special_handling

    # 5. Autocomplete search works both when Turkey parquet is present and when missing
    clear_search_report_companies_cache()
    try:
        tur_results = search_report_companies("Bosphorus Pharma", limit=5)
        assert any(r["source"] == "datamyne_turkey" and r["country"] == "Turkey" for r in tur_results)

        monkeypatch.setattr(
            "src.services.report_service._get_datamyne_turkey_source",
            lambda: str(tmp_path / "missing_turkey.parquet"),
        )
        clear_search_report_companies_cache()
        india_results = search_report_companies("Titan", limit=5)
        assert any("TITAN LABORATORIES" in r["company_name"] for r in india_results)
    finally:
        clear_search_report_companies_cache()


def test_search_report_companies_turkey_no_duplicates():
    """Verify real dm-tur-* companies appear once via datamyne_turkey without duplicating datamyne."""
    clear_search_report_companies_cache()
    try:
        results = search_report_companies("NESTLE TURKIYE", limit=10)
        nestle_hits = [r for r in results if "NESTLE TURKIYE" in r["company_name"].upper()]
        assert len(nestle_hits) == 1
        assert nestle_hits[0]["source"] == "datamyne_turkey"
        assert nestle_hits[0]["country"] == "Turkey"
    finally:
        clear_search_report_companies_cache()


def test_search_report_companies_adgums_no_duplicates():
    """Verify overlapping Indian exporters (e.g. ADGUMS PVT LTD) appear only once across datamyne and datamyne_turkey."""
    clear_search_report_companies_cache()
    try:
        results = search_report_companies("ADGUMS", limit=10)
        adgums_hits = [r for r in results if "ADGUMS" in r["company_name"].upper()]
        assert len(adgums_hits) == 1
        assert adgums_hits[0]["company_name"] == "ADGUMS PVT LTD"
    finally:
        clear_search_report_companies_cache()


def test_indian_exporter_via_datamyne_turkey_gets_indian_framing(tmp_path, monkeypatch):
    """Verify an Indian exporter fetched from datamyne_turkey receives India BOM/JNPT & IEC framing, not Turkey framing."""
    import duckdb

    from src.services.report_service import (
        _parse_and_format_phones,
        _synthesize_company_background,
        _synthesize_contacts,
        _synthesize_jfll_fit,
        _synthesize_subtitle,
        _synthesize_trade_lane,
    )

    indian_via_turkey = {
        "id": "dm-tur-exp-00001",
        "company_name": "ADGUMS PVT LTD",
        "tax_id": "0804001234",
        "transport_mode": "Sea",
        "category": "Chemicals",
        "subcategory": "Guar Gum & Hydrocolloids",
        "city": "Ahmedabad",
        "address": "Sari Tal Sanand, Ahmedabad, Gujarat",
        "pin_code": "382220",
        "email": "exports@adgums.example",
        "phone": "26581234 / 9820012345",
        "total_shipments": 14,
        "total_value_usd": 420000.0,
        "total_weight_kg": 640.0,
        "linked_partners": "DENGE KIMYA VE TEKSTIL SAN TIC",
        "trade_lanes": "India-Turkey",
        "top_hs_codes": "130232",
        "directors": "",
        "country": "India",
        "source": "datamyne_turkey",
    }

    subtitle = _synthesize_subtitle(indian_via_turkey)
    assert "India–Turkey Corridor Verified Account" not in subtitle
    assert subtitle == "API & advanced-intermediate manufacturer–exporter"

    bg = _synthesize_company_background(indian_via_turkey)
    assert "Ahmedabad, Turkey" not in bg.hq_facilities
    assert "Mumbai (BOM) air; Nhava Sheva (JNPT) sea" in bg.hq_facilities
    assert "IEC: 0804001234" in bg.scale_credibility

    lane = _synthesize_trade_lane(indian_via_turkey)
    assert "INBOM4 (Mumbai Air) / INNSA1 (Nhava Sheva Sea)" == lane.lading_port
    assert "TRIST" not in lane.lading_port

    fit = _synthesize_jfll_fit(indian_via_turkey)
    assert "Mumbai-local" in fit.pitch_angle

    contacts = _synthesize_contacts(indian_via_turkey)
    assert any("IEC: 0804001234" in c.notes for c in contacts)
    assert not any("Tax / Trade ID" in c.notes for c in contacts)
    phones = [c.phone for c in contacts if c.phone]
    assert "079-26581234" in phones
    assert "+91 98200 12345" in phones

    # Verify Turkish phones do not get India +91 or Mumbai 022- prefixes
    tur_phones = _parse_and_format_phones("0 212 329 6000 | +90 212 613 68 93", city="Istanbul", country="Turkey")
    assert len(tur_phones) == 2
    assert all(label == "Turkey Line" for _, label, _ in tur_phones)
    assert not any(disp.startswith(("022-", "+91")) for disp, _, _ in tur_phones)

    # End-to-end check via temp Turkey parquet containing an Indian exporter
    turkey_parquet = tmp_path / "datamyne_turkey_leads_zstd.parquet"
    con = duckdb.connect(":memory:")
    con.execute(
        f"""
        COPY (
            SELECT
                'dm-tur-exp-00001' AS id,
                'ADGUMS PVT LTD' AS company_name,
                'India' AS country,
                'Exporter' AS role,
                'Sea' AS transport_mode,
                'Chemicals' AS category,
                'Guar Gum & Hydrocolloids' AS subcategory,
                'Both Phone & Email' AS contact_type,
                '26581234' AS phone,
                'exports@adgums.example' AS email,
                '0804001234' AS tax_id,
                'Ahmedabad' AS city,
                'Sari Tal Sanand, Ahmedabad' AS address,
                '382220' AS pin_code,
                '' AS directors,
                'India-Turkey' AS trade_lanes,
                '130232' AS top_hs_codes,
                CAST(14 AS BIGINT) AS total_shipments,
                CAST(420000.0 AS DOUBLE) AS total_value_usd,
                'https://adgums.example' AS website,
                CAST(640.0 AS DOUBLE) AS total_weight_kg,
                'DENGE KIMYA VE TEKSTIL SAN TIC' AS linked_partners
        ) TO '{turkey_parquet}' (FORMAT PARQUET, COMPRESSION ZSTD)
        """
    )
    con.close()

    monkeypatch.setattr("src.services.report_service._get_datamyne_turkey_source", lambda: str(turkey_parquet))
    report = generate_client_report_data(
        company_query="ADGUMS PVT LTD",
        lead_id="dm-tur-exp-00001",
        source="datamyne_turkey",
    )
    assert "Turkey" not in report.section_1_background.hq_facilities
    assert "Mumbai (BOM) air; Nhava Sheva (JNPT) sea" in report.section_1_background.hq_facilities
    assert "INBOM4 (Mumbai Air) / INNSA1 (Nhava Sheva Sea)" == report.section_2_trade_lane.lading_port
    assert any("IEC: 0804001234" in c.notes for c in report.section_4_contacts)


def test_find_lead_datamyne_by_id_preserves_enriched_columns():
    """Verify DataMyne ID lookup uses _datamyne_select_clause and preserves website, total_weight_kg, linked_partners."""
    from src.services.report_service import _find_lead

    adgums = _find_lead(query="ADGUMS PVT LTD", lead_id="dm-val-10710", source="datamyne")
    assert adgums is not None
    assert adgums["total_weight_kg"] == pytest.approx(640.0)
    assert "DENGE KIMYA" in adgums["linked_partners"]

    meron = _find_lead(query="MARINE HYDROCOLLOIDS", lead_id="dm-val-01111", source="datamyne")
    assert meron is not None
    assert meron["website"] == "https://www.meron.com"


def test_report_sales_feedback_ignores_unrelated_substring_company_and_clips_long_notes():
    """Verify historical approach feedback matches exact entity_id / normalized company name and clips oversized notes."""
    from unittest.mock import patch

    from src.services.report_service import _find_historical_approach_feedback

    # 1. Substring trap: querying 'Titan' must NOT match 'Titanium Alloys Ltd' or 'Titan Shipping Pvt Ltd'
    unrelated_logs = {
        "version": 1,
        "entities": {
            "datamyne:Titanium Alloys Ltd": {
                "logs": [
                    {
                        "user_name": "Rep A",
                        "action": "Call",
                        "note": "Confidential note for Titanium Alloys only",
                        "next_follow_up": "2026-12-15",
                    }
                ]
            },
            "apollo:Titan Shipping Pvt Ltd": {
                "logs": [
                    {
                        "user_name": "Rep B",
                        "action": "Email",
                        "note": "Confidential note for Titan Shipping only",
                        "next_follow_up": "2026-12-20",
                    }
                ]
            },
        },
    }
    with patch("src.api.approach_routes.load_approach_data", return_value=unrelated_logs):
        feedback_none = _find_historical_approach_feedback(lead_id="dm-val-99999", company_name="Titan")
        assert feedback_none.meeting_takeaways == ""
        assert feedback_none.next_action_followup == ""

    # 2. Exact normalized company name after ':' matches and oversized notes/follow-up are clipped safely
    long_logs = {
        "version": 1,
        "entities": {
            "apollo:  Acme   Exports  ": {
                "logs": [
                    {
                        "user_name": "Deepak Naidu",
                        "action": "Meeting",
                        "note": "A" * 4500,
                        "next_follow_up": "B" * 600,
                    }
                ]
            }
        },
    }
    with patch("src.api.approach_routes.load_approach_data", return_value=long_logs):
        feedback_clipped = _find_historical_approach_feedback(lead_id="unrelated-id", company_name="ACME EXPORTS")
        assert len(feedback_clipped.meeting_takeaways) == 4000
        assert feedback_clipped.meeting_takeaways.startswith("AAAA")
        assert len(feedback_clipped.next_action_followup) == 500
        assert feedback_clipped.next_action_followup == "B" * 500


def test_unprofiled_apollo_skips_generic_only_keywords_like_sv_freight(monkeypatch):
    """Verify unprofiled Apollo scan skips generic-only names (S V FREIGHT) and requires logistics/DM role filter."""
    import src.services.report_service as rs

    executed: list[tuple[str, list]] = []

    class FakeCursor:
        def execute(self, sql, params=None):
            executed.append((sql, list(params or [])))
            return self

        def fetchall(self):
            return []

        def close(self):
            pass

    monkeypatch.setattr(rs, "_get_duckdb_cursor", lambda: FakeCursor())
    monkeypatch.setattr(rs, "_get_apollo_leads_source", lambda: "/tmp/apollo.parquet")
    monkeypatch.setattr(rs, "_get_apollo_contacts_source", lambda: "/tmp/contacts.parquet")
    monkeypatch.setattr(rs, "_get_apollo_unprofiled_source", lambda: "/tmp/unprofiled.parquet")
    monkeypatch.setattr(rs, "resolve_company_ids_cached", lambda *_args, **_kwargs: [])

    # 1. 'S V FREIGHT' -> only generic 'freight' remains after dropping 1-char tokens -> must skip unprofiled scan
    executed.clear()
    contacts_sv = rs._find_apollo_contacts("S V FREIGHT", limit=10)
    assert contacts_sv == []
    assert not any("employer_name" in sql for sql, _ in executed)

    # 2. 'Reliance Freight' -> generic 'freight' filtered out, only '%reliance%' scanned with role filter
    executed.clear()
    contacts_rel = rs._find_apollo_contacts("Reliance Freight", limit=10)
    assert contacts_rel == []
    unprof_queries = [(sql, params) for sql, params in executed if "employer_name" in sql]
    assert len(unprof_queries) == 1
    unprof_sql, unprof_params = unprof_queries[0]
    assert unprof_params == ["%reliance%", 10]
    assert "(is_logistics_role = TRUE OR is_decision_maker = TRUE)" in unprof_sql


def test_apollo_nan_and_negative_revenue_sanitized_to_zero():
    """Verify NaN, Inf, and negative revenue values in Apollo leads never crash TradeLaneCommodity or _safe_nonneg_float."""
    import math

    from src.services.report_service import (
        _apollo_row_to_lead_dict,
        _safe_nonneg_float,
        _synthesize_trade_lane,
    )

    assert _safe_nonneg_float(float("nan")) == 0.0
    assert _safe_nonneg_float(float("inf")) == 0.0
    assert _safe_nonneg_float(float("-inf")) == 0.0
    assert _safe_nonneg_float(-250.5) == 0.0

    for bad_val in (float("nan"), float("inf"), -1000.0):
        lead = _apollo_row_to_lead_dict(
            (
                "556997827369642521126399",
                "NaN Revenue Corp",
                "nanrev.com",
                "https://nanrev.com",
                "",
                50,
                bad_val,
                2010,
                "Logistics",
                "Freight",
                "Mumbai",
                "MH",
                "India",
                "400001",
            )
        )
        lane = _synthesize_trade_lane(lead)
        assert lane.total_value_usd == 0.0
        assert math.isfinite(lane.total_value_usd)


def test_turkey_importer_report_preserves_pin_role_directors_and_full_partners(tmp_path, monkeypatch):
    """Verify Turkish Importer reports keep pin_code, role, full linked_partners, director role, and avoid duplicate Turkey."""
    import duckdb
    from src.services.report_service import generate_client_report_data

    long_partners = (
        "ANAMAS TARIM URETIM PAZ, ANTALYA TARIM, ARGETO SEBZE TOHUMLARI ISLAH URETIM, "
        "HASEL TARIM URUNLERI SAN VE TIC, ISTANBUL TARIM SAN VE TIC, TURKOSEM TOHUM TARIM SAN TIC"
    )
    assert len(long_partners) > 120

    turkey_parquet = tmp_path / "datamyne_turkey_leads_zstd.parquet"
    con = duckdb.connect(":memory:")
    con.execute(
        f"""
        COPY (
            SELECT
                'dm-tur-00019' AS id,
                'ODAK TARIM TICARET' AS company_name,
                'Turkey' AS country,
                'Importer' AS role,
                'Air' AS transport_mode,
                'Perishables' AS category,
                'Agricultural Seeds & Botanicals' AS subcategory,
                'Both Phone & Email' AS contact_type,
                '+90 242 321 44 55' AS phone,
                'info@odaktarim.com' AS email,
                '' AS tax_id,
                'Antalya, Turkey' AS city,
                'Tahilpazari Mah. Adnan Menderes Blv. No: 12' AS address,
                '07040' AS pin_code,
                'Samet DEMİR (Import-Export Manager)' AS directors,
                'India-Turkey' AS trade_lanes,
                '' AS top_hs_codes,
                CAST(0 AS BIGINT) AS total_shipments,
                CAST(0.0 AS DOUBLE) AS total_value_usd,
                'https://odaktarim.example' AS website,
                CAST(1250.5 AS DOUBLE) AS total_weight_kg,
                '{long_partners}' AS linked_partners
        ) TO '{turkey_parquet}' (FORMAT PARQUET, COMPRESSION ZSTD)
        """
    )
    con.close()

    monkeypatch.setattr("src.services.report_service._get_datamyne_turkey_source", lambda: str(turkey_parquet))
    report = generate_client_report_data(
        company_query="ODAK TARIM TICARET",
        lead_id="dm-tur-00019",
        source="datamyne_turkey",
    )

    bg = report.section_1_background
    assert bg is not None
    assert "Turkish importer" in bg.what_they_do
    assert "07040" in bg.address
    assert "Turkey, Turkey" not in bg.hq_facilities
    assert "TURKOSEM TOHUM TARIM SAN TIC" in bg.scale_credibility
    assert "1,250.5 kg" in bg.scale_credibility

    lane = report.section_2_trade_lane
    assert lane is not None
    assert lane.origin_destination == "Turkey (Antalya) ↔ India"

    contacts = report.section_4_contacts or []
    assert not any("Tax / Trade ID:  (" in c.notes for c in contacts)
    director_contacts = [c for c in contacts if "Samet" in c.name]
    assert len(director_contacts) == 1
    assert director_contacts[0].designation == "Import-Export Manager"
    assert "Ministry of Corporate Affairs" not in director_contacts[0].notes


def test_turkey_indian_exporter_preserves_weight_and_partners_when_shipments_zero(tmp_path, monkeypatch):
    """Verify Indian Exporters in datamyne_turkey keep weight_kg and linked_partners when shipments/value are zero."""
    import duckdb
    from src.services.report_service import generate_client_report_data

    turkey_parquet = tmp_path / "datamyne_turkey_leads_zstd.parquet"
    con = duckdb.connect(":memory:")
    con.execute(
        f"""
        COPY (
            SELECT
                'dm-tur-exp-00001' AS id,
                'TAIYO KAGAKU INDIA PRIVATE LIMITED' AS company_name,
                'India' AS country,
                'Exporter' AS role,
                'Air' AS transport_mode,
                'Perishables' AS category,
                'Botanical Extracts & Resins' AS subcategory,
                'Both Phone & Email' AS contact_type,
                '0240-2415805' AS phone,
                'exports@taiyo.example' AS email,
                '' AS tax_id,
                'AURANGABAD' AS city,
                '401-A NAVBHARAT ESTATE, AURANGABAD' AS address,
                '431136' AS pin_code,
                '' AS directors,
                'India-Turkey' AS trade_lanes,
                '' AS top_hs_codes,
                CAST(0 AS BIGINT) AS total_shipments,
                CAST(0.0 AS DOUBLE) AS total_value_usd,
                'https://taiyo.example' AS website,
                CAST(39705.0 AS DOUBLE) AS total_weight_kg,
                'NESTLE TURKIYE GIDA SANAYI' AS linked_partners
        ) TO '{turkey_parquet}' (FORMAT PARQUET, COMPRESSION ZSTD)
        """
    )
    con.close()

    monkeypatch.setattr("src.services.report_service._get_datamyne_turkey_source", lambda: str(turkey_parquet))
    report = generate_client_report_data(
        company_query="TAIYO KAGAKU INDIA PRIVATE LIMITED",
        lead_id="dm-tur-exp-00001",
        source="datamyne_turkey",
    )

    bg = report.section_1_background
    assert bg is not None
    assert "Mumbai (BOM) air; Nhava Sheva (JNPT) sea" in bg.hq_facilities
    assert "https://taiyo.example" in bg.hq_facilities
    assert "39,705.0 kg" in bg.scale_credibility
    assert "NESTLE TURKIYE GIDA SANAYI" in bg.scale_credibility
    assert "IEC: )" not in bg.scale_credibility

    lane = report.section_2_trade_lane
    assert lane is not None
    assert "39,705.0 kg" in lane.primary_mode

    fit = report.section_3_jfll_fit
    assert fit is not None
    assert "39,705.0 kg" in fit.cargo_strength

    contacts = report.section_4_contacts or []
    assert not any("IEC:  (" in c.notes for c in contacts)


def test_brazil_anovis_report_deduplicates_autocomplete_and_preserves_fields():
    """Verify ANOVIS/Annovis matches Brazil records cleanly without duplicates, empty Tax ID, or bogus directors."""
    from src.services.report_service import (
        clear_search_report_companies_cache,
        generate_client_report_data,
        search_report_companies,
    )

    clear_search_report_companies_cache()
    exact_hits = search_report_companies("ANOVIS", limit=10)
    bra_ids = [h["id"] for h in exact_hits if h["id"].startswith("dm-bra-")]
    assert len(bra_ids) == len(set(bra_ids))
    assert all(h["source"] == "datamyne_brazil" for h in exact_hits if h["id"].startswith("dm-bra-"))

    typo_hits = search_report_companies("Annovis", limit=10)
    assert any(h["id"] == "dm-bra-00465" and h["source"] == "datamyne_brazil" for h in typo_hits)

    report = generate_client_report_data(company_query="Annovis")
    assert report.lead_id == "dm-bra-00465"
    assert report.header.company_name == "ANOVIS INDUSTRIAL FARMACEUTICA"
    assert report.section_1_background is not None
    assert "Brazilian importer" in report.section_1_background.what_they_do
    assert "(Tax ID: )" not in report.section_1_background.scale_credibility
    assert report.section_2_trade_lane is not None
    assert "latest 2025-05-13" in report.section_2_trade_lane.primary_mode

    contacts = report.section_4_contacts or []
    assert any(c.phone == "+55 11 4788-9900" and c.email == "ca-fiscal@uniaoquimica.com.br" for c in contacts)
    assert not any("Corporate (Corporate)" in c.name for c in contacts)

    r2 = generate_client_report_data(company_query="ANOVIS INDUSTRIAL", lead_id="dm-bra-02207", source="datamyne_brazil")
    assert r2.section_1_background is not None
    assert "Web: N/A" not in r2.section_1_background.hq_facilities


def test_althaia_dm_bra_00292_falls_back_to_unified_datamyne_when_brazil_parquet_missing(tmp_path, monkeypatch):
    """If standalone datamyne_brazil parquet is missing on S3, dm-bra-00292 still pulls contacts from unified datamyne."""
    from src.services.report_service import generate_client_report_data

    missing_brazil = tmp_path / "missing_datamyne_brazil.parquet"
    monkeypatch.setattr("src.services.report_service._get_datamyne_brazil_source", lambda: str(missing_brazil))

    report = generate_client_report_data(
        company_query="ALTHAIA INDUSTRIA FARMACEUTICA",
        lead_id="dm-bra-00292",
        source="datamyne_brazil",
    )
    assert report.lead_id == "dm-bra-00292"
    contacts = report.section_4_contacts or []
    assert any(c.phone == "+55 (11) 3732-2660" and "ola@althaia.com.br" in c.email for c in contacts)
    assert any(c.phone == "+55 (11) 4417-7500" for c in contacts)
    assert any(c.email == "maira@althaia.com.br" for c in contacts)










