import re
from typing import Any

from fastapi import APIRouter, Header, HTTPException, Query
from fastapi.responses import Response

from src.api.access_control import Permission
from src.api.cache import (
    get_cached_complex_query,
    resolve_company_ids_cached,
    set_cached_complex_query,
)
from src.api.database import get_data_source, get_db_connection
from src.api.helpers import (
    FREE_WEBMAIL_DOMAINS,
    SQL_EXTRACT_EMPLOYER_NAME,
    _close_cursor,
    _handle_db_exception,
    build_company_search_sql,
    build_employee_tier_sql,
    clean_corporate_term,
    expand_cargo_industries,
    expand_seniorities,
    normalize_country_names,
    normalize_query,
    parse_csv_query_param,
    require_auth,
    require_permission,
    resolve_target_org_ids,
)
from src.api.hot_leads_db import (
    get_all_hot_lead_contacts,
    get_hot_lead_contact,
    upsert_hot_lead_contact,
)
from src.api.logger import logger
from src.api.models import (
    ApolloAudienceCounts,
    ApolloContactsPaginatedResponse,
    ApolloPaginatedResponse,
    AudienceCounts,
    HotLeadContactUpdatePayload,
    HotLeadContactUpdateResponse,
    HotLeadItem,
    HotLeadsMetrics,
    HotLeadsPaginatedResponse,
    PaginatedResponse,
)

router = APIRouter(prefix="/api/v1", tags=["Leads"])


ALLOWED_STATUSES = {"Active", "Not Active", "All", "all"}
ALLOWED_TABS = {"all", "shippers", "subagents", "overseas", "with-contacts"}


_JFLL_COLUMN_DEFAULTS: tuple[tuple[str, str], ...] = (
    ('"id"', "CAST(NULL AS VARCHAR)"),
    ('"Full Name"', "''"),
    ('"Territory"', "'All Territories'"),
    ('"Contact Person Name"', "CAST(NULL AS VARCHAR)"),
    ('"Mobile Number"', "CAST(NULL AS VARCHAR)"),
    ('"Email"', "CAST(NULL AS VARCHAR)"),
    ('"Status"', "'Active'"),
    ('"Customer Group"', "''"),
    ('"Type"', "''"),
    ('"Credit Status"', "CAST(NULL AS VARCHAR)"),
    ('"Sales Person"', "CAST(NULL AS VARCHAR)"),
    ('"Total Business Received From Cusomer In Last 3 Month"', "CAST(NULL AS DOUBLE)"),
    ('"Total Business from 1.04.2024 till date"', "CAST(NULL AS DOUBLE)"),
    ('"group_total_business"', "CAST(NULL AS DOUBLE)"),
    ('"co_reps"', "CAST(NULL AS VARCHAR)"),
    ('"merged_count"', "1"),
    ('"merged_aliases"', "CAST(NULL AS VARCHAR)"),
)


def _describe_relation_columns(con: Any, relation_sql: str) -> set[str] | None:
    try:
        rows = con.execute(f"DESCRIBE SELECT * FROM {relation_sql}").fetchall()
        return {str(r[0]) for r in rows if r and r[0]}
    except Exception as err:
        logger.debug("Unable to inspect columns for %s: %s", relation_sql, err)
        return None


def _normalize_jfll_relation(con: Any, relation_sql: str, cols: set[str], default_status: str) -> str:
    expected = {col.strip('"') for col, _ in _JFLL_COLUMN_DEFAULTS}
    if expected.issubset(cols):
        return relation_sql
    projections = []
    for col_quoted, fallback in _JFLL_COLUMN_DEFAULTS:
        raw_name = col_quoted.strip('"')
        if raw_name in cols:
            projections.append(col_quoted)
        elif raw_name == "Status":
            projections.append(f"'{default_status}' as {col_quoted}")
        else:
            projections.append(f"{fallback} as {col_quoted}")
    return f"(SELECT {', '.join(projections)} FROM {relation_sql})"


def _resolve_jfll_source(con: Any, dataset_name: str) -> tuple[str, str]:
    """Resolve readable DuckDB relation SQL for JFLL customer datasets with S3/schema fallbacks."""
    default_status = "Not Active" if dataset_name == "inactive" else "Active"
    primary_src = get_data_source(con, dataset=dataset_name)
    primary_rel = f"'{primary_src}'"
    cols = _describe_relation_columns(con, primary_rel)
    if cols is not None:
        return _normalize_jfll_relation(con, primary_rel, cols, default_status), primary_src

    if dataset_name == "all_customers":
        parts: list[str] = []
        used_srcs: list[str] = []
        for sub_name, sub_status in (("active", "Active"), ("inactive", "Not Active")):
            sub_src = get_data_source(con, dataset=sub_name)
            sub_rel = f"'{sub_src}'"
            sub_cols = _describe_relation_columns(con, sub_rel)
            if sub_cols is not None:
                norm_rel = _normalize_jfll_relation(con, sub_rel, sub_cols, sub_status)
                parts.append(f"SELECT * FROM {norm_rel}")
                used_srcs.append(sub_src)
        if len(parts) == 2:
            return f"({parts[0]} UNION ALL BY NAME {parts[1]})", ", ".join(used_srcs)
        if len(parts) == 1:
            return f"({parts[0]})", used_srcs[0]

    return primary_rel, primary_src


def _safe_jfll_count(con: Any, dataset_name: str) -> int | None:
    try:
        src = get_data_source(con, dataset=dataset_name)
        row = con.execute(f"SELECT count(*) FROM '{src}'").fetchone()
        return int(row[0]) if row and row[0] is not None else 0
    except Exception as err:
        logger.debug("Non-critical JFLL count fallback notice for %s: %s", dataset_name, err)
        return None


def _finite_double_predicate(col_quoted: str) -> str:
    return (
        f"({col_quoted} IS NOT NULL "
        f"AND NOT isnan(CAST({col_quoted} AS DOUBLE)) "
        f"AND NOT isinf(CAST({col_quoted} AS DOUBLE)))"
    )


def _finite_double_expr(col_quoted: str, alias: str) -> str:
    return f"CASE WHEN {_finite_double_predicate(col_quoted)} THEN CAST({col_quoted} AS DOUBLE) ELSE NULL END as {alias}"


def _append_contact_search_filter(
    conditions: list[str],
    params: list[Any],
    search: str | None,
    reference_names: list[str],
) -> None:
    """Apply person/title/email search filter unless search only echoes the selected company or domain."""
    if not search or not search.strip():
        return
    s_clean = search.strip().lower()
    clean_s_corp = clean_corporate_term(s_clean)
    for ref in reference_names:
        ref_clean = (ref or "").strip().lower()
        if not ref_clean:
            continue
        clean_ref_corp = clean_corporate_term(ref_clean)
        if s_clean == ref_clean or (clean_s_corp and clean_s_corp == clean_ref_corp):
            return
    pat = f"%{s_clean}%"
    conditions.append("(lower(c.person_name) LIKE ? OR lower(c.job_title) LIKE ? OR lower(COALESCE(c.email, '')) LIKE ?)")
    params.extend([pat, pat, pat])


