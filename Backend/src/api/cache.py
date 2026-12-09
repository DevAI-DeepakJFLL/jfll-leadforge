"""
In-memory LRU caching layer for corporate name and entity resolution in DuckDB.
Prevents repeated full-table or S3 range scans for frequent company queries.
"""
import logging
import threading
import time
from collections import OrderedDict, namedtuple
from typing import Any

from src.api.database import get_db_connection
from src.api.helpers import build_company_search_sql

logger = logging.getLogger(__name__)

_CacheInfo = namedtuple("CacheInfo", ["hits", "misses", "maxsize", "currsize"])
_COMPANY_LOOKUP_MAXSIZE = 1024
_COMPANY_LOOKUP_TTL_SECONDS = 600
_COMPANY_LOOKUP_CACHE: OrderedDict[tuple[str, str, bool], tuple[float, tuple[str, ...]]] = OrderedDict()
_COMPANY_LOOKUP_LOCK = threading.Lock()
_COMPANY_LOOKUP_HITS = 0
_COMPANY_LOOKUP_MISSES = 0


def _store_company_lookup(key: tuple[str, str, bool], result: tuple[str, ...]) -> None:
    now = time.time()
    with _COMPANY_LOOKUP_LOCK:
        if key in _COMPANY_LOOKUP_CACHE:
            del _COMPANY_LOOKUP_CACHE[key]
        elif len(_COMPANY_LOOKUP_CACHE) >= _COMPANY_LOOKUP_MAXSIZE:
            _COMPANY_LOOKUP_CACHE.popitem(last=False)
        _COMPANY_LOOKUP_CACHE[key] = (now, result)


def _company_lookup_cache_info() -> _CacheInfo:
    now = time.time()
    with _COMPANY_LOOKUP_LOCK:
        expired = [
            k
            for k, (ts, _) in _COMPANY_LOOKUP_CACHE.items()
            if now - ts > _COMPANY_LOOKUP_TTL_SECONDS
        ]
        for k in expired:
            del _COMPANY_LOOKUP_CACHE[k]
        return _CacheInfo(
            hits=_COMPANY_LOOKUP_HITS,
            misses=_COMPANY_LOOKUP_MISSES,
            maxsize=_COMPANY_LOOKUP_MAXSIZE,
            currsize=len(_COMPANY_LOOKUP_CACHE),
        )


def _close_quietly(resource: Any) -> None:
    if resource is not None and hasattr(resource, "close"):
        try:
            resource.close()
        except Exception as close_err:
            logger.debug("Non-critical DuckDB resource close notice: %s", close_err)


def _cached_lookup(company_term: str, apollo_source: str, prioritize: bool = False) -> tuple[str, ...]:
    """Execute parameterized query to resolve corporate search term to organization IDs with 600s TTL."""
    global _COMPANY_LOOKUP_HITS, _COMPANY_LOOKUP_MISSES
    key = (company_term, apollo_source, bool(prioritize))
    now = time.time()

    with _COMPANY_LOOKUP_LOCK:
        cached = _COMPANY_LOOKUP_CACHE.get(key)
        if cached is not None:
            ts, value = cached
            if now - ts <= _COMPANY_LOOKUP_TTL_SECONDS:
                _COMPANY_LOOKUP_CACHE.move_to_end(key)
                _COMPANY_LOOKUP_HITS += 1
                return value
            del _COMPANY_LOOKUP_CACHE[key]
        _COMPANY_LOOKUP_MISSES += 1

    con = get_db_connection()
    cur = None
    try:
        comp_sql, comp_params = build_company_search_sql(company_term, col_prefix="a")
        if prioritize:
            try:
                cur = con.execute(
                    f"""
                    SELECT organization_id FROM '{apollo_source}' a
                    WHERE {comp_sql}
                    ORDER BY COALESCE(employee_count, 0) DESC, COALESCE(revenue_usd, 0) DESC
                    LIMIT 100
                    """,
                    comp_params,
                )
                org_rows = cur.fetchall()
                result = tuple(r[0] for r in org_rows if r[0])
                _store_company_lookup(key, result)
                return result
            except Exception as err:
                logger.debug("Prioritized company lookup fallback: %s", err)
            finally:
                if cur is not con:
                    _close_quietly(cur)
                cur = None

        cur = con.execute(
            f"SELECT organization_id FROM '{apollo_source}' a WHERE {comp_sql} LIMIT 100",
            comp_params,
        )
        org_rows = cur.fetchall()
        result = tuple(r[0] for r in org_rows if r[0])
        _store_company_lookup(key, result)
        return result
    finally:
        if cur is not con:
            _close_quietly(cur)
        _close_quietly(con)


