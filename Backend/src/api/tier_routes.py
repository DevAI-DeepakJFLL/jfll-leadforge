"""Isolated API router for Tier A / Tier B lead segmentation.
Directly implements Section 1, 6, 7, and 10 of tier_segmentation_spec.md.
Cleanly decoupled from core leads, datamyne, and apollo endpoints.
"""
import os
import re
import threading
import time
from collections import OrderedDict
from typing import Any

from fastapi import APIRouter, Header, HTTPException, Query

from src.api.access_control import ROOT_ADMIN_EMAILS, Permission, has_permission
from src.api.database import get_cached_parquet_path, get_data_source, get_db_connection
from src.api.helpers import (
    _close_cursor,
    _fold_turkish_text,
    _handle_db_exception,
    require_auth,
)
from src.api.logger import logger
from src.services.tier_scoring_engine import evaluate_capacity_threshold


def _authorize_tier_read(authorization: str | None, x_device_fingerprint: str | None) -> dict[str, Any]:
    user = require_auth(authorization, "tiered leads", x_device_fingerprint=x_device_fingerprint)
    user_email = (user.get("sub") or "").strip().lower()
    user_role = (user.get("role") or "").strip()
    if authorization and user_email not in ROOT_ADMIN_EMAILS and not has_permission(user_role, Permission.VIEW_LEADS):
        raise HTTPException(
            status_code=403,
            detail="PERMISSION_DENIED: view_leads requires authorized role privileges.",
        )
    return user


def _resolve_tier_parquet_source(con: Any, dataset: str) -> str:
    try:
        return str(get_cached_parquet_path(dataset))
    except FileNotFoundError:
        return get_data_source(con, dataset)

tier_router = APIRouter(prefix="/api/v1/tiers", tags=["Tier Segmentation"])


def _format_score_breakdown(record: dict[str, Any], pop: bool = False) -> dict[str, int]:
    """Helper to assemble structured score breakdown dictionary from flat row."""
    extractor = record.pop if pop else record.get
    return {
        "frequency_score": extractor("frequency_score", 0),
        "freight_control_score": extractor("freight_control_score", 0),
        "lane_score": extractor("lane_score", 0),
        "commodity_score": extractor("commodity_score", 0),
        "mode_score": extractor("mode_score", 0),
        "volume_trend_score": extractor("volume_trend_score", 0),
        "recency_score": extractor("recency_score", 0),
        "regulated_plant_bonus": extractor("regulated_plant_bonus", 0),
        "cluster_bonus": extractor("cluster_bonus", 0),
    }


_CITY_FOLD_SQL = (
    "replace(replace(replace(replace(replace(replace(replace("
    "lower(d.city), 'i\u0307', 'i'), 'ı', 'i'), 'ş', 's'), 'ğ', 'g'), 'ü', 'u'), 'ö', 'o'), 'ç', 'c')"
)

_AVAILABLE_COLUMNS_CACHE: OrderedDict[tuple[str, int | None], tuple[float, set[str]]] = OrderedDict()
_AVAILABLE_COLUMNS_LOCK = threading.Lock()
_AVAILABLE_COLUMNS_CACHE_MAXSIZE = 64
_AVAILABLE_COLUMNS_TTL_SECONDS = 300.0


def clear_available_columns_cache() -> None:
    """Clear memoized Parquet schema cache (useful for test isolation)."""
    with _AVAILABLE_COLUMNS_LOCK:
        _AVAILABLE_COLUMNS_CACHE.clear()


def _columns_cache_key(parquet_path: Any) -> tuple[str, int | None]:
    path_str = str(parquet_path)
    mtime_ns: int | None = None
    if not path_str.startswith("s3://"):
        try:
            mtime_ns = os.stat(path_str).st_mtime_ns
        except OSError:
            mtime_ns = None
    return (path_str, mtime_ns)