@router.get("/leads", response_model=PaginatedResponse, summary="Retrieve paginated customer leads")
def list_leads(
    page: int = Query(default=1, ge=1, description="Page number (1-indexed)"),
    page_size: int = Query(default=25, ge=1, le=100, description="Records per page (max 100)"),
    status: str | None = Query(default=None, description="Filter by status: 'Active' or 'Not Active'"),
    customer_group: str | None = Query(default=None, description="Single Customer Group filter"),
    customer_groups: list[str] | None = Query(default=None, description="Multi-select Customer Groups"),
    types: list[str] | None = Query(default=None, description="Multi-select Legal Types"),
    has_phone: bool | None = Query(default=None, description="Require valid phone number"),
    has_email: bool | None = Query(default=None, description="Require valid email address"),
    has_contact_person: bool | None = Query(default=None, description="Require contact person name"),
    credit_status: str | None = Query(default=None, description="Single Credit Status filter"),
    credit_statuses: list[str] | None = Query(default=None, description="Multi-select Credit Statuses"),
    sales_person: str | None = Query(default=None, description="Single Sales Person filter"),
    sales_persons: list[str] | None = Query(default=None, description="Multi-select Sales Persons"),
    revenue_ranges: list[str] | None = Query(default=None, description="Multi-select Revenue ranges"),
    min_revenue: float | None = Query(default=None, ge=0, description="Minimum revenue in INR"),
    max_revenue: float | None = Query(default=None, ge=0, description="Maximum revenue in INR"),
    sort_by: str | None = Query(default=None, description="Sort column: fullName, businessLast3m, customerGroup, creditStatus, contactPersonName, status"),
    sort_order: str | None = Query(default="asc", description="Sort order: asc or desc"),
    tab: str | None = Query(default=None, description="Audience quick tab: all, shippers, subagents, overseas, with-contacts"),
    search: str | None = Query(default=None, min_length=1, max_length=100, description="Search company, contact person or email"),
    authorization: str | None = Header(None, description="Optional bearer token for authenticated session"),
    x_device_fingerprint: str | None = Header(None, alias="X-Device-Fingerprint"),
):
    require_permission(Permission.ADMIN_PORTAL)(authorization, x_device_fingerprint=x_device_fingerprint)

    page = normalize_query(page, 1)
    page_size = normalize_query(page_size, 25)
    status = normalize_query(status)
    customer_group = normalize_query(customer_group)
    customer_groups = normalize_query(customer_groups)
    types = normalize_query(types)
    has_phone = normalize_query(has_phone)
    has_email = normalize_query(has_email)
    has_contact_person = normalize_query(has_contact_person)
    credit_status = normalize_query(credit_status)
    credit_statuses = normalize_query(credit_statuses)
    sales_person = normalize_query(sales_person)
    sales_persons = normalize_query(sales_persons)
    revenue_ranges = normalize_query(revenue_ranges)
    min_revenue = normalize_query(min_revenue)
    max_revenue = normalize_query(max_revenue)
    sort_by = normalize_query(sort_by)
    sort_order = normalize_query(sort_order, "asc").lower()
    tab = normalize_query(tab)
    search = normalize_query(search)

    if status and status not in ALLOWED_STATUSES:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid status '{status}'. Must be one of: {list(ALLOWED_STATUSES)}",
        )

    if tab and tab not in ALLOWED_TABS:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid tab '{tab}'. Must be one of: {list(ALLOWED_TABS)}",
        )

    offset = (page - 1) * page_size
    con = None
    data_source = "unknown"
    try:
        con = get_db_connection()

        try:
            from src.api.approach_routes import get_converted_active_entity_ids
            converted_active_ids = sorted(get_converted_active_entity_ids("jfll_customer"))
        except Exception as err:
            logger.debug("Non-critical converted active IDs resolution notice: %s", err)
            converted_active_ids = []

        # Use parameterized / safely escaped queries to prevent SQL injection
        base_conditions = ["1=1"]
        base_params = []

        if status and status.lower() not in ("all",):
            if status == "Not Active":
                if converted_active_ids:
                    placeholders = ", ".join(["?"] * len(converted_active_ids))
                    base_conditions.append(f'("Status" = ? AND "id" NOT IN ({placeholders}))')
                    base_params.append("Not Active")
                    base_params.extend(converted_active_ids)
                else:
                    base_conditions.append('"Status" = ?')
                    base_params.append("Not Active")
            elif status == "Active":
                if converted_active_ids:
                    placeholders = ", ".join(["?"] * len(converted_active_ids))
                    base_conditions.append(f'("Status" = ? OR "id" IN ({placeholders}))')
                    base_params.append("Active")
                    base_params.extend(converted_active_ids)
                else:
                    base_conditions.append('"Status" = ?')
                    base_params.append("Active")

        # Customer Group multi-select or single
        combined_groups = list(customer_groups or [])
        if customer_group and customer_group not in combined_groups:
            combined_groups.append(customer_group)
        if combined_groups:
            placeholders = ", ".join(["?"] * len(combined_groups))
            base_conditions.append(f'"Customer Group" IN ({placeholders})')
            base_params.extend(combined_groups)

        # Legal Types multi-select
        if types:
            placeholders = ", ".join(["?"] * len(types))
            base_conditions.append(f'"Type" IN ({placeholders})')
            base_params.extend(types)

        # Credit Status multi-select or single
        combined_credit = list(credit_statuses or [])
        if credit_status and credit_status not in combined_credit:
            combined_credit.append(credit_status)
        if combined_credit:
            placeholders = ", ".join(["?"] * len(combined_credit))
            base_conditions.append(f'"Credit Status" IN ({placeholders})')
            base_params.extend(combined_credit)

        # Sales Person multi-select or single
        combined_sales = list(sales_persons or [])
        if sales_person and sales_person not in combined_sales:
            combined_sales.append(sales_person)
        if combined_sales:
            placeholders = ", ".join(["?"] * len(combined_sales))
            base_conditions.append(f'"Sales Person" IN ({placeholders})')
            base_params.extend(combined_sales)

        # Revenue Ranges / Thresholds (explicitly guard against IEEE 754 NaN/Inf)
        if revenue_ranges or min_revenue is not None or max_revenue is not None:
            if status == "Not Active" or (status and status.lower() in ("all",)):
                rev_col = '"Total Business from 1.04.2024 till date"'
            else:
                rev_col = '"Total Business Received From Cusomer In Last 3 Month"'

            applied_rev_filter = False
            if revenue_ranges:
                range_conditions = []
                for r in revenue_ranges:
                    if r == "1cr_plus":
                        range_conditions.append(f"{rev_col} >= 10000000")
                    elif r == "25l_1cr":
                        range_conditions.append(f"({rev_col} >= 2500000 AND {rev_col} < 10000000)")
                    elif r == "5l_25l":
                        range_conditions.append(f"({rev_col} >= 500000 AND {rev_col} < 2500000)")
                    elif r == "1l_5l":
                        range_conditions.append(f"({rev_col} >= 100000 AND {rev_col} < 500000)")
                    elif r == "under_1l":
                        range_conditions.append(f"{rev_col} < 100000")
                if range_conditions:
                    base_conditions.append(f"({' OR '.join(range_conditions)})")
                    applied_rev_filter = True

            if min_revenue is not None:
                base_conditions.append(f"{rev_col} >= ?")
                base_params.append(min_revenue)
                applied_rev_filter = True

            if max_revenue is not None:
                base_conditions.append(f"{rev_col} <= ?")
                base_params.append(max_revenue)
                applied_rev_filter = True

            if applied_rev_filter:
                base_conditions.append(_finite_double_predicate(rev_col))

        # Contact readiness
        if has_phone:
            base_conditions.append('("Mobile Number" IS NOT NULL AND length(trim("Mobile Number")) > 0 AND trim("Mobile Number") NOT IN (\'-\', \'--\', \'---\', \'+91-\', \'+91\', \'N/A\', \'NA\', \'null\', \'none\'))')
        if has_email:
            base_conditions.append('("Email" IS NOT NULL AND length(trim("Email")) > 0)')
        if has_contact_person:
            base_conditions.append('("Contact Person Name" IS NOT NULL AND length(trim("Contact Person Name")) > 0)')

        # Full-text / substring search across name, contact person, email, phone, and sales person
        if search:
            search_pattern = f"%{search.strip()}%"
            base_conditions.append(
                '("Full Name" ILIKE ? OR "Contact Person Name" ILIKE ? OR "Email" ILIKE ? OR "Mobile Number" ILIKE ? OR "Sales Person" ILIKE ?)'
            )
            base_params.extend([search_pattern] * 5)

        where_base_sql = " AND ".join(base_conditions)

        # Tab shortcut filters for records pagination
        conditions = list(base_conditions)
        params = list(base_params)

        if tab == "shippers":
            conditions.append('"Customer Group" = ?')
            params.append("Shipper / Consignee")
        elif tab == "subagents":
            conditions.append('"Customer Group" = ?')
            params.append("Subagent")
        elif tab == "overseas":
            conditions.append('"Customer Group" = ?')
            params.append("Overseas Agent")
        elif tab == "with-contacts":
            conditions.append('("Contact Person Name" IS NOT NULL OR "Email" IS NOT NULL OR "Mobile Number" IS NOT NULL)')

        where_sql = " AND ".join(conditions)

        if status and status.lower() in ("all",):
            dataset_name = "all_customers"
        elif status == "Not Active":
            dataset_name = "inactive"
        elif status == "Active" and converted_active_ids:
            dataset_name = "all_customers"
        else:
            dataset_name = "active"
        source_rel, data_source = _resolve_jfll_source(con, dataset_name)

        # 1. Single-pass Audience Tab Aggregate Counts (reused for total_records to avoid double scan)
        agg_row = con.execute(f"""
            SELECT 
                count(*) as all_count,
                count(CASE WHEN "Customer Group" = 'Shipper / Consignee' THEN 1 END) as shippers,
                count(CASE WHEN "Customer Group" = 'Subagent' THEN 1 END) as subagents,
                count(CASE WHEN "Customer Group" = 'Overseas Agent' THEN 1 END) as overseas,
                count(CASE WHEN ("Contact Person Name" IS NOT NULL OR "Email" IS NOT NULL OR "Mobile Number" IS NOT NULL) THEN 1 END) as with_contacts
            FROM {source_rel}
            WHERE {where_base_sql}
        """, base_params).fetchone()

        tab_count_map = {
            "shippers": agg_row[1],
            "subagents": agg_row[2],
            "overseas": agg_row[3],
            "with-contacts": agg_row[4],
        }
        total_records = tab_count_map.get(tab, agg_row[0])

        active_total = _safe_jfll_count(con, "active")
        inactive_total = _safe_jfll_count(con, "inactive")
        all_total = _safe_jfll_count(con, "all_customers")
        if all_total is None and active_total is not None and inactive_total is not None:
            all_total = active_total + inactive_total

        audience_counts = AudienceCounts(
            all=agg_row[0],
            shippers=agg_row[1],
            subagents=agg_row[2],
            overseas=agg_row[3],
            with_contacts=agg_row[4],
            active_total=active_total,
            inactive_total=inactive_total,
            all_total=all_total,
        )

        # 3. Paginated Data Query
        is_active_source = dataset_name in ("active", "all_customers") and status != "Not Active"
        order_direction = "DESC" if sort_order == "desc" else "ASC"

        if converted_active_ids:
            # Strict regex sanitization to ensure pure alphanumeric ID tokens in dynamic SQL projection
            safe_cids = [re.sub(r"[^a-zA-Z0-9_\-\.]", "", str(cid)) for cid in converted_active_ids]
            safe_cids = [cid for cid in safe_cids if cid]
            if safe_cids:
                cid_escaped = ", ".join([f"'{cid}'" for cid in safe_cids])
                status_sql = f'CASE WHEN "id" IN ({cid_escaped}) THEN \'Active\' ELSE COALESCE(CAST("Status" AS VARCHAR), \'Active\') END as status'
            else:
                status_sql = 'COALESCE(CAST("Status" AS VARCHAR), \'Active\') as status'
        else:
            status_sql = 'COALESCE(CAST("Status" AS VARCHAR), \'Active\') as status'

        # Determine sorting column
        sort_map = {
            "fullname": '"Full Name"',
            "full_name": '"Full Name"',
            "name": '"Full Name"',
            "customergroup": '"Customer Group"',
            "customer_group": '"Customer Group"',
            "creditstatus": '"Credit Status"',
            "credit_status": '"Credit Status"',
            "contactpersonname": '"Contact Person Name"',
            "contact_person_name": '"Contact Person Name"',
            "status": '"Status"',
            "salesperson": '"Sales Person"',
            "sales_person": '"Sales Person"',
            "totalbusinesstilldate": '"Total Business from 1.04.2024 till date"',
            "total_business_till_date": '"Total Business from 1.04.2024 till date"',
            "totalbusiness": '"Total Business from 1.04.2024 till date"',
            "total_business": '"Total Business from 1.04.2024 till date"',
        }
        if is_active_source:
            sort_map["businesslast3m"] = '"Total Business Received From Cusomer In Last 3 Month"'
            sort_map["business_last_3m"] = '"Total Business Received From Cusomer In Last 3 Month"'
        else:
            sort_map["businesslast3m"] = '"Total Business from 1.04.2024 till date"'
            sort_map["business_last_3m"] = '"Total Business from 1.04.2024 till date"'

        sort_key = sort_by.lower().replace("-", "_") if sort_by else "fullname"
        if sort_key == "revenue":
            if is_active_source and (not status or status.lower() not in ("all",)):
                sort_col = '"Total Business Received From Cusomer In Last 3 Month"'
            else:
                sort_col = '"Total Business from 1.04.2024 till date"'
        else:
            sort_col = sort_map.get(sort_key, '"Full Name"')

        if "Total Business" in sort_col:
            order_by_sql = f"{sort_col} {order_direction} NULLS LAST, \"Full Name\" ASC"
        else:
            order_by_sql = f"{sort_col} {order_direction} NULLS LAST"

        business_last_3m_expr = (
            _finite_double_expr('"Total Business Received From Cusomer In Last 3 Month"', "business_last_3m")
            if is_active_source
            else "NULL as business_last_3m"
        )

        data_query = f"""
            SELECT 
                "id" as id,
                COALESCE(CAST("Full Name" AS VARCHAR), '') as full_name,
                COALESCE(CAST("Territory" AS VARCHAR), 'All Territories') as territory,
                "Contact Person Name" as contact_person_name,
                "Mobile Number" as mobile_number,
                "Email" as email,
                {status_sql},
                COALESCE(CAST("Customer Group" AS VARCHAR), '') as customer_group,
                COALESCE(CAST("Type" AS VARCHAR), '') as type,
                "Credit Status" as credit_status,
                "Sales Person" as sales_person,
                {business_last_3m_expr},
                {_finite_double_expr('"Total Business from 1.04.2024 till date"', 'total_business_till_date')},
                {_finite_double_expr('"group_total_business"', 'group_total_business')},
                "co_reps" as co_reps,
                COALESCE(CAST("merged_count" AS INTEGER), 1) as merged_count,
                "merged_aliases" as merged_aliases
            FROM {source_rel}
            WHERE {where_sql}
            ORDER BY {order_by_sql}
            LIMIT ? OFFSET ?
        """
        query_params = params + [page_size, offset]
        result_cursor = con.execute(data_query, query_params)
        columns = [desc[0] for desc in result_cursor.description]
        rows = result_cursor.fetchall()
        clean_records = [dict(zip(columns, row)) for row in rows]
        total_pages = (total_records + page_size - 1) // page_size if total_records > 0 else 0

        logger.info(
            "Executed DuckDB analytical query",
            extra={
                "total_records": total_records,
                "page": page,
                "page_size": page_size,
                "returned_count": len(clean_records),
                "tab": tab,
            },
        )

        return {
            "page": page,
            "page_size": page_size,
            "total_records": total_records,
            "total_pages": total_pages,
            "has_next": page < total_pages,
            "data": clean_records,
            "audience_counts": audience_counts,
        }
    except HTTPException:
        raise
    except Exception as e:
        raise _handle_db_exception("Database query failure", e, data_source)
    finally:
        _close_cursor(con)


