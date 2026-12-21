import os, sys, json, uuid, threading, re, base64, mimetypes, io
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from functools import wraps

BASE = Path(__file__).resolve().parent
if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))

try:
    import config
except ImportError:
    class _EnvConfig:
        FLASK_SECRET_KEY = os.environ.get("FLASK_SECRET_KEY") or ("CHANGE-ME-before-production-" + uuid.uuid4().hex)
        GOOGLE_CLIENT_ID = os.environ.get("GOOGLE_CLIENT_ID", "")
        GOOGLE_CLIENT_SECRET = os.environ.get("GOOGLE_CLIENT_SECRET", "")
        ADMIN_LOCAL_LOGIN = os.environ.get("ADMIN_LOCAL_LOGIN", "0") == "1"
        COOKIE_SECURE = os.environ.get("COOKIE_SECURE", "0") == "1"
        PORT = int(os.environ.get("PORT", 5000))
    config = _EnvConfig()

from flask import (
    Flask, render_template, request, redirect, url_for,
    session, flash, send_file, abort, jsonify, g,
)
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
from rbac import (
    RBACStore,
    VALID_ROLES,
    normalize_email,
    normalize_role,
    has_permission,
    can_view_invoice,
    can_edit_invoice,
    can_download_invoice,
    utc_now,
)
from exporter import generate_pdf_bytes, generate_png_bytes

DATA = BASE / "data"
UPLOADS = BASE / "static" / "uploads"
EXPORTS = DATA / "exports"
for p in [DATA, UPLOADS, DATA / "backups"]:
    p.mkdir(parents=True, exist_ok=True)

app = Flask(__name__)
app.secret_key = config.FLASK_SECRET_KEY
app.config["MAX_CONTENT_LENGTH"] = 8 * 1024 * 1024
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = config.COOKIE_SECURE

lock = threading.RLock()
INVOICE_FILE = DATA / "invoices.json"
CUSTOMER_FILE = DATA / "customers.json"
SETTINGS_FILE = DATA / "settings.json"
USERS_FILE = DATA / "users.json"

rbac = RBACStore(DATA, lock=lock)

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


def google_client_id():
    return config.GOOGLE_CLIENT_ID.strip()


def local_admin_login_enabled():
    return config.ADMIN_LOCAL_LOGIN


def client_ip():
    forwarded = request.headers.get("X-Forwarded-For", "")
    if forwarded:
        return forwarded.split(",")[0].strip()[:64]
    return (request.remote_addr or "")[:64]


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


# ---------- Authentication & RBAC Guards ----------
def _is_api_request():
    return request.path.startswith("/api/") or request.is_json


def get_current_user():
    """Resolve and verify the active user against the backend user store on every request."""
    if hasattr(g, "_current_user"):
        return g._current_user

    provider = session.get("auth_provider")
    user_ctx = None

    if provider == "google":
        email = normalize_email(session.get("user_email"))
        rec = rbac.get_user(email) if email else None
        if rec and rec.get("active", False):
            user_ctx = {
                "email": rec["email"],
                "role": rec["role"],
                "display_name": rec.get("display_name") or rec["email"],
                "picture": rec.get("picture", ""),
                "permissions": rec["permissions"],
                "auth_provider": "google",
            }
            # Keep session role synchronized with database
            session["user_role"] = rec["role"]
        else:
            session.clear()
    elif provider == "local" or (not provider and session.get("username")):
        if local_admin_login_enabled():
            username = session.get("username") or session.get("user_email")
            local_users = read_json(USERS_FILE, [])
            if any(u.get("username") == username for u in local_users):
                user_ctx = {
                    "email": username,
                    "role": "ADMIN",
                    "display_name": username,
                    "picture": "",
                    "permissions": {
                        "can_create_invoice": True,
                        "can_view_own_invoices": True,
                        "can_view_all_invoices": True,
                        "can_edit_own_pending": True,
                        "can_download_exports": True,
                    },
                    "auth_provider": "local",
                }
            else:
                session.clear()
        else:
            session.clear()

    g._current_user = user_ctx
    return user_ctx


