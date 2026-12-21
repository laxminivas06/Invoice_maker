/* Centralized international currency formatting & searchable picker */
(function () {
  "use strict";

  const catalog = Array.isArray(window.AIV_CURRENCIES) ? window.AIV_CURRENCIES : [];
  const byCode = new Map(catalog.map((c) => [c.code.toUpperCase(), c]));

  function getCurrencyInfo(code) {
    const upper = String(code || "INR").trim().toUpperCase();
    return (
      byCode.get(upper) ||
      byCode.get("INR") || {
        code: upper || "INR",
        name: upper || "Indian Rupee",
        symbol: upper || "₹",
        country: "",
        decimals: 2,
        locale: "en-IN",
      }
    );
  }

  function getDecimals(code) {
    const info = getCurrencyInfo(code);
    return Number.isInteger(info.decimals) ? info.decimals : 2;
  }

  function getSymbol(code) {
    return getCurrencyInfo(code).symbol;
  }

  function normalizeLocale(code, explicitLocale) {
    if (explicitLocale) return explicitLocale;
    const info = getCurrencyInfo(code);
    if (info.locale) return info.locale.replace("_", "-");
    return (typeof navigator !== "undefined" && navigator.language) || "en-US";
  }

  /**
   * Format an amount using the browser's built-in Intl.NumberFormat API.
   * Falls back cleanly if a runtime lacks full ISO 4217 symbol data.
   */
  function formatCurrency(amount, currencyCode, locale) {
    const info = getCurrencyInfo(currencyCode);
    const code = info.code;
    const decimals = getDecimals(code);
    const num = Number(amount) || 0;
    const targetLocale = normalizeLocale(code, locale);

    try {
      const formatted = new Intl.NumberFormat(targetLocale, {
        style: "currency",
        currency: code,
        currencyDisplay: "symbol",
        minimumFractionDigits: decimals,
        maximumFractionDigits: decimals,
      }).format(num);
      return formatted;
    } catch (_err) {
      const absNum = Math.abs(num);
      let numStr;
      try {
        numStr = new Intl.NumberFormat(targetLocale, {
          minimumFractionDigits: decimals,
          maximumFractionDigits: decimals,
        }).format(absNum);
      } catch (_err2) {
        numStr = absNum.toFixed(decimals);
      }
      return (num < 0 ? "-" : "") + info.symbol + " " + numStr;
    }
  }

  function stepForCurrency(code) {
    const d = getDecimals(code);
    if (d === 0) return "1";
    return "0." + "0".repeat(d - 1) + "1";
  }

  function escapeHtml(value) {
    return String(value).replace(/[&<>"']/g, (ch) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch])
    );
  }

  function formatOptionLabel(c) {
    return `${c.symbol} ${c.name} (${c.code})`;
  }

  /**
   * Enhance any [data-currency-picker] element containing:
   *  - input[type="hidden"] (authoritative ISO 4217 code)
   *  - button.cp-trigger
   *  - .cp-panel > input.cp-search + ul.cp-list
   */
  function initCurrencyPicker(root) {
    if (!root || root.dataset.cpInitialized === "1") return;
    root.dataset.cpInitialized = "1";

    const hiddenInput = root.querySelector('input[type="hidden"]');
    const trigger = root.querySelector(".cp-trigger");
    const panel = root.querySelector(".cp-panel");
    const searchInput = root.querySelector(".cp-search");
    const list = root.querySelector(".cp-list");
    if (!hiddenInput || !trigger || !panel || !searchInput || !list) return;

    let activeIndex = -1;
    let filtered = catalog.slice();

    function renderTrigger() {
      const info = getCurrencyInfo(hiddenInput.value);
      trigger.innerHTML =
        `<span class="cp-trigger-main">` +
        `<span class="cp-badge">${escapeHtml(info.symbol)}</span>` +
        `<span class="cp-label"><strong>${escapeHtml(info.name)}</strong> <span class="cp-code">(${escapeHtml(info.code)})</span>` +
        (info.country ? `<small class="cp-country">${escapeHtml(info.country)}</small>` : "") +
        `</span></span><span class="cp-caret" aria-hidden="true">▾</span>`;
    }

    function renderList() {
      const current = String(hiddenInput.value || "").toUpperCase();
      if (!filtered.length) {
        list.innerHTML = `<li class="cp-empty">No matching currencies</li>`;
        activeIndex = -1;
        return;
      }
      list.innerHTML = filtered
        .map((c, idx) => {
          const isSelected = c.code === current;
          const isActive = idx === activeIndex;
          return (
            `<li role="option" class="cp-option${isSelected ? " selected" : ""}${isActive ? " active" : ""}" ` +
            `data-code="${escapeHtml(c.code)}" data-index="${idx}" aria-selected="${isSelected}">` +
            `<span class="cp-opt-sym">${escapeHtml(c.symbol)}</span>` +
            `<span class="cp-opt-text"><strong>${escapeHtml(c.name)}</strong> ` +
            `<span class="cp-code">(${escapeHtml(c.code)})</span>` +
            (c.country ? `<small>${escapeHtml(c.country)}</small>` : "") +
            `</span>` +
            `<span class="cp-opt-dec">${c.decimals} dec</span>` +
            `</li>`
          );
        })
        .join("");
    }

    function openPanel() {
      panel.hidden = false;
      trigger.setAttribute("aria-expanded", "true");
      root.classList.add("open");
      searchInput.value = "";
      filtered = catalog.slice();
      activeIndex = Math.max(
        0,
        filtered.findIndex((c) => c.code === String(hiddenInput.value || "").toUpperCase())
      );
      renderList();
      setTimeout(() => {
        searchInput.focus();
        const activeEl = list.querySelector(".cp-option.active");
        if (activeEl) activeEl.scrollIntoView({ block: "nearest" });
      }, 0);
    }

    function closePanel(returnFocus) {
      panel.hidden = true;
      trigger.setAttribute("aria-expanded", "false");
      root.classList.remove("open");
      if (returnFocus) trigger.focus();
    }

    function selectCode(code) {
      const info = getCurrencyInfo(code);
      const changed = hiddenInput.value.toUpperCase() !== info.code;
      hiddenInput.value = info.code;
      renderTrigger();
      closePanel(true);
      if (changed) {
        hiddenInput.dispatchEvent(new Event("change", { bubbles: true }));
      }
    }

    function filterList() {
      const q = searchInput.value.trim().toLowerCase();
      if (!q) {
        filtered = catalog.slice();
      } else {
        filtered = catalog.filter((c) => {
          return (
            c.code.toLowerCase().includes(q) ||
            c.name.toLowerCase().includes(q) ||
            c.symbol.toLowerCase().includes(q) ||
            (c.country || "").toLowerCase().includes(q)
          );
        });
      }
      activeIndex = filtered.length ? 0 : -1;
      renderList();
    }

    trigger.addEventListener("click", () => {
      if (panel.hidden) openPanel();
      else closePanel(false);
    });

    searchInput.addEventListener("input", filterList);

    searchInput.addEventListener("keydown", (e) => {
      if (e.key === "ArrowDown") {
        e.preventDefault();
        if (filtered.length) {
          activeIndex = (activeIndex + 1) % filtered.length;
          renderList();
          const el = list.querySelector(".cp-option.active");
          if (el) el.scrollIntoView({ block: "nearest" });
        }
      } else if (e.key === "ArrowUp") {
        e.preventDefault();
        if (filtered.length) {
          activeIndex = (activeIndex - 1 + filtered.length) % filtered.length;
          renderList();
          const el = list.querySelector(".cp-option.active");
          if (el) el.scrollIntoView({ block: "nearest" });
        }
      } else if (e.key === "Enter") {
        e.preventDefault();
        if (activeIndex >= 0 && filtered[activeIndex]) {
          selectCode(filtered[activeIndex].code);
        }
      } else if (e.key === "Escape") {
        e.preventDefault();
        closePanel(true);
      }
    });

    list.addEventListener("click", (e) => {
      const opt = e.target.closest(".cp-option");
      if (!opt) return;
      selectCode(opt.dataset.code);
    });

    document.addEventListener("click", (e) => {
      if (!panel.hidden && !root.contains(e.target)) {
        closePanel(false);
      }
    });

    renderTrigger();
  }

  function initAllPickers() {
    document.querySelectorAll("[data-currency-picker]").forEach(initCurrencyPicker);
  }

  window.AIVCurrency = {
    catalog,
    getCurrencyInfo,
    getDecimals,
    getSymbol,
    formatCurrency,
    stepForCurrency,
    formatOptionLabel,
    initCurrencyPicker,
    initAllPickers,
  };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initAllPickers);
  } else {
    initAllPickers();
  }
})();