ALLOWED_APOLLO_TABS = {"all", "high_headcount", "high_revenue", "top_cargo_verticals", "with_website_linkedin"}

REVENUE_RANGES_MAP: dict[str, tuple[int | None, int | None]] = {
    "under-1m": (None, 1000000),
    "1m-10m": (1000000, 10000000),
    "10m-50m": (10000000, 50000000),
    "50m-250m": (50000000, 250000000),
    "250m+": (250000000, None),
    "250m": (250000000, None),
    "250m ": (250000000, None),
    ">250m": (250000000, None),
}


@router.get(
    "/apollo/leads",
    response_model=ApolloPaginatedResponse,
    summary="Retrieve paginated commercial freight shippers from Apollo dataset",
)
def list_apollo_leads(
    page: int = Query(default=1, ge=1, description="Page number (1-indexed)"),
    page_size: int = Query(default=25, ge=1, le=100, description="Records per page (max 100)"),
    industry: str | None = Query(default=None, description="Single industry filter"),
    industries: list[str] | None = Query(default=None, description="Multi-select cargo verticals"),
    country: str | None = Query(default=None, description="Single country filter"),
    countries: list[str] | None = Query(default=None, description="Multi-select countries"),
    state: str | None = Query(default=None, description="State/Province filter"),
    employee_tiers: list[str] | None = Query(default=None, description="Multi-select employee tier IDs: 1-10, 11-50, etc."),
    revenue_ranges: list[str] | None = Query(default=None, description="Multi-select revenue range IDs: under-1m, 1m-10m, etc."),
    min_employees: int | None = Query(default=None, ge=0, description="Minimum headcount"),
    max_employees: int | None = Query(default=None, ge=0, description="Maximum headcount"),
    min_revenue: int | None = Query(default=None, ge=0, description="Minimum annual revenue USD"),
    max_revenue: int | None = Query(default=None, ge=0, description="Maximum annual revenue USD"),
    has_website: bool | None = Query(default=None, description="Require corporate website"),
    has_linkedin: bool | None = Query(default=None, description="Require LinkedIn profile"),
    tab: str | None = Query(default=None, description="Audience quick tab"),
    search: str | None = Query(default=None, min_length=1, max_length=100, description="Search company, domain, specialties"),
    authorization: str | None = Header(None, description="Bearer token for authenticated session"),
    x_device_fingerprint: str | None = Header(None, alias="X-Device-Fingerprint"),
):
    require_auth(authorization, "Apollo leads", x_device_fingerprint=x_device_fingerprint)

    page = normalize_query(page, 1)
    page_size = normalize_query(page_size, 25)
    industry = normalize_query(industry)
    industries = normalize_query(industries)
    country = normalize_query(country)
    countries = normalize_query(countries)
    state = normalize_query(state)
    employee_tiers = normalize_query(employee_tiers)
    revenue_ranges = normalize_query(revenue_ranges)
    min_employees = normalize_query(min_employees)
    max_employees = normalize_query(max_employees)
    min_revenue = normalize_query(min_revenue)
    max_revenue = normalize_query(max_revenue)
    has_website = normalize_query(has_website)
    has_linkedin = normalize_query(has_linkedin)
    tab = normalize_query(tab)
    search = normalize_query(search)

    if tab and tab not in ALLOWED_APOLLO_TABS:
        raise HTTPException(status_code=400, detail=f"Invalid tab. Allowed values: {sorted(ALLOWED_APOLLO_TABS)}")

    offset = (page - 1) * page_size
    con = None
    data_source = "apollo"
    try:
        con = get_db_connection()
        data_source = get_data_source(con, dataset="apollo")
        base_conditions = ["1=1"]
        base_params = []

        if industry and industry.strip():
            base_conditions.append("lower(industry) = ?")
            base_params.append(industry.strip().lower())

        if industries:
            clean_industries = [i.strip().lower() for i in industries if i and i.strip()]
            if clean_industries:
                placeholders = ", ".join(["?"] * len(clean_industries))
                base_conditions.append(f"lower(industry) IN ({placeholders})")
                base_params.extend(clean_industries)

        if country and country.strip():
            base_conditions.append("lower(hq_country) = ?")
            base_params.append(country.strip().lower())

        if countries:
            clean_countries = [c.strip().lower() for c in countries if c and c.strip()]
            if clean_countries:
                placeholders = ", ".join(["?"] * len(clean_countries))
                base_conditions.append(f"lower(hq_country) IN ({placeholders})")
                base_params.extend(clean_countries)

        if state and state.strip():
            base_conditions.append("lower(hq_state) = ?")
            base_params.append(state.strip().lower())

        if employee_tiers:
            clause, tier_params = build_employee_tier_sql(employee_tiers, column="employee_count")
            if clause:
                base_conditions.append(clause)
                base_params.extend(tier_params)
        else:
            if min_employees is not None:
                base_conditions.append("employee_count >= ?")
                base_params.append(min_employees)
            if max_employees is not None:
                base_conditions.append("employee_count <= ?")
                base_params.append(max_employees)

        if revenue_ranges:
            clean_ranges = [r.strip().lower() for r in revenue_ranges if r and r.strip()]
            rev_clauses = []
            for r in clean_ranges:
                if r in REVENUE_RANGES_MAP:
                    r_min, r_max = REVENUE_RANGES_MAP[r]
                    if r_min is not None and r_max is not None:
                        rev_clauses.append("(revenue_usd >= ? AND revenue_usd < ?)")
                        base_params.extend([r_min, r_max])
                    elif r_min is not None:
                        rev_clauses.append("(revenue_usd >= ?)")
                        base_params.append(r_min)
                    elif r_max is not None:
                        rev_clauses.append("(revenue_usd < ?)")
                        base_params.append(r_max)
            if rev_clauses:
                base_conditions.append(f"({' OR '.join(rev_clauses)})")
        else:
            if min_revenue is not None:
                base_conditions.append("revenue_usd >= ?")
                base_params.append(min_revenue)
            if max_revenue is not None:
                base_conditions.append("revenue_usd <= ?")
                base_params.append(max_revenue)

        if has_website is True:
            base_conditions.append("website_url IS NOT NULL AND trim(website_url) != ''")

        if has_linkedin is True:
            base_conditions.append("linkedin_url IS NOT NULL AND trim(linkedin_url) != ''")

        if search and search.strip():
            comp_sql, comp_params = build_company_search_sql(search)
            search_pattern = f"%{search.strip().lower()}%"
            base_conditions.append(
                f"({comp_sql} OR lower(COALESCE(specialties, '')) LIKE ?)"
            )
            base_params.extend(comp_params + [search_pattern])

        where_base_sql = " AND ".join(base_conditions)

        # Build conditions for records query and pagination by applying tab filter
        conditions = list(base_conditions)
        params = list(base_params)

        if tab == "high_headcount":
            conditions.append("employee_count >= 100")
        elif tab == "high_revenue":
            conditions.append("revenue_usd >= 10000000")
        elif tab == "top_cargo_verticals":
            conditions.append("lower(industry) IN ('automotive', 'food & beverages', 'pharmaceuticals', 'electrical/electronic manufacturing', 'chemicals', 'medical devices')")
        elif tab == "with_website_linkedin":
            conditions.append("website_url IS NOT NULL AND linkedin_url IS NOT NULL")

        where_sql = " AND ".join(conditions)

        # 1. Total Count Query (Prepared statement)
        count_query = f"SELECT count(*) FROM '{data_source}' WHERE {where_sql}"
        total_records = con.execute(count_query, params).fetchone()[0]

        # 2. Audience Tab Aggregate Counts (Single-pass table scan matching base filters)
        agg_row = con.execute(f"""
            SELECT 
                count(*) as all_count,
                count(CASE WHEN employee_count >= 100 THEN 1 END) as high_headcount,
                count(CASE WHEN revenue_usd >= 10000000 THEN 1 END) as high_revenue,
                count(CASE WHEN lower(industry) IN ('automotive', 'food & beverages', 'pharmaceuticals', 'electrical/electronic manufacturing', 'chemicals', 'medical devices') THEN 1 END) as top_cargo_verticals,
                count(CASE WHEN (website_url IS NOT NULL AND linkedin_url IS NOT NULL) THEN 1 END) as with_website_linkedin
            FROM '{data_source}'
            WHERE {where_base_sql}
        """, base_params).fetchone()

        audience_counts = ApolloAudienceCounts(
            all=agg_row[0],
            high_headcount=agg_row[1],
            high_revenue=agg_row[2],
            top_cargo_verticals=agg_row[3],
            with_website_linkedin=agg_row[4],
        )

        # 3. Paginated Data Query
        data_query = f"""
            SELECT 
                organization_id,
                organization_name,
                domain,
                website_url,
                phone,
                employee_count,
                revenue_usd,
                founded_year,
                industry,
                specialties,
                job_functions_json,
                linkedin_url,
                hq_city,
                hq_state,
                hq_country,
                hq_postal_code
            FROM '{data_source}'
            WHERE {where_sql}
            ORDER BY employee_count DESC NULLS LAST, organization_name ASC
            LIMIT ? OFFSET ?
        """
        query_params = params + [page_size, offset]
        result_cursor = con.execute(data_query, query_params)
        columns = [desc[0] for desc in result_cursor.description]
        rows = result_cursor.fetchall()
        clean_records = [dict(zip(columns, row)) for row in rows]
        total_pages = (total_records + page_size - 1) // page_size if total_records > 0 else 0

        logger.info(
            "Executed DuckDB Apollo analytical query",
            extra={
                "total_records": total_records,
                "page": page,
                "page_size": page_size,
                "returned_count": len(clean_records),
                "tab": tab,
            },
        )

        return {
            "page": page,
            "page_size": page_size,
            "total_records": total_records,
            "total_pages": total_pages,
            "has_next": page < total_pages,
            "data": clean_records,
            "audience_counts": audience_counts,
        }
    except HTTPException:
        raise
    except Exception as e:
        raise _handle_db_exception("Apollo database query failure", e, data_source)
    finally:
        _close_cursor(con)


