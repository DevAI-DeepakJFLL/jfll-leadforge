"""Core service for Client Report / Prospect Brief data synthesis.
Queries DataMyne leads and synthesizes executive 4-section briefings.
"""
import functools
import math
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FuturesTimeoutError
from datetime import datetime
from pathlib import Path
from typing import Any

from src.api.cache import resolve_company_ids_cached
from src.api.database import get_data_source, get_db_connection
from src.api.helpers import (
    COMPANY_STOP_WORDS,
    clean_corporate_term,
    extract_company_search_keywords,
)
from src.api.hot_leads_db import get_hot_lead_contact
from src.api.logger import logger
from src.api.report_models import (
    ClientReportData,
    CompanyBackground,
    ContactItem,
    JfllFit,
    ReportHeader,
    SalesFeedback,
    TradeLaneCommodity,
)
from src.services.gemini_report_enricher import (
    enrich_report_with_gemini_search,
    get_gemini_config,
)

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DATAMYNE_PARQUET_PATH = os.path.join(
    BACKEND_DIR,
    "data",
    "processed",
    "datamyne_leads_zstd.parquet",
)
DATAMYNE_BRAZIL_PARQUET_PATH = os.path.join(
    BACKEND_DIR,
    "data",
    "processed",
    "datamyne_brazil_leads_zstd.parquet",
)
DATAMYNE_TURKEY_PARQUET_PATH = os.path.join(
    BACKEND_DIR,
    "data",
    "processed",
    "datamyne_turkey_leads_zstd.parquet",
)
CLIENT_TAX_PARQUET_PATH = os.path.join(
    BACKEND_DIR,
    "data",
    "processed",
    "client_tax_cross_reference_zstd.parquet",
)
APOLLO_CONTACTS_PATH = os.path.join(
    BACKEND_DIR,
    "data",
    "Apollo",
    "apollo_freight_contacts_with_company_profile.parquet",
)
APOLLO_LEADS_PATH = os.path.join(
    BACKEND_DIR,
    "data",
    "processed",
    "apollo_freight_leads_zstd.parquet",
)
APOLLO_UNPROFILED_PATH = os.path.join(
    BACKEND_DIR,
    "data",
    "Apollo",
    "apollo_freight_contacts_without_company_profile.parquet",
)

_GSTIN_STATE_MAP: dict[str, str] = {
    "01": "Jammu & Kashmir",
    "02": "Himachal Pradesh",
    "03": "Punjab",
    "04": "Chandigarh",
    "05": "Uttarakhand",
    "06": "Haryana / Gurugram",
    "07": "Delhi NCR",
    "08": "Rajasthan",
    "09": "Uttar Pradesh / Noida",
    "10": "Bihar",
    "18": "Assam",
    "19": "West Bengal / Kolkata",
    "20": "Jharkhand",
    "21": "Odisha",
    "22": "Chhattisgarh",
    "23": "Madhya Pradesh",
    "24": "Gujarat / Ahmedabad",
    "27": "Maharashtra / Mumbai",
    "29": "Karnataka / Bengaluru",
    "30": "Goa",
    "32": "Kerala",
    "33": "Tamil Nadu / Chennai",
    "34": "Puducherry",
    "36": "Telangana / Hyderabad",
    "37": "Andhra Pradesh",
}

def _clip(value: Any, max_len: int) -> str:
    """Safely convert to string and trim to Pydantic field max_length."""
    text = str(value) if value is not None else ""
    return text if len(text) <= max_len else text[:max_len]


def _safe_nonneg_int(value: Any) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def _safe_nonneg_float(value: Any) -> float:
    """Convert to a finite non-negative float, clamping NaN/Inf/negatives to 0.0."""
    try:
        num = float(value or 0.0)
    except (TypeError, ValueError):
        return 0.0
    if math.isnan(num) or math.isinf(num) or num < 0.0:
        return 0.0
    return num


def _build_contact_item(
    name: Any,
    designation: Any,
    phone: Any = "",
    email: Any = "",
    contact_info: Any = "",
    notes: Any = "",
    is_manually_edited: bool = False,
) -> ContactItem:
    return ContactItem(
        name=_clip(str(name or "").strip() or "Decision Maker", 150),
        designation=_clip(str(designation or "").strip() or "Logistics Decision-Maker", 200),
        phone=_clip(str(phone or "").strip(), 100),
        email=_clip(str(email or "").strip(), 200),
        contact_info=_clip(str(contact_info or "").strip(), 300),
        notes=_clip(str(notes or "").strip(), 500),
        is_manually_edited=is_manually_edited,
    )


def _get_gateway_for_gstin(gstin: str) -> str:
    code = (gstin or "")[:2]
    if code in ("27", "30", "24"):
        return "INBOM4 (Mumbai Air) / INNSA1 (Nhava Sheva Sea)"
    if code in ("07", "06", "09", "03", "04"):
        return "INDEL4 (Delhi IGI Air) / TKD (Tughlakabad ICD)"
    if code in ("33", "29", "32", "36", "37"):
        return "INMAA4 (Chennai Air/Sea) / INBLR4 (Bengaluru Air)"
    if code in ("19", "20", "21", "18"):
        return "INCCU4 (Kolkata Air/Sea)"
    return "INBOM4 (Mumbai Air) / INNSA1 (Nhava Sheva Sea)"

GENERIC_LOGISTICS_WORDS: set[str] = {
    "freight", "logistics", "cargo", "shipping", "transport", "trans",
    "express", "carrier", "forwarding", "supply", "chain", "multimodal",
    "air", "ocean", "sea", "delivery", "customs", "lines", "line",
}

GENERIC_TERMS: set[str] = COMPANY_STOP_WORDS | GENERIC_LOGISTICS_WORDS | {
    "books", "media", "systems", "solutions", "services", "industries",
    "holdings", "limited", "private", "pvt", "ltd", "india", "international",
    "global", "trade", "trading", "enterprises", "co", "corp", "corporation",
}

def _get_duckdb_cursor():
    return get_db_connection()

def _get_parquet_source(dataset: str, fallback_path: str) -> str:
    try:
        return get_data_source(dataset=dataset)
    except Exception as exc:
        logger.debug("Falling back to local %s path: %s", dataset, exc)
        return fallback_path


def _get_datamyne_source() -> str:
    return _get_parquet_source("datamyne", DATAMYNE_PARQUET_PATH)


def _get_datamyne_brazil_source() -> str:
    return _get_parquet_source("datamyne_brazil", DATAMYNE_BRAZIL_PARQUET_PATH)


def _get_datamyne_turkey_source() -> str:
    return _get_parquet_source("datamyne_turkey", DATAMYNE_TURKEY_PARQUET_PATH)


_BASE_DATAMYNE_COLS = (
    "id", "company_name", "tax_id", "transport_mode", "category", "subcategory",
    "city", "address", "pin_code", "email", "phone", "total_shipments",
    "total_value_usd", "trade_lanes", "top_hs_codes", "directors",
)
_OPTIONAL_DATAMYNE_COLS = ("country", "website", "total_weight_kg", "linked_partners", "role", "latest_activity_date")


def _can_read_parquet_source(conn: Any, src: str) -> bool:
    """Checks whether a local or S3 parquet source is readable without failing callers."""
    if not src:
        return False
    if not src.startswith("s3://"):
        return Path(src).exists()
    try:
        conn.execute(f"SELECT 1 FROM '{src}' LIMIT 1")
        return True
    except Exception as exc:
        logger.debug("Parquet source '%s' unavailable: %s", src, exc)
        return False


def _get_parquet_columns(conn: Any, src: str) -> set[str]:
    try:
        rows = conn.execute(f"DESCRIBE SELECT * FROM '{src}'").fetchall()
        return {str(r[0]).lower() for r in rows if r and r[0]}
    except Exception as exc:
        logger.debug("Failed to inspect parquet columns for '%s': %s", src, exc)
        return set()


def _datamyne_select_clause(cols: set[str]) -> str:
    base = ", ".join(_BASE_DATAMYNE_COLS)
    if not cols:
        return base
    opt = ", ".join(col if col in cols else f"NULL as {col}" for col in _OPTIONAL_DATAMYNE_COLS)
    return f"{base}, {opt}"


def _get_apollo_leads_source() -> str:
    return _get_parquet_source("apollo", APOLLO_LEADS_PATH)


def _get_apollo_contacts_source() -> str:
    return _get_parquet_source("apollo_contacts_profile", APOLLO_CONTACTS_PATH)


def _get_apollo_unprofiled_source() -> str:
    return _get_parquet_source("apollo_contacts_unprofiled", APOLLO_UNPROFILED_PATH)


def _get_hot_leads_source() -> str:
    return _get_parquet_source("client_tax_cross_reference", CLIENT_TAX_PARQUET_PATH)


def _close_quietly(conn: Any) -> None:
    """Close a DuckDB cursor safely when present, ignoring cleanup errors."""
    if conn is None:
        return
    try:
        conn.close()
    except Exception as exc:
        logger.debug("Ignoring DuckDB cursor close error: %s", exc)


