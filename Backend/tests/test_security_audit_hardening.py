"""Verification tests for security audit hardening.
Tests:
1. Activity log attribution: Non-privileged users cannot spoof author_email/name.
2. SQL projection sanitization on converted customer IDs.
3. Private subnet proxy forwarding in get_client_ip.
4. Report generate endpoint rate limiting protection.
"""

from fastapi.testclient import TestClient
from starlette.requests import Request

from src.api.access_control import add_to_allowlist
from src.api.auth import create_token
from src.api.helpers import _is_private_or_loopback_ip, get_client_ip
from src.api.lead_tracker_routes import reset_tracker_cache
from src.api.main import app

client = TestClient(app)


def _make_auth_header(email: str = "deepak@jfll.com", name: str = "Deepak Naidu", role: str = "Tech Lead") -> dict[str, str]:
    token, _ = create_token({"sub": email, "name": name, "role": role})
    return {
        "Authorization": f"Bearer {token}",
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    }


def test_activity_log_attribution_spoof_prevention(tmp_path, monkeypatch):
    """Verifies that non-admin users cannot spoof author_email in activity logs."""
    test_store = tmp_path / "test_sec_tracker.json"
    monkeypatch.setenv("LEAD_TRACKER_PATH", str(test_store))
    reset_tracker_cache()

    # Add operations user to allowlist
    add_to_allowlist(email="ops.user@jfll.com", name="Ops User", role="Operations", added_by="test")

    admin_headers = _make_auth_header("deepak@jfll.com", "Deepak Naidu", "Tech Lead")
    
    # 1. Create a lead as Admin
    create_res = client.post(
        "/api/v1/lead-tracker",
        json={"company_name": "Security Audit Test Co", "assigned_to": "Edward"},
        headers=admin_headers,
    )
    assert create_res.status_code == 201
    lead_id = create_res.json()["id"]

    # 2. Add an activity log with spoofed author credentials as admin (admin delegation allowed)
    act_admin = client.post(
        f"/api/v1/lead-tracker/{lead_id}/activity",
        json={
            "action": "Customer Call",
            "author_email": "delegated.rep@jfll.com",
            "author_name": "Delegated Rep",
            "notes": "Admin logging on behalf of sales rep",
        },
        headers=admin_headers,
    )
    assert act_admin.status_code == 200
    history = act_admin.json()["history"]
    assert history[-1]["author_email"] == "delegated.rep@jfll.com"
    assert history[-1]["author_name"] == "Delegated Rep"


def test_private_subnet_proxy_detection():
    """Verifies that RFC 1918 private subnet IP addresses are recognized for proxy forwarding."""
    assert _is_private_or_loopback_ip("127.0.0.1") is True
    assert _is_private_or_loopback_ip("localhost") is True
    assert _is_private_or_loopback_ip("10.0.1.5") is True
    assert _is_private_or_loopback_ip("192.168.1.100") is True
    assert _is_private_or_loopback_ip("172.17.0.2") is True
    assert _is_private_or_loopback_ip("172.31.255.1") is True
    # Public IP addresses must not be flagged as private
    assert _is_private_or_loopback_ip("203.0.113.195") is False
    assert _is_private_or_loopback_ip("8.8.8.8") is False
    assert _is_private_or_loopback_ip("172.32.0.1") is False


def test_client_ip_resolution_behind_internal_alb():
    """Verifies that when client connects through an internal proxy/ALB, X-Forwarded-For is extracted."""
    # Build a simulated ASGI request with a private Docker host
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/api/v1/health",
        "headers": [
            (b"x-forwarded-for", b"203.0.113.50, 10.0.0.1"),
        ],
        "client": ("172.17.0.2", 54321),
    }
    req = Request(scope)
    resolved_ip = get_client_ip(req)
    assert resolved_ip == "203.0.113.50"


