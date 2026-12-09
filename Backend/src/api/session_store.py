"""Shared session registry supporting in-memory, Redis, and Aurora DSQL backends.

Decouples authentication token creation from access control allowlist revocation,
preventing circular imports between auth.py, access_control.py, and helpers.py.
Thread-safe accessors protect local state while Redis or Aurora DSQL (`user_sessions`)
enforces single-device displacement and same-device multi-tab coexistence across workers.
"""

import json
import os
import threading
import time
from typing import Any

from src.api.logger import logger

# In-memory registry with thread-safe locking for offline single-process dev/test runs.
# For distributed multi-worker/ECS/Lambda clusters, REDIS_URL (preferred) or DSQL_ENDPOINT
# (`user_sessions` table) persists active sessions and device bindings across workers.
ACTIVE_USER_SESSIONS: dict[str, str] = {}
ACTIVE_USER_DEVICES: dict[str, dict[str, Any]] = {}
_CLEARED_SESSIONS: set[str] = set()
_SESSION_LOCK = threading.Lock()
_DSQL_INIT_LOCK = threading.Lock()
_DSQL_SESSIONS_TABLE_KEY: tuple[str, str, str] | None = None

_REDIS_CLIENT = None
_REDIS_URL_INITIALIZED: str = ""
_REDIS_URL = os.getenv("REDIS_URL")
if _REDIS_URL:
    try:
        import redis  # type: ignore[import-untyped]

        _REDIS_CLIENT = redis.from_url(_REDIS_URL, decode_responses=True)
        _REDIS_URL_INITIALIZED = _REDIS_URL.strip()
    except Exception as err:
        logger.warning(f"Failed to initialize Redis session store: {err}")
        _REDIS_CLIENT = None

_USER_SESSIONS_DDL = """
CREATE TABLE IF NOT EXISTS user_sessions (
    email VARCHAR(255) PRIMARY KEY,
    active_session_id VARCHAR(128) NOT NULL,
    device_fingerprint TEXT,
    session_ids_json TEXT NOT NULL,
    expires_at BIGINT NOT NULL,
    updated_at BIGINT NOT NULL
);
""".strip()


def _clean_email(email: str) -> str:
    return email.strip().lower() if isinstance(email, str) and email.strip() else ""


def _clean_session_id(session_id: str) -> str:
    return session_id.strip() if isinstance(session_id, str) and session_id.strip() else ""


def _clean_fingerprint(device_fingerprint: Any) -> str | None:
    if isinstance(device_fingerprint, str) and device_fingerprint.strip():
        return device_fingerprint.strip()
    return None


def _get_redis_client() -> Any:
    global _REDIS_CLIENT, _REDIS_URL_INITIALIZED
    if _REDIS_CLIENT is not None:
        return _REDIS_CLIENT
    env_url = (os.getenv("REDIS_URL") or "").strip()
    if env_url and env_url != _REDIS_URL_INITIALIZED:
        try:
            import redis  # type: ignore[import-untyped]

            _REDIS_CLIENT = redis.from_url(env_url, decode_responses=True)
            _REDIS_URL_INITIALIZED = env_url
        except Exception as err:
            logger.warning(f"Failed to initialize Redis session store: {err}")
            _REDIS_CLIENT = None
    return _REDIS_CLIENT


def _is_dsql_sessions_enabled() -> bool:
    if _get_redis_client() is not None:
        return False
    from src.api.dsql_client import is_dsql_enabled

    return is_dsql_enabled()


def _ensure_dsql_sessions_table() -> None:
    global _DSQL_SESSIONS_TABLE_KEY
    from src.api.dsql_client import execute_dsql_query, get_dsql_endpoint

    target_key = (
        get_dsql_endpoint() or "",
        os.getenv("LEAD_TRACKER_DB_PATH") or "",
        os.getenv("LEAD_TRACKER_PATH") or "",
    )
    with _DSQL_INIT_LOCK:
        if _DSQL_SESSIONS_TABLE_KEY == target_key:
            return
        execute_dsql_query(_USER_SESSIONS_DDL)
        _DSQL_SESSIONS_TABLE_KEY = target_key


