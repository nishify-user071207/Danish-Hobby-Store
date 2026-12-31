"""Authentication, authorization, and CSRF helpers for Danish Hobby Store."""

from __future__ import annotations

import hmac
from functools import wraps
from typing import Callable

from flask import abort, flash, redirect, request, session, url_for

from db import get_db

# Malaysian states mapped strictly on the server so clients cannot spoof cheaper shipping
MALAYSIAN_STATES = [
    ("Johor", "west"),
    ("Kedah", "west"),
    ("Kelantan", "west"),
    ("Melaka", "west"),
    ("Negeri Sembilan", "west"),
    ("Pahang", "west"),
    ("Perak", "west"),
    ("Perlis", "west"),
    ("Pulau Pinang", "west"),
    ("Selangor", "west"),
    ("Terengganu", "west"),
    ("W.P. Kuala Lumpur", "west"),
    ("W.P. Putrajaya", "west"),
    ("Sabah", "east"),
    ("Sarawak", "east"),
    ("W.P. Labuan", "east"),
]

STATE_TO_REGION = dict(MALAYSIAN_STATES)


def get_current_user():
    """Return the logged-in user row or None."""
    user_id = session.get("user_id")
    if not user_id:
        return None
    db = get_db()
    user = db.execute(
        "SELECT id, name, email, role, phone, created_at FROM users WHERE id = ?",
        (user_id,),
    ).fetchone()
    if user is None:
        session.pop("user_id", None)
    return user


def login_required(view: Callable) -> Callable:
    @wraps(view)
    def wrapped(*args, **kwargs):
        if get_current_user() is None:
            flash("Please log in to access this page.", "warning")
            return redirect(url_for("login", next=request.full_path.rstrip("?")))
        return view(*args, **kwargs)

    return wrapped


def admin_required(view: Callable) -> Callable:
    @wraps(view)
    def wrapped(*args, **kwargs):
        user = get_current_user()
        if user is None:
            flash("Please log in with the owner account to access Admin.", "warning")
            return redirect(url_for("login", next=request.path))
        if user["role"] != "admin":
            abort(403)
        return view(*args, **kwargs)

    return wrapped


def verify_csrf_token() -> bool:
    """Compare submitted CSRF token against session token in constant time."""
    expected = session.get("csrf_token", "")
    provided = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token", "")
    if not expected or not provided:
        return False
    return hmac.compare_digest(expected, provided)


def is_safe_next_url(target: str | None) -> bool:
    """Allow only local relative redirects to prevent open-redirect bugs."""
    if not target:
        return False
    return target.startswith("/") and not target.startswith("//") and "\\" not in target
