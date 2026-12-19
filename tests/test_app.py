import base64
import os
import tempfile
from io import BytesIO

os.environ["READYGRID_DATA_DIR"] = tempfile.mkdtemp(prefix="readygrid-test-")

from fastapi.testclient import TestClient
from pypdf import PdfReader
from app.main import app, UPLOAD_DIR

client = TestClient(app)

VALID_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)
PNG_SIGNATURE = bytes.fromhex("89504E470D0A1A0A")


def extracted_pdf_text(content):
    reader = PdfReader(BytesIO(content))
    return "\n".join(page.extract_text() or "" for page in reader.pages)


def test_dashboard_loads():
    response = client.get("/")
    assert response.status_code == 200
    assert "Marine inspection records" in response.text
    assert '/static/favicon.svg' in response.text
    favicon = client.get("/favicon.ico")
    assert favicon.status_code == 200
    assert favicon.headers["content-type"].startswith("image/svg+xml")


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
    assert "Fuse holder inaccessible" in extracted_pdf_text(report.content)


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



def test_dashboard_links_and_counts_use_real_records():
    vessel_id = create_vessel("Dashboard Evidence Vessel")
    response = client.post(
        f"/vessels/{vessel_id}/inspections",
        data=inspection_form(),
        follow_redirects=False,
    )
    assert response.status_code == 303
    dashboard = client.get("/")
    assert dashboard.status_code == 200
    assert "Dashboard Evidence Vessel" in dashboard.text
    assert "All Systems Nominal" not in dashboard.text
    assert "83% Ready" not in dashboard.text
    assert '/static/marine-hero.svg' in dashboard.text
    artwork = client.get("/static/marine-hero.svg")
    assert artwork.status_code == 200
    assert artwork.headers["content-type"].startswith("image/svg+xml")
    choose = client.get("/inspections/new")
    assert choose.status_code == 200
    assert "Dashboard Evidence Vessel" in choose.text
    reports = client.get("/reports")
    assert reports.status_code == 200
    assert "Download PDF" in reports.text


def test_valid_photo_is_stored_and_embedded_in_pdf():
    vessel_id = create_vessel("Valid Photo Vessel")
    response = client.post(
        f"/vessels/{vessel_id}/inspections",
        data=inspection_form(),
        files={"photos": ("evidence.png", VALID_PNG, "image/png")},
        follow_redirects=False,
    )
    assert response.status_code == 303
    detail = client.get(response.headers["location"])
    assert detail.status_code == 200
    assert "/uploads/" in detail.text
    report = client.get(response.headers["location"] + "/report")
    assert report.status_code == 200
    assert b"/Subtype /Image" in report.content


def test_rejects_unsupported_extension_and_empty_file():
    vessel_id = create_vessel("Upload Rule Vessel")
    unsupported = client.post(
        f"/vessels/{vessel_id}/inspections",
        data=inspection_form(),
        files={"photos": ("animation.gif", b"GIF89a", "image/gif")},
    )
    assert unsupported.status_code == 400
    assert "Unsupported photo file type" in unsupported.text
    empty = client.post(
        f"/vessels/{vessel_id}/inspections",
        data=inspection_form(),
        files={"photos": ("empty.jpg", b"", "image/jpeg")},
    )
    assert empty.status_code == 400
    assert "Photo is empty" in empty.text


def test_rejects_per_file_and_combined_size_limits():
    vessel_id = create_vessel("Upload Size Vessel")
    too_large = PNG_SIGNATURE + b"\0" * (8 * 1024 * 1024)
    response = client.post(
        f"/vessels/{vessel_id}/inspections",
        data=inspection_form(),
        files={"photos": ("large.png", too_large, "image/png")},
    )
    assert response.status_code == 400
    assert "8 MB per-file limit" in response.text

    seven_mb = PNG_SIGNATURE + b"\0" * (7 * 1024 * 1024 - len(PNG_SIGNATURE))
    files = [
        ("photos", (f"evidence-{index}.png", seven_mb, "image/png"))
        for index in range(4)
    ]
    response = client.post(
        f"/vessels/{vessel_id}/inspections",
        data=inspection_form(),
        files=files,
    )
    assert response.status_code == 400
    assert "Combined photo uploads" in response.text


def test_rejected_multi_file_upload_leaves_no_orphan_files():
    vessel_id = create_vessel("Upload Cleanup Vessel")
    before = set(UPLOAD_DIR.iterdir())
    response = client.post(
        f"/vessels/{vessel_id}/inspections",
        data=inspection_form(),
        files=[
            ("photos", ("valid.png", VALID_PNG, "image/png")),
            ("photos", ("fake.jpg", b"not really a jpeg", "image/jpeg")),
        ],
    )
    assert response.status_code == 400
    assert set(UPLOAD_DIR.iterdir()) == before
