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








