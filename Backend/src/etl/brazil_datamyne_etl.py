"""
ETL Pipeline for DataMyne Brazil Dataset.
Consolidates Brazil-India import/export manifests and curated Brazil contacts into
standardized logistics leads with active-customer exclusion and HS code categorization.
"""

import re
import sys
from collections import Counter
from collections.abc import Callable
from pathlib import Path

import openpyxl
import pandas as pd

_BACKEND_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(_BACKEND_ROOT))

from src.etl.common import (
    NOISE_NAMES,
    clean_phone,
    clean_unicode,
    compute_contact_and_dataset_type,
    get_base_dir,
    load_active_customers,
    norm_email,
    norm_name,
    resolve_backend_data_dir,
)

# Standard 2-digit HS chapter to logistics vertical taxonomy
CHAPTER_MAP = {
    # Perishables
    "02": ("Perishables", "Meat & Edible Meat Offal"),
    "03": ("Perishables", "Seafood & Marine Products"),
    "04": ("Perishables", "Dairy & Edible Animal Products"),
    "06": ("Perishables", "Floriculture & Cut Flowers"),
    "07": ("Perishables", "Fresh Vegetables & Produce"),
    "08": ("Perishables", "Fresh Fruits"),
    "09": ("Perishables", "Spices, Coffee & Tea"),
    "12": ("Perishables", "Agricultural Seeds & Sowing"),
    "13": ("Perishables", "Botanical Extracts & Resins"),
    "20": ("Perishables", "Processed Fruits & Vegetables"),
    "21": ("Perishables", "Processed Foods & Edible Preparations"),
    "22": ("Perishables", "Beverages & Liquids"),
    # Pharma & Healthcare
    "30": ("Pharma & Healthcare", "Pharmaceutical Formulations"),
    "90": ("Pharma & Healthcare", "Medical & Surgical Devices"),
    # Chemicals & Materials
    "28": ("Chemicals & Materials", "Inorganic Chemicals"),
    "29": ("Chemicals & Materials", "Organic Chemicals & APIs"),
    "38": ("Chemicals & Materials", "Specialty Chemicals & Auxiliaries"),
    # Textiles & Apparel
    "50": ("Textiles & Apparel", "Silk & Silk Textiles"),
    "51": ("Textiles & Apparel", "Wool & Animal Hair"),
    "52": ("Textiles & Apparel", "Cotton & Cotton Textiles"),
    "54": ("Textiles & Apparel", "Synthetic Filaments & Yarns"),
    "55": ("Textiles & Apparel", "Man-made Staple Fibres"),
    "56": ("Textiles & Apparel", "Wadding, Felt & Non-wovens"),
    "58": ("Textiles & Apparel", "Special Woven Fabrics"),
    "59": ("Textiles & Apparel", "Fabrics & Technical Textiles"),
    "60": ("Textiles & Apparel", "Knitted or Crocheted Fabrics"),
    "61": ("Textiles & Apparel", "Apparel & Ready-Made Garments (Knitted)"),
    "62": ("Textiles & Apparel", "Apparel & Ready-Made Garments (Woven)"),
    "63": ("Textiles & Apparel", "Made-up Textile Articles"),
    # Engineering & Machinery
    "84": ("Engineering & Machinery", "Industrial Machinery & Boilers"),
    "72": ("Engineering & Machinery", "Iron & Steel"),
    "73": ("Engineering & Machinery", "Iron, Steel & Hardware"),
    "82": ("Engineering & Machinery", "Tools & Implements"),
    # Electronics & Electrical
    "85": ("Electronics & Electrical", "Electrical Equipment & Switchgear"),
    # Automotive & EV
    "87": ("Automotive & EV", "Motor Vehicles, EV & Auto Parts"),
    # General Cargo
    "39": ("General Cargo", "Plastics & Polymers"),
    "40": ("General Cargo", "Rubber & Rubber Products"),
    "48": ("General Cargo", "Paper, Paperboard & Packaging"),
    "70": ("General Cargo", "Glass & Glassware"),
    "71": ("General Cargo", "Precious Metals & Jewellery"),
    "74": ("General Cargo", "Copper & Articles Thereof"),
    "76": ("General Cargo", "Aluminium & Articles Thereof"),
    "94": ("General Cargo", "Furniture, Bedding & Lighting"),
}

