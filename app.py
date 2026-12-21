import os, json, uuid, threading, re, base64, mimetypes
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from functools import wraps
from flask import Flask, render_template, request, redirect, url_for, session, flash, send_file, abort, jsonify
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
from currency import (
    CURRENCIES,
    normalize_currency,
    get_currency_info,
    get_currency_symbol,
    get_currency_decimals,
    money as currency_money,
    format_currency,
)

BASE = Path(__file__).resolve().parent
DATA = BASE / "data"
UPLOADS = BASE / "static" / "uploads"
EXPORTS = DATA / "exports"
for p in [DATA, UPLOADS, EXPORTS / "pdf", EXPORTS / "png", DATA / "backups"]:
    p.mkdir(parents=True, exist_ok=True)

app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY", "CHANGE-ME-before-production-" + uuid.uuid4().hex)
app.config["MAX_CONTENT_LENGTH"] = 8 * 1024 * 1024
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = os.environ.get("COOKIE_SECURE", "0") == "1"

lock = threading.RLock()
INVOICE_FILE = DATA / "invoices.json"
CUSTOMER_FILE = DATA / "customers.json"
SETTINGS_FILE = DATA / "settings.json"
USERS_FILE = DATA / "users.json"

DEFAULT_SETTINGS = {
    "company_name": "AIVONTRAA AUTOMATION PRIVATE LIMITED",
    "company_short": "AIVONTRAA",
    "address": "SYNO.205 Nadergul, Turkayamjal, K.V.Rangareddy- 501510, Telangana",
    "phone": "+91 7893772246",
    "email": "contact@aivontraa.com",
    "website": "www.aivontraa.com",
    "gst_enabled": True,
    "gstin": "",
    "state": "Telangana",
    "state_code": "36",
    "currency": "INR",
    "invoice_prefix": "AIV",
    "next_number": 1,
    "default_tax_rate": 18,
    "tax_mode": "intra",
    "account_holder": "",
    "account_number": "",
    "ifsc": "",
    "upi_id": "",
    "payment_due_days": 7,
    "terms": [
        "Payment terms are as mutually agreed between the company and the customer.",
        "Work or delivery will proceed according to the agreed project scope.",
        "Please mention the invoice number when making payment."
    ],
    "logo": "aivontraa_logo.jpg",
    "qr_image": "",
    "signature": "",
    "footer_note": "Thank you for your business."
}

def read_json(path, default):
    with lock:
        if not path.exists():
            write_json(path, default)
            return default
        try:
            with path.open("r", encoding="utf-8") as f:
                return json.load(f)
        except (json.JSONDecodeError, OSError):
            backup = path.with_suffix(path.suffix + ".corrupt")
            try:
                path.replace(backup)
            except OSError:
                pass
            write_json(path, default)
            return default

