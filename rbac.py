"""Role-based email authorization, user store, and audit log utilities."""

import json
import os
import re
import threading
from datetime import datetime, timezone
from pathlib import Path

# Initial administrator Google accounts (backend-only bootstrap; never hardcoded in frontend).
INITIAL_ADMIN_EMAILS = (
    "laxminivasmorishetty143@gmail.com",
    "morishettylaxminivas@gmail.com",
    "hello.aivontraa@gmail.com",
)

VALID_ROLES = ("ADMIN", "EMPLOYEE", "USER")

DEFAULT_USER_PERMISSIONS = {
    "can_create_invoice": False,
    "can_view_own_invoices": True,
    "can_view_all_invoices": False,
    "can_edit_own_pending": False,
    "can_download_exports": False,
}

_EMAIL_RE = re.compile(r"^[a-z0-9._%+\-]+@[a-z0-9.\-]+\.[a-z]{2,}$")
_MAX_LOGIN_HISTORY = 50
_MAX_AUDIT_LOGS = 2000


def utc_now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def normalize_email(email):
    return str(email or "").strip().lower()


def is_valid_email(email):
    return bool(_EMAIL_RE.match(normalize_email(email)))


def normalize_role(role):
    r = str(role or "").strip().upper()
    if r not in VALID_ROLES:
        raise ValueError(f"Invalid role '{role}'. Choose ADMIN, EMPLOYEE, or USER.")
    return r


def normalize_permissions(perms, role):
    if role == "ADMIN":
        return {
            "can_create_invoice": True,
            "can_view_own_invoices": True,
            "can_view_all_invoices": True,
            "can_edit_own_pending": True,
            "can_download_exports": True,
        }
    if role == "EMPLOYEE":
        return {
            "can_create_invoice": True,
            "can_view_own_invoices": True,
            "can_view_all_invoices": False,
            "can_edit_own_pending": True,
            "can_download_exports": True,
        }
    base = DEFAULT_USER_PERMISSIONS.copy()
    if isinstance(perms, dict):
        for k in base:
            if k in perms:
                base[k] = bool(perms[k])
    return base


