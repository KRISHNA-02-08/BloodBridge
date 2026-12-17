from app import create_app
from app.database import db
from app.security import validate_password_strength


def make_sec_app(tmp_path, csrf_enabled=False, extra_config=None):
    db_file = tmp_path / "sec_test.db"
    cfg = {
        "TESTING": True,
        "WTF_CSRF_ENABLED": csrf_enabled,
        "SQLITE_PATH": str(db_file),
        "RATELIMIT_ENABLED": True,
        "ALLOWED_ORIGINS": "https://bloodbridge.example.com",
    }
    if extra_config:
        cfg.update(extra_config)
    return create_app(cfg)


def test_security_headers_and_cors(tmp_path):
    app = make_sec_app(tmp_path)
    client = app.test_client()

    res = client.get("/", headers={"Origin": "https://bloodbridge.example.com"})
    assert res.status_code == 200
    assert "Content-Security-Policy" in res.headers
    assert res.headers.get("X-Content-Type-Options") == "nosniff"
    assert res.headers.get("X-Frame-Options") == "DENY"
    assert res.headers.get("Referrer-Policy") == "strict-origin-when-cross-origin"
    assert res.headers.get("Access-Control-Allow-Origin") == "https://bloodbridge.example.com"

    evil_res = client.get("/", headers={"Origin": "https://evil.example.org"})
    assert "Access-Control-Allow-Origin" not in evil_res.headers


def test_password_policy_and_forged_admin_role_blocked(tmp_path):
    ok, _ = validate_password_strength("weakpass", "user@example.com")
    assert ok is False
    ok, _ = validate_password_strength("StrongPass@1", "user@example.com")
    assert ok is True

    app = make_sec_app(tmp_path)
    client = app.test_client()
    # Attempt to register with forged role=admin
    res = client.post("/auth/register", data={
        "name": "Attacker",
        "email": "attacker@example.com",
        "password": "Password@123",
        "role": "admin",
        "phone": "9999999999",
        "blood_group": "O+",
        "city": "Hyderabad",
        "age": "25",
        "gender": "Male",
    }, follow_redirects=True)
    assert res.status_code == 200
    with app.app_context():
        with db.connect() as conn:
            assert conn.execute("SELECT id FROM users WHERE email='attacker@example.com'").fetchone() is None


def test_account_lockout_and_session_fixation_protection(tmp_path):
    app = make_sec_app(tmp_path)
    client = app.test_client()

    # 5 failed attempts trigger lockout on 6th attempt
    for _ in range(5):
        r = client.post("/auth/login", data={"email": "donor@bloodbridge.demo", "password": "WrongPassword!1"})
        assert r.status_code == 200

    locked_res = client.post("/auth/login", data={"email": "donor@bloodbridge.demo", "password": "Donor@123"})
    assert locked_res.status_code == 429

    # Verify session fixation protection: pre-existing session key is cleared on login
    client2 = app.test_client()
    with client2.session_transaction() as sess:
        sess["pre_login_marker"] = "attacker-controlled"
    login_res = client2.post("/auth/login", data={"email": "admin@bloodbridge.demo", "password": "Admin@123"})
    assert login_res.status_code == 302
    with client2.session_transaction() as sess:
        assert "pre_login_marker" not in sess


def test_rate_limiting_returns_429(tmp_path):
    app = make_sec_app(tmp_path)
    client = app.test_client()
    statuses = []
    for _ in range(32):
        statuses.append(client.get("/api/blood-banks").status_code)
    assert 429 in statuses


def test_rbac_api_pii_minimization_and_xss_escaping(tmp_path):
    app = make_sec_app(tmp_path)
    client = app.test_client()
    client.post("/auth/login", data={"email": "recipient@bloodbridge.demo", "password": "Recipient@123"})

    # Admin endpoints must reject non-admin users
    for endpoint in ("/admin/dashboard", "/admin/users", "/admin/inventory", "/admin/api/analytics", "/admin/reports/export"):
        res = client.get(endpoint)
        assert res.status_code == 302

    # API matches must not leak raw email or password_hash
    api_res = client.get("/recipient/api/matches?blood_group=O%2B&city=Hyderabad")
    assert api_res.status_code == 200
    payload = api_res.get_json()
    for match in payload["matches"]:
        assert "email" not in match
        assert "password_hash" not in match

    # XSS payload in hospital name must be HTML-escaped by Jinja2
    client.post("/recipient/requests", data={
        "blood_group": "O+",
        "units": "1",
        "city": "Hyderabad",
        "hospital": "<script>alert('xss')</script>",
        "priority": "normal",
    })
    req_page = client.get("/recipient/requests")
    assert b"<script>alert('xss')</script>" not in req_page.data
    assert b"&lt;script&gt;alert(&#39;xss&#39;)&lt;/script&gt;" in req_page.data


def test_csrf_enforced_when_enabled(tmp_path):
    app = make_sec_app(tmp_path, csrf_enabled=True)
    client = app.test_client()
    res = client.post("/auth/login", data={"email": "admin@bloodbridge.demo", "password": "Admin@123"})
    assert res.status_code == 400