def login_required(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        user = get_current_user()
        if not user:
            if _is_api_request():
                return jsonify({"ok": False, "error": "Authentication required."}), 401
            return redirect(url_for("login", next=request.path))
        return fn(*args, **kwargs)
    return wrapped


def admin_required(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        user = get_current_user()
        if not user:
            if _is_api_request():
                return jsonify({"ok": False, "error": "Authentication required."}), 401
            return redirect(url_for("login", next=request.path))
        if user.get("role") != "ADMIN":
            rbac.log_event(
                action="ACCESS_DENIED",
                actor_email=user.get("email", ""),
                actor_role=user.get("role", ""),
                target_email=request.path,
                details=f"Non-admin attempted to access protected endpoint {request.method} {request.path}.",
                ip_address=client_ip(),
            )
            if _is_api_request():
                return jsonify({"ok": False, "error": "Administrator privileges required."}), 403
            flash("Administrator privileges are required to access that page.", "error")
            return redirect(url_for("dashboard"))
        return fn(*args, **kwargs)
    return wrapped


def verify_google_id_token(token):
    """Verify a Google Identity Services ID token on the backend."""
    cid = google_client_id()
    if not cid:
        raise RuntimeError("GOOGLE_CLIENT_ID is not configured on the server.")
    from google.oauth2 import id_token
    from google.auth.transport import requests as google_requests
    payload = id_token.verify_oauth2_token(token, google_requests.Request(), cid)
    if not payload.get("email_verified"):
        raise ValueError("Google account email is not verified.")
    return payload


def _enrich_invoice(inv):
    """Ensure legacy invoices carry consistent workflow defaults without mutating storage."""
    if not inv:
        return None
    copy = dict(inv)
    copy.setdefault("approval_status", "Approved")
    copy.setdefault("deleted", False)
    copy.setdefault("created_by", "legacy:admin")
    copy.setdefault("created_by_role", "ADMIN")
    return copy


# ---------- Currency & Export Helpers ----------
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


def extract_sequence_number(inv_number, prefix=None, year=None):
    """Extract the trailing integer sequence from an invoice number like AIV-2026-0001."""
    raw = str(inv_number or "").strip()
    if prefix and year:
        expected = f"{prefix}-{year}-".upper()
        if not raw.upper().startswith(expected):
            return None
        tail = raw[len(expected):]
        return int(tail) if tail.isdigit() else None
    m = re.search(r"-(\d+)$", raw)
    return int(m.group(1)) if m else None


def used_sequence_numbers(invoices, prefix, year, exclude_id=None):
    """Return (set_of_upper_numbers, set_of_used_seq_ints) across invoices."""
    used_nums = set()
    used_seqs = set()
    for inv in invoices:
        if exclude_id and inv.get("id") == exclude_id:
            continue
        num = str(inv.get("number") or "").strip()
        if num:
            used_nums.add(num.upper())
        seq = extract_sequence_number(num, prefix=prefix, year=year)
        if seq is not None:
            used_seqs.add(seq)
    return used_nums, used_seqs


def recalculate_next_number(invoices, cfg, start_from=1):
    """Return the lowest unused positive integer sequence >= start_from."""
    prefix = cfg.get("invoice_prefix", "AIV")
    year = date.today().year
    _, used_seqs = used_sequence_numbers(invoices, prefix, year)
    n = max(1, int(start_from or 1))
    while n in used_seqs:
        n += 1
    return n


def make_invoice_number(cfg, seq_num=None):
    year = date.today().year
    seq = int(seq_num if seq_num is not None else cfg.get("next_number", 1))
    return f'{cfg.get("invoice_prefix", "AIV")}-{year}-{seq:04d}'


def sync_sequence_if_empty():
    """Ensure next_number starts at 1 when there are no invoices and no manual override."""
    with lock:
        invoices = read_json(INVOICE_FILE, [])
        cfg = settings()
        if not invoices and not cfg.get("manual_next_number") and int(cfg.get("next_number", 1)) != 1:
            cfg["next_number"] = 1
            write_json(SETTINGS_FILE, cfg)


sync_sequence_if_empty()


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
            "line_total": float(taxable),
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
        "grand_total": float(grand_total),
    }


def _extract_customer(payload):
    customer = {
        "name": str(payload.get("customer_name", "")).strip()[:160],
        "phone": str(payload.get("customer_phone", "")).strip()[:40],
        "email": str(payload.get("customer_email", "")).strip()[:160],
        "address": str(payload.get("customer_address", "")).strip()[:1000],
        "gstin": str(payload.get("customer_gstin", "")).strip()[:30],
        "state": str(payload.get("customer_state", "")).strip()[:100],
        "state_code": str(payload.get("customer_state_code", "")).strip()[:5],
    }
    if not customer["name"]:
        raise ValueError("Customer name is required.")
    return customer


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


def _parse_permissions_from_mapping(data):
    keys = (
        "can_create_invoice",
        "can_view_own_invoices",
        "can_view_all_invoices",
        "can_edit_own_pending",
        "can_download_exports",
    )
    out = {}
    for k in keys:
        val = data.get(k)
        if isinstance(val, bool):
            out[k] = val
        elif isinstance(val, str):
            out[k] = val.lower() in ("on", "true", "1", "yes")
        else:
            out[k] = False
    return out


# ---------- Template Filters & Context ----------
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
        "current_user": get_current_user(),
        "google_client_id": google_client_id(),
        "local_login_enabled": local_admin_login_enabled(),
        "valid_roles": VALID_ROLES,
        "has_permission": has_permission,
        "can_view_invoice": can_view_invoice,
        "can_edit_invoice": can_edit_invoice,
        "can_download_invoice": can_download_invoice,
    }


def get_invoice(invoice_id):
    invoices = read_json(INVOICE_FILE, [])
    found = next((x for x in invoices if x.get("id") == invoice_id), None)
    return _enrich_invoice(found)


def _compute_currency_totals(invoices):
    totals_by_currency = {}
    for inv in invoices:
        if inv.get("deleted"):
            continue
        code = normalize_currency(inv.get("currency", "INR"))
        totals_by_currency[code] = money(
            totals_by_currency.get(code, Decimal("0")) + money(inv.get("grand_total", 0), code),
            code,
        )
    return [
        {"code": code, "symbol": get_currency_symbol(code), "formatted": format_currency(total, code)}
        for code, total in totals_by_currency.items()
    ]


# ---------- Public & Auth Routes ----------
@app.route("/")
def home():
    return redirect(url_for("dashboard") if get_current_user() else url_for("login"))


@app.route("/login", methods=["GET", "POST"])
def login():
    if get_current_user():
        return redirect(url_for("dashboard"))
    if request.method == "POST":
        if not local_admin_login_enabled():
            flash("Password login is disabled. Please sign in with Google.", "error")
            return render_template("login.html"), 403
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        users = read_json(USERS_FILE, [])
        user = next((u for u in users if u["username"] == username), None)
        if user and check_password_hash(user["password_hash"], password):
            session.clear()
            session["username"] = username
            session["user_email"] = username
            session["user_role"] = "ADMIN"
            session["auth_provider"] = "local"
            rbac.log_event(
                action="LOGIN_SUCCESS",
                actor_email=username,
                actor_role="ADMIN",
                target_email=username,
                details="Administrator signed in via local break-glass login.",
                ip_address=client_ip(),
            )
            next_url = request.args.get("next") or url_for("dashboard")
            if not next_url.startswith("/"):
                next_url = url_for("dashboard")
            return redirect(next_url)
        rbac.log_event(
            action="LOGIN_DENIED",
            actor_email=username or "unknown",
            actor_role="UNKNOWN",
            target_email=username or "unknown",
            details="Invalid local administrator credentials.",
            ip_address=client_ip(),
        )
        flash("Incorrect username or password.", "error")
    return render_template("login.html")


