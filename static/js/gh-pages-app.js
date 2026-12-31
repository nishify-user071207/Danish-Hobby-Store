/* Danish Hobby Store — GitHub Pages Static Edition (runs 100% in the browser).
 * NOTE: GitHub Pages only serves static files, so this edition stores demo state
 * in localStorage. For real server-side scrypt password hashing, SQLite storage,
 * server-side price/stock validation, and HMAC webhook verification, run app.py!
 */
(function () {
  "use strict";

  const PLACEHOLDER = "static/images/kits/placeholder.svg";
  const SHIPPING_WEST = 8.0;
  const SHIPPING_EAST = 15.0;
  const FREE_THRESHOLD = 300.0;
  const LOW_STOCK = 3;
  const PREORDER_MAX = 5;
  const THEME_KEY = "dhs-theme";
  const STORE_KEY = "dhs-ghpages-state-v1";

  const MALAYSIAN_STATES = [
    ["Johor", "west"], ["Kedah", "west"], ["Kelantan", "west"], ["Melaka", "west"],
    ["Negeri Sembilan", "west"], ["Pahang", "west"], ["Perak", "west"], ["Perlis", "west"],
    ["Pulau Pinang", "west"], ["Selangor", "west"], ["Terengganu", "west"],
    ["W.P. Kuala Lumpur", "west"], ["W.P. Putrajaya", "west"],
    ["Sabah", "east"], ["Sarawak", "east"], ["W.P. Labuan", "east"],
  ];
  const STATE_TO_REGION = Object.fromEntries(MALAYSIAN_STATES);

  const PAYMENT_METHODS = {
    fpx: { badge: "FPX", label: "FPX Online Banking", subtitle: "Maybank2u, CIMB Clicks, Public Bank, RHB, Hong Leong, Bank Islam (Sandbox)" },
    tng: { badge: "TNG", label: "Touch 'n Go eWallet", subtitle: "DuitNow QR / eWallet redirect simulation (Sandbox)" },
    card: { badge: "CARD", label: "Credit / Debit Card", subtitle: "Visa / Mastercard test flow — no real card numbers stored (Sandbox)" },
  };
  const FPX_BANKS = ["Maybank2u", "CIMB Clicks", "Public Bank", "RHB Now", "Hong Leong Connect", "Bank Islam", "AmOnline", "Alliance Online"];
  const ORDER_STATUSES = [
    ["pending_payment", "Pending Payment"],
    ["processing", "Processing"],
    ["packed", "Packed"],
    ["shipped", "Shipped"],
    ["delivered", "Delivered"],
    ["cancelled", "Cancelled"],
  ];
  const ORDER_STATUS_MAP = Object.fromEntries(ORDER_STATUSES);
  const COURIERS = ["J&T Express", "PosLaju", "Ninja Van", "DHL eCommerce", "SPX Express", "GDEX", "Other"];
  const SERIES_OPTIONS = [
    "Gundam Build Fighters",
    "Gundam Build Fighters Try",
    "Gundam Build Fighters: GM's Counterattack",
    "Gundam Build Fighters Battlogue",
  ];

  function esc(val) {
    return String(val ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function safeUrl(url) {
    const s = String(url || "").trim();
    if (!s) return PLACEHOLDER;
    if (s.startsWith("https://") || s.startsWith("http://") || s.startsWith("static/") || s.startsWith("data:image/")) return s;
    return PLACEHOLDER;
  }

  function rm(n) {
    return "RM " + Number(n || 0).toFixed(2);
  }

  function makeSlug(num, name) {
    return (num + "-" + name).toLowerCase().replace(/ν/g, "nu").replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
  }

  async function hashDemoPassword(pw) {
    const data = new TextEncoder().encode("dhs-demo-salt:" + pw);
    if (window.crypto && window.crypto.subtle) {
      const digest = await window.crypto.subtle.digest("SHA-256", data);
      return "sha256:" + Array.from(new Uint8Array(digest)).map((b) => b.toString(16).padStart(2, "0")).join("");
    }
    return "demo:" + btoa(unescape(encodeURIComponent(pw)));
  }

  function defaultState() {
    return {
      kits: (window.DHS_SEED_KITS || []).map((k) => ({ ...k })),
      cart: [], // [{kitId, qty}]
      region: "west",
      wishlist: [], // [kitId]
      alerts: [], // [{id, kitId, email, alertType, notified, createdAt}]
      orders: [], // [{orderNumber, ...}]
      users: [], // demo browser-only accounts
      currentUser: null, // {name, email, phone, role}
      nextKitId: (window.DHS_SEED_KITS || []).length + 1,
      nextAlertId: 1,
      filters: { q: "", grade: "", series: "", minPrice: "", maxPrice: "", inStock: false, preorder: false, sort: "default" },
    };
  }

  function loadState() {
    try {
      const raw = localStorage.getItem(STORE_KEY);
      if (!raw) return defaultState();
      const parsed = JSON.parse(raw);
      return { ...defaultState(), ...parsed };
    } catch (_e) {
      return defaultState();
    }
  }

  let state = loadState();
  let flashes = [];

  function saveState() {
    try {
      localStorage.setItem(STORE_KEY, JSON.stringify(state));
    } catch (_e) {
      flash("Browser storage is full — uploaded photo may be too large.", "warning");
    }
  }

  function flash(msg, type) {
    flashes.push({ msg, type: type || "info" });
    renderFlashes();
  }

  function renderFlashes() {
    const el = document.getElementById("flashContainer");
    if (!el) return;
    if (!flashes.length) {
      el.innerHTML = "";
      return;
    }
    el.innerHTML = flashes
      .map((f) => `<div class="flash ${esc(f.type)}"><span>${esc(f.msg)}</span></div>`)
      .join("");
    flashes = [];
  }

  function activeKits() {
    return state.kits.filter((k) => k.is_active !== 0);
  }

  function findKitById(id) {
    return state.kits.find((k) => Number(k.id) === Number(id));
  }

  function findKitBySlug(slug) {
    return state.kits.find((k) => k.slug === slug && k.is_active !== 0);
  }

  function stockInfo(k) {
    if (k.is_preorder) {
      const lbl = k.preorder_release ? `Pre-Order · ${k.preorder_release}` : "Pre-Order";
      return { css: "status-preorder", label: lbl };
    }
    if (k.stock_qty <= 0) return { css: "status-out", label: "Out of Stock" };
    if (k.stock_qty <= LOW_STOCK) return { css: "status-low", label: `Low Stock (${k.stock_qty} left)` };
    return { css: "status-in", label: `In Stock (${k.stock_qty})` };
  }

  function computeShipping(subtotal, region) {
    if (subtotal <= 0) return 0;
    if (subtotal >= FREE_THRESHOLD) return 0;
    return region === "east" ? SHIPPING_EAST : SHIPPING_WEST;
  }

  function cartCount() {
    return state.cart.reduce((sum, item) => sum + Number(item.qty || 0), 0);
  }

  function isAdmin() {
    return state.currentUser && state.currentUser.role === "admin";
  }

  function applyTheme(theme) {
    document.documentElement.setAttribute("data-theme", theme);
    localStorage.setItem(THEME_KEY, theme);
    renderHeader();
  }

  function currentTheme() {
    return document.documentElement.getAttribute("data-theme") || "light";
  }

  function parseRoute() {
    const raw = (location.hash || "#/").slice(1);
    const [pathPart, queryPart] = raw.split("?");
    const path = pathPart.startsWith("/") ? pathPart : "/" + pathPart;
    const params = new URLSearchParams(queryPart || "");
    return { path, params };
  }

  function navigate(hash) {
    if (location.hash === hash) render();
    else location.hash = hash;
  }

  function renderHeader() {
    const { path } = parseRoute();
    const theme = currentTheme();
    const cc = cartCount();
    const dNav = document.getElementById("desktopNav");
    const mNav = document.getElementById("mobileNav");
    const actions = document.getElementById("headerActions");

    dNav.innerHTML = `
      <a href="#/" class="${path === "/" ? "active" : ""}">Catalog</a>
      <a href="#/preorders" class="${path === "/preorders" ? "active" : ""}">Pre-Orders</a>
      <a href="#/track" class="${path === "/track" ? "active" : ""}">Track Order</a>
      <a href="#/credits" class="${path === "/credits" ? "active" : ""}">Credits</a>
      ${isAdmin() ? `<a href="#/admin" class="${path.startsWith("/admin") ? "active" : ""}" style="color:var(--accent);">Admin</a>` : ""}
    `;

    mNav.innerHTML = `
      <a href="#/">Catalog (${activeKits().length} Kits)</a>
      <a href="#/preorders">Pre-Orders</a>
      <a href="#/cart">Cart (${cc})</a>
      <a href="#/track">Track Order</a>
      ${state.currentUser ? `<a href="#/account">My Account &amp; Orders</a><a href="#/wishlist">Wishlist</a>` : `<a href="#/login">Log in / Sign up</a>`}
      <a href="#/credits">Image Credits</a>
      <a href="#/admin" style="color:var(--accent);">Owner Admin Demo</a>
    `;

    actions.innerHTML = `
      <button type="button" class="icon-btn" id="themeToggleBtn" aria-label="Toggle theme">
        <span>${theme === "dark" ? "☀️" : "🌙"}</span>
        <span>${theme === "dark" ? "Light" : "Dark"}</span>
      </button>
      ${state.currentUser
        ? `<a href="#/wishlist" class="icon-btn" title="Wishlist">♡</a><a href="#/account" class="icon-btn" title="Account">👤</a>`
        : `<a href="#/login" class="icon-btn">Log in</a>`}
      <a href="#/cart" class="icon-btn cart-pill" title="Cart">
        <span>🛒</span><span class="cart-badge">${cc}</span>
      </a>
      <button type="button" class="icon-btn mobile-menu-btn" id="mobileMenuBtn" aria-label="Menu">☰</button>
    `;

    document.getElementById("themeToggleBtn").onclick = () => applyTheme(currentTheme() === "dark" ? "light" : "dark");
    document.getElementById("mobileMenuBtn").onclick = () => mNav.classList.toggle("open");
  }

  // --- Shared card helper ---
  function kitCardHtml(k) {
    const st = stockInfo(k);
    const btnHtml = k.is_preorder
      ? `<button type="button" class="btn btn-primary btn-sm btn-full" data-add-cart="${k.id}">Pre-Order</button>`
      : k.stock_qty > 0
      ? `<button type="button" class="btn btn-primary btn-sm btn-full" data-add-cart="${k.id}">Add to Cart</button>`
      : `<a href="#/kit/${esc(k.slug)}" class="btn btn-secondary btn-sm btn-full">Alert Me</a>`;

    return `
      <article class="kit-card">
        <a href="#/kit/${esc(k.slug)}" class="kit-media" aria-label="${esc(k.name)}">
          <img src="${esc(safeUrl(k.image_url))}" alt="${esc(k.kit_number + " " + k.name)}" loading="lazy" referrerpolicy="no-referrer" onerror="this.onerror=null;this.src='${PLACEHOLDER}';">
          <span class="grade-badge grade-${esc(k.grade)}">${esc(k.grade)}</span>
          <span class="kit-num-badge">${esc(k.kit_number)}</span>
        </a>
        <div class="kit-body">
          <div class="kit-meta"><span>${esc(k.scale)}</span>${k.model_code ? `<span>· ${esc(k.model_code)}</span>` : ""}</div>
          <h2 class="kit-title"><a href="#/kit/${esc(k.slug)}">${esc(k.name)}</a></h2>
          <div class="kit-series" title="${esc(k.series)}">${esc(k.series)}</div>
          <div class="kit-bottom">
            <div class="price-row">
              <span class="price">${rm(k.price_rm)}</span>
              <span class="demo-tag">Demo</span>
            </div>
            <span class="status-pill ${st.css}">${esc(st.label)}</span>
            <div class="quick-add-row">${btnHtml}</div>
          </div>
        </div>
      </article>
    `;
  }

  function addToCart(kitId, qty) {
    const k = findKitById(kitId);
    if (!k || k.is_active === 0) return;
    const cap = k.is_preorder ? PREORDER_MAX : Number(k.stock_qty);
    if (cap <= 0) {
      flash(`${k.name} is out of stock. Subscribe for a restock alert on its page!`, "warning");
      return;
    }
    const existing = state.cart.find((i) => Number(i.kitId) === Number(kitId));
    const addQty = Math.max(1, Number(qty) || 1);
    if (existing) existing.qty = Math.min(cap, existing.qty + addQty);
    else state.cart.push({ kitId: k.id, qty: Math.min(cap, addQty) });
    saveState();
    flash(`${k.is_preorder ? "Pre-order added" : "Added to cart"}: ${k.name}`, "success");
    renderHeader();
  }

  function bindAddCartButtons(root) {
    root.querySelectorAll("[data-add-cart]").forEach((btn) => {
      btn.addEventListener("click", () => addToCart(Number(btn.dataset.addCart), 1));
    });
  }

  // --- Views ---
  function renderCatalog(root, forcePreorder) {
    const f = state.filters;
    const preorderOnly = forcePreorder || f.preorder;
    const all = activeKits();
    const stats = {
      total: all.length,
      hg: all.filter((k) => k.grade === "HG").length,
      rg: all.filter((k) => k.grade === "RG").length,
      mg: all.filter((k) => k.grade === "MG").length,
      pre: all.filter((k) => k.is_preorder).length,
    };
    const seriesList = [...new Set(all.map((k) => k.series))].sort();

    let list = all.filter((k) => {
      if (f.q) {
        const needle = f.q.toLowerCase();
        const hay = `${k.name} ${k.kit_number} ${k.model_code} ${k.series}`.toLowerCase();
        if (!hay.includes(needle)) return false;
      }
      if (f.grade && k.grade !== f.grade) return false;
      if (f.series && k.series !== f.series) return false;
      if (f.minPrice !== "" && k.price_rm < Number(f.minPrice)) return false;
      if (f.maxPrice !== "" && k.price_rm > Number(f.maxPrice)) return false;
      if (f.inStock && (k.stock_qty <= 0 || k.is_preorder)) return false;
      if (preorderOnly && !k.is_preorder) return false;
      return true;
    });

    if (f.sort === "kit_number") list.sort((a, b) => a.kit_number.localeCompare(b.kit_number));
    else if (f.sort === "price_asc") list.sort((a, b) => a.price_rm - b.price_rm);
    else if (f.sort === "price_desc") list.sort((a, b) => b.price_rm - a.price_rm);
    else if (f.sort === "name_asc") list.sort((a, b) => a.name.localeCompare(b.name));
    else {
      const gr = { HG: 1, RG: 2, MG: 3 };
      list.sort((a, b) => (b.featured - a.featured) || (gr[a.grade] - gr[b.grade]) || a.kit_number.localeCompare(b.kit_number));
    }

    const activeFilter = !!(f.q || f.grade || f.series || f.minPrice || f.maxPrice || f.inStock || preorderOnly);

    root.innerHTML = `
      <section class="hero">
        <div class="hero-content">
          <span class="hero-kicker">Malaysia Gunpla Storefront · Live Demo</span>
          <h1>Build Fighters Gunpla Collection</h1>
          <p>Browse <strong>${stats.total} Gundam Build Fighters kits</strong> — High Grade 1/144, Real Grade 1/144, and Master Grade 1/100. All RM prices &amp; stock are sample demo data.</p>
          <div class="hero-stats">
            <span class="stat-chip"><strong>${stats.total}</strong> Total Kits</span>
            <span class="stat-chip"><strong>${stats.hg}</strong> HG 1/144</span>
            <span class="stat-chip"><strong>${stats.rg}</strong> RG 1/144</span>
            <span class="stat-chip"><strong>${stats.mg}</strong> MG 1/100</span>
            <span class="stat-chip"><strong>${stats.pre}</strong> Pre-Orders</span>
          </div>
          <div class="hero-actions">
            <button type="button" class="btn btn-primary" id="heroBrowseBtn">Browse Catalog</button>
            <a href="#/credits" class="btn btn-ghost">Image Credits</a>
          </div>
        </div>
      </section>

      <div id="catalogAnchor"></div>

      <div class="quick-tabs">
        <button type="button" class="tab-chip ${!f.grade && !preorderOnly ? "active" : ""}" data-quick-grade="">All (${stats.total})</button>
        <button type="button" class="tab-chip ${f.grade === "HG" ? "active" : ""}" data-quick-grade="HG">HG 1/144 (${stats.hg})</button>
        <button type="button" class="tab-chip ${f.grade === "RG" ? "active" : ""}" data-quick-grade="RG">RG 1/144 (${stats.rg})</button>
        <button type="button" class="tab-chip ${f.grade === "MG" ? "active" : ""}" data-quick-grade="MG">MG 1/100 (${stats.mg})</button>
        <a class="tab-chip ${preorderOnly ? "active" : ""}" href="#/preorders">Pre-Orders (${stats.pre})</a>
      </div>

      <form class="catalog-toolbar" id="filterForm">
        <div class="search-row">
          <div class="search-input-wrap">
            <input type="search" name="q" value="${esc(f.q)}" class="search-input" placeholder="Search by kit name, number (HGBF-066), or model code...">
          </div>
          <button type="button" class="btn btn-secondary filter-toggle-btn" id="filterToggleBtn">Filters</button>
          <button type="submit" class="btn btn-primary">Search</button>
        </div>

        <div class="filters-collapsible ${activeFilter ? "open" : ""}" id="filterPanel">
          <div class="filter-grid">
            <div class="field">
              <label>Grade</label>
              <select name="grade">
                <option value="">All Grades</option>
                <option value="HG" ${f.grade === "HG" ? "selected" : ""}>HG (High Grade)</option>
                <option value="RG" ${f.grade === "RG" ? "selected" : ""}>RG (Real Grade)</option>
                <option value="MG" ${f.grade === "MG" ? "selected" : ""}>MG (Master Grade)</option>
              </select>
            </div>
            <div class="field">
              <label>Series</label>
              <select name="series">
                <option value="">All Series</option>
                ${seriesList.map((s) => `<option value="${esc(s)}" ${f.series === s ? "selected" : ""}>${esc(s)}</option>`).join("")}
              </select>
            </div>
            <div class="field">
              <label>Min Price (RM)</label>
              <input type="number" name="minPrice" min="0" placeholder="0" value="${esc(f.minPrice)}">
            </div>
            <div class="field">
              <label>Max Price (RM)</label>
              <input type="number" name="maxPrice" min="0" placeholder="250" value="${esc(f.maxPrice)}">
            </div>
            <div class="field">
              <label>Sort By</label>
              <select name="sort">
                <option value="default" ${f.sort === "default" ? "selected" : ""}>Featured</option>
                <option value="kit_number" ${f.sort === "kit_number" ? "selected" : ""}>Kit Number</option>
                <option value="price_asc" ${f.sort === "price_asc" ? "selected" : ""}>Price: Low to High</option>
                <option value="price_desc" ${f.sort === "price_desc" ? "selected" : ""}>Price: High to Low</option>
                <option value="name_asc" ${f.sort === "name_asc" ? "selected" : ""}>Name: A–Z</option>
              </select>
            </div>
          </div>
          <div class="filter-footer">
            <div style="display:flex; flex-wrap:wrap; gap:16px;">
              <label class="checkbox-pill"><input type="checkbox" name="inStock" ${f.inStock ? "checked" : ""}> In stock only</label>
              <label class="checkbox-pill"><input type="checkbox" name="preorder" ${preorderOnly ? "checked" : ""}> Pre-orders only</label>
            </div>
            <div style="display:flex; gap:8px;">
              ${activeFilter ? `<button type="button" class="btn btn-secondary btn-sm" id="clearFiltersBtn">Clear all</button>` : ""}
              <button type="submit" class="btn btn-primary btn-sm">Apply filters</button>
            </div>
          </div>
        </div>
      </form>

      <div class="results-bar">
        <span>Showing <strong style="color:var(--text);">${list.length}</strong> kit${list.length !== 1 ? "s" : ""}</span>
        <span class="demo-tag">Sample RM prices &amp; stock (Demo Data)</span>
      </div>

      ${list.length ? `<div class="kit-grid">${list.map(kitCardHtml).join("")}</div>` : `
        <div class="empty-state">
          <h2 style="margin-top:0; color:var(--text);">No matching kits found</h2>
          <p>Try clearing a filter or searching for another kit name or number.</p>
          <button type="button" class="btn btn-primary" id="emptyClearBtn">Show all kits</button>
        </div>`}
    `;

    bindAddCartButtons(root);
    document.getElementById("heroBrowseBtn").onclick = () => document.getElementById("catalogAnchor").scrollIntoView({ behavior: "smooth" });
    document.getElementById("filterToggleBtn").onclick = () => document.getElementById("filterPanel").classList.toggle("open");
    root.querySelectorAll("[data-quick-grade]").forEach((btn) => {
      btn.onclick = () => {
        state.filters.grade = btn.dataset.quickGrade;
        state.filters.preorder = false;
        saveState();
        if (forcePreorder) navigate("#/");
        else renderCatalog(root, false);
      };
    });
    const clearFn = () => {
      state.filters = defaultState().filters;
      saveState();
      if (forcePreorder) navigate("#/");
      else renderCatalog(root, false);
    };
    const clearBtn = document.getElementById("clearFiltersBtn");
    if (clearBtn) clearBtn.onclick = clearFn;
    const emptyClear = document.getElementById("emptyClearBtn");
    if (emptyClear) emptyClear.onclick = clearFn;

    document.getElementById("filterForm").onsubmit = (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      state.filters = {
        q: String(fd.get("q") || "").trim(),
        grade: String(fd.get("grade") || ""),
        series: String(fd.get("series") || ""),
        minPrice: String(fd.get("minPrice") || ""),
        maxPrice: String(fd.get("maxPrice") || ""),
        inStock: fd.get("inStock") === "on",
        preorder: fd.get("preorder") === "on",
        sort: String(fd.get("sort") || "default"),
      };
      saveState();
      renderCatalog(root, false);
    };
  }

  function renderProduct(root, slug) {
    const k = findKitBySlug(slug);
    if (!k) {
      root.innerHTML = `<div class="empty-state"><h1>Kit not found</h1><a href="#/" class="btn btn-primary">Back to Catalog</a></div>`;
      return;
    }
    const st = stockInfo(k);
    const inWish = state.wishlist.includes(k.id);
    const related = activeKits()
      .filter((x) => x.id !== k.id)
      .sort((a, b) => ((a.series === k.series ? 0 : 1) - (b.series === k.series ? 0 : 1)) || ((a.grade === k.grade ? 0 : 1) - (b.grade === k.grade ? 0 : 1)))
      .slice(0, 4);

    root.innerHTML = `
      <nav class="breadcrumb"><a href="#/">Catalog</a><span>›</span><span>${esc(k.grade)} ${esc(k.scale)}</span><span>›</span><strong style="color:var(--text);">${esc(k.name)}</strong></nav>
      <section class="product-layout">
        <div>
          <div class="gallery-main">
            <img src="${esc(safeUrl(k.image_url))}" alt="${esc(k.name)}" referrerpolicy="no-referrer" onerror="this.onerror=null;this.src='${PLACEHOLDER}';">
          </div>
          <p class="credit-note" style="margin-top:10px;">
            Photo source: <a href="${esc(k.image_credit_url)}" target="_blank" rel="noopener noreferrer">${esc(k.image_source_name)}</a> · <a href="#/credits">All Image Credits</a>
          </p>
        </div>
        <div class="product-info">
          <div style="display:flex; flex-wrap:wrap; align-items:center; gap:8px;">
            <span class="grade-badge grade-${esc(k.grade)}" style="position:static;">${esc(k.grade)} ${esc(k.scale)}</span>
            <span class="status-pill ${st.css}">${esc(st.label)}</span>
            <span class="demo-tag" style="margin-left:auto;">Kit #${esc(k.kit_number)}</span>
          </div>
          <h1 class="product-title">${esc(k.name)}</h1>
          <div class="product-price-box">
            <span class="product-price">${rm(k.price_rm)}</span>
            <span class="demo-tag">Sample price · Demo data</span>
          </div>
          <p style="margin:0; color:var(--text-muted);">${esc(k.description)}</p>
          <div class="spec-grid">
            <div class="spec-item"><div class="spec-label">Kit Number</div><div class="spec-val">${esc(k.kit_number)}</div></div>
            <div class="spec-item"><div class="spec-label">Model Code</div><div class="spec-val">${esc(k.model_code || "—")}</div></div>
            <div class="spec-item"><div class="spec-label">Grade &amp; Scale</div><div class="spec-val">${esc(k.grade)} · ${esc(k.scale)}</div></div>
            <div class="spec-item"><div class="spec-label">Series</div><div class="spec-val">${esc(k.series)}</div></div>
          </div>
          <div class="action-box">
            ${k.is_preorder || k.stock_qty > 0 ? `
              <form id="prodAddForm">
                <div class="qty-row">
                  <label for="prodQty" style="font-weight:700;">Qty</label>
                  <input id="prodQty" type="number" value="1" min="1" max="${k.is_preorder ? PREORDER_MAX : k.stock_qty}">
                  <button type="submit" class="btn btn-primary" style="flex:1;">${k.is_preorder ? "Pre-Order Now" : "Add to Cart"}</button>
                </div>
              </form>
            ` : `
              <div style="font-weight:700; color:var(--danger); font-size:0.9rem;">Currently Out of Stock</div>
            `}
            ${(k.is_preorder || k.stock_qty <= 0) ? `
              <form id="alertForm" style="display:flex; gap:8px; flex-wrap:wrap;">
                <input type="email" name="email" required value="${esc(state.currentUser ? state.currentUser.email : "")}" placeholder="you@example.com" style="flex:1; min-width:160px; height:40px; padding:0 12px; border-radius:10px; border:1px solid var(--border); background:var(--surface);">
                <button type="submit" class="btn btn-secondary btn-sm">${k.is_preorder ? "Release Alert" : "Back-in-Stock Alert"}</button>
              </form>
            ` : ""}
            <button type="button" id="wishBtn" class="btn btn-secondary btn-sm btn-full">${inWish ? "♥ Saved in Wishlist (Remove)" : "♡ Save to Wishlist"}</button>
            <div style="font-size:0.78rem; color:var(--text-muted);">Demo shipping: RM 8.00 West MY · RM 15.00 East MY · Free over RM 300.00</div>
          </div>
        </div>
      </section>
      <h2 class="section-heading"><span>Related Kits</span></h2>
      <div class="kit-grid">${related.map(kitCardHtml).join("")}</div>
    `;

    bindAddCartButtons(root);
    const addForm = document.getElementById("prodAddForm");
    if (addForm) {
      addForm.onsubmit = (e) => {
        e.preventDefault();
        addToCart(k.id, Number(document.getElementById("prodQty").value) || 1);
      };
    }
    const alertForm = document.getElementById("alertForm");
    if (alertForm) {
      alertForm.onsubmit = (e) => {
        e.preventDefault();
        const email = new FormData(alertForm).get("email").toString().trim().toLowerCase();
        state.alerts.push({ id: state.nextAlertId++, kitId: k.id, email, alertType: k.is_preorder ? "preorder" : "restock", notified: false, createdAt: new Date().toISOString().slice(0, 10) });
        saveState();
        flash(`Demo alert saved for ${email} (${k.name}).`, "success");
      };
    }
    document.getElementById("wishBtn").onclick = () => {
      if (inWish) {
        state.wishlist = state.wishlist.filter((id) => id !== k.id);
        flash(`Removed ${k.name} from wishlist.`, "info");
      } else {
        state.wishlist.push(k.id);
        flash(`Saved ${k.name} to wishlist!`, "success");
      }
      saveState();
      renderProduct(root, slug);
    };
  }

  function renderCart(root) {
    const items = state.cart
      .map((ci) => ({ ...ci, kit: findKitById(ci.kitId) }))
      .filter((x) => x.kit && x.kit.is_active !== 0);
    const subtotal = items.reduce((s, x) => s + x.kit.price_rm * x.qty, 0);
    const shipping = computeShipping(subtotal, state.region);
    const total = subtotal + shipping;
    const remain = Math.max(0, FREE_THRESHOLD - subtotal);

    if (!items.length) {
      root.innerHTML = `<h1 style="margin:0 0 16px;">Shopping Cart</h1><div class="empty-state"><h2 style="margin-top:0; color:var(--text);">Your cart is empty</h2><p>Browse our 62 Gundam Build Fighters kits and add your favorites!</p><a href="#/" class="btn btn-primary">Browse Catalog</a></div>`;
      return;
    }

    root.innerHTML = `
      <h1 style="margin:0 0 16px; font-size:1.65rem;">Shopping Cart</h1>
      <div class="two-col">
        <div class="cart-list">
          ${items.map((it) => {
            const cap = it.kit.is_preorder ? PREORDER_MAX : it.kit.stock_qty;
            return `
              <div class="cart-item">
                <a href="#/kit/${esc(it.kit.slug)}"><img src="${esc(safeUrl(it.kit.image_url))}" alt="${esc(it.kit.name)}" referrerpolicy="no-referrer" onerror="this.onerror=null;this.src='${PLACEHOLDER}';"></a>
                <div>
                  <div style="display:flex; flex-wrap:wrap; justify-content:space-between; gap:8px;">
                    <div>
                      <a href="#/kit/${esc(it.kit.slug)}" style="font-weight:700;">${esc(it.kit.name)}</a>
                      <div style="font-size:0.78rem; color:var(--text-muted);">${esc(it.kit.kit_number)} · ${esc(it.kit.grade)} ${esc(it.kit.scale)} ${it.kit.is_preorder ? `<span class="status-pill status-preorder">Pre-Order</span>` : ""}</div>
                    </div>
                    <strong style="color:var(--accent);">${rm(it.kit.price_rm * it.qty)}</strong>
                  </div>
                  <div class="cart-item-actions">
                    <input type="number" class="cart-qty-input" min="1" max="${cap}" value="${it.qty}" data-qty-input="${it.kit.id}">
                    <button type="button" class="btn btn-secondary btn-sm" data-update-cart="${it.kit.id}">Update</button>
                    <span style="font-size:0.78rem; color:var(--text-muted);">${rm(it.kit.price_rm)} each</span>
                    <button type="button" class="btn danger-btn btn-sm" style="margin-left:auto;" data-remove-cart="${it.kit.id}">Remove</button>
                  </div>
                </div>
              </div>
            `;
          }).join("")}
        </div>
        <aside class="summary-card sticky-summary">
          <h2 style="margin:0; font-size:1.15rem;">Order Summary</h2>
          <div class="summary-line"><span>Subtotal</span><strong>${rm(subtotal)}</strong></div>
          <div class="field">
            <label>Estimate Shipping Region</label>
            <div style="display:flex; gap:8px;">
              <button type="button" class="btn btn-sm ${state.region === "west" ? "btn-primary" : "btn-secondary"}" style="flex:1;" id="regWest">West MY (RM 8)</button>
              <button type="button" class="btn btn-sm ${state.region === "east" ? "btn-primary" : "btn-secondary"}" style="flex:1;" id="regEast">East MY (RM 15)</button>
            </div>
          </div>
          <div class="summary-line"><span>Shipping (Demo)</span><strong>${shipping === 0 ? "FREE" : rm(shipping)}</strong></div>
          <div style="font-size:0.78rem; color:${remain > 0 ? "var(--text-muted)" : "var(--success)"}; font-weight:${remain > 0 ? "400" : "700"};">
            ${remain > 0 ? `Add <strong>${rm(remain)}</strong> more for free demo shipping!` : "Free demo shipping unlocked!"}
          </div>
          <div class="summary-line summary-total"><span>Estimated Total</span><span style="color:var(--accent);">${rm(total)}</span></div>
          <a href="#/checkout" class="btn btn-primary btn-full">Proceed to Checkout</a>
          <a href="#/" class="btn btn-secondary btn-sm btn-full">Continue Shopping</a>
        </aside>
      </div>
    `;

    document.getElementById("regWest").onclick = () => { state.region = "west"; saveState(); renderCart(root); };
    document.getElementById("regEast").onclick = () => { state.region = "east"; saveState(); renderCart(root); };
    root.querySelectorAll("[data-update-cart]").forEach((btn) => {
      btn.onclick = () => {
        const id = Number(btn.dataset.updateCart);
        const k = findKitById(id);
        const input = root.querySelector(`[data-qty-input="${id}"]`);
        const cap = k.is_preorder ? PREORDER_MAX : k.stock_qty;
        const val = Math.max(1, Math.min(cap, Number(input.value) || 1));
        const ci = state.cart.find((i) => i.kitId === id);
        if (ci) ci.qty = val;
        saveState();
        flash("Cart updated.", "success");
        renderHeader();
        renderCart(root);
      };
    });
    root.querySelectorAll("[data-remove-cart]").forEach((btn) => {
      btn.onclick = () => {
        const id = Number(btn.dataset.removeCart);
        state.cart = state.cart.filter((i) => i.kitId !== id);
        saveState();
        flash("Item removed.", "info");
        renderHeader();
        renderCart(root);
      };
    });
  }

  function renderCheckout(root) {
    const items = state.cart.map((ci) => ({ ...ci, kit: findKitById(ci.kitId) })).filter((x) => x.kit);
    if (!items.length) {
      flash("Your cart is empty.", "warning");
      navigate("#/");
      return;
    }
    const subtotal = items.reduce((s, x) => s + x.kit.price_rm * x.qty, 0);
    const shipping = computeShipping(subtotal, state.region);
    const total = subtotal + shipping;
    const u = state.currentUser;

    root.innerHTML = `
      <h1 style="margin:0 0 12px; font-size:1.65rem;">Checkout</h1>
      <div class="sandbox-banner">SANDBOX MODE ONLY — Educational demo. No real bank login, eWallet charge, or card number is ever processed or stored.</div>
      <form id="checkoutForm" class="two-col">
        <div class="panel form-stack">
          <h2 style="margin:0; font-size:1.2rem;">1. Delivery Address (Malaysia)</h2>
          <div class="form-grid-2">
            <div class="field"><label>Full Name</label><input type="text" name="name" required value="${esc(u ? u.name : "")}" placeholder="Danish Hafiy"></div>
            <div class="field"><label>Phone</label><input type="tel" name="phone" required value="${esc(u ? u.phone : "")}" placeholder="012-3456789"></div>
          </div>
          <div class="field"><label>Email</label><input type="email" name="email" required value="${esc(u ? u.email : "")}" placeholder="you@example.com"></div>
          <div class="field"><label>Address Line 1</label><input type="text" name="addr1" required placeholder="No. 12, Jalan Hobby 3/1"></div>
          <div class="field"><label>Address Line 2 (optional)</label><input type="text" name="addr2" placeholder="Taman / Unit"></div>
          <div class="form-grid-2">
            <div class="field"><label>City</label><input type="text" name="city" required placeholder="Shah Alam"></div>
            <div class="field"><label>Postcode (5 digits)</label><input type="text" name="postcode" required pattern="\\d{5}" maxlength="5" placeholder="40150"></div>
          </div>
          <div class="field">
            <label>State / Federal Territory</label>
            <select name="state" id="coState">
              ${MALAYSIAN_STATES.map(([s, r]) => `<option value="${esc(s)}" ${s === "Selangor" ? "selected" : ""}>${esc(s)} (${r === "east" ? "East MY" : "West MY"})</option>`).join("")}
            </select>
          </div>
          <h2 style="margin:8px 0 0; font-size:1.2rem;">2. Payment Method (Sandbox)</h2>
          <div class="form-stack">
            ${Object.entries(PAYMENT_METHODS).map(([key, m], idx) => `
              <label class="payment-option">
                <input type="radio" name="method" value="${key}" ${idx === 0 ? "checked" : ""}>
                <span><strong style="display:block;"><span class="pay-badge">${m.badge}</span>${esc(m.label)}</strong><span style="font-size:0.8rem; color:var(--text-muted);">${esc(m.subtitle)}</span></span>
              </label>
            `).join("")}
          </div>
          <button type="submit" class="btn btn-primary btn-full">Place Order &amp; Go to Sandbox Payment</button>
        </div>
        <aside class="summary-card sticky-summary">
          <h2 style="margin:0; font-size:1.15rem;">Order Summary</h2>
          ${items.map((it) => `<div class="summary-line" style="font-size:0.86rem;"><span><strong>${it.qty}×</strong> ${esc(it.kit.name)}</span><span>${rm(it.kit.price_rm * it.qty)}</span></div>`).join("")}
          <div class="summary-line" style="border-top:1px solid var(--border); padding-top:10px;"><span>Subtotal</span><strong>${rm(subtotal)}</strong></div>
          <div class="summary-line"><span>Shipping (Demo)</span><strong id="coShip">${shipping === 0 ? "FREE" : rm(shipping)}</strong></div>
          <div class="summary-line summary-total"><span>Total</span><span id="coTotal" style="color:var(--accent);">${rm(total)}</span></div>
        </aside>
      </form>
    `;

    const stSel = document.getElementById("coState");
    stSel.onchange = () => {
      const reg = STATE_TO_REGION[stSel.value] || "west";
      const sh = computeShipping(subtotal, reg);
      document.getElementById("coShip").textContent = sh === 0 ? "FREE" : rm(sh);
      document.getElementById("coTotal").textContent = rm(subtotal + sh);
    };

    document.getElementById("checkoutForm").onsubmit = (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      const stName = String(fd.get("state"));
      const reg = STATE_TO_REGION[stName] || "west";
      const sh = computeShipping(subtotal, reg);
      const orderNumber = "DHS-" + new Date().toISOString().slice(0, 10).replace(/-/g, "") + "-" + Math.random().toString(16).slice(2, 8).toUpperCase();
      const order = {
        orderNumber,
        userEmail: String(fd.get("email")).trim().toLowerCase(),
        customerName: String(fd.get("name")).trim(),
        customerPhone: String(fd.get("phone")).trim(),
        addressLine1: String(fd.get("addr1")).trim(),
        addressLine2: String(fd.get("addr2") || "").trim(),
        city: String(fd.get("city")).trim(),
        postcode: String(fd.get("postcode")).trim(),
        state: stName,
        region: reg,
        subtotal,
        shipping: sh,
        total: subtotal + sh,
        paymentMethod: String(fd.get("method")),
        paymentRef: "SBX-" + Math.random().toString(16).slice(2, 10).toUpperCase(),
        paymentStatus: "pending",
        orderStatus: "pending_payment",
        courierName: "",
        trackingNumber: "",
        createdAt: new Date().toISOString().slice(0, 16).replace("T", " "),
        items: items.map((it) => ({
          kitId: it.kit.id,
          kitNumber: it.kit.kit_number,
          kitName: it.kit.name,
          unitPrice: it.kit.price_rm,
          qty: it.qty,
          lineTotal: it.kit.price_rm * it.qty,
          isPreorder: !!it.kit.is_preorder,
        })),
      };
      state.orders.unshift(order);
      state.cart = [];
      saveState();
      renderHeader();
      navigate("#/sandbox/" + orderNumber);
    };
  }

  function renderSandbox(root, orderNumber) {
    const o = state.orders.find((x) => x.orderNumber === orderNumber);
    if (!o) {
      root.innerHTML = `<div class="empty-state"><h1>Order not found</h1><a href="#/" class="btn btn-primary">Catalog</a></div>`;
      return;
    }
    const pm = PAYMENT_METHODS[o.paymentMethod] || PAYMENT_METHODS.fpx;
    root.innerHTML = `
      <div class="auth-card" style="max-width:560px;">
        <div class="sandbox-banner">SANDBOX PAYMENT SIMULATOR — Demo only. No real money is charged.</div>
        <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:10px;">
          <div><div class="demo-tag">Order Number</div><div class="mono" style="font-weight:800;">${esc(o.orderNumber)}</div></div>
          <div style="text-align:right;"><div class="demo-tag">Amount Due</div><div style="font-size:1.55rem; font-weight:900; color:var(--accent);">${rm(o.total)}</div></div>
        </div>
        <div class="panel" style="margin:14px 0; padding:12px 14px; background:var(--bg);">
          <strong>${esc(pm.label)}</strong><div style="font-size:0.82rem; color:var(--text-muted);">Ref: <span class="mono">${esc(o.paymentRef)}</span></div>
        </div>
        ${o.paymentMethod === "fpx" ? `<div class="field" style="margin-bottom:14px;"><label>Simulated FPX Bank</label><select>${FPX_BANKS.map((b) => `<option>${esc(b)}</option>`).join("")}</select></div>` : ""}
        ${o.paymentMethod === "tng" ? `<div class="qr-demo-box" style="margin-bottom:14px;"><div style="font-size:2.4rem;">📱</div><strong>Simulated DuitNow / Touch 'n Go QR</strong><div style="font-size:0.82rem; color:var(--text-muted);">Do not scan with a real app — tap Approve below.</div></div>` : ""}
        ${o.paymentMethod === "card" ? `<div class="panel" style="margin-bottom:14px; background:var(--bg); font-size:0.86rem; color:var(--text-muted);">No real card numbers are ever requested or stored in this demo.</div>` : ""}
        <div style="display:grid; gap:10px;">
          <button type="button" class="btn btn-primary btn-full" id="sbxApprove">Approve Test Payment (Simulate Paid)</button>
          <div style="display:grid; grid-template-columns:1fr 1fr; gap:10px;">
            <button type="button" class="btn btn-secondary btn-full" id="sbxFail">Simulate Failed</button>
            <button type="button" class="btn danger-btn btn-full" id="sbxCancel">Cancel Order</button>
          </div>
        </div>
      </div>
    `;
    document.getElementById("sbxApprove").onclick = () => {
      if (o.paymentStatus !== "paid") {
        o.items.forEach((it) => {
          if (!it.isPreorder) {
            const k = findKitById(it.kitId);
            if (k) k.stock_qty = Math.max(0, k.stock_qty - it.qty);
          }
        });
        o.paymentStatus = "paid";
        o.orderStatus = "processing";
        saveState();
      }
      flash("Sandbox payment approved! Order confirmed.", "success");
      navigate("#/order/" + o.orderNumber);
    };
    document.getElementById("sbxFail").onclick = () => {
      o.paymentStatus = "failed";
      saveState();
      flash("Sandbox payment declined (simulated failure).", "warning");
      navigate("#/order/" + o.orderNumber);
    };
    document.getElementById("sbxCancel").onclick = () => {
      o.paymentStatus = "failed";
      o.orderStatus = "cancelled";
      saveState();
      flash("Order cancelled.", "info");
      navigate("#/order/" + o.orderNumber);
    };
  }

  function renderOrderDetail(root, orderNumber) {
    const o = state.orders.find((x) => x.orderNumber === orderNumber);
    if (!o) {
      root.innerHTML = `<div class="empty-state"><h1>Order not found</h1><a href="#/track" class="btn btn-primary">Track Order</a></div>`;
      return;
    }
    const steps = ["pending_payment", "processing", "packed", "shipped", "delivered"];
    const idx = steps.indexOf(o.orderStatus);
    root.innerHTML = `
      <nav class="breadcrumb"><a href="#/">Catalog</a><span>›</span><span class="mono" style="color:var(--text); font-weight:700;">${esc(o.orderNumber)}</span></nav>
      <div class="panel" style="margin-bottom:18px;">
        <div style="display:flex; flex-wrap:wrap; justify-content:space-between; gap:10px;">
          <div><h1 class="mono" style="margin:0; font-size:1.5rem;">${esc(o.orderNumber)}</h1><p style="margin:4px 0 0; color:var(--text-muted); font-size:0.86rem;">Placed ${esc(o.createdAt)} · ${esc(PAYMENT_METHODS[o.paymentMethod]?.label || o.paymentMethod)}</p></div>
          <div style="display:flex; gap:8px; flex-wrap:wrap;">
            <span class="status-pill status-${esc(o.paymentStatus)}">Payment: ${esc(o.paymentStatus.toUpperCase())}</span>
            <span class="status-pill status-${esc(o.orderStatus)}">${esc(ORDER_STATUS_MAP[o.orderStatus] || o.orderStatus)}</span>
          </div>
        </div>
        ${o.orderStatus !== "cancelled" ? `
          <div class="timeline">${steps.map((s, i) => `
            <div class="timeline-step ${i < idx ? "done" : i === idx ? "current" : ""}">
              <div class="timeline-dot">${i < idx ? "✓" : i + 1}</div>
              <div>${esc(ORDER_STATUS_MAP[s])}</div>
            </div>`).join("")}
          </div>` : `<div class="sandbox-banner" style="margin:14px 0 0;">This order was cancelled.</div>`}
        ${o.trackingNumber ? `<div class="info-callout" style="margin:14px 0 0;"><strong>Courier Tracking:</strong> ${esc(o.courierName || "Courier")} — <span class="mono" style="font-weight:800;">${esc(o.trackingNumber)}</span></div>` : ""}
        ${o.paymentStatus === "pending" && o.orderStatus !== "cancelled" ? `<div style="margin-top:14px;"><a href="#/sandbox/${esc(o.orderNumber)}" class="btn btn-primary btn-sm">Complete Sandbox Payment</a></div>` : ""}
      </div>
      <div class="two-col">
        <div class="panel">
          <h2 style="margin:0 0 12px; font-size:1.15rem;">Items</h2>
          <div class="table-wrap"><table><thead><tr><th>Kit</th><th>Unit</th><th>Qty</th><th>Total</th></tr></thead>
            <tbody>${o.items.map((i) => `<tr><td><strong>${esc(i.kitName)}</strong><div style="font-size:0.76rem; color:var(--text-muted);">${esc(i.kitNumber)}</div></td><td>${rm(i.unitPrice)}</td><td>${i.qty}</td><td><strong>${rm(i.lineTotal)}</strong></td></tr>`).join("")}</tbody>
          </table></div>
        </div>
        <div class="summary-card">
          <h2 style="margin:0; font-size:1.15rem;">Summary &amp; Delivery</h2>
          <div class="summary-line"><span>Subtotal</span><strong>${rm(o.subtotal)}</strong></div>
          <div class="summary-line"><span>Shipping (${o.region === "east" ? "East" : "West"} MY)</span><strong>${o.shipping === 0 ? "FREE" : rm(o.shipping)}</strong></div>
          <div class="summary-line summary-total"><span>Total</span><span style="color:var(--accent);">${rm(o.total)}</span></div>
          <div style="border-top:1px solid var(--border); padding-top:10px; font-size:0.86rem; color:var(--text-muted);">
            <strong style="color:var(--text);">${esc(o.customerName)}</strong><br>${esc(o.addressLine1)}${o.addressLine2 ? ", " + esc(o.addressLine2) : ""}<br>${esc(o.postcode)} ${esc(o.city)}, ${esc(o.state)}<br>${esc(o.customerPhone)} · ${esc(o.userEmail)}
          </div>
        </div>
      </div>
    `;
  }

  function renderTrack(root) {
    root.innerHTML = `
      <div class="auth-card">
        <h1 style="margin:0 0 6px; font-size:1.55rem;">Track Your Order</h1>
        <p style="margin:0 0 18px; color:var(--text-muted); font-size:0.9rem;">Enter your Order Number and Email to view live demo tracking status.</p>
        <form id="trackForm" class="form-stack">
          <div class="field"><label>Order Number</label><input type="text" name="orderNumber" required class="mono" placeholder="DHS-20261231-ABC123"></div>
          <div class="field"><label>Email</label><input type="email" name="email" required placeholder="you@example.com"></div>
          <button type="submit" class="btn btn-primary btn-full">Track Order</button>
        </form>
      </div>
    `;
    document.getElementById("trackForm").onsubmit = (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      const num = String(fd.get("orderNumber")).trim().toUpperCase();
      const em = String(fd.get("email")).trim().toLowerCase();
      const found = state.orders.find((o) => o.orderNumber === num && o.userEmail === em);
      if (!found) flash("No matching order found in this browser's demo history.", "error");
      else navigate("#/order/" + found.orderNumber);
    };
  }

  function renderLogin(root) {
    root.innerHTML = `
      <div class="auth-card">
        <h1 style="margin:0 0 6px; font-size:1.55rem;">Log in</h1>
        <p style="margin:0 0 14px; color:var(--text-muted); font-size:0.86rem;">Browser demo accounts are stored in <code>localStorage</code> with SHA-256 hashing. Run <code>app.py</code> for real server-side <code>scrypt</code> auth.</p>
        <form id="loginForm" class="form-stack">
          <div class="field"><label>Email</label><input type="email" name="email" required placeholder="you@example.com"></div>
          <div class="field"><label>Password</label><input type="password" name="password" required placeholder="••••••••"></div>
          <button type="submit" class="btn btn-primary btn-full">Log in</button>
        </form>
        <div class="info-callout" style="margin:16px 0 0; font-size:0.82rem;">
          <strong>Demo Owner Login:</strong><br>
          Email: <code>admin@danishhobby.example</code><br>
          Password: <code>ChangeMe123!</code>
          <button type="button" class="btn btn-secondary btn-sm btn-full" id="demoAdminBtn" style="margin-top:8px;">Quick Login as Demo Owner</button>
        </div>
        <p style="margin:14px 0 0; text-align:center; font-size:0.88rem; color:var(--text-muted);">New? <a href="#/register" class="text-link">Create an account</a></p>
      </div>
    `;
    document.getElementById("demoAdminBtn").onclick = () => {
      state.currentUser = { name: "Danish (Owner Demo)", email: "admin@danishhobby.example", phone: "", role: "admin" };
      saveState();
      flash("Logged in as Demo Owner.", "success");
      navigate("#/admin");
    };
    document.getElementById("loginForm").onsubmit = async (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      const email = String(fd.get("email")).trim().toLowerCase();
      const pw = String(fd.get("password"));
      if (email === "admin@danishhobby.example" && pw === "ChangeMe123!") {
        state.currentUser = { name: "Danish (Owner Demo)", email, phone: "", role: "admin" };
        saveState();
        flash("Welcome back, Owner!", "success");
        navigate("#/admin");
        return;
      }
      const pwHash = await hashDemoPassword(pw);
      const user = state.users.find((u) => u.email === email && u.pwHash === pwHash);
      if (!user) flash("Invalid email or password.", "error");
      else {
        state.currentUser = { name: user.name, email: user.email, phone: user.phone, role: "customer" };
        saveState();
        flash(`Welcome back, ${user.name}!`, "success");
        navigate("#/account");
      }
    };
  }

  function renderRegister(root) {
    root.innerHTML = `
      <div class="auth-card">
        <h1 style="margin:0 0 6px; font-size:1.55rem;">Create Account</h1>
        <p style="margin:0 0 14px; color:var(--text-muted); font-size:0.86rem;">Stored locally in this browser for the GitHub Pages demo.</p>
        <form id="regForm" class="form-stack">
          <div class="field"><label>Full Name</label><input type="text" name="name" required></div>
          <div class="field"><label>Email</label><input type="email" name="email" required></div>
          <div class="field"><label>Phone (optional)</label><input type="tel" name="phone"></div>
          <div class="field"><label>Password (min 8 chars)</label><input type="password" name="password" minlength="8" required></div>
          <button type="submit" class="btn btn-primary btn-full">Create Account</button>
        </form>
        <p style="margin:14px 0 0; text-align:center; font-size:0.88rem; color:var(--text-muted);">Have an account? <a href="#/login" class="text-link">Log in</a></p>
      </div>
    `;
    document.getElementById("regForm").onsubmit = async (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      const email = String(fd.get("email")).trim().toLowerCase();
      if (state.users.some((u) => u.email === email)) {
        flash("That email already exists.", "warning");
        return;
      }
      const pwHash = await hashDemoPassword(String(fd.get("password")));
      const u = { name: String(fd.get("name")).trim(), email, phone: String(fd.get("phone") || "").trim(), pwHash };
      state.users.push(u);
      state.currentUser = { name: u.name, email: u.email, phone: u.phone, role: "customer" };
      saveState();
      flash("Account created!", "success");
      navigate("#/account");
    };
  }

  function renderAccount(root) {
    if (!state.currentUser) { navigate("#/login"); return; }
    const myOrders = isAdmin() ? state.orders : state.orders.filter((o) => o.userEmail === state.currentUser.email);
    root.innerHTML = `
      <div class="panel" style="margin-bottom:18px; display:flex; flex-wrap:wrap; justify-content:space-between; align-items:center; gap:12px;">
        <div><h1 style="margin:0; font-size:1.55rem;">Hello, ${esc(state.currentUser.name)}</h1><p style="margin:4px 0 0; color:var(--text-muted);">${esc(state.currentUser.email)} · ${esc(state.currentUser.role.toUpperCase())}</p></div>
        <div style="display:flex; gap:8px; flex-wrap:wrap;">
          ${isAdmin() ? `<a href="#/admin" class="btn btn-primary btn-sm">Open Admin Panel</a>` : ""}
          <a href="#/wishlist" class="btn btn-secondary btn-sm">Wishlist (${state.wishlist.length})</a>
          <button type="button" class="btn btn-secondary btn-sm" id="logoutBtn">Log out</button>
        </div>
      </div>
      <div class="panel">
        <h2 style="margin:0 0 12px; font-size:1.2rem;">Orders</h2>
        ${myOrders.length ? `<div class="table-wrap"><table><thead><tr><th>Order #</th><th>Total</th><th>Payment</th><th>Status</th><th>Tracking</th></tr></thead><tbody>${myOrders.map((o) => `<tr><td><a href="#/order/${esc(o.orderNumber)}" class="text-link mono">${esc(o.orderNumber)}</a></td><td><strong>${rm(o.total)}</strong></td><td><span class="status-pill status-${esc(o.paymentStatus)}">${esc(o.paymentStatus.toUpperCase())}</span></td><td><span class="status-pill status-${esc(o.orderStatus)}">${esc(ORDER_STATUS_MAP[o.orderStatus] || o.orderStatus)}</span></td><td class="mono">${esc(o.trackingNumber || "—")}</td></tr>`).join("")}</tbody></table></div>` : `<p style="margin:0; color:var(--text-muted);">No orders yet.</p>`}
      </div>
    `;
    document.getElementById("logoutBtn").onclick = () => {
      state.currentUser = null;
      saveState();
      flash("Logged out.", "info");
      navigate("#/");
    };
  }

  function renderWishlist(root) {
    const kits = state.wishlist.map(findKitById).filter((k) => k && k.is_active !== 0);
    root.innerHTML = `<h1 style="margin:0 0 16px; font-size:1.65rem;">My Wishlist</h1>` + (kits.length ? `<div class="kit-grid">${kits.map(kitCardHtml).join("")}</div>` : `<div class="empty-state"><h2 style="margin-top:0; color:var(--text);">Your wishlist is empty</h2><a href="#/" class="btn btn-primary">Explore Catalog</a></div>`);
    bindAddCartButtons(root);
  }

  function renderCredits(root) {
    const kits = activeKits();
    const wikiCount = kits.filter((k) => (k.image_source_name || "").includes("Wiki")).length;
    root.innerHTML = `
      <div class="panel">
        <h1 style="margin:0 0 8px; font-size:1.7rem;">Image Credits</h1>
        <p style="margin:0 0 14px; color:var(--text-muted);">This is an <strong>educational student assignment, not a real store</strong>. All kit names and box-art references belong to BANDAI SPIRITS / Sotsu / Sunrise.</p>
        <div class="info-callout">
          Official reference catalog: <a href="https://global.bandai-hobby.net/en-others/series/buildfighters/" target="_blank" rel="noopener noreferrer" class="text-link">Bandai Hobby Site – Gundam Build Fighters</a>.
          Verified box-art references matched strictly by kit number from <a href="https://gunpla.fandom.com/wiki/High_Grade_Build_Fighters" target="_blank" rel="noopener noreferrer" class="text-link">Gunpla Wiki</a>.
          Matched: <strong>${wikiCount}</strong> · Placeholders: <strong>${kits.length - wikiCount}</strong>.
        </div>
        <div class="table-wrap"><table><thead><tr><th>Preview</th><th>Kit #</th><th>Kit Name</th><th>Grade</th><th>Source</th><th>Credit Link</th></tr></thead>
          <tbody>${kits.map((k) => `<tr><td><img src="${esc(safeUrl(k.image_url))}" alt="${esc(k.name)}" class="thumb-mini" loading="lazy" referrerpolicy="no-referrer" onerror="this.onerror=null;this.src='${PLACEHOLDER}';"></td><td><strong>${esc(k.kit_number)}</strong></td><td><a href="#/kit/${esc(k.slug)}" style="font-weight:600;">${esc(k.name)}</a></td><td>${esc(k.grade)} ${esc(k.scale)}</td><td>${esc(k.image_source_name)}</td><td><a href="${esc(k.image_credit_url)}" target="_blank" rel="noopener noreferrer" class="text-link">Open source ↗</a></td></tr>`).join("")}</tbody>
        </table></div>
      </div>
    `;
  }

  function renderAdmin(root, tab) {
    if (!isAdmin()) {
      root.innerHTML = `<div class="auth-card"><h1 style="margin:0 0 8px;">Owner Admin Demo</h1><p style="color:var(--text-muted); font-size:0.9rem;">Please log in with the demo owner account to open the admin panel.</p><button type="button" class="btn btn-primary btn-full" id="adminGoLogin">Log in as Demo Owner</button></div>`;
      document.getElementById("adminGoLogin").onclick = () => {
        state.currentUser = { name: "Danish (Owner Demo)", email: "admin@danishhobby.example", phone: "", role: "admin" };
        saveState();
        navigate("#/admin");
      };
      return;
    }

    const activeTab = tab || "overview";
    const revenue = state.orders.filter((o) => o.paymentStatus === "paid").reduce((s, o) => s + o.total, 0);
    const lowKits = activeKits().filter((k) => !k.is_preorder && k.stock_qty <= LOW_STOCK);
    const outCount = activeKits().filter((k) => !k.is_preorder && k.stock_qty === 0).length;
    const pendingAlerts = state.alerts.filter((a) => !a.notified);

    const nav = `
      <div style="display:flex; flex-wrap:wrap; justify-content:space-between; align-items:center; gap:10px; margin-bottom:12px;">
        <h1 style="margin:0; font-size:1.6rem;">Owner Admin Panel <span class="demo-tag">(Browser Demo)</span></h1>
        <button type="button" class="btn btn-secondary btn-sm" id="resetDemoBtn">Reset Demo Data</button>
      </div>
      <nav class="admin-nav">
        <a href="#/admin" class="tab-chip ${activeTab === "overview" ? "active" : ""}">Overview</a>
        <a href="#/admin/products" class="tab-chip ${activeTab === "products" ? "active" : ""}">Products (${state.kits.length})</a>
        <a href="#/admin/orders" class="tab-chip ${activeTab === "orders" ? "active" : ""}">Orders (${state.orders.length})</a>
        <a href="#/admin/alerts" class="tab-chip ${activeTab === "alerts" ? "active" : ""}">Stock Alerts (${pendingAlerts.length})</a>
      </nav>
    `;

    if (activeTab === "products") {
      root.innerHTML = nav + `
        <div class="panel" style="margin-bottom:18px;">
          <h2 style="margin:0 0 12px; font-size:1.15rem;">Add New Kit</h2>
          <form id="addKitForm" class="form-stack">
            <div class="form-grid-2">
              <div class="field"><label>Kit Number</label><input name="kit_number" required placeholder="HGBF-068"></div>
              <div class="field"><label>Kit Name</label><input name="name" required placeholder="Custom Gunpla Kit"></div>
              <div class="field"><label>Grade</label><select name="grade"><option>HG</option><option>RG</option><option>MG</option></select></div>
              <div class="field"><label>Scale</label><select name="scale"><option>1/144</option><option>1/100</option></select></div>
              <div class="field"><label>Price (RM)</label><input name="price_rm" type="number" step="0.01" min="0" required value="78.00"></div>
              <div class="field"><label>Stock Qty</label><input name="stock_qty" type="number" min="0" required value="5"></div>
            </div>
            <div class="field"><label>Series</label><input name="series" list="admSeries" value="${SERIES_OPTIONS[0]}"><datalist id="admSeries">${SERIES_OPTIONS.map((s) => `<option value="${esc(s)}">`).join("")}</datalist></div>
            <div class="field"><label>Upload Photo (optional, saved locally in browser)</label><input type="file" id="admPhotoFile" accept="image/png,image/jpeg,image/webp"></div>
            <button type="submit" class="btn btn-primary btn-sm" style="width:fit-content;">+ Add Kit</button>
          </form>
        </div>
        <div class="panel" style="padding:12px;">
          <div class="table-wrap"><table><thead><tr><th>Kit</th><th>Price / Stock</th><th>Status</th><th>Action</th></tr></thead>
            <tbody>${state.kits.map((k) => `
              <tr>
                <td><strong>${esc(k.kit_number)}</strong> · ${esc(k.name)}<div style="font-size:0.74rem; color:var(--text-muted);">${esc(k.grade)} ${esc(k.scale)}</div></td>
                <td><div style="display:flex; gap:6px; flex-wrap:wrap; align-items:center;">
                  <input type="number" step="0.01" min="0" value="${k.price_rm.toFixed(2)}" class="cart-qty-input" style="width:88px;" data-p-price="${k.id}">
                  <input type="number" min="0" value="${k.stock_qty}" class="cart-qty-input" style="width:62px;" data-p-stock="${k.id}">
                  <button type="button" class="btn btn-secondary btn-sm" data-p-save="${k.id}">Save</button>
                </div></td>
                <td>${k.is_active === 0 ? `<span class="status-pill status-out">Hidden</span>` : `<span class="status-pill ${stockInfo(k).css}">${esc(stockInfo(k).label)}</span>`}</td>
                <td><button type="button" class="btn btn-sm ${k.is_active === 0 ? "btn-primary" : "danger-btn"}" data-p-toggle="${k.id}">${k.is_active === 0 ? "Restore" : "Remove"}</button></td>
              </tr>`).join("")}</tbody>
          </table></div>
        </div>
      `;
      document.getElementById("addKitForm").onsubmit = (e) => {
        e.preventDefault();
        const fd = new FormData(e.target);
        const finishAdd = (imgDataUrl) => {
          const kn = String(fd.get("kit_number")).trim().toUpperCase();
          const name = String(fd.get("name")).trim();
          state.kits.unshift({
            id: state.nextKitId++,
            slug: makeSlug(kn, name) + "-" + state.nextKitId,
            kit_number: kn,
            name,
            model_code: "",
            grade: String(fd.get("grade")),
            line: String(fd.get("grade")) === "HG" ? "HGBF" : String(fd.get("grade")),
            scale: String(fd.get("scale")),
            series: String(fd.get("series")),
            price_rm: Number(fd.get("price_rm")) || 0,
            stock_qty: Number(fd.get("stock_qty")) || 0,
            is_preorder: 0,
            preorder_release: "",
            description: "Added via Owner Admin Panel (browser demo).",
            featured: 0,
            is_active: 1,
            image_url: imgDataUrl || PLACEHOLDER,
            image_credit_url: "",
            image_source_name: imgDataUrl ? "Owner Upload (Demo)" : "Placeholder",
          });
          saveState();
          flash(`Added ${kn} ${name}.`, "success");
          renderAdmin(root, "products");
        };
        const file = document.getElementById("admPhotoFile").files[0];
        if (file && file.size <= 500 * 1024) {
          const reader = new FileReader();
          reader.onload = () => finishAdd(String(reader.result));
          reader.readAsDataURL(file);
        } else {
          if (file) flash("Photo over 500 KB skipped for browser storage; placeholder used.", "warning");
          finishAdd("");
        }
      };
      root.querySelectorAll("[data-p-save]").forEach((btn) => {
        btn.onclick = () => {
          const id = Number(btn.dataset.pSave);
          const k = findKitById(id);
          k.price_rm = Math.max(0, Number(root.querySelector(`[data-p-price="${id}"]`).value) || 0);
          k.stock_qty = Math.max(0, Number(root.querySelector(`[data-p-stock="${id}"]`).value) || 0);
          saveState();
          flash(`Updated ${k.kit_number}.`, "success");
          renderAdmin(root, "products");
        };
      });
      root.querySelectorAll("[data-p-toggle]").forEach((btn) => {
        btn.onclick = () => {
          const k = findKitById(Number(btn.dataset.pToggle));
          k.is_active = k.is_active === 0 ? 1 : 0;
          saveState();
          flash(`${k.name} ${k.is_active ? "restored" : "removed from storefront"}.`, "info");
          renderAdmin(root, "products");
        };
      });
    } else if (activeTab === "orders") {
      root.innerHTML = nav + `
        <div class="panel" style="padding:12px;">
          ${state.orders.length ? `<div class="table-wrap"><table><thead><tr><th>Order #</th><th>Customer / Total</th><th>Status &amp; Courier Tracking</th><th>Save</th></tr></thead>
            <tbody>${state.orders.map((o) => `
              <tr>
                <td><a href="#/order/${esc(o.orderNumber)}" class="text-link mono">${esc(o.orderNumber)}</a><div style="font-size:0.74rem;"><span class="status-pill status-${esc(o.paymentStatus)}">${esc(o.paymentStatus.toUpperCase())}</span></div></td>
                <td><strong>${esc(o.customerName)}</strong><div style="font-size:0.8rem;">${rm(o.total)} · ${esc(o.state)}</div></td>
                <td><div style="display:flex; flex-wrap:wrap; gap:6px;">
                  <select data-o-status="${esc(o.orderNumber)}" style="height:36px; border-radius:8px; border:1px solid var(--border); background:var(--bg); padding:0 8px;">${ORDER_STATUSES.map(([k, l]) => `<option value="${k}" ${o.orderStatus === k ? "selected" : ""}>${esc(l)}</option>`).join("")}</select>
                  <select data-o-courier="${esc(o.orderNumber)}" style="height:36px; border-radius:8px; border:1px solid var(--border); background:var(--bg); padding:0 8px;"><option value="">Courier</option>${COURIERS.map((c) => `<option ${o.courierName === c ? "selected" : ""}>${esc(c)}</option>`).join("")}</select>
                  <input type="text" class="cart-qty-input mono" style="width:140px;" placeholder="Tracking #" value="${esc(o.trackingNumber)}" data-o-track="${esc(o.orderNumber)}">
                </div></td>
                <td><button type="button" class="btn btn-primary btn-sm" data-o-save="${esc(o.orderNumber)}">Save</button></td>
              </tr>`).join("")}</tbody>
          </table></div>` : `<p style="margin:0; padding:10px; color:var(--text-muted);">No orders placed yet. Try checking out from the catalog!</p>`}
        </div>
      `;
      root.querySelectorAll("[data-o-save]").forEach((btn) => {
        btn.onclick = () => {
          const num = btn.dataset.oSave;
          const o = state.orders.find((x) => x.orderNumber === num);
          o.orderStatus = root.querySelector(`[data-o-status="${num}"]`).value;
          o.courierName = root.querySelector(`[data-o-courier="${num}"]`).value;
          o.trackingNumber = root.querySelector(`[data-o-track="${num}"]`).value.trim();
          saveState();
          flash(`Saved order ${num}.`, "success");
          renderAdmin(root, "orders");
        };
      });
    } else if (activeTab === "alerts") {
      root.innerHTML = nav + `
        <div class="panel" style="padding:12px;">
          ${state.alerts.length ? `<div class="table-wrap"><table><thead><tr><th>Kit</th><th>Email</th><th>Type</th><th>Status</th><th>Action</th></tr></thead>
            <tbody>${state.alerts.map((a) => {
              const k = findKitById(a.kitId);
              return `<tr><td>${k ? esc(k.kit_number + " " + k.name) : "—"}</td><td>${esc(a.email)}</td><td>${esc(a.alertType)}</td><td>${a.notified ? "Notified" : "Waiting"}</td><td>${!a.notified ? `<button type="button" class="btn btn-secondary btn-sm" data-a-done="${a.id}">Mark Notified</button>` : "—"}</td></tr>`;
            }).join("")}</tbody>
          </table></div>` : `<p style="margin:0; padding:10px; color:var(--text-muted);">No customer alerts yet.</p>`}
        </div>
      `;
      root.querySelectorAll("[data-a-done]").forEach((btn) => {
        btn.onclick = () => {
          const a = state.alerts.find((x) => x.id === Number(btn.dataset.aDone));
          if (a) a.notified = true;
          saveState();
          renderAdmin(root, "alerts");
        };
      });
    } else {
      root.innerHTML = nav + `
        <div class="kpi-grid">
          <div class="kpi-card"><div class="kpi-label">Paid Revenue (Demo)</div><div class="kpi-value accent">${rm(revenue)}</div></div>
          <div class="kpi-card"><div class="kpi-label">Total Orders</div><div class="kpi-value">${state.orders.length}</div></div>
          <div class="kpi-card"><div class="kpi-label">Low / Out of Stock</div><div class="kpi-value warn">${lowKits.length - outCount} / ${outCount}</div></div>
          <div class="kpi-card"><div class="kpi-label">Pending Alerts</div><div class="kpi-value">${pendingAlerts.length}</div></div>
        </div>
        <div class="panel">
          <h2 style="margin:0 0 12px; font-size:1.15rem;">Low-Stock &amp; Out-of-Stock Warnings (≤ ${LOW_STOCK})</h2>
          ${lowKits.length ? `<div class="table-wrap"><table><thead><tr><th>Kit</th><th>Stock</th><th>Manage</th></tr></thead><tbody>${lowKits.map((k) => `<tr><td><strong>${esc(k.kit_number)}</strong> ${esc(k.name)}</td><td><span class="status-pill ${k.stock_qty === 0 ? "status-out" : "status-low"}">${k.stock_qty} left</span></td><td><a href="#/admin/products" class="text-link">Restock</a></td></tr>`).join("")}</tbody></table></div>` : `<p style="margin:0; color:var(--text-muted);">All kits stocked!</p>`}
        </div>
      `;
    }

    document.getElementById("resetDemoBtn").onclick = () => {
      state = defaultState();
      state.currentUser = { name: "Danish (Owner Demo)", email: "admin@danishhobby.example", phone: "", role: "admin" };
      saveState();
      flash("Demo catalog & orders reset.", "info");
      renderAdmin(root, activeTab);
    };
  }

  function render() {
    renderHeader();
    renderFlashes();
    const root = document.getElementById("appRoot");
    const { path } = parseRoute();
    const mNav = document.getElementById("mobileNav");
    if (mNav) mNav.classList.remove("open");

    if (path === "/" || path === "") renderCatalog(root, false);
    else if (path === "/preorders") renderCatalog(root, true);
    else if (path.startsWith("/kit/")) renderProduct(root, decodeURIComponent(path.slice(5)));
    else if (path === "/cart") renderCart(root);
    else if (path === "/checkout") renderCheckout(root);
    else if (path.startsWith("/sandbox/")) renderSandbox(root, decodeURIComponent(path.slice(9)));
    else if (path.startsWith("/order/")) renderOrderDetail(root, decodeURIComponent(path.slice(7)));
    else if (path === "/track") renderTrack(root);
    else if (path === "/login") renderLogin(root);
    else if (path === "/register") renderRegister(root);
    else if (path === "/account") renderAccount(root);
    else if (path === "/wishlist") renderWishlist(root);
    else if (path === "/credits") renderCredits(root);
    else if (path === "/admin") renderAdmin(root, "overview");
    else if (path.startsWith("/admin/")) renderAdmin(root, path.slice(7));
    else renderCatalog(root, false);

    window.scrollTo({ top: 0 });
  }

  window.addEventListener("hashchange", render);
  document.addEventListener("DOMContentLoaded", render);
})();