@functools.lru_cache(maxsize=128)
def _cached_search_report_companies(clean_q: str, limit: int) -> tuple[dict[str, Any], ...]:
    conn = None
    try:
        conn = _get_duckdb_cursor()
        hot_src = _get_hot_leads_source()
        dm_src = _get_datamyne_source()
        brazil_src = _get_datamyne_brazil_source()
        include_brazil = _can_read_parquet_source(conn, brazil_src)
        turkey_src = _get_datamyne_turkey_source()
        include_turkey = _can_read_parquet_source(conn, turkey_src)
        apollo_src = _get_apollo_leads_source()
        pattern = f"%{clean_q}%"
        brazil_union_sql = ""
        brazil_params: list[Any] = []
        if include_brazil:
            brazil_union_sql = f"""
                UNION ALL
                SELECT id, company_name, city, country, total_shipments, total_value_usd, category, 'datamyne_brazil' as source, CAST(NULL AS INTEGER) as employee_count
                FROM '{brazil_src}'
                WHERE id = ? OR company_name ILIKE ?
            """
            brazil_params = [clean_q, pattern]
        turkey_union_sql = ""
        turkey_params: list[Any] = []
        if include_turkey:
            turkey_union_sql = f"""
                UNION ALL
                SELECT id, company_name, city, country, total_shipments, total_value_usd, category, 'datamyne_turkey' as source, CAST(NULL AS INTEGER) as employee_count
                FROM '{turkey_src}' t
                WHERE (t.id = ? OR t.company_name ILIKE ?)
                  AND NOT t.id LIKE 'dm-tur-exp-%'
                  AND NOT (
                      lower(COALESCE(t.country, '')) = 'india'
                      AND EXISTS (
                          SELECT 1 FROM '{dm_src}' d
                          WHERE NOT d.id LIKE 'dm-tur-%'
                            AND lower(trim(d.company_name)) = lower(trim(t.company_name))
                      )
                  )
            """
            turkey_params = [clean_q, pattern]

        dm_exclude_parts: list[str] = []
        if include_brazil:
            dm_exclude_parts.append("NOT id LIKE 'dm-bra-%'")
        if include_turkey:
            dm_exclude_parts.append("NOT id LIKE 'dm-tur-%'")
        dm_exclude_sql = (" AND " + " AND ".join(dm_exclude_parts)) if dm_exclude_parts else ""
        sql = f"""
            WITH candidates AS (
                SELECT CAST(sr_no AS VARCHAR) as id, customer_name as company_name,
                       CASE SUBSTRING(gstin, 1, 2)
                           WHEN '07' THEN 'Delhi NCR'
                           WHEN '27' THEN 'Mumbai'
                           WHEN '24' THEN 'Gujarat'
                           WHEN '29' THEN 'Bengaluru'
                           WHEN '33' THEN 'Chennai'
                           WHEN '36' THEN 'Hyderabad'
                           WHEN '19' THEN 'Kolkata'
                           WHEN '06' THEN 'Gurugram'
                           WHEN '09' THEN 'Noida'
                           ELSE 'India'
                       END as city,
                       'India' as country,
                       0 as total_shipments,
                       CAST(taxable_turnover_inr / 83.5 AS DOUBLE) as total_value_usd,
                       'Hot Leads · Tax Audit' as category,
                       'hot_leads' as source,
                       CAST(NULL AS INTEGER) as employee_count
                FROM '{hot_src}'
                WHERE CAST(sr_no AS VARCHAR) = ? OR customer_name ILIKE ? OR gstin ILIKE ?
                UNION ALL
                SELECT id, company_name, city, country, total_shipments, total_value_usd, category, 'datamyne' as source, CAST(NULL AS INTEGER) as employee_count
                FROM '{dm_src}'
                WHERE (id = ? OR company_name ILIKE ?){dm_exclude_sql}
                {brazil_union_sql}
                {turkey_union_sql}
                UNION ALL
                SELECT organization_id as id, organization_name as company_name, hq_city as city, hq_country as country,
                       0 as total_shipments, COALESCE(revenue_usd, 0.0) as total_value_usd,
                       industry as category, 'apollo' as source, COALESCE(employee_count, 0) as employee_count
                FROM '{apollo_src}'
                WHERE organization_id = ? OR organization_name ILIKE ?
            )
            SELECT id, company_name, city, country, total_shipments, total_value_usd, category, source, employee_count
            FROM candidates
            ORDER BY
                CASE
                    WHEN lower(trim(company_name)) = lower(?) THEN 1
                    WHEN lower(company_name) LIKE lower(?) || '%' THEN 2
                    WHEN lower(company_name) LIKE '% ' || lower(?) || '%' THEN 3
                    ELSE 4
                END,
                total_shipments DESC,
                total_value_usd DESC
            LIMIT ?
        """
        rows = conn.execute(sql, [
            clean_q, pattern, pattern,
            clean_q, pattern,
            *brazil_params,
            *turkey_params,
            clean_q, pattern,
            clean_q, clean_q, clean_q,
            limit,
        ]).fetchall()
        if not rows and len(clean_q) >= 5 and " " not in clean_q:
            fuzzy_brazil_sql = ""
            fuzzy_brazil_params: list[Any] = []
            if include_brazil:
                fuzzy_brazil_sql = f"""
                    UNION ALL
                    SELECT id, company_name, city, country, total_shipments, total_value_usd, category, 'datamyne_brazil' as source, CAST(NULL AS INTEGER) as employee_count
                    FROM '{brazil_src}'
                    WHERE company_name IS NOT NULL
                      AND jaro_winkler_similarity(lower(split_part(trim(company_name), ' ', 1)), lower(?)) >= 0.94
                """
                fuzzy_brazil_params = [clean_q]
            fuzzy_turkey_sql = ""
            fuzzy_turkey_params: list[Any] = []
            if include_turkey:
                fuzzy_turkey_sql = f"""
                    UNION ALL
                    SELECT id, company_name, city, country, total_shipments, total_value_usd, category, 'datamyne_turkey' as source, CAST(NULL AS INTEGER) as employee_count
                    FROM '{turkey_src}' t
                    WHERE t.company_name IS NOT NULL
                      AND jaro_winkler_similarity(lower(split_part(trim(t.company_name), ' ', 1)), lower(?)) >= 0.94
                      AND NOT t.id LIKE 'dm-tur-exp-%'
                """
                fuzzy_turkey_params = [clean_q]
            fuzzy_sql = f"""
                WITH candidates AS (
                    SELECT id, company_name, city, country, total_shipments, total_value_usd, category, 'datamyne' as source, CAST(NULL AS INTEGER) as employee_count
                    FROM '{dm_src}'
                    WHERE company_name IS NOT NULL
                      AND jaro_winkler_similarity(lower(split_part(trim(company_name), ' ', 1)), lower(?)) >= 0.94
                      {dm_exclude_sql}
                    {fuzzy_brazil_sql}
                    {fuzzy_turkey_sql}
                )
                SELECT id, company_name, city, country, total_shipments, total_value_usd, category, source, employee_count
                FROM candidates
                ORDER BY
                    jaro_winkler_similarity(lower(split_part(trim(company_name), ' ', 1)), lower(?)) DESC,
                    total_shipments DESC,
                    total_value_usd DESC
                LIMIT ?
            """
            rows = conn.execute(
                fuzzy_sql,
                [clean_q, *fuzzy_brazil_params, *fuzzy_turkey_params, clean_q, limit],
            ).fetchall()
        results = []
        for r in rows:
            default_country = (
                "Brazil" if r[7] == "datamyne_brazil"
                else "Turkey" if r[7] == "datamyne_turkey"
                else "India"
            )
            results.append({
                "id": r[0],
                "company_name": r[1],
                "city": r[2],
                "country": r[3] or default_country,
                "total_shipments": _safe_nonneg_int(r[4]),
                "total_value_usd": _safe_nonneg_float(r[5]),
                "category": r[6],
                "source": r[7],
                "employee_count": int(r[8]) if r[8] is not None else None,
            })
        return tuple(results)
    finally:
        _close_quietly(conn)

def clear_search_report_companies_cache() -> None:
    """Clear the LRU cache for search_report_companies.

    Ensures that any company or contact metadata mutations are immediately
    reflected in subsequent search/autocomplete queries.
    """
    _cached_search_report_companies.cache_clear()


def search_report_companies(query: str, limit: int = 10) -> list[dict[str, Any]]:
    """Search for companies across Hot Leads, DataMyne (India), DataMyne Brazil, DataMyne Turkey, and Apollo for autocomplete."""
    if not query or not query.strip():
        return []
    clean_q = query.strip()
    try:
        return [dict(item) for item in _cached_search_report_companies(clean_q.lower(), limit)]
    except Exception as exc:
        logger.warning("Error searching report companies for '%s': %s", clean_q, exc)
        return []

def _hot_lead_row_to_lead_dict(row: tuple, custom_override: dict[str, Any] | None = None) -> dict[str, Any]:
    (
        sr_no, gstin, cust_name, turnover_inr, crm_status, sales_rep,
        jfll_contact, jfll_phone, jfll_email, trade_activity,
        apollo_entity, apollo_domain, _apollo_emps, apollo_dm,
        dm_title, dm_email, email_status, linkedin,
    ) = row

    final_contact = jfll_contact
    final_phone = jfll_phone
    final_email = jfll_email
    is_custom = False
    updated_at = None
    updated_by = None

    if custom_override:
        if custom_override.get("contact_person"):
            final_contact = custom_override["contact_person"].strip()
            is_custom = True
        if custom_override.get("phone"):
            final_phone = custom_override["phone"].strip()
            is_custom = True
        if custom_override.get("email"):
            final_email = custom_override["email"].strip()
            is_custom = True
        updated_at = custom_override.get("updated_at")
        updated_by = custom_override.get("updated_by")

    t_inr = int(turnover_inr) if turnover_inr is not None else 0
    t_usd = float(t_inr) / 83.5
    gst_code = (gstin or "")[:2]
    city = _GSTIN_STATE_MAP.get(gst_code, "Commercial Trade Hub, India")
    gateway = _get_gateway_for_gstin(gstin or "")

    return {
        "id": f"hot-{sr_no}",
        "sr_no": sr_no,
        "company_name": cust_name,
        "tax_id": gstin or f"HOT-{sr_no}",
        "transport_mode": "Multimodal (Air & Ocean Freight)",
        "category": "Tax Audit Cross-Referenced Enterprise",
        "subcategory": trade_activity if (trade_activity and trade_activity != "-") else "GST Audited Commercial Account",
        "city": city,
        "address": f"Registered GST Entity · {city} · GSTIN: {gstin}",
        "pin_code": "",
        "email": final_email if (final_email and final_email != "-") else "",
        "phone": final_phone if (final_phone and final_phone != "-") else "",
        "total_shipments": 0,
        "total_value_usd": t_usd,
        "turnover_inr": t_inr,
        "trade_lanes": trade_activity if (trade_activity and trade_activity != "-") else f"{city} → Pan-India Gateways & International Corridors",
        "top_hs_codes": "",
        "directors": "",
        "domain": apollo_domain if (apollo_domain and apollo_domain != "-") else "",
        "crm_status": crm_status or "Prospect (Not in JFLL)",
        "sales_rep": sales_rep if (sales_rep and sales_rep != "-") else "Commercial Sales Division",
        "contact_person": final_contact if (final_contact and final_contact != "-") else "",
        "apollo_decision_maker": apollo_dm if (apollo_dm and apollo_dm != "-") else "",
        "decision_maker_title": dm_title if (dm_title and dm_title != "-") else "Logistics Decision Maker",
        "decision_maker_email": dm_email if (dm_email and dm_email != "-") else "",
        "email_status": email_status if (email_status and email_status != "-") else "",
        "linkedin_profile": linkedin if (linkedin and linkedin != "-") else "",
        "apollo_matched_entity": apollo_entity if (apollo_entity and apollo_entity != "-") else "",
        "gateway": gateway,
        "source": "hot_leads",
        "country": "India",
        "is_custom_contact": is_custom,
        "contact_updated_at": updated_at,
        "contact_updated_by": updated_by,
    }

def _safe_hot_lead_row_to_lead_dict(row: tuple) -> dict[str, Any]:
    """Attach optional coordinator contact override without failing Hot Lead lookup if DB is unavailable."""
    override: dict[str, Any] | None = None
    try:
        override = get_hot_lead_contact(row[0])
    except Exception as exc:
        logger.warning("Hot lead contact override lookup failed for sr_no=%s: %s", row[0], exc)
    return _hot_lead_row_to_lead_dict(row, override)


def _find_hot_lead(conn: Any, query: str, lead_id: str | None = None) -> dict[str, Any] | None:
    """Find a hot lead by sr_no, GSTIN, exact name, or normalized name."""
    hot_src = _get_hot_leads_source()
    clean_id = (lead_id or "").strip()
    clean_q = (query or "").strip()

    # 1. ID Lookup (e.g. 'hot-11', '11')
    lookup_sr: int | None = None
    if clean_id:
        norm_id = clean_id.lower().replace("hot-", "").strip()
        if norm_id.isdigit():
            lookup_sr = int(norm_id)
    elif clean_q.lower().startswith("hot-"):
        norm_q = clean_q.lower().replace("hot-", "").strip()
        if norm_q.isdigit():
            lookup_sr = int(norm_q)

    _HOT_LEAD_COLS = (
        "sr_no, gstin, customer_name, taxable_turnover_inr, jfll_crm_status, jfll_sales_rep, "
        "jfll_contact_person, jfll_direct_phone, jfll_direct_email, datamyne_trade_activity, "
        "apollo_matched_entity, apollo_corporate_domain, apollo_employees, apollo_decision_maker, "
        "decision_maker_title, decision_maker_direct_email, email_status, linkedin_profile"
    )
    if lookup_sr is not None:
        sql = f"SELECT {_HOT_LEAD_COLS} FROM '{hot_src}' WHERE sr_no = ? LIMIT 1"
        row = conn.execute(sql, [lookup_sr]).fetchone()
        if row:
            return _safe_hot_lead_row_to_lead_dict(row)

    if not clean_q:
        return None

    # 2. GSTIN check if query matches 15-character alphanumeric GSTIN format
    if len(clean_q) == 15 and re.match(r"^[0-9]{2}[A-Za-z0-9]{13}$", clean_q):
        sql = f"SELECT {_HOT_LEAD_COLS} FROM '{hot_src}' WHERE lower(trim(gstin)) = lower(trim(?)) LIMIT 1"
        row = conn.execute(sql, [clean_q]).fetchone()
        if row:
            return _safe_hot_lead_row_to_lead_dict(row)

    # 3. Exact customer name check
    sql_exact = f"SELECT {_HOT_LEAD_COLS} FROM '{hot_src}' WHERE lower(trim(customer_name)) = lower(trim(?)) LIMIT 1"
    row = conn.execute(sql_exact, [clean_q]).fetchone()
    if row:
        return _safe_hot_lead_row_to_lead_dict(row)

    # 4. Normalized corporate term match
    clean_q_term = clean_corporate_term(clean_q)
    if clean_q_term and len(clean_q_term) >= 3:
        sql_all = f"SELECT {_HOT_LEAD_COLS} FROM '{hot_src}'"
        rows = conn.execute(sql_all).fetchall()
        for r in rows:
            if r[2] and clean_corporate_term(r[2]) == clean_q_term:
                return _safe_hot_lead_row_to_lead_dict(r)

    # 5. Compact alphanumeric name match
    clean_compact = re.sub(r"[^a-zA-Z0-9]", "", clean_q.lower())
    if len(clean_compact) >= 3:
        sql_all = f"SELECT {_HOT_LEAD_COLS} FROM '{hot_src}'"
        rows = conn.execute(sql_all).fetchall()
        for r in rows:
            cand_compact = re.sub(r"[^a-zA-Z0-9]", "", (r[2] or "").lower())
            if cand_compact == clean_compact:
                return _safe_hot_lead_row_to_lead_dict(r)

    return None

def _cursor_col_names(cursor: Any) -> list[str] | None:
    desc = getattr(cursor, "description", None)
    if not desc:
        return None
    return [str(d[0]).lower() for d in desc]


def _fetch_datamyne_row_dict(conn: Any, sql: str, params: list[Any]) -> dict[str, Any] | None:
    cursor = conn.execute(sql, params)
    row = cursor.fetchone()
    if not row:
        return None
    return _row_to_lead_dict(row, _cursor_col_names(cursor))


