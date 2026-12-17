import os
import sqlite3
import tempfile

import pytest

from app import create_app


@pytest.fixture
def app():
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    app = create_app({
        "TESTING": True,
        "WTF_CSRF_ENABLED": False,
        "SQLITE_PATH": path,
    })
    yield app
    try:
        os.unlink(path)
    except PermissionError:
        pass


@pytest.fixture
def client(app):
    return app.test_client()


def login(client, email, password):
    return client.post("/auth/login", data={"email": email, "password": password})


def test_application_startup(client):
    response = client.get("/")
    assert response.status_code == 200
    assert b"data-theme-toggle" in response.data


def test_production_requires_secret_key(monkeypatch):
    monkeypatch.setattr("app.load_dotenv", lambda: None)
    monkeypatch.delenv("SECRET_KEY", raising=False)
    monkeypatch.setenv("FLASK_ENV", "production")

    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        create_app()


def test_existing_blood_requests_get_city_from_recipient_profile():
    from app.database import Database

    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(
        "CREATE TABLE users (id TEXT PRIMARY KEY, address TEXT);"
        "CREATE TABLE blood_requests (id TEXT PRIMARY KEY, recipient_id TEXT);"
    )
    conn.execute("INSERT INTO users(id,address) VALUES('recipient-1','Hyderabad')")
    conn.execute("INSERT INTO blood_requests(id,recipient_id) VALUES('request-1','recipient-1')")

    Database(":memory:").ensure_blood_request_city(conn)

    assert conn.execute(
        "SELECT city FROM blood_requests WHERE id='request-1'"
    ).fetchone()["city"] == "Hyderabad"
    conn.close()


def test_dark_theme_toggle_available_in_dashboard(client):
    login(client, "admin@bloodbridge.demo", "Admin@123")
    response = client.get("/admin/dashboard")
    assert response.status_code == 200
    assert b"data-theme-toggle" in response.data
    assert response.data.index(b"sidebar-menu-toggle") < response.data.index(b'class="side-nav"')
    assert b"topbar-menu-toggle" in response.data
    assert b"bi-list" in response.data


def test_profile_picture_opens_user_details(client):
    login(client, "admin@bloodbridge.demo", "Admin@123")
    response = client.get("/admin/dashboard")
    assert response.status_code == 200
    assert b"profile-popover" in response.data
    assert b"Open profile details" in response.data
    assert b"admin@bloodbridge.demo" in response.data


def test_health_assistant_header_and_emergency_advice(client):
    login(client, "admin@bloodbridge.demo", "Admin@123")
    dashboard = client.get("/admin/dashboard")
    assert dashboard.status_code == 200
    assert b"healthChatToggle" in dashboard.data
    assert b"Health Assistant" in dashboard.data

    response = client.post(
        "/health-assistant",
        json={"message": "I have severe chest pain"},
    )
    assert response.status_code == 200
    assert b"emergency" in response.data


def test_health_assistant_understands_donation_preparation(client):
    response = client.post(
        "/health-assistant",
        json={"message": "How should I prepare before donating blood?"},
    )
    assert response.status_code == 200
    assert b"eat a light meal" in response.data


def test_health_assistant_understands_fever_question(client):
    response = client.post(
        "/health-assistant",
        json={"message": "What is a normal temperature for adults?"},
    )
    assert response.status_code == 200
    assert b"36.1-37.2" in response.data


def test_admin_dashboard_shows_blood_group_availability(client):
    login(client, "admin@bloodbridge.demo", "Admin@123")
    response = client.get("/admin/dashboard")
    assert response.status_code == 200
    for group in (b"A+", b"A-", b"B+", b"B-", b"AB+", b"AB-", b"O+", b"O-"):
        assert group in response.data
    assert b"Availability by blood group" in response.data


def test_demo_login_logout_and_role_redirect(client):
    response = login(client, "admin@bloodbridge.demo", "Admin@123")
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/admin/dashboard")
    assert client.get("/auth/logout").status_code == 302


def test_login_screen_has_password_toggle_remember_and_theme_controls(client):
    response = client.get("/auth/login")
    assert response.status_code == 200
    assert b'data-toggle-password="login-password"' in response.data
    assert b'name="remember"' in response.data
    assert b'data-theme-toggle' in response.data


def test_remember_me_sets_persistent_login_cookie(client):
    response = client.post("/auth/login", data={
        "email": "admin@bloodbridge.demo",
        "password": "Admin@123",
        "remember": "on",
    })
    assert response.status_code == 302
    assert any("remember_token=" in cookie for cookie in response.headers.getlist("Set-Cookie"))


