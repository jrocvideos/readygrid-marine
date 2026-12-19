from __future__ import annotations

import html
import json
import math
import os
import re
import sqlite3
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from io import BytesIO

BASE_DIR = Path(__file__).resolve().parent.parent
IS_VERCEL = os.getenv("VERCEL") == "1"
DEMO_MODE = os.getenv("READYGRID_DEMO_MODE") == "1" or IS_VERCEL
DEFAULT_DATA_DIR = Path("/tmp/readygrid-marine-demo") if IS_VERCEL else BASE_DIR / "data"
DATA_DIR = Path(os.getenv("READYGRID_DATA_DIR", DEFAULT_DATA_DIR))
UPLOAD_DIR = DATA_DIR / "uploads"
DB_PATH = DATA_DIR / "readygrid.sqlite3"
DATA_DIR.mkdir(parents=True, exist_ok=True)
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="ReadyGrid Marine", version="0.2.0")
app.mount("/uploads", StaticFiles(directory=str(UPLOAD_DIR)), name="uploads")
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "app" / "static")), name="static")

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


def seed_demo() -> None:
    """Create unmistakably synthetic records for the public demonstration."""
    with db() as conn:
        if conn.execute("SELECT COUNT(*) FROM vessels").fetchone()[0]:
            return
        vessels = [
            ("Demo — Sea Breeze", "Synthetic owner", "Demo 32", "DEMO-HIN-001", "Demonstration Marina"),
            ("Demo — Wave Dancer", "Synthetic owner", "Demo 28", "DEMO-HIN-002", "Demonstration Marina"),
            ("Demo — Blue Horizon", "Synthetic owner", "Demo 36", "DEMO-HIN-003", "Demonstration Marina"),
        ]
        vessel_ids = []
        for vessel in vessels:
            cur = conn.execute(
                "INSERT INTO vessels(name,owner,make_model,hull_id,location,created_at) VALUES(?,?,?,?,?,?)",
                (*vessel, datetime.now().isoformat(timespec="seconds")),
            )
            vessel_ids.append(cur.lastrowid)
        records = [
            (vessel_ids[0], "", "pass", ""),
            (vessel_ids[1], "Synthetic example: corrosion observed at one battery terminal.", "fail", "Synthetic example: fixed panel prevented access."),
        ]
        for index, (vessel_id, deficiency, terminal_status, reason) in enumerate(records):
            checks = {key: "pass" for key, _ in CHECKS}
            checks["alternator"] = "not_applicable"
            checks["connections"] = terminal_status
            reasons = {}
            if reason:
                checks["fuses"] = "not_tested"
                reasons["fuses"] = reason
            conn.execute("""INSERT INTO inspections(
                vessel_id,inspected_at,technician,system_voltage,battery_chemistry,battery_bank,
                resting_voltage,charging_voltage,charging_current,ambient_temp,charger_info,
                test_conditions,checks_json,not_tested_reasons_json,deficiencies,corrective_action,notes,signoff,photos_json,created_at
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", (
                vessel_id, (date.today() - timedelta(days=index + 1)).isoformat(), "Demo Technician",
                "12 V", "AGM", "Demonstration house bank", "12.7", "14.2", "18", "18 °C",
                "Synthetic charger record", "Synthetic demonstration record — not a field measurement.",
                json.dumps(checks), json.dumps(reasons), deficiency, "", "Demonstration data only.",
                "Demo Technician", "[]", datetime.now().isoformat(timespec="seconds"),
            ))


init_db()
if DEMO_MODE:
    seed_demo()


def esc(value: Any) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def page(title: str, body: str) -> HTMLResponse:
    demo_notice = """<div class="demo-banner"><strong>Demonstration only.</strong> Synthetic records and temporary serverless storage. Data may be reset. Do not enter customer information.</div>""" if DEMO_MODE else ""
    return HTMLResponse(f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="theme-color" content="#0c2d4d"><link rel="icon" href="/static/favicon.svg" type="image/svg+xml"><title>{esc(title)} · ReadyGrid Marine</title>
<style>
:root{{--navy:#0c2d4d;--blue:#1389ed;--paper:#f2f6fa;--line:#dce5ed;--ink:#172b3a;--muted:#5b6f7f;--red:#a33b32;--green:#167451;--amber:#8a641b}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--paper);color:var(--ink);font:16px/1.55 "Trebuchet MS","Segoe UI",sans-serif}}a{{color:#076cb8}}a:focus-visible,button:focus-visible,input:focus-visible,select:focus-visible,textarea:focus-visible{{outline:3px solid #f3b63f;outline-offset:3px}}
.sidebar{{position:fixed;inset:0 auto 0 0;width:232px;background:linear-gradient(180deg,var(--navy),#071f38);color:#fff;padding:28px 18px;display:flex;flex-direction:column;z-index:10}}.brand{{display:flex;align-items:center;gap:11px;color:#fff;text-decoration:none;font-size:1.35rem;font-weight:800;line-height:1.15;padding:0 10px 28px}}.brand-mark{{display:grid;place-items:center;width:42px;height:42px;border-radius:13px;background:#1188e8;font-size:.85rem}}.nav{{display:grid;gap:7px}}.nav a{{color:#dce9f5;text-decoration:none;padding:12px 14px;border-radius:9px;min-height:44px}}.nav a:hover{{background:#ffffff12;color:#fff}}.nav a.active{{background:var(--blue);color:#fff;font-weight:700}}.sidebar-note{{margin-top:auto;border:1px solid #ffffff24;border-radius:10px;padding:14px;color:#d6e5f2;font-size:.86rem}}.sidebar-note strong{{display:block;color:#fff;margin-bottom:4px}}.sidebar-foot{{padding:22px 10px 0;color:#8fb2cd;font-size:.82rem;font-style:italic}}
.workspace{{margin-left:232px;min-height:100dvh}}.topbar{{min-height:72px;background:#fff;border-bottom:1px solid var(--line);display:flex;align-items:center;justify-content:space-between;gap:16px;padding:14px 30px}}.topbar-title{{font-weight:800;font-size:1.08rem;color:var(--navy)}}.workspace-label{{color:var(--muted);font-size:.88rem;text-align:right}}.mobile-brand,.mobile-nav{{display:none}}main{{max-width:1440px;margin:0 auto;padding:28px 30px 40px}}h1{{font-size:2rem;line-height:1.2;margin:0 0 9px;color:var(--navy)}}h2{{font-size:1.18rem;margin:0 0 14px;color:var(--navy)}}h3{{color:var(--navy)}}p{{margin:7px 0}}.muted{{color:var(--muted)}}.small{{font-size:.88rem}}
.demo-banner{{background:#fff4d6;border:1px solid #e5c56d;border-radius:10px;padding:12px 16px;margin-bottom:20px;color:#5c4510}}.hero{{display:grid;grid-template-columns:1.25fr .85fr;background:var(--navy);border-radius:16px;overflow:hidden;color:#fff;min-height:250px;box-shadow:0 12px 28px #0c2d4d1c}}.hero-copy{{padding:34px}}.hero h1{{color:#fff;font-size:2.15rem}}.hero p{{color:#d8e8f5;max-width:62ch}}.eyebrow{{font-size:.75rem;letter-spacing:.14em;text-transform:uppercase;color:#8fcfff;font-weight:800;margin-bottom:12px}}.hero-art{{background:linear-gradient(90deg,var(--navy) 0%,transparent 42%),url('/static/marine-hero.svg') center/cover no-repeat;min-height:250px}}.hero-note{{margin-top:22px;padding:13px 15px;border-left:3px solid #43c994;background:#ffffff0d;max-width:520px}}.hero-note strong{{display:block;color:#fff}}.hero-note span{{color:#c6d9e8;font-size:.9rem}}
.actions{{display:flex;gap:10px;flex-wrap:wrap;margin-top:18px}}button,.button{{display:inline-flex;align-items:center;justify-content:center;min-height:44px;border:0;border-radius:8px;background:var(--blue);color:#fff;padding:10px 17px;font:inherit;font-weight:750;text-decoration:none;cursor:pointer}}button:hover,.button:hover{{background:#0874cf}}.button.secondary{{background:#e6eef5;color:var(--navy)}}.button.secondary:hover{{background:#d6e4ef}}.button.light{{background:#fff;color:var(--navy)}}.button.light:hover{{background:#eaf4fb}}
.metric-grid{{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:16px;margin:20px 0}}.metric{{background:#fff;border:1px solid var(--line);border-radius:12px;padding:19px;box-shadow:0 3px 10px #10283f08}}.metric-value{{display:block;font-size:2rem;font-weight:850;color:var(--navy);line-height:1.1}}.metric-label{{display:block;color:var(--muted);margin-top:7px}}.metric-note{{display:block;color:#6c8191;font-size:.8rem;margin-top:6px}}
.card{{min-width:0;background:#fff;border:1px solid var(--line);border-radius:12px;padding:20px;margin:0 0 18px;box-shadow:0 3px 10px #10283f08}}.card-head{{display:flex;justify-content:space-between;align-items:center;gap:12px;margin-bottom:12px}}.card-head h2{{margin:0}}.content-grid{{display:grid;grid-template-columns:minmax(0,1.55fr) minmax(270px,.8fr);gap:18px}}.content-grid.equal{{grid-template-columns:repeat(2,minmax(0,1fr))}}.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:14px}}label{{display:block;font-weight:650;font-size:.92rem;margin:10px 0 5px}}input,select,textarea{{width:100%;min-height:44px;padding:10px 11px;border:1px solid #b9c7d1;border-radius:7px;background:#fff;font:inherit}}textarea{{min-height:86px;resize:vertical}}form .button,form button{{margin-top:14px;margin-right:6px}}
.table-wrap{{max-width:100%;overflow-x:auto}}table{{width:100%;border-collapse:collapse}}th,td{{padding:12px 10px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}}th{{color:var(--muted);font-size:.8rem;text-transform:uppercase;letter-spacing:.04em}}tbody tr:last-child td{{border-bottom:0}}td a{{text-decoration:none}}.empty{{color:var(--muted);padding:18px 0}}.pill{{display:inline-block;border-radius:999px;padding:4px 10px;font-size:.8rem;font-weight:750;white-space:nowrap}}.pill.recorded{{background:#dcf4e8;color:#136443}}.pill.review{{background:#fff0cf;color:#76500d}}.status{{font-weight:700}}.fail{{color:var(--red)}}.pass{{color:var(--green)}}.nt{{color:var(--amber)}}
.record-list{{list-style:none;padding:0;margin:0}}.record-list li{{padding:12px 0;border-bottom:1px solid var(--line)}}.record-list li:last-child{{border-bottom:0}}.record-list a{{font-weight:750;text-decoration:none}}.composition{{display:grid;gap:12px}}.composition-row{{display:flex;justify-content:space-between;gap:12px;padding-bottom:10px;border-bottom:1px solid var(--line)}}.composition-row:last-child{{border-bottom:0}}.count{{font-weight:850;color:var(--navy)}}.check{{display:grid;grid-template-columns:minmax(180px,1fr) minmax(150px,260px);gap:12px;align-items:center;padding:10px 0;border-bottom:1px solid #edf1f4}}.check input{{margin-top:8px}}.notice{{padding:12px 14px;background:#fff8e8;border:1px solid #ead9a8;border-radius:8px}}.row{{display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap}}footer{{max-width:1440px;margin:0 auto;padding:0 30px 30px;color:var(--muted);font-size:.83rem}}img{{max-width:100%}}
@media(max-width:1100px){{.metric-grid{{grid-template-columns:repeat(2,minmax(0,1fr))}}.content-grid,.content-grid.equal{{grid-template-columns:minmax(0,1fr)}}}}@media(max-width:900px){{.sidebar{{display:none}}.workspace{{margin-left:0}}.mobile-brand{{display:block;color:var(--navy);font-weight:850;text-decoration:none}}.topbar{{padding:12px 18px}}.topbar-title{{display:none}}.mobile-nav{{display:flex;gap:4px;overflow-x:auto;padding:8px 14px;background:var(--navy)}}.mobile-nav a{{color:#e3eef7;text-decoration:none;padding:9px 11px;white-space:nowrap;font-size:.88rem}}main{{padding:20px 18px 32px}}footer{{padding:0 18px 24px}}}}@media(max-width:560px){{.hero{{grid-template-columns:1fr}}.hero-copy{{padding:25px}}.hero h1{{font-size:1.75rem}}.hero-art{{display:none}}.metric-grid{{gap:10px}}.metric{{padding:15px}}.metric-value{{font-size:1.65rem}}.check{{grid-template-columns:1fr}}.workspace-label{{font-size:.76rem}}.card{{padding:16px}}}}
</style></head><body><div class="shell"><aside class="sidebar"><a class="brand" href="/"><span class="brand-mark">RG</span><span>ReadyGrid<br>Marine</span></a><nav class="nav" aria-label="Primary"><a class="active" href="/">Dashboard</a><a href="/#vessels">Vessels</a><a href="/#recent-inspections">Inspections</a><a href="/reports">Reports</a><a href="/#deficiency-notes">Deficiency notes</a></nav><div class="sidebar-note"><strong>{'Synthetic demo mode' if DEMO_MODE else 'Local prototype mode'}</strong>{'Temporary storage. No customer data.' if DEMO_MODE else 'No cloud sync or user accounts.'}</div><div class="sidebar-foot">Inspect. Document.<br>Keep the record honest.</div></aside>
<div class="workspace"><header class="topbar"><a class="mobile-brand" href="/">ReadyGrid Marine</a><span class="topbar-title">Professional marine electrical inspection records</span><span class="workspace-label">Technician workspace<br><strong>Evidence · 0.2.0</strong></span></header><nav class="mobile-nav" aria-label="Mobile"><a href="/">Dashboard</a><a href="/#vessels">Vessels</a><a href="/#recent-inspections">Inspections</a><a href="/reports">Reports</a><a href="/#deficiency-notes">Deficiencies</a></nav><main>{demo_notice}{body}</main><footer>ReadyGrid records observations and measurements. It does not certify vessel safety or replace manufacturer procedures, qualified judgment, or applicable standards.</footer></div></div></body></html>""")