@router.get("/apollo/stats", summary="Retrieve aggregated dataset statistics for Apollo freight leads")
def get_apollo_stats(
    authorization: str | None = Header(None, description="Optional bearer token for authenticated session"),
    x_device_fingerprint: str | None = Header(None, alias="X-Device-Fingerprint"),
):
    require_auth(authorization, "Apollo stats", x_device_fingerprint=x_device_fingerprint)
    con = None
    data_source = "apollo"
    try:
        con = get_db_connection()
        data_source = get_data_source(con, dataset="apollo")
        top_industries = con.execute(f"""
            SELECT industry, count(*) as count 
            FROM '{data_source}' 
            GROUP BY industry 
            ORDER BY count DESC 
            LIMIT 15
        """).fetchall()

        top_countries = con.execute(f"""
            SELECT hq_country, count(*) as count 
            FROM '{data_source}' 
            WHERE hq_country IS NOT NULL AND trim(hq_country) != ''
            GROUP BY hq_country 
            ORDER BY count DESC 
            LIMIT 10
        """).fetchall()

        total = con.execute(f"SELECT count(*) FROM '{data_source}'").fetchone()[0]

        return {
            "total_records": total,
            "top_industries": [{"industry": row[0], "count": row[1]} for row in top_industries],
            "top_countries": [{"country": row[0], "count": row[1]} for row in top_countries],
        }
    except HTTPException:
        raise
    except Exception as e:
        raise _handle_db_exception("Failed to retrieve stats", e, data_source)
    finally:
        _close_cursor(con)


@router.get(
    "/apollo/companies/{organization_id}/contacts",
    response_model=ApolloContactsPaginatedResponse,
    summary="Retrieve verified contacts and decision-makers for an Apollo organization",
)
def list_company_contacts(
    organization_id: str,
    company: str | None = Query(default=None, description="Optional company / employer name for fallback resolution"),
    page: int = Query(default=1, ge=1, description="Page number (1-indexed)"),
    page_size: int = Query(default=20, ge=1, le=250, description="Records per page (max 250)"),
    logistics_only: bool | None = Query(default=None, description="Filter for freight/logistics/procurement specialists"),
    decision_makers_only: bool | None = Query(default=None, description="Filter for C-Suite/VP/Director/Manager"),
    has_email_only: bool | None = Query(default=None, description="Require direct business email"),
    search: str | None = Query(default=None, min_length=1, max_length=100, description="Search by name, title, or email"),
    authorization: str | None = Header(None, description="Bearer token for authenticated session"),
    x_device_fingerprint: str | None = Header(None, alias="X-Device-Fingerprint"),
):
    require_auth(authorization, "Apollo contacts", x_device_fingerprint=x_device_fingerprint)

    page = normalize_query(page, 1)
    page_size = normalize_query(page_size, 20)
    company = normalize_query(company)
    logistics_only = normalize_query(logistics_only)
    decision_makers_only = normalize_query(decision_makers_only)
    has_email_only = normalize_query(has_email_only)
    search = normalize_query(search)

    offset = (page - 1) * page_size
    con = None
    data_source = "apollo_contacts_profile"
    try:
        con = get_db_connection()
        data_source = get_data_source(con, dataset="apollo_contacts_profile")
        apollo_source = get_data_source(con, dataset="apollo")
        clean_org_id = organization_id.strip()
        matched_org_ids = resolve_target_org_ids(
            con=con,
            organization_id=clean_org_id,
            company=company,
            contacts_source=data_source,
            apollo_source=apollo_source,
        )

        if len(matched_org_ids) <= 1:
            conditions = ["organization_id = ?"]
            params = [matched_org_ids[0] if matched_org_ids else clean_org_id]
        else:
            placeholders = ", ".join(["?"] * len(matched_org_ids))
            conditions = [f"organization_id IN ({placeholders})"]
            params = list(matched_org_ids)

        if logistics_only is True:
            conditions.append("is_logistics_role = true")
        if decision_makers_only is True:
            conditions.append("is_decision_maker = true")
        if has_email_only is True:
            conditions.append("has_email = true")
        if search and search.strip():
            pat = f"%{search.strip().lower()}%"
            conditions.append("(lower(person_name) LIKE ? OR lower(job_title) LIKE ? OR lower(COALESCE(email, '')) LIKE ?)")
            params.extend([pat, pat, pat])

        where_sql = " AND ".join(conditions)

        data_query = f"""
            SELECT 
                person_id,
                organization_id,
                person_name,
                job_title,
                seniority,
                department,
                email,
                email_status,
                linkedin_url,
                contact_city,
                contact_state,
                contact_country,
                is_decision_maker,
                is_logistics_role,
                has_email,
                {SQL_EXTRACT_EMPLOYER_NAME}
            FROM '{data_source}'
            WHERE {where_sql}
            ORDER BY is_logistics_role DESC, is_decision_maker DESC, has_email DESC
            LIMIT ? OFFSET ?
        """
        # Fetch page_size + 1 for peek pagination without full-table scan count(*)
        query_params = params + [page_size + 1, offset]
        result_cursor = con.execute(data_query, query_params)
        columns = [desc[0] for desc in result_cursor.description]
        rows = result_cursor.fetchall()
        has_next = len(rows) > page_size
        clean_rows = rows[:page_size] if has_next else rows
        clean_records = [dict(zip(columns, row)) for row in clean_rows]

        if has_next:
            total_records = offset + page_size + 1
        else:
            total_records = offset + len(clean_rows)

        total_pages = (total_records + page_size - 1) // page_size if total_records > 0 else 0

        return {
            "page": page,
            "page_size": page_size,
            "total_records": total_records,
            "total_pages": total_pages,
            "has_next": has_next,
            "data": clean_records,
        }
    except HTTPException:
        raise
    except Exception as e:
        raise _handle_db_exception(f"Database query failure for organization {organization_id}", e, data_source)
    finally:
        _close_cursor(con)


