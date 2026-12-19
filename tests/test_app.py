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
        data={"name": "Test Vessel", "owner": "Test Owner", "make_model": "Test 30",
              "hull_id": "TEST123", "location": "Test Marina"},
        follow_redirects=False,
    )
    assert response.status_code == 303
    detail = client.get(response.headers["location"])
    assert detail.status_code == 200
    assert "Test Vessel" in detail.text
    assert "New inspection" in detail.text


def inspection_form():
    return {
        "inspected_at": "2026-12-18", "technician": "Test Technician",
        "system_voltage": "12 V", "battery_chemistry": "AGM",
        "battery_bank": "House bank", "resting_voltage": "12.7",
        "charging_voltage": "14.2", "charging_current": "18",
        "ambient_temp": "18 C", "charger_info": "Test charger",
        "test_conditions": "Shore power connected; meter verified.",
        "deficiencies": "None observed", "corrective_action": "No work performed",
        "notes": "Smoke test record", "signoff": "Test Technician",
        "check_battery_case": "pass", "check_connections": "pass",
        "check_fuses": "not_tested",
        "reason_fuses": "Fuse holder inaccessible without removing fixed panel.",
        "check_isolator": "not_tested",
        "reason_isolator": "Owner requested no switching during this visit.",
        "check_charger": "pass", "check_alternator": "not_applicable",
        "check_wiring": "pass", "check_ventilation": "pass",
    }


def create_vessel(name):
    response = client.post("/vessels", data={"name": name}, follow_redirects=False)
    return response.headers["location"].split("/")[-1]


def test_create_inspection_and_pdf_report():
    vessel_id = create_vessel("PDF Test Vessel")
    response = client.post(f"/vessels/{vessel_id}/inspections",
                           data=inspection_form(), follow_redirects=False)
    assert response.status_code == 303
    inspection_url = response.headers["location"]
    detail = client.get(inspection_url)
    assert detail.status_code == 200
    assert "12.7" in detail.text
    assert "Fuse holder inaccessible" in detail.text
    report = client.get(f"{inspection_url}/report")
    assert report.status_code == 200
    assert report.headers["content-type"] == "application/pdf"
    assert report.content.startswith(b"%PDF")
    assert b"Fuse holder inaccessible" in report.content


def test_rejects_blank_technician_and_non_numeric_measurement():
    vessel_id = create_vessel("Validation Vessel")
    blank_tech = inspection_form()
    blank_tech["technician"] = "   "
    response = client.post(f"/vessels/{vessel_id}/inspections", data=blank_tech)
    assert response.status_code == 400
    assert "Technician name is required" in response.text

    bad_measurement = inspection_form()
    bad_measurement["resting_voltage"] = "twelve volts"
    response = client.post(f"/vessels/{vessel_id}/inspections", data=bad_measurement)
    assert response.status_code == 400
    assert "valid number" in response.text


def test_requires_reason_for_not_tested_check():
    vessel_id = create_vessel("Reason Vessel")
    form = inspection_form()
    form.pop("reason_fuses")
    response = client.post(f"/vessels/{vessel_id}/inspections", data=form)
    assert response.status_code == 400
    assert "Provide a reason for Not tested" in response.text


def test_rejects_fake_image_content():
    vessel_id = create_vessel("Upload Vessel")
    response = client.post(
        f"/vessels/{vessel_id}/inspections",
        data=inspection_form(),
        files={"photos": ("fake.jpg", b"not really a jpeg", "image/jpeg")},
    )
    assert response.status_code == 400
    assert "does not match" in response.text