def get_vessel(vessel_id: int) -> sqlite3.Row:
    with db() as conn:
        row = conn.execute("SELECT * FROM vessels WHERE id=?", (vessel_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "Vessel not found")
    return row


def inspection_record_state(inspection: sqlite3.Row) -> str:
    checks = json.loads(inspection["checks_json"])
    return "Review notes" if inspection["deficiencies"].strip() or "fail" in checks.values() else "Recorded"


@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    return FileResponse(BASE_DIR / "app" / "static" / "favicon.svg", media_type="image/svg+xml")


@app.get("/", response_class=HTMLResponse)
def home():
    with db() as conn:
        vessels = conn.execute("""
            SELECT v.*, COUNT(i.id) AS inspection_count,
                   MAX(i.inspected_at) AS last_inspection
            FROM vessels v LEFT JOIN inspections i ON i.vessel_id=v.id
            GROUP BY v.id ORDER BY v.name
        """).fetchall()
        inspections = conn.execute("""SELECT i.*,v.name AS vessel_name FROM inspections i
            JOIN vessels v ON v.id=i.vessel_id ORDER BY i.inspected_at DESC,i.id DESC""").fetchall()

    status_counts = {"pass": 0, "fail": 0, "not_tested": 0, "not_applicable": 0}
    for inspection in inspections:
        for status in json.loads(inspection["checks_json"]).values():
            if status in status_counts:
                status_counts[status] += 1
    deficiency_records = [i for i in inspections if i["deficiencies"].strip()]
    documented_vessels = sum(1 for v in vessels if v["inspection_count"])

    vessel_rows = "".join(
        f'<tr><td><a href="/vessels/{v["id"]}"><strong>{esc(v["name"])}</strong></a><br><span class="muted small">{esc(v["make_model"])}</span></td>'
        f'<td>{esc(v["location"]) or "—"}</td><td>{v["inspection_count"]}</td><td>{esc(v["last_inspection"]) or "—"}</td>'
        f'<td><a href="/vessels/{v["id"]}/inspections/new">Start</a></td></tr>'
        for v in vessels
    ) or '<tr><td colspan="5" class="empty">No vessels yet. Add the first vessel to begin.</td></tr>'

    recent_rows = "".join(
        f'<tr><td>{esc(i["inspected_at"])}</td><td><a href="/inspections/{i["id"]}">{esc(i["vessel_name"])}</a></td>'
        f'<td>{esc(i["battery_bank"]) or "Battery & charging"}</td><td><span class="pill {"review" if inspection_record_state(i) == "Review notes" else "recorded"}">{inspection_record_state(i)}</span></td>'
        f'<td><a href="/inspections/{i["id"]}/report">PDF</a></td></tr>'
        for i in inspections[:5]
    ) or '<tr><td colspan="5" class="empty">No inspections recorded yet.</td></tr>'

    deficiency_items = "".join(
        f'<li><a href="/inspections/{i["id"]}">{esc(i["vessel_name"])}</a><br><span class="muted small">{esc(i["deficiencies"])}</span></li>'
        for i in deficiency_records[:4]
    ) or '<li class="empty">No deficiency notes recorded.</li>'

    body = f"""<section class="hero"><div class="hero-copy"><div class="eyebrow">ReadyGrid Marine</div><h1>Marine inspection records</h1><p>A clear record of what was checked, what was measured, and what still needs attention.</p><div class="actions"><a class="button light" href="/inspections/new">Start inspection</a><a class="button" href="/vessels/new">Add vessel</a></div><div class="hero-note"><strong>Evidence over assumptions</strong><span>No readiness scores, safety certifications, or simulated cloud synchronization.</span></div></div><div class="hero-art" role="img" aria-label="Motor vessel on the water"></div></section>
<section class="metric-grid" aria-label="Record totals"><div class="metric"><span class="metric-value">{len(vessels)}</span><span class="metric-label">Vessel records</span><span class="metric-note">{documented_vessels} with inspection history</span></div><div class="metric"><span class="metric-value">{len(inspections)}</span><span class="metric-label">Inspection records</span><span class="metric-note">Battery and charging workflow</span></div><div class="metric"><span class="metric-value">{len(deficiency_records)}</span><span class="metric-label">Deficiency-note records</span><span class="metric-note">Notes only, not workflow status</span></div><div class="metric"><span class="metric-value">{len(inspections)}</span><span class="metric-label">PDF reports available</span><span class="metric-note">Generated from current records</span></div></section>
<div class="content-grid"><section class="card" id="vessels"><div class="card-head"><h2>Vessels</h2><a href="/vessels/new">Add vessel</a></div><div class="table-wrap"><table><thead><tr><th>Vessel</th><th>Location</th><th>Inspections</th><th>Last inspection</th><th>Action</th></tr></thead><tbody>{vessel_rows}</tbody></table></div></section><section class="card"><div class="card-head"><h2>Record composition</h2></div><div class="composition"><div class="composition-row"><span>Checks recorded as Pass</span><span class="count">{status_counts['pass']}</span></div><div class="composition-row"><span>Deficiency check results</span><span class="count">{status_counts['fail']}</span></div><div class="composition-row"><span>Not tested, with explanations</span><span class="count">{status_counts['not_tested']}</span></div><div class="composition-row"><span>Not applicable</span><span class="count">{status_counts['not_applicable']}</span></div></div><p class="muted small">These are entered inspection results, not a vessel health score.</p></section></div>
<section class="card" id="recent-inspections"><div class="card-head"><h2>Recent inspections</h2><a href="/reports">View reports</a></div><div class="table-wrap"><table><thead><tr><th>Date</th><th>Vessel</th><th>Equipment</th><th>Record</th><th>Report</th></tr></thead><tbody>{recent_rows}</tbody></table></div></section>
<div class="content-grid equal"><section class="card" id="deficiency-notes"><div class="card-head"><h2>Deficiency notes</h2></div><ul class="record-list">{deficiency_items}</ul></section><section class="card"><div class="card-head"><h2>Evidence-backed reports</h2></div><p>Generate a dated PDF containing recorded measurements, test conditions, check explanations, photographs, deficiencies, and limitations.</p><p class="muted small">Reports are generated on demand. Immutable issued versions are not yet implemented.</p></section></div>"""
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
    <div class="card"><h2>Inspection history</h2><div class="table-wrap"><table><thead><tr><th>Date</th><th>Technician</th><th>Battery bank</th><th>Resting voltage</th><th>Report</th></tr></thead><tbody>{rows}</tbody></table></div></div>"""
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
    validated_photos = []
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
        validated_photos.append((suffix, data))

    # Write nothing until every upload has passed validation. Clean up on any later failure.
    saved_photos = []
    try:
        for suffix, data in validated_photos:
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
    except Exception:
        for filename in saved_photos:
            (UPLOAD_DIR / filename).unlink(missing_ok=True)
        raise
    return RedirectResponse(f"/inspections/{inspection_id}", status_code=303)


@app.get("/inspections/new", response_class=HTMLResponse)
def choose_inspection_vessel():
    with db() as conn:
        vessels = conn.execute("SELECT * FROM vessels ORDER BY name").fetchall()
    items = "".join(
        f'<li><a href="/vessels/{v["id"]}/inspections/new">{esc(v["name"])}</a><br><span class="muted small">{esc(v["make_model"])} · {esc(v["location"])}</span></li>'
        for v in vessels
    )
    if not items:
        body = """<h1>Start an inspection</h1><div class="card"><p class="empty">Add a vessel before starting an inspection.</p><a class="button" href="/vessels/new">Add vessel</a></div>"""
    else:
        body = f"""<p><a href="/">← Dashboard</a></p><h1>Choose a vessel</h1><p class="muted">Start a battery and charging-system inspection record.</p><div class="card"><ul class="record-list">{items}</ul></div>"""
    return page("Start inspection", body)


@app.get("/reports", response_class=HTMLResponse)
def reports_index():
    with db() as conn:
        inspections = conn.execute("""SELECT i.*,v.name AS vessel_name FROM inspections i
            JOIN vessels v ON v.id=i.vessel_id ORDER BY i.inspected_at DESC,i.id DESC""").fetchall()
    rows = "".join(
        f'<tr><td>{esc(i["inspected_at"])}</td><td>{esc(i["vessel_name"])}</td><td>{esc(i["technician"])}</td><td>{inspection_record_state(i)}</td><td><a href="/inspections/{i["id"]}/report">Download PDF</a></td></tr>'
        for i in inspections
    ) or '<tr><td colspan="5" class="empty">No reports available yet.</td></tr>'
    body = f"""<p><a href="/">← Dashboard</a></p><h1>Inspection reports</h1><p class="muted">PDFs are generated from the current inspection record. Issued immutable versions are not yet implemented.</p><div class="card"><div class="table-wrap"><table><thead><tr><th>Date</th><th>Vessel</th><th>Technician</th><th>Record</th><th>Report</th></tr></thead><tbody>{rows}</tbody></table></div></div>"""
    return page("Reports", body)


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