def _query_datamyne_parquet(conn: Any, src: str, clean_q: str) -> dict[str, Any] | None:
    """Helper to query a DataMyne parquet file (India, Brazil, or Turkey) with strict identity verification.
    Prevents false-positive matches of unrelated high-volume shippers.
    """
    clean_target = clean_q.strip()
    if not clean_target:
        return None

    cols = _get_parquet_columns(conn, src)
    select_cols = _datamyne_select_clause(cols)

    # 1. Exact ID check
    sql_id = f"""
        SELECT {select_cols}
        FROM '{src}'
        WHERE id = ?
        LIMIT 1
    """
    lead = _fetch_datamyne_row_dict(conn, sql_id, [clean_target])
    if lead:
        return lead

    # 2. Exact Name check (case-insensitive, whitespace-trimmed)
    sql_exact = f"""
        SELECT {select_cols}
        FROM '{src}'
        WHERE lower(trim(company_name)) = lower(trim(?))
        ORDER BY total_shipments DESC, total_value_usd DESC
        LIMIT 1
    """
    lead = _fetch_datamyne_row_dict(conn, sql_exact, [clean_target])
    if lead:
        return lead

    # 3. Normalized Name check (stripping corporate prefixes/suffixes like Pvt Ltd, LLC, Inc)
    clean_q_term = clean_corporate_term(clean_target)
    if clean_q_term and len(clean_q_term) >= 3:
        sql_cand = f"""
            SELECT {select_cols}
            FROM '{src}'
            WHERE company_name ILIKE ?
            ORDER BY total_shipments DESC, total_value_usd DESC
            LIMIT 25
        """
        cursor = conn.execute(sql_cand, [f"%{clean_q_term}%"])
        col_names = _cursor_col_names(cursor)
        for r in cursor.fetchall():
            if r[1] and clean_corporate_term(r[1]) == clean_q_term:
                return _row_to_lead_dict(r, col_names)

    # 4. Distinctive Token check with word-boundary enforcement
    tokens = [t.lower() for t in re.split(r"[\s,\-\(\)\.\/\&\+]+", clean_target) if t.strip()]
    distinctive = [t for t in tokens if t not in GENERIC_TERMS and len(t) >= 2]

    # Combine consecutive single-letter acronyms (e.g. ['s', 'v'] -> 'sv')
    single_letters = [t for t in tokens if len(t) == 1 and t.isalnum()]
    if len(single_letters) >= 2:
        distinctive.append("".join(single_letters))

    # Reject if no distinctive terms exist (do NOT blindly match generic terms like 'freight' or 'logistics')
    if not distinctive:
        return None

    # Query with distinctive tokens
    pattern = "%" + "%".join(distinctive) + "%"
    sql_name = f"""
        SELECT {select_cols}
        FROM '{src}'
        WHERE company_name ILIKE ?
        ORDER BY total_shipments DESC, total_value_usd DESC
        LIMIT 25
    """
    cursor = conn.execute(sql_name, [pattern])
    col_names = _cursor_col_names(cursor)
    for r in cursor.fetchall():
        cand_lower = r[1].lower()
        all_matched = True
        for dt in distinctive:
            if not re.search(r"\b" + re.escape(dt) + r"\b", cand_lower):
                all_matched = False
                break
        if all_matched and r[1]:
            q_norm_words = set(re.findall(r"[a-zA-Z0-9]+", clean_q_term if clean_q_term else clean_target.lower()))
            c_norm_words = set(re.findall(r"[a-zA-Z0-9]+", clean_corporate_term(r[1]).lower()))
            if len(single_letters) >= 2:
                q_norm_words.add("".join(single_letters))
            cand_single = "".join([w for w in re.findall(r"[a-zA-Z0-9]+", r[1].lower()) if len(w) == 1])
            if len(cand_single) >= 2:
                c_norm_words.add(cand_single)

            overlap = q_norm_words & c_norm_words
            if q_norm_words and (len(overlap) / len(q_norm_words)) >= 0.5:
                return _row_to_lead_dict(r, col_names)

    # 5. Clean fallback for single-word queries without spaces (e.g. 'Sunpharma')
    clean_alnum = re.sub(r"[^a-zA-Z0-9]", "", clean_target.lower())
    if len(clean_alnum) >= 4 and len(tokens) <= 2:
        sql_clean = f"""
            SELECT {select_cols}
            FROM '{src}'
            WHERE replace(lower(company_name), ' ', '') LIKE ?
            ORDER BY total_shipments DESC, total_value_usd DESC
            LIMIT 10
        """
        cursor = conn.execute(sql_clean, [f"%{clean_alnum}%"])
        col_names = _cursor_col_names(cursor)
        for r in cursor.fetchall():
            if not r[1]:
                continue
            cand_alnum = re.sub(r"[^a-zA-Z0-9]", "", clean_corporate_term(r[1]).lower())
            if clean_alnum in cand_alnum:
                return _row_to_lead_dict(r, col_names)

    # 6. Single-token typo fallback (e.g. 'Annovis' -> 'ANOVIS INDUSTRIAL FARMACEUTICA')
    if len(clean_target) >= 5 and len(tokens) == 1:
        sql_fuzzy = f"""
            SELECT {select_cols}, jaro_winkler_similarity(lower(split_part(trim(company_name), ' ', 1)), lower(?)) AS sim
            FROM '{src}'
            WHERE company_name IS NOT NULL
              AND jaro_winkler_similarity(lower(split_part(trim(company_name), ' ', 1)), lower(?)) >= 0.94
            ORDER BY sim DESC, total_shipments DESC, total_value_usd DESC
            LIMIT 1
        """
        cursor = conn.execute(sql_fuzzy, [clean_target, clean_target])
        row = cursor.fetchone()
        if row:
            col_names = _cursor_col_names(cursor)
            return _row_to_lead_dict(row[:-1], col_names[:-1] if col_names else None)

    return None

def _apollo_row_to_lead_dict(r: tuple) -> dict[str, Any]:
    org_id, name, domain, _website, phone, emp_count, rev_usd, _founded, ind, specs, city, state, country, pin = r
    rev_val = _safe_nonneg_float(rev_usd)
    emp_val = _safe_nonneg_int(emp_count)
    trade_lanes = f"{city or ''}, {country or 'Global'} → International Gateways".strip(", ")
    
    return {
        "id": org_id,
        "company_name": name,
        "tax_id": f"APOLLO-{org_id[:8].upper()}",
        "transport_mode": "Multimodal (Air & Ocean)",
        "category": ind or "Commercial Shipper",
        "subcategory": specs or ind or "Industrial & Commercial Trade",
        "city": city or "Global Operations",
        "address": f"{city or ''}, {state or ''}, {country or ''}".strip(", "),
        "pin_code": pin or "",
        "email": f"info@{domain}" if domain else "",
        "phone": phone or "",
        "total_shipments": 0,
        "total_value_usd": rev_val,
        "trade_lanes": trade_lanes,
        "top_hs_codes": "",
        "directors": "",
        "domain": domain or "",
        "employee_count": emp_val,
        "revenue_usd": rev_val,
        "country": country or "International",
        "source": "apollo",
    }

def _find_apollo_lead(conn: Any, search_target: str) -> dict[str, Any] | None:
    """Look up an Apollo organization by exact name, domain, or verified normalized name."""
    clean_target = search_target.strip()
    if not clean_target:
        return None

    apollo_src = _get_apollo_leads_source()

    # 1. Exact Name
    sql_exact = f"""
        SELECT organization_id, organization_name, domain, website_url, phone,
               employee_count, revenue_usd, founded_year, industry, specialties,
               hq_city, hq_state, hq_country, hq_postal_code
        FROM '{apollo_src}'
        WHERE lower(trim(organization_name)) = lower(trim(?))
        ORDER BY COALESCE(employee_count, 0) DESC, COALESCE(revenue_usd, 0) DESC
        LIMIT 1
    """
    row = conn.execute(sql_exact, [clean_target]).fetchone()
    if row:
        return _apollo_row_to_lead_dict(row)

    # 2. Exact Domain (e.g. emotrans.com or www.emotrans.com)
    clean_dom = re.sub(r"^https?://", "", clean_target.lower()).strip(" /")
    if "." in clean_dom and " " not in clean_dom:
        sql_dom = f"""
            SELECT organization_id, organization_name, domain, website_url, phone,
                   employee_count, revenue_usd, founded_year, industry, specialties,
                   hq_city, hq_state, hq_country, hq_postal_code
            FROM '{apollo_src}'
            WHERE lower(domain) = ? OR lower(domain) = ?
            ORDER BY COALESCE(employee_count, 0) DESC, COALESCE(revenue_usd, 0) DESC
            LIMIT 1
        """
        row = conn.execute(sql_dom, [clean_dom, f"www.{clean_dom}"]).fetchone()
        if row:
            return _apollo_row_to_lead_dict(row)

    # 3. Normalized Name Match
    clean_q_term = clean_corporate_term(clean_target)
    if clean_q_term and len(clean_q_term) >= 3:
        sql_cand = f"""
            SELECT organization_id, organization_name, domain, website_url, phone,
                   employee_count, revenue_usd, founded_year, industry, specialties,
                   hq_city, hq_state, hq_country, hq_postal_code
            FROM '{apollo_src}'
            WHERE organization_name ILIKE ?
            ORDER BY COALESCE(employee_count, 0) DESC, COALESCE(revenue_usd, 0) DESC
            LIMIT 20
        """
        rows = conn.execute(sql_cand, [f"%{clean_q_term}%"]).fetchall()
        for r in rows:
            if r[1] and clean_corporate_term(r[1]) == clean_q_term:
                return _apollo_row_to_lead_dict(r)

    # 4. Prefix match (e.g. organization name begins with the search target as a whole word)
    if len(clean_target) >= 4:
        sql_prefix = f"""
            SELECT organization_id, organization_name, domain, website_url, phone,
                   employee_count, revenue_usd, founded_year, industry, specialties,
                   hq_city, hq_state, hq_country, hq_postal_code
            FROM '{apollo_src}'
            WHERE organization_name ILIKE ?
            ORDER BY COALESCE(employee_count, 0) DESC, COALESCE(revenue_usd, 0) DESC
            LIMIT 10
        """
        rows = conn.execute(sql_prefix, [f"{clean_target}%"]).fetchall()
        for r in rows:
            cand_name = r[1]
            if re.match(r"^" + re.escape(clean_target) + r"[\s,\-\(\)\.]", cand_name, re.IGNORECASE):
                return _apollo_row_to_lead_dict(r)

    return None

def _find_datamyne_by_id(
    conn: Any,
    src: str,
    lead_id: str,
    source_label: str,
    default_country: str,
    force_country: bool = False,
) -> dict[str, Any] | None:
    cols = _get_parquet_columns(conn, src)
    select_cols = _datamyne_select_clause(cols)
    sql = f"SELECT {select_cols} FROM '{src}' WHERE id = ? LIMIT 1"
    lead = _fetch_datamyne_row_dict(conn, sql, [lead_id])
    if not lead:
        return None
    lead["source"] = source_label
    lead["country"] = default_country if force_country else (lead.get("country") or default_country)
    return lead


def _query_datamyne_source(
    conn: Any,
    src: str,
    search_target: str,
    source_label: str,
    default_country: str,
    force_country: bool = False,
) -> dict[str, Any] | None:
    lead = _query_datamyne_parquet(conn, src, search_target)
    if not lead:
        return None
    lead["source"] = source_label
    lead["country"] = default_country if force_country else (lead.get("country") or default_country)
    return lead