def write_json(path, data):
    with lock:
        tmp = path.with_suffix(path.suffix + ".tmp")
        with tmp.open("w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        tmp.replace(path)

def settings():
    saved = read_json(SETTINGS_FILE, DEFAULT_SETTINGS.copy())
    merged = DEFAULT_SETTINGS.copy()
    merged.update(saved)
    return merged

def ensure_admin():
    users = read_json(USERS_FILE, [])
    if not users:
        username = os.environ.get("ADMIN_USERNAME", "admin")
        password = os.environ.get("ADMIN_PASSWORD", "ChangeThisPassword123!")
        users = [{"username": username, "password_hash": generate_password_hash(password)}]
        write_json(USERS_FILE, users)
        print(f"[AIVONTRAA] First admin created: {username}. Set ADMIN_USERNAME and ADMIN_PASSWORD before deployment.")
ensure_admin()

def login_required(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        if not session.get("username"):
            return redirect(url_for("login", next=request.path))
        return fn(*args, **kwargs)
    return wrapped

def money(value, currency_code="INR"):
    return currency_money(value, currency_code)

def fmt(value, currency_code="INR"):
    decimals = get_currency_decimals(currency_code)
    return f"{money(value, currency_code):,.{decimals}f}"

def safe_export_name(number):
    return re.sub(r"[^A-Za-z0-9._-]", "_", str(number or "invoice")).strip("._") or "invoice"

def export_asset_uris(cfg):
    """Build inline data URIs for uploaded images so PDF/PNG exports are self-contained."""
    uris = {}
    uploads_root = UPLOADS.resolve()
    for key in ("logo", "qr_image", "signature"):
        filename = str(cfg.get(key) or "").strip()
        if not filename:
            continue
        candidate = (uploads_root / Path(filename).name).resolve()
        if candidate.parent != uploads_root or not candidate.is_file():
            continue
        mime, _ = mimetypes.guess_type(candidate.name)
        if not mime:
            mime = "image/png"
        encoded = base64.b64encode(candidate.read_bytes()).decode("ascii")
        uris[key] = f"data:{mime};base64,{encoded}"
    return uris

def delete_export_files(inv_number):
    """Remove generated PDF and PNG export files for a deleted invoice."""
    safe_name = safe_export_name(inv_number)
    for folder, ext in ((EXPORTS / "pdf", ".pdf"), (EXPORTS / "png", ".png")):
        root = folder.resolve()
        target = (root / f"{safe_name}{ext}").resolve()
        if target.parent == root and target.is_file():
            try:
                target.unlink()
            except OSError:
                app.logger.warning("Could not delete export file: %s", target)

def make_invoice_number(cfg):
    year = date.today().year
    return f'{cfg.get("invoice_prefix", "AIV")}-{year}-{int(cfg.get("next_number", 1)):04d}'

def calculate_invoice(payload, cfg):
    currency = normalize_currency(payload.get("currency") or cfg.get("currency", "INR"))
    decimals = get_currency_decimals(currency)
    gst_on = bool(payload.get("gst_enabled")) and bool(cfg.get("gst_enabled"))
    gst_rate = currency_money(payload.get("gst_rate", cfg.get("default_tax_rate", 18)), "INR") if gst_on else Decimal("0")
    tax_mode = payload.get("tax_mode", cfg.get("tax_mode", "intra"))
    zero = money(0, currency)
    items = []
    subtotal = zero
    discount_total = zero
    for raw in payload.get("items", []):
        desc = str(raw.get("description", "")).strip()[:200]
        if not desc:
            continue
        try:
            qty = Decimal(str(raw.get("quantity", 1)))
            price = money(raw.get("unit_price", 0), currency)
            discount_pct = min(max(Decimal(str(raw.get("discount_percent", 0))), Decimal("0")), Decimal("100"))
        except Exception:
            raise ValueError("Invalid quantity, price or discount.")
        if qty <= 0 or price < 0:
            raise ValueError("Quantity must be positive and price cannot be negative.")
        gross = money(qty * price, currency)
        discount = money(gross * discount_pct / Decimal("100"), currency)
        taxable = money(gross - discount, currency)
        subtotal = money(subtotal + gross, currency)
        discount_total = money(discount_total + discount, currency)
        items.append({
            "description": desc,
            "hsn_sac": str(raw.get("hsn_sac", "")).strip()[:30],
            "quantity": float(qty),
            "unit_price": float(price),
            "discount_percent": float(discount_pct),
            "gross": float(gross),
            "discount": float(discount),
            "taxable": float(taxable),
            "line_total": float(taxable)
        })
    if not items:
        raise ValueError("Add at least one invoice item.")
    taxable_total = money(subtotal - discount_total, currency)
    tax_total = money(taxable_total * gst_rate / Decimal("100"), currency) if gst_on else zero
    if gst_on and tax_mode == "intra":
        cgst = money(tax_total / Decimal("2"), currency)
        sgst = money(tax_total - cgst, currency)
        igst = zero
    elif gst_on and tax_mode == "inter":
        cgst = zero
        sgst = zero
        igst = tax_total
    else:
        cgst = zero
        sgst = zero
        igst = zero
    grand_total = money(taxable_total + tax_total, currency)
    return {
        "currency": currency,
        "currency_symbol": get_currency_symbol(currency),
        "currency_decimals": decimals,
        "gst_enabled": gst_on,
        "gst_rate": float(gst_rate),
        "tax_mode": tax_mode,
        "items": items,
        "subtotal": float(subtotal),
        "discount_total": float(discount_total),
        "taxable_total": float(taxable_total),
        "tax_total": float(tax_total),
        "cgst": float(cgst),
        "sgst": float(sgst),
        "igst": float(igst),
        "grand_total": float(grand_total)
    }

def safe_upload(field, prefix):
    f = request.files.get(field)
    if not f or not f.filename:
        return None
    ext = Path(secure_filename(f.filename)).suffix.lower()
    allowed = {".png", ".jpg", ".jpeg", ".webp"}
    if ext not in allowed:
        raise ValueError("Upload PNG, JPG or WEBP images only.")
    name = f"{prefix}_{uuid.uuid4().hex[:12]}{ext}"
    f.save(UPLOADS / name)
    return name

@app.template_filter("money")
def money_filter(value, currency_code="INR"):
    return fmt(value, currency_code)

@app.template_filter("currency")
def currency_filter(value, currency_code="INR"):
    return format_currency(value, currency_code)

@app.template_filter("currency_symbol")
def currency_symbol_filter(currency_code):
    return get_currency_symbol(currency_code)

@app.context_processor
def inject_globals():
    return {
        "currencies": CURRENCIES,
        "currency_info": get_currency_info,
        "document_heading": "INVOICE",
    }

@app.route("/")
def home():
    return redirect(url_for("dashboard") if session.get("username") else url_for("login"))

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        users = read_json(USERS_FILE, [])
        user = next((u for u in users if u["username"] == username), None)
        if user and check_password_hash(user["password_hash"], password):
            session.clear()
            session["username"] = username
            return redirect(request.args.get("next") or url_for("dashboard"))
        flash("Incorrect username or password.", "error")
    return render_template("login.html")

@app.route("/logout", methods=["POST"])
@login_required
def logout():
    session.clear()
    return redirect(url_for("login"))

@app.route("/dashboard")
@login_required
def dashboard():
    invoices = read_json(INVOICE_FILE, [])
    invoices = sorted(invoices, key=lambda x: x.get("created_at", ""), reverse=True)
    # Aggregate dashboard totals separately per ISO currency code (never mix currencies)
    totals_by_currency = {}
    for inv in invoices:
        code = normalize_currency(inv.get("currency", "INR"))
        totals_by_currency[code] = money(totals_by_currency.get(code, Decimal("0")) + money(inv.get("grand_total", 0), code), code)
    currency_totals = [
        {"code": code, "symbol": get_currency_symbol(code), "formatted": format_currency(total, code)}
        for code, total in totals_by_currency.items()
    ]
    return render_template("dashboard.html", invoices=invoices[:100], total=len(invoices),
                           issued=sum(1 for x in invoices if x.get("status") == "Issued"),
                           currency_totals=currency_totals,
                           cfg=settings())

@app.route("/invoice/new", methods=["GET", "POST"])
@login_required
def new_invoice():
    cfg = settings()
    if request.method == "POST":
        try:
            payload = request.get_json(force=True)
            with lock:
                cfg = settings()
                number = make_invoice_number(cfg)
                calculated = calculate_invoice(payload, cfg)
                inv_date = payload.get("invoice_date") or date.today().isoformat()
                customer = {
                    "name": str(payload.get("customer_name", "")).strip()[:160],
                    "phone": str(payload.get("customer_phone", "")).strip()[:40],
                    "email": str(payload.get("customer_email", "")).strip()[:160],
                    "address": str(payload.get("customer_address", "")).strip()[:1000],
                    "gstin": str(payload.get("customer_gstin", "")).strip()[:30],
                    "state": str(payload.get("customer_state", "")).strip()[:100],
                    "state_code": str(payload.get("customer_state_code", "")).strip()[:5]
                }
                if not customer["name"]:
                    raise ValueError("Customer name is required.")
                snapshot = {k: cfg.get(k) for k in DEFAULT_SETTINGS.keys()}
                invoice = {
                    "id": uuid.uuid4().hex,
                    "number": number,
                    "invoice_type": payload.get("invoice_type", "Tax Invoice"),
                    "invoice_date": inv_date,
                    "due_date": payload.get("due_date", ""),
                    "customer": customer,
                    "notes": str(payload.get("notes", "")).strip()[:1000],
                    "status": "Issued",
                    "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "company_snapshot": snapshot,
                    **calculated
                }
                all_invoices = read_json(INVOICE_FILE, [])
                all_invoices.append(invoice)
                write_json(INVOICE_FILE, all_invoices)
                cfg["next_number"] = int(cfg.get("next_number", 1)) + 1
                write_json(SETTINGS_FILE, cfg)
            return jsonify({"ok": True, "id": invoice["id"], "number": number,
                            "view_url": url_for("view_invoice", invoice_id=invoice["id"])})
        except ValueError as e:
            return jsonify({"ok": False, "error": str(e)}), 400
        except Exception:
            app.logger.exception("Invoice creation failed")
            return jsonify({"ok": False, "error": "Could not save invoice. Check server logs."}), 500
    return render_template("create_invoice.html", cfg=cfg, today=date.today().isoformat())

def get_invoice(invoice_id):
    invoices = read_json(INVOICE_FILE, [])
    return next((x for x in invoices if x.get("id") == invoice_id), None)

@app.route("/invoice/<invoice_id>")
@login_required
def view_invoice(invoice_id):
    inv = get_invoice(invoice_id)
    if not inv:
        abort(404)
    return render_template("invoice.html", inv=inv, cfg=inv.get("company_snapshot", settings()))

@app.route("/invoice/<invoice_id>/delete", methods=["POST"])
@login_required
def delete_invoice(invoice_id):
    with lock:
        invoices = read_json(INVOICE_FILE, [])
        target = next((x for x in invoices if x.get("id") == invoice_id), None)
        if not target:
            flash("Invoice not found.", "error")
            return redirect(url_for("dashboard"))
        remaining = [x for x in invoices if x.get("id") != invoice_id]
        write_json(INVOICE_FILE, remaining)
        delete_export_files(target.get("number", ""))
    flash(f'Invoice {target.get("number", "")} was permanently deleted.', "success")
    return redirect(url_for("dashboard"))

@app.route("/invoice/<invoice_id>/pdf")
@login_required
def download_pdf(invoice_id):
    inv = get_invoice(invoice_id)
    if not inv:
        abort(404)
    try:
        from playwright.sync_api import sync_playwright
        inv_cfg = inv.get("company_snapshot", settings())
        html = render_template("print_invoice.html", inv=inv, cfg=inv_cfg, asset_uris=export_asset_uris(inv_cfg))
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True, args=["--no-sandbox"])
            page = browser.new_page()
            page.set_content(html, wait_until="networkidle")
            pdf = page.pdf(format="A4", print_background=True, prefer_css_page_size=True)
            browser.close()
        out = EXPORTS / "pdf" / f'{safe_export_name(inv["number"])}.pdf'
        out.write_bytes(pdf)
        return send_file(out, as_attachment=True, download_name=f'{safe_export_name(inv["number"])}.pdf', mimetype="application/pdf")
    except Exception:
        app.logger.exception("PDF export failed")
        flash("PDF export failed. Confirm Playwright Chromium is installed on the server.", "error")
        return redirect(url_for("view_invoice", invoice_id=invoice_id))

@app.route("/invoice/<invoice_id>/png")
@login_required
def download_png(invoice_id):
    inv = get_invoice(invoice_id)
    if not inv:
        abort(404)
    try:
        from playwright.sync_api import sync_playwright
        inv_cfg = inv.get("company_snapshot", settings())
        html = render_template("print_invoice.html", inv=inv, cfg=inv_cfg, asset_uris=export_asset_uris(inv_cfg))
        out = EXPORTS / "png" / f'{safe_export_name(inv["number"])}.png'
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True, args=["--no-sandbox"])
            page = browser.new_page(viewport={"width": 1240, "height": 1754}, device_scale_factor=2)
            page.set_content(html, wait_until="networkidle")
            page.locator(".invoice-page").screenshot(path=str(out))
            browser.close()
        return send_file(out, as_attachment=True, download_name=f'{safe_export_name(inv["number"])}.png', mimetype="image/png")
    except Exception:
        app.logger.exception("PNG export failed")
        flash("PNG export failed. Confirm Playwright Chromium is installed on the server.", "error")
        return redirect(url_for("view_invoice", invoice_id=invoice_id))

