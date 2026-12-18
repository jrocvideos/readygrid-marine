import os
import tempfile

os.environ["READYGRID_DATA_DIR"] = tempfile.mkdtemp(prefix="readygrid-test-")

from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)


def test_dashboard_loads():
    response = client.get("/")
    assert response.status_code == 200
    assert "Marine inspection records" in response.text


def test_create_vessel_and_open_detail():
    response = client.post(
        "/vessels",
        data={
            "name": "Test Vessel",
            "owner": "Test Owner",
            "make_model": "Test 30",
            "hull_id": "TEST123",
            "location": "Test Marina",
        },
        follow_redirects=False,
    )
    assert response.status_code == 303
    vessel_url = response.headers["location"]
    detail = client.get(vessel_url)
    assert detail.status_code == 200
    assert "Test Vessel" in detail.text
    assert "New inspection" in detail.text


def test_create_inspection_and_pdf_report():
    vessel_response = client.post(
        "/vessels",
        data={"name": "PDF Test Vessel"},
        follow_redirects=False,
    )
    vessel_id = vessel_response.headers["location"].split("/")[-1]

    form = {
        "inspected_at": "2026-12-18",
        "technician": "Test Technician",
        "system_voltage": "12 V",
        "battery_chemistry": "AGM",
        "battery_bank": "House bank",
        "resting_voltage": "12.7",
        "charging_voltage": "14.2",
        "charging_current": "18",
        "ambient_temp": "18 C",
        "charger_info": "Test charger",
        "test_conditions": "Shore power connected; meter verified.",
        "deficiencies": "None observed",
        "corrective_action": "No work performed",
        "notes": "Smoke test record",
        "signoff": "Test Technician",
        "check_battery_case": "pass",
        "check_connections": "pass",
        "check_fuses": "not_tested",
        "check_isolator": "not_tested",
        "check_charger": "pass",
        "check_alternator": "not_applicable",
        "check_wiring": "pass",
        "check_ventilation": "pass",
    }
    response = client.post(
        f"/vessels/{vessel_id}/inspections",
        data=form,
        follow_redirects=False,
    )
    assert response.status_code == 303
    inspection_url = response.headers["location"]
    detail = client.get(inspection_url)
    assert detail.status_code == 200
    assert "12.7" in detail.text
    assert "Not tested" in detail.text

    report = client.get(f"{inspection_url}/report")
    assert report.status_code == 200
    assert report.headers["content-type"] == "application/pdf"
    assert report.content.startswith(b"%PDF")