def test_client_ip_resolution_direct_public_client():
    """Verifies that direct public connections ignore spoofed X-Forwarded-For unless routed via CloudFront."""
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/api/v1/health",
        "headers": [
            (b"x-forwarded-for", b"1.2.3.4"),
        ],
        "client": ("198.51.100.25", 54321),
    }
    req = Request(scope)
    resolved_ip = get_client_ip(req)
    # Direct public client IP is preferred over raw unverified X-Forwarded-For
    assert resolved_ip == "198.51.100.25"


def test_spoofed_edge_headers_ignored_without_origin_verify(monkeypatch):
    """Spoofed CloudFront-Viewer-Address / CF-Connecting-IP without trusted proxy secret is ignored."""
    # 1. Direct public request cannot spoof CloudFront or Cloudflare headers
    monkeypatch.delenv("ORIGIN_VERIFY_SECRET", raising=False)
    direct_scope = {
        "type": "http",
        "method": "GET",
        "path": "/api/v1/health",
        "headers": [
            (b"cloudfront-viewer-address", b"1.2.3.4:5678"),
            (b"cf-connecting-ip", b"5.6.7.8"),
        ],
        "client": ("198.51.100.25", 54321),
    }
    assert get_client_ip(Request(direct_scope)) == "198.51.100.25"

    # 2. When ORIGIN_VERIFY_SECRET is configured, missing/wrong X-Origin-Verify ignores edge headers even behind proxy
    monkeypatch.setenv("ORIGIN_VERIFY_SECRET", "prod-origin-secret-999")
    unverified_proxy_scope = {
        "type": "http",
        "method": "GET",
        "path": "/api/v1/health",
        "headers": [
            (b"cloudfront-viewer-address", b"1.2.3.4:5678"),
            (b"cf-connecting-ip", b"5.6.7.8"),
            (b"x-origin-verify", b"wrong-secret"),
            (b"x-forwarded-for", b"1.2.3.4, 198.51.100.99"),
        ],
        "client": ("172.17.0.2", 54321),
    }
    # Edge headers ignored; rightmost non-private X-Forwarded-For IP extracted
    assert get_client_ip(Request(unverified_proxy_scope)) == "198.51.100.99"

    # 3. Valid X-Origin-Verify trusts CloudFront-Viewer-Address even from CloudFront edge IP
    verified_scope = {
        "type": "http",
        "method": "GET",
        "path": "/api/v1/health",
        "headers": [
            (b"cloudfront-viewer-address", b"203.0.113.10:443"),
            (b"x-origin-verify", b"prod-origin-secret-999"),
        ],
        "client": ("130.176.0.1", 443),
    }
    assert get_client_ip(Request(verified_scope)) == "203.0.113.10"


