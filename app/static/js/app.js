window.CanteenUI = (() => {
  const csrfToken = () =>
    document.querySelector('meta[name="csrf-token"]')?.getAttribute("content") || "";

  function showToast(message, type = "info") {
    const container = document.getElementById("toast-container");
    if (!container) return;
    const el = document.createElement("div");
    el.className = `toast ${type}`;
    el.setAttribute("role", "status");
    el.textContent = message;
    container.appendChild(el);
    setTimeout(() => {
      el.style.opacity = "0";
      el.style.transform = "translateY(6px)";
      el.style.transition = "all 200ms ease";
      setTimeout(() => el.remove(), 220);
    }, 3600);
  }

  async function apiFetch(url, options = {}) {
    const opts = { ...options };
    opts.headers = { ...(opts.headers || {}) };
    const method = (opts.method || "GET").toUpperCase();
    if (["POST", "PUT", "PATCH", "DELETE"].includes(method)) {
      opts.headers["X-CSRF-Token"] = csrfToken();
      if (!(opts.body instanceof FormData) && !opts.headers["Content-Type"]) {
        opts.headers["Content-Type"] = "application/json";
      }
    }
    const resp = await fetch(url, opts);
    let data = {};
    const ct = resp.headers.get("content-type") || "";
    if (ct.includes("application/json")) {
      data = await resp.json();
    }
    if (!resp.ok) {
      const msg = data.error || `Request failed (${resp.status})`;
      throw new Error(msg);
    }
    return data;
  }

  function animateNumber(el, target, suffix = "", decimals = 0) {
    if (!el) return;
    const end = Number(target) || 0;
    const start = 0;
    const duration = 420;
    const t0 = performance.now();
    function step(now) {
      const p = Math.min((now - t0) / duration, 1);
      const eased = 1 - Math.pow(1 - p, 3);
      const val = start + (end - start) * eased;
      el.textContent = `${val.toLocaleString("en-IN", {
        minimumFractionDigits: decimals,
        maximumFractionDigits: decimals,
      })}${suffix}`;
      if (p < 1) requestAnimationFrame(step);
    }
    requestAnimationFrame(step);
  }

  function escapeHtml(str) {
    return String(str ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");
  }

  function initMobileNav() {
    const btn = document.getElementById("mobile-menu-btn");
    const sidebar = document.getElementById("sidebar");
    const overlay = document.getElementById("sidebar-overlay");
    if (!btn || !sidebar || !overlay) return;
    const close = () => {
      sidebar.classList.remove("open");
      overlay.classList.remove("open");
    };
    btn.addEventListener("click", () => {
      sidebar.classList.toggle("open");
      overlay.classList.toggle("open");
    });
    overlay.addEventListener("click", close);
  }

  document.addEventListener("DOMContentLoaded", initMobileNav);

  return {
    apiFetch,
    showToast,
    animateNumber,
    escapeHtml,
    csrfToken,
  };
})();
