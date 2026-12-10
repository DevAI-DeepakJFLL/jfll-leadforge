import json
import sys
from pathlib import Path

import pandas as pd
import pytest

backend_dir = str(Path(__file__).resolve().parent.parent)
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from scripts.unify_datamyne_parquet import merge_turkey_into_base
from src.etl.turkey_datamyne_etl import (
    STANDARD_COLUMNS,
    classify_company_vertical,
    clean_phone,
    clean_unicode,
    extract_and_transform_turkey_data,
    extract_emails_and_websites,
    extract_turkish_city,
    is_noise_name,
    load_active_customers,
    norm_email,
    norm_name,
    normalize_website,
)


def test_norm_name_and_unicode():
    assert clean_unicode("  Hello\xa0 World  ") == "Hello World"
    assert norm_name("M/S Green Globe Seeds") == "GREENGLOBESEEDS"
    assert norm_name("ADGUMS PVT LTD") == "ADGUMSPRIVATELIMITED"
    assert norm_name("İSTANBUL TARIM SAN VE TİC") == "ISTANBULTARIMSANVETIC"
    assert norm_name("") == ""
    assert norm_name(None) == ""


def test_clean_phone():
    assert clean_phone("+90 (242) 714 32 66\n +90 532 369 57 27") == "+90 (242) 714 32 66 / +90 532 369 57 27"
    assert clean_phone(46999948312.0) == "46999948312"
    assert clean_phone("None") == ""
    assert clean_phone(None) == ""


def test_dirty_email_and_website_cleanup():
    # Invalid quotes-only email dropped
    assert norm_email('RPABI""INDIAGLYCOLS.NET') == []

    # Trailing dots and spaces around '@'
    assert norm_email("RADHA@ICENET.NET.") == ["radha@icenet.net"]
    assert norm_email("M. KERKAR@ OMNIACTIVES.COM.") == ["m.kerkar@omniactives.com"]

    # Turkish Sheet 2 dirty emails
    assert norm_email("E-postainfo@orthogen.com.") == ["info@orthogen.com"]
    assert norm_email("\ninfo@biogardenco.com") == ["info@biogardenco.com"]
    assert norm_email("info@yukselseeds.com or info@yukseltohum.com") == [
        "info@yukselseeds.com",
        "info@yukseltohum.com",
    ]
    assert norm_email("CRT1968@YAHOO.CO.IN/TECHNICALCLT.ORG.IN") == ["crt1968@yahoo.co.in"]

    # Website extraction from Exporter Email
    emails, websites = extract_emails_and_websites("INFO@MERON.COM  MARINE@VSNL.COM  WWW.MERON.COM")
    assert emails == ["info@meron.com", "marine@vsnl.com"]
    assert websites == ["https://www.meron.com"]

    emails2, websites2 = extract_emails_and_websites("HERBAL@UNICORNNATURE.COM,WWW.UNICORNNATURE.COM")
    assert emails2 == ["herbal@unicornnature.com"]
    assert websites2 == ["https://www.unicornnature.com"]

    # Email accidentally placed in Website column must be rejected
    assert normalize_website("info@galenikecza.com.tr") == ""
    assert normalize_website("https://dengekimya.com/") == "https://dengekimya.com"


def test_noise_buyer_rejection():
    for noise in [
        "NOT DECLARED",
        "PER ORDER",
        "COMMERCIAL PURCHASING",
        "THE PURCHASING MANAGER",
        "THE PURCHASE MANAGER",
        "BANK MULLET",
        "TO THE ORDR OF",
        "TO ORER ACCOUNT PAYMEBL",
        "NA",
        "MI",
        "TO",
        "OFF",
        "TURKEY",
        "KIMYA",
        "KIND ATTN FATMA ZEYBEK",
        "CONTACT MR ALAADDIN",
        "",
        None,
    ]:
        assert is_noise_name(noise), f"Expected noise rejection for: {noise!r}"

    assert not is_noise_name("DENGE KIMYA VE TEKSTIL SAN TIC")
    assert not is_noise_name("VEFA ILAC SAN VE TIC")


