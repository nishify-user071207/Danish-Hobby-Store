"""Seed Danish Hobby Store with the exact 62-kit catalog and demo admin user.

Run manually with:
    python seed.py
Safe to run more than once (existing kits keep their edited prices/stock unless
--refresh-images is passed).
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from werkzeug.security import generate_password_hash

from config import Config
from db import connect, init_db
from kits_data import KITS

ROOT = Path(__file__).resolve().parent
MANIFEST_PATH = ROOT / "image_manifest.json"
PLACEHOLDER_URL = "/static/images/kits/placeholder.svg"


def make_slug(kit_number: str, name: str) -> str:
    raw = f"{kit_number}-{name}".lower()
    raw = raw.replace("ν", "nu")
    raw = re.sub(r"[^a-z0-9]+", "-", raw).strip("-")
    return raw


def load_manifest() -> dict[str, dict]:
    if not MANIFEST_PATH.exists():
        return {}
    return json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))


def seed_database(refresh_images: bool = False) -> tuple[int, int]:
    init_db()
    manifest = load_manifest()
    conn = connect()
    inserted = 0
    updated = 0

    try:
        for kit in KITS:
            kn = kit["kit_number"]
            slug = make_slug(kn, kit["name"])
            img_info = manifest.get(kn, {})
            image_url = img_info.get("image_url") or PLACEHOLDER_URL
            credit_url = img_info.get("credit_url") or "https://global.bandai-hobby.net/en-others/series/buildfighters/"
            source_name = img_info.get("source_name") or "Placeholder"

            gallery = [
                {
                    "url": image_url,
                    "caption": f"{kn} {kit['name']} — Box Art / Product Visual",
                    "credit_url": credit_url,
                    "source_name": source_name,
                }
            ]

            existing = conn.execute("SELECT id FROM kits WHERE slug = ?", (slug,)).fetchone()
            if existing is None:
                conn.execute(
                    """
                    INSERT INTO kits (
                        slug, kit_number, name, model_code, grade, line, scale, series,
                        price_rm, stock_qty, is_preorder, preorder_release, description,
                        image_url, image_credit_url, image_source_name, gallery_json,
                        featured, is_active
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
                    """,
                    (
                        slug,
                        kn,
                        kit["name"],
                        kit["model_code"],
                        kit["grade"],
                        kit["line"],
                        kit["scale"],
                        kit["series"],
                        kit["price_rm"],
                        kit["stock_qty"],
                        kit["is_preorder"],
                        kit["preorder_release"],
                        kit["description"],
                        image_url,
                        credit_url,
                        source_name,
                        json.dumps(gallery, ensure_ascii=False),
                        kit["featured"],
                    ),
                )
                inserted += 1
            elif refresh_images:
                conn.execute(
                    """
                    UPDATE kits
                    SET image_url = ?, image_credit_url = ?, image_source_name = ?,
                        gallery_json = ?, updated_at = datetime('now')
                    WHERE id = ?
                    """,
                    (
                        image_url,
                        credit_url,
                        source_name,
                        json.dumps(gallery, ensure_ascii=False),
                        existing["id"],
                    ),
                )
                updated += 1

        # Create default owner admin account if missing (password hashed with scrypt)
        admin = conn.execute(
            "SELECT id FROM users WHERE email = ?", (Config.ADMIN_EMAIL,)
        ).fetchone()
        if admin is None:
            pw_hash = generate_password_hash(Config.ADMIN_PASSWORD, method="scrypt")
            conn.execute(
                """
                INSERT INTO users (name, email, password_hash, role, phone)
                VALUES (?, ?, ?, 'admin', '')
                """,
                (Config.ADMIN_NAME, Config.ADMIN_EMAIL, pw_hash),
            )
            print(f"Created admin account: {Config.ADMIN_EMAIL}")

        conn.commit()
    finally:
        conn.close()

    return inserted, updated


if __name__ == "__main__":
    refresh = "--refresh-images" in sys.argv
    ins, upd = seed_database(refresh_images=refresh)
    print(f"Seed complete! Inserted {ins} kit(s), updated images for {upd} kit(s). Total catalog defined: {len(KITS)} kits.")