class RBACStore:
    """Thread-safe JSON-backed RBAC user registry and audit trail."""

    def __init__(self, data_dir: Path, lock: threading.RLock = None):
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.lock = lock or threading.RLock()
        self.users_file = self.data_dir / "authorized_users.json"
        self.logs_file = self.data_dir / "activity_logs.json"
        self.meta_file = self.data_dir / "rbac_meta.json"
        self.ensure_initialized()

    def _read_json(self, path: Path, default):
        with self.lock:
            if not path.exists():
                self._write_json(path, default)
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
                self._write_json(path, default)
                return default

    def _write_json(self, path: Path, data):
        with self.lock:
            tmp = path.with_suffix(path.suffix + ".tmp")
            with tmp.open("w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
                f.flush()
                os.fsync(f.fileno())
            tmp.replace(path)

    def ensure_initialized(self):
        """Idempotently seed the initial administrator accounts on first deployment only."""
        with self.lock:
            meta = self._read_json(self.meta_file, {})
            if meta.get("initialized_initial_admins"):
                return
            users = self._read_json(self.users_file, [])
            existing_emails = {normalize_email(u.get("email")) for u in users}
            now = utc_now()
            seeded = []
            for raw_email in INITIAL_ADMIN_EMAILS:
                email = normalize_email(raw_email)
                if email in existing_emails:
                    continue
                users.append({
                    "email": email,
                    "role": "ADMIN",
                    "active": True,
                    "auth_method": "google",
                    "display_name": "",
                    "picture": "",
                    "added_at": now,
                    "added_by": "system:bootstrap",
                    "updated_at": now,
                    "updated_by": "system:bootstrap",
                    "last_login": None,
                    "login_history": [],
                    "permissions": normalize_permissions(None, "ADMIN"),
                })
                existing_emails.add(email)
                seeded.append(email)
            self._write_json(self.users_file, users)
            meta.update({
                "initialized_initial_admins": True,
                "initialized_at": now,
                "initial_admin_count": len(INITIAL_ADMIN_EMAILS),
            })
            self._write_json(self.meta_file, meta)
            if seeded:
                self.log_event(
                    action="INITIAL_ADMIN_SEED",
                    actor_email="system:bootstrap",
                    actor_role="SYSTEM",
                    target_email=", ".join(seeded),
                    details="Initialized default administrator accounts on first deployment.",
                )

    # ---------- Audit Logs ----------
    def log_event(self, action, actor_email, actor_role, target_email="", details="", ip_address=""):
        with self.lock:
            logs = self._read_json(self.logs_file, [])
            entry = {
                "timestamp": utc_now(),
                "action": str(action),
                "actor_email": normalize_email(actor_email) if "@" in str(actor_email) else str(actor_email or "system"),
                "actor_role": str(actor_role or "UNKNOWN").upper(),
                "target_email": str(target_email or ""),
                "details": str(details or "")[:1000],
                "ip_address": str(ip_address or "")[:64],
            }
            logs.insert(0, entry)
            if len(logs) > _MAX_AUDIT_LOGS:
                logs = logs[:_MAX_AUDIT_LOGS]
            self._write_json(self.logs_file, logs)
            return entry

    def list_logs(self, limit=250, action_filter="", query=""):
        logs = self._read_json(self.logs_file, [])
        af = str(action_filter or "").strip().upper()
        q = str(query or "").strip().lower()
        out = []
        for entry in logs:
            if af and entry.get("action", "").upper() != af:
                continue
            if q:
                blob = " ".join([
                    str(entry.get("action", "")),
                    str(entry.get("actor_email", "")),
                    str(entry.get("target_email", "")),
                    str(entry.get("details", "")),
                ]).lower()
                if q not in blob:
                    continue
            out.append(entry)
            if len(out) >= limit:
                break
        return out

    # ---------- Queries ----------
    def list_users(self, role=None, query="", include_inactive=True):
        users = self._read_json(self.users_file, [])
        rf = normalize_role(role) if role else None
        q = str(query or "").strip().lower()
        out = []
        for u in users:
            u_role = str(u.get("role", "USER")).upper()
            if rf and u_role != rf:
                continue
            if not include_inactive and not u.get("active", False):
                continue
            if q and q not in normalize_email(u.get("email")) and q not in str(u.get("display_name", "")).lower():
                continue
            copy = dict(u)
            copy["email"] = normalize_email(copy.get("email"))
            copy["role"] = u_role
            copy["permissions"] = normalize_permissions(copy.get("permissions"), u_role)
            out.append(copy)
        out.sort(key=lambda x: (0 if x["role"] == "ADMIN" else (1 if x["role"] == "EMPLOYEE" else 2), x["email"]))
        return out

    def get_user(self, email):
        target = normalize_email(email)
        if not target:
            return None
        for u in self.list_users():
            if u["email"] == target:
                return u
        return None

    def count_active_admins(self):
        return sum(1 for u in self._read_json(self.users_file, []) if u.get("role") == "ADMIN" and u.get("active", False))

    # ---------- Mutations ----------
    def add_user(self, email, role, actor_email, actor_role, display_name="", permissions=None, ip_address=""):
        email = normalize_email(email)
        if not is_valid_email(email):
            raise ValueError(f"Invalid email address: '{email}'.")
        role = normalize_role(role)
        with self.lock:
            users = self._read_json(self.users_file, [])
            if any(normalize_email(u.get("email")) == email for u in users):
                raise ValueError(f"Account '{email}' is already authorized.")
            now = utc_now()
            record = {
                "email": email,
                "role": role,
                "active": True,
                "auth_method": "google",
                "display_name": str(display_name or "").strip()[:120],
                "picture": "",
                "added_at": now,
                "added_by": str(actor_email),
                "updated_at": now,
                "updated_by": str(actor_email),
                "last_login": None,
                "login_history": [],
                "permissions": normalize_permissions(permissions, role),
            }
            users.append(record)
            self._write_json(self.users_file, users)
            self.log_event(
                action=f"{role}_ADDED",
                actor_email=actor_email,
                actor_role=actor_role,
                target_email=email,
                details=f"Added {email} with role {role}.",
                ip_address=ip_address,
            )
            return record

    def change_role(self, target_email, new_role, actor_email, actor_role, ip_address=""):
        target = normalize_email(target_email)
        actor = normalize_email(actor_email)
        new_role = normalize_role(new_role)
        if target == actor:
            raise ValueError("You cannot modify your own role.")
        with self.lock:
            users = self._read_json(self.users_file, [])
            rec = next((u for u in users if normalize_email(u.get("email")) == target), None)
            if not rec:
                raise KeyError(f"Account '{target}' not found.")
            old_role = str(rec.get("role", "USER")).upper()
            if old_role == new_role:
                return rec
            if old_role == "ADMIN" and rec.get("active", False) and new_role != "ADMIN":
                active_admins = sum(1 for u in users if u.get("role") == "ADMIN" and u.get("active", False))
                if active_admins <= 1:
                    raise ValueError("Cannot demote the last active administrator.")
            rec["role"] = new_role
            rec["permissions"] = normalize_permissions(rec.get("permissions"), new_role)
            rec["updated_at"] = utc_now()
            rec["updated_by"] = str(actor_email)
            self._write_json(self.users_file, users)
            self.log_event(
                action="ROLE_CHANGED",
                actor_email=actor_email,
                actor_role=actor_role,
                target_email=target,
                details=f"Changed role from {old_role} to {new_role}.",
                ip_address=ip_address,
            )
            return rec

    def set_active(self, target_email, active, actor_email, actor_role, ip_address=""):
        target = normalize_email(target_email)
        actor = normalize_email(actor_email)
        active = bool(active)
        if target == actor and not active:
            raise ValueError("You cannot deactivate your own account.")
        with self.lock:
            users = self._read_json(self.users_file, [])
            rec = next((u for u in users if normalize_email(u.get("email")) == target), None)
            if not rec:
                raise KeyError(f"Account '{target}' not found.")
            if rec.get("role") == "ADMIN" and rec.get("active", False) and not active:
                active_admins = sum(1 for u in users if u.get("role") == "ADMIN" and u.get("active", False))
                if active_admins <= 1:
                    raise ValueError("Cannot deactivate the last active administrator.")
            rec["active"] = active
            rec["updated_at"] = utc_now()
            rec["updated_by"] = str(actor_email)
            self._write_json(self.users_file, users)
            self.log_event(
                action="ACCOUNT_ACTIVATED" if active else "ACCOUNT_DEACTIVATED",
                actor_email=actor_email,
                actor_role=actor_role,
                target_email=target,
                details=f"{'Activated' if active else 'Deactivated'} {rec.get('role')} account {target}.",
                ip_address=ip_address,
            )
            return rec

    def update_permissions(self, target_email, permissions, actor_email, actor_role, ip_address=""):
        target = normalize_email(target_email)
        with self.lock:
            users = self._read_json(self.users_file, [])
            rec = next((u for u in users if normalize_email(u.get("email")) == target), None)
            if not rec:
                raise KeyError(f"Account '{target}' not found.")
            role = str(rec.get("role", "USER")).upper()
            if role != "USER":
                raise ValueError("Custom granular permissions apply only to USER accounts.")
            rec["permissions"] = normalize_permissions(permissions, "USER")
            rec["updated_at"] = utc_now()
            rec["updated_by"] = str(actor_email)
            self._write_json(self.users_file, users)
            enabled = [k for k, v in rec["permissions"].items() if v]
            self.log_event(
                action="PERMISSIONS_UPDATED",
                actor_email=actor_email,
                actor_role=actor_role,
                target_email=target,
                details=f"Updated permissions: {', '.join(enabled) or 'none'}.",
                ip_address=ip_address,
            )
            return rec

    def remove_user(self, target_email, actor_email, actor_role, ip_address=""):
        target = normalize_email(target_email)
        actor = normalize_email(actor_email)
        if target == actor:
            raise ValueError("You cannot remove your own account access.")
        with self.lock:
            users = self._read_json(self.users_file, [])
            rec = next((u for u in users if normalize_email(u.get("email")) == target), None)
            if not rec:
                raise KeyError(f"Account '{target}' not found.")
            old_role = str(rec.get("role", "USER")).upper()
            if old_role == "ADMIN" and rec.get("active", False):
                active_admins = sum(1 for u in users if u.get("role") == "ADMIN" and u.get("active", False))
                if active_admins <= 1:
                    raise ValueError("Cannot remove the last active administrator.")
            remaining = [u for u in users if normalize_email(u.get("email")) != target]
            self._write_json(self.users_file, remaining)
            self.log_event(
                action=f"{old_role}_REMOVED",
                actor_email=actor_email,
                actor_role=actor_role,
                target_email=target,
                details=f"Removed {old_role} access for {target} (added by {rec.get('added_by', 'unknown')}).",
                ip_address=ip_address,
            )
            return rec

    def record_login(self, email, display_name="", picture="", provider="google", ip_address=""):
        target = normalize_email(email)
        with self.lock:
            users = self._read_json(self.users_file, [])
            rec = next((u for u in users if normalize_email(u.get("email")) == target), None)
            if not rec:
                return None
            now = utc_now()
            rec["last_login"] = now
            if display_name:
                rec["display_name"] = str(display_name)[:120]
            if picture:
                rec["picture"] = str(picture)[:500]
            history = list(rec.get("login_history") or [])
            history.insert(0, {
                "timestamp": now,
                "provider": provider,
                "ip_address": str(ip_address or "")[:64],
            })
            rec["login_history"] = history[:_MAX_LOGIN_HISTORY]
            self._write_json(self.users_file, users)
            self.log_event(
                action="LOGIN_SUCCESS",
                actor_email=target,
                actor_role=rec.get("role", "USER"),
                target_email=target,
                details=f"Signed in via {provider}.",
                ip_address=ip_address,
            )
            return rec


def has_permission(user_ctx, permission_key):
    if not user_ctx:
        return False
    if user_ctx.get("role") == "ADMIN":
        return True
    perms = user_ctx.get("permissions") or {}
    return bool(perms.get(permission_key, False))


def can_view_invoice(user_ctx, inv):
    if not user_ctx or not inv:
        return False
    role = user_ctx.get("role")
    if role == "ADMIN":
        return True
    if inv.get("deleted"):
        return False
    if has_permission(user_ctx, "can_view_all_invoices"):
        return True
    if has_permission(user_ctx, "can_view_own_invoices"):
        return normalize_email(inv.get("created_by")) == normalize_email(user_ctx.get("email"))
    return False


def can_edit_invoice(user_ctx, inv):
    if not user_ctx or not inv:
        return False
    if inv.get("deleted"):
        return False
    role = user_ctx.get("role")
    if role == "ADMIN":
        return True
    status = str(inv.get("approval_status", "Approved"))
    is_owner = normalize_email(inv.get("created_by")) == normalize_email(user_ctx.get("email"))
    return is_owner and status == "Pending" and has_permission(user_ctx, "can_edit_own_pending")


def can_download_invoice(user_ctx, inv):
    if not user_ctx or not inv:
        return False
    if inv.get("deleted"):
        return False
    if str(inv.get("approval_status", "Approved")) != "Approved":
        return False
    if user_ctx.get("role") == "ADMIN":
        return True
    return can_view_invoice(user_ctx, inv) and has_permission(user_ctx, "can_download_exports")