def _get_available_columns(con: Any, parquet_path: Any) -> set[str] | None:
    """Return lowercase column names present in a Parquet file (TTL-memoized), or None on failure."""
    key = _columns_cache_key(parquet_path)
    now = time.time()
    with _AVAILABLE_COLUMNS_LOCK:
        cached = _AVAILABLE_COLUMNS_CACHE.get(key)
        if cached is not None:
            ts, cols = cached
            if now - ts <= _AVAILABLE_COLUMNS_TTL_SECONDS:
                _AVAILABLE_COLUMNS_CACHE.move_to_end(key)
                return set(cols)
            del _AVAILABLE_COLUMNS_CACHE[key]

    try:
        rows = con.execute(f"DESCRIBE SELECT * FROM '{parquet_path}'").fetchall()
        cols = {str(r[0]).lower() for r in rows if r and r[0]}
        if not cols:
            return None
        with _AVAILABLE_COLUMNS_LOCK:
            if key in _AVAILABLE_COLUMNS_CACHE:
                del _AVAILABLE_COLUMNS_CACHE[key]
            elif len(_AVAILABLE_COLUMNS_CACHE) >= _AVAILABLE_COLUMNS_CACHE_MAXSIZE:
                _AVAILABLE_COLUMNS_CACHE.popitem(last=False)
            _AVAILABLE_COLUMNS_CACHE[key] = (time.time(), set(cols))
        return cols
    except Exception as exc:
        logger.debug("Failed to inspect parquet columns for '%s': %s", parquet_path, exc)
        return None


def _optional_col_expr(
    available_cols: set[str] | None,
    col: str,
    expr: str | None = None,
    alias: str | None = None,
) -> str:
    """Project an optional DataMyne column when present, or NULL alias on older/unknown schemas."""
    target_alias = alias or col
    if available_cols is not None and col.lower() in available_cols:
        return f"{expr} as {target_alias}" if expr else f"d.{col}"
    return f"NULL as {target_alias}"


def _flatten_csv_filters(*values: list[str] | str | None) -> list[str]:
    """Flatten multi-value or comma-separated query filter parameters while preserving order."""
    tokens: list[str] = []
    for val in values:
        if not val:
            continue
        items = val if isinstance(val, list) else [val]
        for item in items:
            if isinstance(item, str):
                tokens.extend(part.strip() for part in item.split(",") if part.strip())
    return list(dict.fromkeys(tokens))


