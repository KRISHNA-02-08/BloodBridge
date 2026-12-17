from datetime import date, timedelta

from app import create_app
from app.database import db
from app.services.ai_service import forecast_demand, summarize_inventory
from app.services.matching_service import MEDICAL_DISCLAIMER, find_compatible_donors


def make_test_app(tmp_path):
    db_file = tmp_path / "test_redesign.db"
    return create_app({"TESTING": True, "WTF_CSRF_ENABLED": False, "SQLITE_PATH": str(db_file)})


def test_landing_and_blood_banks_api(tmp_path):
    app = make_test_app(tmp_path)
    client = app.test_client()
    res = client.get("/")
    assert res.status_code == 200
    assert b"Creates Hope" in res.data

    bb_page = client.get("/blood-banks?q=Hyderabad")
    assert bb_page.status_code == 200
    assert b"OpenStreetMap" in bb_page.data

    bb_api = client.get("/api/blood-banks?q=Hyderabad")
    assert bb_api.status_code == 200
    payload = bb_api.get_json()
    assert payload["is_demo_directory"] is True
    assert len(payload["blood_banks"]) >= 1


def test_inventory_excludes_reserved_and_expired_units(tmp_path):
    app = make_test_app(tmp_path)
    with app.app_context():
        with db.connect() as conn:
            yesterday = (date.today() - timedelta(days=1)).isoformat()
            tomorrow = (date.today() + timedelta(days=10)).isoformat()
            conn.execute(
                "UPDATE inventory SET units=10, reserved_units=3, expiry_date=? WHERE blood_group='A+'",
                (tomorrow,),
            )
            conn.execute(
                "UPDATE inventory SET units=5, reserved_units=0, expiry_date=? WHERE blood_group='B-'",
                (yesterday,),
            )
            summary, _ = summarize_inventory(conn)
            by_group = {row["blood_group"]: row for row in summary}
            assert by_group["A+"]["available_units"] == 7
            assert by_group["A+"]["reserved_units"] == 3
            assert by_group["B-"]["available_units"] == 0
            assert by_group["B-"]["expired_units"] == 5
            assert by_group["B-"]["is_expired"] is True


def test_smart_matching_and_ai_forecast(tmp_path):
    app = make_test_app(tmp_path)
    with app.app_context():
        with db.connect() as conn:
            matches = find_compatible_donors(conn, "A+", city="Hyderabad", include_compatible=True)
            assert any(m["blood_group"] == "O+" for m in matches)
            forecast = forecast_demand(conn)
            assert forecast["is_demo_model"] is True
            assert len(forecast["forecasts"]) == 8

    client = app.test_client()
    client.post("/auth/login", data={"email": "recipient@bloodbridge.demo", "password": "Recipient@123"})
    api_res = client.get("/recipient/api/matches?blood_group=A%2B&city=Hyderabad")
    assert api_res.status_code == 200
    data = api_res.get_json()
    assert data["disclaimer"] == MEDICAL_DISCLAIMER


def test_admin_analytics_and_csv_export(tmp_path):
    app = make_test_app(tmp_path)
    client = app.test_client()
    client.post("/auth/login", data={"email": "admin@bloodbridge.demo", "password": "Admin@123"})
    analytics_res = client.get("/admin/api/analytics")
    assert analytics_res.status_code == 200
    assert "inventory" in analytics_res.get_json()

    csv_res = client.get("/admin/reports/export")
    assert csv_res.status_code == 200
    assert "text/csv" in csv_res.content_type
    assert b"Blood Group" in csv_res.data


def test_satellite_map_and_notifications_dropdown(tmp_path):
    app = make_test_app(tmp_path)
    client = app.test_client()

    bb_page = client.get("/blood-banks")
    assert bb_page.status_code == 200
    assert b"World_Imagery" in bb_page.data
    assert b"Live Satellite Map" in bb_page.data

    client.post("/auth/login", data={"email": "donor@bloodbridge.demo", "password": "Donor@123"})
    dash = client.get("/donor/dashboard")
    assert dash.status_code == 200
    assert b"Recent Notifications" in dash.data
