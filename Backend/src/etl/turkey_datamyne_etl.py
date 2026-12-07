"""
ETL Pipeline for DataMyne Turkey Dataset.
Consolidates Phase2/Turkey leads.xlsx (Indian Exporters & Turkish Consignees) into
standardized logistics leads with active-customer exclusion, dirty email/website cleanup,
Turkish city extraction, base-DataMyne category inheritance, and JFLL 8-vertical categorization.
"""

import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import openpyxl
import pandas as pd

_BACKEND_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(_BACKEND_ROOT))

from src.etl.common import (
    NOISE_NAMES as _BASE_NOISE_NAMES,
)
from src.etl.common import (
    STANDARD_COLUMNS,
    clean_str,
    clean_unicode,
    compute_contact_and_dataset_type,
    extract_emails_and_websites,
    get_base_dir,
    is_preferred_india_row,
    load_active_customers,
    norm_name,
    normalize_turkish_ascii,
    normalize_website,
    resolve_backend_data_dir,
    standardize_datamyne_dataframe,
)
from src.etl.common import (
    clean_phone as _common_clean_phone,
)
from src.etl.common import (
    norm_email as _common_norm_email,
)

# Known noise tokens and placeholder buyer names in Turkey Sheet 1
NOISE_NAMES: frozenset[str] = _BASE_NOISE_NAMES | {
    "TOTHEORDROF",
    "TOORERACCOUNTPAYMEBL",
    "TOPTHE",
    "PERORDER",
    "COMMERCIALPURCHASING",
    "THEPURCHASINGMANAGER",
    "THEPURCHASEMANAGER",
    "BANKMULLET",
    "TURKEY",
    "KIMYA",
    "OFF",
}

NOISE_PREFIXES = ("KINDATTN", "CONTACTMR")
TURKEY_CITIES = ("Istanbul", "Antalya", "Izmir", "Ankara", "Tekirdag", "Mersin")
_DEFAULT_VERTICAL = ("General Cargo", "General Cargo (Trade)")


@dataclass(frozen=True)
class _VerticalRule:
    category: str
    subcategory: str
    keywords: tuple[str, ...]
    word_pattern: re.Pattern[str] | None = None


_VERTICAL_KEYWORD_RULES: tuple[_VerticalRule, ...] = (
    _VerticalRule(
        "Pharma & Healthcare",
        "Pharmaceuticals & Healthcare Products",
        (
            "ILAC",
            "PHARMA",
            "HEALTH",
            "ECZA",
            "THERAPEUTICS",
            "BIOTECH",
            "SAGLIK",
            "LABORATUAR",
            "BIOLAB",
            "BIOMED",
            "NATURMED",
            "ALKALOID",
            "PHYTO",
            "REMED",
            "SANDOZ",
        ),
        re.compile(r"\b(MED|MEDICAL|MEDICINE)\b"),
    ),
    _VerticalRule(
        "Perishables",
        "Agricultural Seeds & Botanicals",
        ("SEED", "TOHUM", "TARIM", "AGRO", "CROP", "ZIRAAT", "FIDE", "SEBZE", "GENETICS", "MAHYCO"),
        re.compile(r"\bTOH\b"),
    ),
    _VerticalRule(
        "Perishables",
        "Spices, Extracts & Food Products",
        (
            "SPICE",
            "GIDA",
            "FOOD",
            "FRUIT",
            "HERB",
            "BOTANIC",
            "AGRI",
            "AROMA",
            "SEASONING",
            "FLAVOR",
            "FLAVOUR",
            "COFFEE",
            "NATURAL",
            "NATIVITAL",
            "EXOTIC",
            "PSYLLIUM",
            "FRIGORIFICO",
            "MANORAMA",
            "SYNTHITE",
            "KANCOR",
            "MURUKKU",
            "ENZY",
            "FRESH",
            "CONSUMER",
        ),
        re.compile(r"\bTEA\b"),
    ),
    _VerticalRule(
        "Chemicals & Materials",
        "Specialty Chemicals & Extracts",
        ("KIMYA", "KIMYEVI", "CHEM", "GUM", "GLYCOL", "HYDROCOLLOID", "SHELLAC", "EXTRACT", "AROMATIC"),
        re.compile(r"\bOIL\b"),
    ),
    _VerticalRule(
        "Textiles & Apparel",
        "Textiles & Fibres",
        ("TEKSTIL", "TEXTILE", "GARMENT", "APPAREL", "FABRIC"),
    ),
    _VerticalRule(
        "Engineering & Machinery",
        "Industrial Machinery & Equipment",
        ("MAKINA", "MAKINE", "ELEKTRONIK", "ENGINEER", "MACHINERY", "FODAPACK"),
    ),
    _VerticalRule(
        "Electronics & Electrical",
        "Electrical Equipment & Switchgear",
        ("ELECTRONIC", "ELECTRICAL", "SWITCHGEAR"),
    ),
    _VerticalRule(
        "Automotive & EV",
        "Motor Vehicles, EV & Auto Parts",
        ("AUTOMOTIVE", "VEHICLE", "MOTOR"),
    ),
)


