# Danish Hobby Store (Malaysia Gunpla Demo)

> **Educational project, not a real store.** All RM prices, stock counts, and pre-order release dates are sample **demo data**. Payments run strictly in **SANDBOX mode** — no real money is ever charged.

A mobile-friendly Gunpla online shop built with **Python (Flask)**, **SQLite**, and clean responsive **HTML/CSS/JS** with light & dark modes.

---

## Features

### Customer Storefront
- **Catalog:** 62 *Gundam Build Fighters* kits (58 HGBF 1/144 + 2 RG 1/144 incl. RG System Image Color + 2 MG 1/100) with photos, kit number, grade (`HG`/`RG`/`MG`), scale, series, demo RM price, and stock status.
- **Search, Filter & Sort:** Search by name, kit number, model code, or series; filter by grade, series, price range, in-stock only, and pre-orders; sort by featured, kit number, price, or name.
- **Product Page:** Photo gallery, specs, add-to-cart / pre-order, wishlist save, back-in-stock email alerts, and related kits.
- **Cart:** Guest or logged-in persistent cart, update quantities (server-capped to stock), remove items, subtotal, and demo Malaysia shipping estimator (RM 8 West MY / RM 15 East MY, free over RM 300).
- **Checkout & Sandbox Payment:** Malaysian delivery address form (auto-detects West/East shipping on the server), **FPX Online Banking**, **Touch 'n Go eWallet**, and **Credit/Debit Card** sandbox checkout with **HMAC-SHA256 signed webhook verification**.
- **Accounts & Tracking:** Sign up, log in, log out, wishlist, order history, and order tracking timeline (works for logged-in customers and guests via Order # + Email).
- **Attribution & Design:** Light/dark mode toggle, mobile-first layout, dedicated **Image Credits** page (`/image-credits`), and footer *"Educational project, not a real store"*.

### Owner Admin Panel (`/admin`)
- Protected by role-based access control (`role = 'admin'`).
- Simple sales summary (paid revenue, order counts, low-stock & out-of-stock warnings).
- Add, edit, quick-update prices/stock, hide/restore kits, and upload product photos (validated PNG/JPG/WEBP, max 5 MB).
- View orders, filter by status, update order status, add courier name & tracking number, and inspect the signed payment callback audit log.
- View and mark customer back-in-stock / pre-order alerts as notified.

---

## Live Demo (GitHub Pages)

This repository includes **two** ways to run **Danish Hobby Store**:

1. **GitHub Pages (`index.html`)** — Ready for `https://<your-username>.github.io/Danish-Hobby-Store/`!
   - Works purely in the browser (using `localStorage` for demo cart, wishlist, sandbox orders, alerts, and admin preview).
   - Enable in GitHub: **Settings → Pages → Branch: `main`, Folder: `/ (root)` → Save**.
   - *(Note: `.nojekyll` is already included so GitHub Pages serves every asset directly.)*
2. **Full Python / Flask Backend (`app.py`)** — Includes real SQLite database, salted `scrypt` password hashing, server-side stock/price checks, CSRF tokens, validated photo uploads, and HMAC-SHA256 payment webhook verification.

## How to Run Locally (Windows)

1. Open PowerShell inside the `danish-hobby-store` folder:
   ```powershell
   cd "C:\Users\Danish Hafiy\.gemini\antigravity\scratch\danish-hobby-store"
   ```
2. Install dependencies:
   ```powershell
   python -m pip install -r requirements.txt
   ```
3. *(Optional)* Copy `.env.example` to `.env` to customize secret keys, admin password, shipping rates, or real Malaysian sandbox API keys:
   ```powershell
   Copy-Item .env.example .env
   ```
4. Seed the database (also happens automatically on first start):
   ```powershell
   python seed.py
   ```
5. Start the web app:
   ```powershell
   python app.py
   ```
6. Open **http://127.0.0.1:5000** in your browser.

### Default Demo Admin Login (Change in `.env` Before Deploying)
- **Email:** `admin@danishhobby.example`
- **Password:** `ChangeMe123!`
- **Admin URL:** `http://127.0.0.1:5000/admin`

*(Always set your own `ADMIN_EMAIL`, `ADMIN_PASSWORD`, and `SECRET_KEY` inside `.env` — never commit `.env` to GitHub!)*

---

## Testing Sandbox Payments

- By default, `PAYMENT_GATEWAY=local_sandbox` uses the built-in **signed sandbox simulator** so you can test **FPX**, **Touch 'n Go eWallet**, and **Card** checkout immediately with zero API keys.
- When you approve a test payment, the app verifies an **HMAC-SHA256** signature using `SANDBOX_WEBHOOK_SECRET`, logs the callback in `payment_events`, decrements kit stock atomically, and updates the order to **Paid / Processing**.
- Invalid webhook signatures sent to `POST /webhooks/payment/local_sandbox` are rejected with **HTTP 400**.
- To connect a real Malaysian sandbox account later, add your sandbox keys to `.env` and set `PAYMENT_GATEWAY=billplz_sandbox` or `PAYMENT_GATEWAY=chip_sandbox`.

---

## Running Automated Tests

```powershell
python -m unittest discover -s tests -v
```

---

## How to Submit on GitHub Safely

`.gitignore` is already configured so `.env`, `store.db`, and uploaded files are **excluded** from Git.

```powershell
git init
git add .
git commit -m "Initial commit: Danish Hobby Store"
git branch -M main
git remote add origin https://github.com/<your-username>/<your-repo>.git
git push -u origin main
```

Whoever clones your repo just runs `pip install -r requirements.txt` and `python app.py` — SQLite creates and seeds the 62-kit demo database automatically!

---

## Security Practices Used
- **Password hashing:** Salted `scrypt` via Werkzeug (never plain text).
- **CSRF protection:** Constant-time token checks on every `POST` form.
- **Server-side validation:** Prices, shipping region (derived from Malaysian state), totals, and stock limits are always recalculated on the server.
- **Signed payment callbacks:** `hmac.compare_digest` verification for both local sandbox HMAC-SHA256 webhooks and Billplz X-Signature callbacks.
- **Safe file uploads:** Extension whitelist, 5 MB limit, Pillow image verification/re-encoding, and UUID filenames.
- **Secrets out of code:** All API keys live in `.env` (`.env.example` committed as template only).