def _build_tier_filter_conditions(
    status: str | None = None,
    search: str | None = None,
    hs_code: str | None = None,
    min_score: int | None = None,
    max_score: int | None = None,
    categories: list[str] | None = None,
    category: str | None = None,
    subcategories: list[str] | None = None,
    subcategory: str | None = None,
    cities: list[str] | None = None,
    city: str | None = None,
    countries: list[str] | None = None,
    country: str | None = None,
    transport_modes: list[str] | None = None,
    transport_mode: str | None = None,
    roles: list[str] | None = None,
    role: str | None = None,
    trade_lanes: list[str] | None = None,
    contact_status: list[str] | None = None,
    min_shipments: int | None = None,
    min_value: float | None = None,
    has_directors: bool | None = None,
    dataset: str | None = None,
    available_cols: set[str] | None = None,
) -> tuple[list[str], list[Any]]:
    """Build parameterized WHERE clauses for combined status and Datamyne faceted filters."""
    conditions = ["1=1"]
    params: list[Any] = []

    if status and status.strip() and status.strip().lower() != "all":
        clean_status = status.strip()
        if clean_status.lower() in ("tier a", "tier_a", "tier-a"):
            clean_status = "Tier A"
        elif clean_status.lower() in ("tier b", "tier_b", "tier-b"):
            clean_status = "Tier B"
        elif clean_status.lower() == "parked":
            clean_status = "Parked"
        elif clean_status.lower() == "excluded":
            clean_status = "Excluded"
        elif clean_status.lower() == "unscored":
            clean_status = "Unscored"
        conditions.append("t.segment_status = ?")
        params.append(clean_status)

    if min_score is not None:
        conditions.append("t.total_score >= ?")
        params.append(min_score)

    if max_score is not None:
        conditions.append("t.total_score <= ?")
        params.append(max_score)

    if search and search.strip():
        pat = f"%{search.strip().lower()}%"
        search_clauses = [
            "lower(d.company_name) LIKE ?",
            "lower(d.city) LIKE ?",
            "lower(d.category) LIKE ?",
            "lower(d.subcategory) LIKE ?",
            "lower(d.top_hs_codes) LIKE ?",
            "lower(d.address) LIKE ?",
        ]
        if available_cols is not None and "website" in available_cols:
            search_clauses.append("d.website ILIKE ?")
        if available_cols is not None and "linked_partners" in available_cols:
            search_clauses.append("d.linked_partners ILIKE ?")
        conditions.append(f"({' OR '.join(search_clauses)})")
        params.extend([pat] * len(search_clauses))

    # HS Code Prefix/Filter
    if hs_code and hs_code.strip():
        clean_hs = re.sub(r"[^0-9a-zA-Z]", "", hs_code.strip()).lower()
        if clean_hs:
            conditions.append("lower(d.top_hs_codes) LIKE ?")
            params.append(f"%{clean_hs}%")

    # Categories
    flat_cats = _flatten_csv_filters(categories, category)
    if flat_cats:
        placeholders = ", ".join(["?"] * len(flat_cats))
        conditions.append(f"d.category IN ({placeholders})")
        params.extend(flat_cats)

    # Subcategories
    flat_subs = _flatten_csv_filters(subcategories, subcategory)
    if flat_subs:
        placeholders = ", ".join(["?"] * len(flat_subs))
        conditions.append(f"d.subcategory IN ({placeholders})")
        params.extend(flat_subs)

    # Cities (normalized matching for hub aliases and Turkish diacritics)
    _city_aliases = {
        "bengaluru": ("bengaluru", "bangalore"),
        "bangalore": ("bangalore", "bengaluru"),
        "new delhi": ("new delhi", "delhi"),
        "delhi": ("delhi", "new delhi"),
    }
    flat_cities = _flatten_csv_filters(cities, city)
    if flat_cities:
        city_clauses = []
        for c in flat_cities:
            folded = _fold_turkish_text(c)
            aliases = _city_aliases.get(folded, (folded,))
            for alias in aliases:
                city_clauses.append(f"{_CITY_FOLD_SQL} LIKE ?")
                params.append(f"%{alias}%")
        conditions.append(f"({' OR '.join(city_clauses)})")

    # Countries (case-insensitive)
    flat_countries = _flatten_csv_filters(countries, country)
    if flat_countries:
        placeholders = ", ".join(["?"] * len(flat_countries))
        country_expr = (
            "lower(COALESCE(d.country, 'India'))"
            if (available_cols is not None and "country" in available_cols)
            else "'india'"
        )
        conditions.append(f"{country_expr} IN ({placeholders})")
        params.extend([c.lower() for c in flat_countries])

    # Transport Modes
    flat_modes = _flatten_csv_filters(transport_modes, transport_mode)
    if flat_modes:
        placeholders = ", ".join(["?"] * len(flat_modes))
        conditions.append(f"d.transport_mode IN ({placeholders})")
        params.extend(flat_modes)

    # Roles (case-insensitive)
    flat_roles = [r.lower() for r in _flatten_csv_filters(roles, role)]
    if flat_roles:
        has_exp = "exporter" in flat_roles
        has_imp = "importer" in flat_roles
        has_both = any(x in flat_roles for x in ("both", "both (exporter & importer)"))
        role_clauses = []
        if has_both:
            role_clauses.append("d.role IN ('Both', 'Both (Exporter & Importer)')")
        if has_exp:
            role_clauses.append("d.role = 'Exporter'")
            if has_imp:
                role_clauses.append("d.role IN ('Both', 'Both (Exporter & Importer)')")
        if has_imp:
            role_clauses.append("d.role = 'Importer'")
        if role_clauses:
            conditions.append(f"({' OR '.join(role_clauses)})")
        else:
            conditions.append("1 = 0")

    # Trade Lanes (case-insensitive)
    flat_lanes = _flatten_csv_filters(trade_lanes)
    if flat_lanes:
        lane_clauses = []
        for lane in flat_lanes:
            lane_clauses.append("d.trade_lanes ILIKE ?")
            params.append(f"%{lane}%")
        conditions.append(f"({' OR '.join(lane_clauses)})")

    # Contact Status (case-insensitive)
    flat_contacts = [c.lower() for c in _flatten_csv_filters(contact_status)]
    if flat_contacts:
        contact_clauses = []
        if "both" in flat_contacts:
            contact_clauses.append("(d.phone IS NOT NULL AND d.phone != '' AND d.email IS NOT NULL AND d.email != '')")
        if "phone_only" in flat_contacts:
            contact_clauses.append("(d.phone IS NOT NULL AND d.phone != '' AND (d.email IS NULL OR d.email = ''))")
        if "email_only" in flat_contacts:
            contact_clauses.append("((d.phone IS NULL OR d.phone = '') AND d.email IS NOT NULL AND d.email != '')")
        if "missing" in flat_contacts:
            contact_clauses.append("((d.phone IS NULL OR d.phone = '') AND (d.email IS NULL OR d.email = ''))")
        if contact_clauses:
            conditions.append(f"({' OR '.join(contact_clauses)})")
        else:
            conditions.append("1 = 0")

    # Volume & Value Thresholds
    if min_shipments is not None and min_shipments > 0:
        conditions.append("d.total_shipments >= ?")
        params.append(min_shipments)

    if min_value is not None and min_value > 0:
        conditions.append("d.total_value_usd >= ?")
        params.append(min_value)

    # Has Directors (exclude placeholder strings from Brazil/India ETL)
    if has_directors:
        conditions.append(
            "d.directors IS NOT NULL AND trim(d.directors) != '' "
            "AND lower(trim(d.directors)) NOT IN ('corporate (corporate)', 'corporate', 'nan (nan)', 'nan', 'n/a', 'n?a', 'none', '-')"
        )

    # Dataset Type
    if dataset and dataset != "all":
        conditions.append("d.dataset_type = ?")
        params.append(dataset)

    return conditions, params