_BRAZIL_CITY_ADDR_RE = re.compile(
    r"^(São Paulo|Guarulhos|Hortolândia|Sumaré|Curitiba|Rio de Janeiro|Campinas)",
    re.IGNORECASE,
)
_BRAZIL_CITY_FALLBACK_RE = re.compile(
    r"\b(São Paulo|Rio de Janeiro|Guarulhos|Curitiba|Santos|Hortolândia|Sumaré|Sorocaba|Belo Horizonte|Porto Alegre)\b",
    re.IGNORECASE,
)


def derive_category_subcategory(top_hs_codes: list[str], default_vertical: str = "General Cargo") -> tuple[str, str]:
    """Map the top HS codes to a canonical JFLL category and subcategory."""
    for code in top_hs_codes:
        digits = re.sub(r"\D", "", str(code))
        if len(digits) >= 2:
            ch = digits[:2]
            if ch in CHAPTER_MAP:
                return CHAPTER_MAP[ch]
    return (default_vertical, f"{default_vertical} (Trade)")


def _read_excel_sheet(path: Path, sheet_name: str) -> list[tuple] | None:
    if not path.exists():
        return None
    wb = openpyxl.load_workbook(path, read_only=True)
    try:
        if sheet_name not in wb.sheetnames:
            return None
        return list(wb[sheet_name].iter_rows(values_only=True))
    finally:
        wb.close()


def _load_curated_b15(brazil_dir: Path) -> dict[str, dict]:
    rows = _read_excel_sheet(brazil_dir / "Brazil_Data_12082026.xlsx", "Sheet1")
    if not rows or len(rows) <= 1:
        return {}
    col_name = rows[0][0]
    df15 = pd.DataFrame(rows[1:], columns=rows[0]).dropna(subset=[col_name])
    b15_map: dict[str, dict] = {}
    for _, r in df15.iterrows():
        c_name = clean_unicode(r[col_name])
        if not c_name:
            continue
        b15_map[norm_name(c_name)] = {
            "company_name": c_name,
            "phone": clean_phone(r.get("Phone / WhatsApp")),
            "email": clean_unicode(r.get("Email")),
            "website": clean_unicode(r.get("Website")),
            "city": clean_unicode(r.get("City")) or "São Paulo",
            "address": clean_unicode(r.get("Address")),
        }
    return b15_map


def _load_curated_bcon(brazil_dir: Path) -> dict[str, dict]:
    rows = _read_excel_sheet(brazil_dir / "BRA_CON_JAN25_FEB26.xlsx", "Sheet2")
    if not rows or len(rows) <= 1:
        return {}
    df_s2 = pd.DataFrame(rows[1:], columns=rows[0]).dropna(subset=["Company name"])
    bcon_map: dict[str, dict] = {}
    for _, r in df_s2.iterrows():
        c_name = clean_unicode(r["Company name"])
        if not c_name:
            continue
        addr = clean_unicode(r.get("Address"))
        city_match = _BRAZIL_CITY_ADDR_RE.search(addr)
        cep_match = re.search(r"\b(\d{5}-?\d{3})\b", addr)
        contact_p = clean_unicode(r.get("Contact person"))
        desig = clean_unicode(r.get("Designation"))
        directors = f"{contact_p} ({desig})".strip() if (contact_p and desig) else (contact_p or desig)
        bcon_map[norm_name(c_name)] = {
            "company_name": c_name,
            "phone": clean_phone(r.get("Phone number")),
            "email": clean_unicode(r.get("E-mail ID")),
            "website": clean_unicode(r.get("Website")),
            "city": city_match.group(1) if city_match else "São Paulo",
            "address": addr,
            "pin_code": cep_match.group(1) if cep_match else "",
            "directors": directors,
        }
    return bcon_map