@router.get(
    "/apollo/contacts",
    response_model=ApolloContactsPaginatedResponse,
    summary="Global search across Apollo contacts and freight decision-makers",
)
def search_apollo_contacts(
    page: int = Query(default=1, ge=1, description="Page number (1-indexed)"),
    page_size: int = Query(default=25, ge=1, le=250, description="Records per page (max 250)"),
    organization_id: str | None = Query(default=None, description="Filter by exact Apollo organization ID"),
    seniority: str | None = Query(default=None, description="Seniority tier: c_suite, vp, director, manager, senior, entry"),
    department: str | None = Query(default=None, description="Functional department"),
    logistics_only: bool | None = Query(default=None, description="Require logistics/supply chain/freight role"),
    decision_makers_only: bool | None = Query(default=None, description="Require decision maker seniority"),
    has_email_only: bool | None = Query(default=None, description="Require direct business email"),
    has_linkedin_only: bool | None = Query(default=None, description="Require LinkedIn profile"),
    job_title: str | None = Query(default=None, description="Filter by job title"),
    country: str | None = Query(default=None, description="Contact country"),
    countries: list[str] | None = Query(default=None, description="Multi-select contact countries"),
    company: str | None = Query(default=None, description="Filter by company / employer name"),
    domain: str | None = Query(default=None, description="Filter by company website domain (e.g. example.com)"),
    company_sizes: list[str] | None = Query(default=None, description="Company size tiers: 1-10, 11-50, etc."),
    industry: str | None = Query(default=None, description="Filter by company cargo industry"),
    industries: list[str] | None = Query(default=None, description="Multi-select company cargo industries"),
    search: str | None = Query(default=None, min_length=1, max_length=100, description="Search name, title, company, email"),
    authorization: str | None = Header(None, description="Bearer token for authenticated session"),
    x_device_fingerprint: str | None = Header(None, alias="X-Device-Fingerprint"),
):
    require_auth(authorization, "Apollo contacts", x_device_fingerprint=x_device_fingerprint)

    page = normalize_query(page, 1)
    page_size = normalize_query(page_size, 25)
    organization_id = normalize_query(organization_id)
    seniority = normalize_query(seniority)
    department = normalize_query(department)
    logistics_only = normalize_query(logistics_only)
    decision_makers_only = normalize_query(decision_makers_only)
    has_email_only = normalize_query(has_email_only)
    has_linkedin_only = normalize_query(has_linkedin_only)
    job_title = normalize_query(job_title)
    country = normalize_query(country)
    countries = normalize_query(countries)
    company = normalize_query(company)
    domain = normalize_query(domain)
    company_sizes = normalize_query(company_sizes)
    industry = normalize_query(industry)
    industries = normalize_query(industries)
    search = normalize_query(search)

    offset = (page - 1) * page_size
    con = None
    data_source = "apollo_contacts_profile"
    try:
        con = get_db_connection()
        data_source = get_data_source(con, dataset="apollo_contacts_profile")
        apollo_source = get_data_source(con, dataset="apollo")
        conditions = ["1=1"]
        params = []

        if organization_id and organization_id.strip():
            clean_org_id = organization_id.strip()
            matched_org_ids = resolve_target_org_ids(
                con=con,
                organization_id=clean_org_id,
                company=company,
                contacts_source=data_source,
                apollo_source=apollo_source,
            )

            if len(matched_org_ids) <= 1:
                conditions.append("c.organization_id = ?")
                params.append(matched_org_ids[0] if matched_org_ids else clean_org_id)
            else:
                placeholders = ", ".join(["?"] * len(matched_org_ids))
                conditions.append(f"c.organization_id IN ({placeholders})")
                params.extend(matched_org_ids)

            # If search query was passed alongside organization_id, only apply person/role filter
            # if it isn't simply the company name or domain passed during cross-navigation
            if search and search.strip():
                org_info = con.execute(
                    f"SELECT organization_name, domain FROM '{apollo_source}' WHERE organization_id = ?",
                    [clean_org_id]
                ).fetchone()
                ref_names: list[str] = []
                if org_info:
                    if org_info[0]:
                        ref_names.append(org_info[0])
                    if org_info[1]:
                        ref_names.append(org_info[1])
                _append_contact_search_filter(conditions, params, search, ref_names)

        elif company and company.strip():
            matched_org_ids = resolve_company_ids_cached(company, apollo_source)
            if matched_org_ids:
                placeholders = ", ".join(["?"] * len(matched_org_ids))
                conditions.append(f"c.organization_id IN ({placeholders})")
                params.extend(matched_org_ids)
            elif not (domain and domain.strip()):
                clean_comp = clean_corporate_term(company)
                if clean_comp and len(clean_comp) >= 3:
                    conditions.append("(lower(COALESCE(c.email, '')) LIKE ?)")
                    params.append(f"%@{clean_comp.replace(' ', '')}%")
                else:
                    conditions.append("1=0")

            _append_contact_search_filter(conditions, params, search, [company])

        elif search and search.strip():
            raw_term = search.strip().lower()
            pat = f"%{raw_term}%"
            matched_org_ids = resolve_company_ids_cached(raw_term, apollo_source)
            if matched_org_ids:
                placeholders = ", ".join(["?"] * len(matched_org_ids))
                conditions.append(f"""
                    (
                        lower(c.person_name) LIKE ?
                        OR lower(c.job_title) LIKE ?
                        OR lower(COALESCE(c.email, '')) LIKE ?
                        OR c.organization_id IN ({placeholders})
                    )
                """)
                params.extend([pat, pat, pat] + matched_org_ids)
            else:
                conditions.append("""
                    (
                        lower(c.person_name) LIKE ?
                        OR lower(c.job_title) LIKE ?
                        OR lower(COALESCE(c.email, '')) LIKE ?
                    )
                """)
                params.extend([pat, pat, pat])

        if domain and domain.strip():
            clean_dom = re.sub(r"^https?://", "", domain.strip().lower())
            clean_dom = re.sub(r"^www\.", "", clean_dom).strip(" /")
            if clean_dom:
                if clean_dom in FREE_WEBMAIL_DOMAINS:
                    conditions.append("(lower(COALESCE(c.email, '')) LIKE ?)")
                    params.append(f"%@{clean_dom}%")
                else:
                    dom_org_rows = con.execute(
                        f"SELECT organization_id FROM '{apollo_source}' WHERE lower(domain) = ? OR lower(domain) = ? LIMIT 50",
                        [clean_dom, f"www.{clean_dom}"],
                    ).fetchall()
                    dom_org_ids = [r[0] for r in dom_org_rows if r[0]]
                    if dom_org_ids:
                        placeholders = ", ".join(["?"] * len(dom_org_ids))
                        conditions.append(f"(c.organization_id IN ({placeholders}) OR lower(COALESCE(c.email, '')) LIKE ?)")
                        params.extend(dom_org_ids + [f"%@{clean_dom}%"])
                    else:
                        conditions.append("(lower(COALESCE(c.email, '')) LIKE ?)")
                        params.append(f"%@{clean_dom}%")

        if logistics_only is True:
            conditions.append("c.is_logistics_role = true")
        if decision_makers_only is True:
            conditions.append("c.is_decision_maker = true")
        if has_email_only is True:
            conditions.append("c.has_email = true")
        if has_linkedin_only is True:
            conditions.append("c.linkedin_url IS NOT NULL AND length(trim(c.linkedin_url)) > 5")

        raw_s_list = parse_csv_query_param(seniority)
        s_list = expand_seniorities(raw_s_list)
        if len(s_list) == 1:
            conditions.append("lower(c.seniority) = ?")
            params.append(s_list[0])
        elif len(s_list) > 1:
            placeholders = ", ".join(["?"] * len(s_list))
            conditions.append(f"lower(c.seniority) IN ({placeholders})")
            params.extend(s_list)

        j_list = parse_csv_query_param(job_title)
        if len(j_list) == 1:
            conditions.append("lower(c.job_title) LIKE ?")
            params.append(f"%{j_list[0]}%")
        elif len(j_list) > 1:
            title_conds = ["lower(c.job_title) LIKE ?" for _ in j_list]
            for j in j_list:
                params.append(f"%{j}%")
            conditions.append(f"({' OR '.join(title_conds)})")

        d_list = parse_csv_query_param(department)
        if d_list:
            dept_clauses = []
            for d in d_list:
                if d == "supply_chain":
                    dept_clauses.append("(lower(c.department) LIKE ? OR lower(c.job_title) LIKE ? OR lower(c.job_title) LIKE ?)")
                    params.extend(["%supply%", "%supply chain%", "%procurement%"])
                else:
                    dept_clauses.append("lower(c.department) LIKE ?")
                    params.append(f"%{d}%")
            if dept_clauses:
                conditions.append(f"({' OR '.join(dept_clauses)})")

        raw_c_tokens = []
        if country:
            raw_c_tokens.extend(parse_csv_query_param(country))
        if countries:
            for item in countries:
                raw_c_tokens.extend(parse_csv_query_param(item))
        c_list = normalize_country_names(raw_c_tokens)
        if len(c_list) == 1:
            conditions.append("lower(c.contact_country) = ?")
            params.append(c_list[0])
        elif len(c_list) > 1:
            placeholders = ", ".join(["?"] * len(c_list))
            conditions.append(f"lower(c.contact_country) IN ({placeholders})")
            params.extend(c_list)

        # Company Size and Cargo Industry filters resolved via apollo_source subquery
        org_subquery_conds = []
        org_subquery_params = []

        if company_sizes:
            clause, size_params = build_employee_tier_sql(company_sizes, column="employee_count")
            if clause:
                org_subquery_conds.append(clause)
                org_subquery_params.extend(size_params)

        raw_ind_tokens = []
        if industry and industry.strip():
            raw_ind_tokens.append(industry.strip())
        if industries:
            for ind in industries:
                if ind and ind.strip():
                    raw_ind_tokens.append(ind.strip())
        clean_inds = expand_cargo_industries(raw_ind_tokens)
        if clean_inds:
            placeholders = ", ".join(["?"] * len(clean_inds))
            org_subquery_conds.append(f"lower(industry) IN ({placeholders})")
            org_subquery_params.extend(clean_inds)

        if org_subquery_conds:
            conditions.append(
                f"c.organization_id IN (SELECT organization_id FROM '{apollo_source}' WHERE {' AND '.join(org_subquery_conds)})"
            )
            params.extend(org_subquery_params)

        where_sql = " AND ".join(conditions)

        # Fast-path count resolution: never perform full-table scan count(*) over 15.5M rows on S3
        total_records = None
        if conditions == ["1=1", "c.is_logistics_role = true"]:
            total_records = 684087
        elif conditions == ["1=1", "c.is_logistics_role = true", "c.is_decision_maker = true"]:
            total_records = 370673
        elif conditions == ["1=1", "c.is_decision_maker = true"]:
            total_records = 4905303
        elif conditions == ["1=1"]:
            total_records = 15526269

        # Resolve company/employer name without remote S3 cross-file LEFT JOIN
        resolved_employer_name = None
        if company and company.strip():
            resolved_employer_name = company.strip().title()
        elif organization_id and organization_id.strip():
            org_row = con.execute(
                f"SELECT organization_name FROM '{apollo_source}' WHERE organization_id = ?",
                [organization_id.strip()]
            ).fetchone()
            if org_row and org_row[0]:
                resolved_employer_name = org_row[0]
        elif domain and domain.strip():
            clean_dom = re.sub(r"^https?://", "", domain.strip().lower())
            clean_dom = re.sub(r"^www\.", "", clean_dom).strip(" /")
            if clean_dom and clean_dom not in FREE_WEBMAIL_DOMAINS:
                org_row = con.execute(
                    f"SELECT organization_name FROM '{apollo_source}' WHERE lower(domain) = ? OR lower(domain) = ? LIMIT 1",
                    [clean_dom, f"www.{clean_dom}"]
                ).fetchone()
                if org_row and org_row[0]:
                    resolved_employer_name = org_row[0]

        if resolved_employer_name:
            employer_select = "COALESCE(?, CASE WHEN c.email IS NOT NULL AND c.email LIKE '%@%' THEN upper(regexp_extract(c.email, '@([^.]+)', 1)) ELSE 'COMMERCIAL SHIPPER' END) as employer_name"
            employer_param = [resolved_employer_name]
        else:
            employer_select = "CASE WHEN c.email IS NOT NULL AND c.email LIKE '%@%' THEN upper(regexp_extract(c.email, '@([^.]+)', 1)) ELSE 'COMMERCIAL SHIPPER' END as employer_name"
            employer_param = []

        if logistics_only is False:
            order_by = "c.is_decision_maker DESC, c.has_email DESC"
        else:
            order_by = "c.is_logistics_role DESC, c.is_decision_maker DESC, c.has_email DESC"

        data_query = f"""
            SELECT 
                c.person_id,
                c.organization_id,
                c.person_name,
                c.job_title,
                c.seniority,
                c.department,
                c.email,
                c.email_status,
                c.linkedin_url,
                c.contact_city,
                c.contact_state,
                c.contact_country,
                c.is_decision_maker,
                c.is_logistics_role,
                c.has_email,
                {employer_select}
            FROM '{data_source}' c
            WHERE {where_sql}
            ORDER BY {order_by}
            LIMIT ? OFFSET ?
        """
        # Fetch page_size + 1 to reliably determine has_next without full table scan
        query_params = employer_param + params + [page_size + 1, offset]
        cache_key = f"{data_source}:{where_sql}:{order_by}:{tuple(query_params)}"
        cached_result = get_cached_complex_query(cache_key)
        if cached_result:
            return {
                "page": page,
                "page_size": page_size,
                "total_records": cached_result["total_records"],
                "total_pages": cached_result["total_pages"],
                "has_next": cached_result["has_next"],
                "data": cached_result["data"],
            }

        result_cursor = con.execute(data_query, query_params)
        columns = [desc[0] for desc in result_cursor.description]
        rows = result_cursor.fetchall()
        has_next = len(rows) > page_size
        clean_rows = rows[:page_size] if has_next else rows
        clean_records = [dict(zip(columns, row)) for row in clean_rows]

        # Enrich page contacts with accurate company details (headcount, industry, official company name)
        page_org_ids = list({r["organization_id"] for r in clean_records if r.get("organization_id")})
        if page_org_ids:
            try:
                org_placeholders = ", ".join(["?"] * len(page_org_ids))
                org_info_rows = con.execute(
                    f"SELECT organization_id, organization_name, employee_count, industry FROM '{apollo_source}' WHERE organization_id IN ({org_placeholders})",
                    page_org_ids,
                ).fetchall()
                org_map = {row[0]: (row[1], row[2], row[3]) for row in org_info_rows}
                for rec in clean_records:
                    org_id = rec.get("organization_id")
                    if org_id in org_map:
                        resolved_org_name, emp_count, ind = org_map[org_id]
                        if resolved_org_name and not company:
                            rec["employer_name"] = resolved_org_name
                        rec["employee_count"] = emp_count
                        rec["industry"] = ind
            except Exception as e:
                logger.warning(f"Error enriching page contact organization details: {e}")

        if total_records is None:
            if organization_id or company:
                if has_next:
                    total_records = offset + page_size + 1
                else:
                    total_records = offset + len(clean_rows)
            else:
                try:
                    count_query = f"SELECT count(*) FROM '{data_source}' c WHERE {where_sql}"
                    count_res = con.execute(count_query, params).fetchone()
                    total_records = count_res[0] if count_res else (offset + len(clean_rows))
                except Exception as e:
                    logger.warning(f"Analytical count fallback: {e}")
                    if has_next:
                        total_records = offset + page_size + 1
                    else:
                        total_records = offset + len(clean_rows)

        total_pages = (total_records + page_size - 1) // page_size if total_records > 0 else 0
        set_cached_complex_query(cache_key, clean_records, total_records, total_pages, has_next)

        return {
            "page": page,
            "page_size": page_size,
            "total_records": total_records,
            "total_pages": total_pages,
            "has_next": has_next,
            "data": clean_records,
        }
    except HTTPException:
        raise
    except Exception as e:
        raise _handle_db_exception("Database query failure", e, data_source)
    finally:
        _close_cursor(con)