def _find_lead(
    query: str,
    lead_id: str | None = None,
    source: str | None = None,
) -> dict[str, Any] | None:
    """Look up a lead across Hot Leads, DataMyne (India), Brazil, Turkey, and Apollo by ID or company name.
    Strictly enforces source isolation when source is specified.
    """
    clean_id = (lead_id or "").strip()
    clean_q = (query or "").strip()
    norm_source = (source or "").strip().lower().replace("-", "_").replace(" ", "_")
    conn = None

    try:
        conn = _get_duckdb_cursor()
        # A. Targeted ID Lookup
        # 1. Hot Leads ID check
        if norm_source == "hot_leads" or (not norm_source and clean_id.startswith("hot-")):
            lead = _find_hot_lead(conn, clean_q, clean_id)
            if lead or norm_source == "hot_leads":
                return lead

        # 2. Apollo ID check
        if (clean_id and norm_source == "apollo") or (
            not norm_source and clean_id and len(clean_id) == 24 and re.match(r"^[0-9a-f]{24}$", clean_id)
        ):
            apollo_src = _get_apollo_leads_source()
            sql = f"""
                SELECT organization_id, organization_name, domain, website_url, phone,
                       employee_count, revenue_usd, founded_year, industry, specialties,
                       hq_city, hq_state, hq_country, hq_postal_code
                FROM '{apollo_src}'
                WHERE organization_id = ?
                LIMIT 1
            """
            row = conn.execute(sql, [clean_id]).fetchone()
            if row:
                return _apollo_row_to_lead_dict(row)
            if norm_source == "apollo":
                return None

        # 3. Brazil DataMyne ID check (with unified datamyne fallback if standalone Brazil parquet is absent)
        if clean_id and (norm_source == "datamyne_brazil" or (not norm_source and clean_id.startswith("dm-bra-"))):
            brazil_src = _get_datamyne_brazil_source()
            if _can_read_parquet_source(conn, brazil_src):
                d = _find_datamyne_by_id(
                    conn, brazil_src, clean_id, "datamyne_brazil", "Brazil", force_country=True
                )
                if d:
                    return d
            if clean_id.startswith("dm-bra-"):
                d = _find_datamyne_by_id(
                    conn, _get_datamyne_source(), clean_id, "datamyne_brazil", "Brazil", force_country=True
                )
                if d:
                    return d
            if norm_source == "datamyne_brazil":
                return None

        # 4. Turkey DataMyne ID check (must precede generic dm- India check)
        if clean_id and (norm_source == "datamyne_turkey" or (not norm_source and clean_id.startswith("dm-tur-"))):
            turkey_src = _get_datamyne_turkey_source()
            if _can_read_parquet_source(conn, turkey_src):
                d = _find_datamyne_by_id(conn, turkey_src, clean_id, "datamyne_turkey", "Turkey")
                if d:
                    return d
            if norm_source == "datamyne_turkey":
                return None

        # 5. India DataMyne ID check
        if clean_id and (norm_source in ("datamyne", "datamyne_india") or (not norm_source and clean_id.startswith("dm-"))):
            d = _find_datamyne_by_id(conn, _get_datamyne_source(), clean_id, "datamyne", "India")
            if d:
                return d
            if norm_source in ("datamyne", "datamyne_india"):
                return None

        # B. Company Name / Query Matching
        search_target = clean_q or clean_id
        if not search_target:
            return None

        # If source is explicitly specified, query ONLY that source (Strict Isolation)
        if norm_source == "hot_leads":
            return _find_hot_lead(conn, search_target, clean_id)

        if norm_source == "apollo":
            return _find_apollo_lead(conn, search_target)

        if norm_source == "datamyne_brazil":
            return _query_datamyne_source(
                conn, _get_datamyne_brazil_source(), search_target, "datamyne_brazil", "Brazil", force_country=True
            )

        if norm_source == "datamyne_turkey":
            turkey_src = _get_datamyne_turkey_source()
            if _can_read_parquet_source(conn, turkey_src):
                return _query_datamyne_source(conn, turkey_src, search_target, "datamyne_turkey", "Turkey")
            return None

        if norm_source in ("datamyne", "datamyne_india"):
            return _query_datamyne_source(conn, _get_datamyne_source(), search_target, "datamyne", "India")

        # Fallback cascade when source is NOT specified: Hot Leads -> DataMyne India -> Brazil -> Turkey -> Apollo
        lead = _find_hot_lead(conn, search_target, clean_id)
        if lead:
            return lead

        lead = _query_datamyne_source(conn, _get_datamyne_source(), search_target, "datamyne", "India")
        if lead:
            return lead

        lead = _query_datamyne_source(
            conn, _get_datamyne_brazil_source(), search_target, "datamyne_brazil", "Brazil", force_country=True
        )
        if lead:
            return lead

        turkey_src = _get_datamyne_turkey_source()
        if _can_read_parquet_source(conn, turkey_src):
            lead = _query_datamyne_source(conn, turkey_src, search_target, "datamyne_turkey", "Turkey")
            if lead:
                return lead

        lead = _find_apollo_lead(conn, search_target)
        if lead:
            return lead

        return None
    except Exception as exc:
        logger.warning("Error searching lead for query='%s', lead_id='%s', source='%s': %s", query, lead_id, source, exc)
        return None
    finally:
        _close_quietly(conn)

def _find_datamyne_lead(query: str) -> dict[str, Any] | None:
    """Look up a lead by ID or flexible company name matching (DataMyne India priority for backward compat)."""
    return _find_lead(query=query, source="datamyne")

def _row_to_lead_dict(r: Any, columns: list[str] | None = None) -> dict[str, Any]:
    if columns:
        row_map = dict(zip(columns, r))
    else:
        col_names = list(_BASE_DATAMYNE_COLS) + list(_OPTIONAL_DATAMYNE_COLS)
        row_map = dict(zip(col_names[:len(r)], r))

    country_raw = row_map.get("country")
    country_val = str(country_raw).strip() if country_raw else ""
    default_city = (
        "Istanbul" if country_val.lower() == "turkey"
        else "São Paulo" if country_val.lower() == "brazil"
        else "Mumbai"
    )
    total_shipments = row_map.get("total_shipments")
    total_value = row_map.get("total_value_usd")
    weight = row_map.get("total_weight_kg")

    d: dict[str, Any] = {
        "id": row_map.get("id"),
        "company_name": row_map.get("company_name"),
        "tax_id": row_map.get("tax_id"),
        "transport_mode": row_map.get("transport_mode") or "Air",
        "category": row_map.get("category") or "General Cargo",
        "subcategory": row_map.get("subcategory") or "Commercial Cargo",
        "city": row_map.get("city") or default_city,
        "address": row_map.get("address") or "",
        "pin_code": row_map.get("pin_code") or "",
        "email": row_map.get("email") or "",
        "phone": row_map.get("phone") or "",
        "total_shipments": _safe_nonneg_int(total_shipments),
        "total_value_usd": _safe_nonneg_float(total_value),
        "trade_lanes": row_map.get("trade_lanes") or "Global Corridors",
        "top_hs_codes": row_map.get("top_hs_codes") or "",
        "directors": row_map.get("directors") or "",
    }
    if country_val:
        d["country"] = country_val
    website_raw = str(row_map.get("website") or "").strip()
    if website_raw and website_raw.lower() not in {"n/a", "na", "nan", "none", "-", "null"}:
        d["website"] = website_raw
    if weight is not None:
        d["total_weight_kg"] = _safe_nonneg_float(weight)
    partners_val = row_map.get("linked_partners")
    if partners_val:
        d["linked_partners"] = str(partners_val).strip()
    role_val = row_map.get("role")
    if role_val:
        d["role"] = str(role_val).strip()
    activity_val = str(row_map.get("latest_activity_date") or "").strip()
    if activity_val and activity_val.lower() not in {"n/a", "na", "nan", "none", "-", "null"}:
        d["latest_activity_date"] = activity_val
    return d


def _normalize_approach_key_part(value: str) -> str:
    """Normalize company name for exact approach-log matching (punctuation/whitespace collapsed)."""
    return re.sub(r"[^a-z0-9]+", " ", (value or "").lower()).strip()


def _find_historical_approach_feedback(
    lead_id: str | None = None,
    company_name: str | None = None,
) -> SalesFeedback:
    """Pre-populates Section 5 with the latest recorded approach notes if available."""
    try:
        from src.api.approach_routes import load_approach_data
        data = load_approach_data()
        entities = data.get("entities", {})

        clean_lead_id = (lead_id or "").strip().lower()
        clean_company = (company_name or "").strip().lower()
        norm_company = _normalize_approach_key_part(company_name or "")

        target_keys = []
        if lead_id:
            target_keys.append(f"datamyne:{lead_id}")
            target_keys.append(f"datamyne_brazil:{lead_id}")
            target_keys.append(f"datamyne_turkey:{lead_id}")
            target_keys.append(f"apollo:{lead_id}")
            target_keys.append(f"hot_leads:{lead_id}")
            target_keys.append(lead_id)
        if clean_company:
            target_keys.append(f"datamyne:{clean_company}")
            target_keys.append(f"datamyne_brazil:{clean_company}")
            target_keys.append(f"datamyne_turkey:{clean_company}")
            target_keys.append(f"apollo:{clean_company}")
            target_keys.append(f"hot_leads:{clean_company}")

        found_logs: list[dict[str, Any]] = []
        for k in target_keys:
            if k in entities and entities[k].get("logs"):
                found_logs = entities[k]["logs"]
                break

        if not found_logs and (clean_lead_id or norm_company):
            for ek, ev in entities.items():
                logs = ev.get("logs") if isinstance(ev, dict) else None
                if not logs:
                    continue
                suffix = ek.split(":", 1)[1].strip() if ":" in ek else ek.strip()
                ev_entity_id = str(ev.get("entity_id") or "").strip().lower()
                if clean_lead_id and (suffix.lower() == clean_lead_id or ev_entity_id == clean_lead_id):
                    found_logs = logs
                    break
                if norm_company:
                    if _normalize_approach_key_part(suffix) == norm_company:
                        found_logs = logs
                        break
                    ev_company = str(ev.get("company_name") or "").strip()
                    if ev_company and _normalize_approach_key_part(ev_company) == norm_company:
                        found_logs = logs
                        break

        if found_logs:
            latest = found_logs[-1]
            note = str(latest.get("note", "") or "").strip()
            user = str(latest.get("user_name") or latest.get("salesperson_name") or "Sales Coordinator")
            action = str(latest.get("action", "Log Update") or "Log Update")
            follow_up = str(latest.get("next_follow_up", "") or "")

            takeaways = f"{note}\n[Prior log: {action} by {user}]" if note else ""
            return SalesFeedback(
                meeting_takeaways=_clip(takeaways, 4000),
                next_action_followup=_clip(follow_up, 500),
            )
    except Exception as exc:
        logger.debug("Historical approach feedback lookup failed: %s", exc)

    return SalesFeedback()


def _build_unlisted_sme_report(
    company_name: str,
    prepared_for: str = "Commercial Sales Division",
    prepared_by: str = "Jet Freight Sales Team",
    date_str: str | None = None,
    today_str: str | None = None,
    include_lookups: bool = True,
) -> ClientReportData:
    """Fallback draft briefing for SMEs without primary DataMyne customs records."""
    effective_date = date_str or today_str or datetime.now().strftime("%d-%m-%Y")
    contacts: list[ContactItem] = []
    feedback = SalesFeedback()
    if include_lookups:
        try:
            contacts = _find_apollo_contacts(company_name, limit=10)
        except Exception as exc:
            logger.warning("Unlisted SME contact lookup skipped for '%s': %s", company_name, exc)
        try:
            feedback = _find_historical_approach_feedback(None, company_name)
        except Exception as exc:
            logger.warning("Unlisted SME feedback lookup skipped for '%s': %s", company_name, exc)
    return ClientReportData(
        lead_id=None,
        header=ReportHeader(
            company_name=_clip(company_name.strip() or "Prospect Enterprise", 250),
            subtitle="Commercial Merchant Exporter (Unpublished SME)",
            prepared_for=_clip(prepared_for, 150),
            prepared_by=_clip(prepared_by, 150),
            date=effective_date[:50],
        ),
        section_1_background=CompanyBackground(
            what_they_do="Commercial exporter / merchant trader of general commodities and industrial goods",
            address="Commercial Operating Address (Unlisted in primary customs sample)",
            hq_facilities="Commercial Facilities → Gateways: Nearest Regional Airport / Seaport Hub",
            export_markets="Global emerging and regulated markets",
            scale_credibility="SME Exporter (Customs records unlisted in local primary sample)",
        ),
        section_2_trade_lane=TradeLaneCommodity(
            origin_destination="Regional Origin → Global Destination Hubs",
            commodity="Commercial Goods & Industrial Supplies",
            primary_mode="AIR / OCEAN (LCL/FCL)",
            special_handling="Standard Cargo Handling & Export Customs Clearance",
            total_shipments=0,
            total_value_usd=0.0,
            lading_port="Regional Gateway Hub",
        ),
        section_3_jfll_fit=JfllFit(
            cargo_strength="Multimodal air + ocean network covers their global trade lanes; licensed CHA for fast customs clearance; 150+ country partner network.",
            pitch_angle="Multimodal sea + express air · Licensed CHA customs broker · ISO 9001:2015 · Listed since 1986 (NSE/BSE: JETFREIGHT) · Dedicated account team",
        ),
        section_4_contacts=contacts,
        section_5_feedback=feedback,
    )