def _record_shipment(
    ent: dict,
    *,
    mode: str,
    trade_lane: str,
    value_raw: object,
    date_raw: object,
    hs_raw: object,
) -> None:
    ent["modes"].add(mode)
    ent["trade_lanes"].add(trade_lane)
    ent["total_shipments"] += 1
    try:
        ent["total_value_usd"] += float(value_raw or 0)
    except (ValueError, TypeError):
        pass
    dt = str(date_raw or "")[:10]
    if dt and dt > ent["latest_activity_date"]:
        ent["latest_activity_date"] = dt
    hs = str(hs_raw or "").strip()
    if hs:
        ent["hs_codes"][hs] += 1


def _populate_indian_metadata(ent: dict, row: pd.Series, prefix: str) -> None:
    p = clean_phone(row.get(f"{prefix} Phone"))
    if p:
        ent["phones"].add(p)
    for em in norm_email(row.get(f"{prefix} Email")):
        ent["emails"].add(em)
    for attr, col_suffix in (
        ("tax_id", "Tax ID"),
        ("city", "City"),
        ("address", "Address"),
        ("pin_code", "Zip Code"),
        ("directors", "Directors"),
    ):
        val = clean_unicode(row.get(f"{prefix} {col_suffix}"))
        if not ent[attr] and val:
            ent[attr] = val


def _ingest_brazil_imports(
    brazil_dir: Path,
    get_or_create_company: Callable[[str, str, str], dict | None],
) -> None:
    rows = _read_excel_sheet(brazil_dir / "Datamyne_Brazil_All.xlsx", "DATA")
    if not rows or len(rows) <= 1:
        return
    df_imp = pd.DataFrame(rows[1:], columns=rows[0])
    df_imp = df_imp.loc[:, df_imp.columns.notnull() & (df_imp.columns != "")]

    for _, r in df_imp.iterrows():
        t_method = str(r.get("Transport Method", "AIR")).upper()
        mode = "Air" if "AIR" in t_method else "Ocean"
        lane = f"Brazil-India/{mode}"

        ent = get_or_create_company(clean_unicode(r.get("Importer")), "India", "Importer")
        if ent:
            _record_shipment(
                ent,
                mode=mode,
                trade_lane=lane,
                value_raw=r.get("Total Value (USD)", 0),
                date_raw=r.get("Date", ""),
                hs_raw=r.get("HS Code", ""),
            )
            _populate_indian_metadata(ent, r, "Importer")

        sup_ent = get_or_create_company(clean_unicode(r.get("Supplier")), "Brazil", "Exporter")
        if sup_ent:
            _record_shipment(
                sup_ent,
                mode=mode,
                trade_lane=lane,
                value_raw=r.get("Total Value (USD)", 0),
                date_raw=r.get("Date", ""),
                hs_raw=r.get("HS Code", ""),
            )
            sup_addr = clean_unicode(r.get("Supplier Address"))
            if not sup_ent["address"] and sup_addr:
                sup_ent["address"] = sup_addr


def _ingest_brazil_exports(
    brazil_dir: Path,
    get_or_create_company: Callable[[str, str, str], dict | None],
) -> None:
    rows = _read_excel_sheet(brazil_dir / "BRA_CON_JAN25_FEB26.xlsx", "DATA")
    if not rows or len(rows) <= 1:
        return
    df_exp = pd.DataFrame(rows[1:], columns=rows[0])
    df_exp = df_exp.loc[:, df_exp.columns.notnull() & (df_exp.columns != "")]

    for _, r in df_exp.iterrows():
        if str(r.get("Country of Destination", "")).strip().upper() != "BRAZIL":
            continue

        ent = get_or_create_company(clean_unicode(r.get("Exporter")), "India", "Exporter")
        if ent:
            _record_shipment(
                ent,
                mode="Air",
                trade_lane="India-Brazil/Air",
                value_raw=r.get("FOB Value (USD)", 0),
                date_raw=r.get("Date", ""),
                hs_raw=r.get("HS Code", ""),
            )
            _populate_indian_metadata(ent, r, "Exporter")

        buy_ent = get_or_create_company(clean_unicode(r.get("Foreign Buyer")), "Brazil", "Importer")
        if buy_ent:
            _record_shipment(
                buy_ent,
                mode="Air",
                trade_lane="India-Brazil/Air",
                value_raw=r.get("FOB Value (USD)", 0),
                date_raw=r.get("Date", ""),
                hs_raw=r.get("HS Code", ""),
            )
            buy_addr = clean_unicode(r.get("Foreign Buyer Declared"))
            if not buy_ent["address"] and buy_addr:
                buy_ent["address"] = buy_addr