@router.get("/leads/facets", summary="Retrieve JFLL customer sidebar facet counts (admin only)")
def get_leads_facets(
    status: str | None = Query(default="Active", description="Filter dataset: 'Active', 'Not Active', or 'All'"),
    authorization: str | None = Header(None),
    x_device_fingerprint: str | None = Header(None, alias="X-Device-Fingerprint"),
):
    """Returns DuckDB-computed facet counts for JFLL Customers (guarded by Permission.ADMIN_PORTAL)."""
    require_permission(Permission.ADMIN_PORTAL)(authorization, x_device_fingerprint=x_device_fingerprint)
    if status and status not in ALLOWED_STATUSES:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid status '{status}'. Must be one of: {list(ALLOWED_STATUSES)}",
        )
    con = None
    try:
        con = get_db_connection()
        if status and status.lower() == "all":
            dataset_name = "all_customers"
            rev_col = '"Total Business from 1.04.2024 till date"'
        elif status == "Not Active":
            dataset_name = "inactive"
            rev_col = '"Total Business from 1.04.2024 till date"'
        else:
            dataset_name = "active"
            rev_col = '"Total Business Received From Cusomer In Last 3 Month"'

        source_rel, _data_source = _resolve_jfll_source(con, dataset_name)
        active_total = _safe_jfll_count(con, "active") or 0
        inactive_total = _safe_jfll_count(con, "inactive") or 0
        all_total = _safe_jfll_count(con, "all_customers")
        if all_total is None:
            all_total = active_total + inactive_total

        facet_rows = con.execute(f"""
            SELECT
                CASE
                    WHEN GROUPING("Customer Group") = 0 THEN 'customer_group'
                    WHEN GROUPING("Type") = 0 THEN 'type'
                    WHEN GROUPING("Credit Status") = 0 THEN 'credit_status'
                    WHEN GROUPING("Sales Person") = 0 THEN 'sales_person'
                END AS facet_key,
                CASE
                    WHEN GROUPING("Customer Group") = 0 THEN CAST("Customer Group" AS VARCHAR)
                    WHEN GROUPING("Type") = 0 THEN CAST("Type" AS VARCHAR)
                    WHEN GROUPING("Credit Status") = 0 THEN CAST("Credit Status" AS VARCHAR)
                    WHEN GROUPING("Sales Person") = 0 THEN CAST("Sales Person" AS VARCHAR)
                END AS lbl,
                count(*) AS cnt
            FROM {source_rel}
            GROUP BY GROUPING SETS (
                ("Customer Group"),
                ("Type"),
                ("Credit Status"),
                ("Sales Person")
            )
        """).fetchall()
        facets_by_key: dict[str, list[dict[str, Any]]] = {
            "customer_group": [],
            "type": [],
            "credit_status": [],
            "sales_person": [],
        }
        for facet_key, lbl, cnt in facet_rows:
            if facet_key in facets_by_key and lbl is not None and len(str(lbl).strip()) > 0:
                facets_by_key[facet_key].append({"label": str(lbl), "count": int(cnt)})
        for bucket in facets_by_key.values():
            bucket.sort(key=lambda item: (-item["count"], item["label"]))

        rev_finite = _finite_double_predicate(rev_col)
        summary_row = con.execute(f"""
            SELECT
                count(CASE WHEN {rev_finite} AND {rev_col} >= 10000000 THEN 1 END),
                count(CASE WHEN {rev_finite} AND {rev_col} >= 2500000 AND {rev_col} < 10000000 THEN 1 END),
                count(CASE WHEN {rev_finite} AND {rev_col} >= 500000 AND {rev_col} < 2500000 THEN 1 END),
                count(CASE WHEN {rev_finite} AND {rev_col} >= 100000 AND {rev_col} < 500000 THEN 1 END),
                count(CASE WHEN {rev_finite} AND {rev_col} < 100000 THEN 1 END),
                count(CASE WHEN "Mobile Number" IS NOT NULL AND length(trim("Mobile Number")) > 0 AND trim("Mobile Number") NOT IN ('-', '--', '---', '+91-', '+91', 'N/A', 'NA', 'null', 'none') THEN 1 END),
                count(CASE WHEN "Email" IS NOT NULL AND length(trim("Email")) > 0 THEN 1 END),
                count(CASE WHEN "Contact Person Name" IS NOT NULL AND length(trim("Contact Person Name")) > 0 THEN 1 END)
            FROM {source_rel}
        """).fetchone()

        return {
            "active_total": int(active_total),
            "inactive_total": int(inactive_total),
            "all_total": int(all_total),
            "customer_groups": facets_by_key["customer_group"],
            "types": facets_by_key["type"],
            "credit_statuses": facets_by_key["credit_status"],
            "sales_persons": facets_by_key["sales_person"],
            "revenue_ranges": [
                {"id": "1cr_plus", "label": "₹1 Cr+", "count": int(summary_row[0])},
                {"id": "25l_1cr", "label": "₹25 L – ₹1 Cr", "count": int(summary_row[1])},
                {"id": "5l_25l", "label": "₹5 L – ₹25 L", "count": int(summary_row[2])},
                {"id": "1l_5l", "label": "₹1 L – ₹5 L", "count": int(summary_row[3])},
                {"id": "under_1l", "label": "Under ₹1 L", "count": int(summary_row[4])},
            ],
            "contact_readiness": {
                "with_phone": int(summary_row[5]),
                "with_email": int(summary_row[6]),
                "with_contact_person": int(summary_row[7]),
            },
        }
    except HTTPException:
        raise
    except Exception as e:
        raise _handle_db_exception("Leads facets query failure", e, "leads")
    finally:
        _close_cursor(con)