_CORRIDOR_SYNTHESIS_CONFIG: dict[str, dict[str, str]] = {
    "brazil": {
        "subtitle_suffix": "Brazil Customs Verified Account",
        "default_subcat": "",
        "default_city": "São Paulo",
        "country_label": "Brazil",
        "gateways": "Santos (SSZ) Sea / Guarulhos (GRU) Air",
        "lading_port": "BRSSZ (Santos Sea) / BRGRU (Guarulhos Air)",
        "pitch_angle": (
            "Multimodal Santos/GRU sea-air connectivity · Full-container & LCL consolidation · Licensed customs broker · "
            "Listed since 1986 (NSE/BSE: JETFREIGHT) · Dedicated Latin America trade desk"
        ),
    },
    "turkey": {
        "subtitle_suffix": "India–Turkey Corridor Verified Account",
        "default_subcat": "Commercial Trade",
        "default_city": "Istanbul",
        "country_label": "Turkey",
        "gateways": "Istanbul (IST / Ambarlı) · Antalya (AYT) · Izmir (ADB)",
        "lading_port": "TRIST (Istanbul Air/Ambarlı Sea) / TRAYT (Antalya) / INBOM4 (Mumbai)",
        "pitch_angle": (
            "Direct BOM/DEL ↔ IST/AYT/ADB air connectivity · Mersin & Ambarlı ↔ JNPT LCL/FCL ocean freight · "
            "Licensed CHA customs brokerage · ISO 9001:2015 · Listed since 1986 (NSE/BSE: JETFREIGHT) · Dedicated Eurasia corridor desk"
        ),
    },
}


def _is_turkey_lead(lead: dict[str, Any]) -> bool:
    """Return True only for Turkish corridor entities, never for Indian exporters in datamyne_turkey."""
    country = str(lead.get("country") or "").strip()
    if country:
        return country.lower() == "turkey"
    return lead.get("source") == "datamyne_turkey"


def _is_brazil_lead(lead: dict[str, Any]) -> bool:
    country = str(lead.get("country") or "").strip()
    if country:
        return country.lower() == "brazil"
    return lead.get("source") == "datamyne_brazil"


def _get_corridor_key(lead: dict[str, Any]) -> str | None:
    if _is_brazil_lead(lead):
        return "brazil"
    if _is_turkey_lead(lead):
        return "turkey"
    return None


def _build_turkey_scale_credibility(lead: dict[str, Any]) -> str:
    tax_id = lead.get("tax_id") or ""
    total_val = float(lead.get("total_value_usd") or 0.0)
    total_ships = int(lead.get("total_shipments") or 0)
    weight_kg = float(lead.get("total_weight_kg") or 0.0)
    linked_partners = str(lead.get("linked_partners") or "").strip()

    scale_parts = [
        f"Verified India–Turkey Trade Entity (ID: {tax_id})"
        if tax_id
        else "Verified India–Turkey Trade Entity"
    ]
    if total_val > 0 and total_ships > 0:
        scale_parts.append(f"Recorded Trade Turnover: ${total_val:,.2f} USD ({total_ships} shipments)")
        if weight_kg > 0:
            scale_parts.append(f"Gross Weight: {weight_kg:,.1f} kg")
    elif total_val > 0:
        scale_parts.append(f"Recorded Trade Turnover: ${total_val:,.2f} USD")
        if weight_kg > 0:
            scale_parts.append(f"Gross Weight: {weight_kg:,.1f} kg")
    elif total_ships > 0 or weight_kg > 0:
        vol_metrics = " · ".join(
            part
            for part in (
                f"{total_ships} shipments" if total_ships > 0 else "",
                f"{weight_kg:,.1f} kg" if weight_kg > 0 else "",
            )
            if part
        )
        scale_parts.append(f"Verified India–Turkey Trade Volume: {vol_metrics}")
    else:
        scale_parts.append("Verified India–Turkey Bilateral Corridor Manifest Record")

    if linked_partners:
        scale_parts.append(f"Linked Partners: {linked_partners}")
    return "; ".join(scale_parts)


def _synthesize_corridor_background(lead: dict[str, Any], corridor: str) -> CompanyBackground:
    cfg = _CORRIDOR_SYNTHESIS_CONFIG[corridor]
    subcat = lead.get("subcategory") or lead.get("category") or (cfg["default_subcat"] or "Commercial Cargo")
    if corridor == "brazil":
        subcat = lead["subcategory"]
    hs_snippet = f" (Top HS: {lead['top_hs_codes']})" if lead.get("top_hs_codes") else ""
    clean_addr = (lead.get("address") or "").replace("*", " ").strip(", ")
    city = (lead.get("city") or cfg["default_city"]).strip()
    pin_code = str(lead.get("pin_code") or "").strip()
    country_label = cfg["country_label"]
    city_with_country = city if country_label.lower() in city.lower() else f"{city}, {country_label}"
    full_address = clean_addr or city_with_country
    if pin_code and pin_code not in full_address:
        full_address = f"{full_address}, {pin_code}"
    website_snippet = f" · Web: {lead['website']}" if lead.get("website") else ""
    hq_facilities = f"HQ: {city_with_country} · Gateways: {cfg['gateways']}{website_snippet}"

    if corridor == "brazil":
        role_raw = str(lead.get("role") or "").strip().lower()
        role_phrase = (
            "Brazilian importer"
            if role_raw == "importer"
            else "Brazilian exporter"
            if role_raw == "exporter"
            else "Manufacturer-exporter"
        )
        what_they_do = f"{role_phrase} of {subcat}{hs_snippet} (Brazil Customs Record)"
        export_markets = f"Active corridors: {lead['trade_lanes']} (Brazil ↔ International)"
        tax_id = str(lead.get("tax_id") or "").strip()
        shipper_badge = f"Verified Latin America Shipper (Tax ID: {tax_id})" if tax_id else "Verified Latin America Shipper"
        scale_cred = (
            f"{shipper_badge}; "
            f"Customs Export Turnover: ${lead['total_value_usd']:,.2f} USD ({lead['total_shipments']} shipments)"
        )
    else:
        role_raw = str(lead.get("role") or "").strip().lower()
        role_phrase = (
            "Turkish importer"
            if role_raw == "importer"
            else "Turkish exporter"
            if role_raw == "exporter"
            else "International exporter/importer"
        )
        what_they_do = (
            f"{role_phrase} of {subcat}{hs_snippet} operating on the India–Turkey trade corridor"
        )
        trade_lanes = lead.get("trade_lanes") or "India ↔ Turkey"
        export_markets = f"Active corridors: {trade_lanes} (India ↔ Turkey)"
        scale_cred = _build_turkey_scale_credibility(lead)

    return CompanyBackground(
        what_they_do=_clip(what_they_do, 2000),
        address=_clip(full_address, 1000),
        hq_facilities=_clip(hq_facilities, 1000),
        export_markets=_clip(export_markets, 1000),
        scale_credibility=_clip(scale_cred, 1000),
    )


def _synthesize_subtitle(lead: dict[str, Any]) -> str:
    if lead.get("source") == "hot_leads":
        turnover_inr = lead.get("turnover_inr") or 0
        crm = lead.get("crm_status") or "Prospect"
        if turnover_inr > 0:
            cr = turnover_inr / 10000000.0
            return f"₹{cr:,.1f} Cr GST Turnover · {crm} · Tax Audit Verified"
        return f"{crm} · Tax Audit Cross-Referenced Enterprise"
    if lead.get("source") == "apollo":
        cat = lead.get("category", "")
        return f"{cat.title() if cat else 'Commercial'} · Verified International Account"

    corridor = _get_corridor_key(lead)
    if corridor:
        cfg = _CORRIDOR_SYNTHESIS_CONFIG[corridor]
        subcat = (
            lead.get("subcategory", "")
            if corridor == "brazil"
            else (lead.get("subcategory") or lead.get("category") or cfg["default_subcat"])
        )
        return f"{subcat} · {cfg['subtitle_suffix']}"

    subcat = lead["subcategory"]
    cat = lead["category"]
    if "Chemical" in cat or "API" in subcat or "Organic" in subcat:
        return (
            "API, intermediate & fine-chemical export house"
            if "Exports" in lead["company_name"]
            else "API & advanced-intermediate manufacturer–exporter"
        )
    if "Pharma" in cat or "Formulation" in subcat:
        return "Pharmaceutical & healthcare formulations manufacturer–exporter"
    if "Perishable" in cat:
        return "Fresh produce & perishables exporter (cold-chain specialized)"
    return f"{subcat} Manufacturer–Exporter"


def _synthesize_company_background(lead: dict[str, Any]) -> CompanyBackground:
    if lead.get("source") == "hot_leads":
        turnover_inr = lead.get("turnover_inr") or 0
        cr_val = turnover_inr / 10000000.0
        crm = lead.get("crm_status") or "Prospect"
        rep = lead.get("sales_rep") or "Commercial Sales Division"
        subcat = lead.get("subcategory") or "GST Audited Commercial Account"

        what_they_do = f"High-volume commercial enterprise ({subcat}) cross-referenced from GST tax filings."
        full_address = f"Registered GST Entity · {lead.get('city', 'India')} · GSTIN: {lead['tax_id']}"
        hq_facilities = f"HQ: {lead.get('city', 'India')} · Gateways: {lead.get('gateway', 'Regional Gateway Hub')} · Domain: {lead.get('domain') or 'Direct Filing'}"
        export_markets = f"Active trade corridors: {lead.get('trade_lanes') or 'Pan-India Domestic & International Freight'}"
        scale_cred = (
            f"GST Tax Audit Verified (GSTIN: {lead['tax_id']}); "
            f"Declared Taxable Turnover: ₹{cr_val:,.2f} Cr INR (~${lead['total_value_usd']:,.0f} USD); "
            f"CRM Status: {crm}; Assigned Sales Rep: {rep}"
        )
        return CompanyBackground(
            what_they_do=_clip(what_they_do, 2000),
            address=_clip(full_address, 1000),
            hq_facilities=_clip(hq_facilities, 1000),
            export_markets=_clip(export_markets, 1000),
            scale_credibility=_clip(scale_cred, 1000),
        )

    if lead.get("source") == "apollo":
        what_they_do = f"International commercial enterprise operating in {lead['category']} ({lead['subcategory']})"
        loc_str = lead.get("address") or lead.get("city") or lead.get("country") or "International"
        hq_facilities = f"Global HQ: {loc_str} · Corporate Domain: {lead.get('domain') or 'N/A'}"
        export_markets = f"Cross-border trade and international freight lanes ({lead.get('country', 'Global')})"
        rev_str = f"${lead['total_value_usd']:,.0f} USD" if lead['total_value_usd'] else "Private / Undisclosed"
        emp_val = lead.get('employee_count') or 0
        emp_str = f"{emp_val:,} employees" if emp_val else "Enterprise"
        scale_cred = f"Apollo Verified Account (Org ID: {lead['id']}); Estimated Scale: {rev_str}; Workforce: {emp_str}"
        return CompanyBackground(
            what_they_do=_clip(what_they_do, 2000),
            address=_clip(lead.get("address") or loc_str, 1000),
            hq_facilities=_clip(hq_facilities, 1000),
            export_markets=_clip(export_markets, 1000),
            scale_credibility=_clip(scale_cred, 1000),
        )

    corridor = _get_corridor_key(lead)
    if corridor:
        return _synthesize_corridor_background(lead, corridor)

    subcat = lead["subcategory"]
    hs_snippet = f" (Top HS: {lead['top_hs_codes']})" if lead["top_hs_codes"] else ""
    what_they_do = f"Manufacturer-exporter of {subcat} & fine materials{hs_snippet}"

    clean_addr = lead["address"].replace("*", " ").strip(", ")
    addr_tokens = [clean_addr] if clean_addr else []
    if lead["city"] and (not clean_addr or lead["city"].lower() not in clean_addr.lower()):
        addr_tokens.append(lead["city"])
    if lead["pin_code"]:
        addr_tokens.append(f"PIN: {lead['pin_code']}")
    full_address = ", ".join(addr_tokens) if addr_tokens else (f"{lead['city']}, India" if lead["city"] else "Registered Corporate Office")

    hq_facilities = f"HQ: {lead['city']} · Address: {clean_addr}"
    if lead["pin_code"]:
        hq_facilities += f" (PIN: {lead['pin_code']})"
    if lead.get("website"):
        hq_facilities += f" · Web: {lead['website']}"
    hq_facilities += " → Gateways: Mumbai (BOM) air; Nhava Sheva (JNPT) sea"

    export_markets = f"Active customs corridors: {lead['trade_lanes']} (Global distribution)"

    tax_id = str(lead.get("tax_id") or "").strip()
    exporter_badge = f"Verified Exporter (IEC: {tax_id})" if tax_id else "Verified Exporter"
    total_val = _safe_nonneg_float(lead.get("total_value_usd"))
    total_ships = _safe_nonneg_int(lead.get("total_shipments"))
    weight_kg = _safe_nonneg_float(lead.get("total_weight_kg"))
    if total_val > 0 or total_ships > 0:
        volume_summary = f"Declared Export Turnover: ${total_val:,.2f} USD ({total_ships} shipments)"
        if weight_kg > 0:
            volume_summary += f"; Gross Weight: {weight_kg:,.1f} kg"
    elif weight_kg > 0:
        volume_summary = f"Recorded Trade Volume: {weight_kg:,.1f} kg"
    else:
        volume_summary = f"Declared Export Turnover: ${total_val:,.2f} USD ({total_ships} shipments)"

    scale_parts = [exporter_badge, volume_summary]
    linked_partners = str(lead.get("linked_partners") or "").strip()
    if linked_partners:
        scale_parts.append(f"Linked Partners: {linked_partners}")
    if lead["directors"]:
        d_preview = lead["directors"].split("PHONE")[0].replace("1.  :  ", "").strip()[:60]
        scale_parts.append(f"Management: {d_preview}")
    scale_cred = "; ".join(scale_parts)

    return CompanyBackground(
        what_they_do=_clip(what_they_do, 2000),
        address=_clip(full_address, 1000),
        hq_facilities=_clip(hq_facilities, 1000),
        export_markets=_clip(export_markets, 1000),
        scale_credibility=_clip(scale_cred, 1000),
    )