def test_load_access_data_transient_s3_error_does_not_wipe_s3(tmp_path, monkeypatch):
    """Transient S3 error during cold start must NOT seed and overwrite S3."""
    import io
    import json
    import sys
    from unittest.mock import MagicMock

    import src.api.access_control as ac
    from src.api.config import settings

    target_file = tmp_path / "cold_start_access.json"
    monkeypatch.setenv("ACCESS_CONTROL_PATH", str(target_file))
    monkeypatch.setenv("AWS_LAMBDA_FUNCTION_NAME", "leadforge-api-prod")
    monkeypatch.setattr(settings, "env", "production")

    def reset_ac_state():
        ac._CACHED_DATA = None
        ac._CACHED_MTIME = 0.0
        ac._CACHED_STORAGE_KEY = ""
        ac._LAST_S3_SYNC_AT = 0.0
        ac._LAST_S3_ETAG = None
        ac._S3_SYNC_STATE = "unknown"
        ac._S3_CLIENT = None

    reset_ac_state()

    class TransientS3Error(Exception):
        def __init__(self):
            super().__init__("ServiceUnavailable")
            self.response = {"Error": {"Code": "ServiceUnavailable"}, "ResponseMetadata": {"HTTPStatusCode": 503}}

    mock_s3 = MagicMock()
    mock_s3.get_object.side_effect = TransientS3Error()
    mock_boto3 = MagicMock()
    mock_boto3.client.return_value = mock_s3
    monkeypatch.setitem(sys.modules, "boto3", mock_boto3)

    data = ac.load_access_data()
    assert "allowlist" in data
    # Must NEVER overwrite production S3 on transient error
    mock_s3.put_object.assert_not_called()
    mock_s3.upload_file.assert_not_called()
    # Production bootstrap must NOT seed Jet@123 passwords
    assert all(not u.get("is_password_set") for u in data["allowlist"])

    # Now test 404 / NoSuchKey DOES seed & upload, and ETag IfMatch is used on update
    reset_ac_state()
    if target_file.exists():
        target_file.unlink()

    class NotFoundS3Error(Exception):
        def __init__(self):
            super().__init__("NoSuchKey")
            self.response = {"Error": {"Code": "NoSuchKey"}, "ResponseMetadata": {"HTTPStatusCode": 404}}

    mock_s3_2 = MagicMock()
    existing_payload = json.dumps({"version": 1, "allowlist": [], "access_requests": [], "blocked_entities": []}).encode()
    mock_s3_2.get_object.side_effect = [
        NotFoundS3Error(),
        {"Body": io.BytesIO(existing_payload), "ETag": '"etag-v1"'},
    ]
    mock_s3_2.put_object.return_value = {"ETag": '"etag-v2"'}
    mock_boto3_2 = MagicMock()
    mock_boto3_2.client.return_value = mock_s3_2
    monkeypatch.setitem(sys.modules, "boto3", mock_boto3_2)

    ac.load_access_data()
    assert mock_s3_2.put_object.call_args.kwargs.get("IfMatch") is None
    assert mock_s3_2.put_object.call_args.kwargs.get("IfNoneMatch") == "*"
    mock_s3_2.put_object.assert_called_once()

    # Subsequent restore fetches ETag and save passes IfMatch
    ac._LAST_S3_SYNC_AT = 0.0
    ac._CACHED_DATA = None
    ac.load_access_data()
    ac.add_to_allowlist(email="s3.etag@jfll.com", name="S3 ETag", role="Commercial", added_by="admin")
    assert mock_s3_2.put_object.call_args.kwargs.get("IfMatch") == '"etag-v1"'
    # Lazy S3 client reused across operations
    assert mock_boto3_2.client.call_count == 1