@app.route("/auth/google", methods=["POST"])
def auth_google():
    is_json_req = request.is_json
    data = request.get_json(silent=True) if is_json_req else request.form
    token = str((data or {}).get("credential", "")).strip()
    next_url = str((data or {}).get("next") or request.args.get("next") or url_for("dashboard"))
    if not next_url.startswith("/") or next_url.startswith("//"):
        next_url = url_for("dashboard")

    if not token:
        msg = "Missing Google authentication credential."
        if is_json_req:
            return jsonify({"ok": False, "error": msg}), 400
        flash(msg, "error")
        return redirect(url_for("login"))

    try:
        payload = verify_google_id_token(token)
    except RuntimeError as e:
        if is_json_req:
            return jsonify({"ok": False, "error": str(e)}), 503
        flash(str(e), "error")
        return redirect(url_for("login"))
    except Exception:
        rbac.log_event(
            action="LOGIN_DENIED_INVALID_TOKEN",
            actor_email="unknown",
            actor_role="UNKNOWN",
            details="Google ID token verification failed.",
            ip_address=client_ip(),
        )
        msg = "Google sign-in verification failed. Please try again."
        if is_json_req:
            return jsonify({"ok": False, "error": msg}), 401
        flash(msg, "error")
        return redirect(url_for("login"))

    email = normalize_email(payload.get("email"))
    display_name = str(payload.get("name", "")).strip()[:120]
    picture = str(payload.get("picture", "")).strip()[:500]
    user = rbac.get_user(email)

    if not user:
        rbac.log_event(
            action="LOGIN_DENIED_UNAUTHORIZED",
            actor_email=email,
            actor_role="UNAUTHORIZED",
            target_email=email,
            details="Rejected Google sign-in: email is not in authorized users.",
            ip_address=client_ip(),
        )
        msg = f"Access denied. '{email}' is not authorized to use this system."
        if is_json_req:
            return jsonify({"ok": False, "error": msg}), 403
        flash(msg, "error")
        return redirect(url_for("login")), 403

    if not user.get("active", False):
        rbac.log_event(
            action="LOGIN_DENIED_INACTIVE",
            actor_email=email,
            actor_role=user.get("role", "USER"),
            target_email=email,
            details="Rejected Google sign-in: account is inactive/deactivated.",
            ip_address=client_ip(),
        )
        msg = f"Access denied. Account '{email}' has been deactivated."
        if is_json_req:
            return jsonify({"ok": False, "error": msg}), 403
        flash(msg, "error")
        return redirect(url_for("login")), 403

    session.clear()
    session["user_email"] = user["email"]
    session["user_role"] = user["role"]
    session["username"] = user["email"]
    session["display_name"] = display_name or user["email"]
    session["auth_provider"] = "google"
    session["google_sub"] = str(payload.get("sub", ""))[:128]
    rbac.record_login(
        email=user["email"],
        display_name=display_name,
        picture=picture,
        provider="google",
        ip_address=client_ip(),
    )
    if is_json_req:
        return jsonify({"ok": True, "redirect": next_url, "role": user["role"], "email": user["email"]})
    return redirect(next_url)


@app.route("/logout", methods=["POST"])
def logout():
    user = get_current_user()
    if user:
        rbac.log_event(
            action="LOGOUT",
            actor_email=user["email"],
            actor_role=user["role"],
            target_email=user["email"],
            details="Signed out.",
            ip_address=client_ip(),
        )
    session.clear()
    return redirect(url_for("login"))


# ---------- Dashboard ----------
@app.route("/dashboard")
@login_required
def dashboard():
    user = get_current_user()
    raw_invoices = [_enrich_invoice(x) for x in read_json(INVOICE_FILE, [])]
    raw_invoices = sorted(raw_invoices, key=lambda x: x.get("created_at", ""), reverse=True)

    tab = request.args.get("tab", "active").strip().lower()
    is_admin = user["role"] == "ADMIN"

    visible_active = [x for x in raw_invoices if not x.get("deleted") and can_view_invoice(user, x)]
    pending_invoices = [x for x in visible_active if x.get("approval_status") == "Pending"]
    deleted_invoices = [x for x in raw_invoices if x.get("deleted")] if is_admin else []

    if is_admin and tab == "trash":
        display_invoices = deleted_invoices
    elif tab == "pending":
        display_invoices = pending_invoices
    else:
        tab = "active"
        display_invoices = visible_active

    admins = rbac.list_users(role="ADMIN") if is_admin else []
    employees = rbac.list_users(role="EMPLOYEE") if is_admin else []
    all_users = rbac.list_users() if is_admin else []

    return render_template(
        "dashboard.html",
        invoices=display_invoices[:100],
        total=len(visible_active),
        issued=sum(1 for x in visible_active if x.get("status") == "Issued"),
        pending_count=len(pending_invoices),
        trash_count=len(deleted_invoices),
        active_tab=tab,
        currency_totals=_compute_currency_totals(visible_active),
        admins=admins,
        employees=employees,
        all_users=all_users,
        cfg=settings(),
    )