@tier_router.get("/counts", summary="Get Tier A/B status counts and capacity telemetry")
def get_tier_counts(
    search: str | None = Query(default=None),
    hs_code: str | None = Query(default=None, description="Filter by HS code prefix or chapter"),
    min_score: int | None = Query(default=None, ge=0, le=100),
    max_score: int | None = Query(default=None, ge=0, le=100),
    categories: list[str] | None = Query(default=None),
    category: str | None = Query(default=None),
    subcategories: list[str] | None = Query(default=None),
    subcategory: str | None = Query(default=None),
    cities: list[str] | None = Query(default=None),
    city: str | None = Query(default=None),
    countries: list[str] | None = Query(default=None),
    country: str | None = Query(default=None),
    transport_modes: list[str] | None = Query(default=None),
    transport_mode: str | None = Query(default=None),
    roles: list[str] | None = Query(default=None),
    role: str | None = Query(default=None),
    trade_lanes: list[str] | None = Query(default=None),
    contact_status: list[str] | None = Query(default=None),
    min_shipments: int | None = Query(default=None),
    min_value: float | None = Query(default=None),
    has_directors: bool | None = Query(default=None),
    dataset: str | None = Query(default=None),
    authorization: str | None = Header(None, description="Optional bearer token for authenticated session"),
    x_device_fingerprint: str | None = Header(None, alias="X-Device-Fingerprint"),
) -> dict[str, Any]:
    """Returns real-time distribution across Tier A, Tier B, Parked, Excluded, and Unscored."""
    _authorize_tier_read(authorization, x_device_fingerprint)
    con = None
    try:
        con = get_db_connection()
        dm_path = _resolve_tier_parquet_source(con, "datamyne")
        tier_path = _resolve_tier_parquet_source(con, "datamyne_tiers")
        dm_cols = _get_available_columns(con, dm_path)

        conditions, params = _build_tier_filter_conditions(
            status=None,
            search=search,
            hs_code=hs_code,
            min_score=min_score,
            max_score=max_score,
            categories=categories,
            category=category,
            subcategories=subcategories,
            subcategory=subcategory,
            cities=cities,
            city=city,
            countries=countries,
            country=country,
            transport_modes=transport_modes,
            transport_mode=transport_mode,
            roles=roles,
            role=role,
            trade_lanes=trade_lanes,
            contact_status=contact_status,
            min_shipments=min_shipments,
            min_value=min_value,
            has_directors=has_directors,
            dataset=dataset,
            available_cols=dm_cols,
        )
        where_clause = " AND ".join(conditions)

        if where_clause == "1=1":
            # Fast path: compute breakdown directly without joining trade leads parquet
            query = f"""
                SELECT 
                    segment_status,
                    count(*) as count
                FROM '{tier_path}'
                GROUP BY segment_status
            """
            rows = con.execute(query).fetchall()
        else:
            query = f"""
                SELECT 
                    t.segment_status,
                    count(*) as count
                FROM '{dm_path}' d
                JOIN '{tier_path}' t ON d.id = t.id
                WHERE {where_clause}
                GROUP BY t.segment_status
            """
            rows = con.execute(query, params).fetchall()
        counts_map = {r[0]: r[1] for r in rows}

        tier_a = counts_map.get("Tier A", 0)
        tier_b = counts_map.get("Tier B", 0)
        parked = counts_map.get("Parked", 0)
        excluded = counts_map.get("Excluded", 0)
        unscored = counts_map.get("Unscored", 0)
        all_count = tier_a + tier_b + parked + excluded + unscored

        capacity_info = evaluate_capacity_threshold(counts_map)

        return {
            "tier_a": tier_a,
            "tier_b": tier_b,
            "parked": parked,
            "excluded": excluded,
            "unscored": unscored,
            "all": all_count,
            "capacity": capacity_info,
        }
    except HTTPException:
        raise
    except Exception as e:
        raise _handle_db_exception("Failed to compute tier counts", e, "datamyne_tiers")
    finally:
        _close_cursor(con)