def _apply_curated_contact(ent: dict, curated: dict, *, overwrite_longer_address: bool) -> None:
    if curated.get("phone"):
        ent["phones"].add(curated["phone"])
    for em in norm_email(curated.get("email")):
        ent["emails"].add(em)
    if curated.get("website") and not ent.get("website"):
        ent["website"] = curated["website"]
    if curated.get("city") and not ent["city"]:
        ent["city"] = curated["city"]
    if curated.get("address") and (
        not ent["address"] or (overwrite_longer_address and len(curated["address"]) > len(ent["address"]))
    ):
        ent["address"] = curated["address"]
    if curated.get("pin_code") and not ent["pin_code"]:
        ent["pin_code"] = curated["pin_code"]
    if curated.get("directors") and not ent["directors"]:
        ent["directors"] = curated["directors"]


def _enrich_brazilian_entities(
    companies: dict[tuple[str, str], dict],
    bcon_map: dict[str, dict],
    b15_map: dict[str, dict],
    active_customers: set[str],
    get_or_create_company: Callable[[str, str, str], dict | None],
) -> None:
    """Enrich Brazilian entities with curated contact dossiers via 1-to-1 matching."""
    used_curated: set[str] = set()
    matched_pairs: dict[tuple[str, str], dict] = {}

    # Pass 1: Exact matches
    for key, ent in companies.items():
        country, nn = key
        if country != "Brazil":
            continue
        curated_key = None
        if nn in bcon_map and nn not in used_curated:
            curated_key = nn
            matched_pairs[key] = bcon_map[nn]
        elif nn in b15_map and nn not in used_curated:
            curated_key = nn
            matched_pairs[key] = b15_map[nn]
        if curated_key:
            used_curated.add(curated_key)

    # Pass 2: Strict prefix matching (bcon_map takes precedence over b15_map)
    combined_curated = {**b15_map, **bcon_map}
    for key, ent in companies.items():
        country, nn = key
        if country != "Brazil" or key in matched_pairs:
            continue
        for k, v in combined_curated.items():
            if k in used_curated:
                continue
            if len(k) >= 6 and len(nn) >= 6 and (nn.startswith(k) or k.startswith(nn)):
                used_curated.add(k)
                matched_pairs[key] = v
                break

    for key, curated in matched_pairs.items():
        _apply_curated_contact(companies[key], curated, overwrite_longer_address=True)

    # Add remaining unmatched curated Brazilian companies as target leads
    for k, v in combined_curated.items():
        if k not in used_curated and k not in active_customers and ("Brazil", k) not in companies:
            ent = get_or_create_company(v["company_name"], "Brazil", "Importer")
            if ent:
                ent["modes"].add("Air")
                ent["trade_lanes"].add("India-Brazil/Air")
                _apply_curated_contact(ent, v, overwrite_longer_address=False)