# ---------- Invoice CRUD, Approval & Soft-Delete/Restore ----------
@app.route("/invoice/new", methods=["GET", "POST"])
@login_required
def new_invoice():
    user = get_current_user()
    if not has_permission(user, "can_create_invoice"):
        if _is_api_request():
            return jsonify({"ok": False, "error": "You do not have permission to create invoices."}), 403
        flash("You do not have permission to create invoices.", "error")
        return redirect(url_for("dashboard"))

    cfg = settings()
    if request.method == "POST":
        try:
            payload = request.get_json(force=True)
            with lock:
                cfg = settings()
                all_invoices = read_json(INVOICE_FILE, [])
                prefix = cfg.get("invoice_prefix", "AIV")
                year = date.today().year
                used_nums, used_seqs = used_sequence_numbers(all_invoices, prefix, year)

                raw_seq = payload.get("sequence_number")
                if raw_seq not in (None, ""):
                    try:
                        seq = int(str(raw_seq).strip())
                    except ValueError:
                        raise ValueError("Invoice sequence number must be a whole number.")
                    if seq < 1:
                        raise ValueError("Invoice sequence number must be at least 1.")
                else:
                    seq = int(cfg.get("next_number", 1))
                    if seq in used_seqs:
                        seq = recalculate_next_number(all_invoices, cfg, start_from=1)

                number = make_invoice_number(cfg, seq)
                if number.upper() in used_nums or seq in used_seqs:
                    raise ValueError(f"Invoice number {number} already exists. Choose a different sequence number.")

                calculated = calculate_invoice(payload, cfg)
                inv_date = payload.get("invoice_date") or date.today().isoformat()
                customer = _extract_customer(payload)
                snapshot = {k: cfg.get(k) for k in DEFAULT_SETTINGS.keys()}
                approval_status = "Approved" if user["role"] == "ADMIN" else "Pending"
                now = utc_now()
                invoice = {
                    "id": uuid.uuid4().hex,
                    "number": number,
                    "sequence_number": seq,
                    "invoice_type": payload.get("invoice_type", "Tax Invoice"),
                    "invoice_date": inv_date,
                    "due_date": payload.get("due_date", ""),
                    "customer": customer,
                    "notes": str(payload.get("notes", "")).strip()[:1000],
                    "status": "Issued",
                    "approval_status": approval_status,
                    "created_by": user["email"],
                    "created_by_role": user["role"],
                    "created_at": now,
                    "reviewed_by": user["email"] if approval_status == "Approved" else None,
                    "reviewed_at": now if approval_status == "Approved" else None,
                    "review_note": "",
                    "deleted": False,
                    "deleted_at": None,
                    "deleted_by": None,
                    "company_snapshot": snapshot,
                    **calculated,
                }
                all_invoices.append(invoice)
                write_json(INVOICE_FILE, all_invoices)

                # Advance sequence: if user intentionally set/jumped to a custom number, continue from seq + 1; otherwise fill lowest unused
                prev_next = int(cfg.get("next_number", 1))
                if (raw_seq not in (None, "") and seq > prev_next) or cfg.get("manual_next_number"):
                    cfg["next_number"] = recalculate_next_number(all_invoices, cfg, start_from=seq + 1)
                else:
                    cfg["next_number"] = recalculate_next_number(all_invoices, cfg, start_from=1)
                if not cfg.get("manual_next_number"):
                    cfg.pop("manual_next_number", None)
                write_json(SETTINGS_FILE, cfg)
                rbac.log_event(
                    action="INVOICE_CREATED",
                    actor_email=user["email"],
                    actor_role=user["role"],
                    target_email=number,
                    details=f"Created invoice {number} ({calculated['currency']} {calculated['grand_total']}) [{approval_status}].",
                    ip_address=client_ip(),
                )
            return jsonify({
                "ok": True,
                "id": invoice["id"],
                "number": number,
                "approval_status": approval_status,
                "view_url": url_for("view_invoice", invoice_id=invoice["id"]),
            })
        except ValueError as e:
            return jsonify({"ok": False, "error": str(e)}), 400
        except Exception:
            app.logger.exception("Invoice creation failed")
            return jsonify({"ok": False, "error": "Could not save invoice. Check server logs."}), 500
    return render_template("create_invoice.html", cfg=cfg, today=date.today().isoformat(), edit_invoice=None)


@app.route("/invoice/<invoice_id>/edit", methods=["GET", "POST"])
@login_required
def edit_invoice(invoice_id):
    user = get_current_user()
    inv = get_invoice(invoice_id)
    if not inv:
        abort(404)
    if not can_edit_invoice(user, inv):
        if _is_api_request():
            return jsonify({"ok": False, "error": "You do not have permission to edit this invoice."}), 403
        flash("You can only edit your own pending invoices.", "error")
        return redirect(url_for("view_invoice", invoice_id=invoice_id))

    if request.method == "POST":
        try:
            payload = request.get_json(force=True)
            with lock:
                all_invoices = read_json(INVOICE_FILE, [])
                idx = next((i for i, x in enumerate(all_invoices) if x.get("id") == invoice_id), None)
                if idx is None:
                    return jsonify({"ok": False, "error": "Invoice not found."}), 404
                current = _enrich_invoice(all_invoices[idx])
                if not can_edit_invoice(user, current):
                    return jsonify({"ok": False, "error": "Editing is no longer permitted for this invoice."}), 403
                cfg = current.get("company_snapshot", settings())
                calculated = calculate_invoice(payload, cfg)
                customer = _extract_customer(payload)
                current.update({
                    "invoice_type": payload.get("invoice_type", current.get("invoice_type", "Tax Invoice")),
                    "invoice_date": payload.get("invoice_date") or current.get("invoice_date"),
                    "due_date": payload.get("due_date", ""),
                    "customer": customer,
                    "notes": str(payload.get("notes", "")).strip()[:1000],
                    "updated_at": utc_now(),
                    "updated_by": user["email"],
                    **calculated,
                })
                all_invoices[idx] = current
                write_json(INVOICE_FILE, all_invoices)
                rbac.log_event(
                    action="INVOICE_UPDATED",
                    actor_email=user["email"],
                    actor_role=user["role"],
                    target_email=current["number"],
                    details=f"Updated invoice {current['number']} ({calculated['currency']} {calculated['grand_total']}).",
                    ip_address=client_ip(),
                )
            return jsonify({
                "ok": True,
                "id": current["id"],
                "number": current["number"],
                "view_url": url_for("view_invoice", invoice_id=current["id"]),
            })
        except ValueError as e:
            return jsonify({"ok": False, "error": str(e)}), 400
        except Exception:
            app.logger.exception("Invoice update failed")
            return jsonify({"ok": False, "error": "Could not update invoice."}), 500

    return render_template(
        "create_invoice.html",
        cfg=inv.get("company_snapshot", settings()),
        today=inv.get("invoice_date") or date.today().isoformat(),
        edit_invoice=inv,
    )


@app.route("/invoice/<invoice_id>")
@login_required
def view_invoice(invoice_id):
    user = get_current_user()
    inv = get_invoice(invoice_id)
    if not inv:
        abort(404)
    if not can_view_invoice(user, inv):
        flash("You do not have permission to view this invoice.", "error")
        return redirect(url_for("dashboard"))
    return render_template("invoice.html", inv=inv, cfg=inv.get("company_snapshot", settings()))