def _verify_session_record(
    active_sess: str | None,
    active_fp: str | None,
    valid_sessions: set[str] | list[str],
    clean_sid: str,
    clean_fp: str | None,
) -> bool:
    if not active_sess:
        return False
    if active_fp and clean_fp != active_fp:
        return False
    if clean_sid == active_sess:
        return True
    if not clean_fp or not active_fp:
        return False
    return clean_sid in valid_sessions


def get_active_session(email: str) -> str | None:
    """Retrieve the active session ID for a user in a thread-safe manner."""
    clean = _clean_email(email)
    if not clean:
        return None

    redis_client = _get_redis_client()
    if redis_client is not None:
        try:
            return redis_client.get(f"session:{clean}")
        except Exception as err:
            logger.warning(f"Redis get failed for session:{clean}: {err}")
            return None

    if _is_dsql_sessions_enabled():
        try:
            from src.api.dsql_client import execute_dsql_query

            _ensure_dsql_sessions_table()
            rows = execute_dsql_query(
                "SELECT active_session_id, expires_at FROM user_sessions WHERE email = ?",
                (clean,),
                fetch_all=False,
            )
            if not rows:
                return None
            row = rows[0]
            if int(row.get("expires_at") or 0) <= int(time.time()):
                return None
            return row.get("active_session_id")
        except Exception as err:
            logger.warning(f"DSQL session get failed for {clean}: {err}")
            return None

    with _SESSION_LOCK:
        return ACTIVE_USER_SESSIONS.get(clean)


def set_active_session(
    email: str,
    session_id: str,
    ttl_seconds: int = 86400,
    device_fingerprint: str | None = None,
) -> None:
    """Register or update an active session ID for a user thread-safely with 24h TTL.

    Binds sessions to device_fingerprint so multiple tabs on the same device share access
    and do not displace each other, while a login from a genuinely different device
    supersedes older device sessions.
    """
    clean = _clean_email(email)
    clean_sid = _clean_session_id(session_id)
    if not clean or not clean_sid:
        return
    clean_fp = _clean_fingerprint(device_fingerprint)

    redis_client = _get_redis_client()
    if redis_client is not None:
        try:
            prev_fp = _clean_fingerprint(redis_client.get(f"session_fp:{clean}"))
            pipe = redis_client.pipeline() if hasattr(redis_client, "pipeline") else redis_client
            if prev_fp and prev_fp != clean_fp:
                pipe.delete(f"session_dev:{clean}:{prev_fp}")
            pipe.delete(f"session_cleared:{clean}")
            pipe.set(f"session:{clean}", clean_sid, ex=ttl_seconds)
            if clean_fp:
                pipe.set(f"session_fp:{clean}", clean_fp, ex=ttl_seconds)
                if hasattr(pipe, "sadd"):
                    dev_key = f"session_dev:{clean}:{clean_fp}"
                    pipe.sadd(dev_key, clean_sid)
                    pipe.expire(dev_key, ttl_seconds)
            else:
                pipe.delete(f"session_fp:{clean}")
            if pipe is not redis_client:
                pipe.execute()
            return
        except Exception as err:
            logger.warning(f"Redis set failed for session:{clean}: {err}")
            return

    if _is_dsql_sessions_enabled():
        try:
            from src.api.dsql_client import run_dsql_transaction

            with _SESSION_LOCK:
                _ensure_dsql_sessions_table()

                def _upsert_session_tx(tx: Any) -> None:
                    now_ts = int(time.time())
                    expires_at = now_ts + int(ttl_seconds)
                    existing_rows = tx.execute(
                        "SELECT device_fingerprint, session_ids_json, expires_at FROM user_sessions WHERE email = ?",
                        (clean,),
                        fetch_all=False,
                    )
                    session_ids = [clean_sid]
                    if existing_rows:
                        existing = existing_rows[0]
                        prev_fp = _clean_fingerprint(existing.get("device_fingerprint"))
                        prev_exp = int(existing.get("expires_at") or 0)
                        if prev_exp > now_ts and clean_fp and prev_fp == clean_fp:
                            try:
                                prev_ids = json.loads(existing.get("session_ids_json") or "[]")
                                if isinstance(prev_ids, list):
                                    session_ids = [s for s in prev_ids if isinstance(s, str) and s]
                                    if clean_sid not in session_ids:
                                        session_ids.append(clean_sid)
                                    session_ids = session_ids[-50:]
                            except (json.JSONDecodeError, TypeError, ValueError):
                                session_ids = [clean_sid]

                    tx.execute(
                        """
                        INSERT INTO user_sessions (
                            email, active_session_id, device_fingerprint, session_ids_json, expires_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?)
                        ON CONFLICT (email) DO UPDATE SET
                            active_session_id = excluded.active_session_id,
                            device_fingerprint = excluded.device_fingerprint,
                            session_ids_json = excluded.session_ids_json,
                            expires_at = excluded.expires_at,
                            updated_at = excluded.updated_at
                        """,
                        (
                            clean,
                            clean_sid,
                            clean_fp,
                            json.dumps(session_ids),
                            expires_at,
                            now_ts,
                        ),
                    )

                run_dsql_transaction(_upsert_session_tx, max_retries=3)
                return
        except Exception as err:
            logger.warning(f"DSQL session set failed for {clean}: {err}")
            return

    with _SESSION_LOCK:
        _CLEARED_SESSIONS.discard(clean)
        ACTIVE_USER_SESSIONS[clean] = clean_sid
        current_dev = ACTIVE_USER_DEVICES.get(clean)

        if current_dev and clean_fp and current_dev.get("device_fingerprint") == clean_fp:
            # Same device: record new session ID alongside previous ones for tab coexistence
            current_dev.setdefault("session_ids", set()).add(clean_sid)
            current_dev["active_session_id"] = clean_sid
        else:
            # New device or initial login: set active device and session
            ACTIVE_USER_DEVICES[clean] = {
                "device_fingerprint": clean_fp,
                "active_session_id": clean_sid,
                "session_ids": {clean_sid},
            }