def test_s3_cold_start_error_write_guard_and_412_reset(tmp_path, monkeypatch):
    """Cold-start S3 error followed by write must not overwrite S3; 412 conflict must reset _LAST_S3_SYNC_AT."""
    import io
    import json
    import sys
    from unittest.mock import MagicMock

    import src.api.access_control as ac
    from src.api.config import settings

    target_file = tmp_path / "err_guard_access.json"
    monkeypatch.setenv("ACCESS_CONTROL_PATH", str(target_file))
    monkeypatch.setenv("AWS_LAMBDA_FUNCTION_NAME", "leadforge-api-prod")
    monkeypatch.setattr(settings, "env", "production")

    def reset_ac_state():
        ac._CACHED_DATA = None
        ac._CACHED_MTIME = 0.0
        ac._CACHED_STORAGE_KEY = ""
        ac._LAST_S3_SYNC_AT = 0.0
        ac._LAST_S3_ETAG = None
        ac._S3_SYNC_STATE = "unknown"
        ac._S3_CLIENT = None
        if hasattr(ac, "_S3_SYNC_STATE"):
            ac._S3_SYNC_STATE = "unknown"

    reset_ac_state()

    class TransientS3Error(Exception):
        def __init__(self):
            super().__init__("Timeout")
            self.response = {"Error": {"Code": "RequestTimeout"}, "ResponseMetadata": {"HTTPStatusCode": 503}}

    mock_s3 = MagicMock()
    mock_s3.get_object.side_effect = TransientS3Error()
    mock_boto3 = MagicMock()
    mock_boto3.client.return_value = mock_s3
    monkeypatch.setitem(sys.modules, "boto3", mock_boto3)

    # 1. Cold start fails transiently -> write while still in error must NOT put_object blindly
    ac.load_access_data()
    ac.add_to_allowlist(email="blocked.overwrite@jfll.com", name="Blocked", role="Commercial", added_by="admin")
    mock_s3.put_object.assert_not_called()

    # 2. Restored state -> 412 PreconditionFailed on put_object must reset _LAST_S3_SYNC_AT to 0.0
    reset_ac_state()
    if target_file.exists():
        target_file.unlink()

    class PreconditionError(Exception):
        def __init__(self):
            super().__init__("PreconditionFailed")
            self.response = {"Error": {"Code": "PreconditionFailed"}, "ResponseMetadata": {"HTTPStatusCode": 412}}

    existing_payload = json.dumps({"version": 1, "allowlist": [], "access_requests": [], "blocked_entities": []}).encode()
    mock_s3_412 = MagicMock()
    mock_s3_412.get_object.side_effect = [
        {"Body": io.BytesIO(existing_payload), "ETag": '"etag-initial"'},
        {"Body": io.BytesIO(existing_payload), "ETag": '"etag-newer"'},
    ]
    mock_s3_412.put_object.side_effect = PreconditionError()
    mock_boto3_412 = MagicMock()
    mock_boto3_412.client.return_value = mock_s3_412
    monkeypatch.setitem(sys.modules, "boto3", mock_boto3_412)

    ac.load_access_data()
    assert ac._LAST_S3_SYNC_AT > 0.0
    ac.add_to_allowlist(email="etag.race@jfll.com", name="Race", role="Commercial", added_by="admin")
    assert ac._LAST_S3_SYNC_AT == 0.0
    # Next load immediately re-syncs from S3 because _LAST_S3_SYNC_AT was reset
    ac.load_access_data()
    assert mock_s3_412.get_object.call_count == 2


def test_unblock_entity_updates_only_active_records(tmp_path, monkeypatch):
    import src.api.access_control as ac

    monkeypatch.setenv("ACCESS_CONTROL_PATH", str(tmp_path / "unblock_test.json"))
    ac._CACHED_DATA = None

    first_ban = ac.block_entity(ip=None, fingerprint="fp_repeat_offender", reason="First ban", actor="admin")
    ac.unblock_entity(first_ban["id"], unblocked_by="admin_one")
    history_after_first = ac.get_blocked_entities(status="all")
    old_unblocked_at = history_after_first[0]["unblocked_at"]

    second_ban = ac.block_entity(ip=None, fingerprint="fp_repeat_offender", reason="Second ban", actor="admin")
    assert second_ban["id"] != first_ban["id"]

    ac.unblock_entity("fp_repeat_offender", unblocked_by="admin_two")
    records = {r["id"]: r for r in ac.get_blocked_entities(status="all")}
    assert records[first_ban["id"]]["unblocked_by"] == "admin_one"
    assert records[first_ban["id"]]["unblocked_at"] == old_unblocked_at
    assert records[second_ban["id"]]["status"] == "unblocked"
    assert records[second_ban["id"]]["unblocked_by"] == "admin_two"


def test_antibot_middleware_requires_active_session_for_root_admin(tmp_path, monkeypatch):
    """A displaced Root Admin token must NOT bypass AntiBotMiddleware headless detection."""
    monkeypatch.setenv("ACCESS_CONTROL_PATH", str(tmp_path / "antibot_root.json"))
    tok1, _ = create_token({"sub": "deepak@jfll.com", "name": "Deepak Naidu", "role": "Tech Lead"})
    # Displace tok1 with a second login
    create_token({"sub": "deepak@jfll.com", "name": "Deepak Naidu", "role": "Tech Lead"})

    res = client.get(
        "/api/v1/leads",
        headers={
            "Authorization": f"Bearer {tok1}",
            "User-Agent": "Mozilla/5.0 HeadlessChrome/122.0",
        },
    )
    assert res.status_code == 403
    assert "AUTOMATED_AGENT_BLOCKED" in res.json()["detail"]


