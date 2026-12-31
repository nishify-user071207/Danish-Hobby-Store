"""Danish Hobby Store — Complete Gunpla Shop (Stages 1–4).

Educational student project, not a real store.
All RM prices, stock quantities, and payments (SANDBOX ONLY) are demo data.
"""

from __future__ import annotations

import json
import re
import secrets
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from flask import (
    Flask,
    abort,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from PIL import Image
from werkzeug.security import check_password_hash, generate_password_hash

from auth import (
    MALAYSIAN_STATES,
    STATE_TO_REGION,
    admin_required,
    get_current_user,
    is_safe_next_url,
    login_required,
    verify_csrf_token,
)
from config import Config
from db import close_db, connect, get_db, init_db
from payments import (
    FPX_BANKS,
    PAYMENT_METHODS,
    build_signed_local_event,
    create_payment_session,
    verify_billplz_x_signature,
    verify_local_webhook,
)
from seed import make_slug, seed_database

ORDER_STATUSES = [
    ("pending_payment", "Pending Payment"),
    ("processing", "Processing"),
    ("packed", "Packed"),
    ("shipped", "Shipped"),
    ("delivered", "Delivered"),
    ("cancelled", "Cancelled"),
]
ORDER_STATUS_MAP = dict(ORDER_STATUSES)
COURIERS = ["J&T Express", "PosLaju", "Ninja Van", "DHL eCommerce", "SPX Express", "GDEX", "Other"]
SERIES_OPTIONS = [
    "Gundam Build Fighters",
    "Gundam Build Fighters Try",
    "Gundam Build Fighters: GM's Counterattack",
    "Gundam Build Fighters Battlogue",
]
PREORDER_MAX_QTY = 5
PLACEHOLDER_URL = "/static/images/kits/placeholder.svg"


def create_app(test_config: dict[str, Any] | None = None) -> Flask:
    app = Flask(__name__)
    app.config.from_object(Config)
    if test_config:
        app.config.update(test_config)

    Config.UPLOAD_FOLDER.mkdir(parents=True, exist_ok=True)
    db_path = Path(app.config["DATABASE_PATH"])
    init_db(db_path)

    # Seed automatically when database is empty
    conn_check = connect(db_path)
    try:
        kit_count = conn_check.execute("SELECT COUNT(*) FROM kits").fetchone()[0]
    finally:
        conn_check.close()
    if kit_count == 0 and not test_config:
        seed_database()

    app.teardown_appcontext(close_db)

    # --- Helpers ---

    def db_get():
        from flask import g

        if "db" not in g:
            g.db = connect(Path(app.config["DATABASE_PATH"]))
        return g.db

    def get_cart_owner() -> tuple[int | None, str | None]:
        user = get_current_user()
        if user is not None:
            return int(user["id"]), None
        token = session.get("cart_token")
        if not token:
            token = secrets.token_hex(16)
            session["cart_token"] = token
        return None, token

    def get_cart_items() -> list[dict[str, Any]]:
        db = db_get()
        user = get_current_user()
        if user is not None:
            rows = db.execute(
                """
                SELECT ci.id AS cart_item_id, ci.quantity, k.*
                FROM cart_items ci
                JOIN kits k ON k.id = ci.kit_id
                WHERE ci.user_id = ? AND k.is_active = 1
                ORDER BY ci.id ASC
                """,
                (user["id"],),
            ).fetchall()
        else:
            token = session.get("cart_token")
            if not token:
                return []
            rows = db.execute(
                """
                SELECT ci.id AS cart_item_id, ci.quantity, k.*
                FROM cart_items ci
                JOIN kits k ON k.id = ci.kit_id
                WHERE ci.session_token = ? AND k.is_active = 1
                ORDER BY ci.id ASC
                """,
                (token,),
            ).fetchall()

        items = []
        for r in rows:
            d = dict(r)
            d["line_total_rm"] = round(float(d["price_rm"]) * int(d["quantity"]), 2)
            d["max_allowed"] = PREORDER_MAX_QTY if d["is_preorder"] else int(d["stock_qty"])
            items.append(d)
        return items

    def compute_shipping(subtotal_rm: float, region: str) -> float:
        if subtotal_rm <= 0:
            return 0.0
        if subtotal_rm >= float(app.config["FREE_SHIPPING_THRESHOLD_RM"]):
            return 0.0
        if region == "east":
            return float(app.config["SHIPPING_EAST_RM"])
        return float(app.config["SHIPPING_WEST_RM"])

    def merge_guest_cart_into_user(user_id: int) -> None:
        token = session.get("cart_token")
        if not token:
            return
        db = db_get()
        guest_rows = db.execute(
            "SELECT ci.id, ci.kit_id, ci.quantity, k.stock_qty, k.is_preorder "
            "FROM cart_items ci JOIN kits k ON k.id = ci.kit_id "
            "WHERE ci.session_token = ?",
            (token,),
        ).fetchall()
        for g in guest_rows:
            cap = PREORDER_MAX_QTY if g["is_preorder"] else int(g["stock_qty"])
            if cap <= 0:
                db.execute("DELETE FROM cart_items WHERE id = ?", (g["id"],))
                continue
            existing = db.execute(
                "SELECT id, quantity FROM cart_items WHERE user_id = ? AND kit_id = ?",
                (user_id, g["kit_id"]),
            ).fetchone()
            if existing:
                new_qty = min(cap, int(existing["quantity"]) + int(g["quantity"]))
                db.execute(
                    "UPDATE cart_items SET quantity = ?, updated_at = datetime('now') WHERE id = ?",
                    (new_qty, existing["id"]),
                )
                db.execute("DELETE FROM cart_items WHERE id = ?", (g["id"],))
            else:
                new_qty = min(cap, int(g["quantity"]))
                db.execute(
                    "UPDATE cart_items SET user_id = ?, session_token = NULL, quantity = ?, updated_at = datetime('now') WHERE id = ?",
                    (user_id, new_qty, g["id"]),
                )
        db.commit()

    def get_wishlist_kit_ids(user_id: int | None) -> set[int]:
        if not user_id:
            return set()
        rows = db_get().execute(
            "SELECT kit_id FROM wishlists WHERE user_id = ?", (user_id,)
        ).fetchall()
        return {int(r["kit_id"]) for r in rows}

    def stock_status_info(kit_row) -> dict[str, str]:
        qty = int(kit_row["stock_qty"])
        if kit_row["is_preorder"]:
            label = "Pre-Order"
            if kit_row["preorder_release"]:
                label = f"Pre-Order · {kit_row['preorder_release']}"
            return {"code": "preorder", "label": label, "css": "status-preorder"}
        if qty <= 0:
            return {"code": "out", "label": "Out of Stock", "css": "status-out"}
        if qty <= app.config["LOW_STOCK_THRESHOLD"]:
            return {"code": "low", "label": f"Low Stock ({qty} left)", "css": "status-low"}
        return {"code": "in", "label": f"In Stock ({qty})", "css": "status-in"}

    def apply_verified_payment_event(
        order_row,
        gateway: str,
        payment_ref: str,
        new_status: str,
        signature_valid: bool,
        payload_dict: dict[str, Any],
    ) -> tuple[bool, str]:
        """Record payment callback and safely update order status + stock once."""
        db = db_get()
        db.execute(
            """
            INSERT INTO payment_events (order_id, gateway, event_ref, status, signature_valid, payload_json)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                order_row["id"],
                gateway,
                payment_ref,
                new_status,
                1 if signature_valid else 0,
                json.dumps(payload_dict, ensure_ascii=False),
            ),
        )

        if not signature_valid:
            db.commit()
            return False, "Invalid callback signature."

        # Never downgrade an already-paid order
        if order_row["payment_status"] == "paid":
            db.commit()
            return True, "Order already marked as paid."

        # Verify expected amount when provided by the callback
        cb_amount = payload_dict.get("amount_rm")
        if cb_amount is not None:
            try:
                if abs(float(cb_amount) - float(order_row["total_rm"])) > 0.01:
                    db.commit()
                    return False, "Payment amount mismatch."
            except ValueError:
                db.commit()
                return False, "Malformed payment amount."

        if new_status == "paid":
            # Re-verify & decrement non-preorder stock atomically
            items = db.execute(
                "SELECT * FROM order_items WHERE order_id = ?", (order_row["id"],)
            ).fetchall()
            for item in items:
                if item["is_preorder"] or not item["kit_id"]:
                    continue
                cur = db.execute(
                    "UPDATE kits SET stock_qty = stock_qty - ?, updated_at = datetime('now') "
                    "WHERE id = ? AND stock_qty >= ?",
                    (item["quantity"], item["kit_id"], item["quantity"]),
                )
                if cur.rowcount == 0:
                    db.execute(
                        "UPDATE orders SET payment_status = 'failed', order_status = 'cancelled', "
                        "notes = ?, updated_at = datetime('now') WHERE id = ?",
                        (
                            f"Stock depleted before payment confirmation for {item['kit_number']}.",
                            order_row["id"],
                        ),
                    )
                    db.commit()
                    return False, f"Insufficient stock for {item['kit_name']}."

            db.execute(
                """
                UPDATE orders
                SET payment_status = 'paid',
                    order_status = 'processing',
                    payment_ref = CASE WHEN ? != '' THEN ? ELSE payment_ref END,
                    updated_at = datetime('now')
                WHERE id = ?
                """,
                (payment_ref, payment_ref, order_row["id"]),
            )
            db.commit()
            return True, "Payment verified and order confirmed."

        if new_status in ("failed", "cancelled"):
            db.execute(
                """
                UPDATE orders
                SET payment_status = 'failed',
                    order_status = CASE WHEN ? = 'cancelled' THEN 'cancelled' ELSE 'pending_payment' END,
                    updated_at = datetime('now')
                WHERE id = ?
                """,
                (new_status, order_row["id"]),
            )
            db.commit()
            return True, f"Payment marked as {new_status}."

        db.commit()
        return True, "Callback logged."

    def save_uploaded_image(file_storage) -> str | None:
        """Validate and save an admin-uploaded product photo safely."""
        if not file_storage or not file_storage.filename:
            return None
        filename = file_storage.filename
        if "." not in filename:
            raise ValueError("Uploaded file must have an image extension (.jpg, .png, .webp).")
        ext = filename.rsplit(".", 1)[1].lower()
        if ext not in app.config["ALLOWED_IMAGE_EXTENSIONS"]:
            raise ValueError("Only PNG, JPG, JPEG, or WEBP images are allowed.")

        # Verify file bytes are a real image using Pillow
        file_storage.stream.seek(0)
        try:
            with Image.open(file_storage.stream) as img:
                img.verify()
        except Exception as exc:
            raise ValueError("The uploaded file is not a valid image.") from exc

        file_storage.stream.seek(0)
        safe_name = f"{uuid.uuid4().hex}.{ext}"
        dest_dir = Path(app.config["UPLOAD_FOLDER"])
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest_path = dest_dir / safe_name

        # Re-encode through Pillow to strip suspicious metadata & cap width
        with Image.open(file_storage.stream) as img:
            if ext in ("jpg", "jpeg") and img.mode in ("RGBA", "LA", "P"):
                bg = Image.new("RGB", img.size, (255, 255, 255))
                if img.mode == "P":
                    img = img.convert("RGBA")
                bg.paste(img, mask=img.split()[-1] if "A" in img.mode else None)
                img = bg
            if img.width > 1200:
                new_h = int(img.height * (1200 / img.width))
                img = img.resize((1200, new_h), Image.Resampling.LANCZOS)
            save_fmt = "JPEG" if ext in ("jpg", "jpeg") else ext.upper()
            img.save(dest_path, format=save_fmt)

        return f"/static/uploads/{safe_name}"

    # --- Request hooks & template globals ---

    @app.before_request
    def security_checks() -> None:
        if "csrf_token" not in session:
            session["csrf_token"] = secrets.token_hex(24)

        # Protect all state-changing browser POST requests with CSRF token
        # (External payment webhooks authenticate via HMAC signatures instead)
        if request.method == "POST" and not request.path.startswith("/webhooks/"):
            if not verify_csrf_token():
                abort(400, description="Invalid or missing CSRF token. Please refresh and try again.")

    @app.after_request
    def set_security_headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "SAMEORIGIN"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        return response

    @app.context_processor
    def inject_globals() -> dict[str, Any]:
        user = get_current_user()
        cart_items = get_cart_items()
        cart_count = sum(int(i["quantity"]) for i in cart_items)
        return {
            "store_name": "Danish Hobby Store",
            "current_user": user,
            "cart_count": cart_count,
            "low_stock_threshold": app.config["LOW_STOCK_THRESHOLD"],
            "shipping_west_rm": app.config["SHIPPING_WEST_RM"],
            "shipping_east_rm": app.config["SHIPPING_EAST_RM"],
            "free_shipping_threshold_rm": app.config["FREE_SHIPPING_THRESHOLD_RM"],
            "payment_gateway_mode": app.config["PAYMENT_GATEWAY"],
            "csrf_token": session.get("csrf_token", ""),
            "order_status_map": ORDER_STATUS_MAP,
            "payment_methods_meta": PAYMENT_METHODS,
        }

    app.jinja_env.globals["stock_status_info"] = stock_status_info

    # --- STAGE 1: Catalog, Product Detail & Image Credits ---

    @app.route("/")
    def catalog():
        db = db_get()
        q = request.args.get("q", "").strip()
        grade = request.args.get("grade", "").strip().upper()
        series = request.args.get("series", "").strip()
        min_price = request.args.get("min_price", "").strip()
        max_price = request.args.get("max_price", "").strip()
        in_stock = request.args.get("in_stock", "").strip() == "1"
        preorder_only = request.args.get("preorder", "").strip() == "1"
        sort = request.args.get("sort", "default").strip()

        conditions = ["is_active = 1"]
        params: list[Any] = []

        if q:
            like = f"%{q}%"
            conditions.append(
                "(name LIKE ? OR kit_number LIKE ? OR model_code LIKE ? OR series LIKE ?)"
            )
            params.extend([like, like, like, like])

        if grade in {"HG", "RG", "MG"}:
            conditions.append("grade = ?")
            params.append(grade)
        else:
            grade = ""

        if series:
            conditions.append("series = ?")
            params.append(series)

        if min_price:
            try:
                conditions.append("price_rm >= ?")
                params.append(max(0.0, float(min_price)))
            except ValueError:
                min_price = ""

        if max_price:
            try:
                conditions.append("price_rm <= ?")
                params.append(max(0.0, float(max_price)))
            except ValueError:
                max_price = ""

        if in_stock:
            conditions.append("stock_qty > 0 AND is_preorder = 0")

        if preorder_only:
            conditions.append("is_preorder = 1")

        sort_map = {
            "default": "featured DESC, CASE grade WHEN 'HG' THEN 1 WHEN 'RG' THEN 2 WHEN 'MG' THEN 3 END, kit_number ASC",
            "kit_number": "kit_number ASC",
            "price_asc": "price_rm ASC, kit_number ASC",
            "price_desc": "price_rm DESC, kit_number ASC",
            "name_asc": "name ASC",
        }
        order_sql = sort_map.get(sort, sort_map["default"])
        if sort not in sort_map:
            sort = "default"

        kits = db.execute(
            f"SELECT * FROM kits WHERE {' AND '.join(conditions)} ORDER BY {order_sql}",
            params,
        ).fetchall()

        all_series = [
            r["series"]
            for r in db.execute(
                "SELECT DISTINCT series FROM kits WHERE is_active = 1 ORDER BY series ASC"
            ).fetchall()
        ]
        stats = db.execute(
            """
            SELECT
                COUNT(*) AS total,
                SUM(CASE WHEN grade = 'HG' THEN 1 ELSE 0 END) AS hg_count,
                SUM(CASE WHEN grade = 'RG' THEN 1 ELSE 0 END) AS rg_count,
                SUM(CASE WHEN grade = 'MG' THEN 1 ELSE 0 END) AS mg_count,
                SUM(CASE WHEN is_preorder = 1 THEN 1 ELSE 0 END) AS preorder_count
            FROM kits WHERE is_active = 1
            """
        ).fetchone()

        user = get_current_user()
        wishlist_ids = get_wishlist_kit_ids(user["id"] if user else None)
        filters_active = any([q, grade, series, min_price, max_price, in_stock, preorder_only])

        return render_template(
            "catalog.html",
            kits=kits,
            all_series=all_series,
            stats=stats,
            q=q,
            grade=grade,
            series=series,
            min_price=min_price,
            max_price=max_price,
            in_stock=in_stock,
            preorder_only=preorder_only,
            sort=sort,
            filters_active=filters_active,
            wishlist_ids=wishlist_ids,
        )

    @app.route("/kit/<slug>")
    def product_detail(slug: str):
        db = db_get()
        kit = db.execute(
            "SELECT * FROM kits WHERE slug = ? AND is_active = 1", (slug,)
        ).fetchone()
        if kit is None:
            abort(404)

        try:
            gallery = json.loads(kit["gallery_json"] or "[]")
        except json.JSONDecodeError:
            gallery = []
        if not gallery:
            gallery = [
                {
                    "url": kit["image_url"],
                    "caption": f"{kit['kit_number']} {kit['name']}",
                    "credit_url": kit["image_credit_url"],
                    "source_name": kit["image_source_name"],
                }
            ]

        related = db.execute(
            """
            SELECT * FROM kits
            WHERE is_active = 1 AND id != ?
            ORDER BY
                CASE WHEN series = ? THEN 0 ELSE 1 END,
                CASE WHEN grade = ? THEN 0 ELSE 1 END,
                featured DESC, kit_number ASC
            LIMIT 4
            """,
            (kit["id"], kit["series"], kit["grade"]),
        ).fetchall()

        user = get_current_user()
        in_wishlist = False
        if user:
            in_wishlist = (
                db.execute(
                    "SELECT 1 FROM wishlists WHERE user_id = ? AND kit_id = ?",
                    (user["id"], kit["id"]),
                ).fetchone()
                is not None
            )

        return render_template(
            "product.html",
            kit=kit,
            gallery=gallery,
            related=related,
            in_wishlist=in_wishlist,
            preorder_max_qty=PREORDER_MAX_QTY,
        )

    @app.route("/image-credits")
    def image_credits():
        kits = db_get().execute(
            "SELECT kit_number, name, grade, scale, slug, image_url, image_credit_url, image_source_name "
            "FROM kits WHERE is_active = 1 "
            "ORDER BY CASE grade WHEN 'HG' THEN 1 WHEN 'RG' THEN 2 WHEN 'MG' THEN 3 END, kit_number ASC"
        ).fetchall()
        wiki_count = sum(1 for k in kits if "Wiki" in (k["image_source_name"] or ""))
        return render_template(
            "image_credits.html",
            kits=kits,
            wiki_count=wiki_count,
            placeholder_count=len(kits) - wiki_count,
        )

    # --- STAGE 2: Accounts, Cart, Wishlist & Alerts ---

    @app.route("/register", methods=["GET", "POST"])
    def register():
        if get_current_user():
            return redirect(url_for("account"))
        if request.method == "POST":
            name = request.form.get("name", "").strip()
            email = request.form.get("email", "").strip().lower()
            phone = request.form.get("phone", "").strip()
            password = request.form.get("password", "")
            confirm = request.form.get("confirm_password", "")

            if len(name) < 2:
                flash("Please enter your full name.", "error")
            elif not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
                flash("Please enter a valid email address.", "error")
            elif len(password) < 8:
                flash("Password must be at least 8 characters long.", "error")
            elif password != confirm:
                flash("Passwords do not match.", "error")
            else:
                db = db_get()
                existing = db.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
                if existing:
                    flash("An account with that email already exists. Please log in.", "warning")
                else:
                    pw_hash = generate_password_hash(password, method="scrypt")
                    cur = db.execute(
                        "INSERT INTO users (name, email, password_hash, role, phone) VALUES (?, ?, ?, 'customer', ?)",
                        (name, email, pw_hash, phone),
                    )
                    db.commit()
                    session.clear()
                    session["user_id"] = cur.lastrowid
                    session["csrf_token"] = secrets.token_hex(24)
                    flash("Welcome to Danish Hobby Store! Your account has been created.", "success")
                    return redirect(url_for("account"))

        return render_template("auth_register.html")

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if get_current_user():
            return redirect(url_for("account"))
        next_url = request.args.get("next") or request.form.get("next") or ""
        if request.method == "POST":
            email = request.form.get("email", "").strip().lower()
            password = request.form.get("password", "")
            db = db_get()
            user = db.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
            if user is None or not check_password_hash(user["password_hash"], password):
                flash("Invalid email or password.", "error")
            else:
                old_cart_token = session.get("cart_token")
                session.clear()
                session["user_id"] = user["id"]
                session["csrf_token"] = secrets.token_hex(24)
                if old_cart_token:
                    session["cart_token"] = old_cart_token
                    merge_guest_cart_into_user(int(user["id"]))
                    session.pop("cart_token", None)
                flash(f"Welcome back, {user['name']}!", "success")
                if is_safe_next_url(next_url):
                    return redirect(next_url)
                if user["role"] == "admin":
                    return redirect(url_for("admin_dashboard"))
                return redirect(url_for("catalog"))
        return render_template("auth_login.html", next_url=next_url)

    @app.route("/logout", methods=["POST"])
    def logout():
        session.clear()
        flash("You have been logged out.", "info")
        return redirect(url_for("catalog"))

    @app.route("/account")
    @login_required
    def account():
        user = get_current_user()
        db = db_get()
        orders = db.execute(
            "SELECT * FROM orders WHERE user_id = ? ORDER BY created_at DESC LIMIT 20",
            (user["id"],),
        ).fetchall()
        wishlist_count = db.execute(
            "SELECT COUNT(*) FROM wishlists w JOIN kits k ON k.id = w.kit_id WHERE w.user_id = ? AND k.is_active = 1",
            (user["id"],),
        ).fetchone()[0]
        alerts = db.execute(
            """
            SELECT sa.*, k.name AS kit_name, k.kit_number, k.slug
            FROM stock_alerts sa
            JOIN kits k ON k.id = sa.kit_id
            WHERE sa.user_id = ? OR sa.email = ?
            ORDER BY sa.created_at DESC
            """,
            (user["id"], user["email"]),
        ).fetchall()
        return render_template(
            "account.html",
            orders=orders,
            wishlist_count=wishlist_count,
            alerts=alerts,
        )

    @app.route("/cart")
    def cart_view():
        items = get_cart_items()
        region = request.args.get("region", session.get("shipping_region", "west")).lower()
        if region not in ("west", "east"):
            region = "west"
        session["shipping_region"] = region
        subtotal_rm = round(sum(float(i["line_total_rm"]) for i in items), 2)
        shipping_rm = compute_shipping(subtotal_rm, region)
        total_rm = round(subtotal_rm + shipping_rm, 2)
        remaining_for_free = max(0.0, round(float(app.config["FREE_SHIPPING_THRESHOLD_RM"]) - subtotal_rm, 2))
        return render_template(
            "cart.html",
            items=items,
            region=region,
            subtotal_rm=subtotal_rm,
            shipping_rm=shipping_rm,
            total_rm=total_rm,
            remaining_for_free=remaining_for_free,
        )

    @app.route("/cart/add", methods=["POST"])
    def cart_add():
        db = db_get()
        try:
            kit_id = int(request.form.get("kit_id", "0"))
            qty = max(1, int(request.form.get("quantity", "1")))
        except ValueError:
            flash("Invalid kit or quantity.", "error")
            return redirect(request.referrer or url_for("catalog"))

        kit = db.execute("SELECT * FROM kits WHERE id = ? AND is_active = 1", (kit_id,)).fetchone()
        if kit is None:
            flash("Kit not found.", "error")
            return redirect(url_for("catalog"))

        cap = PREORDER_MAX_QTY if kit["is_preorder"] else int(kit["stock_qty"])
        if cap <= 0:
            flash(f"{kit['name']} is currently out of stock. Subscribe for a restock alert below!", "warning")
            return redirect(url_for("product_detail", slug=kit["slug"]))

        user_id, cart_token = get_cart_owner()
        if user_id is not None:
            existing = db.execute(
                "SELECT id, quantity FROM cart_items WHERE user_id = ? AND kit_id = ?",
                (user_id, kit_id),
            ).fetchone()
        else:
            existing = db.execute(
                "SELECT id, quantity FROM cart_items WHERE session_token = ? AND kit_id = ?",
                (cart_token, kit_id),
            ).fetchone()

        if existing:
            new_qty = min(cap, int(existing["quantity"]) + qty)
            db.execute(
                "UPDATE cart_items SET quantity = ?, updated_at = datetime('now') WHERE id = ?",
                (new_qty, existing["id"]),
            )
        else:
            new_qty = min(cap, qty)
            db.execute(
                "INSERT INTO cart_items (user_id, session_token, kit_id, quantity) VALUES (?, ?, ?, ?)",
                (user_id, cart_token, kit_id, new_qty),
            )
        db.commit()
        tag = "Pre-order added" if kit["is_preorder"] else "Added to cart"
        flash(f"{tag}: {kit['name']} (qty {new_qty}).", "success")
        if request.form.get("redirect_to") == "cart":
            return redirect(url_for("cart_view"))
        return redirect(request.referrer or url_for("cart_view"))

    @app.route("/cart/update", methods=["POST"])
    def cart_update():
        db = db_get()
        try:
            cart_item_id = int(request.form.get("cart_item_id", "0"))
            qty = int(request.form.get("quantity", "1"))
        except ValueError:
            flash("Invalid quantity.", "error")
            return redirect(url_for("cart_view"))

        user_id, cart_token = get_cart_owner()
        if user_id is not None:
            row = db.execute(
                "SELECT ci.id, k.stock_qty, k.is_preorder, k.name FROM cart_items ci JOIN kits k ON k.id = ci.kit_id "
                "WHERE ci.id = ? AND ci.user_id = ?",
                (cart_item_id, user_id),
            ).fetchone()
        else:
            row = db.execute(
                "SELECT ci.id, k.stock_qty, k.is_preorder, k.name FROM cart_items ci JOIN kits k ON k.id = ci.kit_id "
                "WHERE ci.id = ? AND ci.session_token = ?",
                (cart_item_id, cart_token),
            ).fetchone()

        if row is None:
            flash("Cart item not found.", "error")
            return redirect(url_for("cart_view"))

        if qty <= 0:
            db.execute("DELETE FROM cart_items WHERE id = ?", (cart_item_id,))
            db.commit()
            flash(f"Removed {row['name']} from your cart.", "info")
            return redirect(url_for("cart_view"))

        cap = PREORDER_MAX_QTY if row["is_preorder"] else int(row["stock_qty"])
        if cap <= 0:
            db.execute("DELETE FROM cart_items WHERE id = ?", (cart_item_id,))
            db.commit()
            flash(f"{row['name']} is now out of stock and was removed from your cart.", "warning")
            return redirect(url_for("cart_view"))

        final_qty = min(qty, cap)
        db.execute(
            "UPDATE cart_items SET quantity = ?, updated_at = datetime('now') WHERE id = ?",
            (final_qty, cart_item_id),
        )
        db.commit()
        if final_qty < qty:
            flash(f"Quantity for {row['name']} capped at {final_qty} (maximum available).", "warning")
        else:
            flash("Cart updated.", "success")
        return redirect(url_for("cart_view"))

    @app.route("/cart/remove", methods=["POST"])
    def cart_remove():
        db = db_get()
        try:
            cart_item_id = int(request.form.get("cart_item_id", "0"))
        except ValueError:
            return redirect(url_for("cart_view"))

        user_id, cart_token = get_cart_owner()
        if user_id is not None:
            db.execute(
                "DELETE FROM cart_items WHERE id = ? AND user_id = ?",
                (cart_item_id, user_id),
            )
        else:
            db.execute(
                "DELETE FROM cart_items WHERE id = ? AND session_token = ?",
                (cart_item_id, cart_token),
            )
        db.commit()
        flash("Item removed from cart.", "info")
        return redirect(url_for("cart_view"))

    @app.route("/wishlist")
    @login_required
    def wishlist_view():
        user = get_current_user()
        kits = db_get().execute(
            """
            SELECT k.* FROM wishlists w
            JOIN kits k ON k.id = w.kit_id
            WHERE w.user_id = ? AND k.is_active = 1
            ORDER BY w.created_at DESC
            """,
            (user["id"],),
        ).fetchall()
        return render_template("wishlist.html", kits=kits)

    @app.route("/wishlist/toggle/<int:kit_id>", methods=["POST"])
    @login_required
    def wishlist_toggle(kit_id: int):
        user = get_current_user()
        db = db_get()
        kit = db.execute("SELECT id, name FROM kits WHERE id = ? AND is_active = 1", (kit_id,)).fetchone()
        if kit is None:
            abort(404)
        existing = db.execute(
            "SELECT id FROM wishlists WHERE user_id = ? AND kit_id = ?",
            (user["id"], kit_id),
        ).fetchone()
        if existing:
            db.execute("DELETE FROM wishlists WHERE id = ?", (existing["id"],))
            db.commit()
            flash(f"Removed {kit['name']} from your wishlist.", "info")
        else:
            db.execute(
                "INSERT INTO wishlists (user_id, kit_id) VALUES (?, ?)",
                (user["id"], kit_id),
            )
            db.commit()
            flash(f"Saved {kit['name']} to your wishlist!", "success")
        return redirect(request.referrer or url_for("wishlist_view"))

    @app.route("/alerts/subscribe", methods=["POST"])
    def subscribe_alert():
        db = db_get()
        try:
            kit_id = int(request.form.get("kit_id", "0"))
        except ValueError:
            abort(400)
        kit = db.execute("SELECT id, name, slug, is_preorder FROM kits WHERE id = ? AND is_active = 1", (kit_id,)).fetchone()
        if kit is None:
            abort(404)

        user = get_current_user()
        email = (request.form.get("email", "").strip().lower()) or (user["email"] if user else "")
        alert_type = request.form.get("alert_type", "preorder" if kit["is_preorder"] else "restock")
        if alert_type not in ("restock", "preorder"):
            alert_type = "restock"

        if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
            flash("Please enter a valid email address for the alert.", "error")
            return redirect(url_for("product_detail", slug=kit["slug"]))

        db.execute(
            """
            INSERT OR IGNORE INTO stock_alerts (kit_id, user_id, email, alert_type)
            VALUES (?, ?, ?, ?)
            """,
            (kit_id, user["id"] if user else None, email, alert_type),
        )
        db.commit()
        msg = "pre-order update alert" if alert_type == "preorder" else "back-in-stock alert"
        flash(f"Demo {msg} saved for {email} ({kit['name']}).", "success")
        return redirect(url_for("product_detail", slug=kit["slug"]))

    # --- STAGE 3: Checkout, Sandbox Payment, Webhooks & Tracking ---

    @app.route("/checkout", methods=["GET", "POST"])
    def checkout():
        items = get_cart_items()
        if not items:
            flash("Your cart is empty. Add a Gunpla kit first!", "warning")
            return redirect(url_for("catalog"))

        user = get_current_user()
        selected_state = request.form.get("state", "Selangor") if request.method == "POST" else "Selangor"
        region = STATE_TO_REGION.get(selected_state, session.get("shipping_region", "west"))
        subtotal_rm = round(sum(float(i["price_rm"]) * int(i["quantity"]) for i in items), 2)
        shipping_rm = compute_shipping(subtotal_rm, region)
        total_rm = round(subtotal_rm + shipping_rm, 2)

        if request.method == "POST":
            name = request.form.get("customer_name", "").strip()
            email = request.form.get("customer_email", "").strip().lower()
            phone = request.form.get("customer_phone", "").strip()
            addr1 = request.form.get("address_line1", "").strip()
            addr2 = request.form.get("address_line2", "").strip()
            city = request.form.get("city", "").strip()
            postcode = request.form.get("postcode", "").strip()
            state = request.form.get("state", "").strip()
            method = request.form.get("payment_method", "").strip().lower()

            if len(name) < 2 or not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email) or len(phone) < 7:
                flash("Please complete valid contact details (name, email, phone).", "error")
            elif not addr1 or not city or not re.match(r"^\d{5}$", postcode) or state not in STATE_TO_REGION:
                flash("Please enter a valid Malaysian delivery address (5-digit postcode and state).", "error")
            elif method not in PAYMENT_METHODS:
                flash("Please select a valid sandbox payment method.", "error")
            else:
                db = db_get()
                # Re-read live DB prices and stock on the SERVER (never trust form values!)
                fresh_items = []
                stock_error = None
                for ci in items:
                    k = db.execute("SELECT * FROM kits WHERE id = ? AND is_active = 1", (ci["id"],)).fetchone()
                    if k is None:
                        stock_error = f"{ci['name']} is no longer available."
                        break
                    qty = int(ci["quantity"])
                    if not k["is_preorder"] and qty > int(k["stock_qty"]):
                        stock_error = f"Only {k['stock_qty']} left for {k['name']}. Please update your cart."
                        break
                    if k["is_preorder"] and qty > PREORDER_MAX_QTY:
                        stock_error = f"Maximum {PREORDER_MAX_QTY} pre-order units per item for {k['name']}."
                        break
                    fresh_items.append((k, qty))

                if stock_error:
                    flash(stock_error, "error")
                    return redirect(url_for("cart_view"))

                region = STATE_TO_REGION[state]
                subtotal_rm = round(sum(float(k["price_rm"]) * q for k, q in fresh_items), 2)
                shipping_rm = compute_shipping(subtotal_rm, region)
                total_rm = round(subtotal_rm + shipping_rm, 2)
                has_preorder = 1 if any(k["is_preorder"] for k, _ in fresh_items) else 0

                order_number = f"DHS-{datetime.now().strftime('%Y%m%d')}-{secrets.token_hex(3).upper()}"

                cur = db.execute(
                    """
                    INSERT INTO orders (
                        order_number, user_id, customer_name, customer_email, customer_phone,
                        address_line1, address_line2, city, postcode, state, region,
                        subtotal_rm, shipping_rm, total_rm, payment_method, payment_gateway,
                        payment_status, order_status, has_preorder
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', 'pending_payment', ?)
                    """,
                    (
                        order_number,
                        user["id"] if user else None,
                        name,
                        email,
                        phone,
                        addr1,
                        addr2,
                        city,
                        postcode,
                        state,
                        region,
                        subtotal_rm,
                        shipping_rm,
                        total_rm,
                        method,
                        app.config["PAYMENT_GATEWAY"],
                        has_preorder,
                    ),
                )
                order_id = cur.lastrowid

                for k, q in fresh_items:
                    line_total = round(float(k["price_rm"]) * q, 2)
                    db.execute(
                        """
                        INSERT INTO order_items (
                            order_id, kit_id, kit_name, kit_number, unit_price_rm,
                            quantity, line_total_rm, is_preorder
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (order_id, k["id"], k["name"], k["kit_number"], k["price_rm"], q, line_total, k["is_preorder"]),
                    )

                # Clear cart after creating pending order
                user_id, cart_token = get_cart_owner()
                if user_id is not None:
                    db.execute("DELETE FROM cart_items WHERE user_id = ?", (user_id,))
                elif cart_token:
                    db.execute("DELETE FROM cart_items WHERE session_token = ?", (cart_token,))
                db.commit()

                # Remember guest's order numbers inside their own session so they can view receipts
                owned = session.get("guest_orders", [])
                if order_number not in owned:
                    owned.append(order_number)
                    session["guest_orders"] = owned[-20:]

                order_row = db.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
                local_url = url_for("sandbox_payment_page", order_number=order_number)
                try:
                    gw_info = create_payment_session(
                        dict(order_row),
                        callback_url=url_for(
                            "payment_webhook",
                            gateway=app.config["PAYMENT_GATEWAY"],
                            _external=True,
                        ),
                        redirect_url=url_for("order_detail", order_number=order_number, _external=True),
                        local_sandbox_url=local_url,
                    )
                    db.execute(
                        "UPDATE orders SET payment_gateway = ?, payment_ref = ? WHERE id = ?",
                        (gw_info["gateway"], gw_info["payment_ref"], order_id),
                    )
                    db.commit()
                    return redirect(gw_info["redirect_to"])
                except Exception as exc:
                    flash(f"External sandbox gateway unreachable ({exc}). Redirecting to built-in signed sandbox.", "warning")
                    return redirect(local_url)

        return render_template(
            "checkout.html",
            items=items,
            states=MALAYSIAN_STATES,
            selected_state=selected_state,
            region=region,
            subtotal_rm=subtotal_rm,
            shipping_rm=shipping_rm,
            total_rm=total_rm,
            payment_methods=PAYMENT_METHODS,
            fpx_banks=FPX_BANKS,
            user=user,
        )

    @app.route("/payment/sandbox/<order_number>", methods=["GET", "POST"])
    def sandbox_payment_page(order_number: str):
        db = db_get()
        order = db.execute("SELECT * FROM orders WHERE order_number = ?", (order_number,)).fetchone()
        if order is None:
            abort(404)

        user = get_current_user()
        allowed = (
            (user and (user["role"] == "admin" or order["user_id"] == user["id"]))
            or (order_number in session.get("guest_orders", []))
        )
        if not allowed:
            abort(403)

        if request.method == "POST":
            action = request.form.get("action", "failed").lower()
            channel = request.form.get("channel", "")
            status = "paid" if action == "approve" else ("cancelled" if action == "cancel" else "failed")

            raw_bytes, signature = build_signed_local_event(
                order_number=order["order_number"],
                payment_ref=order["payment_ref"] or f"SBX-{secrets.token_hex(4).upper()}",
                amount_rm=order["total_rm"],
                status=status,
                bank_or_channel=channel or order["payment_method"].upper(),
            )
            # Route through the SAME cryptographic verification logic used by webhooks
            payload = json.loads(raw_bytes.decode("utf-8"))
            sig_ok = verify_local_webhook(raw_bytes, signature)
            ok, msg = apply_verified_payment_event(
                order, "local_sandbox", payload["payment_ref"], status, sig_ok, payload
            )
            if status == "paid" and ok:
                flash("Sandbox payment approved & HMAC signature verified! Order confirmed.", "success")
            elif status == "cancelled":
                flash("Sandbox payment cancelled.", "info")
            else:
                flash(msg or "Sandbox payment declined (simulated failure).", "warning")
            return redirect(url_for("order_detail", order_number=order_number))

        items = db.execute("SELECT * FROM order_items WHERE order_id = ?", (order["id"],)).fetchall()
        return render_template(
            "payment_sandbox.html",
            order=order,
            items=items,
            fpx_banks=FPX_BANKS,
        )

    @app.route("/webhooks/payment/<gateway>", methods=["POST"])
    def payment_webhook(gateway: str):
        """Verified server-to-server payment callback endpoint."""
        db = db_get()
        gateway = gateway.lower()

        if gateway == "local_sandbox":
            raw_bytes = request.get_data(cache=True)
            sig = request.headers.get("X-Sandbox-Signature", "")
            sig_ok = verify_local_webhook(raw_bytes, sig)
            try:
                payload = json.loads(raw_bytes.decode("utf-8") or "{}")
            except json.JSONDecodeError:
                return jsonify({"ok": False, "error": "Invalid JSON"}), 400
            order_number = str(payload.get("order_number", "")).strip()
            order = db.execute("SELECT * FROM orders WHERE order_number = ?", (order_number,)).fetchone()
            if order is None:
                return jsonify({"ok": False, "error": "Order not found"}), 404
            ok, msg = apply_verified_payment_event(
                order,
                "local_sandbox",
                str(payload.get("payment_ref", "")),
                str(payload.get("status", "failed")).lower(),
                sig_ok,
                payload,
            )
            if not sig_ok:
                return jsonify({"ok": False, "error": "Invalid signature"}), 400
            return jsonify({"ok": ok, "message": msg}), (200 if ok else 409)

        if gateway == "billplz_sandbox":
            data = request.form.to_dict()
            sig_ok = verify_billplz_x_signature(data, app.config["BILLPLZ_X_SIGNATURE_KEY"])
            order_number = data.get("reference_1", "").strip()
            order = db.execute("SELECT * FROM orders WHERE order_number = ?", (order_number,)).fetchone()
            if order is None:
                return jsonify({"ok": False, "error": "Order not found"}), 404
            paid_flag = str(data.get("paid", "")).lower() == "true"
            status = "paid" if paid_flag else "failed"
            ok, msg = apply_verified_payment_event(
                order, "billplz_sandbox", data.get("id", ""), status, sig_ok, data
            )
            if not sig_ok:
                return jsonify({"ok": False, "error": "Invalid Billplz X-Signature"}), 400
            return jsonify({"ok": ok, "message": msg}), 200

        return jsonify({"ok": False, "error": "Unsupported gateway"}), 400

    @app.route("/orders")
    @login_required
    def order_history():
        user = get_current_user()
        orders = db_get().execute(
            "SELECT * FROM orders WHERE user_id = ? ORDER BY created_at DESC",
            (user["id"],),
        ).fetchall()
        return render_template("orders.html", orders=orders)

    @app.route("/orders/<order_number>")
    def order_detail(order_number: str):
        db = db_get()
        order = db.execute("SELECT * FROM orders WHERE order_number = ?", (order_number,)).fetchone()
        if order is None:
            abort(404)

        user = get_current_user()
        verified_track = order_number in session.get("guest_orders", [])
        allowed = (
            (user and (user["role"] == "admin" or order["user_id"] == user["id"]))
            or verified_track
        )
        if not allowed:
            flash("Please log in or verify your order number + email on the Track Order page.", "warning")
            return redirect(url_for("track_order", order_number=order_number))

        items = db.execute("SELECT * FROM order_items WHERE order_id = ?", (order["id"],)).fetchall()
        events = db.execute(
            "SELECT * FROM payment_events WHERE order_id = ? ORDER BY created_at DESC",
            (order["id"],),
        ).fetchall()
        steps = ["pending_payment", "processing", "packed", "shipped", "delivered"]
        current_step_idx = steps.index(order["order_status"]) if order["order_status"] in steps else -1
        return render_template(
            "order_detail.html",
            order=order,
            items=items,
            events=events,
            steps=steps,
            current_step_idx=current_step_idx,
        )

    @app.route("/track", methods=["GET", "POST"])
    def track_order():
        prefill_num = request.args.get("order_number", "").strip().upper()
        if request.method == "POST":
            order_number = request.form.get("order_number", "").strip().upper()
            email = request.form.get("email", "").strip().lower()
            order = db_get().execute(
                "SELECT order_number FROM orders WHERE order_number = ? AND lower(customer_email) = ?",
                (order_number, email),
            ).fetchone()
            if order is None:
                flash("No order matched that order number and email address.", "error")
            else:
                owned = session.get("guest_orders", [])
                if order_number not in owned:
                    owned.append(order_number)
                    session["guest_orders"] = owned[-20:]
                return redirect(url_for("order_detail", order_number=order_number))
        return render_template("track_order.html", prefill_num=prefill_num)

    # --- STAGE 4: Owner Admin Panel ---

    @app.route("/admin")
    @admin_required
    def admin_dashboard():
        db = db_get()
        summary = db.execute(
            """
            SELECT
                COALESCE(SUM(CASE WHEN payment_status = 'paid' THEN total_rm ELSE 0 END), 0) AS revenue_rm,
                COUNT(*) AS total_orders,
                SUM(CASE WHEN payment_status = 'paid' THEN 1 ELSE 0 END) AS paid_orders,
                SUM(CASE WHEN order_status IN ('processing', 'packed') THEN 1 ELSE 0 END) AS to_fulfill
            FROM orders
            """
        ).fetchone()
        kit_summary = db.execute(
            """
            SELECT
                COUNT(*) AS total_kits,
                SUM(CASE WHEN is_active = 1 AND is_preorder = 0 AND stock_qty = 0 THEN 1 ELSE 0 END) AS out_of_stock,
                SUM(CASE WHEN is_active = 1 AND is_preorder = 0 AND stock_qty > 0 AND stock_qty <= ? THEN 1 ELSE 0 END) AS low_stock
            FROM kits
            """,
            (app.config["LOW_STOCK_THRESHOLD"],),
        ).fetchone()
        alert_count = db.execute("SELECT COUNT(*) FROM stock_alerts WHERE notified = 0").fetchone()[0]

        low_stock_kits = db.execute(
            """
            SELECT * FROM kits
            WHERE is_active = 1 AND is_preorder = 0 AND stock_qty <= ?
            ORDER BY stock_qty ASC, kit_number ASC
            LIMIT 12
            """,
            (app.config["LOW_STOCK_THRESHOLD"],),
        ).fetchall()
        recent_orders = db.execute(
            "SELECT * FROM orders ORDER BY created_at DESC LIMIT 8"
        ).fetchall()
        recent_alerts = db.execute(
            """
            SELECT sa.*, k.kit_number, k.name AS kit_name
            FROM stock_alerts sa JOIN kits k ON k.id = sa.kit_id
            WHERE sa.notified = 0
            ORDER BY sa.created_at DESC LIMIT 8
            """
        ).fetchall()

        return render_template(
            "admin/dashboard.html",
            summary=summary,
            kit_summary=kit_summary,
            alert_count=alert_count,
            low_stock_kits=low_stock_kits,
            recent_orders=recent_orders,
            recent_alerts=recent_alerts,
        )

    @app.route("/admin/products")
    @admin_required
    def admin_products():
        q = request.args.get("q", "").strip()
        stock_filter = request.args.get("stock", "").strip()
        conditions = ["1=1"]
        params: list[Any] = []
        if q:
            like = f"%{q}%"
            conditions.append("(name LIKE ? OR kit_number LIKE ? OR model_code LIKE ?)")
            params.extend([like, like, like])
        if stock_filter == "low":
            conditions.append("is_preorder = 0 AND stock_qty <= ?")
            params.append(app.config["LOW_STOCK_THRESHOLD"])
        elif stock_filter == "hidden":
            conditions.append("is_active = 0")

        kits = db_get().execute(
            f"SELECT * FROM kits WHERE {' AND '.join(conditions)} ORDER BY is_active DESC, CASE grade WHEN 'HG' THEN 1 WHEN 'RG' THEN 2 WHEN 'MG' THEN 3 END, kit_number ASC",
            params,
        ).fetchall()
        return render_template("admin/products.html", kits=kits, q=q, stock_filter=stock_filter)

    @app.route("/admin/products/new", methods=["GET", "POST"])
    @admin_required
    def admin_product_new():
        if request.method == "POST":
            kit_number = request.form.get("kit_number", "").strip().upper()
            name = request.form.get("name", "").strip()
            model_code = request.form.get("model_code", "").strip()
            grade = request.form.get("grade", "HG").strip().upper()
            scale = request.form.get("scale", "1/144").strip()
            series = request.form.get("series", SERIES_OPTIONS[0]).strip()
            description = request.form.get("description", "").strip()
            is_preorder = 1 if request.form.get("is_preorder") == "1" else 0
            preorder_release = request.form.get("preorder_release", "").strip()
            featured = 1 if request.form.get("featured") == "1" else 0
            image_url = request.form.get("image_url", "").strip() or PLACEHOLDER_URL
            credit_url = request.form.get("image_credit_url", "").strip()
            source_name = request.form.get("image_source_name", "").strip() or "Owner Upload / Manual"

            try:
                price_rm = max(0.0, float(request.form.get("price_rm", "0")))
                stock_qty = max(0, int(request.form.get("stock_qty", "0")))
            except ValueError:
                flash("Price and stock must be valid numbers.", "error")
                return render_template("admin/product_form.html", kit=None, series_options=SERIES_OPTIONS)

            if not kit_number or not name or grade not in ("HG", "RG", "MG"):
                flash("Please fill in kit number, name, and a valid grade (HG/RG/MG).", "error")
                return render_template("admin/product_form.html", kit=None, series_options=SERIES_OPTIONS)

            try:
                uploaded = save_uploaded_image(request.files.get("photo_file"))
                if uploaded:
                    image_url = uploaded
                    source_name = "Admin Upload"
            except ValueError as exc:
                flash(str(exc), "error")
                return render_template("admin/product_form.html", kit=None, series_options=SERIES_OPTIONS)

            slug = make_slug(kit_number, name)
            db = db_get()
            if db.execute("SELECT 1 FROM kits WHERE slug = ?", (slug,)).fetchone():
                slug = f"{slug}-{secrets.token_hex(2)}"

            line = "HGBF" if grade == "HG" else grade
            gallery = [{"url": image_url, "caption": f"{kit_number} {name}", "credit_url": credit_url, "source_name": source_name}]
            db.execute(
                """
                INSERT INTO kits (
                    slug, kit_number, name, model_code, grade, line, scale, series,
                    price_rm, stock_qty, is_preorder, preorder_release, description,
                    image_url, image_credit_url, image_source_name, gallery_json, featured, is_active
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
                """,
                (
                    slug, kit_number, name, model_code, grade, line, scale, series,
                    price_rm, stock_qty, is_preorder, preorder_release, description,
                    image_url, credit_url, source_name, json.dumps(gallery), featured,
                ),
            )
            db.commit()
            flash(f"Added new kit: {kit_number} {name}.", "success")
            return redirect(url_for("admin_products"))

        return render_template("admin/product_form.html", kit=None, series_options=SERIES_OPTIONS)

    @app.route("/admin/products/<int:kit_id>/edit", methods=["GET", "POST"])
    @admin_required
    def admin_product_edit(kit_id: int):
        db = db_get()
        kit = db.execute("SELECT * FROM kits WHERE id = ?", (kit_id,)).fetchone()
        if kit is None:
            abort(404)

        if request.method == "POST":
            kit_number = request.form.get("kit_number", "").strip().upper()
            name = request.form.get("name", "").strip()
            model_code = request.form.get("model_code", "").strip()
            grade = request.form.get("grade", kit["grade"]).strip().upper()
            scale = request.form.get("scale", kit["scale"]).strip()
            series = request.form.get("series", kit["series"]).strip()
            description = request.form.get("description", "").strip()
            is_preorder = 1 if request.form.get("is_preorder") == "1" else 0
            preorder_release = request.form.get("preorder_release", "").strip()
            featured = 1 if request.form.get("featured") == "1" else 0
            is_active = 1 if request.form.get("is_active") == "1" else 0
            image_url = request.form.get("image_url", "").strip() or kit["image_url"]
            credit_url = request.form.get("image_credit_url", "").strip()
            source_name = request.form.get("image_source_name", "").strip() or kit["image_source_name"]

            try:
                price_rm = max(0.0, float(request.form.get("price_rm", kit["price_rm"])))
                stock_qty = max(0, int(request.form.get("stock_qty", kit["stock_qty"])))
            except ValueError:
                flash("Price and stock must be valid numbers.", "error")
                return render_template("admin/product_form.html", kit=kit, series_options=SERIES_OPTIONS)

            try:
                uploaded = save_uploaded_image(request.files.get("photo_file"))
                if uploaded:
                    image_url = uploaded
                    source_name = "Admin Upload"
            except ValueError as exc:
                flash(str(exc), "error")
                return render_template("admin/product_form.html", kit=kit, series_options=SERIES_OPTIONS)

            gallery = [{"url": image_url, "caption": f"{kit_number} {name}", "credit_url": credit_url, "source_name": source_name}]
            line = "HGBF" if grade == "HG" else grade
            db.execute(
                """
                UPDATE kits
                SET kit_number=?, name=?, model_code=?, grade=?, line=?, scale=?, series=?,
                    price_rm=?, stock_qty=?, is_preorder=?, preorder_release=?, description=?,
                    image_url=?, image_credit_url=?, image_source_name=?, gallery_json=?,
                    featured=?, is_active=?, updated_at=datetime('now')
                WHERE id=?
                """,
                (
                    kit_number, name, model_code, grade, line, scale, series,
                    price_rm, stock_qty, is_preorder, preorder_release, description,
                    image_url, credit_url, source_name, json.dumps(gallery),
                    featured, is_active, kit_id,
                ),
            )
            db.commit()
            flash(f"Updated {kit_number} {name}.", "success")
            return redirect(url_for("admin_products"))

        return render_template("admin/product_form.html", kit=kit, series_options=SERIES_OPTIONS)

    @app.route("/admin/products/<int:kit_id>/quick-update", methods=["POST"])
    @admin_required
    def admin_product_quick_update(kit_id: int):
        try:
            price_rm = max(0.0, float(request.form.get("price_rm", "0")))
            stock_qty = max(0, int(request.form.get("stock_qty", "0")))
        except ValueError:
            flash("Invalid price or stock number.", "error")
            return redirect(url_for("admin_products"))
        db = db_get()
        db.execute(
            "UPDATE kits SET price_rm = ?, stock_qty = ?, updated_at = datetime('now') WHERE id = ?",
            (price_rm, stock_qty, kit_id),
        )
        db.commit()
        flash("Stock and price updated.", "success")
        return redirect(request.referrer or url_for("admin_products"))

    @app.route("/admin/products/<int:kit_id>/toggle-active", methods=["POST"])
    @admin_required
    def admin_product_toggle_active(kit_id: int):
        db = db_get()
        kit = db.execute("SELECT id, name, is_active FROM kits WHERE id = ?", (kit_id,)).fetchone()
        if kit is None:
            abort(404)
        new_state = 0 if kit["is_active"] else 1
        db.execute(
            "UPDATE kits SET is_active = ?, updated_at = datetime('now') WHERE id = ?",
            (new_state, kit_id),
        )
        db.commit()
        action = "restored to" if new_state else "removed from"
        flash(f"{kit['name']} {action} the storefront catalog.", "info")
        return redirect(url_for("admin_products"))

    @app.route("/admin/orders")
    @admin_required
    def admin_orders():
        status_filter = request.args.get("status", "").strip()
        if status_filter and status_filter in ORDER_STATUS_MAP:
            orders = db_get().execute(
                "SELECT * FROM orders WHERE order_status = ? ORDER BY created_at DESC",
                (status_filter,),
            ).fetchall()
        else:
            status_filter = ""
            orders = db_get().execute("SELECT * FROM orders ORDER BY created_at DESC").fetchall()
        return render_template(
            "admin/orders.html",
            orders=orders,
            status_filter=status_filter,
            order_statuses=ORDER_STATUSES,
        )

    @app.route("/admin/orders/<order_number>", methods=["GET", "POST"])
    @admin_required
    def admin_order_detail(order_number: str):
        db = db_get()
        order = db.execute("SELECT * FROM orders WHERE order_number = ?", (order_number,)).fetchone()
        if order is None:
            abort(404)

        if request.method == "POST":
            new_status = request.form.get("order_status", order["order_status"]).strip()
            courier_name = request.form.get("courier_name", "").strip()
            tracking_number = request.form.get("tracking_number", "").strip()
            notes = request.form.get("notes", "").strip()
            if new_status not in ORDER_STATUS_MAP:
                flash("Invalid order status.", "error")
            else:
                db.execute(
                    """
                    UPDATE orders
                    SET order_status = ?, courier_name = ?, tracking_number = ?, notes = ?,
                        updated_at = datetime('now')
                    WHERE id = ?
                    """,
                    (new_status, courier_name, tracking_number, notes, order["id"]),
                )
                db.commit()
                flash(f"Order {order_number} updated to {ORDER_STATUS_MAP[new_status]}.", "success")
                return redirect(url_for("admin_order_detail", order_number=order_number))

        items = db.execute("SELECT * FROM order_items WHERE order_id = ?", (order["id"],)).fetchall()
        events = db.execute(
            "SELECT * FROM payment_events WHERE order_id = ? ORDER BY created_at DESC",
            (order["id"],),
        ).fetchall()
        return render_template(
            "admin/order_detail.html",
            order=order,
            items=items,
            events=events,
            order_statuses=ORDER_STATUSES,
            couriers=COURIERS,
        )

    @app.route("/admin/alerts", methods=["GET", "POST"])
    @admin_required
    def admin_alerts():
        db = db_get()
        if request.method == "POST":
            alert_id = request.form.get("alert_id", "0")
            try:
                db.execute("UPDATE stock_alerts SET notified = 1 WHERE id = ?", (int(alert_id),))
                db.commit()
                flash("Alert marked as notified.", "success")
            except ValueError:
                pass
            return redirect(url_for("admin_alerts"))

        alerts = db.execute(
            """
            SELECT sa.*, k.kit_number, k.name AS kit_name, k.stock_qty, k.is_preorder
            FROM stock_alerts sa
            JOIN kits k ON k.id = sa.kit_id
            ORDER BY sa.notified ASC, sa.created_at DESC
            """
        ).fetchall()
        return render_template("admin/alerts.html", alerts=alerts)

    # --- Error Handlers ---

    @app.errorhandler(400)
    def bad_request(err):
        return render_template("error.html", code=400, title="Bad request", message=str(getattr(err, "description", "Invalid request."))), 400

    @app.errorhandler(403)
    def forbidden(_err):
        return render_template("error.html", code=403, title="Owner access only", message="You do not have permission to view this page."), 403

    @app.errorhandler(404)
    def not_found(_err):
        return render_template("error.html", code=404, title="Page not found", message="We couldn't find that Gunpla kit or page."), 404

    @app.errorhandler(413)
    def file_too_large(_err):
        return render_template("error.html", code=413, title="File too large", message="Uploaded images must be 5 MB or smaller."), 413

    @app.errorhandler(500)
    def server_error(_err):
        return render_template("error.html", code=500, title="Something went wrong", message="An unexpected server error occurred. Please try again."), 500

    return app


app = create_app()

if __name__ == "__main__":
    app.run(debug=True, host="127.0.0.1", port=5000)