def is_session_valid_on_device(
    email: str,
    session_id: str,
    device_fingerprint: str | None = None,
) -> bool:
    """Evaluates whether session is valid for this user on this device.

    Returns True only when an active session record exists in the authoritative store
    (Redis, Aurora DSQL user_sessions, or local process registry) AND:
    1. If a non-empty device_fingerprint was bound at login, caller fingerprint matches it.
    2. session_id matches the latest active session OR belongs to the same device's active set.
    Never auto-registers unknown session_ids when active_sess is missing.
    """
    clean = _clean_email(email)
    clean_sid = _clean_session_id(session_id)
    if not clean or not clean_sid:
        return False
    clean_fp = _clean_fingerprint(device_fingerprint)

    redis_client = _get_redis_client()
    if redis_client is not None:
        try:
            if redis_client.get(f"session_cleared:{clean}"):
                return False
            active_sess = redis_client.get(f"session:{clean}")
            if not active_sess:
                return False
            active_fp = _clean_fingerprint(redis_client.get(f"session_fp:{clean}"))
            if active_fp and clean_fp != active_fp:
                return False
            if clean_sid == active_sess:
                return True
            if not clean_fp or not active_fp:
                return False
            if hasattr(redis_client, "sismember"):
                return bool(redis_client.sismember(f"session_dev:{clean}:{clean_fp}", clean_sid))
            return False
        except Exception as err:
            logger.warning(f"Redis session validation failed for {clean}: {err}")
            return False

    if _is_dsql_sessions_enabled():
        try:
            from src.api.dsql_client import execute_dsql_query

            _ensure_dsql_sessions_table()
            rows = execute_dsql_query(
                "SELECT active_session_id, device_fingerprint, session_ids_json, expires_at FROM user_sessions WHERE email = ?",
                (clean,),
                fetch_all=False,
            )
            if not rows:
                return False
            row = rows[0]
            if int(row.get("expires_at") or 0) <= int(time.time()):
                return False
            active_sess = row.get("active_session_id")
            active_fp = _clean_fingerprint(row.get("device_fingerprint"))
            try:
                valid_sessions = json.loads(row.get("session_ids_json") or "[]")
                if not isinstance(valid_sessions, list):
                    valid_sessions = []
            except (json.JSONDecodeError, TypeError, ValueError):
                valid_sessions = []
            return _verify_session_record(active_sess, active_fp, valid_sessions, clean_sid, clean_fp)
        except Exception as err:
            logger.warning(f"DSQL session validation failed for {clean}: {err}")
            return False

    with _SESSION_LOCK:
        if clean in _CLEARED_SESSIONS:
            return False
        active_sess = ACTIVE_USER_SESSIONS.get(clean)
        if active_sess is None:
            return False
        dev_info = ACTIVE_USER_DEVICES.get(clean)
        active_fp = _clean_fingerprint(dev_info.get("device_fingerprint")) if dev_info else None
        valid_sessions = dev_info.get("session_ids", set()) if dev_info else set()
        return _verify_session_record(active_sess, active_fp, valid_sessions, clean_sid, clean_fp)


