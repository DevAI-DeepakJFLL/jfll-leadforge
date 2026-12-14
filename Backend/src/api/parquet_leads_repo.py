"""DuckDB Parquet relation resolution and SQL projection helpers for lead datasets."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from src.api.helpers import clean_corporate_term
from src.api.logger import logger

JFLL_COLUMN_DEFAULTS: tuple[tuple[str, str], ...] = (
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


def describe_relation_columns(con: Any, relation_sql: str) -> set[str] | None:
    try:
        rows = con.execute(f"DESCRIBE SELECT * FROM {relation_sql}").fetchall()
        return {str(r[0]) for r in rows if r and r[0]}
    except Exception as err:
        logger.debug("Unable to inspect columns for %s: %s", relation_sql, err)
        return None


def normalize_jfll_relation(con: Any, relation_sql: str, cols: set[str], default_status: str) -> str:
    expected = {col.strip('"') for col, _ in JFLL_COLUMN_DEFAULTS}
    if expected.issubset(cols):
        return relation_sql
    projections = []
    for col_quoted, fallback in JFLL_COLUMN_DEFAULTS:
        raw_name = col_quoted.strip('"')
        if raw_name in cols:
            projections.append(col_quoted)
        elif raw_name == "Status":
            projections.append(f"'{default_status}' as {col_quoted}")
        else:
            projections.append(f"{fallback} as {col_quoted}")
    return f"(SELECT {', '.join(projections)} FROM {relation_sql})"


def resolve_jfll_source(
    con: Any,
    dataset_name: str,
    *,
    data_source_fn: Callable[..., str],
) -> tuple[str, str]:
    """Resolve readable DuckDB relation SQL for JFLL customer datasets with S3/schema fallbacks."""
    default_status = "Not Active" if dataset_name == "inactive" else "Active"
    primary_src = data_source_fn(con, dataset=dataset_name)
    primary_rel = f"'{primary_src}'"
    cols = describe_relation_columns(con, primary_rel)
    if cols is not None:
        return normalize_jfll_relation(con, primary_rel, cols, default_status), primary_src

    if dataset_name == "all_customers":
        parts: list[str] = []
        used_srcs: list[str] = []
        for sub_name, sub_status in (("active", "Active"), ("inactive", "Not Active")):
            sub_src = data_source_fn(con, dataset=sub_name)
            sub_rel = f"'{sub_src}'"
            sub_cols = describe_relation_columns(con, sub_rel)
            if sub_cols is not None:
                norm_rel = normalize_jfll_relation(con, sub_rel, sub_cols, sub_status)
                parts.append(f"SELECT * FROM {norm_rel}")
                used_srcs.append(sub_src)
        if len(parts) == 2:
            return f"({parts[0]} UNION ALL BY NAME {parts[1]})", ", ".join(used_srcs)
        if len(parts) == 1:
            return f"({parts[0]})", used_srcs[0]

    return primary_rel, primary_src


def safe_jfll_count(
    con: Any,
    dataset_name: str,
    *,
    data_source_fn: Callable[..., str],
) -> int | None:
    try:
        src = data_source_fn(con, dataset=dataset_name)
        row = con.execute(f"SELECT count(*) FROM '{src}'").fetchone()
        return int(row[0]) if row and row[0] is not None else 0
    except Exception as err:
        logger.debug("Non-critical JFLL count fallback notice for %s: %s", dataset_name, err)
        return None


def finite_double_predicate(col_quoted: str) -> str:
    return (
        f"({col_quoted} IS NOT NULL "
        f"AND NOT isnan(CAST({col_quoted} AS DOUBLE)) "
        f"AND NOT isinf(CAST({col_quoted} AS DOUBLE)))"
    )


def finite_double_expr(col_quoted: str, alias: str) -> str:
    return f"CASE WHEN {finite_double_predicate(col_quoted)} THEN CAST({col_quoted} AS DOUBLE) ELSE NULL END as {alias}"


def append_contact_search_filter(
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
