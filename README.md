# ReadyGrid Marine

A mobile-first marine electrical inspection record system. The first workflow documents battery-bank and charging-system inspections, including measured values, test conditions, visual checks, deficiencies, photographs, technician sign-off, and a customer-facing PDF report.

**Current status:** early MVP (0.2.0). This is a working prototype, not a certified inspection standard or production-hardened SaaS.

## Features

- Create vessel records with owner, make/model, HIN, and location.
- Record battery chemistry, nominal system voltage, resting voltage, charging voltage/current, ambient temperature, and charger/alternator information.
- Record test conditions and method so readings have context.
- Mark each inspection item as Pass, Deficiency, Not tested, or Not applicable.
- Record deficiency notes, corrective-action notes, and technician sign-off. Individual deficiency assignment, status history, and verification events are not implemented yet.
- Require an explanation for each check marked Not tested.
- Validate entered voltage and current values as finite numbers without applying pass/fail thresholds.
- Reject photo files whose extension and basic file signature do not match, with explicit upload errors.
- Attach JPG, PNG, or WebP evidence photos (8 MB maximum per photo).
- Generate a PDF inspection report with measurements, check statuses, photos, and limitations.
- Store data locally in SQLite. Uploaded photos are stored in the data directory.
- Dashboard artwork and real record counts, with no readiness score, simulated synchronization, or unsupported fleet-health claims.
- Validate all uploads before writing evidence files and clean up files if persistence fails.

## Run locally

Python 3.10+ is recommended.

```bash
python -m venv .venv
source .venv/bin/activate       # Windows: .venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Open http://127.0.0.1:8000.

## Data storage

By default, the database and uploads are stored in `./data/`:

- `data/readygrid.sqlite3`
- `data/uploads/`

Set `READYGRID_DATA_DIR` to move them elsewhere:

```bash
READYGRID_DATA_DIR=/path/to/readygrid-data uvicorn app.main:app
```

Back up the entire data directory. Do not commit real customer, vessel, HIN, or photographic data to Git.

## Demonstration deployment

Vercel detects `app.main:app` through `pyproject.toml`. When the `VERCEL` environment variable is present, the application automatically:

- Uses `/tmp/readygrid-marine-demo` for SQLite and uploads.
- Seeds unmistakably synthetic demonstration vessels and inspections.
- Displays a warning that data may be reset and customer information must not be entered.

**Serverless storage is temporary and is not shared reliably across instances.** This deployment is suitable only for a visual and workflow demonstration. It is not durable storage, authentication, offline synchronization, or a customer-data pilot.

For an authenticated Vercel account, deploy with `vercel deploy` for a preview and `vercel deploy --prod` only after reviewing the preview. A temporary unclaimed demonstration can be created with `vercel deploy --temporary` using the current Vercel CLI.

## Run tests

```bash
pip install -r requirements-dev.txt
pytest
```

## Important limitations before real customer use

- No user accounts, roles, encryption-at-rest layer, cloud sync, or multi-tenant separation yet.
- No offline synchronization yet. The app currently runs as a local web application and requires the server to be reachable.
- No automatic diagnostic conclusions or manufacturer-specific pass/fail thresholds.
- The current photo upload validation is basic. A production deployment needs stronger content inspection, upload quotas, access controls, and secure storage.
- PDF reports are records of technician-entered observations, not safety certificates.

Never infer a battery's condition from one voltage reading alone. Record the instrument, test method, load/charge state, temperature, and relevant manufacturer procedure in the test conditions.

## Initial product boundary

ReadyGrid starts with one job: create a traceable, evidence-backed battery and charging inspection record. Scheduling, invoicing, broad work orders, IoT monitoring, predictive AI, and other equipment categories are intentionally outside this first release.