@app.route("/invoice/<invoice_id>/approve", methods=["POST"])
@admin_required
def approve_invoice(invoice_id):
    user = get_current_user()
    note = str(request.form.get("review_note") or (request.get_json(silent=True) or {}).get("review_note", "")).strip()[:500]
    with lock:
        invoices = read_json(INVOICE_FILE, [])
        rec = next((x for x in invoices if x.get("id") == invoice_id), None)
        if not rec:
            flash("Invoice not found.", "error")
            return redirect(url_for("dashboard"))
        rec["approval_status"] = "Approved"
        rec["reviewed_by"] = user["email"]
        rec["reviewed_at"] = utc_now()
        rec["review_note"] = note
        write_json(INVOICE_FILE, invoices)
        rbac.log_event(
            action="INVOICE_APPROVED",
            actor_email=user["email"],
            actor_role=user["role"],
            target_email=rec.get("number", invoice_id),
            details=f"Approved invoice {rec.get('number', invoice_id)}." + (f" Note: {note}" if note else ""),
            ip_address=client_ip(),
        )
    flash(f'Invoice {rec.get("number", "")} approved.', "success")
    return redirect(request.form.get("next") or url_for("view_invoice", invoice_id=invoice_id))


@app.route("/invoice/<invoice_id>/reject", methods=["POST"])
@admin_required
def reject_invoice(invoice_id):
    user = get_current_user()
    note = str(request.form.get("review_note") or (request.get_json(silent=True) or {}).get("review_note", "")).strip()[:500]
    with lock:
        invoices = read_json(INVOICE_FILE, [])
        rec = next((x for x in invoices if x.get("id") == invoice_id), None)
        if not rec:
            flash("Invoice not found.", "error")
            return redirect(url_for("dashboard"))
        rec["approval_status"] = "Rejected"
        rec["reviewed_by"] = user["email"]
        rec["reviewed_at"] = utc_now()
        rec["review_note"] = note
        write_json(INVOICE_FILE, invoices)
        rbac.log_event(
            action="INVOICE_REJECTED",
            actor_email=user["email"],
            actor_role=user["role"],
            target_email=rec.get("number", invoice_id),
            details=f"Rejected invoice {rec.get('number', invoice_id)}." + (f" Reason: {note}" if note else ""),
            ip_address=client_ip(),
        )
    flash(f'Invoice {rec.get("number", "")} rejected.', "success")
    return redirect(request.form.get("next") or url_for("view_invoice", invoice_id=invoice_id))


@app.route("/invoice/<invoice_id>/delete", methods=["POST"])
@admin_required
def delete_invoice(invoice_id):
    user = get_current_user()
    mode = str(request.form.get("mode", "permanent")).strip().lower()
    with lock:
        invoices = read_json(INVOICE_FILE, [])
        target = next((x for x in invoices if x.get("id") == invoice_id), None)
        if not target:
            flash("Invoice not found.", "error")
            return redirect(url_for("dashboard"))
        number = target.get("number", invoice_id)
        if mode == "trash":
            target["deleted"] = True
            target["deleted_at"] = utc_now()
            target["deleted_by"] = user["email"]
            write_json(INVOICE_FILE, invoices)
            rbac.log_event(
                action="INVOICE_SOFT_DELETED",
                actor_email=user["email"],
                actor_role=user["role"],
                target_email=number,
                details=f"Moved invoice {number} to trash (recoverable).",
                ip_address=client_ip(),
            )
            flash(f"Invoice {number} moved to Trash.", "success")
        else:
            remaining = [x for x in invoices if x.get("id") != invoice_id]
            write_json(INVOICE_FILE, remaining)
            delete_export_files(number)
            cfg = settings()
            cfg["next_number"] = recalculate_next_number(remaining, cfg, start_from=1)
            cfg.pop("manual_next_number", None)
            write_json(SETTINGS_FILE, cfg)
            rbac.log_event(
                action="INVOICE_DELETED_PERMANENT",
                actor_email=user["email"],
                actor_role=user["role"],
                target_email=number,
                details=f"Permanently deleted invoice {number} and recalculated next sequence to {cfg['next_number']}.",
                ip_address=client_ip(),
            )
            if _is_api_request() or request.headers.get("X-Requested-With") == "fetch":
                return jsonify({
                    "ok": True,
                    "deleted_id": invoice_id,
                    "deleted_number": number,
                    "next_number": cfg["next_number"],
                    "formatted_next": make_invoice_number(cfg),
                    "remaining_count": len([x for x in remaining if not x.get("deleted")]),
                })
            flash(f"Invoice {number} was permanently deleted. Next sequence: {make_invoice_number(cfg)}.", "success")
    return redirect(url_for("dashboard"))


@app.route("/invoice/<invoice_id>/restore", methods=["POST"])
@admin_required
def restore_invoice(invoice_id):
    user = get_current_user()
    with lock:
        invoices = read_json(INVOICE_FILE, [])
        target = next((x for x in invoices if x.get("id") == invoice_id), None)
        if not target:
            flash("Invoice not found.", "error")
            return redirect(url_for("dashboard", tab="trash"))
        number = target.get("number", invoice_id)
        target["deleted"] = False
        target["deleted_at"] = None
        target["deleted_by"] = None
        write_json(INVOICE_FILE, invoices)
        rbac.log_event(
            action="INVOICE_RESTORED",
            actor_email=user["email"],
            actor_role=user["role"],
            target_email=number,
            details=f"Restored invoice {number} from Trash.",
            ip_address=client_ip(),
        )
    flash(f"Invoice {number} restored.", "success")
    return redirect(url_for("dashboard"))


@app.route("/invoice/<invoice_id>/pdf")
@login_required
def download_pdf(invoice_id):
    user = get_current_user()
    inv = get_invoice(invoice_id)
    if not inv:
        abort(404)
    if inv.get("deleted") or str(inv.get("approval_status", "Approved")) != "Approved":
        return jsonify({"ok": False, "error": "Only approved invoices can be downloaded."}), 403
    if not can_download_invoice(user, inv):
        return jsonify({"ok": False, "error": "You do not have permission to download this invoice."}), 403
    try:
        inv_cfg = inv.get("company_snapshot", settings())
        html = render_template("print_invoice.html", inv=inv, cfg=inv_cfg, asset_uris=export_asset_uris(inv_cfg))
        pdf_bytes = generate_pdf_bytes(html, inv, inv_cfg, UPLOADS)
        filename = f'{safe_export_name(inv["number"])}.pdf'
        response = send_file(
            io.BytesIO(pdf_bytes),
            as_attachment=True,
            download_name=filename,
            mimetype="application/pdf",
        )
        response.headers["Content-Disposition"] = f'attachment; filename="{filename}"'
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        response.headers["Pragma"] = "no-cache"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response
    except Exception:
        app.logger.exception("PDF export failed")
        return jsonify({"ok": False, "error": "PDF export failed on the server."}), 500