def test_forgot_password_explains_demo_recovery_limit(client):
    response = client.get("/auth/forgot-password", follow_redirects=True)
    assert response.status_code == 200
    assert b"Password resets are not automated for this demo." in response.data


def test_recipient_cannot_access_admin(client):
    login(client, "recipient@bloodbridge.demo", "Recipient@123")
    response = client.get("/admin/dashboard")
    assert response.status_code == 302


def test_donor_can_access_recipient_features(client):
    login(client, "donor@bloodbridge.demo", "Donor@123")
    assert client.get("/recipient/dashboard").status_code == 200
    assert client.get("/recipient/requests").status_code == 200


def test_donor_can_schedule_blood_donation(client):
    login(client, "donor@bloodbridge.demo", "Donor@123")
    response = client.post("/donor/donate", data={
        "donation_date": "2027-01-20",
    })
    assert response.status_code == 302

    from app.database import db
    with db.connect() as conn:
        donation = conn.execute(
            "SELECT blood_group,units,donation_date,status FROM donations "
            "WHERE donor_id='donor-demo'"
        ).fetchone()
        assert donation["blood_group"] == "O+"
        assert donation["units"] == 1
        assert donation["donation_date"] == "2027-01-20"
        assert donation["status"] == "scheduled"


def test_recipient_can_access_donor_features(client):
    login(client, "recipient@bloodbridge.demo", "Recipient@123")
    assert client.get("/donor/dashboard").status_code == 200
    assert client.get("/donor/profile").status_code == 200


def test_admin_cannot_access_donor_features(client):
    login(client, "admin@bloodbridge.demo", "Admin@123")
    assert client.get("/donor/dashboard").status_code == 302
    assert b"Donor Dashboard" not in client.get("/admin/dashboard").data


def test_registration(client):
    response = client.post("/auth/register", data={
        "name": "Test Donor",
        "email": "test-donor@example.com",
        "password": "Password@123",
        "role": "donor",
        "phone": "1234567890",
        "age": "28",
        "gender": "Male",
        "blood_group": "A+",
        "city": "Test City",
    })
    assert response.status_code == 302
    assert login(client, "test-donor@example.com", "Password@123").status_code == 302
    from app.database import db

    with db.connect() as conn:
        user = conn.execute(
            "SELECT id,age,gender,phone,address FROM users WHERE email=?",
            ("test-donor@example.com",),
        ).fetchone()
        assert user["age"] == 28
        assert user["gender"] == "Male"
        assert user["phone"] == "1234567890"
        assert user["address"] == "Test City"
        assert conn.execute("SELECT 1 FROM donors WHERE user_id=?", (user["id"],)).fetchone()
        assert conn.execute("SELECT 1 FROM recipients WHERE user_id=?", (user["id"],)).fetchone()
        assert conn.execute(
            "SELECT 1 FROM notifications WHERE user_id=? AND title='Welcome to BloodBridge'",
            (user["id"],),
        ).fetchone()


def test_duplicate_registration_does_not_report_success_or_create_records(client):
    registration = {
        "name": "Duplicate User",
        "email": "duplicate@example.com",
        "password": "Password@123",
        "role": "recipient",
        "phone": "1234567890",
        "age": "30",
        "gender": "Other",
        "blood_group": "B+",
        "city": "Test City",
    }
    assert client.post(
        "/auth/register", data=registration, follow_redirects=True
    ).status_code == 200
    response = client.post("/auth/register", data=registration)
    assert response.status_code == 200
    assert b"An account with this email already exists." in response.data
    assert b"Registration successful." not in response.data

    from app.database import db
    with db.connect() as conn:
        user = conn.execute(
            "SELECT id FROM users WHERE email=?", ("duplicate@example.com",)
        ).fetchone()
        assert user
        assert conn.execute(
            "SELECT COUNT(*) FROM users WHERE email=?", ("duplicate@example.com",)
        ).fetchone()[0] == 1
        assert conn.execute(
            "SELECT COUNT(*) FROM donors WHERE user_id=?", (user["id"],)
        ).fetchone()[0] == 1


def test_inventory_update_requires_admin(client):
    login(client, "admin@bloodbridge.demo", "Admin@123")
    response = client.post("/admin/inventory", data={
        "blood_group": "O+",
        "units": "20",
        "collection_date": "2026-12-16",
        "expiry_date": "2027-01-20",
    })
    assert response.status_code == 200


def test_recipient_request_creation(client):
    login(client, "recipient@bloodbridge.demo", "Recipient@123")
    response = client.post("/recipient/requests", data={
        "blood_group": "O+",
        "units": "2",
        "city": "Demo City",
        "hospital": "Test Hospital",
        "priority": "urgent",
        "reason": "Scheduled surgery",
    })
    assert response.status_code == 302


