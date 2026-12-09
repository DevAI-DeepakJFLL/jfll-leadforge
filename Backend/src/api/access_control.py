import hashlib
import json
import os
import re
import secrets
import threading
import time
from datetime import UTC, datetime, timedelta
from enum import Enum
from pathlib import Path
from typing import Any

from src.api.config import settings
from src.api.logger import logger
from src.api.session_store import clear_active_session

# Thread lock for thread-safe concurrent in-memory reads and atomic disk operations
_ACCESS_LOCK = threading.RLock()
_S3_IO_LOCK = threading.Lock()
_S3_CLIENT: Any = None
_S3_CLIENT_FACTORY: Any = None
_S3_CLIENT_LOCK = threading.Lock()
_LAST_S3_ETAG: str | None = None
_S3_SYNC_STATE: str = "unknown"  # "unknown" | "not_found" | "restored" | "error"
_CACHED_DATA: dict[str, Any] | None = None
_CACHED_MTIME: float = 0.0
_CACHED_STORAGE_KEY: str = ""
_CACHED_ALLOWLIST_MAP: dict[str, dict[str, Any]] = {}
_CACHED_BLOCKED_IPS: set[str] = set()
_CACHED_BLOCKED_FINGERPRINTS: set[str] = set()
_LAST_S3_SYNC_AT: float = 0.0
_S3_SYNC_TTL_SECONDS: float = 15.0
SETUP_TOKEN_TTL_HOURS = 48


def _is_s3_enabled() -> bool:
    return bool(os.getenv("AWS_LAMBDA_FUNCTION_NAME") or os.getenv("ENABLE_S3_ACCESS_BACKUP"))


def _get_s3_client():
    """Lazily initializes and reuses a module-level boto3 S3 client."""
    global _S3_CLIENT, _S3_CLIENT_FACTORY
    import boto3

    if _S3_CLIENT is None or (_S3_CLIENT_FACTORY is not None and _S3_CLIENT_FACTORY is not boto3.client):
        with _S3_CLIENT_LOCK:
            if _S3_CLIENT is None or (_S3_CLIENT_FACTORY is not None and _S3_CLIENT_FACTORY is not boto3.client):
                _S3_CLIENT_FACTORY = boto3.client
                _S3_CLIENT = boto3.client("s3", region_name=settings.aws_region)
    return _S3_CLIENT


def _rebuild_cache(data: dict[str, Any], storage_path: Path, mtime: float) -> None:
    global _CACHED_DATA, _CACHED_STORAGE_KEY, _CACHED_MTIME, _CACHED_ALLOWLIST_MAP, _CACHED_BLOCKED_IPS, _CACHED_BLOCKED_FINGERPRINTS
    _CACHED_DATA = data
    _CACHED_STORAGE_KEY = str(storage_path)
    _CACHED_MTIME = mtime
    _CACHED_ALLOWLIST_MAP = {
        entry.get("email", "").strip().lower(): entry
        for entry in data.get("allowlist", [])
        if entry.get("email")
    }
    _CACHED_BLOCKED_IPS = {
        entry.get("ip", "").strip()
        for entry in data.get("blocked_entities", [])
        if entry.get("ip") and entry.get("status", "active") == "active"
    }
    _CACHED_BLOCKED_FINGERPRINTS = {
        entry.get("fingerprint", "").strip()
        for entry in data.get("blocked_entities", [])
        if entry.get("fingerprint") and entry.get("status", "active") == "active"
    }

ROOT_ADMIN_EMAILS = {
    "deepak@jfll.com",
    "tyra.theknath@jfll.com",
    "tyra@jfll.com",
}

class Permission(str, Enum):
    VIEW_LEADS = "view_leads"
    LOG_APPROACH = "log_approach"
    GENERATE_REPORT = "generate_report"
    EXPORT_DOCX = "export_docx"
    EXPORT_CSV = "export_csv"
    ENRICH_WEB = "enrich_web"
    ADMIN_PORTAL = "admin_portal"
    MANAGE_USERS = "manage_users"


ALL_PERMISSIONS = frozenset(Permission)

ROLE_PERMISSIONS: dict[str, set[Permission]] = {
    "Root Admin": set(ALL_PERMISSIONS),
    "Tech Lead": set(ALL_PERMISSIONS),
    "Admin": set(ALL_PERMISSIONS),
    "Leadership": {
        Permission.VIEW_LEADS,
        Permission.LOG_APPROACH,
        Permission.GENERATE_REPORT,
        Permission.EXPORT_DOCX,
        Permission.EXPORT_CSV,
        Permission.ENRICH_WEB,
        Permission.ADMIN_PORTAL,
    },
    "Commercial": {
        Permission.VIEW_LEADS,
        Permission.LOG_APPROACH,
        Permission.GENERATE_REPORT,
        Permission.EXPORT_DOCX,
        Permission.EXPORT_CSV,
        Permission.ENRICH_WEB,
    },
    "Sales Executive": {
        Permission.VIEW_LEADS,
        Permission.LOG_APPROACH,
        Permission.GENERATE_REPORT,
        Permission.EXPORT_DOCX,
        Permission.EXPORT_CSV,
        Permission.ENRICH_WEB,
    },
    "Operations": {
        Permission.VIEW_LEADS,
        Permission.LOG_APPROACH,
        Permission.GENERATE_REPORT,
        Permission.EXPORT_DOCX,
    },
    "Viewer": {
        Permission.VIEW_LEADS,
    },
}


def has_permission(role: str | None, perm: Permission | str) -> bool:
    """Safe lookup returning boolean if given role possesses the specified permission."""
    if not role or not isinstance(role, str):
        return False

    clean_role = role.strip()
    target_perm = perm if isinstance(perm, Permission) else None
    if target_perm is None and isinstance(perm, str):
        try:
            target_perm = Permission(perm)
        except ValueError:
            return False

    perms = ROLE_PERMISSIONS.get(clean_role)
    if perms is None:
        for r_name, r_perms in ROLE_PERMISSIONS.items():
            if r_name.lower() == clean_role.lower():
                perms = r_perms
                break

    if perms is None:
        return False

    return target_perm in perms