@app.route("/invoice/<invoice_id>/png")
@login_required
def download_png(invoice_id):
    user = get_current_user()
    inv = get_invoice(invoice_id)
    if not inv:
        abort(404)
    if inv.get("deleted") or str(inv.get("approval_status", "Approved")) != "Approved":
        return jsonify({"ok": False, "error": "Only approved invoices can be downloaded."}), 403
    if not can_download_invoice(user, inv):
        return jsonify({"ok": False, "error": "You do not have permission to download this invoice."}), 403
    try:
        inv_cfg = inv.get("company_snapshot", settings())
        html = render_template("print_invoice.html", inv=inv, cfg=inv_cfg, asset_uris=export_asset_uris(inv_cfg))
        png_bytes = generate_png_bytes(html, inv, inv_cfg, UPLOADS)
        filename = f'{safe_export_name(inv["number"])}.png'
        response = send_file(
            io.BytesIO(png_bytes),
            as_attachment=True,
            download_name=filename,
            mimetype="image/png",
        )
        response.headers["Content-Disposition"] = f'attachment; filename="{filename}"'
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        response.headers["Pragma"] = "no-cache"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response
    except Exception:
        app.logger.exception("PNG export failed")
        return jsonify({"ok": False, "error": "PNG export failed on the server."}), 500


# ---------- Administrator & Employee Management Pages ----------
def _safe_next_admin_url(fallback):
    nxt = str(request.form.get("next") or "").strip()
    if nxt.startswith("/") and not nxt.startswith("//"):
        return nxt
    return fallback


@app.route("/admin/administrators")
@admin_required
def admin_administrators():
    admins = rbac.list_users(role="ADMIN")
    admin_logs = [
        l for l in rbac.list_logs(limit=200)
        if l.get("action") in ("ADMIN_ADDED", "ADMIN_REMOVED", "ROLE_CHANGED", "ACCOUNT_ACTIVATED", "ACCOUNT_DEACTIVATED", "INITIAL_ADMIN_SEED")
    ]
    return render_template("admin_administrators.html", admins=admins, admin_logs=admin_logs[:80])


@app.route("/admin/employees")
@admin_required
def admin_employees():
    query = request.args.get("q", "").strip()
    employees = rbac.list_users(role="EMPLOYEE", query=query)
    invoices = [_enrich_invoice(x) for x in read_json(INVOICE_FILE, [])]
    inv_by_email = {}
    for inv in invoices:
        creator = normalize_email(inv.get("created_by"))
        if creator:
            inv_by_email.setdefault(creator, []).append(inv)
    for emp in employees:
        emp_invs = sorted(inv_by_email.get(emp["email"], []), key=lambda x: x.get("created_at", ""), reverse=True)
        emp["invoices"] = emp_invs
        emp["invoice_count"] = len(emp_invs)
    return render_template("admin_employees.html", employees=employees, query=query)


@app.route("/admin/users")
@admin_required
def admin_users():
    role_filter = request.args.get("role", "").strip().upper()
    query = request.args.get("q", "").strip()
    if role_filter not in VALID_ROLES:
        role_filter = ""
    users = rbac.list_users(role=role_filter or None, query=query)
    return render_template("admin_users.html", users=users, role_filter=role_filter, query=query)


@app.route("/admin/logs")
@admin_required
def admin_logs():
    action_filter = request.args.get("action", "").strip().upper()
    query = request.args.get("q", "").strip()
    logs = rbac.list_logs(limit=300, action_filter=action_filter, query=query)
    known_actions = sorted({e.get("action", "") for e in rbac.list_logs(limit=500) if e.get("action")})
    return render_template(
        "admin_logs.html",
        logs=logs,
        action_filter=action_filter,
        query=query,
        known_actions=known_actions,
    )


@app.route("/admin/users/add", methods=["POST"])
@admin_required
def admin_add_user():
    actor = get_current_user()
    raw_emails = str(request.form.get("email") or request.form.get("emails") or "").strip()
    role = str(request.form.get("role", "EMPLOYEE")).strip().upper()
    display_name = str(request.form.get("display_name", "")).strip()[:120]
    fallback = url_for("admin_employees") if role == "EMPLOYEE" else (url_for("admin_administrators") if role == "ADMIN" else url_for("admin_users"))
    redirect_to = _safe_next_admin_url(fallback)

    # Support adding single or multiple comma/newline separated email addresses
    candidates = [e.strip() for e in re.split(r"[\s,;]+", raw_emails) if e.strip()]
    if not candidates:
        flash("Enter at least one Google email address.", "error")
        return redirect(redirect_to)

    perms = _parse_permissions_from_mapping(request.form) if role == "USER" else None
    added, errors = [], []
    for email in candidates:
        try:
            rbac.add_user(
                email=email,
                role=role,
                actor_email=actor["email"],
                actor_role=actor["role"],
                display_name=display_name if len(candidates) == 1 else "",
                permissions=perms,
                ip_address=client_ip(),
            )
            added.append(normalize_email(email))
        except ValueError as e:
            errors.append(str(e))
    if added:
        flash(f"Added {len(added)} {role} account(s): {', '.join(added)}.", "success")
    for err in errors:
        flash(err, "error")
    return redirect(redirect_to)


@app.route("/admin/users/role", methods=["POST"])
@admin_required
def admin_change_role():
    actor = get_current_user()
    target_email = request.form.get("email", "")
    new_role = request.form.get("role", "")
    redirect_to = _safe_next_admin_url(url_for("admin_users"))
    try:
        rbac.change_role(
            target_email=target_email,
            new_role=new_role,
            actor_email=actor["email"],
            actor_role=actor["role"],
            ip_address=client_ip(),
        )
        flash(f"Updated role for {normalize_email(target_email)} to {new_role.upper()}.", "success")
    except (ValueError, KeyError) as e:
        flash(str(e), "error")
    return redirect(redirect_to)


