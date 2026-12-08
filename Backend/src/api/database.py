import logging
import os
import threading
import uuid
from pathlib import Path
from typing import Any

import duckdb

from src.api.config import settings

logger = logging.getLogger(__name__)

_SHARED_CONNECTION: duckdb.DuckDBPyConnection | None = None
_INIT_LOCK = threading.RLock()
_LAST_AWS_CREDS: tuple[str | None, str | None, str | None] | None = None


def get_db_connection() -> duckdb.DuckDBPyConnection:
    """Returns a thread-safe cursor from the persistent singleton DuckDB connection."""
    global _SHARED_CONNECTION, _LAST_AWS_CREDS
    with _INIT_LOCK:
        if _SHARED_CONNECTION is None:
            con = duckdb.connect(":memory:")
            try:
                con.execute("SET home_directory = '/tmp';")
                con.execute("SET extension_directory = '/tmp/duckdb_extensions';")
                temp_dir = Path("/tmp/duckdb_temp") if os.getenv("AWS_LAMBDA_FUNCTION_NAME") else (settings.cache_dir / ".duckdb_temp")
                temp_dir.mkdir(parents=True, exist_ok=True)
                clean_temp_dir = str(temp_dir).replace("'", "''")
                con.execute(f"SET temp_directory = '{clean_temp_dir}';")
            except Exception as err:
                logger.debug("Non-critical DuckDB directory PRAGMA notice: %s", err)

            # Performance & Memory PRAGMAs for Serverless Lambda
            try:
                con.execute("SET max_memory = '380MB';")
                con.execute("SET threads = 1;")
                con.execute("SET preserve_insertion_order = false;")
                con.execute("SET enable_http_metadata_cache = true;")
                con.execute("SET http_keep_alive = true;")
            except Exception as err:
                logger.debug("Non-critical DuckDB serverless PRAGMA notice: %s", err)

            try:
                con.execute("LOAD httpfs;")
            except Exception:
                try:
                    con.execute("INSTALL httpfs; LOAD httpfs;")
                except Exception as err:
                    logger.warning("Could not load DuckDB httpfs extension: %s", err)

            # Fail-fast S3 HTTPFS timeouts so stalled range requests never trip Lambda timeouts
            for http_pragma in (
                "SET http_timeout = 8;",
                "SET http_retries = 1;",
                "SET http_retry_wait_ms = 100;",
            ):
                try:
                    con.execute(http_pragma)
                except Exception as err:
                    logger.debug("Non-critical DuckDB HTTPFS timeout PRAGMA notice (%s): %s", http_pragma, err)

            if settings.env == "local":
                try:
                    clean_endpoint = settings.floci_endpoint.replace("'", "''")
                    clean_access_key = settings.aws_access_key_id.replace("'", "''")
                    clean_secret_key = settings.aws_secret_access_key.replace("'", "''")
                    con.execute(f"""
                        SET s3_endpoint = '{clean_endpoint}';
                        SET s3_use_ssl = false;
                        SET s3_url_style = 'path';
                        SET s3_access_key_id = '{clean_access_key}';
                        SET s3_secret_access_key = '{clean_secret_key}';
                    """)
                except Exception as err:
                    logger.warning("Error configuring local S3/Floci credentials: %s", err)
            else:
                try:
                    clean_region = settings.aws_region.replace("'", "''")
                    con.execute(f"SET s3_region = '{clean_region}';")
                    access_key = os.getenv("AWS_ACCESS_KEY_ID")
                    secret_key = os.getenv("AWS_SECRET_ACCESS_KEY")
                    session_token = os.getenv("AWS_SESSION_TOKEN")
                    if access_key and secret_key:
                        clean_ak = access_key.replace("'", "''")
                        clean_sk = secret_key.replace("'", "''")
                        for scope in ("GLOBAL ", ""):
                            con.execute(f"SET {scope}s3_access_key_id = '{clean_ak}';")
                            con.execute(f"SET {scope}s3_secret_access_key = '{clean_sk}';")
                    if session_token:
                        clean_st = session_token.replace("'", "''")
                        for scope in ("GLOBAL ", ""):
                            con.execute(f"SET {scope}s3_session_token = '{clean_st}';")
                    _LAST_AWS_CREDS = (access_key, secret_key, session_token)
                except Exception as err:
                    logger.warning("Error configuring AWS S3 credentials in DuckDB: %s", err)

            _SHARED_CONNECTION = con

        # In AWS environments, handle IAM STS credential rotation dynamically (ak, sk, and session token)
        if settings.env != "local" and _SHARED_CONNECTION is not None:
            current_creds = (
                os.getenv("AWS_ACCESS_KEY_ID"),
                os.getenv("AWS_SECRET_ACCESS_KEY"),
                os.getenv("AWS_SESSION_TOKEN"),
            )
            if current_creds != _LAST_AWS_CREDS:
                try:
                    access_key, secret_key, session_token = current_creds
                    if access_key and secret_key:
                        clean_ak = access_key.replace("'", "''")
                        clean_sk = secret_key.replace("'", "''")
                        for scope in ("GLOBAL ", ""):
                            _SHARED_CONNECTION.execute(f"SET {scope}s3_access_key_id = '{clean_ak}';")
                            _SHARED_CONNECTION.execute(f"SET {scope}s3_secret_access_key = '{clean_sk}';")
                    clean_st = session_token.replace("'", "''") if session_token else ""
                    for scope in ("GLOBAL ", ""):
                        _SHARED_CONNECTION.execute(f"SET {scope}s3_session_token = '{clean_st}';")
                    _LAST_AWS_CREDS = current_creds
                except Exception as err:
                    logger.warning("Error updating DuckDB AWS STS credentials: %s", err)

        try:
            return _SHARED_CONNECTION.cursor()
        except Exception as err:
            logger.warning("Resetting invalidated DuckDB connection: %s", err)
            try:
                _SHARED_CONNECTION.close()
            except Exception as close_err:
                logger.debug("Non-critical error closing broken DuckDB connection: %s", close_err)
            _SHARED_CONNECTION = None
            _LAST_AWS_CREDS = None
            return get_db_connection()