@tier_router.get("/leads", summary="Query paginated leads enriched with Tier A/B scoring")
def get_tier_leads(
    status: str | None = Query(default=None, description="Filter: 'Tier A', 'Tier B', 'Parked', 'Excluded', 'Unscored', or None for all"),
    search: str | None = Query(default=None, description="Search company name or city"),
    hs_code: str | None = Query(default=None, description="Filter by HS code prefix or chapter"),
    min_score: int | None = Query(default=None, ge=0, le=100),
    max_score: int | None = Query(default=None, ge=0, le=100),
    categories: list[str] | None = Query(default=None),
    category: str | None = Query(default=None),
    subcategories: list[str] | None = Query(default=None),
    subcategory: str | None = Query(default=None),
    cities: list[str] | None = Query(default=None),
    city: str | None = Query(default=None),
    countries: list[str] | None = Query(default=None),
    country: str | None = Query(default=None),
    transport_modes: list[str] | None = Query(default=None),
    transport_mode: str | None = Query(default=None),
    roles: list[str] | None = Query(default=None),
    role: str | None = Query(default=None),
    trade_lanes: list[str] | None = Query(default=None),
    contact_status: list[str] | None = Query(default=None),
    min_shipments: int | None = Query(default=None),
    min_value: float | None = Query(default=None),
    has_directors: bool | None = Query(default=None),
    dataset: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    authorization: str | None = Header(None, description="Optional bearer token for authenticated session"),
    x_device_fingerprint: str | None = Header(None, alias="X-Device-Fingerprint"),
):
    """Returns paginated DataMyne leads joined with their Tier A / Tier B score breakdown."""
    _authorize_tier_read(authorization, x_device_fingerprint)
    con = None
    try:
        con = get_db_connection()
        dm_path = _resolve_tier_parquet_source(con, "datamyne")
        tier_path = _resolve_tier_parquet_source(con, "datamyne_tiers")
        dm_cols = _get_available_columns(con, dm_path)

        conditions, params = _build_tier_filter_conditions(
            status=status,
            search=search,
            hs_code=hs_code,
            min_score=min_score,
            max_score=max_score,
            categories=categories,
            category=category,
            subcategories=subcategories,
            subcategory=subcategory,
            cities=cities,
            city=city,
            countries=countries,
            country=country,
            transport_modes=transport_modes,
            transport_mode=transport_mode,
            roles=roles,
            role=role,
            trade_lanes=trade_lanes,
            contact_status=contact_status,
            min_shipments=min_shipments,
            min_value=min_value,
            has_directors=has_directors,
            dataset=dataset,
            available_cols=dm_cols,
        )

        where_clause = " AND ".join(conditions)

        count_query = f"""
            SELECT count(*) 
            FROM '{dm_path}' d
            JOIN '{tier_path}' t ON d.id = t.id
            WHERE {where_clause}
        """
        total_records = con.execute(count_query, params).fetchone()[0]

        country_expr = _optional_col_expr(dm_cols, "country", "COALESCE(d.country, 'India')", "country")
        website_expr = _optional_col_expr(dm_cols, "website")
        weight_expr = _optional_col_expr(dm_cols, "total_weight_kg")
        partners_expr = _optional_col_expr(dm_cols, "linked_partners")

        offset = (page - 1) * page_size
        data_query = f"""
            SELECT 
                d.id,
                d.company_name,
                {country_expr},
                d.role,
                d.transport_mode,
                d.category,
                d.subcategory,
                d.contact_type,
                d.phone,
                d.email,
                d.tax_id,
                d.city,
                d.address,
                d.pin_code,
                d.directors,
                d.trade_lanes,
                d.top_hs_codes,
                d.total_shipments,
                d.total_value_usd,
                d.latest_activity_date,
                d.dataset_type,
                {website_expr},
                {weight_expr},
                {partners_expr},
                t.segment_status,
                t.tier_reason,
                t.total_score,
                t.base_score,
                t.bonus_points,
                t.frequency_score,
                t.freight_control_score,
                t.lane_score,
                t.commodity_score,
                t.mode_score,
                t.volume_trend_score,
                t.recency_score,
                t.regulated_plant_bonus,
                t.cluster_bonus,
                t.missing_fields,
                t.scored_at,
                t.rules_version
            FROM '{dm_path}' d
            JOIN '{tier_path}' t ON d.id = t.id
            WHERE {where_clause}
            ORDER BY t.total_score DESC, d.total_shipments DESC
            LIMIT ? OFFSET ?
        """
        cursor = con.execute(data_query, params + [page_size, offset])
        columns = [desc[0] for desc in cursor.description]
        rows = cursor.fetchall()

        items = []
        for row in rows:
            record = dict(zip(columns, row))
            record["score_breakdown"] = _format_score_breakdown(record, pop=True)
            items.append(record)

        total_pages = (total_records + page_size - 1) // page_size if total_records > 0 else 0

        return {
            "page": page,
            "page_size": page_size,
            "total": total_records,
            "total_pages": total_pages,
            "has_next": page < total_pages,
            "items": items,
        }
    except HTTPException:
        raise
    except Exception as e:
        raise _handle_db_exception("Failed to query tiered leads", e, "datamyne_tiers")
    finally:
        _close_cursor(con)


