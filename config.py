"""Application configuration."""

import os
import uuid

FLASK_SECRET_KEY = os.environ.get("FLASK_SECRET_KEY") or ("CHANGE-ME-before-production-" + uuid.uuid4().hex)

GOOGLE_CLIENT_ID = (
    os.environ.get("GOOGLE_CLIENT_ID")
    or "524356808349-53on7u4ua96l5r7uiboemqnqd7j9kp48.apps.googleusercontent.com"
)
GOOGLE_CLIENT_SECRET = os.environ.get("GOOGLE_CLIENT_SECRET", "")

ADMIN_LOCAL_LOGIN = os.environ.get("ADMIN_LOCAL_LOGIN", "0") == "1"
COOKIE_SECURE = os.environ.get("COOKIE_SECURE", "0") == "1"
PORT = int(os.environ.get("PORT", 5000))
