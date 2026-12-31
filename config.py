"""Application configuration loaded from environment variables (.env).

Keeping API keys and secrets in .env keeps them out of source code and GitHub.
"""

from __future__ import annotations

import os
import secrets
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


def _float_env(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except ValueError:
        return default


def _int_env(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


class Config:
    BASE_DIR = BASE_DIR
    DATABASE_PATH = BASE_DIR / "store.db"
    UPLOAD_FOLDER = BASE_DIR / "static" / "uploads"
    ALLOWED_IMAGE_EXTENSIONS = {"png", "jpg", "jpeg", "webp"}
    MAX_CONTENT_LENGTH = 5 * 1024 * 1024  # 5 MB upload limit

    # Flask session signing key (always override via .env in real deployments)
    SECRET_KEY = os.getenv("SECRET_KEY") or secrets.token_hex(32)

    # Safer cookie defaults
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.getenv("SESSION_COOKIE_SECURE", "0") == "1"

    # Admin owner seed credentials (read from .env)
    ADMIN_NAME = os.getenv("ADMIN_NAME", "Danish (Owner)")
    ADMIN_EMAIL = os.getenv("ADMIN_EMAIL", "admin@danishhobby.example")
    ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "ChangeMe123!")

    # Store demo shipping & inventory settings (MYR)
    SHIPPING_WEST_RM = _float_env("SHIPPING_WEST_RM", 8.00)
    SHIPPING_EAST_RM = _float_env("SHIPPING_EAST_RM", 15.00)
    FREE_SHIPPING_THRESHOLD_RM = _float_env("FREE_SHIPPING_THRESHOLD_RM", 300.00)
    LOW_STOCK_THRESHOLD = _int_env("LOW_STOCK_THRESHOLD", 3)

    # Payment gateway (SANDBOX ONLY for this educational project)
    PAYMENT_GATEWAY = os.getenv("PAYMENT_GATEWAY", "local_sandbox").strip().lower()
    SANDBOX_WEBHOOK_SECRET = os.getenv("SANDBOX_WEBHOOK_SECRET", "dev-sandbox-webhook-secret")

    # Optional real Malaysian sandbox keys (kept out of code)
    BILLPLZ_API_KEY = os.getenv("BILLPLZ_API_KEY", "")
    BILLPLZ_COLLECTION_ID = os.getenv("BILLPLZ_COLLECTION_ID", "")
    BILLPLZ_X_SIGNATURE_KEY = os.getenv("BILLPLZ_X_SIGNATURE_KEY", "")

    CHIP_BRAND_ID = os.getenv("CHIP_BRAND_ID", "")
    CHIP_SECRET_KEY = os.getenv("CHIP_SECRET_KEY", "")
    CHIP_PUBLIC_KEY = os.getenv("CHIP_PUBLIC_KEY", "")