@app.route("/admin/users/status", methods=["POST"])
@admin_required
def admin_toggle_status():
    actor = get_current_user()
    target_email = request.form.get("email", "")
    active = request.form.get("active", "0") in ("1", "true", "on", "yes")
    redirect_to = _safe_next_admin_url(url_for("admin_users"))
    try:
        rbac.set_active(
            target_email=target_email,
            active=active,
            actor_email=actor["email"],
            actor_role=actor["role"],
            ip_address=client_ip(),
        )
        flash(f"{'Activated' if active else 'Deactivated'} {normalize_email(target_email)}.", "success")
    except (ValueError, KeyError) as e:
        flash(str(e), "error")
    return redirect(redirect_to)


@app.route("/admin/users/permissions", methods=["POST"])
@admin_required
def admin_update_permissions():
    actor = get_current_user()
    target_email = request.form.get("email", "")
    redirect_to = _safe_next_admin_url(url_for("admin_users"))
    perms = _parse_permissions_from_mapping(request.form)
    try:
        rbac.update_permissions(
            target_email=target_email,
            permissions=perms,
            actor_email=actor["email"],
            actor_role=actor["role"],
            ip_address=client_ip(),
        )
        flash(f"Updated permissions for {normalize_email(target_email)}.", "success")
    except (ValueError, KeyError) as e:
        flash(str(e), "error")
    return redirect(redirect_to)


@app.route("/admin/users/remove", methods=["POST"])
@admin_required
def admin_remove_user():
    actor = get_current_user()
    target_email = request.form.get("email", "")
    redirect_to = _safe_next_admin_url(url_for("admin_users"))
    try:
        rbac.remove_user(
            target_email=target_email,
            actor_email=actor["email"],
            actor_role=actor["role"],
            ip_address=client_ip(),
        )
        flash(f"Removed access for {normalize_email(target_email)}.", "success")
    except (ValueError, KeyError) as e:
        flash(str(e), "error")
    return redirect(redirect_to)


# ---------- Protected Admin REST APIs ----------
@app.route("/api/admin/users", methods=["GET"])
@admin_required
def api_list_users():
    role = request.args.get("role", "").strip().upper() or None
    if role and role not in VALID_ROLES:
        return jsonify({"ok": False, "error": "Invalid role filter."}), 400
    query = request.args.get("q", "").strip()
    return jsonify({"ok": True, "users": rbac.list_users(role=role, query=query)})


@app.route("/api/admin/employees", methods=["GET"])
@admin_required
def api_list_employees():
    query = request.args.get("q", "").strip()
    employees = rbac.list_users(role="EMPLOYEE", query=query)
    invoices = [_enrich_invoice(x) for x in read_json(INVOICE_FILE, [])]
    inv_map = {}
    for inv in invoices:
        inv_map.setdefault(normalize_email(inv.get("created_by")), []).append({
            "id": inv.get("id"),
            "number": inv.get("number"),
            "invoice_date": inv.get("invoice_date"),
            "currency": inv.get("currency"),
            "grand_total": inv.get("grand_total"),
            "approval_status": inv.get("approval_status"),
            "deleted": inv.get("deleted", False),
        })
    for emp in employees:
        emp["invoices"] = inv_map.get(emp["email"], [])
    return jsonify({"ok": True, "employees": employees})


@app.route("/api/admin/users", methods=["POST"])
@admin_required
def api_add_user():
    actor = get_current_user()
    data = request.get_json(silent=True) or {}
    try:
        rec = rbac.add_user(
            email=data.get("email", ""),
            role=data.get("role", "EMPLOYEE"),
            actor_email=actor["email"],
            actor_role=actor["role"],
            display_name=data.get("display_name", ""),
            permissions=data.get("permissions"),
            ip_address=client_ip(),
        )
        return jsonify({"ok": True, "user": rec}), 201
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400


@app.route("/api/admin/users/<path:email>", methods=["PATCH"])
@admin_required
def api_update_user(email):
    actor = get_current_user()
    data = request.get_json(silent=True) or {}
    try:
        rec = rbac.get_user(email)
        if not rec:
            return jsonify({"ok": False, "error": "Account not found."}), 404
        if "role" in data:
            rec = rbac.change_role(email, data["role"], actor["email"], actor["role"], ip_address=client_ip())
        if "active" in data:
            rec = rbac.set_active(email, data["active"], actor["email"], actor["role"], ip_address=client_ip())
        if "permissions" in data and rec.get("role") == "USER":
            rec = rbac.update_permissions(email, data["permissions"], actor["email"], actor["role"], ip_address=client_ip())
        return jsonify({"ok": True, "user": rec})
    except KeyError as e:
        return jsonify({"ok": False, "error": str(e)}), 404
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400


@app.route("/api/admin/users/<path:email>/status", methods=["POST"])
@admin_required
def api_user_status(email):
    actor = get_current_user()
    data = request.get_json(silent=True) or {}
    if "active" not in data:
        return jsonify({"ok": False, "error": "'active' boolean is required."}), 400
    try:
        rec = rbac.set_active(email, bool(data["active"]), actor["email"], actor["role"], ip_address=client_ip())
        return jsonify({"ok": True, "user": rec})
    except KeyError as e:
        return jsonify({"ok": False, "error": str(e)}), 404
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400


@app.route("/api/admin/users/<path:email>", methods=["DELETE"])
@admin_required
def api_remove_user(email):
    actor = get_current_user()
    try:
        removed = rbac.remove_user(email, actor["email"], actor["role"], ip_address=client_ip())
        return jsonify({"ok": True, "removed": removed["email"]})
    except KeyError as e:
        return jsonify({"ok": False, "error": str(e)}), 404
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400


@app.route("/api/admin/logs", methods=["GET"])
@admin_required
def api_logs():
    action = request.args.get("action", "")
    query = request.args.get("q", "")
    try:
        limit = min(max(int(request.args.get("limit", 200)), 1), 1000)
    except ValueError:
        limit = 200
    return jsonify({"ok": True, "logs": rbac.list_logs(limit=limit, action_filter=action, query=query)})


