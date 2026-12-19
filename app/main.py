from __future__ import annotations

import html
import json
import math
import os
import re
import sqlite3
import uuid
from datetime import date, datetime
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from io import BytesIO

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.getenv("READYGRID_DATA_DIR", BASE_DIR / "data"))
UPLOAD_DIR = DATA_DIR / "uploads"
DB_PATH = DATA_DIR / "readygrid.sqlite3"
DATA_DIR.mkdir(parents=True, exist_ok=True)
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="ReadyGrid Marine", version="0.1.0")
app.mount("/uploads", StaticFiles(directory=str(UPLOAD_DIR)), name="uploads")

CHECKS = [
    ("battery_case", "Battery case, restraints and terminals"),
    ("connections", "Cable connections and visible corrosion"),
    ("fuses", "Overcurrent protection and fuse condition"),
    ("isolator", "Battery switch / isolation function"),
    ("charger", "Charger condition and configuration"),
    ("alternator", "Alternator / charging source condition"),
    ("wiring", "Visible wiring support and chafe protection"),
    ("ventilation", "Battery compartment ventilation and housekeeping"),
]
STATUSES = {"pass": "Pass", "fail": "Deficiency", "not_tested": "Not tested", "not_applicable": "Not applicable"}


def db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db() -> None:
    with db() as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS vessels (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            owner TEXT DEFAULT '',
            make_model TEXT DEFAULT '',
            hull_id TEXT DEFAULT '',
            location TEXT DEFAULT '',
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS inspections (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            vessel_id INTEGER NOT NULL REFERENCES vessels(id) ON DELETE CASCADE,
            inspected_at TEXT NOT NULL,
            technician TEXT NOT NULL,
            system_voltage TEXT DEFAULT '',
            battery_chemistry TEXT DEFAULT '',
            battery_bank TEXT DEFAULT '',
            resting_voltage TEXT DEFAULT '',
            charging_voltage TEXT DEFAULT '',
            charging_current TEXT DEFAULT '',
            ambient_temp TEXT DEFAULT '',
            charger_info TEXT DEFAULT '',
            test_conditions TEXT DEFAULT '',
            checks_json TEXT NOT NULL,
            not_tested_reasons_json TEXT NOT NULL DEFAULT '{}',
            deficiencies TEXT DEFAULT '',
            corrective_action TEXT DEFAULT '',
            notes TEXT DEFAULT '',
            signoff TEXT DEFAULT '',
            photos_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        """)
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(inspections)")}
        if "not_tested_reasons_json" not in columns:
            conn.execute("ALTER TABLE inspections ADD COLUMN not_tested_reasons_json TEXT NOT NULL DEFAULT '{}'")


init_db()


def esc(value: Any) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def page(title: str, body: str) -> HTMLResponse:
    return HTMLResponse(f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(title)} · ReadyGrid Marine</title>
<style>
:root{{--navy:#10283f;--blue:#176b87;--paper:#f4f7f9;--line:#d8e0e6;--ink:#1c2933;--muted:#60717e;--red:#a33b32}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--paper);color:var(--ink);font:16px/1.5 system-ui,-apple-system,Segoe UI,sans-serif}}
header{{background:var(--navy);color:white;padding:18px max(20px,calc((100% - 1040px)/2));display:flex;justify-content:space-between;align-items:center;gap:12px}}
header a{{color:white;text-decoration:none;font-weight:700}}main{{max-width:1040px;margin:28px auto;padding:0 18px}}
h1{{font-size:1.8rem;margin:0 0 8px}}h2{{font-size:1.2rem;margin:24px 0 10px}}p{{margin:8px 0}}.muted{{color:var(--muted)}}.card{{background:white;border:1px solid var(--line);border-radius:12px;padding:20px;margin:14px 0;box-shadow:0 2px 8px #10283f08}}
.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:14px}}label{{display:block;font-weight:650;font-size:.92rem;margin:10px 0 5px}}
input,select,textarea{{width:100%;padding:10px 11px;border:1px solid #b9c7d1;border-radius:7px;background:white;font:inherit}}textarea{{min-height:86px;resize:vertical}}
button,.button{{display:inline-block;border:0;border-radius:7px;background:var(--blue);color:white;padding:10px 15px;font:inherit;font-weight:700;text-decoration:none;cursor:pointer;margin-top:12px}}
.button.secondary{{background:#e8eef2;color:var(--navy)}}.row{{display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap}}
table{{width:100%;border-collapse:collapse}}th,td{{padding:10px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}}th{{color:var(--muted);font-size:.85rem}}
.status{{font-weight:700}}.fail{{color:var(--red)}}.pass{{color:#28734b}}.nt{{color:#8a641b}}
.check{{display:grid;grid-template-columns:minmax(180px,1fr) minmax(150px,220px);gap:12px;align-items:center;padding:9px 0;border-bottom:1px solid #edf1f4}}
.small{{font-size:.88rem}}.notice{{padding:12px 14px;background:#fff8e8;border:1px solid #ead9a8;border-radius:8px}}
footer{{max-width:1040px;margin:35px auto;padding:0 18px 30px;color:var(--muted);font-size:.85rem}}
@media(max-width:560px){{.check{{grid-template-columns:1fr}}header{{align-items:flex-start}}}}
</style></head><body><header><a href="/">READYGRID MARINE</a><span class="small">Inspection evidence · 0.1.0</span></header>
<main>{body}</main><footer>ReadyGrid records observations and measurements. It does not certify vessel safety or replace manufacturer procedures, qualified judgment, or applicable standards.</footer></body></html>""")


def get_vessel(vessel_id: int) -> sqlite3.Row:
    with db() as conn:
        row = conn.execute("SELECT * FROM vessels WHERE id=?", (vessel_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "Vessel not found")
    return row


@app.get("/", response_class=HTMLResponse)
def home():
    with db() as conn:
        vessels = conn.execute("""
            SELECT v.*, COUNT(i.id) AS inspection_count,
                   MAX(i.inspected_at) AS last_inspection
            FROM vessels v LEFT JOIN inspections i ON i.vessel_id=v.id
            GROUP BY v.id ORDER BY v.name
        """).fetchall()
    rows = "".join(
        f'<tr><td><a href="/vessels/{v["id"]}"><strong>{esc(v["name"])}</strong></a><br><span class="muted small">{esc(v["make_model"])}</span></td>'
        f'<td>{esc(v["location"]) or "—"}</td><td>{v["inspection_count"]}</td><td>{esc(v["last_inspection"]) or "—"}</td></tr>'
        for v in vessels
    ) or '<tr><td colspan="4" class="muted">No vessels yet. Add the first vessel to begin.</td></tr>'
    body = f"""<div class="row"><div><h1>Marine inspection records</h1><p class="muted">A clear record of what was checked, what was measured, and what still needs attention.</p></div><a class="button" href="/vessels/new">+ Add vessel</a></div>
<div class="card"><h2>Vessels</h2><table><thead><tr><th>Vessel</th><th>Location</th><th>Inspections</th><th>Last inspection</th></tr></thead><tbody>{rows}</tbody></table></div>"""
    return page("Dashboard", body)


@app.get("/vessels/new", response_class=HTMLResponse)
def new_vessel_form():
    body = """<h1>Add a vessel</h1><form class="card" method="post" action="/vessels">
    <label>Vessel name *</label><input name="name" required maxlength="120">
    <div class="grid"><div><label>Owner / client</label><input name="owner"></div><div><label>Make / model</label><input name="make_model"></div>
    <div><label>Hull identification number</label><input name="hull_id"></div><div><label>Marina / location</label><input name="location"></div></div>
    <button type="submit">Save vessel</button> <a class="button secondary" href="/">Cancel</a></form>"""
    return page("Add vessel", body)


@app.post("/vessels")
async def create_vessel(request: Request):
    form = await request.form()
    name = str(form.get("name", "")).strip()
    if not name:
        raise HTTPException(400, "Vessel name is required")
    with db() as conn:
        cur = conn.execute(
            "INSERT INTO vessels(name,owner,make_model,hull_id,location,created_at) VALUES(?,?,?,?,?,?)",
            (name, str(form.get("owner", "")).strip(), str(form.get("make_model", "")).strip(),
             str(form.get("hull_id", "")).strip(), str(form.get("location", "")).strip(), datetime.now().isoformat(timespec="seconds"))
        )
        vessel_id = cur.lastrowid
    return RedirectResponse(f"/vessels/{vessel_id}", status_code=303)


@app.get("/vessels/{vessel_id}", response_class=HTMLResponse)
def vessel_detail(vessel_id: int):
    vessel = get_vessel(vessel_id)
    with db() as conn:
        inspections = conn.execute("SELECT * FROM inspections WHERE vessel_id=? ORDER BY inspected_at DESC,id DESC", (vessel_id,)).fetchall()
    rows = "".join(
        f'<tr><td><a href="/inspections/{i["id"]}">{esc(i["inspected_at"])}</a></td><td>{esc(i["technician"])}</td>'
        f'<td>{esc(i["battery_bank"]) or "—"}</td><td>{esc(i["resting_voltage"]) or "—"}</td><td><a href="/inspections/{i["id"]}/report">PDF report</a></td></tr>'
        for i in inspections
    ) or '<tr><td colspan="5" class="muted">No inspections recorded.</td></tr>'
    body = f"""<p><a href="/">← Dashboard</a></p><div class="row"><div><h1>{esc(vessel["name"])}</h1><p class="muted">{esc(vessel["make_model"])} · {esc(vessel["location"])}</p></div><a class="button" href="/vessels/{vessel_id}/inspections/new">+ New inspection</a></div>
    <div class="card"><div class="grid"><div><span class="muted small">Owner / client</span><br>{esc(vessel["owner"]) or "—"}</div><div><span class="muted small">HIN</span><br>{esc(vessel["hull_id"]) or "—"}</div><div><span class="muted small">Location</span><br>{esc(vessel["location"]) or "—"}</div></div></div>
    <div class="card"><h2>Inspection history</h2><table><thead><tr><th>Date</th><th>Technician</th><th>Battery bank</th><th>Resting voltage</th><th>Report</th></tr></thead><tbody>{rows}</tbody></table></div>"""
    return page(vessel["name"], body)


@app.get("/vessels/{vessel_id}/inspections/new", response_class=HTMLResponse)
def new_inspection_form(vessel_id: int):
    vessel = get_vessel(vessel_id)
    checks = "".join(
        f'<div class="check"><span>{esc(label)}</span><div><select name="check_{key}"><option value="not_tested">Not tested</option><option value="pass">Pass</option><option value="fail">Deficiency</option><option value="not_applicable">Not applicable</option></select><input name="reason_{key}" placeholder="If not tested, explain why"></div></div>'
        for key, label in CHECKS
    )
    body = f"""<p><a href="/vessels/{vessel_id}">← {esc(vessel["name"])}</a></p><h1>New battery & charging inspection</h1>
    <p class="muted">Record actual readings and test conditions. Leave unknown values blank; do not estimate.</p>
    <form class="card" method="post" action="/vessels/{vessel_id}/inspections" enctype="multipart/form-data">
    <div class="grid"><div><label>Inspection date *</label><input type="date" name="inspected_at" value="{date.today().isoformat()}" required></div><div><label>Technician *</label><input name="technician" required></div>
    <div><label>System nominal voltage</label><select name="system_voltage"><option value="">Not recorded</option><option>12 V</option><option>24 V</option><option>36 V</option><option>48 V</option><option>Other / unknown</option></select></div>
    <div><label>Battery chemistry</label><select name="battery_chemistry"><option value="">Not recorded</option><option>Flooded lead-acid</option><option>AGM</option><option>Gel</option><option>LiFePO4</option><option>Other / unknown</option></select></div>
    <div><label>Battery bank / equipment ID</label><input name="battery_bank" placeholder="e.g. House bank, port bank"></div>
    <div><label>Battery resting voltage (V)</label><input name="resting_voltage" type="number" step="any" inputmode="decimal" placeholder="Measured value"></div>
    <div><label>Charging voltage (V)</label><input name="charging_voltage" type="number" step="any" inputmode="decimal" placeholder="Measured value"></div>
    <div><label>Charging current (A)</label><input name="charging_current" type="number" step="any" inputmode="decimal" placeholder="Measured value"></div>
    <div><label>Ambient temperature</label><input name="ambient_temp" placeholder="e.g. 18 °C"></div>
    <div><label>Charger / alternator information</label><input name="charger_info" placeholder="Make, model, settings if known"></div></div>
    <h2>Test conditions</h2><label>Conditions and method</label><textarea name="test_conditions" placeholder="Shore power connected? Engine running? Loads on/off? Time since charge? Meter used?"></textarea>
    <h2>Visual and functional checks</h2>{checks}
    <h2>Deficiencies and follow-up</h2><label>Observed deficiencies</label><textarea name="deficiencies" placeholder="Describe the observed condition. Avoid unsupported conclusions."></textarea>
    <label>Corrective action / verification</label><textarea name="corrective_action" placeholder="Work performed, measurements after repair, or recommended next step."></textarea>
    <label>General notes</label><textarea name="notes"></textarea>
    <h2>Photographic evidence</h2><label>Upload photos (JPG, PNG, WebP; max 8 MB each)</label><input type="file" name="photos" accept="image/jpeg,image/png,image/webp" multiple>
    <label>Technician sign-off</label><input name="signoff" placeholder="Typed name / sign-off statement">
    <div class="notice small">A “Pass” is a recorded check result, not a safety certification. Follow the equipment manufacturer's procedure and applicable standards.</div>
    <button type="submit">Save inspection</button> <a class="button secondary" href="/vessels/{vessel_id}">Cancel</a></form>"""
    return page("New inspection", body)


@app.post("/vessels/{vessel_id}/inspections")
async def create_inspection(
    vessel_id: int,
    request: Request,
    inspected_at: str = Form(...),
    technician: str = Form(...),
    system_voltage: str = Form(""),
    battery_chemistry: str = Form(""),
    battery_bank: str = Form(""),
    resting_voltage: str = Form(""),
    charging_voltage: str = Form(""),
    charging_current: str = Form(""),
    ambient_temp: str = Form(""),
    charger_info: str = Form(""),
    test_conditions: str = Form(""),
    deficiencies: str = Form(""),
    corrective_action: str = Form(""),
    notes: str = Form(""),
    signoff: str = Form(""),
    photos: list[UploadFile] = File(default=[]),
):
    get_vessel(vessel_id)
    try:
        date.fromisoformat(inspected_at)
    except ValueError:
        raise HTTPException(400, "Inspection date must be YYYY-MM-DD")
    technician = technician.strip()
    if not technician:
        raise HTTPException(400, "Technician name is required")
    for field_name, raw_value in {"resting_voltage": resting_voltage, "charging_voltage": charging_voltage, "charging_current": charging_current}.items():
        if raw_value.strip():
            try:
                parsed = float(raw_value)
                if not math.isfinite(parsed):
                    raise ValueError
            except ValueError:
                raise HTTPException(400, f"{field_name.replace('_', ' ').title()} must be a valid number")
    checks = {}
    not_tested_reasons = {}
    submitted_form = await request.form()
    for key, label in CHECKS:
        status = submitted_form.get(f"check_{key}", "not_tested")
        status = status if status in STATUSES else "not_tested"
        checks[key] = status
        reason = str(submitted_form.get(f"reason_{key}", "")).strip()
        if status == "not_tested" and not reason:
            raise HTTPException(400, f"Provide a reason for Not tested: {label}")
        if status == "not_tested":
            not_tested_reasons[key] = reason
    saved_photos = []
    total_photo_bytes = 0
    for upload in photos:
        if not upload.filename:
            continue
        suffix = Path(upload.filename).suffix.lower()
        if suffix not in {".jpg", ".jpeg", ".png", ".webp"}:
            raise HTTPException(400, f"Unsupported photo file type: {upload.filename}")
        data = await upload.read()
        if not data:
            raise HTTPException(400, f"Photo is empty: {upload.filename}")
        if len(data) > 8 * 1024 * 1024:
            raise HTTPException(400, f"Photo exceeds the 8 MB per-file limit: {upload.filename}")
        total_photo_bytes += len(data)
        if total_photo_bytes > 24 * 1024 * 1024:
            raise HTTPException(400, "Combined photo uploads may not exceed 24 MB")
        valid_content = ((suffix in {".jpg", ".jpeg"} and data.startswith(bytes.fromhex("FFD8FF")))
            or (suffix == ".png" and data.startswith(bytes.fromhex("89504E470D0A1A0A")))
            or (suffix == ".webp" and len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP"))
        if not valid_content:
            raise HTTPException(400, f"File content does not match an accepted image type: {upload.filename}")
        filename = f"{uuid.uuid4().hex}{suffix}"
        (UPLOAD_DIR / filename).write_bytes(data)
        saved_photos.append(filename)
    with db() as conn:
        cur = conn.execute("""INSERT INTO inspections(
            vessel_id,inspected_at,technician,system_voltage,battery_chemistry,battery_bank,
            resting_voltage,charging_voltage,charging_current,ambient_temp,charger_info,
            test_conditions,checks_json,not_tested_reasons_json,deficiencies,corrective_action,notes,signoff,photos_json,created_at
        ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", (
            vessel_id, inspected_at, technician.strip(), system_voltage, battery_chemistry, battery_bank,
            resting_voltage, charging_voltage, charging_current, ambient_temp, charger_info,
            test_conditions, json.dumps(checks), json.dumps(not_tested_reasons), deficiencies, corrective_action, notes, signoff,
            json.dumps(saved_photos), datetime.now().isoformat(timespec="seconds")
        ))
        inspection_id = cur.lastrowid
    return RedirectResponse(f"/inspections/{inspection_id}", status_code=303)


def load_inspection(inspection_id: int):
    with db() as conn:
        row = conn.execute("""SELECT i.*,v.name AS vessel_name,v.owner,v.make_model,v.hull_id,v.location
            FROM inspections i JOIN vessels v ON v.id=i.vessel_id WHERE i.id=?""", (inspection_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "Inspection not found")
    return row


@app.get("/inspections/{inspection_id}", response_class=HTMLResponse)
def inspection_detail(inspection_id: int):
    i = load_inspection(inspection_id)
    checks = json.loads(i["checks_json"])
    reasons = json.loads(i["not_tested_reasons_json"] or "{}")
    check_rows = "".join(
        f'<tr><td>{esc(label)}</td><td class="status {"pass" if checks.get(key)=="pass" else "fail" if checks.get(key)=="fail" else "nt"}">{esc(STATUSES.get(checks.get(key), "Not tested"))}{(" · " + esc(reasons[key])) if key in reasons else ""}</td></tr>'
        for key, label in CHECKS
    )
    photos = json.loads(i["photos_json"])
    photo_html = "".join(f'<a href="/uploads/{esc(p)}" target="_blank"><img src="/uploads/{esc(p)}" alt="Inspection photo" style="max-width:180px;max-height:140px;object-fit:cover;border-radius:8px;margin:5px"></a>' for p in photos) or '<p class="muted">No photos attached.</p>'
    fields = [("System voltage",i["system_voltage"]),("Chemistry",i["battery_chemistry"]),("Battery bank",i["battery_bank"]),("Resting voltage",i["resting_voltage"]),("Charging voltage",i["charging_voltage"]),("Charging current",i["charging_current"]),("Ambient temperature",i["ambient_temp"]),("Charger / alternator",i["charger_info"])]
    field_html = "".join(f'<div><span class="muted small">{esc(k)}</span><br>{esc(v) or "—"}</div>' for k,v in fields)
    body = f"""<p><a href="/vessels/{i["vessel_id"]}">← {esc(i["vessel_name"])}</a></p><div class="row"><div><h1>Inspection · {esc(i["inspected_at"])}</h1><p class="muted">{esc(i["vessel_name"])} · Technician: {esc(i["technician"])}</p></div><a class="button" href="/inspections/{inspection_id}/report">Generate PDF report</a></div>
    <div class="card"><h2>Recorded measurements</h2><div class="grid">{field_html}</div><h2>Test conditions</h2><p>{esc(i["test_conditions"]) or "Not recorded"}</p></div>
    <div class="card"><h2>Inspection checks</h2><table><tbody>{check_rows}</tbody></table></div>
    <div class="card"><h2>Deficiencies</h2><p>{esc(i["deficiencies"]) or "None recorded"}</p><h2>Corrective action / verification</h2><p>{esc(i["corrective_action"]) or "Not recorded"}</p><h2>Notes</h2><p>{esc(i["notes"]) or "None"}</p><h2>Technician sign-off</h2><p>{esc(i["signoff"]) or "Not provided"}</p></div>
    <div class="card"><h2>Photographic evidence</h2>{photo_html}</div>"""
    return page("Inspection", body)


@app.get("/inspections/{inspection_id}/report")
def inspection_report(inspection_id: int):
    i = load_inspection(inspection_id)
    checks = json.loads(i["checks_json"])
    reasons = json.loads(i["not_tested_reasons_json"] or "{}")
    photos = json.loads(i["photos_json"])
    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=letter, rightMargin=0.55*inch, leftMargin=0.55*inch, topMargin=0.55*inch, bottomMargin=0.55*inch)
    styles = getSampleStyleSheet()
    story = [Paragraph("READYGRID MARINE", styles["Title"]), Paragraph("Battery & Charging System Inspection Record", styles["Heading2"]), Spacer(1, 8)]
    story.append(Paragraph(f"<b>Vessel:</b> {esc(i['vessel_name'])} &nbsp;&nbsp; <b>Date:</b> {esc(i['inspected_at'])}", styles["BodyText"]))
    story.append(Paragraph(f"<b>Owner / client:</b> {esc(i['owner']) or '—'} &nbsp;&nbsp; <b>Technician:</b> {esc(i['technician'])}", styles["BodyText"]))
    story.append(Paragraph(f"<b>Make/model:</b> {esc(i['make_model']) or '—'} &nbsp;&nbsp; <b>HIN:</b> {esc(i['hull_id']) or '—'}", styles["BodyText"]))
    story.append(Spacer(1, 12))
    data = [["Measurement", "Recorded value"], ["System voltage", i["system_voltage"] or "Not recorded"], ["Battery chemistry", i["battery_chemistry"] or "Not recorded"], ["Battery bank", i["battery_bank"] or "Not recorded"], ["Resting voltage", i["resting_voltage"] or "Not recorded"], ["Charging voltage", i["charging_voltage"] or "Not recorded"], ["Charging current", i["charging_current"] or "Not recorded"], ["Ambient temperature", i["ambient_temp"] or "Not recorded"], ["Charger / alternator", i["charger_info"] or "Not recorded"]]
    t = Table(data, colWidths=[2.2*inch, 4.8*inch])
    t.setStyle(TableStyle([("BACKGROUND",(0,0),(-1,0),colors.HexColor("#10283f")),("TEXTCOLOR",(0,0),(-1,0),colors.white),("GRID",(0,0),(-1,-1),0.4,colors.HexColor("#cbd5dc")),("VALIGN",(0,0),(-1,-1),"TOP"),("PADDING",(0,0),(-1,-1),6)]))
    story += [t, Spacer(1, 12), Paragraph("Test conditions and method", styles["Heading3"]), Paragraph(esc(i["test_conditions"]) or "Not recorded", styles["BodyText"]), Spacer(1, 10), Paragraph("Visual and functional checks", styles["Heading3"])]
    check_data = [["Check", "Recorded status / reason"]] + [[label, STATUSES.get(checks.get(key), "Not tested") + (": " + reasons[key] if key in reasons else "")] for key,label in CHECKS]
    ct = Table(check_data, colWidths=[4.7*inch, 2.3*inch])
    ct.setStyle(TableStyle([("BACKGROUND",(0,0),(-1,0),colors.HexColor("#e8eef2")),("GRID",(0,0),(-1,-1),0.4,colors.HexColor("#cbd5dc")),("PADDING",(0,0),(-1,-1),6),("VALIGN",(0,0),(-1,-1),"TOP")]))
    story += [ct, Spacer(1, 12)]
    for heading, value in [("Observed deficiencies",i["deficiencies"]),("Corrective action / verification",i["corrective_action"]),("General notes",i["notes"]),("Technician sign-off",i["signoff"])]:
        story += [Paragraph(heading, styles["Heading3"]), Paragraph(esc(value) or "Not recorded", styles["BodyText"]), Spacer(1, 6)]
    if photos:
        story.append(Paragraph("Photographic evidence", styles["Heading3"]))
        for photo in photos:
            path = UPLOAD_DIR / photo
            if path.exists():
                try:
                    story.append(Image(str(path), width=3.1*inch, height=2.2*inch, kind="bound"))
                except Exception:
                    story.append(Paragraph(f"Photo attached: {esc(photo)}", styles["BodyText"]))
    story += [Spacer(1, 14), Paragraph("Record limitation", styles["Heading3"]), Paragraph("This document reports information entered by the technician. A recorded Pass is not a safety certification, and this report does not replace manufacturer specifications, applicable standards, or professional judgment. Blank or Not tested fields are not evidence that a component is satisfactory.", styles["BodyText"])]
    doc.build(story)
    filename = re.sub(r"[^A-Za-z0-9_-]+", "-", str(i["vessel_name"])).strip("-") or "vessel"
    return Response(buf.getvalue(), media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="readygrid-{filename}-{i["inspected_at"]}.pdf"'})