def test_turkish_city_extraction():
    assert extract_turkish_city("Beşiktaş / İSTANBUL 34330") == "Istanbul, Turkey"
    assert extract_turkish_city("35530 Bayraklı, İZMIR - TURKEY") == "Izmir, Turkey"
    assert extract_turkish_city("Döşemealtı/Antalya") == "Antalya, Turkey"
    assert extract_turkish_city("Çankaya, Ankara, Turkey.") == "Ankara, Turkey"
    assert extract_turkish_city("Ergene Tekirdağ/TÜRKİYE") == "Tekirdag, Turkey"
    assert extract_turkish_city("Akdeniz / Mersin / TÜRKİYE") == "Mersin, Turkey"
    assert extract_turkish_city("Yeşilkaraman dist. Kurşunlu street. No:693") == "Turkey"


def test_keyword_vertical_classifier():
    assert classify_company_vertical("YUKSEL TOHUM TAR SAN VE TIC")[0] == "Perishables"
    assert classify_company_vertical("AKAY SPICES PRIVATE LIMITED")[0] == "Perishables"
    assert classify_company_vertical("ORTHOGEN ILAC HIZM")[0] == "Pharma & Healthcare"
    assert classify_company_vertical("DENGE KIMYA VE TEKSTIL SAN TIC")[0] == "Chemicals & Materials"
    assert classify_company_vertical("LORIEN TEKSTIL MAKINA TICARET LIMI")[0] == "Textiles & Apparel"
    assert classify_company_vertical("EVOLVING MAKINA ELEKTRONIK")[0] == "Engineering & Machinery"
    assert classify_company_vertical("SAREX ULUSLARARASI LOJISTIK DIS")[0] == "General Cargo"


@pytest.fixture(scope="module")
def turkey_df() -> pd.DataFrame:
    return extract_and_transform_turkey_data(write_outputs=False)


def test_turkey_etl_counts_and_schema(turkey_df: pd.DataFrame):
    assert len(turkey_df) == 135
    for col in STANDARD_COLUMNS:
        assert col in turkey_df.columns, f"Missing column: {col}"

    consignees = turkey_df[turkey_df["country"] == "Turkey"]
    exporters = turkey_df[turkey_df["country"] == "India"]
    assert len(consignees) == 55
    assert len(exporters) == 80

    # Deterministic IDs for all 55 Turkish consignees
    assert list(consignees["id"]) == [f"dm-tur-{i:05d}" for i in range(1, 56)]

    # Deterministic non-colliding IDs for Indian exporters (2 net-new + 78 existing base)
    net_new_exp = exporters[exporters["id"].str.match(r"^dm-tur-\d{5}$")]
    existing_exp = exporters[exporters["id"].str.startswith("dm-tur-exp-")]
    assert list(net_new_exp["id"]) == ["dm-tur-00056", "dm-tur-00057"]
    assert list(net_new_exp["company_name"]) == [
        "SYNTHITE INDUSTRIES PRIVATE LIMITED",
        "FRIGORIFICO ALLANA PRIVATE LIMITED",
    ]
    assert list(existing_exp["id"]) == [f"dm-tur-exp-{i:05d}" for i in range(1, 79)]

    # Matched Indian exporters inherit canonical (category, subcategory) from base DataMyne
    taiyo = exporters[exporters["company_name"] == "TAIYO KAGAKU INDIA PRIVATE LIMITED"].iloc[0]
    assert (taiyo["category"], taiyo["subcategory"]) == ("Perishables", "Botanical Extracts & Resins")
    ccl = exporters[exporters["company_name"] == "CCL PRODUCTS (INDIA) LIMITED"].iloc[0]
    assert (ccl["category"], ccl["subcategory"]) == ("Perishables", "Processed Foods & Edible Preparations")
    maneesh = exporters[exporters["company_name"] == "MANEESH CHEMICALS PVT LTD"].iloc[0]
    assert (maneesh["category"], maneesh["subcategory"]) == ("Perishables", "Agricultural Seeds & Sowing")

    # Exact total weight across Sheet 1
    assert round(float(exporters["total_weight_kg"].sum()), 2) == 111150.93

    # All 55 Turkish consignees have weight > 0, linked Indian exporters, and honest empty date/shipments
    assert (consignees["total_weight_kg"] > 0).all()
    assert (consignees["linked_partners"].str.len() > 0).all()
    assert (consignees["total_shipments"] == 0).all()
    assert (consignees["latest_activity_date"] == "").all()

    # Exact Turkish city distribution
    city_counts = consignees["city"].value_counts().to_dict()
    assert city_counts == {
        "Istanbul, Turkey": 25,
        "Antalya, Turkey": 18,
        "Izmir, Turkey": 5,
        "Ankara, Turkey": 3,
        "Turkey": 2,
        "Tekirdag, Turkey": 1,
        "Mersin, Turkey": 1,
    }