def _synthesize_trade_lane(lead: dict[str, Any]) -> TradeLaneCommodity:
    if lead.get("source") == "hot_leads":
        origin_dest = f"{lead.get('city', 'Regional Hub')} → Pan-India Distribution & International Corridors"
        commodity = f"Commercial Freight — {lead.get('subcategory') or 'Tax Audited Cargo'}"
        primary_mode = "MULTIMODAL (Air Express & Ocean Freight)"
        special_handling = (
            "Complete freight forwarding & supply chain coordination · Express air cargo · "
            "Licensed CHA customs documentation & tax compliance"
        )
        return TradeLaneCommodity(
            origin_destination=_clip(origin_dest, 500),
            commodity=_clip(commodity, 1000),
            primary_mode=_clip(primary_mode, 100),
            special_handling=_clip(special_handling, 1000),
            total_shipments=0,
            total_value_usd=_safe_nonneg_float(lead.get("total_value_usd")),
            lading_port=_clip(lead.get("gateway", "INBOM4 (Mumbai Air) / INDEL4 (Delhi Air)"), 300),
        )

    if lead.get("source") == "apollo":
        origin_dest = f"{lead.get('country', 'International Hub')} → Global Corridors / India"
        commodity = f"{lead['category']} — {lead['subcategory']}"
        primary_mode = "MULTIMODAL (Air & Ocean Freight)"
        special_handling = "Global air freight consolidation · FCL/LCL ocean freight · Cross-border customs clearance"
        return TradeLaneCommodity(
            origin_destination=_clip(origin_dest, 500),
            commodity=_clip(commodity, 1000),
            primary_mode=_clip(primary_mode, 100),
            special_handling=_clip(special_handling, 1000),
            total_shipments=0,
            total_value_usd=_safe_nonneg_float(lead.get("total_value_usd")),
            lading_port="International Air / Ocean Hubs",
        )

    corridor = _get_corridor_key(lead)
    if corridor:
        cfg = _CORRIDOR_SYNTHESIS_CONFIG[corridor]
        latest_act = str(lead.get("latest_activity_date") or "").strip()
        latest_suffix = f" · latest {latest_act}" if latest_act else ""
        if corridor == "brazil":
            return TradeLaneCommodity(
                origin_destination=_clip(f"Brazil ({lead['city']}) → {lead['trade_lanes']}", 500),
                commodity=_clip(f"{lead['category']} — {lead['subcategory']}", 1000),
                primary_mode=_clip(f"{lead['transport_mode'].upper()} ({lead['total_shipments']} recorded customs shipments{latest_suffix})", 100),
                special_handling="International multimodal handling · Reefer/Containerized ocean · Air cargo clearance",
                total_shipments=_safe_nonneg_int(lead.get("total_shipments")),
                total_value_usd=_safe_nonneg_float(lead.get("total_value_usd")),
                lading_port=_clip(cfg["lading_port"], 300),
            )

        city = lead.get("city") or cfg["default_city"]
        cat = lead.get("category") or "General Cargo"
        subcat = lead.get("subcategory") or "Commercial Cargo"
        shipments = int(lead.get("total_shipments") or 0)
        mode = (lead.get("transport_mode") or "MULTIMODAL").upper()
        cat_sub = f"{cat} {subcat}".lower()
        if "pharma" in cat_sub or "chem" in cat_sub:
            special_handling = (
                "IATA DG / IMO Chemical & Pharma Cold-Chain (2–8°C / 15–25°C) · "
                "Regulated Eurasia Customs Documentation"
            )
        elif any(k in cat_sub for k in ("agri", "perish", "food", "fruit", "veg", "produce")):
            special_handling = (
                "Agricultural & Cold-Chain Reefer Handling · Phytosanitary & "
                "Perishables Tarmac Clearance · Pre-Cooling Coordination"
            )
        else:
            special_handling = (
                "Industrial & Commercial Multimodal Handling · Containerized FCL/LCL Ocean & "
                "Express Air · India–Turkey Customs Brokerage"
            )
        city_short = re.sub(r",\s*Turkey$", "", str(city), flags=re.IGNORECASE).strip() or "Istanbul"
        return TradeLaneCommodity(
            origin_destination=_clip(f"Turkey ({city_short}) ↔ India", 500),
            commodity=_clip(f"{cat} — {subcat}", 1000),
            primary_mode=_clip(
                f"{mode} ({shipments} recorded shipments)"
                if shipments > 0
                else f"{mode} (India–Turkey Bilateral Corridor)",
                100,
            ),
            special_handling=_clip(special_handling, 1000),
            total_shipments=_safe_nonneg_int(shipments),
            total_value_usd=_safe_nonneg_float(lead.get("total_value_usd")),
            lading_port=_clip(cfg["lading_port"], 300),
        )

    cat = lead["category"]
    subcat = lead["subcategory"]
    origin_dest = f"Mumbai (BOM / JNPT) → {lead['trade_lanes']}"
    commodity = f"{cat} — {subcat}"
    shipments = _safe_nonneg_int(lead.get("total_shipments"))
    weight_kg = _safe_nonneg_float(lead.get("total_weight_kg"))
    mode_upper = lead["transport_mode"].upper()
    if shipments > 0:
        primary_mode = f"{mode_upper} ({shipments} recorded customs shipments)"
    elif weight_kg > 0:
        primary_mode = f"{mode_upper} ({weight_kg:,.1f} kg recorded volume)"
    else:
        primary_mode = f"{mode_upper} ({shipments} recorded customs shipments)"

    is_pharma_chem = "Chemical" in cat or "Pharma" in cat
    if is_pharma_chem:
        special_handling = (
            "IATA DG / IMO Hazardous Chemical Handling · Temperature-Controlled Storage & Cold Chain (2-8°C / 15-25°C) · "
            "Regulated Market Customs Documentation"
        )
    elif "Perishable" in cat:
        special_handling = "Cold-chain reefer handling · Fast-track perishables tarmac clearance · Pre-cooling coordination"
    else:
        special_handling = "Standard export cargo handling · Licensed CHA export documentation"

    return TradeLaneCommodity(
        origin_destination=_clip(origin_dest, 500),
        commodity=_clip(commodity, 1000),
        primary_mode=_clip(primary_mode, 100),
        special_handling=_clip(special_handling, 1000),
        total_shipments=_safe_nonneg_int(lead.get("total_shipments")),
        total_value_usd=_safe_nonneg_float(lead.get("total_value_usd")),
        lading_port="INBOM4 (Mumbai Air) / INNSA1 (Nhava Sheva Sea)",
    )


def _synthesize_jfll_fit(lead: dict[str, Any]) -> JfllFit:
    if lead.get("source") == "hot_leads":
        turnover_inr = lead.get("turnover_inr") or 0
        cr_val = turnover_inr / 10000000.0
        crm = lead.get("crm_status") or "Prospect"
        rep = lead.get("sales_rep") or "Commercial Sales Division"
        cargo_strength = (
            f"Taxable commercial turnover of ₹{cr_val:,.2f} Cr INR reflects significant freight spend and cargo volume "
            "suitable for Jet Freight's end-to-end multimodal logistics, dedicated corporate account facilities, "
            "and licensed CHA customs clearance across 150+ international gateways."
        )
        pitch_angle = (
            f"Multimodal air + ocean network · Licensed CHA customs brokerage · ISO 9001:2015 · "
            f"Listed on NSE/BSE since 1986 (JETFREIGHT) · Assigned Sales Representative: {rep} · Status: {crm}"
        )
        return JfllFit(
            cargo_strength=_clip(cargo_strength, 2000),
            pitch_angle=_clip(pitch_angle, 2000),
        )

    if lead.get("source") == "apollo":
        cargo_strength = (
            f"International cargo profile across {lead['category']} aligns with Jet Freight's global forwarding network, "
            "150+ country partner network, and competitive scheduled air & ocean container contracts."
        )
        pitch_angle = (
            "Global multimodal air & ocean forwarding · Direct customs brokerage · "
            "Publicly listed logistics provider since 1986 (NSE/BSE: JETFREIGHT) · Dedicated multinational account support"
        )
        return JfllFit(
            cargo_strength=_clip(cargo_strength, 2000),
            pitch_angle=_clip(pitch_angle, 2000),
        )

    corridor = _get_corridor_key(lead)
    if corridor:
        cfg = _CORRIDOR_SYNTHESIS_CONFIG[corridor]
        if corridor == "brazil":
            cargo_strength = (
                f"Latin America trade volumes ({_safe_nonneg_int(lead.get('total_shipments'))} shipments, ${_safe_nonneg_float(lead.get('total_value_usd')):,.2f} USD) suit Jet Freight's "
                "multimodal network, South America-to-India/Middle East corridors, and specialized cross-border customs brokerage."
            )
        else:
            shipments = _safe_nonneg_int(lead.get("total_shipments"))
            val_usd = _safe_nonneg_float(lead.get("total_value_usd"))
            weight_kg = _safe_nonneg_float(lead.get("total_weight_kg"))
            subcat = lead.get("subcategory") or lead.get("category") or "commercial cargo"
            if val_usd > 0 and shipments > 0:
                vol_note = f"({shipments} shipments, ${val_usd:,.2f} USD)"
            elif weight_kg > 0 and shipments > 0:
                vol_note = f"({shipments} shipments, {weight_kg:,.1f} kg)"
            elif weight_kg > 0:
                vol_note = f"({weight_kg:,.1f} kg recorded volume)"
            elif shipments > 0:
                vol_note = f"({shipments} recorded shipments)"
            else:
                vol_note = "across the India–Turkey Eurasia corridor"

            cargo_strength = (
                f"Active {subcat} trade flows {vol_note} suit Jet Freight's India–Turkey Eurasia corridor capabilities, "
                "combining BOM/DEL ↔ IST/AYT/ADB scheduled air freight, Mersin/Ambarlı ↔ JNPT ocean LCL/FCL consolidation, "
                "and licensed two-way customs brokerage."
            )
        return JfllFit(
            cargo_strength=_clip(cargo_strength, 2000),
            pitch_angle=_clip(cfg["pitch_angle"], 2000),
        )

    cat = lead["category"]
    subcat = lead["subcategory"]
    is_pharma_chem = "Chemical" in cat or "Pharma" in cat
    shipments = _safe_nonneg_int(lead.get("total_shipments"))
    val_usd = _safe_nonneg_float(lead.get("total_value_usd"))
    weight_kg = _safe_nonneg_float(lead.get("total_weight_kg"))
    if shipments > 0 or val_usd > 0:
        vol_desc = f"{shipments} shipments, ${val_usd:,.2f} USD"
    elif weight_kg > 0:
        vol_desc = f"{weight_kg:,.1f} kg recorded volume"
    else:
        vol_desc = f"{shipments} shipments, ${val_usd:,.2f} USD"

    if is_pharma_chem:
        cargo_strength = (
            f"High-value {subcat} export flows ({vol_desc}) suit JFLL multimodal + IATA DG capability; "
            "licensed CHA for two-way chemical/pharma customs; temperature-controlled storage; 150+ country global network."
        )
        pitch_angle = (
            "IATA-accredited DG & pharma express air · Temperature-controlled/reefer cold chain · "
            "Licensed CHA two-way customs · ISO 9001:2015 · Listed since 1986 (NSE/BSE: JETFREIGHT) · Mumbai-local plant-to-gateway lane"
        )
    else:
        cargo_strength = (
            f"Export cargo volume ({vol_desc}) matches JFLL scheduled air capacity and multimodal sea freight; "
            "end-to-end customs brokerage and tracking across 150+ global destinations."
        )
        pitch_angle = (
            "Multimodal sea (JNPT) + express air (BOM) · Licensed CHA customs brokerage · ISO 9001:2015 · "
            "Listed since 1986 (NSE/BSE: JETFREIGHT) · Dedicated Mumbai operations desk"
        )

    return JfllFit(
        cargo_strength=_clip(cargo_strength, 2000),
        pitch_angle=_clip(pitch_angle, 2000),
    )