@tier_router.get("/{lead_id}/breakdown", summary="Get detailed score breakdown for a lead")
def get_lead_score_breakdown(
    lead_id: str,
    authorization: str | None = Header(None, description="Optional bearer token for authenticated session"),
    x_device_fingerprint: str | None = Header(None, alias="X-Device-Fingerprint"),
) -> dict[str, Any]:
    """Returns the full criterion-by-criterion score audit for a single lead."""
    _authorize_tier_read(authorization, x_device_fingerprint)
    con = None
    try:
        con = get_db_connection()
        tier_path = _resolve_tier_parquet_source(con, "datamyne_tiers")
        dm_path = _resolve_tier_parquet_source(con, "datamyne")
        dm_cols = _get_available_columns(con, dm_path)

        country_expr = _optional_col_expr(dm_cols, "country", "COALESCE(d.country, 'India')", "country")
        website_expr = _optional_col_expr(dm_cols, "website")
        weight_expr = _optional_col_expr(dm_cols, "total_weight_kg")
        partners_expr = _optional_col_expr(dm_cols, "linked_partners")

        query = f"""
            SELECT 
                t.*,
                d.category,
                d.subcategory,
                d.transport_mode,
                d.trade_lanes,
                d.total_shipments,
                d.latest_activity_date,
                d.city,
                {country_expr},
                {website_expr},
                {weight_expr},
                {partners_expr}
            FROM '{tier_path}' t
            JOIN '{dm_path}' d ON t.id = d.id
            WHERE t.id = ?
            LIMIT 1
        """
        cursor = con.execute(query, [lead_id])
        row = cursor.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail=f"Lead with id '{lead_id}' not found")

        columns = [desc[0] for desc in cursor.description]
        record = dict(zip(columns, row))
        record["score_breakdown"] = _format_score_breakdown(record, pop=False)
        return record
    except HTTPException:
        raise
    except Exception as e:
        raise _handle_db_exception(f"Failed to fetch score breakdown for {lead_id}", e, "datamyne_tiers")
    finally:
        _close_cursor(con)