def test_ffill_no_cross_exporter_leakage_and_websites(turkey_df: pd.DataFrame):
    # ADGUMS has 2 rows (1 continuation row) totaling 40 + 600 = 640 kg
    adgums = turkey_df[turkey_df["company_name"] == "ADGUMS PVT LTD"].iloc[0]
    assert adgums["total_weight_kg"] == 640.0
    assert "DENGE KIMYA VE TEKSTIL SAN TIC" in adgums["linked_partners"]
    assert "SETAS KIMYA SANAYI" in adgums["linked_partners"]

    # ADVANTA follows ADGUMS and has empty metadata; must NOT inherit ADGUMS's phone or city
    advanta = turkey_df[turkey_df["company_name"] == "ADVANTA ENTERPRISES LIMITED"].iloc[0]
    assert advanta["phone"] == ""
    assert advanta["city"] == ""
    assert advanta["dataset_type"] == "missing"

    # Website extraction from Exporter Email
    meron = turkey_df[turkey_df["company_name"] == "MARINE HYDROCOLLOIDS"].iloc[0]
    assert meron["website"] == "https://www.meron.com"
    assert meron["email"] == "info@meron.com / marine@vsnl.com"

    unicorn = turkey_df[turkey_df["company_name"] == "UNICORN NATURAL PRODUCTS PRIVATE LIMITED"].iloc[0]
    assert unicorn["website"] == "https://www.unicornnature.com"
    assert unicorn["email"] == "herbal@unicornnature.com"

    # Dirty Sheet 2 email + Contact person formatting
    orthogen = turkey_df[turkey_df["company_name"] == "ORTHOGEN ILAC HIZM"].iloc[0]
    assert orthogen["email"] == "info@orthogen.com"
    assert orthogen["city"] == "Ankara, Turkey"

    odak = turkey_df[turkey_df["company_name"] == "ODAK TARIM TICARET"].iloc[0]
    assert odak["directors"] == "Samet DEMIR (Import-Export Manager)" or "Samet" in odak["directors"]


def test_active_customer_exclusion(turkey_df: pd.DataFrame):
    base_dir = Path(backend_dir).parent
    active_customers = load_active_customers(base_dir)
    lead_norms = {norm_name(n) for n in turkey_df["company_name"]}
    assert len(lead_norms.intersection(active_customers)) == 0