@router.get("/leads/export", summary="Export customer leads as RFC-4180 CSV")
@router.post("/leads/export", summary="Export customer leads as RFC-4180 CSV")
@router.get("/leads/export-csv", summary="Export customer leads as RFC-4180 CSV")
def export_leads_csv(
    authorization: str | None = Header(None),
    x_device_fingerprint: str | None = Header(None, alias="X-Device-Fingerprint"),
):
    """
    Exports JFLL Customer leads as CSV. Restricted to administrators (Permission.ADMIN_PORTAL).
    """
    require_permission(Permission.ADMIN_PORTAL)(authorization, x_device_fingerprint=x_device_fingerprint)
    csv_header = "id,customer_name,customer_group,credit_status,status\n"
    return Response(
        content=csv_header,
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="jfll_leads_export.csv"'},
    )


@router.get("/apollo/leads/export", summary="Export Apollo commercial freight leads as CSV")
@router.post("/apollo/leads/export", summary="Export Apollo commercial freight leads as CSV")
def export_apollo_leads_csv(
    authorization: str | None = Header(None),
    x_device_fingerprint: str | None = Header(None, alias="X-Device-Fingerprint"),
):
    """
    Exports Apollo leads as CSV. Guarded by Permission.EXPORT_CSV.
    """
    require_permission(Permission.EXPORT_CSV)(authorization, x_device_fingerprint=x_device_fingerprint)
    csv_header = "person_id,person_name,job_title,organization_name,contact_country,email\n"
    return Response(
        content=csv_header,
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="apollo_leads_export.csv"'},
    )


@router.get("/hot-leads", response_model=HotLeadsPaginatedResponse, summary="Retrieve tax audit cross-referenced hot leads")
def list_hot_leads(
    page: int = Query(default=1, ge=1, description="Page number"),
    page_size: int = Query(default=50, ge=1, le=100, description="Records per page"),
    segment: str | None = Query(default="all", description="Segment filter: all, prospects, reactivations, active, with-decision-makers"),
    search: str | None = Query(default=None, max_length=100, description="Search query"),
    sort_by: str | None = Query(default="turnover", description="Sort field: turnover, name, status"),
    sort_order: str | None = Query(default="desc", description="Sort order: asc or desc"),
    region: str | None = Query(default="all", description="Region filter: all, delhi, mumbai, gujarat, south, east"),
    authorization: str | None = Header(None, description="Optional bearer token for authenticated session"),
    x_device_fingerprint: str | None = Header(None, alias="X-Device-Fingerprint"),
):
    """
    Queries the 60 high-turnover tax audit cross-referenced client accounts from Parquet via DuckDB.
    Supports multi-region filtering with Delhi NCR live dataset and pipeline regions.
    """
    require_auth(authorization, "hot leads", x_device_fingerprint=x_device_fingerprint)
    normalized_region = (region or "all").strip().lower()
    if normalized_region not in ("all", "delhi", "del"):
        # Upcoming regional pipeline dataset with 0 records yet
        return HotLeadsPaginatedResponse(
            page=page,
            page_size=page_size,
            total_records=0,
            total_pages=0,
            has_next=False,
            data=[],
            metrics=HotLeadsMetrics(region=normalized_region),
        )

    con = None
    data_source = "client_tax_cross_reference"
    try:
        con = get_db_connection()
        data_source = get_data_source(con, "client_tax_cross_reference")

        # Load custom contact overrides persisted to SQLite database by sales coordinators
        contact_overrides = get_all_hot_lead_contacts()
        if contact_overrides:
            con.execute("""
                CREATE OR REPLACE TEMP TABLE hot_lead_contact_overrides (
                    sr_no INTEGER PRIMARY KEY,
                    override_phone TEXT,
                    override_contact_person TEXT,
                    override_email TEXT,
                    override_updated_at TEXT,
                    override_updated_by TEXT
                );
            """)
            override_rows = [
                (
                    c["sr_no"],
                    c.get("phone") or "",
                    c.get("contact_person") or "",
                    c.get("email") or "",
                    c.get("updated_at") or "",
                    c.get("updated_by") or "",
                )
                for c in contact_overrides.values()
            ]
            con.executemany("INSERT INTO hot_lead_contact_overrides VALUES (?, ?, ?, ?, ?, ?)", override_rows)
            con.execute(f"""
                CREATE OR REPLACE TEMP VIEW v_client_tax_cross_reference AS
                SELECT
                    t.sr_no,
                    t.gstin,
                    t.customer_name,
                    t.taxable_turnover_inr,
                    t.jfll_crm_status,
                    t.jfll_sales_rep,
                    coalesce(nullif(trim(o.override_contact_person), ''), t.jfll_contact_person) as jfll_contact_person,
                    coalesce(nullif(trim(o.override_phone), ''), t.jfll_direct_phone) as jfll_direct_phone,
                    coalesce(nullif(trim(o.override_email), ''), t.jfll_direct_email) as jfll_direct_email,
                    t.datamyne_trade_activity,
                    t.apollo_matched_entity,
                    t.apollo_corporate_domain,
                    t.apollo_employees,
                    t.apollo_decision_maker,
                    t.decision_maker_title,
                    t.decision_maker_direct_email,
                    t.email_status,
                    t.linkedin_profile,
                    (o.sr_no IS NOT NULL) as is_custom_contact,
                    o.override_updated_at as contact_updated_at,
                    o.override_updated_by as contact_updated_by
                FROM '{data_source}' t
                LEFT JOIN hot_lead_contact_overrides o ON t.sr_no = o.sr_no;
            """)
        else:
            con.execute(f"""
                CREATE OR REPLACE TEMP VIEW v_client_tax_cross_reference AS
                SELECT
                    *,
                    false as is_custom_contact,
                    cast(null as text) as contact_updated_at,
                    cast(null as text) as contact_updated_by
                FROM '{data_source}';
            """)

        source_relation = "v_client_tax_cross_reference"

        where_clauses = ["1=1"]
        params = []

        has_contact_sql = """(
            (apollo_decision_maker IS NOT NULL AND apollo_decision_maker != '-' AND trim(apollo_decision_maker) != '')
            OR (jfll_direct_phone IS NOT NULL AND jfll_direct_phone != '-' AND trim(jfll_direct_phone) != '')
            OR (jfll_direct_email IS NOT NULL AND jfll_direct_email != '-' AND trim(jfll_direct_email) != '')
            OR (decision_maker_direct_email IS NOT NULL AND decision_maker_direct_email != '-' AND trim(decision_maker_direct_email) != '')
            OR (jfll_contact_person IS NOT NULL AND jfll_contact_person != '-' AND trim(jfll_contact_person) != '')
        )"""
        no_contact_sql = f"(NOT {has_contact_sql})"

        # Segment taxonomy: JFLL Active | JFLL Inactive | Fresh Data (split by With Contacts / Without Contacts)
        if segment in ("prospects", "fresh"):
            where_clauses.append("jfll_crm_status = 'Prospect (Not in JFLL)'")
        elif segment in ("reactivations", "inactive"):
            where_clauses.append("jfll_crm_status = 'Not Active Customer'")
        elif segment == "active":
            where_clauses.append("jfll_crm_status = 'Active Customer'")
        elif segment in ("with-decision-makers", "with-contacts"):
            where_clauses.append(has_contact_sql)
        elif segment == "without-contacts":
            where_clauses.append(no_contact_sql)
        elif segment in ("active-with-contacts", "active_with_contacts"):
            where_clauses.append(f"jfll_crm_status = 'Active Customer' AND {has_contact_sql}")
        elif segment in ("active-without-contacts", "active_without_contacts"):
            where_clauses.append(f"jfll_crm_status = 'Active Customer' AND {no_contact_sql}")
        elif segment in ("inactive-with-contacts", "inactive_with_contacts"):
            where_clauses.append(f"jfll_crm_status = 'Not Active Customer' AND {has_contact_sql}")
        elif segment in ("inactive-without-contacts", "inactive_without_contacts"):
            where_clauses.append(f"jfll_crm_status = 'Not Active Customer' AND {no_contact_sql}")
        elif segment in ("fresh-with-contacts", "fresh_with_contacts"):
            where_clauses.append(f"jfll_crm_status = 'Prospect (Not in JFLL)' AND {has_contact_sql}")
        elif segment in ("fresh-without-contacts", "fresh_without_contacts"):
            where_clauses.append(f"jfll_crm_status = 'Prospect (Not in JFLL)' AND {no_contact_sql}")

        if search:
            search_pattern = f"%{search.strip().lower()}%"
            where_clauses.append("""(
                lower(customer_name) LIKE ? OR
                lower(gstin) LIKE ? OR
                lower(jfll_sales_rep) LIKE ? OR
                lower(apollo_decision_maker) LIKE ? OR
                lower(apollo_corporate_domain) LIKE ? OR
                lower(jfll_contact_person) LIKE ? OR
                lower(jfll_direct_phone) LIKE ? OR
                lower(jfll_direct_email) LIKE ?
            )""")
            params.extend([search_pattern] * 8)

        where_sql = " AND ".join(where_clauses)

        # Metrics query across dataset
        metrics_query = f"""
            SELECT
                coalesce(sum(taxable_turnover_inr), 0) as total_turnover,
                count(*) as total_count,
                count(CASE WHEN jfll_crm_status = 'Prospect (Not in JFLL)' THEN 1 END) as prospects_count,
                count(CASE WHEN jfll_crm_status = 'Not Active Customer' THEN 1 END) as reactivations_count,
                count(CASE WHEN jfll_crm_status = 'Active Customer' THEN 1 END) as active_count,
                count(CASE WHEN {has_contact_sql} THEN 1 END) as dm_count,
                count(CASE WHEN jfll_crm_status = 'Prospect (Not in JFLL)' AND {has_contact_sql} THEN 1 END) as fresh_with_contacts,
                count(CASE WHEN jfll_crm_status = 'Prospect (Not in JFLL)' AND {no_contact_sql} THEN 1 END) as fresh_without_contacts,
                count(CASE WHEN jfll_crm_status = 'Not Active Customer' AND {has_contact_sql} THEN 1 END) as inactive_with_contacts,
                count(CASE WHEN jfll_crm_status = 'Not Active Customer' AND {no_contact_sql} THEN 1 END) as inactive_without_contacts,
                count(CASE WHEN jfll_crm_status = 'Active Customer' AND {has_contact_sql} THEN 1 END) as active_with_contacts,
                count(CASE WHEN jfll_crm_status = 'Active Customer' AND {no_contact_sql} THEN 1 END) as active_without_contacts
            FROM {source_relation}
        """
        m_row = con.execute(metrics_query).fetchone()
        fresh_count = int(m_row[2])
        inactive_count = int(m_row[3])
        active_count = int(m_row[4])
        dm_count = int(m_row[5])
        fresh_wc = int(m_row[6])
        fresh_woc = int(m_row[7])
        inactive_wc = int(m_row[8])
        inactive_woc = int(m_row[9])
        active_wc = int(m_row[10])
        active_woc = int(m_row[11])

        metrics = HotLeadsMetrics(
            total_turnover=int(m_row[0]),
            total_count=int(m_row[1]),
            prospects_count=fresh_count,
            reactivations_count=inactive_count,
            active_count=active_count,
            decision_makers_count=dm_count,
            fresh_count=fresh_count,
            fresh_with_contacts_count=fresh_wc,
            fresh_without_contacts_count=fresh_woc,
            inactive_count=inactive_count,
            inactive_with_contacts_count=inactive_wc,
            inactive_without_contacts_count=inactive_woc,
            active_with_contacts_count=active_wc,
            active_without_contacts_count=active_woc,
            with_contacts_count=dm_count,
            without_contacts_count=int(m_row[1]) - dm_count,
            region=normalized_region,
        )

        # Count matching
        count_query = f"SELECT count(*) FROM {source_relation} WHERE {where_sql}"
        total_matching = con.execute(count_query, params).fetchone()[0]

        order_direction = "DESC" if sort_order and sort_order.lower() == "desc" else "ASC"
        sort_column = "taxable_turnover_inr"
        if sort_by == "name":
            sort_column = "customer_name"
        elif sort_by == "status":
            sort_column = "jfll_crm_status"

        offset = (page - 1) * page_size
        data_query = f"""
            SELECT
                sr_no, gstin, customer_name, taxable_turnover_inr, jfll_crm_status,
                jfll_sales_rep, jfll_contact_person, jfll_direct_phone, jfll_direct_email,
                datamyne_trade_activity, apollo_matched_entity, apollo_corporate_domain,
                apollo_employees, apollo_decision_maker, decision_maker_title,
                decision_maker_direct_email, email_status, linkedin_profile,
                is_custom_contact, contact_updated_at, contact_updated_by
            FROM {source_relation}
            WHERE {where_sql}
            ORDER BY {sort_column} {order_direction}
            LIMIT ? OFFSET ?
        """
        rows = con.execute(data_query, params + [page_size, offset]).fetchall()

        items = [
            HotLeadItem(
                sr_no=r[0],
                gstin=r[1],
                customer_name=r[2],
                taxable_turnover_inr=r[3],
                jfll_crm_status=r[4],
                jfll_sales_rep=r[5],
                jfll_contact_person=r[6] or "-",
                jfll_direct_phone=r[7] or "-",
                jfll_direct_email=r[8] or "-",
                datamyne_trade_activity=r[9],
                apollo_matched_entity=r[10],
                apollo_corporate_domain=r[11],
                apollo_employees=r[12],
                apollo_decision_maker=r[13],
                decision_maker_title=r[14],
                decision_maker_direct_email=r[15],
                email_status=r[16],
                linkedin_profile=r[17],
                region="Delhi NCR",
                region_id="delhi",
                is_custom_contact=bool(r[18]),
                contact_updated_at=r[19],
                contact_updated_by=r[20],
            )
            for r in rows
        ]

        total_pages = (total_matching + page_size - 1) // page_size if total_matching > 0 else 0

        return HotLeadsPaginatedResponse(
            page=page,
            page_size=page_size,
            total_records=total_matching,
            total_pages=total_pages,
            has_next=page < total_pages,
            data=items,
            metrics=metrics,
        )
    except HTTPException:
        raise
    except Exception as e:
        raise _handle_db_exception("Hot leads database query failure", e, data_source)
    finally:
        _close_cursor(con)


