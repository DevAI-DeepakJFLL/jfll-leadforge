import pytest
from fastapi.testclient import TestClient

from src.api.access_control import (
    DEFAULT_INITIAL_PASSWORD,
    add_to_allowlist,
    hash_password,
    is_user_password_set,
    set_user_password,
    verify_password,
    verify_user_credentials,
)
from src.api.main import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def isolated_access_control(tmp_path, monkeypatch):
    """Isolates access_control.json storage in a temporary directory for each test."""
    temp_file = tmp_path / "test_access_control.json"
    monkeypatch.setenv("ACCESS_CONTROL_PATH", str(temp_file))
    yield temp_file


def test_hash_password_and_verify_password():
    """Verifies that scrypt password hashing and constant-time verification behave correctly."""
    pwd = "SecurePassphrase#2026"
    hex_hash, hex_salt = hash_password(pwd)

    # Output structure checks
    assert isinstance(hex_hash, str)
    assert isinstance(hex_salt, str)
    assert len(hex_hash) == 128  # 64 bytes = 128 hex chars
    assert len(hex_salt) == 32  # 16 bytes = 32 hex chars

    # Positive verification
    assert verify_password(pwd, hex_hash, hex_salt) is True

    # Negative verification: incorrect password
    assert verify_password("WrongPassword#123", hex_hash, hex_salt) is False

    # Negative verification: empty or blank inputs
    assert verify_password("", hex_hash, hex_salt) is False
    assert verify_password(pwd, "", hex_salt) is False
    assert verify_password(pwd, hex_hash, "") is False

    # Negative verification: invalid hex salt or hash
    assert verify_password(pwd, hex_hash, "invalid_hex_salt!") is False


def test_hash_password_salting_uniqueness():
    """Verifies that two hashes of the same password produce distinct salts and hashes."""
    pwd = "SamePasswordEveryTime!123"
    h1, s1 = hash_password(pwd)
    h2, s2 = hash_password(pwd)

    assert s1 != s2
    assert h1 != h2
    assert verify_password(pwd, h1, s1) is True
    assert verify_password(pwd, h2, s2) is True


def test_hash_password_empty_raises_error():
    """Verifies that an empty password raises ValueError."""
    with pytest.raises(ValueError, match="Password cannot be empty"):
        hash_password("")


def test_set_and_verify_user_password():
    """Verifies setting a user password and credentials verification."""
    email = "snehal.birje@jfll.com"

    # Default password should be active initially for seeded user
    assert is_user_password_set(email) is True
    ok, err = verify_user_credentials(email, DEFAULT_INITIAL_PASSWORD)
    assert ok is True
    assert err is None

    # Update password
    new_pwd = "UpdatedPassword#2026"
    assert set_user_password(email, new_pwd) is True

    # Old password fails
    ok_old, err_old = verify_user_credentials(email, DEFAULT_INITIAL_PASSWORD)
    assert ok_old is False
    assert err_old == "INVALID_CREDENTIALS"

    # New password succeeds
    ok_new, err_new = verify_user_credentials(email, new_pwd)
    assert ok_new is True
    assert err_new is None


def test_set_user_password_min_length_validation():
    """Verifies that passwords shorter than 6 characters are rejected."""
    with pytest.raises(ValueError, match="at least 6 characters"):
        set_user_password("deepak@jfll.com", "short")


def test_set_user_password_unauthorized_user():
    """Verifies that setting a password for an unknown email fails."""
    assert set_user_password("unknown.person@external.com", "ValidPassphrase#123") is False