def resolve_company_ids_cached(
    company_name: str | None,
    apollo_source: str,
    prioritize: bool = False,
) -> list[str]:
    """
    Resolves corporate search term to matched organization IDs using in-memory TTL/LRU cache.
    Normalizes input by stripping whitespace and converting to lowercase.
    """
    clean_term = (company_name or "").strip().lower()
    if not clean_term:
        return []
    try:
        return list(_cached_lookup(clean_term, apollo_source, prioritize=prioritize))
    except Exception:
        return []


def clear_company_cache() -> None:
    """Clears the TTL company search cache (useful for test resets)."""
    global _COMPANY_LOOKUP_HITS, _COMPANY_LOOKUP_MISSES
    with _COMPANY_LOOKUP_LOCK:
        _COMPANY_LOOKUP_CACHE.clear()
        _COMPANY_LOOKUP_HITS = 0
        _COMPANY_LOOKUP_MISSES = 0


_cached_lookup.cache_info = _company_lookup_cache_info  # type: ignore[attr-defined]
_cached_lookup.cache_clear = clear_company_cache  # type: ignore[attr-defined]


# In-memory query result cache with 10-minute TTL for complex analytical contact queries
# Memoizes top complex contact queries over remote S3 HTTPFS to eliminate network jitter
_QUERY_RESULT_CACHE: OrderedDict[str, tuple[float, list[dict[str, Any]], int, int, bool]] = OrderedDict()
_MAX_QUERY_CACHE_SIZE = 100
_QUERY_CACHE_TTL_SECONDS = 600  # 10 minutes
_QUERY_CACHE_LOCK = threading.Lock()


def get_cached_complex_query(signature: str) -> dict[str, Any] | None:
    """Retrieve memoized query results if within 10-minute TTL (O(1) lookup & touch)."""
    now = time.time()
    with _QUERY_CACHE_LOCK:
        if signature in _QUERY_RESULT_CACHE:
            ts, records, total_records, total_pages, has_next = _QUERY_RESULT_CACHE[signature]
            if now - ts <= _QUERY_CACHE_TTL_SECONDS:
                _QUERY_RESULT_CACHE.move_to_end(signature)
                return {
                    "total_records": total_records,
                    "total_pages": total_pages,
                    "has_next": has_next,
                    "data": records,
                }
            del _QUERY_RESULT_CACHE[signature]
    return None


def set_cached_complex_query(
    signature: str,
    records: list[dict[str, Any]],
    total_records: int,
    total_pages: int,
    has_next: bool,
) -> None:
    """Store query result in-memory with O(1) FIFO/LRU eviction capped at 100 entries."""
    now = time.time()
    with _QUERY_CACHE_LOCK:
        if signature in _QUERY_RESULT_CACHE:
            del _QUERY_RESULT_CACHE[signature]
        elif len(_QUERY_RESULT_CACHE) >= _MAX_QUERY_CACHE_SIZE:
            # O(1) pop of the oldest entry without full key scan
            _QUERY_RESULT_CACHE.popitem(last=False)
        _QUERY_RESULT_CACHE[signature] = (now, records, total_records, total_pages, has_next)


def clear_complex_query_cache() -> None:
    """Clear all memoized complex query results."""
    with _QUERY_CACHE_LOCK:
        _QUERY_RESULT_CACHE.clear()