def _format_brazil_records(companies: dict[str, dict]) -> list[dict]:
    formatted_records: list[dict] = []
    # Deterministic sorting: highest total value first, tie-break by company name
    sorted_items = sorted(companies.items(), key=lambda x: (-x[1]["total_value_usd"], x[1]["company_name"]))
    for lead_idx, (_, c) in enumerate(sorted_items, start=1):
        role = "Both" if len(c["roles"]) > 1 else next(iter(c["roles"]))

        if "Air" in c["modes"] and "Ocean" in c["modes"]:
            transport_mode = "Air & Ocean"
        elif "Ocean" in c["modes"]:
            transport_mode = "Ocean"
        else:
            transport_mode = "Air"

        phone_str = " / ".join(sorted(c["phones"]))
        email_str = " / ".join(sorted(c["emails"]))
        contact_type, dataset_type = compute_contact_and_dataset_type(phone_str, email_str)

        top_hs = [h for h, _ in c["hs_codes"].most_common(5)]
        category, subcategory = derive_category_subcategory(top_hs)

        city_str = c["city"]
        if not city_str and c["country"] == "Brazil":
            m = _BRAZIL_CITY_FALLBACK_RE.search(c["address"])
            city_str = m.group(1).title() if m else "São Paulo, Brazil"

        formatted_records.append({
            "id": f"dm-bra-{lead_idx:05d}",
            "company_name": c["company_name"],
            "country": c["country"],
            "role": role,
            "transport_mode": transport_mode,
            "category": category,
            "subcategory": subcategory,
            "contact_type": contact_type,
            "phone": phone_str,
            "email": email_str,
            "tax_id": c["tax_id"],
            "city": city_str,
            "address": c["address"],
            "pin_code": c["pin_code"],
            "directors": c["directors"],
            "trade_lanes": ", ".join(sorted(c["trade_lanes"])),
            "top_hs_codes": ", ".join(top_hs),
            "total_shipments": int(c["total_shipments"]),
            "total_value_usd": round(float(c["total_value_usd"]), 2),
            "latest_activity_date": c["latest_activity_date"],
            "website": c.get("website", ""),
            "dataset_type": dataset_type,
        })
    return formatted_records


def _export_brazil_outputs(df_out: pd.DataFrame, output_dir: Path, data_dir: Path) -> None:
    parquet_path = output_dir / "datamyne_brazil_leads_zstd.parquet"
    df_out.to_parquet(parquet_path, engine="pyarrow", compression="zstd", index=False)
    print(f"Exported {len(df_out):,} Brazil leads to {parquet_path.name}")

    main_processed_dir = data_dir / "processed"
    if main_processed_dir.exists():
        main_parquet_path = main_processed_dir / "datamyne_brazil_leads_zstd.parquet"
        df_out.to_parquet(main_parquet_path, engine="pyarrow", compression="zstd", index=False)
        print(f"Exported copy to {main_parquet_path}")

    excel_path = output_dir / "Master_Cleaned_Brazil_Contacts_Directory.xlsx"
    df_out.to_excel(excel_path, index=False)
    print(f"Exported {len(df_out):,} Brazil leads to {excel_path.name}")


def extract_and_transform_brazil_data() -> pd.DataFrame:
    """Run the full Brazil DataMyne ETL pipeline and export Parquet/Excel outputs."""
    base_dir = get_base_dir()
    data_dir = resolve_backend_data_dir(base_dir)
    brazil_dir = data_dir / "brazil"
    output_dir = brazil_dir / "processed"
    output_dir.mkdir(parents=True, exist_ok=True)

    active_customers = load_active_customers(base_dir)
    b15_map = _load_curated_b15(brazil_dir)
    bcon_map = _load_curated_bcon(brazil_dir)

    companies: dict[tuple[str, str], dict] = {}

    def get_or_create_company(c_name: str, country: str, role: str) -> dict | None:
        nn = norm_name(c_name)
        if not nn or len(nn) < 3 or nn in NOISE_NAMES or nn in active_customers:
            return None
        comp_key = (country, nn)
        if comp_key not in companies:
            companies[comp_key] = {
                "company_name": c_name,
                "country": country,
                "roles": {role},
                "modes": set(),
                "phones": set(),
                "emails": set(),
                "website": "",
                "tax_id": "",
                "city": "",
                "address": "",
                "pin_code": "",
                "directors": "",
                "trade_lanes": set(),
                "hs_codes": Counter(),
                "total_shipments": 0,
                "total_value_usd": 0.0,
                "latest_activity_date": "2024-01-01",
            }
        else:
            companies[comp_key]["roles"].add(role)
        return companies[comp_key]

    _ingest_brazil_imports(brazil_dir, get_or_create_company)
    _ingest_brazil_exports(brazil_dir, get_or_create_company)
    _enrich_brazilian_entities(companies, bcon_map, b15_map, active_customers, get_or_create_company)

    df_out = pd.DataFrame(_format_brazil_records(companies))
    _export_brazil_outputs(df_out, output_dir, data_dir)
    return df_out


if __name__ == "__main__":
    extract_and_transform_brazil_data()