def test_merge_turkey_into_base_anti_duplication_and_upgrade():
    base_rows = [
        {
            "id": "dm-mis-00001",
            "company_name": "EXISTING MISSING EXPORTER LTD",
            "country": "India",
            "role": "Exporter",
            "transport_mode": "Air",
            "category": "Chemicals & Materials",
            "subcategory": "Specialty Chemicals",
            "contact_type": "Missing Phone & Email",
            "phone": "",
            "email": "",
            "tax_id": "",
            "city": "",
            "address": "",
            "pin_code": "",
            "directors": "",
            "trade_lanes": "GCR/Air",
            "top_hs_codes": "2905",
            "total_shipments": 5,
            "total_value_usd": 10000.0,
            "latest_activity_date": "2026-01-15",
            "dataset_type": "missing",
        },
        {
            "id": "dm-val-00001",
            "company_name": "EXISTING VALID EXPORTER LTD",
            "country": "India",
            "role": "Exporter",
            "transport_mode": "Air",
            "category": "Perishables",
            "subcategory": "Spices",
            "contact_type": "Phone only",
            "phone": "9999999999",
            "email": "",
            "tax_id": "",
            "city": "MUMBAI",
            "address": "OLD ADDR",
            "pin_code": "400001",
            "directors": "",
            "trade_lanes": "PER/AIR",
            "top_hs_codes": "0910",
            "total_shipments": 12,
            "total_value_usd": 50000.0,
            "latest_activity_date": "2026-02-01",
            "dataset_type": "valid",
        },
    ]
    turkey_rows = [
        {
            "id": "dm-tur-00001",
            "company_name": "TURKISH BUYER AS",
            "country": "Turkey",
            "role": "Importer",
            "transport_mode": "Air",
            "category": "Perishables",
            "subcategory": "Spices, Extracts & Food Products",
            "contact_type": "Both Phone & Email",
            "phone": "+90 212 111 2233",
            "email": "info@turkishbuyer.com.tr",
            "tax_id": "",
            "city": "Istanbul, Turkey",
            "address": "Istanbul, Turkey",
            "pin_code": "34000",
            "directors": "",
            "trade_lanes": "India-Turkey",
            "top_hs_codes": "",
            "total_shipments": 2,
            "total_value_usd": 0.0,
            "latest_activity_date": "2024-01-01",
            "dataset_type": "valid",
            "website": "https://turkishbuyer.com.tr",
            "total_weight_kg": 450.5,
            "linked_partners": "EXISTING VALID EXPORTER LTD",
        },
        {
            "id": "dm-tur-00002",
            "company_name": "EXISTING MISSING EXPORTER LTD",
            "country": "India",
            "role": "Exporter",
            "transport_mode": "Air",
            "category": "Chemicals & Materials",
            "subcategory": "Specialty Chemicals & Extracts",
            "contact_type": "Email only",
            "phone": "",
            "email": "sales@existingmissing.com",
            "tax_id": "",
            "city": "AHMEDABAD",
            "address": "NEW ADDR",
            "pin_code": "380001",
            "directors": "",
            "trade_lanes": "India-Turkey",
            "top_hs_codes": "",
            "total_shipments": 1,
            "total_value_usd": 0.0,
            "latest_activity_date": "2024-01-01",
            "dataset_type": "valid",
            "website": "https://www.existingmissing.com",
            "total_weight_kg": 100.0,
            "linked_partners": "TURKISH BUYER AS",
        },
        {
            "id": "dm-tur-00003",
            "company_name": "EXISTING VALID EXPORTER LTD",
            "country": "India",
            "role": "Exporter",
            "transport_mode": "Air",
            "category": "Perishables",
            "subcategory": "Spices, Extracts & Food Products",
            "contact_type": "Both Phone & Email",
            "phone": "1111111111",
            "email": "export@existingvalid.com",
            "tax_id": "",
            "city": "DELHI",
            "address": "OTHER ADDR",
            "pin_code": "110001",
            "directors": "",
            "trade_lanes": "India-Turkey",
            "top_hs_codes": "",
            "total_shipments": 3,
            "total_value_usd": 0.0,
            "latest_activity_date": "2024-01-01",
            "dataset_type": "valid",
            "website": "",
            "total_weight_kg": 450.5,
            "linked_partners": "TURKISH BUYER AS",
        },
    ]

    merged = merge_turkey_into_base(pd.DataFrame(base_rows), pd.DataFrame(turkey_rows))
    assert len(merged) == 3  # 2 existing + 1 net-new Turkish buyer (0 duplicates!)

    upgraded = merged[merged["id"] == "dm-mis-00001"].iloc[0]
    assert upgraded["dataset_type"] == "valid"
    assert upgraded["contact_type"] == "Email only"
    assert upgraded["email"] == "sales@existingmissing.com"
    assert upgraded["website"] == "https://www.existingmissing.com"
    assert upgraded["trade_lanes"] == "GCR/Air, India-Turkey"
    assert upgraded["total_weight_kg"] == 100.0

    # Existing non-empty phone/city/address must NOT be overwritten, only empty email backfilled
    existing_val = merged[merged["id"] == "dm-val-00001"].iloc[0]
    assert existing_val["phone"] == "9999999999"
    assert existing_val["city"] == "MUMBAI"
    assert existing_val["email"] == "export@existingvalid.com"
    assert existing_val["contact_type"] == "Both Phone & Email"
    assert existing_val["trade_lanes"] == "PER/AIR, India-Turkey"