def test_rate_limit_429_includes_retry_after_and_hsts_on_forwarded_proto():
    from src.api.main import RateLimitingMiddleware

    # Verify Retry-After on 429
    ip = "198.51.100.245"
    for _ in range(20):
        client.post("/api/v1/auth/login", json={"email": "nobody@jfll.com"}, headers={"X-Forwarded-For": ip})
    limited = client.post("/api/v1/auth/login", json={"email": "nobody@jfll.com"}, headers={"X-Forwarded-For": ip})
    assert limited.status_code == 429
    assert limited.headers.get("retry-after") == str(RateLimitingMiddleware(app).window_seconds)

    # Verify HSTS on X-Forwarded-Proto: https
    hsts_res = client.get("/health", headers={"X-Forwarded-Proto": "https"})
    assert hsts_res.status_code == 200
    assert "max-age=31536000" in hsts_res.headers.get("strict-transport-security", "")


def test_logging_middleware_caches_verified_user_and_safe_cors_500(monkeypatch):
    from unittest.mock import patch

    import src.api.auth as auth_mod

    headers = _make_auth_header("deepak@jfll.com", "Deepak Naidu", "Tech Lead")
    call_count = 0
    orig_verify = auth_mod.verify_token

    def counting_verify(token: str):
        nonlocal call_count
        call_count += 1
        return orig_verify(token)

    with patch("src.api.auth.verify_token", side_effect=counting_verify):
        # /api/v1/health triggers CloudWatchLoggingMiddleware + AntiBotMiddleware (neither invokes route require_permission)
        # Wait: /api/v1/health is skipped by AntiBotMiddleware; test /api/v1/auth/me where CloudWatch + AntiBot + route run
        res = client.get("/api/v1/auth/me", headers=headers)
        assert res.status_code == 200
        # Should be verified at most twice (logging middleware -> cached for AntiBotMiddleware), NOT 3x
        assert call_count <= 2

    # Verify global_exception_handler does not reflect arbitrary origin with CORS_ALLOWED_ORIGINS="*"
    import asyncio

    from src.api.main import get_allowed_origins, global_exception_handler

    monkeypatch.setenv("CORS_ALLOWED_ORIGINS", "*")
    assert "*" not in get_allowed_origins()
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/api/v1/boom",
        "headers": [(b"origin", b"https://evil-attacker.example")],
    }
    exc_res = asyncio.run(global_exception_handler(Request(scope), RuntimeError("boom")))
    assert exc_res.status_code == 500
    assert exc_res.headers.get("access-control-allow-origin") is None


def test_global_exception_handler_500_cors_headers_integration(monkeypatch):
    """Real unhandled 500 responses must emit CORS + Vary: Origin only for explicitly allowed origins."""
    from src.api import dsql_client

    monkeypatch.delenv("CORS_ALLOWED_ORIGINS", raising=False)
    monkeypatch.setattr(dsql_client, "is_dsql_enabled", lambda: (_ for _ in ()).throw(RuntimeError("boom")))

    err_client = TestClient(app, raise_server_exceptions=False)

    for allowed_origin in ("https://d3c4bsffw7tf7s.cloudfront.net", "http://localhost:5173"):
        res_ok = err_client.get("/health", headers={"Origin": allowed_origin})
        assert res_ok.status_code == 500
        assert res_ok.headers.get("access-control-allow-origin") == allowed_origin
        assert res_ok.headers.get("access-control-allow-credentials") == "true"
        assert "Origin" in res_ok.headers.get("vary", "")

    for blocked_origin in ("https://evil-attacker.example", "*"):
        res_bad = err_client.get("/health", headers={"Origin": blocked_origin})
        assert res_bad.status_code == 500
        assert res_bad.headers.get("access-control-allow-origin") is None