@dataclass
class _BuyerAggregation:
    total_weight_kg: float = 0.0
    exporters: set[str] = field(default_factory=set)


@dataclass
class _ExporterAggregation:
    company_name: str
    phones: set[str] = field(default_factory=set)
    emails: set[str] = field(default_factory=set)
    websites: set[str] = field(default_factory=set)
    city: str = ""
    address: str = ""
    pin_code: str = ""
    total_weight_kg: float = 0.0
    linked_partners: set[str] = field(default_factory=set)


def clean_phone(p: object) -> str:
    """Clean phone numbers while splitting multiline and slash-delimited numbers."""
    return _common_clean_phone(p, normalize_separators=True)


def norm_email(e: object) -> list[str]:
    """Sanitize dirty email strings using Turkey email/URL extraction rules."""
    return _common_norm_email(e, sanitize_turkey=True)


def is_noise_name(raw_name: object) -> bool:
    """Return True if raw_name is empty, too short, or matches known Turkey placeholder tokens."""
    nn = norm_name(raw_name)
    if not nn or len(nn) < 3 or nn in NOISE_NAMES:
        return True
    return any(nn.startswith(pref) for pref in NOISE_PREFIXES)


def extract_turkish_city(address: object) -> str:
    """Extract major Turkish city name from address or default to 'Turkey'."""
    ascii_addr = normalize_turkish_ascii(address).lower()
    if not ascii_addr:
        return "Turkey"
    for city in TURKEY_CITIES:
        if re.search(rf"\b{city.lower()}\b", ascii_addr):
            return f"{city}, Turkey"
    return "Turkey"


def extract_turkish_postal_code(address: object) -> str:
    """Extract 5-digit Turkish postal code from address if present."""
    ascii_addr = normalize_turkish_ascii(address)
    m = re.search(r"\b(\d{5})\b", ascii_addr)
    return m.group(1) if m else ""


def classify_company_vertical(company_name: object) -> tuple[str, str]:
    """Keyword-based JFLL 8-vertical classifier for companies without HS codes."""
    n = normalize_turkish_ascii(company_name).upper()
    if not n:
        return _DEFAULT_VERTICAL
    for rule in _VERTICAL_KEYWORD_RULES:
        if any(kw in n for kw in rule.keywords) or (rule.word_pattern and rule.word_pattern.search(n)):
            return (rule.category, rule.subcategory)
    return _DEFAULT_VERTICAL


def load_base_india_categories(base_dir: Path) -> dict[str, tuple[str, str]]:
    """Load canonical (category, subcategory) for Indian companies in base DataMyne datasets."""
    data_dir = resolve_backend_data_dir(base_dir)
    backup_dir = data_dir / ".backups" / "pre_turkey"
    backup_val = backup_dir / "datamyne_valid_leads_zstd.parquet"
    backup_mis = backup_dir / "datamyne_missing_leads_zstd.parquet"
    unified_parquet = data_dir / "processed" / "datamyne_leads_zstd.parquet"

    cols = ["id", "company_name", "country", "category", "subcategory", "dataset_type"]
    if backup_val.exists() and backup_mis.exists():
        df_base = pd.concat(
            [pd.read_parquet(backup_val, columns=cols), pd.read_parquet(backup_mis, columns=cols)],
            ignore_index=True,
        )
    elif unified_parquet.exists():
        df_base = pd.read_parquet(unified_parquet, columns=cols)
    else:
        return {}

    selected: dict[str, tuple[str, str, str, str]] = {}
    for _, row in df_base.iterrows():
        if clean_str(row.get("country")) != "India":
            continue
        row_id = clean_str(row.get("id"))
        if row_id.startswith("dm-tur-"):
            continue
        nn = norm_name(row.get("company_name"))
        cat = clean_str(row.get("category"))
        subcat = clean_str(row.get("subcategory"))
        if not nn or not cat or not subcat:
            continue

        ds_type = clean_str(row.get("dataset_type"))
        if nn not in selected:
            selected[nn] = (row_id, ds_type, cat, subcat)
        else:
            prev_id, prev_ds, _, _ = selected[nn]
            if is_preferred_india_row(row_id, ds_type, prev_id, prev_ds):
                selected[nn] = (row_id, ds_type, cat, subcat)

    return {nn: (cat, subcat) for nn, (_, _, cat, subcat) in selected.items()}