DEFAULT_AUTHORIZED_DIGESTS: dict[str, dict[str, str]] = {
    # Tyra Theknath
    "0f1b6d2600c03c27cdca25ea523982fe047b6e332ce1479cfa8fedd0f04fe478": {
        "role": "Leadership",
        "name": "Tyra Theknath",
    },
    # Deepak Naidu (deepak@jfll.com)
    "fb11d6dc98153163787779a2fd66ccf896b369089def0c31cc103e5722db6cf2": {
        "role": "Tech Lead",
        "name": "Deepak Naidu",
    },
    # Akash Dhara
    "c784d6a18385d82a93e4017eee6d64a3c03b196e3d080a46e73bfb5b717c80be": {
        "role": "Operations",
        "name": "Akash Dhara",
    },
    # Snehal Birje
    "6c94ee02a8480810b2daff09013956d2def3ff2b90baf3c18f4f7a3ae53a9f59": {
        "role": "Commercial",
        "name": "Snehal Birje",
    },
    # Tester (tester@jfll.com)
    "e1cfb13de6e28bf72369602106df0e89bb52e2a5560b92c34176f1272ed161b9": {
        "role": "Commercial",
        "name": "Tester",
    },
}

DEFAULT_INITIAL_PASSWORD = "Jet@123"


def _issue_setup_token_fields(now_dt: datetime | None = None) -> tuple[str, str, str]:
    """Generates a cryptographically random setup token and its SHA-256 hash and expiry."""
    now = now_dt or datetime.now(UTC)
    raw_token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    expires_at = (now + timedelta(hours=SETUP_TOKEN_TTL_HOURS)).isoformat()
    return raw_token, token_hash, expires_at


def hash_password(password: str) -> tuple[str, str]:
    """
    Hashes a password using hashlib.scrypt with salt = secrets.token_bytes(16), n=16384, r=8, p=1.
    Returns (hex_hash, hex_salt).
    """
    if not password:
        raise ValueError("Password cannot be empty")
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=16384,
        r=8,
        p=1,
    )
    return dk.hex(), salt.hex()


def verify_password(password: str, stored_hash: str, stored_salt: str) -> bool:
    """
    Computes scrypt hash and verifies in constant time using secrets.compare_digest.
    """
    if not password or not stored_hash or not stored_salt:
        return False
    try:
        salt_bytes = bytes.fromhex(stored_salt)
        dk = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt_bytes,
            n=16384,
            r=8,
            p=1,
        )
        return secrets.compare_digest(stored_hash, dk.hex())
    except Exception as err:
        logger.debug("Password verification error: %s", err)
        return False


DEFAULT_SEEDED_USERS = [
    {
        "email": "deepak@jfll.com",
        "name": "Deepak Naidu",
        "role": "Tech Lead",
        "status": "active",
        "added_at": "2026-10-20T00:00:00Z",
        "added_by": "system_bootstrap",
    },
    {
        "email": "tyra.theknath@jfll.com",
        "name": "Tyra Theknath",
        "role": "Leadership",
        "status": "active",
        "added_at": "2026-10-20T00:00:00Z",
        "added_by": "system_bootstrap",
    },
    {
        "email": "akash.dhara@jfll.com",
        "name": "Akash Dhara",
        "role": "Operations",
        "status": "active",
        "added_at": "2026-10-20T00:00:00Z",
        "added_by": "system_bootstrap",
    },
    {
        "email": "snehal.birje@jfll.com",
        "name": "Snehal Birje",
        "role": "Commercial",
        "status": "active",
        "added_at": "2026-10-20T00:00:00Z",
        "added_by": "system_bootstrap",
    },
    {
        "email": "tester@jfll.com",
        "name": "Tester",
        "role": "Commercial",
        "status": "active",
        "added_at": "2026-11-15T00:00:00Z",
        "added_by": "system_bootstrap",
    },
]


def get_storage_path() -> Path:
    """Resolves the persistence path for access_control.json."""
    custom_path = os.getenv("ACCESS_CONTROL_PATH")
    if custom_path:
        return Path(custom_path)
    if os.getenv("AWS_LAMBDA_FUNCTION_NAME"):
        return Path("/tmp/data/access_control.json")
    base_dir = Path(__file__).resolve().parent.parent.parent
    return base_dir / "data" / "access_control.json"


S3_ACCESS_CONTROL_KEY = "config/access_control.json"


def _is_s3_not_found(err: Exception) -> bool:
    resp = getattr(err, "response", None)
    if not isinstance(resp, dict):
        return False
    code = str(resp.get("Error", {}).get("Code", ""))
    http_status = resp.get("ResponseMetadata", {}).get("HTTPStatusCode")
    return code in ("NoSuchKey", "404", "NotFound") or http_status == 404


def _is_s3_conflict(err: Exception) -> bool:
    resp = getattr(err, "response", None)
    if not isinstance(resp, dict):
        return False
    code = str(resp.get("Error", {}).get("Code", ""))
    http_status = resp.get("ResponseMetadata", {}).get("HTTPStatusCode")
    return code in ("PreconditionFailed", "ConditionalRequestConflict") or http_status in (412, 409)


def _swap_restored_s3_bytes(storage_path: Path, body_bytes: bytes | bytearray, etag: str | None) -> None:
    """Atomically writes downloaded S3 bytes into storage_path and updates ETag/sync metadata."""
    global _CACHED_DATA, _CACHED_MTIME, _LAST_S3_ETAG, _S3_SYNC_STATE, _LAST_S3_SYNC_AT
    tmp_path = storage_path.with_suffix(".s3tmp")
    storage_path.parent.mkdir(parents=True, exist_ok=True)
    with open(tmp_path, "wb") as f:
        f.write(body_bytes)
        f.flush()
        os.fsync(f.fileno())
    try:
        os.chmod(tmp_path, 0o600)
    except OSError:
        pass

    with _ACCESS_LOCK:
        os.replace(tmp_path, storage_path)
        try:
            os.chmod(storage_path, 0o600)
        except OSError:
            pass
        _CACHED_DATA = None
        _CACHED_MTIME = 0.0
        _LAST_S3_ETAG = etag
        _S3_SYNC_STATE = "restored"
        _LAST_S3_SYNC_AT = time.monotonic()