def test_unified_outputs_and_frontend_json_on_disk():
    processed_dir = Path(backend_dir) / "data" / "processed"
    project_root = Path(backend_dir).parent

    df_all = pd.read_parquet(processed_dir / "datamyne_leads_zstd.parquet")
    df_val = pd.read_parquet(processed_dir / "datamyne_valid_leads_zstd.parquet")
    df_mis = pd.read_parquet(processed_dir / "datamyne_missing_leads_zstd.parquet")

    assert len(df_val) + len(df_mis) == len(df_all)
    assert len(df_all) == 39412  # 39,355 base + 55 Turkey + 2 net-new India exporters

    turkey_rows = df_all[df_all["country"] == "Turkey"]
    assert len(turkey_rows) == 55

    # Ensure no duplicate FRIGORIFICO or SYNTHITE rows
    assert len(df_all[df_all["company_name"] == "FRIGORIFICO ALLANA PRIVATE LIMITED"]) == 1
    assert len(df_all[df_all["company_name"] == "SYNTHITE INDUSTRIES PRIVATE LIMITED"]) == 1

    # Zero ID collision: dm-tur-00001..00057 must match 1-to-1 between Turkey parquet and unified parquet
    df_tur = pd.read_parquet(processed_dir / "datamyne_turkey_leads_zstd.parquet")
    tur_net_new = df_tur[df_tur["id"].str.match(r"^dm-tur-\d{5}$")].set_index("id")["company_name"].to_dict()
    all_net_new = df_all[df_all["id"].str.match(r"^dm-tur-\d{5}$")].set_index("id")["company_name"].to_dict()
    assert len(tur_net_new) == 57
    assert tur_net_new == all_net_new
    assert all_net_new["dm-tur-00056"] == "SYNTHITE INDUSTRIES PRIVATE LIMITED"
    assert all_net_new["dm-tur-00057"] == "FRIGORIFICO ALLANA PRIVATE LIMITED"

    # Exactly 80 India + 55 Turkey rows have India-Turkey trade lane
    lane_rows = df_all[df_all["trade_lanes"].str.contains("India-Turkey", na=False)]
    assert len(lane_rows) == 135
    assert lane_rows["country"].value_counts().to_dict() == {"India": 80, "Turkey": 55}

    # Frontend tier segments JSON has all 39,412 records including 55 Turkey consignees
    tier_json_path = project_root / "Frontend" / "public" / "data" / "datamyne_tier_segments.json"
    assert tier_json_path.exists()
    with open(tier_json_path, "r", encoding="utf-8") as f:
        tier_records = json.load(f)
    assert len(tier_records) == 39412
    tur_json = [r for r in tier_records if r.get("country") == "Turkey"]
    assert len(tur_json) == 55
    assert "score_breakdown" in tur_json[0]
    assert "total_weight_kg" in tur_json[0]
    assert "website" in tur_json[0]
    assert "linked_partners" in tur_json[0]


