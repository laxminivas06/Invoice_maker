# AIVONTRAA Invoice Generator

A small HTML/CSS/JavaScript + Python Flask invoice application with JSON persistence, admin login, GST configuration, saved invoice history, and PDF/PNG export.

## Features
- Admin login using a hashed password.
- Tax Invoice, Basic Invoice and Proforma Invoice types.
- GST toggle, GSTIN, CGST/SGST or IGST display.
- INR, USD, EUR and GBP display currencies.
- Multiple line items, HSN/SAC, quantity, unit price and discount.
- Automatic subtotal, tax and grand total calculations.
- Admin-editable company profile, logo, bank details, UPI, QR image, signature and terms.
- Invoice data saved in `data/invoices.json`; previous invoices keep a company-settings snapshot.
- A4 PDF and PNG exports.
- Responsive admin interface.

## Local setup
Use Python 3.10+.

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
source .venv/bin/activate
pip install -r requirements.txt
playwright install chromium
```

Set environment variables before first run. The first launch creates the admin account in `data/users.json`.

```bash
export FLASK_SECRET_KEY="replace-with-a-long-random-secret"
export ADMIN_USERNAME="your-admin-user"
export ADMIN_PASSWORD="a-unique-strong-password"
python app.py
```

Open `http://127.0.0.1:5000`.

**Important:** Change the default credentials before exposing the app to the internet. Do not commit `.env` or production secrets to source control.

## Server deployment
This project includes a `Procfile` for a Python hosting platform. Configure:
- `FLASK_SECRET_KEY` — long random secret.
- `ADMIN_USERNAME` — initial administrator username.
- `ADMIN_PASSWORD` — strong initial password.
- `COOKIE_SECURE=1` when served over HTTPS.
- `PORT` — supplied by the host.

Build command:
```bash
pip install -r requirements.txt && playwright install chromium
```
Start command:
```bash
gunicorn app:app --workers 1 --threads 4 --timeout 120
```

Install the Playwright browser's Linux system dependencies on the host if the platform does not provide them. Persistent disk storage is required for `data/` and `static/uploads/`; ephemeral server filesystems will lose JSON records and uploaded assets on redeploy/restart. Back up both folders regularly.

## JSON storage
- `data/settings.json`: company and invoice defaults.
- `data/users.json`: admin username and password hash.
- `data/invoices.json`: saved invoice records and company snapshot.
- `data/customers.json`: reserved for future customer directory use.
- `data/exports/`: generated PDF and PNG files.

The app uses atomic file replacement for JSON writes. For a multi-instance/high-concurrency production deployment, move from JSON files to SQLite/PostgreSQL or add a shared locking/storage layer. This JSON implementation is intended for a small single-instance deployment.

## GST note
GST settings and arithmetic are configurable. The application does not determine legal GST applicability, place of supply, HSN/SAC rates, reverse charge, e-invoicing or other statutory requirements. Verify tax treatment and invoice particulars with your accountant before issuing a tax invoice.

## First-run safety
If `data/users.json` already exists, changing `ADMIN_PASSWORD` will not automatically reset that user's password. Back up the data directory before maintenance. The initial default is `admin` / `ChangeThisPassword123!` only if no environment variables are set; never deploy with these defaults.