def _restore_from_s3(storage_path: Path) -> str:
    """Restores access_control.json from S3 atomically.

    Returns:
        "restored" when object was downloaded and swapped into storage_path,
        "not_found" when S3 returned NoSuchKey / 404 (safe to seed initial defaults),
        "error" on transient or authorization failures (must NOT overwrite S3).
    """
    global _LAST_S3_ETAG, _S3_SYNC_STATE, _LAST_S3_SYNC_AT
    tmp_path = storage_path.with_suffix(".s3tmp")
    try:
        s3 = _get_s3_client()
        resp = s3.get_object(Bucket=settings.s3_bucket, Key=S3_ACCESS_CONTROL_KEY)
        body_bytes = resp["Body"].read()
        if not isinstance(body_bytes, (bytes, bytearray)):
            raise TypeError("Unexpected S3 get_object Body type")

        _swap_restored_s3_bytes(storage_path, body_bytes, resp.get("ETag"))

        logger.info(
            "Access Control: Restored access_control.json from s3://%s/%s",
            settings.s3_bucket,
            S3_ACCESS_CONTROL_KEY,
        )
        return "restored"
    except Exception as err:
        try:
            if tmp_path.exists():
                tmp_path.unlink()
        except OSError:
            pass
        if _is_s3_not_found(err):
            with _ACCESS_LOCK:
                _LAST_S3_ETAG = None
                _S3_SYNC_STATE = "not_found"
                _LAST_S3_SYNC_AT = time.monotonic()
            logger.info("Access Control: S3 key missing (%s); initial seed allowed", S3_ACCESS_CONTROL_KEY)
            return "not_found"
        with _ACCESS_LOCK:
            _S3_SYNC_STATE = "error"
            _LAST_S3_SYNC_AT = 0.0
        logger.warning("Access Control: S3 restore failed (preserving remote state): %s", err)
        return "error"


def _backup_to_s3(storage_path: Path) -> None:
    """Uploads latest access_control.json to S3 under _S3_IO_LOCK with strict state/ETag guards."""
    global _CACHED_DATA, _CACHED_MTIME, _LAST_S3_ETAG, _S3_SYNC_STATE, _LAST_S3_SYNC_AT
    try:
        s3 = _get_s3_client()
        with _ACCESS_LOCK:
            sync_state = _S3_SYNC_STATE
            etag = _LAST_S3_ETAG

        if sync_state in ("unknown", "error"):
            try:
                probe_resp = s3.get_object(Bucket=settings.s3_bucket, Key=S3_ACCESS_CONTROL_KEY)
                probe_bytes = probe_resp["Body"].read()
                if not isinstance(probe_bytes, (bytes, bytearray)):
                    raise TypeError("Unexpected S3 get_object Body type")
                _swap_restored_s3_bytes(storage_path, probe_bytes, probe_resp.get("ETag"))
                logger.warning(
                    "Access Control: Restored existing remote S3 state before backup (sync_state=%s); skipping un-synced overwrite",
                    sync_state,
                )
                return
            except Exception as probe_err:
                if _is_s3_not_found(probe_err):
                    with _ACCESS_LOCK:
                        _LAST_S3_ETAG = None
                        _S3_SYNC_STATE = "not_found"
                        _LAST_S3_SYNC_AT = time.monotonic()
                        sync_state = "not_found"
                        etag = None
                else:
                    with _ACCESS_LOCK:
                        _S3_SYNC_STATE = "error"
                        _LAST_S3_SYNC_AT = 0.0
                    logger.warning(
                        "Access Control: S3 state unverified (%s); skipping S3 backup to avoid overwrite: %s",
                        sync_state,
                        probe_err,
                    )
                    return

        with _ACCESS_LOCK:
            raw_bytes = storage_path.read_bytes()
            if _S3_SYNC_STATE in ("restored", "not_found"):
                sync_state = _S3_SYNC_STATE
            etag = _LAST_S3_ETAG

        put_kwargs: dict[str, Any] = {
            "Bucket": settings.s3_bucket,
            "Key": S3_ACCESS_CONTROL_KEY,
            "Body": raw_bytes,
            "ContentType": "application/json",
        }
        if sync_state == "not_found":
            put_kwargs["IfNoneMatch"] = "*"
        elif etag:
            put_kwargs["IfMatch"] = etag

        resp = s3.put_object(**put_kwargs)
        with _ACCESS_LOCK:
            _S3_SYNC_STATE = "restored"
            _LAST_S3_SYNC_AT = time.monotonic()
            if isinstance(resp, dict) and resp.get("ETag"):
                _LAST_S3_ETAG = resp["ETag"]
        logger.info(
            "Access Control: Persisted access_control.json to s3://%s/%s",
            settings.s3_bucket,
            S3_ACCESS_CONTROL_KEY,
        )
    except Exception as err:
        if _is_s3_conflict(err):
            with _ACCESS_LOCK:
                _LAST_S3_SYNC_AT = 0.0
                _CACHED_DATA = None
                _CACHED_MTIME = 0.0
                _S3_SYNC_STATE = "unknown"
            logger.warning("Access Control: S3 ETag/conditional conflict; reset sync state for re-fetch")
        else:
            logger.warning("Access Control: S3 backup skipped or failed: %s", err)


def _seed_initial_data() -> dict[str, Any]:
    """Generates the initial bootstrap access control dataset.

    In local/dev mode, seeded users receive DEFAULT_INITIAL_PASSWORD for offline test ergonomics.
    In production or AWS Lambda, hardcoded default passwords are NEVER seeded.
    """
    is_prod_or_lambda = settings.env == "production" or bool(os.getenv("AWS_LAMBDA_FUNCTION_NAME"))
    bootstrap_pwd = os.getenv("BOOTSTRAP_INITIAL_PASSWORD", "").strip()

    default_hash: str | None = None
    default_salt: str | None = None
    if not is_prod_or_lambda:
        default_hash, default_salt = hash_password(DEFAULT_INITIAL_PASSWORD)
    elif len(bootstrap_pwd) >= 6:
        default_hash, default_salt = hash_password(bootstrap_pwd)

    allowlist = []
    for u in DEFAULT_SEEDED_USERS:
        entry = dict(u)
        if default_hash and default_salt:
            entry["password_hash"] = default_hash
            entry["salt"] = default_salt
            entry["is_password_set"] = True
        else:
            _, token_hash, expires_at = _issue_setup_token_fields()
            entry["password_hash"] = None
            entry["salt"] = None
            entry["is_password_set"] = False
            entry["setup_token_hash"] = token_hash
            entry["setup_token_expires_at"] = expires_at
        allowlist.append(entry)

    existing_emails = {u["email"].lower() for u in allowlist}

    # Include any custom allowed_emails configured in environment
    for email in settings.allowed_emails:
        clean = email.strip().lower()
        if clean and clean not in existing_emails:
            local_part = clean.split("@")[0]
            derived_name = local_part.replace(".", " ").replace("_", " ").title()
            allowlist.append(
                {
                    "email": clean,
                    "name": derived_name or "Authorized Personnel",
                    "role": settings.default_user_role or "Commercial",
                    "status": "active",
                    "added_at": datetime.now(UTC).isoformat(),
                    "added_by": "env_config",
                    "password_hash": None,
                    "salt": None,
                    "is_password_set": False,
                }
            )
            existing_emails.add(clean)

    return {
        "version": 1,
        "allowlist": allowlist,
        "access_requests": [],
        "blocked_entities": [],
    }