# ---------- Settings & Health ----------
@app.route("/settings", methods=["GET", "POST"])
@admin_required
def admin_settings():
    cfg = settings()
    if request.method == "POST":
        try:
            for key in [
                "company_name", "company_short", "address", "phone", "email", "website",
                "gstin", "state", "state_code", "invoice_prefix", "account_holder",
                "account_number", "ifsc", "upi_id", "footer_note",
            ]:
                cfg[key] = request.form.get(key, "").strip()
            cfg["gst_enabled"] = request.form.get("gst_enabled") == "on"
            cfg["tax_mode"] = request.form.get("tax_mode", "intra")
            cfg["currency"] = normalize_currency(request.form.get("currency", cfg.get("currency", "INR")))
            cfg["default_tax_rate"] = float(request.form.get("default_tax_rate", 18))
            cfg["payment_due_days"] = int(request.form.get("payment_due_days", 7))
            cfg["invoice_prefix"] = re.sub(r"[^A-Za-z0-9-]", "", cfg["invoice_prefix"])[:12] or "AIV"
            raw_next = request.form.get("next_number", "").strip()
            if raw_next:
                try:
                    new_next = int(raw_next)
                except ValueError:
                    raise ValueError("Next invoice sequence must be a whole number.")
                if new_next < 1:
                    raise ValueError("Next invoice sequence must be at least 1.")
                all_invoices = read_json(INVOICE_FILE, [])
                used_nums, used_seqs = used_sequence_numbers(all_invoices, cfg["invoice_prefix"], date.today().year)
                candidate = make_invoice_number(cfg, new_next)
                if candidate.upper() in used_nums or new_next in used_seqs:
                    raise ValueError(f"Invoice number {candidate} already exists. Choose an unused sequence number.")
                cfg["next_number"] = new_next
                auto_next = recalculate_next_number(all_invoices, cfg, start_from=1)
                if new_next != auto_next:
                    cfg["manual_next_number"] = True
                else:
                    cfg.pop("manual_next_number", None)
            terms = [x.strip() for x in request.form.get("terms", "").splitlines() if x.strip()]
            cfg["terms"] = terms[:30]
            for field, key in [("logo_file", "logo"), ("qr_file", "qr_image"), ("signature_file", "signature")]:
                uploaded = safe_upload(field, key)
                if uploaded:
                    cfg[key] = uploaded
            write_json(SETTINGS_FILE, cfg)
            user = get_current_user()
            rbac.log_event(
                action="SETTINGS_UPDATED",
                actor_email=user["email"],
                actor_role=user["role"],
                details="Updated company/invoice settings.",
                ip_address=client_ip(),
            )
            flash("Settings saved successfully.", "success")
            return redirect(url_for("admin_settings"))
        except Exception as e:
            flash(str(e), "error")
    return render_template("settings.html", cfg=cfg)


@app.route("/api/invoice/next-number", methods=["GET", "POST"])
@login_required
def api_invoice_next_number():
    user = get_current_user()
    if request.method == "POST":
        if user.get("role") != "ADMIN":
            return jsonify({"ok": False, "error": "Administrator privileges required."}), 403
        data = request.get_json(silent=True) or {}
        with lock:
            cfg = settings()
            all_invoices = read_json(INVOICE_FILE, [])
            prefix = cfg.get("invoice_prefix", "AIV")
            year = date.today().year
            if data.get("reset"):
                new_next = recalculate_next_number(all_invoices, cfg, start_from=1)
                cfg["next_number"] = new_next
                cfg.pop("manual_next_number", None)
            else:
                try:
                    new_next = int(data.get("next_number"))
                except (TypeError, ValueError):
                    return jsonify({"ok": False, "error": "Sequence number must be a whole number."}), 400
                if new_next < 1:
                    return jsonify({"ok": False, "error": "Sequence number must be at least 1."}), 400
                used_nums, used_seqs = used_sequence_numbers(all_invoices, prefix, year)
                candidate = make_invoice_number(cfg, new_next)
                if candidate.upper() in used_nums or new_next in used_seqs:
                    return jsonify({"ok": False, "error": f"Invoice number {candidate} already exists."}), 409
                cfg["next_number"] = new_next
                auto_next = recalculate_next_number(all_invoices, cfg, start_from=1)
                if new_next != auto_next:
                    cfg["manual_next_number"] = True
                else:
                    cfg.pop("manual_next_number", None)
            write_json(SETTINGS_FILE, cfg)
            rbac.log_event(
                action="SEQUENCE_UPDATED",
                actor_email=user["email"],
                actor_role=user["role"],
                target_email=make_invoice_number(cfg),
                details=f"Updated next invoice sequence to {cfg['next_number']} ({make_invoice_number(cfg)}).",
                ip_address=client_ip(),
            )
            _, used_seqs = used_sequence_numbers(all_invoices, prefix, year)
            return jsonify({
                "ok": True,
                "next_number": int(cfg["next_number"]),
                "formatted_number": make_invoice_number(cfg),
                "prefix": prefix,
                "year": year,
                "used_sequences": sorted(used_seqs),
            })

    with lock:
        cfg = settings()
        all_invoices = read_json(INVOICE_FILE, [])
        prefix = cfg.get("invoice_prefix", "AIV")
        year = date.today().year
        _, used_seqs = used_sequence_numbers(all_invoices, prefix, year)
        next_num = int(cfg.get("next_number", 1))
        if next_num in used_seqs or (not all_invoices and not cfg.get("manual_next_number")):
            next_num = recalculate_next_number(all_invoices, cfg, start_from=1)
            cfg["next_number"] = next_num
            write_json(SETTINGS_FILE, cfg)
        return jsonify({
            "ok": True,
            "next_number": next_num,
            "formatted_number": make_invoice_number(cfg, next_num),
            "prefix": prefix,
            "year": year,
            "used_sequences": sorted(used_seqs),
        })


@app.route("/health")
def health():
    return jsonify({"status": "ok"})


@app.errorhandler(413)
def too_large(_):
    return "Upload too large. Maximum upload size is 8 MB.", 413


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=config.PORT, debug=False)