def get_cached_parquet_path(dataset: str = "active") -> Path:
    """
    Returns the local path to the requested Parquet dataset.
    In AWS Lambda / production, transparently caches the S3 Parquet file in /tmp/lead_cache/
    on cold start, ensuring subsequent queries execute locally in 2-5ms with ZERO S3 GET requests.
    """
    filename = settings.get_dataset_filename(dataset)

    # 1. Local environment check
    if settings.env == "local":
        local_p = settings.local_parquet_path.parent / filename
        if local_p.exists():
            return local_p
        apollo_p = settings.local_parquet_path.parent.parent / "Apollo" / filename
        if apollo_p.exists():
            return apollo_p

    # 2. Large dataset guard: Avoid downloading >50MB datasets to ephemeral Lambda /tmp (512MB limit)
    if dataset in ("apollo_contacts_profile", "apollo_contacts_unprofiled"):
        local_p = settings.local_parquet_path.parent / filename
        if local_p.exists():
            return local_p
        apollo_p = settings.local_parquet_path.parent.parent / "Apollo" / filename
        if apollo_p.exists():
            return apollo_p
        raise FileNotFoundError(f"Large analytical dataset '{dataset}' streamed directly via S3 HTTPFS")

    # 3. Ephemeral /tmp cache check
    cache_path = settings.cache_dir / filename
    if cache_path.exists() and cache_path.stat().st_size > 0:
        return cache_path

    # 4. Cache Miss: Atomic serialized download into cache_dir so readers never observe partial files
    with _INIT_LOCK:
        if cache_path.exists() and cache_path.stat().st_size > 0:
            return cache_path
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        # Reap leftover temp files from prior interrupted downloads to protect Lambda 512MB /tmp
        for stale_tmp in cache_path.parent.glob(".*.tmp"):
            try:
                stale_tmp.unlink()
            except OSError as rm_err:
                logger.debug("Ignoring stale temp cleanup notice (%s): %s", stale_tmp, rm_err)
        tmp_path = cache_path.with_name(f".{cache_path.name}.{uuid.uuid4().hex[:8]}.tmp")
        try:
            import boto3
            if settings.env == "local":
                s3 = boto3.client(
                    "s3",
                    endpoint_url=f"http://{settings.floci_endpoint}",
                    aws_access_key_id=settings.aws_access_key_id,
                    aws_secret_access_key=settings.aws_secret_access_key,
                    region_name=settings.aws_region,
                )
            else:
                s3 = boto3.client("s3", region_name=settings.aws_region)
            s3_key = f"leads/{filename}"
            s3.download_file(settings.s3_bucket, s3_key, str(tmp_path))
            os.replace(tmp_path, cache_path)
            return cache_path
        except Exception:
            if tmp_path.exists():
                try:
                    tmp_path.unlink()
                except OSError:
                    pass
            # Fallback to local processed file if available
            local_p = settings.local_parquet_path.parent / filename
            if local_p.exists():
                return local_p
            raise


def get_data_source(con: Any = None, dataset: str = "active") -> str:
    """Returns local cached Parquet file path (via /tmp in Lambda or local disk), falling back to S3 URI if needed."""
    try:
        cached_path = get_cached_parquet_path(dataset)
        if cached_path.exists():
            return str(cached_path)
    except Exception as err:
        logger.debug("Local cached parquet check notice for %s: %s", dataset, err)
    return settings.s3_uri_for(dataset)