@app.route("/settings", methods=["GET", "POST"])
@login_required
def admin_settings():
    cfg = settings()
    if request.method == "POST":
        try:
            for key in ["company_name", "company_short", "address", "phone", "email", "website",
                        "gstin", "state", "state_code", "invoice_prefix", "account_holder",
                        "account_number", "ifsc", "upi_id", "footer_note"]:
                cfg[key] = request.form.get(key, "").strip()
            cfg["gst_enabled"] = request.form.get("gst_enabled") == "on"
            cfg["tax_mode"] = request.form.get("tax_mode", "intra")
            cfg["currency"] = normalize_currency(request.form.get("currency", cfg.get("currency", "INR")))
            cfg["default_tax_rate"] = float(request.form.get("default_tax_rate", 18))
            cfg["payment_due_days"] = int(request.form.get("payment_due_days", 7))
            cfg["invoice_prefix"] = re.sub(r"[^A-Za-z0-9-]", "", cfg["invoice_prefix"])[:12] or "AIV"
            terms = [x.strip() for x in request.form.get("terms", "").splitlines() if x.strip()]
            cfg["terms"] = terms[:30]
            for field, key in [("logo_file", "logo"), ("qr_file", "qr_image"), ("signature_file", "signature")]:
                uploaded = safe_upload(field, key)
                if uploaded:
                    cfg[key] = uploaded
            write_json(SETTINGS_FILE, cfg)
            flash("Settings saved successfully.", "success")
            return redirect(url_for("admin_settings"))
        except Exception as e:
            flash(str(e), "error")
    return render_template("settings.html", cfg=cfg)

@app.route("/health")
def health():
    return jsonify({"status": "ok"})

@app.errorhandler(413)
def too_large(_):
    return "Upload too large. Maximum upload size is 8 MB.", 413

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)), debug=False)