_APOLLO_S3_LOOKUP_BUDGET_SECONDS = 4.5


_APOLLO_S3_WALL_TIMEOUT_SECONDS = 8.0


def _build_apollo_contact_item(
    p_name: Any,
    title: Any,
    email: Any,
    linkedin: Any,
    sen: Any,
    is_log: Any = False,
) -> ContactItem:
    c_email = str(email or "").strip()
    c_linkedin = str(linkedin or "").strip()
    c_info = c_email or (c_linkedin if c_linkedin else "Apollo Verified")
    sen_tag = str(sen).title() if sen else ("Logistics Lead" if is_log else "Executive")
    notes = f"Apollo Verified ({sen_tag})"
    if c_linkedin and c_linkedin != c_info:
        notes += f" · {c_linkedin}"
    return _build_contact_item(
        name=p_name,
        designation=title or "Logistics Decision-Maker",
        phone="",
        email=c_email,
        contact_info=c_info,
        notes=notes,
    )


def _find_apollo_contacts_sync(
    company_name: str,
    org_id: str | None = None,
    limit: int = 10,
) -> list[ContactItem]:
    """Execute Apollo directory contact lookup on DuckDB (local Parquet or S3 HTTPFS)."""
    contacts: list[ContactItem] = []
    clean_name = (company_name or "").strip()
    if not clean_name and not org_id:
        return contacts

    started_at = time.monotonic()
    conn = None
    try:
        conn = _get_duckdb_cursor()
        seen_names: set[str] = set()
        cleaned_term = clean_corporate_term(clean_name) if clean_name else ""
        apollo_leads_src = _get_apollo_leads_source()
        apollo_contacts_src = _get_apollo_contacts_source()
        is_s3_profiled = apollo_contacts_src.startswith("s3://")

        def _within_s3_budget() -> bool:
            return not is_s3_profiled or (time.monotonic() - started_at) < _APOLLO_S3_LOOKUP_BUDGET_SECONDS

        # 1. Exact organization_id lookup if provided directly
        if org_id:
            try:
                sql_direct = f"""
                    SELECT c.person_name, c.job_title, c.email, c.linkedin_url, c.seniority, c.is_logistics_role
                    FROM '{apollo_contacts_src}' c
                    WHERE c.organization_id = ?
                    ORDER BY c.is_logistics_role DESC, c.is_decision_maker DESC, c.has_email DESC
                    LIMIT ?
                """
                rows = conn.execute(sql_direct, [org_id, limit]).fetchall()
                for r in rows:
                    p_name, title, email, linkedin, sen, is_log = r
                    norm_name = (p_name or "").strip().lower()
                    if not norm_name or norm_name in seen_names:
                        continue
                    seen_names.add(norm_name)
                    contacts.append(_build_apollo_contact_item(p_name, title, email, linkedin, sen, is_log))
            except Exception as exc:
                logger.debug("Apollo direct org contact lookup encountered: %s", exc)

        # Avoid scanning hundreds of MB over remote S3 if exact org_id already resolved contacts
        skip_broad_s3_scans = bool(org_id and is_s3_profiled and contacts)

        # 2. Profiled contacts via Apollo organization resolution by company name
        if len(contacts) < limit and clean_name and not skip_broad_s3_scans and _within_s3_budget():
            try:
                org_ids = resolve_company_ids_cached(clean_name, apollo_leads_src, prioritize=True)
                if not org_ids and cleaned_term and cleaned_term.lower() != clean_name.lower():
                    org_ids = resolve_company_ids_cached(cleaned_term, apollo_leads_src, prioritize=True)

                if org_ids:
                    # On remote S3, probe the primary parent entity first to avoid multi-rowgroup scans unless needed
                    org_batches = [list(org_ids[:1]), list(org_ids[1:4])] if is_s3_profiled else [list(org_ids[:15])]
                    for batch_ids in org_batches:
                        if not batch_ids or len(contacts) >= limit or not _within_s3_budget():
                            break
                        placeholders = ", ".join(["?"] * len(batch_ids))
                        sql = f"""
                            SELECT c.person_name, c.job_title, c.email, c.linkedin_url, c.seniority, c.is_logistics_role
                            FROM '{apollo_contacts_src}' c
                            WHERE c.organization_id IN ({placeholders})
                              AND (c.is_logistics_role = TRUE OR c.is_decision_maker = TRUE)
                            ORDER BY c.is_logistics_role DESC, c.is_decision_maker DESC, c.has_email DESC
                            LIMIT ?
                        """
                        rows = conn.execute(sql, batch_ids + [limit - len(contacts)]).fetchall()
                        for r in rows:
                            p_name, title, email, linkedin, sen, is_log = r
                            norm_name = (p_name or "").strip().lower()
                            if not norm_name or norm_name in seen_names:
                                continue
                            seen_names.add(norm_name)
                            contacts.append(_build_apollo_contact_item(p_name, title, email, linkedin, sen, is_log))
                        if is_s3_profiled and contacts:
                            break
            except Exception as exc:
                logger.debug("Apollo profiled contact lookup encountered: %s", exc)

        # 3. Unprofiled contacts by employer name if limit not reached (skip redundant S3 full scan when contacts already exist)
        if len(contacts) < limit and clean_name and not skip_broad_s3_scans:
            try:
                apollo_unprofiled_src = _get_apollo_unprofiled_source()
                is_s3_unprofiled = apollo_unprofiled_src.startswith("s3://")
                unprofiled_allowed = (not is_s3_unprofiled) or (
                    len(contacts) == 0 and (time.monotonic() - started_at) < _APOLLO_S3_LOOKUP_BUDGET_SECONDS
                )
                search_term = cleaned_term if cleaned_term else clean_name
                raw_kws = extract_company_search_keywords(search_term) if unprofiled_allowed else []
                kws = [w for w in raw_kws if w.lower() not in GENERIC_TERMS]
                if kws:
                    where_clause = " AND ".join(["employer_name ILIKE ?" for _ in kws])
                    sql2 = f"""
                        SELECT person_name, job_title, email, linkedin_url, seniority
                        FROM '{apollo_unprofiled_src}'
                        WHERE {where_clause}
                          AND (is_logistics_role = TRUE OR is_decision_maker = TRUE)
                        ORDER BY is_logistics_role DESC, is_decision_maker DESC, has_email DESC
                        LIMIT ?
                    """
                    rows2 = conn.execute(sql2, [f"%{w}%" for w in kws] + [limit - len(contacts)]).fetchall()
                    for r in rows2:
                        p_name, title, email, linkedin, sen = r
                        norm_name = (p_name or "").strip().lower()
                        if not norm_name or norm_name in seen_names:
                            continue
                        seen_names.add(norm_name)
                        contacts.append(_build_apollo_contact_item(p_name, title, email, linkedin, sen, is_log=True))
            except Exception as exc:
                logger.debug("Apollo unprofiled contact lookup encountered: %s", exc)
    except Exception as exc:
        logger.warning("Apollo contact lookup failed for '%s': %s", clean_name or org_id, exc)
    finally:
        _close_quietly(conn)

    return contacts


def _find_apollo_contacts(
    company_name: str,
    org_id: str | None = None,
    limit: int = 10,
) -> list[ContactItem]:
    """Search Apollo 15.5M contact directory with non-blocking timeout protection over remote S3."""
    try:
        is_remote_s3 = _get_apollo_contacts_source().startswith("s3://")
    except Exception:
        is_remote_s3 = False

    if not is_remote_s3:
        return _find_apollo_contacts_sync(company_name, org_id=org_id, limit=limit)

    executor = ThreadPoolExecutor(max_workers=1)
    future = executor.submit(_find_apollo_contacts_sync, company_name, org_id=org_id, limit=limit)
    try:
        return future.result(timeout=_APOLLO_S3_WALL_TIMEOUT_SECONDS)
    except FuturesTimeoutError:
        logger.warning(
            "Apollo S3 contact lookup timed out after %.1fs for '%s'; returning report without delayed S3 contacts.",
            _APOLLO_S3_WALL_TIMEOUT_SECONDS,
            company_name or org_id,
        )
        return []
    except Exception as exc:
        logger.warning("Apollo S3 contact lookup failed for '%s': %s", company_name or org_id, exc)
        return []
    finally:
        executor.shutdown(wait=False, cancel_futures=True)


# City STD Code mappings matching frontend phoneUtils.ts
_CITY_STD_CODES: dict[str, str] = {
    "MUMBAI": "022", "BOMBAY": "022", "NAVI MUMBAI": "022", "THANE": "022",
    "KHAR": "022", "BANDRA": "022", "ANDHERI": "022", "WORLI": "022", "FORT": "022",
    "DELHI": "011", "NEW DELHI": "011", "GURGAON": "0124", "GURUGRAM": "0124",
    "NOIDA": "0120", "FARIDABAD": "0129", "PUNE": "020", "BENGALURU": "080",
    "BANGALORE": "080", "HYDERABAD": "040", "SECUNDERABAD": "040", "CHENNAI": "044",
    "MADRAS": "044", "KOLKATA": "033", "CALCUTTA": "033", "AHMEDABAD": "079",
    "VADODARA": "0265", "BARODA": "0265", "SURAT": "0261", "VAPI": "0260",
    "JAIPUR": "0141", "LUCKNOW": "0522", "KANPUR": "0512", "NAGPUR": "0712",
    "INDORE": "0731", "COIMBATORE": "0422", "KOCHI": "0484", "COCHIN": "0484",
    "ERNAKULAM": "0484", "CHANDIGARH": "0172", "AURANGABAD": "0240", "NASHIK": "0253",
    "VISAKHAPATNAM": "0891", "VIZAG": "0891", "BHOPAL": "0755", "LUDHIANA": "0161",
    "AMRITSAR": "0183", "RAJKOT": "0281",
}
_MAJOR_3DIGIT_STD = {"022", "020", "011", "040", "080", "044", "033", "079"}


def _get_std_code_for_city(city: str) -> str:
    upper = (city or "").upper()
    for k, v in _CITY_STD_CODES.items():
        if k in upper:
            return v
    return "022"


def _parse_and_format_phones(raw_phone: str, city: str = "", country: str = "") -> list[tuple[str, str, str]]:
    """Parses raw manifest phone string into [(formatted_display, label, type)]. Matches frontend parseAndFormatContactNumbers."""
    if not raw_phone or not str(raw_phone).strip():
        return []

    is_turkey = country.strip().lower() == "turkey"
    context_std = _get_std_code_for_city(city)
    split_pattern = r"[/,;|]|\s+-\s+" if is_turkey else r"[/,;]|\s+-\s+"
    segments = re.split(split_pattern, str(raw_phone))
    results: list[tuple[str, str, str]] = []

    for seg in segments:
        trimmed = seg.strip()
        if is_turkey:
            trimmed = re.sub(r"^(?:mobile|phone|tel|t)\s*:\s*", "", trimmed, flags=re.IGNORECASE).strip()
        if not trimmed:
            continue

        if trimmed.startswith("+"):
            if trimmed.startswith("+55"):
                label = "Brazil Line"
            elif trimmed.startswith("+90"):
                label = "Turkey Line"
            else:
                label = "International Line"
            results.append((trimmed, label, "landline"))
            continue

        digits = re.sub(r"\D", "", trimmed)
        if is_turkey:
            if len(digits) < 7:
                continue
            display = f"+{digits}" if digits.startswith("90") and len(digits) >= 12 else trimmed
            results.append((display, "Turkey Line", "landline"))
            continue

        if len(digits) < 5 or digits == "91":
            continue

        is_mobile = False
        mobile_core = ""
        if len(digits) == 10 and digits[0] in "6789":
            is_mobile = True
            mobile_core = digits
        elif len(digits) == 12 and digits.startswith("91") and digits[2] in "6789":
            is_mobile = True
            mobile_core = digits[2:]
        elif len(digits) == 11 and digits.startswith("0") and digits[1] in "6789":
            is_mobile = True
            mobile_core = digits[1:]

        if is_mobile:
            display = f"+91 {mobile_core[:5]} {mobile_core[5:]}"
            results.append((display, "Mobile Number", "mobile"))
            continue

        if digits.startswith("91") and len(digits) > 10:
            digits = "0" + digits[2:]

        std_code = context_std
        local_digits = digits

        if digits.startswith("0"):
            cand3 = digits[:3]
            if cand3 in _MAJOR_3DIGIT_STD and len(digits) >= 8:
                std_code = cand3
                local_digits = digits[3:]
            elif len(digits) >= 9:
                std_code = digits[:4]
                local_digits = digits[4:]
            else:
                std_code = digits[:3]
                local_digits = digits[3:]
            context_std = std_code
        else:
            std_code = context_std
            local_digits = digits

        display = f"{std_code}-{local_digits}"
        results.append((display, "Landline / Telephone", "landline"))

    return results


