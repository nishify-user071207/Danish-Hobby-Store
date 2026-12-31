/* Danish Hobby Store — lightweight UI interactions */
(function () {
  const THEME_KEY = "dhs-theme";
  const root = document.documentElement;

  function applyTheme(theme) {
    root.setAttribute("data-theme", theme);
    const label = document.querySelectorAll("[data-theme-label]");
    label.forEach((el) => {
      el.textContent = theme === "dark" ? "Light" : "Dark";
    });
    const icon = document.querySelectorAll("[data-theme-icon]");
    icon.forEach((el) => {
      el.textContent = theme === "dark" ? "☀️" : "🌙";
    });
  }

  // Initialize theme from localStorage or system preference
  const saved = localStorage.getItem(THEME_KEY);
  const initial = saved || (window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
  applyTheme(initial);

  document.addEventListener("DOMContentLoaded", () => {
    applyTheme(root.getAttribute("data-theme") || initial);

    // Theme toggle button
    document.querySelectorAll("[data-toggle-theme]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const next = root.getAttribute("data-theme") === "dark" ? "light" : "dark";
        localStorage.setItem(THEME_KEY, next);
        applyTheme(next);
      });
    });

    // Mobile navigation drawer
    const menuBtn = document.getElementById("mobileMenuBtn");
    const mobileNav = document.getElementById("mobileNav");
    if (menuBtn && mobileNav) {
      menuBtn.addEventListener("click", () => {
        const isOpen = mobileNav.classList.toggle("open");
        menuBtn.setAttribute("aria-expanded", String(isOpen));
      });
    }

    // Mobile filter collapse
    const filterToggle = document.getElementById("filterToggleBtn");
    const filterPanel = document.getElementById("filterPanel");
    if (filterToggle && filterPanel) {
      filterToggle.addEventListener("click", () => {
        const isOpen = filterPanel.classList.toggle("open");
        filterToggle.setAttribute("aria-expanded", String(isOpen));
      });
    }

    // Product gallery thumbnail switcher
    const mainImg = document.getElementById("galleryMainImg");
    const captionEl = document.getElementById("galleryCaption");
    const thumbs = document.querySelectorAll("[data-gallery-thumb]");
    thumbs.forEach((thumb) => {
      thumb.addEventListener("click", () => {
        if (mainImg) mainImg.src = thumb.dataset.src;
        if (captionEl && thumb.dataset.caption) captionEl.textContent = thumb.dataset.caption;
        thumbs.forEach((t) => t.classList.remove("active"));
        thumb.classList.add("active");
      });
    });
  });
})();