def clear_active_session(email: str) -> str | None:
    """Remove and return the active session for a user thread-safely."""
    clean = _clean_email(email)
    if not clean:
        return None

    redis_client = _get_redis_client()
    if redis_client is not None:
        try:
            prev_sess = redis_client.get(f"session:{clean}")
            prev_fp = _clean_fingerprint(redis_client.get(f"session_fp:{clean}"))
            redis_client.delete(f"session:{clean}")
            redis_client.delete(f"session_fp:{clean}")
            redis_client.delete(f"session_dev:{clean}")
            if prev_fp:
                redis_client.delete(f"session_dev:{clean}:{prev_fp}")
            if hasattr(redis_client, "scan_iter"):
                for key in list(redis_client.scan_iter(match=f"session_dev:{clean}:*")):
                    redis_client.delete(key)
            redis_client.set(f"session_cleared:{clean}", "1", ex=86400)
            return prev_sess
        except Exception as err:
            logger.warning(f"Redis delete failed for session:{clean}: {err}")
            return None

    if _is_dsql_sessions_enabled():
        try:
            from src.api.dsql_client import execute_dsql_query

            _ensure_dsql_sessions_table()
            rows = execute_dsql_query(
                "SELECT active_session_id FROM user_sessions WHERE email = ?",
                (clean,),
                fetch_all=False,
            )
            prev_sess = rows[0].get("active_session_id") if rows else None
            execute_dsql_query("DELETE FROM user_sessions WHERE email = ?", (clean,))
            with _SESSION_LOCK:
                _CLEARED_SESSIONS.add(clean)
                ACTIVE_USER_DEVICES.pop(clean, None)
                ACTIVE_USER_SESSIONS.pop(clean, None)
            return prev_sess
        except Exception as err:
            logger.warning(f"DSQL session clear failed for {clean}: {err}")

    with _SESSION_LOCK:
        _CLEARED_SESSIONS.add(clean)
        ACTIVE_USER_DEVICES.pop(clean, None)
        return ACTIVE_USER_SESSIONS.pop(clean, None)


def clear_all_sessions() -> None:
    """Clear all active sessions across Redis, DSQL, and local registries (primarily for test resets)."""
    redis_client = _get_redis_client()
    if redis_client is not None:
        try:
            patterns = ("session:*", "session_fp:*", "session_dev:*", "session_cleared:*")
            for pattern in patterns:
                if hasattr(redis_client, "scan_iter"):
                    keys = list(redis_client.scan_iter(match=pattern))
                elif hasattr(redis_client, "keys"):
                    keys = list(redis_client.keys(pattern))
                else:
                    keys = []
                if keys:
                    try:
                        redis_client.delete(*keys)
                    except TypeError:
                        for key in keys:
                            redis_client.delete(key)
        except Exception as err:
            logger.debug(f"Redis clear_all_sessions error: {err}")

    if _is_dsql_sessions_enabled():
        try:
            from src.api.dsql_client import execute_dsql_query

            _ensure_dsql_sessions_table()
            execute_dsql_query("DELETE FROM user_sessions")
        except Exception as err:
            logger.debug(f"DSQL clear_all_sessions error: {err}")

    with _SESSION_LOCK:
        _CLEARED_SESSIONS.clear()
        ACTIVE_USER_DEVICES.clear()
        ACTIVE_USER_SESSIONS.clear()