def test_login_with_correct_password():
    """Verifies that logging in with the correct password returns 200 and a valid token."""
    res = client.post(
        "/api/v1/auth/login",
        json={"email": "deepak@jfll.com", "password": DEFAULT_INITIAL_PASSWORD},
        headers={"User-Agent": "Mozilla/5.0"},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["email"] == "deepak@jfll.com"
    assert data["role"] == "Tech Lead"
    assert data["requires_password_setup"] is False
    assert "token" in data
    token = data["token"]

    # Verify session on /me
    me_res = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me_res.status_code == 200
    assert me_res.json()["requires_password_setup"] is False


def test_login_with_wrong_password():
    """Verifies that logging in with an invalid password returns 401."""
    res = client.post(
        "/api/v1/auth/login",
        json={"email": "deepak@jfll.com", "password": "CompletelyWrongPassword!"},
        headers={"User-Agent": "Mozilla/5.0"},
    )
    assert res.status_code == 401
    assert res.json()["detail"] == "Invalid email or password."


def test_login_with_missing_password_when_set():
    """Verifies that omitting password for an account with a password configured returns 401."""
    res = client.post(
        "/api/v1/auth/login",
        json={"email": "deepak@jfll.com"},
        headers={"User-Agent": "Mozilla/5.0"},
    )
    assert res.status_code == 401
    assert res.json()["detail"] == "Invalid email or password."


def test_preauthorized_user_without_password_smooth_onboarding():
    """
    Verifies backward-compatible onboarding: a pre-authorized user who has not yet
    set a password receives 200 with requires_password_setup=True.
    """
    new_user_email = "new.commercial@jfll.com"
    add_to_allowlist(email=new_user_email, name="New Commercial Agent", role="Commercial", added_by="admin")

    assert is_user_password_set(new_user_email) is False

    # Login without password
    res = client.post(
        "/api/v1/auth/login",
        json={"email": new_user_email},
        headers={"User-Agent": "Mozilla/5.0"},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["email"] == new_user_email
    assert data["requires_password_setup"] is True
    assert "token" in data
    token = data["token"]

    # Check /me reflects requires_password_setup=True
    me_res = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me_res.status_code == 200
    assert me_res.json()["requires_password_setup"] is True


def test_set_password_endpoint_flow():
    """
    Tests the complete POST /api/v1/auth/set-password endpoint flow:
    1. Pre-authorized user sets password.
    2. Receives a new signed session token.
    3. Can subsequently log in with the new password.
    4. Login without password now fails.
    """
    user_email = "onboarding.agent@jfll.com"
    add_to_allowlist(email=user_email, name="Onboarding Agent", role="Commercial", added_by="admin")

    new_password = "MyNewSecurePassword#2026"
    set_res = client.post(
        "/api/v1/auth/set-password",
        json={"email": user_email, "new_password": new_password},
        headers={"User-Agent": "Mozilla/5.0"},
    )
    assert set_res.status_code == 200
    set_data = set_res.json()
    assert set_data["email"] == user_email
    assert set_data["requires_password_setup"] is False
    assert "token" in set_data

    # Subsequent login without password now fails
    res_no_pwd = client.post(
        "/api/v1/auth/login",
        json={"email": user_email},
        headers={"User-Agent": "Mozilla/5.0"},
    )
    assert res_no_pwd.status_code == 401
    assert res_no_pwd.json()["detail"] == "Invalid email or password."

    # Subsequent login with new password succeeds
    res_login = client.post(
        "/api/v1/auth/login",
        json={"email": user_email, "password": new_password},
        headers={"User-Agent": "Mozilla/5.0"},
    )
    assert res_login.status_code == 200
    assert res_login.json()["requires_password_setup"] is False


def test_set_password_validation_and_restrictions():
    """Verifies input validation on POST /api/v1/auth/set-password."""
    # 1. Password too short (< 8 chars)
    res_short = client.post(
        "/api/v1/auth/set-password",
        json={"email": "deepak@jfll.com", "new_password": "short"},
        headers={"User-Agent": "Mozilla/5.0"},
    )
    assert res_short.status_code in (400, 422)

    # 2. Unauthorized email
    res_unauth = client.post(
        "/api/v1/auth/set-password",
        json={"email": "attacker@evil.com", "new_password": "ValidLengthPassword123!"},
        headers={"User-Agent": "Mozilla/5.0"},
    )
    assert res_unauth.status_code == 401
    assert "Access restricted" in res_unauth.json()["detail"]


def test_set_password_requires_auth_or_current_password_if_already_set():
    """
    SEC-01: Verifies that an unauthenticated attacker cannot overwrite an existing password.
    Requires either the valid current_password or an active authenticated session.
    """
    email = "deepak@jfll.com"

    # 1. Unauthenticated attempt without current_password must be rejected
    res_takeover = client.post(
        "/api/v1/auth/set-password",
        json={"email": email, "new_password": "HackerPassword123!"},
        headers={"User-Agent": "Mozilla/5.0"},
    )
    assert res_takeover.status_code == 401
    assert "Valid current password or active session required" in res_takeover.json()["detail"]

    # 2. Attempt with wrong current_password must be rejected
    res_wrong_curr = client.post(
        "/api/v1/auth/set-password",
        json={"email": email, "new_password": "HackerPassword123!", "current_password": "WrongPassword#999"},
        headers={"User-Agent": "Mozilla/5.0"},
    )
    assert res_wrong_curr.status_code == 401

    # 3. Valid update with correct current_password succeeds
    res_valid_curr = client.post(
        "/api/v1/auth/set-password",
        json={"email": email, "new_password": "NewSecretPassword#2026", "current_password": DEFAULT_INITIAL_PASSWORD},
        headers={"User-Agent": "Mozilla/5.0"},
    )
    assert res_valid_curr.status_code == 200
    assert "token" in res_valid_curr.json()

    # 4. Valid update with active authenticated session token succeeds
    active_token = res_valid_curr.json()["token"]
    res_valid_token = client.post(
        "/api/v1/auth/set-password",
        json={"email": email, "new_password": "AnotherSecretPassword#2026"},
        headers={"User-Agent": "Mozilla/5.0", "Authorization": f"Bearer {active_token}"},
    )
    assert res_valid_token.status_code == 200


def test_thread_safe_session_store_concurrency():
    """Verify thread-safe session store accessors handle high-concurrency access without race conditions."""
    import concurrent.futures

    from src.api.session_store import (
        clear_active_session,
        clear_all_sessions,
        get_active_session,
        set_active_session,
    )

    clear_all_sessions()

    def worker(worker_id: int):
        email = f"user_{worker_id % 10}@jfll.com"
        for i in range(50):
            session_id = f"sess_{worker_id}_{i}"
            set_active_session(email, session_id)
            current = get_active_session(email)
            assert current is not None
            if i % 10 == 0:
                clear_active_session(email)

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as executor:
        futures = [executor.submit(worker, i) for i in range(20)]
        for future in concurrent.futures.as_completed(futures):
            future.result()  # Will raise if an assertion or exception occurred


def test_session_store_redis_adapter(monkeypatch):
    """Verify session store delegates to Redis when REDIS_URL is provided for horizontal scaling."""
    import src.api.session_store as store

    mock_redis_storage = {}

    class MockRedis:
        def get(self, key):
            return mock_redis_storage.get(key)

        def set(self, key, value, ex=None):
            mock_redis_storage[key] = value

        def delete(self, key):
            return mock_redis_storage.pop(key, None)

    monkeypatch.setattr(store, "_REDIS_CLIENT", MockRedis())

    email = "redis_user@jfll.com"
    sess_id = "sess_redis_123"

    store.set_active_session(email, sess_id)
    assert mock_redis_storage.get("session:redis_user@jfll.com") == sess_id
    assert store.get_active_session(email) == sess_id

    store.clear_active_session(email)
    assert "session:redis_user@jfll.com" not in mock_redis_storage
    assert store.get_active_session(email) is None


def test_same_device_multi_tab_session_preserved():
    """Verify that multiple tabs on the same device do not displace each other."""
    from src.api.auth import check_session_active
    from src.api.session_store import clear_all_sessions, set_active_session

    clear_all_sessions()
    email = "deepak@jfll.com"
    device_fp = "fp_macbook_pro_16"

    # Tab 1 logs in
    tab1_session = "sess_tab1"
    set_active_session(email, tab1_session, device_fingerprint=device_fp)

    payload_tab1 = {"sub": email, "session_id": tab1_session, "device_fingerprint": device_fp}
    assert check_session_active(payload_tab1, device_fingerprint=device_fp) is True

    # Tab 2 logs in or acquires a session on the SAME device
    tab2_session = "sess_tab2"
    set_active_session(email, tab2_session, device_fingerprint=device_fp)

    payload_tab2 = {"sub": email, "session_id": tab2_session, "device_fingerprint": device_fp}
    assert check_session_active(payload_tab2, device_fingerprint=device_fp) is True

    # Crucial: Tab 1 must STILL be valid because it is on the SAME device!
    assert check_session_active(payload_tab1, device_fingerprint=device_fp) is True


def test_create_token_preserves_device_fingerprint_in_session_store():
    """Verify bug fix: create_token passes device_fingerprint to set_active_session so device_fp is not wiped to None."""
    from src.api.auth import check_session_active, create_token
    from src.api.session_store import clear_all_sessions

    clear_all_sessions()
    email = "deepak@jfll.com"
    device_fp = "fp_macbook_pro_16"
    sess_id = "sess_real_login_tab"

    _token, _ = create_token(
        {
            "sub": email,
            "session_id": sess_id,
            "device_fingerprint": device_fp,
        }
    )
    payload = {"sub": email, "session_id": sess_id, "device_fingerprint": device_fp}
    assert check_session_active(payload, device_fingerprint=device_fp) is True


def test_different_device_displaces_previous_device_sessions():
    """Verify that a login from a genuinely different device displaces prior device sessions."""
    from src.api.auth import check_session_active
    from src.api.session_store import clear_all_sessions, set_active_session

    clear_all_sessions()
    email = "deepak@jfll.com"
    device_office = "fp_mac_office"
    device_home = "fp_windows_home"

    # Office device logs in
    office_session = "sess_office"
    set_active_session(email, office_session, device_fingerprint=device_office)
    payload_office = {"sub": email, "session_id": office_session, "device_fingerprint": device_office}
    assert check_session_active(payload_office, device_fingerprint=device_office) is True

    # Home device logs in with a different fingerprint
    home_session = "sess_home"
    set_active_session(email, home_session, device_fingerprint=device_home)
    payload_home = {"sub": email, "session_id": home_session, "device_fingerprint": device_home}
    assert check_session_active(payload_home, device_fingerprint=device_home) is True

    # Office device session must now be displaced!
    assert check_session_active(payload_office, device_fingerprint=device_office) is False


def test_legacy_and_unstored_default_passwords_rejected():
    """Verifies that legacy JetFreight@2026! auto-upgrade and unstored Jet@123 acceptance are disabled."""
    from src.api.access_control import (
        load_access_data,
        save_access_data,
    )

    data = load_access_data()
    leg_h, leg_s = hash_password("JetFreight@2026!")
    user_email = "tyra.theknath@jfll.com"

    for u in data.get("allowlist", []):
        if u.get("email", "").lower() == user_email:
            u["password_hash"] = leg_h
            u["salt"] = leg_s
            u["is_password_set"] = True
            break
    save_access_data(data)

    # Login with Jet@123 must NOT auto-upgrade from legacy JetFreight@2026!
    res = client.post(
        "/api/v1/auth/login",
        json={"email": user_email, "password": DEFAULT_INITIAL_PASSWORD},
        headers={"User-Agent": "Mozilla/5.0"},
    )
    assert res.status_code == 401

    # Unstored root-admin alias must NOT accept runtime DEFAULT_INITIAL_PASSWORD
    ok, reason = verify_user_credentials("tyra@jfll.com", DEFAULT_INITIAL_PASSWORD)
    assert ok is False
    assert reason == "USER_NOT_FOUND"


def test_sec_01_onboarding_token_cannot_access_data_endpoints():
    """SEC-01: Verifies that an uninitialized account's onboarding token cannot access data endpoints."""
    user_email = "new.restricted.rep@jfll.com"
    add_to_allowlist(email=user_email, name="Restricted Rep", role="Commercial", added_by="admin")

    # 1. Login returns token with requires_password_setup=True
    login_res = client.post(
        "/api/v1/auth/login",
        json={"email": user_email},
        headers={"User-Agent": "Mozilla/5.0"},
    )
    assert login_res.status_code == 200
    data = login_res.json()
    assert data["requires_password_setup"] is True
    onboarding_token = data["token"]

    # 2. Attempting to query protected leads with this token is blocked with 403
    leads_res = client.get(
        "/api/v1/leads",
        headers={"Authorization": f"Bearer {onboarding_token}"},
    )
    assert leads_res.status_code == 403
    assert "PASSWORD_SETUP_REQUIRED" in leads_res.json()["detail"]


def test_sec_01_unauthenticated_set_password_rejected_in_production(monkeypatch):
    """SEC-01: Verifies that an unauthenticated attacker cannot set an initial password in production."""
    user_email = "victim.onboarding@jfll.com"
    add_to_allowlist(email=user_email, name="Victim Onboarding", role="Commercial", added_by="admin")

    from src.api.config import settings
    monkeypatch.setattr(settings, "allow_dev_auth_bypass", False)

    # Calling /set-password without token or current_password must be rejected
    unauth_res = client.post(
        "/api/v1/auth/set-password",
        json={"email": user_email, "new_password": "HackerPassword#2026"},
        headers={"User-Agent": "Mozilla/5.0"},
    )
    assert unauth_res.status_code == 401
    assert "Authentication required to initialize account password" in unauth_res.json()["detail"]


def test_sec_03_ip_ban_cannot_be_bypassed_with_arbitrary_device_fingerprint():
    """SEC-03: Verifies that a banned IP cannot bypass the block by supplying an arbitrary device fingerprint."""
    from src.api.access_control import block_entity

    banned_ip = "198.51.100.222"
    block_entity(ip=banned_ip, reason="Malicious activity", actor="test")

    # Request from banned IP with arbitrary clean fingerprint must still be blocked
    bypass_attempt = client.get(
        "/api/v1/leads",
        headers={
            "User-Agent": "Mozilla/5.0",
            "X-Forwarded-For": banned_ip,
            "X-Device-Fingerprint": "fp_random_unbanned_bypass_12345",
        },
    )
    assert bypass_attempt.status_code == 403
    assert "DEVICE_BLOCKED" in bypass_attempt.json()["detail"]


def test_onboarding_jwt_cannot_set_password_in_production_without_setup_token(monkeypatch):
    """Production passwordless /login must not authorize /set-password; valid one-time setup_token is required."""
    from src.api.access_control import load_access_data
    from src.api.auth import create_token
    from src.api.config import settings

    user_email = "prod.invite@jfll.com"
    enrolled = add_to_allowlist(email=user_email, name="Prod Invite", role="Commercial", added_by="admin")
    setup_token = enrolled.get("setup_token")
    assert setup_token and len(setup_token) >= 24

    # Plaintext setup_token must never be persisted on disk
    persisted = next(e for e in load_access_data()["allowlist"] if e["email"] == user_email)
    assert "setup_token" not in persisted
    assert persisted.get("setup_token_hash")

    monkeypatch.setattr(settings, "env", "production")
    monkeypatch.setattr(settings, "allow_dev_auth_bypass", False)

    # 1. Passwordless /login must NOT mint an unconstrained token in production
    login_res = client.post(
        "/api/v1/auth/login",
        json={"email": user_email},
        headers={"User-Agent": "Mozilla/5.0"},
    )
    assert login_res.status_code == 401

    # 2. Even if an onboarding JWT exists, /set-password must reject it without a valid setup_token
    onboarding_token, _ = create_token(
        {
            "sub": user_email,
            "name": "Prod Invite",
            "role": "Commercial",
            "requires_password_setup": True,
        }
    )
    bad_set_res = client.post(
        "/api/v1/auth/set-password",
        json={"email": user_email, "new_password": "StrongPassword#2026"},
        headers={"User-Agent": "Mozilla/5.0", "Authorization": f"Bearer {onboarding_token}"},
    )
    assert bad_set_res.status_code == 401

    # 3. Wrong setup_token is rejected
    wrong_tok_res = client.post(
        "/api/v1/auth/set-password",
        json={"email": user_email, "new_password": "StrongPassword#2026", "setup_token": "invalid-token"},
        headers={"User-Agent": "Mozilla/5.0"},
    )
    assert wrong_tok_res.status_code == 401

    # 4. Valid one-time setup_token succeeds and issues full session
    ok_res = client.post(
        "/api/v1/auth/set-password",
        json={"email": user_email, "new_password": "StrongPassword#2026", "setup_token": setup_token},
        headers={"User-Agent": "Mozilla/5.0"},
    )
    assert ok_res.status_code == 200
    assert ok_res.json()["requires_password_setup"] is False

    # 5. Reusing the same setup_token must fail
    reuse_res = client.post(
        "/api/v1/auth/set-password",
        json={"email": user_email, "new_password": "AnotherPassword#2026", "setup_token": setup_token},
        headers={"User-Agent": "Mozilla/5.0"},
    )
    assert reuse_res.status_code == 401


def test_verify_token_rejects_non_hs256_and_boolean_claims():
    import hashlib
    import hmac
    import json
    from datetime import UTC, datetime

    from src.api.auth import _base64url_encode, verify_token
    from src.api.config import settings

    def make_custom_jwt(header_dict, payload_dict):
        h_b64 = _base64url_encode(json.dumps(header_dict).encode())
        p_b64 = _base64url_encode(json.dumps(payload_dict).encode())
        sig = hmac.new(
            settings.auth_secret_key.encode("utf-8"),
            f"{h_b64}.{p_b64}".encode(),
            hashlib.sha256,
        ).digest()
        return f"{h_b64}.{p_b64}.{_base64url_encode(sig)}"

    now_ts = int(datetime.now(UTC).timestamp())
    assert verify_token(make_custom_jwt({"alg": "none", "typ": "JWT"}, {"sub": "deepak@jfll.com", "exp": now_ts + 3600})) is None
    assert verify_token(make_custom_jwt({"alg": "RS256", "typ": "JWT"}, {"sub": "deepak@jfll.com", "exp": now_ts + 3600})) is None
    assert verify_token(make_custom_jwt({"alg": "HS256", "typ": "JWT"}, {"sub": "deepak@jfll.com", "exp": True})) is None


def test_check_session_active_requires_session_id_and_email_in_local():
    from src.api.auth import check_session_active
    from src.api.config import settings

    assert settings.env != "production"
    assert check_session_active({"sub": "deepak@jfll.com"}) is False
    assert check_session_active({"sub": "deepak@jfll.com", "session_id": ""}) is False
    assert check_session_active({"session_id": "sess_abc"}) is False


def test_report_bot_rejects_omitted_fingerprint_without_artifacts_or_auth(monkeypatch):
    from src.api.access_control import get_blocked_entities
    from src.api.auth import create_token

    res_no_fp = client.post(
        "/api/v1/auth/report-bot",
        json={"reason": "Malicious spoof attempt", "artifacts": []},
        headers={"User-Agent": "Mozilla/5.0", "X-Forwarded-For": "198.51.100.230"},
    )
    assert res_no_fp.status_code in (400, 403)

    res_header_only_no_artifacts = client.post(
        "/api/v1/auth/report-bot",
        json={"reason": "Missing artifacts", "artifacts": []},
        headers={
            "User-Agent": "Mozilla/5.0",
            "X-Forwarded-For": "198.51.100.231",
            "X-Device-Fingerprint": "fp_only_in_header",
        },
    )
    assert res_header_only_no_artifacts.status_code in (400, 403)

    # Valid X-Origin-Verify (injected by CloudFront for all public traffic) MUST NOT bypass fingerprint/artifacts check
    monkeypatch.setenv("ORIGIN_VERIFY_SECRET", "cf-edge-secret-2026")
    res_origin_no_fp = client.post(
        "/api/v1/auth/report-bot",
        json={"reason": "Spoofed behind CloudFront", "artifacts": []},
        headers={
            "User-Agent": "Mozilla/5.0",
            "X-Origin-Verify": "cf-edge-secret-2026",
            "CloudFront-Viewer-Address": "198.51.100.232:443",
        },
    )
    assert res_origin_no_fp.status_code == 400

    res_origin_no_artifacts = client.post(
        "/api/v1/auth/report-bot",
        json={"fingerprint": "fp_valid_client_99", "reason": "No artifacts", "artifacts": []},
        headers={
            "User-Agent": "Mozilla/5.0",
            "X-Origin-Verify": "cf-edge-secret-2026",
            "CloudFront-Viewer-Address": "198.51.100.233:443",
        },
    )
    assert res_origin_no_artifacts.status_code == 403

    res_origin_fallback_fp = client.post(
        "/api/v1/auth/report-bot",
        json={"fingerprint": "fp_fallback", "reason": "Fallback fp", "artifacts": ["navigator.webdriver=true"]},
        headers={
            "User-Agent": "Mozilla/5.0",
            "X-Origin-Verify": "cf-edge-secret-2026",
            "CloudFront-Viewer-Address": "198.51.100.234:443",
        },
    )
    assert res_origin_fallback_fp.status_code == 400

    # Even authenticated report must normalize unknown/fp_fallback to None before block_entity
    auth_token, _ = create_token({"sub": "deepak@jfll.com", "name": "Deepak Naidu", "role": "Tech Lead"})
    res_auth_fallback = client.post(
        "/api/v1/auth/report-bot",
        json={"fingerprint": "fp_fallback", "reason": "Auth report with fallback fp", "artifacts": []},
        headers={
            "User-Agent": "Mozilla/5.0",
            "Authorization": f"Bearer {auth_token}",
            "X-Forwarded-For": "198.51.100.235",
        },
    )
    assert res_auth_fallback.status_code == 200
    assert not any(e.get("fingerprint") in ("fp_fallback", "unknown") for e in get_blocked_entities(status="all"))


def test_unknown_session_id_not_auto_registered_when_active_session_missing(monkeypatch):
    """Cold worker with no active session must reject unknown session_ids without auto-registering them."""
    from src.api.config import settings
    from src.api.session_store import (
        clear_active_session,
        clear_all_sessions,
        get_active_session,
        is_session_valid_on_device,
        set_active_session,
    )

    clear_all_sessions()
    email = "deepak@jfll.com"

    # 1. Unknown session_id on cold worker (even in local mode) must return False and NOT auto-register
    assert is_session_valid_on_device(email, "sess_unknown_cold_worker", device_fingerprint="fp_cold") is False
    assert get_active_session(email) is None

    # 2. Strict/production mode also rejects unknown session_id without auto-registering
    monkeypatch.setattr(settings, "env", "production")
    monkeypatch.setattr(settings, "allow_dev_auth_bypass", False)
    assert is_session_valid_on_device(email, "sess_unknown_prod", device_fingerprint="fp_prod") is False
    assert get_active_session(email) is None

    # 3. Cleared/displaced session remains rejected
    set_active_session(email, "sess_live", device_fingerprint="fp_live")
    clear_active_session(email)
    assert is_session_valid_on_device(email, "sess_live", device_fingerprint="fp_live") is False


def test_active_session_checks_device_fingerprint_consistency_even_for_latest_session():
    """Even if session_id == active_sess, mismatched or missing fingerprint fails when login bound one."""
    from src.api.session_store import (
        clear_all_sessions,
        is_session_valid_on_device,
        set_active_session,
    )

    clear_all_sessions()
    email = "deepak@jfll.com"
    set_active_session(email, "sess_latest", device_fingerprint="fp_macbook_owner")

    assert is_session_valid_on_device(email, "sess_latest", device_fingerprint="fp_macbook_owner") is True
    assert is_session_valid_on_device(email, "sess_latest", device_fingerprint="fp_stolen_device") is False
    assert is_session_valid_on_device(email, "sess_latest", device_fingerprint=None) is False


def test_redis_session_store_atomic_multi_tab_displacement_and_clear(monkeypatch):
    """Redis store uses atomic per-device sets, preserves multi-tab across workers, and clears cleanly."""
    import fnmatch

    import src.api.session_store as store

    redis_kv: dict[str, str] = {}
    redis_sets: dict[str, set[str]] = {}
    recorded_ops: list[str] = []

    class MockPipeline:
        def __init__(self, parent):
            self.parent = parent
            self.ops = []

        def delete(self, key):
            self.ops.append(("delete", (key,)))
            return self

        def set(self, key, value, ex=None):
            self.ops.append(("set", (key, value, ex)))
            return self

        def sadd(self, key, *values):
            self.ops.append(("sadd", (key, *values)))
            return self

        def expire(self, key, ttl):
            self.ops.append(("expire", (key, ttl)))
            return self

        def execute(self):
            results = []
            for name, args in self.ops:
                results.append(getattr(self.parent, name)(*args))
            self.ops.clear()
            return results

    class AtomicMockRedis:
        def get(self, key):
            return redis_kv.get(key)

        def set(self, key, value, ex=None):
            recorded_ops.append("set")
            redis_kv[key] = value
            return True

        def delete(self, *keys):
            recorded_ops.append("delete")
            removed = 0
            for k in keys:
                if k in redis_kv:
                    redis_kv.pop(k, None)
                    removed += 1
                if k in redis_sets:
                    redis_sets.pop(k, None)
                    removed += 1
            return removed

        def sadd(self, key, *values):
            recorded_ops.append("sadd")
            s = redis_sets.setdefault(key, set())
            before = len(s)
            s.update(values)
            return len(s) - before

        def sismember(self, key, value):
            return value in redis_sets.get(key, set())

        def expire(self, key, ttl):
            recorded_ops.append("expire")
            return key in redis_kv or key in redis_sets

        def scan_iter(self, match="*"):
            all_keys = list(redis_kv.keys()) + list(redis_sets.keys())
            for k in all_keys:
                if fnmatch.fnmatch(k, match):
                    yield k

        def pipeline(self):
            return MockPipeline(self)

    monkeypatch.setattr(store, "_REDIS_CLIENT", AtomicMockRedis())
    email = "redis_multitab@jfll.com"
    fp_mac = "fp_mac_1"
    fp_win = "fp_win_2"

    # Cold worker with empty Redis rejects unknown session without auto-registering
    assert store.is_session_valid_on_device(email, "sess_unknown", device_fingerprint=fp_mac) is False
    assert redis_kv == {}

    # Tab 1 & Tab 2 on same device
    store.set_active_session(email, "sess_tab1", device_fingerprint=fp_mac)
    store.set_active_session(email, "sess_tab2", device_fingerprint=fp_mac)
    assert "sadd" in recorded_ops
    assert "expire" in recorded_ops
    assert f"session_dev:{email}:{fp_mac}" in redis_sets
    assert redis_sets[f"session_dev:{email}:{fp_mac}"] == {"sess_tab1", "sess_tab2"}

    # Simulate cold Worker 2 (empty in-memory dicts) validating both tabs via Redis
    store.ACTIVE_USER_SESSIONS.clear()
    store.ACTIVE_USER_DEVICES.clear()
    assert store.is_session_valid_on_device(email, "sess_tab1", device_fingerprint=fp_mac) is True
    assert store.is_session_valid_on_device(email, "sess_tab2", device_fingerprint=fp_mac) is True
    assert store.is_session_valid_on_device(email, "sess_tab2", device_fingerprint=fp_win) is False
    assert store.is_session_valid_on_device(email, "sess_tab2", device_fingerprint=None) is False

    # Different device logs in -> old device tabs displaced immediately
    store.set_active_session(email, "sess_win1", device_fingerprint=fp_win)
    assert store.is_session_valid_on_device(email, "sess_tab1", device_fingerprint=fp_mac) is False
    assert store.is_session_valid_on_device(email, "sess_tab2", device_fingerprint=fp_mac) is False
    assert store.is_session_valid_on_device(email, "sess_win1", device_fingerprint=fp_win) is True

    # Re-logging in on Mac must NOT resurrect pre-displacement sess_tab1
    store.set_active_session(email, "sess_mac_relogin", device_fingerprint=fp_mac)
    assert store.is_session_valid_on_device(email, "sess_tab1", device_fingerprint=fp_mac) is False
    assert store.is_session_valid_on_device(email, "sess_mac_relogin", device_fingerprint=fp_mac) is True

    # clear_all_sessions clears Redis keys as well as in-memory state
    store.clear_all_sessions()
    assert redis_kv == {}
    assert redis_sets == {}


def test_dsql_user_sessions_cross_worker_persistence_and_displacement(tmp_path, monkeypatch):
    """When DSQL is enabled (no Redis), user_sessions table persists sessions across cold workers."""
    import src.api.session_store as store
    from src.api.config import settings
    from src.api.dsql_client import reset_connection_manager

    monkeypatch.setattr(store, "_REDIS_CLIENT", None)
    monkeypatch.setenv("DSQL_ENDPOINT", "test-sessions.dsql.ap-southeast-2.on.aws")
    monkeypatch.setattr(settings, "dsql_endpoint", "test-sessions.dsql.ap-southeast-2.on.aws")
    monkeypatch.setenv("LEAD_TRACKER_DB_PATH", str(tmp_path / "dsql_sessions.db"))
    reset_connection_manager()

    email = "dsql_worker@jfll.com"
    fp_a = "fp_laptop_a"
    fp_b = "fp_phone_b"

    store.clear_all_sessions()

    # Unknown session on cold worker fails
    assert store.is_session_valid_on_device(email, "sess_forged", device_fingerprint=fp_a) is False

    # Worker 1 logs in two tabs on device A
    store.set_active_session(email, "sess_dsql_1", device_fingerprint=fp_a)
    store.set_active_session(email, "sess_dsql_2", device_fingerprint=fp_a)

    # Simulate cold Worker 2 (in-memory state completely wiped)
    store.ACTIVE_USER_SESSIONS.clear()
    store.ACTIVE_USER_DEVICES.clear()
    store._CLEARED_SESSIONS.clear()

    assert store.get_active_session(email) == "sess_dsql_2"
    assert store.is_session_valid_on_device(email, "sess_dsql_1", device_fingerprint=fp_a) is True
    assert store.is_session_valid_on_device(email, "sess_dsql_2", device_fingerprint=fp_a) is True
    assert store.is_session_valid_on_device(email, "sess_dsql_2", device_fingerprint=fp_b) is False
    assert store.is_session_valid_on_device(email, "sess_dsql_2", device_fingerprint=None) is False

    # Device B displaces Device A across workers
    store.set_active_session(email, "sess_dsql_b", device_fingerprint=fp_b)
    store.ACTIVE_USER_SESSIONS.clear()
    store.ACTIVE_USER_DEVICES.clear()
    assert store.is_session_valid_on_device(email, "sess_dsql_1", device_fingerprint=fp_a) is False
    assert store.is_session_valid_on_device(email, "sess_dsql_b", device_fingerprint=fp_b) is True

    # Clear active session invalidates across workers
    store.clear_active_session(email)
    store.ACTIVE_USER_SESSIONS.clear()
    store.ACTIVE_USER_DEVICES.clear()
    assert store.is_session_valid_on_device(email, "sess_dsql_b", device_fingerprint=fp_b) is False
    reset_connection_manager()


def test_dsql_user_sessions_supports_long_fingerprints_and_caps_session_ids(tmp_path, monkeypatch):
    """_USER_SESSIONS_DDL uses TEXT for device_fingerprint (>300 chars) and caps DSQL session_ids at 50."""
    import json

    import src.api.session_store as store
    from src.api.config import settings
    from src.api.dsql_client import execute_dsql_query, reset_connection_manager

    assert "device_fingerprint TEXT" in store._USER_SESSIONS_DDL

    monkeypatch.setattr(store, "_REDIS_CLIENT", None)
    monkeypatch.setenv("DSQL_ENDPOINT", "test-sessions-long.dsql.ap-southeast-2.on.aws")
    monkeypatch.setattr(settings, "dsql_endpoint", "test-sessions-long.dsql.ap-southeast-2.on.aws")
    monkeypatch.setenv("LEAD_TRACKER_DB_PATH", str(tmp_path / "dsql_long_fp.db"))
    reset_connection_manager()

    email = "long_fp_user@jfll.com"
    long_fp = "fp_" + ("a" * 310)
    assert len(long_fp) > 300

    store.clear_all_sessions()

    for idx in range(55):
        store.set_active_session(email, f"sess_cap_{idx}", device_fingerprint=long_fp)

    rows = execute_dsql_query(
        "SELECT device_fingerprint, session_ids_json FROM user_sessions WHERE email = ?",
        (email,),
        fetch_all=False,
    )
    assert len(rows) == 1
    assert rows[0]["device_fingerprint"] == long_fp
    stored_ids = json.loads(rows[0]["session_ids_json"])
    assert len(stored_ids) == 50
    assert stored_ids == [f"sess_cap_{i}" for i in range(5, 55)]

    assert store.is_session_valid_on_device(email, "sess_cap_54", device_fingerprint=long_fp) is True
    assert store.is_session_valid_on_device(email, "sess_cap_5", device_fingerprint=long_fp) is True
    assert store.is_session_valid_on_device(email, "sess_cap_0", device_fingerprint=long_fp) is False
    reset_connection_manager()


def test_dsql_set_active_session_retries_on_occ_40001_preserving_concurrent_tabs(tmp_path, monkeypatch):
    """Concurrent multi-Lambda DSQL logins hitting OCC 40001 retry inside run_dsql_transaction without dropping tabs."""
    import json
    import sqlite3
    import time
    from unittest.mock import patch

    import src.api.session_store as store
    from src.api import dsql_client
    from src.api.config import settings

    monkeypatch.setattr(store, "_REDIS_CLIENT", None)
    monkeypatch.setenv("DSQL_ENDPOINT", "test-sessions-occ.dsql.ap-southeast-2.on.aws")
    monkeypatch.setattr(settings, "dsql_endpoint", "test-sessions-occ.dsql.ap-southeast-2.on.aws")
    store._DSQL_SESSIONS_TABLE_KEY = None

    email = "occ_multitab@jfll.com"
    fp = "fp_mac_occ"
    backing_conn = sqlite3.connect(str(tmp_path / "occ_sessions.db"), check_same_thread=False)
    backing_conn.row_factory = sqlite3.Row
    backing_conn.execute(store._USER_SESSIONS_DDL)
    backing_conn.commit()
    store._DSQL_SESSIONS_TABLE_KEY = (
        "test-sessions-occ.dsql.ap-southeast-2.on.aws",
        "",
        "",
    )

    # Seed Tab 1 as already logged in
    now_ts = int(time.time())
    backing_conn.execute(
        """
        INSERT INTO user_sessions (
            email, active_session_id, device_fingerprint, session_ids_json, expires_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?)
        """,
        (email, "sess_tab1", fp, json.dumps(["sess_tab1"]), int(now_ts) + 86400, int(now_ts)),
    )
    backing_conn.commit()

    class OCC40001Error(Exception):
        sqlstate = "40001"

    # Simulate Worker B reading ["sess_tab1"], racing with Worker A committing ["sess_tab1", "sess_tab2"],
    # hitting 40001 at commit time, and replaying SELECT->merge->UPSERT so sess_tab2 is NOT dropped.
    commit_calls = {"count": 0}

    class FakePgCursor:
        def __init__(self, inner_conn):
            self._inner = inner_conn
            self._cur = None
            self.description = None

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            if self._cur is not None:
                self._cur.close()
            return False

        def execute(self, sql, params=()):
            sqlite_sql = sql.replace("%s", "?")
            self._cur = self._inner.execute(sqlite_sql, params)
            self.description = self._cur.description

        def fetchall(self):
            return [tuple(r) for r in self._cur.fetchall()]

        def fetchone(self):
            row = self._cur.fetchone()
            return tuple(row) if row is not None else None

    class RacingPgConn:
        def __init__(self, inner_conn):
            self._inner = inner_conn

        def cursor(self):
            return FakePgCursor(self._inner)

        def commit(self):
            commit_calls["count"] += 1
            if commit_calls["count"] == 1:
                # Worker A wins the race and commits sess_tab2 before Worker B's commit!
                self._inner.rollback()
                self._inner.execute(
                    "UPDATE user_sessions SET active_session_id = ?, session_ids_json = ? WHERE email = ?",
                    ("sess_tab2", json.dumps(["sess_tab1", "sess_tab2"]), email),
                )
                self._inner.commit()
                raise OCC40001Error("could not serialize access due to concurrent update")
            self._inner.commit()

        def rollback(self):
            self._inner.rollback()

    racing_conn = RacingPgConn(backing_conn)
    monkeypatch.setattr(dsql_client, "get_connection", lambda: racing_conn)

    with patch("src.api.dsql_client.time.sleep"):
        store.set_active_session(email, "sess_tab3", device_fingerprint=fp)

    assert commit_calls["count"] == 2
    row = backing_conn.execute(
        "SELECT active_session_id, session_ids_json FROM user_sessions WHERE email = ?",
        (email,),
    ).fetchone()
    assert row["active_session_id"] == "sess_tab3"
    assert json.loads(row["session_ids_json"]) == ["sess_tab1", "sess_tab2", "sess_tab3"]
    backing_conn.close()
    dsql_client.reset_connection_manager()