def _format_directors(contact_person: object, designation: object) -> str:
    cp = clean_unicode(contact_person) if contact_person is not None and pd.notna(contact_person) else ""
    desig = clean_unicode(designation) if designation is not None and pd.notna(designation) else ""
    if cp.lower() in {"none", "nan"}:
        cp = ""
    if desig.lower() in {"none", "nan"}:
        desig = ""
    return f"{cp} ({desig})" if cp and desig else cp


def _clean_zip(val: object) -> str:
    if val is None or (not isinstance(val, str) and pd.isna(val)):
        return ""
    if isinstance(val, float) and val.is_integer():
        return str(int(val))
    s = clean_unicode(val)
    return "" if s.lower() in {"none", "nan"} else s


def _load_turkey_sheets(excel_path: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Load Sheet 1 (Indian exporters) and Sheet 2 (Turkish Consignees) and close workbook."""
    wb = openpyxl.load_workbook(excel_path, read_only=True)
    try:
        exp_rows = list(wb["Indian exporters"].iter_rows(values_only=True))
        con_rows = list(wb["Turkish Consignees"].iter_rows(values_only=True))
    finally:
        wb.close()

    df_exp = pd.DataFrame(exp_rows[1:], columns=exp_rows[0])
    # Forward-fill Exporter across continuation rows (do NOT ffill metadata across exporters)
    df_exp["Exporter"] = df_exp["Exporter"].replace(r"^\s*$", pd.NA, regex=True).ffill()
    for meta_col in (
        "Exporter City",
        "Exporter Email",
        "Exporter Phone",
        "Exporter Address",
        "Exporter Zip Code",
    ):
        df_exp[meta_col] = df_exp[meta_col].replace(r"^\s*$", pd.NA, regex=True)
    df_exp["Total"] = pd.to_numeric(df_exp["Total"], errors="coerce").fillna(0.0)

    df_con = pd.DataFrame(con_rows[1:], columns=con_rows[0]).dropna(subset=["Company name"])
    return df_exp, df_con


def _aggregate_sheet1_exporters(
    df_exp: pd.DataFrame,
    active_customers: set[str],
) -> tuple[dict[str, _ExporterAggregation], dict[str, _BuyerAggregation]]:
    """Aggregate Sheet 1 shipments into exporter profiles and linked Turkish buyer rollups."""
    exporters: dict[str, _ExporterAggregation] = {}
    buyers: dict[str, _BuyerAggregation] = {}

    for _, row in df_exp.iterrows():
        exp_name = clean_unicode(row.get("Exporter"))
        exp_nn = norm_name(exp_name)
        if not exp_nn or exp_nn in active_customers:
            continue

        buyer_raw = clean_unicode(row.get("Foreign Buyer"))
        buyer_nn = norm_name(buyer_raw)
        weight_kg = float(row.get("Total") or 0.0)
        valid_buyer = bool(buyer_nn and not is_noise_name(buyer_raw))

        if valid_buyer:
            buyer_agg = buyers.setdefault(buyer_nn, _BuyerAggregation())
            buyer_agg.total_weight_kg += weight_kg
            buyer_agg.exporters.add(exp_name)

        ent = exporters.get(exp_nn)
        if ent is None:
            ent = _ExporterAggregation(
                company_name=exp_name,
                city=clean_unicode(row.get("Exporter City")),
                address=clean_unicode(row.get("Exporter Address")),
                pin_code=_clean_zip(row.get("Exporter Zip Code")),
            )
            exporters[exp_nn] = ent

        ent.total_weight_kg += weight_kg
        if valid_buyer:
            ent.linked_partners.add(buyer_raw)

        phone_cleaned = clean_phone(row.get("Exporter Phone"))
        if phone_cleaned:
            ent.phones.add(phone_cleaned)

        emails, websites = extract_emails_and_websites(row.get("Exporter Email"))
        ent.emails.update(emails)
        ent.websites.update(websites)

        if not ent.city:
            ent.city = clean_unicode(row.get("Exporter City"))
        if not ent.address:
            ent.address = clean_unicode(row.get("Exporter Address"))
        if not ent.pin_code:
            ent.pin_code = _clean_zip(row.get("Exporter Zip Code"))

    return exporters, buyers


def _build_consignee_records(
    df_con: pd.DataFrame,
    buyers: dict[str, _BuyerAggregation],
    active_customers: set[str],
) -> list[dict]:
    """Build standardized, deduplicated lead dicts for Sheet 2 Turkish Consignees."""
    by_nn: dict[str, dict[str, Any]] = {}
    for _, row in df_con.iterrows():
        comp_name = clean_unicode(row.get("Company name"))
        comp_nn = norm_name(comp_name)
        if not comp_nn or comp_nn in active_customers:
            continue

        phone_str = clean_phone(row.get("Phone number"))
        emails, email_websites = extract_emails_and_websites(row.get("E-mail ID"))

        raw_web = row.get("Website")
        website_str = normalize_website(raw_web)
        if not website_str and raw_web and "@" in str(raw_web):
            extra_emails, _ = extract_emails_and_websites(raw_web)
            for em in extra_emails:
                if em not in emails:
                    emails.append(em)
        if not website_str and email_websites:
            website_str = email_websites[0]

        address_str = clean_unicode(row.get("Address"))
        directors_str = _format_directors(row.get("Contact person"), row.get("Designation"))

        agg_entry = by_nn.get(comp_nn)
        if agg_entry is None:
            by_nn[comp_nn] = {
                "company_name": comp_name,
                "phones": [phone_str] if phone_str else [],
                "emails": set(emails),
                "website": website_str,
                "address": address_str,
                "directors": directors_str,
            }
        else:
            if phone_str and phone_str not in agg_entry["phones"]:
                agg_entry["phones"].append(phone_str)
            agg_entry["emails"].update(emails)
            if not agg_entry["website"] and website_str:
                agg_entry["website"] = website_str
            if not agg_entry["address"] and address_str:
                agg_entry["address"] = address_str
            if not agg_entry["directors"] and directors_str:
                agg_entry["directors"] = directors_str

    records: list[dict] = []
    for comp_nn, agg in by_nn.items():
        phone_str = " / ".join(agg["phones"])
        email_str = " / ".join(sorted(agg["emails"]))
        contact_type, dataset_type = compute_contact_and_dataset_type(phone_str, email_str)
        category, subcategory = classify_company_vertical(agg["company_name"])
        address_str = agg["address"]
        buyer_agg = buyers.get(comp_nn)
        matched_exporters = sorted(buyer_agg.exporters) if buyer_agg else []
        weight_kg = round(buyer_agg.total_weight_kg, 2) if buyer_agg else 0.0

        records.append({
            "company_name": agg["company_name"],
            "country": "Turkey",
            "role": "Importer",
            "transport_mode": "Air",
            "category": category,
            "subcategory": subcategory,
            "contact_type": contact_type,
            "phone": phone_str,
            "email": email_str,
            "tax_id": "",
            "city": extract_turkish_city(address_str),
            "address": address_str,
            "pin_code": extract_turkish_postal_code(address_str),
            "directors": agg["directors"],
            "trade_lanes": "India-Turkey",
            "top_hs_codes": "",
            # Phase2 Turkey workbook tracks weight (kg) without shipment counts or manifest dates
            "total_shipments": 0,
            "total_value_usd": 0.0,
            "latest_activity_date": "",
            "dataset_type": dataset_type,
            "website": agg["website"],
            "total_weight_kg": weight_kg,
            "linked_partners": ", ".join(matched_exporters),
        })
    return records


def _build_exporter_records(
    exporters: dict[str, _ExporterAggregation],
    base_india_categories: dict[str, tuple[str, str]],
) -> list[dict]:
    """Build standardized lead dicts for Sheet 1 Indian Exporters, inheriting base categories."""
    records: list[dict] = []
    for exp_nn, ent in exporters.items():
        phone_str = " / ".join(sorted(ent.phones))
        email_str = " / ".join(sorted(ent.emails))
        website_str = min(ent.websites) if ent.websites else ""
        contact_type, dataset_type = compute_contact_and_dataset_type(phone_str, email_str)
        category, subcategory = base_india_categories.get(exp_nn) or classify_company_vertical(ent.company_name)

        records.append({
            "company_name": ent.company_name,
            "country": "India",
            "role": "Exporter",
            "transport_mode": "Air",
            "category": category,
            "subcategory": subcategory,
            "contact_type": contact_type,
            "phone": phone_str,
            "email": email_str,
            "tax_id": "",
            "city": ent.city,
            "address": ent.address,
            "pin_code": ent.pin_code,
            "directors": "",
            "trade_lanes": "India-Turkey",
            "top_hs_codes": "",
            "total_shipments": 0,
            "total_value_usd": 0.0,
            "latest_activity_date": "",
            "dataset_type": dataset_type,
            "website": website_str,
            "total_weight_kg": round(float(ent.total_weight_kg), 2),
            "linked_partners": ", ".join(sorted(ent.linked_partners)),
        })
    return records


def _assign_turkey_ids(
    consignee_records: list[dict],
    exporter_records: list[dict],
    base_india_categories: dict[str, tuple[str, str]],
) -> list[dict]:
    """
    Assign deterministic non-colliding IDs:
    - Consignees: dm-tur-00001..00055
    - Net-new Indian exporters (not in base DataMyne): dm-tur-00056+
    - Existing-base Indian exporters (enriched in-place during unification): dm-tur-exp-00001+
    """
    consignee_records.sort(key=lambda r: (-r["total_weight_kg"], r["company_name"]))
    exporter_records.sort(key=lambda r: (-r["total_weight_kg"], r["company_name"]))

    for idx, rec in enumerate(consignee_records, start=1):
        rec["id"] = f"dm-tur-{idx:05d}"

    net_new_idx = len(consignee_records)
    existing_idx = 0
    for rec in exporter_records:
        if norm_name(rec["company_name"]) in base_india_categories:
            existing_idx += 1
            rec["id"] = f"dm-tur-exp-{existing_idx:05d}"
        else:
            net_new_idx += 1
            rec["id"] = f"dm-tur-{net_new_idx:05d}"

    return consignee_records + exporter_records


def _export_turkey_outputs(df_out: pd.DataFrame, base_dir: Path) -> None:
    """Write Turkey corridor parquet and Excel outputs to turkey/processed and main processed dirs."""
    data_dir = resolve_backend_data_dir(base_dir)
    turkey_dir = data_dir / "turkey" / "processed"
    turkey_dir.mkdir(parents=True, exist_ok=True)

    parquet_path = turkey_dir / "datamyne_turkey_leads_zstd.parquet"
    df_out.to_parquet(parquet_path, engine="pyarrow", compression="zstd", index=False)
    print(f"Exported {len(df_out):,} Turkey leads to {parquet_path}")

    main_processed_dir = data_dir / "processed"
    main_processed_dir.mkdir(parents=True, exist_ok=True)
    main_parquet = main_processed_dir / "datamyne_turkey_leads_zstd.parquet"
    df_out.to_parquet(main_parquet, engine="pyarrow", compression="zstd", index=False)
    print(f"Exported copy to {main_parquet}")

    excel_out = turkey_dir / "Master_Cleaned_Turkey_Contacts_Directory.xlsx"
    df_out.to_excel(excel_out, index=False)
    print(f"Exported {len(df_out):,} Turkey leads to {excel_out}")


def extract_and_transform_turkey_data(write_outputs: bool = True) -> pd.DataFrame:
    """Run the full Turkey DataMyne ETL pipeline and optionally persist Parquet/Excel outputs."""
    base_dir = get_base_dir()
    excel_path = base_dir / "Phase2" / "Turkey leads.xlsx"
    if not excel_path.exists():
        raise FileNotFoundError(f"Turkey Excel file not found at {excel_path}")

    active_customers = load_active_customers(base_dir)
    base_india_categories = load_base_india_categories(base_dir)
    df_exp, df_con = _load_turkey_sheets(excel_path)

    exporters, buyers = _aggregate_sheet1_exporters(df_exp, active_customers)
    consignee_records = _build_consignee_records(df_con, buyers, active_customers)
    exporter_records = _build_exporter_records(exporters, base_india_categories)
    all_records = _assign_turkey_ids(consignee_records, exporter_records, base_india_categories)

    df_out = standardize_datamyne_dataframe(pd.DataFrame(all_records), columns=STANDARD_COLUMNS)

    if write_outputs:
        _export_turkey_outputs(df_out, base_dir)

    return df_out


if __name__ == "__main__":
    extract_and_transform_turkey_data()