def _persist_local_access_data(data: dict[str, Any]) -> Path:
    """Atomically writes access control state to local disk and refreshes memory cache."""
    storage_path = get_storage_path()
    storage_path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = storage_path.with_suffix(".tmp")
    raw_json = json.dumps(data, indent=2, ensure_ascii=False)
    payload_bytes = raw_json.encode("utf-8")

    with open(temp_path, "wb") as f:
        f.write(payload_bytes)
        f.flush()
        os.fsync(f.fileno())

    try:
        os.chmod(temp_path, 0o600)
    except OSError:
        pass

    os.replace(temp_path, storage_path)
    try:
        os.chmod(storage_path, 0o600)
    except OSError:
        pass
    try:
        mtime = storage_path.stat().st_mtime
    except OSError:
        mtime = 0.0
    _rebuild_cache(data, storage_path, mtime)
    return storage_path


def _read_local_access_data(storage_path: Path) -> dict[str, Any]:
    """Reads and normalizes access control JSON from local disk (caller holds _ACCESS_LOCK)."""
    current_mtime = storage_path.stat().st_mtime
    if (
        _CACHED_DATA is not None
        and _CACHED_STORAGE_KEY == str(storage_path)
        and _CACHED_MTIME == current_mtime
    ):
        return _CACHED_DATA

    with open(storage_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise TypeError("Corrupt access control file structure")
    data.setdefault("allowlist", [])
    data.setdefault("access_requests", [])
    data.setdefault("blocked_entities", [])

    for entry in data.get("allowlist", []):
        entry.setdefault("password_hash", None)
        entry.setdefault("salt", None)
        entry["is_password_set"] = bool(entry.get("is_password_set") and entry.get("password_hash"))

    _rebuild_cache(data, storage_path, current_mtime)
    return data


def _needs_s3_sync(storage_path: Path) -> bool:
    if not _is_s3_enabled():
        return False
    if not storage_path.exists():
        return True
    if _S3_SYNC_STATE in ("unknown", "error"):
        return True
    is_lambda = bool(os.getenv("AWS_LAMBDA_FUNCTION_NAME"))
    return bool(
        is_lambda
        and (_LAST_S3_SYNC_AT <= 0.0 or (time.monotonic() - _LAST_S3_SYNC_AT) >= _S3_SYNC_TTL_SECONDS)
    )


def load_access_data() -> dict[str, Any]:
    """Loads access control state from memory/disk, syncing with S3 safely outside _ACCESS_LOCK."""
    storage_path = get_storage_path()

    with _ACCESS_LOCK:
        if (
            _CACHED_DATA is not None
            and _CACHED_STORAGE_KEY == str(storage_path)
            and storage_path.exists()
            and not _needs_s3_sync(storage_path)
            and storage_path.stat().st_mtime == _CACHED_MTIME
        ):
            return _CACHED_DATA

    if _needs_s3_sync(storage_path):
        with _S3_IO_LOCK:
            if _needs_s3_sync(storage_path):
                restore_status = _restore_from_s3(storage_path)
                if restore_status == "not_found":
                    if not storage_path.exists():
                        initial_data = _seed_initial_data()
                        try:
                            with _ACCESS_LOCK:
                                s_path = _persist_local_access_data(initial_data)
                            _backup_to_s3(s_path)
                        except OSError as save_err:
                            logger.warning(
                                "Access Control: Unable to persist initial data (%s), keeping in-memory cache",
                                save_err,
                            )
                            with _ACCESS_LOCK:
                                _rebuild_cache(initial_data, storage_path, 0.0)
                        return initial_data
                elif restore_status == "error" and not storage_path.exists():
                    # Transient/auth S3 error: NEVER overwrite S3 with seeded defaults.
                    with _ACCESS_LOCK:
                        if _CACHED_DATA is not None and _CACHED_STORAGE_KEY == str(storage_path):
                            return _CACHED_DATA
                        initial_data = _seed_initial_data()
                        _rebuild_cache(initial_data, storage_path, 0.0)
                        return initial_data

    with _ACCESS_LOCK:
        if not storage_path.exists():
            initial_data = _seed_initial_data()
            try:
                _persist_local_access_data(initial_data)
            except OSError as save_err:
                logger.warning("Access Control: Unable to persist initial data (%s), keeping in-memory cache", save_err)
                _rebuild_cache(initial_data, storage_path, 0.0)
            return initial_data

        try:
            return _read_local_access_data(storage_path)
        except Exception as err:
            logger.warning(
                "Access Control: Could not read JSON storage (%s), using initial bootstrap",
                err,
            )
            fallback = _seed_initial_data()
            _rebuild_cache(fallback, storage_path, 0.0)
            return fallback


def save_access_data(data: dict[str, Any]) -> None:
    """
    Atomically writes access control state to disk and backs up to S3 outside _ACCESS_LOCK.
    """
    with _ACCESS_LOCK:
        storage_path = _persist_local_access_data(data)

    if _is_s3_enabled():
        with _S3_IO_LOCK:
            _backup_to_s3(storage_path)


def _load_or_init_in_lock() -> dict[str, Any]:
    """Reads current state from local cache/disk while _ACCESS_LOCK is held (never performs S3 I/O)."""
    storage_path = get_storage_path()
    if storage_path.exists():
        try:
            return _read_local_access_data(storage_path)
        except Exception as err:
            logger.debug("Access Control: Could not read local storage in lock (%s), falling back", err)
    if _CACHED_DATA is not None and _CACHED_STORAGE_KEY == str(storage_path):
        return _CACHED_DATA
    fallback = _seed_initial_data()
    _rebuild_cache(fallback, storage_path, 0.0)
    return fallback


def _sync_s3_backup(storage_path: Path) -> None:
    if _is_s3_enabled():
        with _S3_IO_LOCK:
            _backup_to_s3(storage_path)


def _public_allowlist_entry(entry: dict[str, Any], setup_token: str | None = None) -> dict[str, Any]:
    """Returns a copy of an allowlist record stripped of internal secret hashes."""
    cleaned = {
        k: v
        for k, v in entry.items()
        if k not in ("password_hash", "salt", "setup_token_hash")
    }
    if setup_token:
        cleaned["setup_token"] = setup_token
    return cleaned


def get_email_status(email: str) -> str | None:
    """Returns 'active', 'revoked', or None if not registered in the allowlist."""
    clean_email = email.strip().lower()
    if not clean_email:
        return None

    load_access_data()
    with _ACCESS_LOCK:
        entry = _CACHED_ALLOWLIST_MAP.get(clean_email)
        if entry:
            return entry.get("status")

    if clean_email in ROOT_ADMIN_EMAILS:
        return "active"
    env_allowed = {e.strip().lower() for e in getattr(settings, "allowed_emails", []) if e and e.strip()}
    if clean_email in env_allowed:
        return "active"
    return None


def is_email_active(email: str) -> bool:
    """Checks whether an email has active status in the allowlist."""
    status = get_email_status(email)
    return status == "active"


def get_user_profile_by_email(email: str) -> tuple[str, str]:
    """Retrieves full name and role from the active allowlist."""
    clean_email = email.strip().lower()
    load_access_data()
    with _ACCESS_LOCK:
        entry = _CACHED_ALLOWLIST_MAP.get(clean_email)
        if entry:
            name = entry.get("name") or clean_email.split("@")[0].replace(".", " ").title()
            role = entry.get("role") or settings.default_user_role
            return name, role

    # Fallback for root admin
    if clean_email == "deepak@jfll.com":
        return "Deepak Naidu", "Tech Lead"
    if clean_email in ("tyra.theknath@jfll.com", "tyra@jfll.com"):
        return "Tyra Theknath", "Leadership"

    local_part = clean_email.split("@")[0]
    return local_part.replace(".", " ").title(), settings.default_user_role


def get_allowlist(status: str | None = None, search: str | None = None) -> list[dict[str, Any]]:
    """Returns allowlist records with optional status and substring search filter."""
    data = load_access_data()
    with _ACCESS_LOCK:
        items = [_public_allowlist_entry(i) for i in data.get("allowlist", [])]

    if status and status.lower() != "all":
        items = [i for i in items if i.get("status", "").lower() == status.lower()]

    if search and search.strip():
        term = search.strip().lower()
        items = [
            i
            for i in items
            if term in i.get("email", "").lower()
            or term in i.get("name", "").lower()
            or term in i.get("role", "").lower()
        ]

    # Sort root admins first, then alphabetical by name
    def sort_key(item: dict[str, Any]):
        email = item.get("email", "").lower()
        is_root = 0 if email in ROOT_ADMIN_EMAILS else 1
        name = item.get("name", "").lower()
        return (is_root, name)

    return sorted(items, key=sort_key)


def add_to_allowlist(
    email: str,
    name: str,
    role: str = "Commercial",
    added_by: str = "admin",
) -> dict[str, Any]:
    """Adds a new authorized personnel entry or updates existing entry."""
    clean_email = email.strip().lower()
    clean_name = name.strip() or clean_email.split("@")[0].replace(".", " ").title()
    clean_role = role.strip() or "Commercial"

    if "@" not in clean_email or "." not in clean_email.split("@")[-1]:
        raise ValueError("Invalid email address format")
    if clean_role not in ROLE_PERMISSIONS:
        raise ValueError(f"Unsupported role '{clean_role}'. Must be one of: {', '.join(ROLE_PERMISSIONS.keys())}")

    load_access_data()
    role_changed = False
    raw_setup_token: str | None = None
    with _ACCESS_LOCK:
        data = _load_or_init_in_lock()
        allowlist = data.get("allowlist", [])

        now_str = datetime.now(UTC).isoformat()
        target_entry = None

        for entry in allowlist:
            if entry.get("email", "").strip().lower() == clean_email:
                prev_role = (entry.get("role") or "").strip()
                if prev_role.lower() != clean_role.lower():
                    role_changed = True
                entry["name"] = clean_name
                entry["role"] = clean_role
                entry["status"] = "active"
                entry["updated_at"] = now_str
                entry["updated_by"] = added_by
                if not entry.get("is_password_set"):
                    raw_setup_token, token_hash, expires_at = _issue_setup_token_fields()
                    entry["setup_token_hash"] = token_hash
                    entry["setup_token_expires_at"] = expires_at
                target_entry = entry
                break

        if not target_entry:
            raw_setup_token, token_hash, expires_at = _issue_setup_token_fields()
            new_entry = {
                "email": clean_email,
                "name": clean_name,
                "role": clean_role,
                "status": "active",
                "added_at": now_str,
                "added_by": added_by,
                "password_hash": None,
                "salt": None,
                "is_password_set": False,
                "setup_token_hash": token_hash,
                "setup_token_expires_at": expires_at,
            }
            allowlist.append(new_entry)
            target_entry = new_entry

        data["allowlist"] = allowlist
        storage_path = _persist_local_access_data(data)
        result_entry = _public_allowlist_entry(target_entry, setup_token=raw_setup_token)

    _sync_s3_backup(storage_path)
    if role_changed:
        try:
            clear_active_session(clean_email)
        except Exception as err:
            logger.debug("Non-critical notice clearing session on role change for %s: %s", clean_email, err)

    logger.info(
        "Access Control: Added/updated allowlist user: %s (%s) by %s",
        clean_email,
        clean_role,
        added_by,
        extra={"event": "ALLOWLIST_UPDATED", "email": clean_email, "role": clean_role, "actor": added_by},
    )
    return result_entry


def set_user_password(email: str, password: str) -> bool:
    """Sets or updates the scrypt password hash and salt for a user."""
    clean_email = email.strip().lower()
    if not clean_email or not password:
        return False
    if len(password) < 6:
        raise ValueError("Password must be at least 6 characters long.")

    hex_hash, hex_salt = hash_password(password)
    now_str = datetime.now(UTC).isoformat()

    load_access_data()
    with _ACCESS_LOCK:
        data = _load_or_init_in_lock()
        allowlist = data.get("allowlist", [])
        target_entry = None

        for entry in allowlist:
            if entry.get("email", "").strip().lower() == clean_email:
                target_entry = entry
                break

        if target_entry:
            target_entry["password_hash"] = hex_hash
            target_entry["salt"] = hex_salt
            target_entry["is_password_set"] = True
            target_entry["password_updated_at"] = now_str
            target_entry.pop("setup_token_hash", None)
            target_entry.pop("setup_token_expires_at", None)
        else:
            clean_digest = hashlib.sha256(clean_email.encode("utf-8")).hexdigest()
            is_auth = (
                clean_email in ROOT_ADMIN_EMAILS
                or clean_email in {e.strip().lower() for e in settings.allowed_emails if e.strip()}
                or clean_digest in DEFAULT_AUTHORIZED_DIGESTS
            )
            if not is_auth:
                return False

            name, role = get_user_profile_by_email(clean_email)
            target_entry = {
                "email": clean_email,
                "name": name,
                "role": role,
                "status": "active",
                "added_at": now_str,
                "added_by": "set_password",
                "password_hash": hex_hash,
                "salt": hex_salt,
                "is_password_set": True,
                "password_updated_at": now_str,
            }
            allowlist.append(target_entry)

        data["allowlist"] = allowlist
        storage_path = _persist_local_access_data(data)

    _sync_s3_backup(storage_path)

    logger.info(
        "Access Control: Password set for %s",
        clean_email,
        extra={"event": "USER_PASSWORD_SET", "email": clean_email},
    )
    return True


def verify_setup_token(email: str, setup_token: str | None) -> bool:
    """Verifies a one-time onboarding setup token against its stored SHA-256 hash and expiry."""
    clean_email = email.strip().lower()
    raw = (setup_token or "").strip()
    if not clean_email or not raw:
        return False

    load_access_data()
    with _ACCESS_LOCK:
        entry = _CACHED_ALLOWLIST_MAP.get(clean_email)
        if not entry or entry.get("status") != "active":
            return False
        stored_hash = entry.get("setup_token_hash")
        expires_str = entry.get("setup_token_expires_at")
        if not stored_hash or not expires_str:
            return False

    try:
        expires_at = datetime.fromisoformat(expires_str)
    except (TypeError, ValueError):
        return False
    if datetime.now(UTC) > expires_at:
        return False

    candidate_hash = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    return secrets.compare_digest(stored_hash, candidate_hash)


def is_user_password_set(email: str) -> bool:
    """Checks whether an authorized email address has an active password set."""
    clean_email = email.strip().lower()
    if not clean_email:
        return False

    load_access_data()
    with _ACCESS_LOCK:
        entry = _CACHED_ALLOWLIST_MAP.get(clean_email)
        if entry:
            return bool(entry.get("is_password_set") and entry.get("password_hash"))

    return False


def verify_user_credentials(email: str, password: str | None) -> tuple[bool, str | None]:
    """
    Verifies user credentials using scrypt and constant-time comparison.
    Returns:
      (True, None) if password is valid.
      (False, "PASSWORD_NOT_SET") if user exists / authorized but has no password configured.
      (False, "PASSWORD_REQUIRED") if user has password set but password was omitted.
      (False, "INVALID_CREDENTIALS") if password does not match.
      (False, "USER_NOT_FOUND") if user is not authorized or not in allowlist.
      (False, "ACCOUNT_REVOKED") if user's account is revoked.
    """
    clean_email = email.strip().lower()
    if not clean_email:
        return False, "INVALID_EMAIL"

    load_access_data()
    with _ACCESS_LOCK:
        entry = _CACHED_ALLOWLIST_MAP.get(clean_email)

    if not entry:
        return False, "USER_NOT_FOUND"

    if entry.get("status") != "active":
        return False, "ACCOUNT_REVOKED"

    if not entry.get("is_password_set"):
        return False, "PASSWORD_NOT_SET"

    stored_hash = entry.get("password_hash")
    stored_salt = entry.get("salt")
    if not stored_hash or not stored_salt:
        return False, "PASSWORD_NOT_SET"

    if not password:
        return False, "PASSWORD_REQUIRED"

    if verify_password(password, stored_hash, stored_salt):
        return True, None

    return False, "INVALID_CREDENTIALS"


def remove_from_allowlist(email: str, removed_by: str = "admin") -> dict[str, Any]:
    """Revokes access for an email address with safety checks for self-lockout."""
    clean_email = email.strip().lower()
    clean_actor = removed_by.strip().lower()

    if clean_email in ROOT_ADMIN_EMAILS:
        raise ValueError(f"Root administrator account '{clean_email}' cannot be revoked.")

    if clean_email == clean_actor:
        raise ValueError("You cannot revoke your own active administrator account.")

    load_access_data()
    with _ACCESS_LOCK:
        data = _load_or_init_in_lock()
        allowlist = data.get("allowlist", [])
        updated_entry = None

        for entry in allowlist:
            if entry.get("email", "").strip().lower() == clean_email:
                entry["status"] = "revoked"
                entry["revoked_at"] = datetime.now(UTC).isoformat()
                entry["revoked_by"] = clean_actor
                entry.pop("setup_token_hash", None)
                entry.pop("setup_token_expires_at", None)
                updated_entry = entry
                break

        if not updated_entry:
            raise KeyError(f"Email '{clean_email}' not found in allowlist.")

        data["allowlist"] = allowlist
        storage_path = _persist_local_access_data(data)
        result_entry = _public_allowlist_entry(updated_entry)

    _sync_s3_backup(storage_path)

    # Invalidate active session immediately in a thread-safe manner
    try:
        clear_active_session(clean_email)
    except Exception as err:
        logger.debug("Non-critical notice clearing session for %s: %s", clean_email, err)

    logger.warning(
        "Access Control: Revoked allowlist user: %s by %s",
        clean_email,
        clean_actor,
        extra={"event": "ALLOWLIST_REVOKED", "email": clean_email, "actor": clean_actor},
    )
    return result_entry


def get_access_requests(status: str | None = None) -> list[dict[str, Any]]:
    """Retrieves access requests with optional status filter."""
    data = load_access_data()
    with _ACCESS_LOCK:
        requests = list(data.get("access_requests", []))

    if status and status.lower() != "all":
        requests = [r for r in requests if r.get("status", "").lower() == status.lower()]

    # Sort descending by requested_at
    return sorted(requests, key=lambda r: r.get("requested_at", ""), reverse=True)


def create_access_request(email: str, name: str, reason: str) -> dict[str, Any]:
    """Submits a new access request from the public login screen."""
    clean_email = email.strip().lower()
    clean_name = name.strip() or clean_email.split("@")[0].replace(".", " ").title()
    clean_reason = reason.strip()

    if "@" not in clean_email or "." not in clean_email.split("@")[-1]:
        raise ValueError("Please provide a valid work email address.")

    if len(clean_reason) < 5:
        raise ValueError("Please provide a reason for requesting dashboard access (at least 5 characters).")

    # Prevent HTML / script injection
    sanitized_reason = re.sub(r"[<>]", "", clean_reason)

    load_access_data()
    with _ACCESS_LOCK:
        data = _load_or_init_in_lock()

        # Check if already active
        for entry in data.get("allowlist", []):
            if entry.get("email", "").strip().lower() == clean_email and entry.get("status") == "active":
                raise ValueError("ALREADY_AUTHORIZED")

        # Check for existing pending request
        for req in data.get("access_requests", []):
            if req.get("email", "").strip().lower() == clean_email and req.get("status") == "pending":
                raise ValueError("PENDING_EXISTS")

        request_id = f"req_{secrets.token_hex(6)}"
        new_request = {
            "id": request_id,
            "email": clean_email,
            "name": clean_name,
            "reason": sanitized_reason,
            "status": "pending",
            "requested_at": datetime.now(UTC).isoformat(),
            "reviewed_at": None,
            "reviewed_by": None,
            "review_notes": None,
        }

        data.setdefault("access_requests", []).append(new_request)
        storage_path = _persist_local_access_data(data)

    _sync_s3_backup(storage_path)

    logger.info(
        "Access Control: New access request received for %s (%s)",
        clean_email,
        clean_name,
        extra={"event": "ACCESS_REQUEST_SUBMITTED", "email": clean_email, "applicant_name": clean_name},
    )
    return new_request


def approve_access_request(
    request_id: str,
    role: str = "Commercial",
    reviewed_by: str = "admin",
    notes: str | None = None,
) -> dict[str, Any]:
    """Approves a pending access request and automatically enrolls the user in the allowlist."""
    clean_role = role.strip() or "Commercial"
    if clean_role not in ROLE_PERMISSIONS:
        raise ValueError(f"Unsupported role '{clean_role}'. Must be one of: {', '.join(ROLE_PERMISSIONS.keys())}")

    load_access_data()
    role_changed = False
    raw_setup_token: str | None = None
    with _ACCESS_LOCK:
        data = _load_or_init_in_lock()
        requests = data.get("access_requests", [])
        target_request = None

        for req in requests:
            if req.get("id") == request_id:
                target_request = req
                break

        if not target_request:
            raise KeyError(f"Access request '{request_id}' not found.")
        if target_request.get("status", "pending") != "pending":
            raise ValueError(f"Access request '{request_id}' is already '{target_request.get('status')}'.")

        now_str = datetime.now(UTC).isoformat()
        target_request["status"] = "approved"
        target_request["reviewed_at"] = now_str
        target_request["reviewed_by"] = reviewed_by
        target_request["review_notes"] = notes or "Approved by administrator"

        # Auto-enroll in allowlist atomically within the same lock and single save
        clean_email = target_request["email"].strip().lower()
        clean_name = (target_request.get("name") or "").strip() or clean_email.split("@")[0].replace(".", " ").title()
        allowlist = data.setdefault("allowlist", [])
        existing_entry = next(
            (e for e in allowlist if e.get("email", "").strip().lower() == clean_email),
            None,
        )
        if existing_entry:
            prev_role = (existing_entry.get("role") or "").strip()
            if prev_role.lower() != clean_role.lower():
                role_changed = True
            existing_entry["name"] = clean_name
            existing_entry["role"] = clean_role
            existing_entry["status"] = "active"
            existing_entry["updated_at"] = now_str
            existing_entry["updated_by"] = reviewed_by
            if not existing_entry.get("is_password_set"):
                raw_setup_token, token_hash, expires_at = _issue_setup_token_fields()
                existing_entry["setup_token_hash"] = token_hash
                existing_entry["setup_token_expires_at"] = expires_at
        else:
            raw_setup_token, token_hash, expires_at = _issue_setup_token_fields()
            allowlist.append({
                "email": clean_email,
                "name": clean_name,
                "role": clean_role,
                "status": "active",
                "added_at": now_str,
                "added_by": reviewed_by,
                "password_hash": None,
                "salt": None,
                "is_password_set": False,
                "setup_token_hash": token_hash,
                "setup_token_expires_at": expires_at,
            })

        storage_path = _persist_local_access_data(data)
        result_request = dict(target_request)
        if raw_setup_token:
            result_request["setup_token"] = raw_setup_token

    _sync_s3_backup(storage_path)
    if role_changed:
        try:
            clear_active_session(clean_email)
        except Exception as err:
            logger.debug("Non-critical notice clearing session on approval role change for %s: %s", clean_email, err)

    logger.info(
        "Access Control: Approved access request %s for %s as %s",
        request_id,
        target_request["email"],
        clean_role,
        extra={
            "event": "ACCESS_REQUEST_APPROVED",
            "request_id": request_id,
            "email": target_request["email"],
            "role": clean_role,
            "reviewer": reviewed_by,
        },
    )
    return result_request


def reject_access_request(
    request_id: str,
    reviewed_by: str = "admin",
    notes: str | None = None,
) -> dict[str, Any]:
    """Rejects a pending access request."""
    load_access_data()
    with _ACCESS_LOCK:
        data = _load_or_init_in_lock()
        requests = data.get("access_requests", [])
        target_request = None

        for req in requests:
            if req.get("id") == request_id:
                target_request = req
                break

        if not target_request:
            raise KeyError(f"Access request '{request_id}' not found.")

        target_request["status"] = "rejected"
        target_request["reviewed_at"] = datetime.now(UTC).isoformat()
        target_request["reviewed_by"] = reviewed_by
        target_request["review_notes"] = notes or "Declined by administrator"
        storage_path = _persist_local_access_data(data)

    _sync_s3_backup(storage_path)

    logger.info(
        "Access Control: Rejected access request %s for %s",
        request_id,
        target_request["email"],
        extra={
            "event": "ACCESS_REQUEST_REJECTED",
            "request_id": request_id,
            "email": target_request["email"],
            "reviewer": reviewed_by,
        },
    )
    return target_request


def is_device_blocked(fingerprint: str | None) -> bool:
    """Checks whether a device hardware fingerprint is in the permanent blocklist."""
    clean_fp = fingerprint.strip() if fingerprint else ""
    if not clean_fp:
        return False

    load_access_data()
    with _ACCESS_LOCK:
        return clean_fp in _CACHED_BLOCKED_FINGERPRINTS


def is_ip_or_fingerprint_blocked(ip: str | None, fingerprint: str | None = None) -> bool:
    """
    Checks whether a request is blocked.
    Enforces strict access denial if either the hardware fingerprint OR the IP address is blocked.
    """
    clean_fp = fingerprint.strip() if fingerprint else ""
    clean_ip = ip.strip() if ip else ""
    if not clean_fp and not clean_ip:
        return False
    load_access_data()
    with _ACCESS_LOCK:
        if clean_fp and clean_fp in _CACHED_BLOCKED_FINGERPRINTS:
            return True
        if clean_ip and clean_ip in _CACHED_BLOCKED_IPS:
            return True
    return False


def block_device(
    fingerprint: str,
    reason: str = "Administrator manual device block",
    user_agent: str | None = None,
    actor: str = "admin",
    device_name: str | None = None,
) -> dict[str, Any]:
    """Permanently adds a hardware device fingerprint to the blocked list."""
    clean_fp = fingerprint.strip() if fingerprint else ""
    if not clean_fp:
        raise ValueError("Must provide a device fingerprint to block.")

    return block_entity(
        ip=None,
        fingerprint=clean_fp,
        reason=reason,
        user_agent=user_agent,
        actor=actor,
        device_name=device_name,
    )


def get_blocked_devices(status: str = "active") -> list[dict[str, Any]]:
    """Retrieves all blocked device records."""
    return get_blocked_entities(status=status)


def block_entity(
    ip: str | None,
    fingerprint: str | None = None,
    reason: str = "Automated bot activity detected",
    user_agent: str | None = None,
    actor: str = "system_auto_bot_guard",
    device_name: str | None = None,
) -> dict[str, Any]:
    """Permanently adds an IP address and/or hardware fingerprint to the blocked list."""
    clean_ip = ip.strip() if ip else ""
    clean_fp = fingerprint.strip() if fingerprint else ""
    if not clean_ip and not clean_fp:
        raise ValueError("Must provide at least an IP address or device fingerprint to block.")

    now_str = datetime.now(UTC).isoformat()
    ban_id = f"ban_{secrets.token_hex(6)}"

    load_access_data()
    with _ACCESS_LOCK:
        data = _load_or_init_in_lock()
        entities = data.setdefault("blocked_entities", [])
        target_entity = None

        # Check if already blocked to update last seen timestamp
        for entity in entities:
            if entity.get("status", "active") == "active":
                if clean_ip and entity.get("ip") == clean_ip:
                    entity["last_seen_at"] = now_str
                    entity["reason"] = reason
                    if clean_fp and not entity.get("fingerprint"):
                        entity["fingerprint"] = clean_fp
                    target_entity = entity
                    break
                if clean_fp and entity.get("fingerprint") == clean_fp:
                    entity["last_seen_at"] = now_str
                    entity["reason"] = reason
                    if clean_ip and not entity.get("ip"):
                        entity["ip"] = clean_ip
                    target_entity = entity
                    break

        is_new = target_entity is None
        if target_entity is None:
            target_entity = {
                "id": ban_id,
                "ip": clean_ip,
                "fingerprint": clean_fp,
                "device_name": (device_name or "").strip(),
                "reason": reason,
                "user_agent": user_agent or "",
                "status": "active",
                "blocked_at": now_str,
                "last_seen_at": now_str,
                "blocked_by": actor,
            }
            entities.append(target_entity)
            data["blocked_entities"] = entities

        storage_path = _persist_local_access_data(data)
        result_entity = dict(target_entity)

    _sync_s3_backup(storage_path)

    if is_new:
        logger.warning(
            "Security Guard: Permanently blocked entity %s (IP: %s, FP: %s) for: %s",
            ban_id,
            clean_ip,
            clean_fp,
            reason,
            extra={"event": "ENTITY_PERMANENTLY_BLOCKED", "ban_id": ban_id, "ip": clean_ip, "fingerprint": clean_fp},
        )
    return result_entity


def unblock_entity(ban_id: str, unblocked_by: str = "admin") -> dict[str, Any]:
    """Removes a permanent block from an active entity by ban ID or device fingerprint."""
    target_identifier = ban_id.strip()
    load_access_data()
    with _ACCESS_LOCK:
        data = _load_or_init_in_lock()
        entities = data.get("blocked_entities", [])
        target = None
        for entity in entities:
            if entity.get("status", "active") == "active" and (
                entity.get("id") == target_identifier or entity.get("fingerprint") == target_identifier
            ):
                entity["status"] = "unblocked"
                entity["unblocked_at"] = datetime.now(UTC).isoformat()
                entity["unblocked_by"] = unblocked_by
                target = entity

        if not target:
            raise KeyError(f"Ban record '{ban_id}' not found.")

        data["blocked_entities"] = entities
        storage_path = _persist_local_access_data(data)
        result_target = dict(target)

    _sync_s3_backup(storage_path)
    logger.info("Security Guard: Unblocked entity %s by %s", ban_id, unblocked_by)
    return result_target


def get_blocked_entities(status: str = "active") -> list[dict[str, Any]]:
    """Retrieves all blocked entity records."""
    data = load_access_data()
    with _ACCESS_LOCK:
        entities = list(data.get("blocked_entities", []))

    if status and status.lower() != "all":
        entities = [e for e in entities if e.get("status", "active").lower() == status.lower()]

    return sorted(entities, key=lambda e: e.get("blocked_at", ""), reverse=True)