def test_matching_blood_requests_notify_only_same_city_donors(client):
    from app.database import db

    with db.connect() as conn:
        conn.execute("UPDATE donors SET city='Hyderabad' WHERE user_id='donor-demo'")
        conn.execute("UPDATE users SET address='Hyderabad' WHERE id='recipient-demo'")

    login(client, "recipient@bloodbridge.demo", "Recipient@123")
    for blood_group, city, hospital in (
        ("O+", "Hyderabad", "Matching Hospital"),
        ("A+", "Hyderabad", "Different Group Hospital"),
        ("O+", "Pune", "Different City Hospital"),
    ):
        response = client.post("/recipient/requests", data={
            "blood_group": blood_group,
            "units": "1",
            "city": city,
            "hospital": hospital,
            "priority": "normal",
        })
        assert response.status_code == 302

    with db.connect() as conn:
        notifications = conn.execute(
            "SELECT title,message FROM notifications WHERE user_id='donor-demo' "
            "AND title='Nearby blood request'"
        ).fetchall()
        assert len(notifications) == 1
        assert "O+ blood request" in notifications[0]["message"]
        request_ids = {
            row["hospital"]: row["id"]
            for row in conn.execute(
                "SELECT id,hospital FROM blood_requests WHERE recipient_id='recipient-demo'"
            ).fetchall()
        }

    client.get("/auth/logout")
    login(client, "donor@bloodbridge.demo", "Donor@123")
    dashboard = client.get("/donor/dashboard")
    assert b"Matching Hospital" in dashboard.data
    assert b"Different Group Hospital" not in dashboard.data
    assert b"Different City Hospital" not in dashboard.data

    nearby = client.get("/donor/requests")
    assert b"Matching Hospital" in nearby.data
    assert b"Different Group Hospital" not in nearby.data
    assert b"Different City Hospital" not in nearby.data

    rejected_response = client.post(
        f"/donor/requests/{request_ids['Different City Hospital']}/respond",
        follow_redirects=True,
    )
    assert b"Your registered city does not match this request." in rejected_response.data


def test_recipient_rejects_invalid_units(client):
    login(client, "recipient@bloodbridge.demo", "Recipient@123")
    response = client.post("/recipient/requests", data={
        "blood_group": "O+",
        "units": "not-a-number",
        "hospital": "Test Hospital",
        "priority": "normal",
    })
    assert response.status_code == 200
    from app.database import db
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM blood_requests").fetchone()[0] == 0


def test_donation_updates_inventory_once(client):
    login(client, "admin@bloodbridge.demo", "Admin@123")
    response = client.post("/admin/donations/add", data={
        "donor_id": "donor-demo",
        "blood_group": "AB-",
        "units": "3",
        "donation_date": "2026-12-16",
    })
    assert response.status_code == 302
    from app.database import db
    with db.connect() as conn:
        assert conn.execute(
            "SELECT units FROM inventory WHERE blood_group=?", ("AB-",)
        ).fetchone()[0] == 5


def test_fulfilled_request_cannot_be_rejected(client):
    login(client, "recipient@bloodbridge.demo", "Recipient@123")
    client.post("/recipient/requests", data={
        "blood_group": "O+",
        "units": "1",
        "city": "Demo City",
        "hospital": "Test Hospital",
        "priority": "normal",
    })
    client.get("/auth/logout")
    login(client, "admin@bloodbridge.demo", "Admin@123")
    from app.database import db
    with db.connect() as conn:
        request_id = conn.execute("SELECT id FROM blood_requests LIMIT 1").fetchone()["id"]
    client.post(f"/admin/requests/{request_id}/fulfilled")
    client.post(f"/admin/requests/{request_id}/rejected")
    with db.connect() as conn:
        assert conn.execute(
            "SELECT status FROM blood_requests WHERE id=?", (request_id,)
        ).fetchone()[0] == "fulfilled"


def test_search_excludes_ineligible_donors(client):
    login(client, "recipient@bloodbridge.demo", "Recipient@123")
    from app.database import db
    with db.connect() as conn:
        conn.execute("UPDATE donors SET eligible=0 WHERE user_id='donor-demo'")
    response = client.get("/recipient/search", query_string={"blood_group": "O+", "city": ""})
    assert response.status_code == 200
    assert b"Demo Donor" not in response.data


def test_search_results_provide_donor_email_contact(client):
    login(client, "recipient@bloodbridge.demo", "Recipient@123")
    response = client.get(
        "/recipient/search",
        query_string={"blood_group": "O+", "city": "Hyderabad"},
    )
    assert response.status_code == 200
    assert b"mailto:donor@bloodbridge.demo" in response.data
    assert b">donor@bloodbridge.demo</a>" in response.data
