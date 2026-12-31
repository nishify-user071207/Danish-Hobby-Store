"""Malaysian payment gateway adapter (SANDBOX MODE ONLY).

Supports:
- local_sandbox (default): built-in interactive FPX / Touch 'n Go eWallet / Card
  sandbox simulator with REAL HMAC-SHA256 webhook signature verification.
- billplz_sandbox: ready-to-connect Billplz Sandbox API v3 adapter
  (https://www.billplz-sandbox.com) reading keys strictly from .env.
- chip_sandbox: ready-to-connect CHIP Sandbox API adapter
  (https://gate.chip-in.asia) reading keys strictly from .env.

NO real charges are ever made.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
from typing import Any

import requests

from config import Config

PAYMENT_METHODS = {
    "fpx": {
        "label": "FPX Online Banking",
        "subtitle": "Maybank2u, CIMB Clicks, Public Bank, RHB, Hong Leong, Bank Islam (Sandbox)",
        "badge": "FPX",
    },
    "tng": {
        "label": "Touch 'n Go eWallet",
        "subtitle": "DuitNow QR / eWallet redirect simulation (Sandbox)",
        "badge": "TNG",
    },
    "card": {
        "label": "Credit / Debit Card",
        "subtitle": "Visa / Mastercard test payment — no real card numbers stored (Sandbox)",
        "badge": "CARD",
    },
}

FPX_BANKS = [
    "Maybank2u",
    "CIMB Clicks",
    "Public Bank",
    "RHB Now",
    "Hong Leong Connect",
    "Bank Islam",
    "AmOnline",
    "Alliance Online",
]


def sign_local_webhook(payload_bytes: bytes, secret: str | None = None) -> str:
    """Create HMAC-SHA256 hex signature for a webhook payload."""
    key = (secret if secret is not None else Config.SANDBOX_WEBHOOK_SECRET).encode("utf-8")
    return hmac.new(key, payload_bytes, hashlib.sha256).hexdigest()


def verify_local_webhook(payload_bytes: bytes, signature_header: str, secret: str | None = None) -> bool:
    """Verify HMAC-SHA256 webhook signature in constant time."""
    if not signature_header:
        return False
    expected = sign_local_webhook(payload_bytes, secret)
    return hmac.compare_digest(expected, signature_header.strip().lower())


def verify_billplz_x_signature(data: dict[str, Any], x_signature_key: str) -> bool:
    """Verify Billplz v3 X-Signature per official Billplz callback specification.

    Joins sorted key+value pairs (excluding x_signature) with '|' and computes
    HMAC-SHA256 using the merchant's X-Signature key from .env.
    """
    received = str(data.get("x_signature", "")).strip().lower()
    if not received or not x_signature_key:
        return False
    parts = []
    for k in sorted(data.keys()):
        if k == "x_signature":
            continue
        val = "" if data[k] is None else str(data[k])
        parts.append(f"{k}{val}")
    source = "|".join(parts)
    expected = hmac.new(
        x_signature_key.encode("utf-8"), source.encode("utf-8"), hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(expected, received)


def create_payment_session(
    order: dict[str, Any],
    callback_url: str,
    redirect_url: str,
    local_sandbox_url: str,
) -> dict[str, Any]:
    """Create a sandbox payment session and return redirect target + gateway ref."""
    gateway = Config.PAYMENT_GATEWAY

    if (
        gateway == "billplz_sandbox"
        and Config.BILLPLZ_API_KEY
        and Config.BILLPLZ_COLLECTION_ID
    ):
        amount_sen = int(round(float(order["total_rm"]) * 100))
        payload = {
            "collection_id": Config.BILLPLZ_COLLECTION_ID,
            "email": order["customer_email"],
            "mobile": order["customer_phone"],
            "name": order["customer_name"],
            "amount": amount_sen,
            "description": f"Danish Hobby Store Order {order['order_number']} (Sandbox)",
            "callback_url": callback_url,
            "redirect_url": redirect_url,
            "reference_1_label": "Order Number",
            "reference_1": order["order_number"],
        }
        resp = requests.post(
            "https://www.billplz-sandbox.com/api/v3/bills",
            auth=(Config.BILLPLZ_API_KEY, ""),
            data=payload,
            timeout=20,
        )
        resp.raise_for_status()
        bill = resp.json()
        return {
            "gateway": "billplz_sandbox",
            "payment_ref": bill.get("id", ""),
            "redirect_to": bill.get("url", local_sandbox_url),
        }

    if gateway == "chip_sandbox" and Config.CHIP_BRAND_ID and Config.CHIP_SECRET_KEY:
        amount_sen = int(round(float(order["total_rm"]) * 100))
        payload = {
            "brand_id": Config.CHIP_BRAND_ID,
            "client": {
                "email": order["customer_email"],
                "full_name": order["customer_name"],
                "phone": order["customer_phone"],
            },
            "purchase": {
                "currency": "MYR",
                "products": [
                    {
                        "name": f"Order {order['order_number']} (Sandbox)",
                        "price": amount_sen,
                    }
                ],
            },
            "success_redirect": redirect_url,
            "failure_redirect": redirect_url,
            "success_callback": callback_url,
            "reference": order["order_number"],
        }
        resp = requests.post(
            "https://gate.chip-in.asia/api/v1/purchases/",
            headers={"Authorization": f"Bearer {Config.CHIP_SECRET_KEY}"},
            json=payload,
            timeout=20,
        )
        resp.raise_for_status()
        purchase = resp.json()
        return {
            "gateway": "chip_sandbox",
            "payment_ref": purchase.get("id", ""),
            "redirect_to": purchase.get("checkout_url", local_sandbox_url),
        }

    # Default: built-in local signed sandbox simulator (zero API keys needed)
    payment_ref = f"SBX-{secrets.token_hex(6).upper()}"
    return {
        "gateway": "local_sandbox",
        "payment_ref": payment_ref,
        "redirect_to": local_sandbox_url,
    }


def build_signed_local_event(order_number: str, payment_ref: str, amount_rm: float, status: str, bank_or_channel: str = "") -> tuple[bytes, str]:
    """Produce raw JSON payload bytes and HMAC signature for the local sandbox callback."""
    payload = {
        "order_number": order_number,
        "payment_ref": payment_ref,
        "amount_rm": f"{float(amount_rm):.2f}",
        "status": status,  # 'paid' | 'failed' | 'cancelled'
        "channel": bank_or_channel,
        "gateway": "local_sandbox",
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    sig = sign_local_webhook(raw)
    return raw, sig