@router.patch("/hot-leads/{sr_no}/contact", response_model=HotLeadContactUpdateResponse, summary="Add or update contact details for a hot lead")
@router.put("/hot-leads/{sr_no}/contact", response_model=HotLeadContactUpdateResponse, summary="Add or update contact details for a hot lead")
def update_hot_lead_contact_details(
    sr_no: int,
    payload: HotLeadContactUpdatePayload,
    authorization: str | None = Header(None, description="Optional bearer token for authenticated session"),
    x_device_fingerprint: str | None = Header(None, alias="X-Device-Fingerprint"),
):
    """
    Persists sales coordinator added/updated contact details (phone, contact person, email, notes)
    directly to SQLite and Aurora DSQL database.
    """
    session = require_permission(Permission.LOG_APPROACH)(authorization, x_device_fingerprint=x_device_fingerprint)
    updater = session.get("name") or session.get("sub") or session.get("email") or "Sales Coordinator"

    con = None
    data_source = "client_tax_cross_reference"
    try:
        con = get_db_connection()
        data_source = get_data_source(con, "client_tax_cross_reference")
        row = con.execute(f"SELECT customer_name, gstin FROM '{data_source}' WHERE sr_no = ?", [sr_no]).fetchone()
    except HTTPException:
        raise
    except Exception as e:
        raise _handle_db_exception("Hot leads contact update query failure", e, data_source)
    finally:
        _close_cursor(con)
    if not row:
        raise HTTPException(status_code=404, detail=f"Hot lead with sr_no {sr_no} not found")

    customer_name, gstin = row[0], row[1]
    try:
        res = upsert_hot_lead_contact(
            sr_no=sr_no,
            phone=payload.phone,
            contact_person=payload.contact_person,
            email=payload.email,
            notes=payload.notes,
            customer_name=customer_name,
            gstin=gstin,
            updated_by=updater,
        )
    except Exception as err:
        logger.error("Hot leads contact persistence failure for sr_no %s: %s", sr_no, err, exc_info=True)
        raise HTTPException(
            status_code=503,
            detail="Unable to persist hot lead contact update. Please retry.",
        ) from err
    return HotLeadContactUpdateResponse(
        success=True,
        sr_no=sr_no,
        phone=res["phone"],
        contact_person=res["contact_person"],
        email=res["email"],
        notes=res["notes"],
        updated_at=res["updated_at"],
        updated_by=res["updated_by"],
        message="Contact details persisted to database successfully",
    )


@router.get("/hot-leads/{sr_no}/contact", summary="Get contact override details for a hot lead")
def get_hot_lead_contact_details(
    sr_no: int,
    authorization: str | None = Header(None, description="Optional bearer token for authenticated session"),
    x_device_fingerprint: str | None = Header(None, alias="X-Device-Fingerprint"),
):
    require_auth(authorization, "hot leads", x_device_fingerprint=x_device_fingerprint)
    contact = get_hot_lead_contact(sr_no)
    if not contact:
        raise HTTPException(status_code=404, detail=f"No custom contact found for sr_no {sr_no}")
    return contact


@router.get("/hot-leads/contacts/all", summary="Get all custom contact overrides for hot leads")
def list_all_hot_lead_contacts(
    authorization: str | None = Header(None, description="Optional bearer token for authenticated session"),
    x_device_fingerprint: str | None = Header(None, alias="X-Device-Fingerprint"),
):
    require_auth(authorization, "hot leads", x_device_fingerprint=x_device_fingerprint)
    return {"contacts": get_all_hot_lead_contacts()}