def _synthesize_contacts(lead: dict[str, Any], apollo_limit: int = 10) -> list[ContactItem]:
    contacts: list[ContactItem] = []
    seen_names: set[str] = set()

    # Special handling for Hot Leads (GST Cross-Reference with custom coordinator contacts)
    if lead.get("source") == "hot_leads":
        contact_person = lead.get("contact_person") or ""
        phone = lead.get("phone") or ""
        email = lead.get("email") or ""
        is_custom = lead.get("is_custom_contact", False)
        updated_by = lead.get("contact_updated_by") or ""

        if contact_person or phone or email:
            c_name = contact_person or "Corporate / Operations Desk"
            c_role = "Primary Contact (Sales Coordinator)" if is_custom else "Primary Sales Contact"
            c_notes = f"Hot Leads Contact · GSTIN: {lead['tax_id']}"
            if is_custom and updated_by:
                c_notes += f" · Updated by {updated_by}"
            c_info = f"{email} | {phone}".strip(" |") or "Hot Leads Record"
            seen_names.add(c_name.strip().lower())
            contacts.append(
                _build_contact_item(
                    name=c_name,
                    designation=c_role,
                    phone=phone,
                    email=email,
                    contact_info=c_info,
                    notes=c_notes,
                )
            )

        apollo_dm = lead.get("apollo_decision_maker") or ""
        if apollo_dm and apollo_dm != "-":
            dm_name_norm = apollo_dm.strip().lower()
            if dm_name_norm not in seen_names:
                seen_names.add(dm_name_norm)
                dm_title = lead.get("decision_maker_title") or "Logistics Decision Maker"
                dm_email = lead.get("decision_maker_email") or ""
                dm_info = dm_email or (f"domain: {lead.get('domain')}" if lead.get("domain") else "Apollo Verified")
                dm_notes = f"Apollo Verified Decision Maker ({lead.get('email_status') or 'Verified'})"
                if lead.get("linkedin_profile") and lead["linkedin_profile"] != "-":
                    dm_notes += f" · {lead['linkedin_profile']}"
                contacts.append(
                    _build_contact_item(
                        name=apollo_dm,
                        designation=dm_title,
                        phone="",
                        email=dm_email,
                        contact_info=dm_info,
                        notes=dm_notes,
                    )
                )

        apollo_contacts = _find_apollo_contacts(lead["company_name"], limit=apollo_limit)
        for ac in apollo_contacts:
            norm_ac_name = ac.name.strip().lower()
            if norm_ac_name not in seen_names:
                seen_names.add(norm_ac_name)
                contacts.append(ac)

        if len(contacts) < 2:
            contacts.append(
                _build_contact_item(
                    name="Logistics / Supply Chain Head",
                    designation="Supply Chain Manager",
                    phone="",
                    email="",
                    contact_info="[Enter email / phone]",
                    notes="Primary Logistics Decision-Maker",
                )
            )
        return contacts[:100]

    # Special handling for Apollo leads: prioritize verified executive contacts
    if lead.get("source") == "apollo":
        corp_phone = str(lead.get("phone", "") or "").strip()
        corp_email = str(lead.get("email", "") or (f"info@{lead.get('domain')}" if lead.get("domain") else "")).strip()
        corp_info = f"{corp_email} | {corp_phone}".strip(" |")
        contacts.append(
            _build_contact_item(
                name="Headquarters / Corporate Office",
                designation="Global Headquarters",
                phone=corp_phone,
                email=corp_email,
                contact_info=corp_info or (f"domain: {lead.get('domain')}" if lead.get("domain") else "Apollo Verified Account"),
                notes=f"Org ID: {lead['id']} (Apollo Verified)",
            )
        )
        apollo_contacts = _find_apollo_contacts(lead["company_name"], org_id=lead["id"], limit=apollo_limit)
        for ac in apollo_contacts:
            norm_ac_name = ac.name.strip().lower()
            if norm_ac_name not in seen_names:
                seen_names.add(norm_ac_name)
                contacts.append(ac)

        if len(contacts) < 2:
            contacts.append(
                _build_contact_item(
                    name="Logistics / SCM Head",
                    designation="Supply Chain Manager",
                    phone="",
                    email="",
                    contact_info="[Enter email / phone]",
                    notes="Primary Logistics Decision-Maker",
                )
            )
        return contacts[:100]

    clean_addr = lead["address"].replace("*", " ").strip(", ")
    dm_phone = str(lead.get("phone", "") or "").strip()
    dm_email = str(lead.get("email", "") or "").strip()
    city = str(lead.get("city", "") or "").strip()

    is_turkey = _is_turkey_lead(lead)
    parsed_phones = _parse_and_format_phones(
        dm_phone,
        city,
        country="Turkey" if is_turkey else str(lead.get("country") or ""),
    )

    # Customs Manifest Channels (Row 1 and optional Row 2 when multiple numbers exist)
    tax_id = str(lead.get("tax_id") or "").strip()
    if tax_id:
        record_id_note = f"Tax / Trade ID: {tax_id}" if is_turkey else f"IEC: {tax_id}"
        primary_note = f"{record_id_note} (Customs Record)"
        secondary_note_prefix = f"{record_id_note} "
    else:
        primary_note = "India–Turkey Corridor Record" if lead.get("source") == "datamyne_turkey" else "Customs Record"
        secondary_note_prefix = ""
    if not parsed_phones:
        dm_info = f"{dm_email} | {dm_phone}".strip(" |")
        contacts.append(
            _build_contact_item(
                name="General / Customs Filing",
                designation=clean_addr[:50] if clean_addr else "Registered Corporate Office",
                phone=dm_phone,
                email=dm_email,
                contact_info=dm_info or "Customs Manifest Record",
                notes=primary_note,
            )
        )
    elif len(parsed_phones) == 1:
        phone_val, label, _ = parsed_phones[0]
        dm_info = f"{dm_email} | {phone_val}".strip(" |")
        contacts.append(
            _build_contact_item(
                name="General / Customs Filing",
                designation=clean_addr[:50] if clean_addr else "Registered Corporate Office",
                phone=phone_val,
                email=dm_email,
                contact_info=dm_info or "Customs Manifest Record",
                notes=primary_note,
            )
        )
    else:
        for idx, (phone_val, label, p_type) in enumerate(parsed_phones[:2]):
            channel_name = "General / Customs Filing" if idx == 0 else "Customs Operations / Dispatch"
            channel_role = clean_addr[:50] if (idx == 0 and clean_addr) else ("Logistics & Dispatch Desk" if p_type == "mobile" else "Corporate Office")
            channel_info = f"{dm_email} | {phone_val}".strip(" |") if idx == 0 else phone_val
            contacts.append(
                _build_contact_item(
                    name=channel_name,
                    designation=channel_role,
                    phone=phone_val,
                    email=dm_email if idx == 0 else "",
                    contact_info=channel_info or "Customs Manifest Record",
                    notes=primary_note if idx == 0 else f"{secondary_note_prefix}(Manifest {label})".strip(),
                )
            )

    # Statutory Directors if available (DataMyne MCA Registry / Turkey Corridor Contacts)
    raw_directors = str(lead.get("directors") or "").strip()
    _placeholder_directors = {"corporate (corporate)", "corporate", "nan (nan)", "nan", "n/a", "n?a", "none", "-"}
    if raw_directors and raw_directors.lower() not in _placeholder_directors and not _is_brazil_lead(lead):
        if is_turkey:
            for raw_dir in re.split(r"[;\n]+", str(lead["directors"])):
                entry = raw_dir.strip()
                if not entry:
                    continue
                role_match = re.match(r"^(.+?)\s*\(([^)]+)\)\s*$", entry)
                if role_match:
                    director_name = re.sub(r"\s+", " ", role_match.group(1)).strip().title()
                    director_role = role_match.group(2).strip()
                else:
                    director_name = re.sub(r"\s+", " ", entry).strip().title()
                    director_role = "Key Contact / Management"
                if director_name and len(director_name) > 2:
                    norm_dname = director_name.lower()
                    if norm_dname not in seen_names:
                        seen_names.add(norm_dname)
                        d_info = dm_email or "India–Turkey Corridor Directory"
                        contacts.append(
                            _build_contact_item(
                                name=director_name,
                                designation=director_role,
                                phone="",
                                email=dm_email,
                                contact_info=d_info,
                                notes="India–Turkey Corridor Contact",
                            )
                        )
        else:
            d_chunks = re.split(r"\d+\.\s*:\s*", lead["directors"])
            for chunk in d_chunks:
                if not chunk.strip():
                    continue
                name_part = chunk.split("PHONE")[0].strip()
                clean_name = re.sub(r"\s+", " ", name_part).strip()
                name_tokens = clean_name.split()[:3]
                director_name = " ".join(name_tokens).title()
                if director_name and len(director_name) > 3:
                    norm_dname = director_name.lower()
                    if norm_dname not in seen_names:
                        seen_names.add(norm_dname)
                        # Extract director phone if present in PHONE/EMAIL: chunk, otherwise fallback to primary company phone
                        d_phone = ""
                        if "PHONE/EMAIL:" in chunk:
                            pe_part = chunk.split("PHONE/EMAIL:")[1].strip()
                            m_phone = re.search(r"(\+?\d[\d\s\-\/\(\)]{5,}\d)", pe_part)
                            if m_phone:
                                raw_dp = m_phone.group(1).strip()
                                d_parsed = _parse_and_format_phones(raw_dp, city)
                                d_phone = d_parsed[0][0] if d_parsed else raw_dp
                        if not d_phone:
                            d_phone = ""
                        d_email = dm_email
                        d_info = f"{d_email} | {d_phone}".strip(" |") if (d_email or d_phone) else "MCA Directory"
                        contacts.append(
                            _build_contact_item(
                                name=director_name,
                                designation="Director / Board Member",
                                phone=d_phone,
                                email=d_email,
                                contact_info=d_info,
                                notes="Corporate Director (Ministry of Corporate Affairs)",
                            )
                        )

    # Apollo Decision Makers (Logistics / Supply Chain Managers / CXOs)
    apollo_contacts = _find_apollo_contacts(lead["company_name"], limit=apollo_limit)
    for ac in apollo_contacts:
        norm_ac_name = ac.name.strip().lower()
        if norm_ac_name not in seen_names:
            seen_names.add(norm_ac_name)
            contacts.append(ac)

    # If only 1 contact, append an editable row for the sales rep to fill
    if len(contacts) < 2:
        contacts.append(
            _build_contact_item(
                name="Logistics / SCM Head",
                designation="Supply Chain Manager",
                phone="",
                email="",
                contact_info="[Enter email / phone]",
                notes="Primary Logistics Decision-Maker",
            )
        )

    return contacts[:100]


def generate_client_report_data(
    company_query: str,
    lead_id: str | None = None,
    source: str | None = None,
    prepared_for: str = "Commercial Sales Division",
    prepared_by: str = "Jet Freight Sales Team",
) -> ClientReportData:
    """Generate complete 4-section client report data for a company from any source."""
    lead = _find_lead(query=company_query, lead_id=lead_id, source=source)
    today_str = datetime.now().strftime("%d-%m-%Y")

    if not lead:
        draft = _build_unlisted_sme_report(company_query, prepared_for, prepared_by, today_str)
        if get_gemini_config()["is_available"]:
            return enrich_report_with_gemini_search(draft, company_query, None)
        return draft

    return ClientReportData(
        lead_id=_clip(lead["id"], 100) if lead.get("id") else None,
        header=ReportHeader(
            company_name=_clip(lead["company_name"], 250),
            subtitle=_clip(_synthesize_subtitle(lead), 300),
            prepared_for=_clip(prepared_for, 150),
            prepared_by=_clip(prepared_by, 150),
            date=today_str[:50],
        ),
        section_1_background=_synthesize_company_background(lead),
        section_2_trade_lane=_synthesize_trade_lane(lead),
        section_3_jfll_fit=_synthesize_jfll_fit(lead),
        section_4_contacts=_synthesize_contacts(lead),
        section_5_feedback=_find_historical_approach_feedback(lead["id"], lead["company_name"]),
    )