def test_datamyne_etl_includes_standard_columns_on_empty_and_nonempty_input(tmp_path):
    """Base DataMyne ETL produces all STANDARD_COLUMNS with safe null/numeric casting into tmp_path."""
    import openpyxl

    from src.etl.datamyne_etl import run_datamyne_etl

    def _write_dm_books(base: Path, val_rows: list[list], mis_rows: list[list]) -> None:
        val_dir = base / "data" / "Datamyne" / "Valid Contacts"
        mis_dir = base / "data" / "Datamyne" / "Missing Contacts"
        val_dir.mkdir(parents=True, exist_ok=True)
        mis_dir.mkdir(parents=True, exist_ok=True)

        headers = [
            "Company Name",
            "Role",
            "Transport Mode",
            "Category",
            "Subcategory",
            "Contact Type",
            "Phone",
            "Email",
            "Tax ID (IEC/PAN)",
            "City",
            "Address",
            "PIN Code",
            "Directors / Contact",
            "Trade Lanes / Sectors",
            "Top HS Codes",
            "Total Shipments",
            "Total FOB/CIF (USD)",
            "Latest Activity Date",
        ]

        for path, sheet_name, rows in (
            (val_dir / "Master_Cleaned_Contacts_Directory.xlsx", "All Cleaned Contacts", val_rows),
            (mis_dir / "Master_Cleaned_Missing_Contacts_Directory.xlsx", "All Cleaned Missing Contacts", mis_rows),
        ):
            wb = openpyxl.Workbook()
            ws = wb.active
            ws.title = sheet_name
            ws.append(headers)
            for r in rows:
                ws.append(r)
            wb.save(path)
            wb.close()

    # 1. Non-empty input
    nonempty_base = tmp_path / "dm_nonempty"
    _write_dm_books(
        nonempty_base,
        val_rows=[[
            "APEX PHARMA LTD", "Exporter", "Air", "Pharma & Healthcare", "Formulations",
            "Email only", "None", "info@apex.example", "0123456789", "Mumbai", "Andheri",
            "400069", "None", "India to US", "300490", 18, 450000.25, "2026-02-01",
        ]],
        mis_rows=[[
            "BETA EXPORTS", "Importer", None, "General Cargo", "Plastics",
            "Missing Phone & Email", None, None, None, "Delhi", None,
            None, None, "India to UAE", "392690", "not-a-num", None, "2026-01-15",
        ]],
    )
    df_out = run_datamyne_etl(base_dir=nonempty_base)
    assert len(df_out) == 2
    assert list(df_out.columns) == STANDARD_COLUMNS
    assert str(df_out["total_shipments"].dtype) == "int64"
    assert str(df_out["total_value_usd"].dtype) == "float64"
    assert str(df_out["total_weight_kg"].dtype) == "float64"
    assert (df_out["website"] == "").all()
    assert (df_out["total_weight_kg"] == 0.0).all()
    assert (df_out["linked_partners"] == "").all()
    assert df_out.loc[0, "phone"] == ""
    assert df_out.loc[1, "transport_mode"] == "Air"
    assert df_out.loc[1, "total_shipments"] == 0

    for fname in (
        "datamyne_valid_leads_zstd.parquet",
        "datamyne_missing_leads_zstd.parquet",
        "datamyne_leads_zstd.parquet",
    ):
        disk_df = pd.read_parquet(nonempty_base / "data" / "processed" / fname)
        assert list(disk_df.columns) == STANDARD_COLUMNS

    # 2. Empty input (headers only)
    empty_base = tmp_path / "dm_empty"
    _write_dm_books(empty_base, val_rows=[], mis_rows=[])
    df_empty = run_datamyne_etl(base_dir=empty_base)
    assert df_empty.empty
    assert list(df_empty.columns) == STANDARD_COLUMNS
