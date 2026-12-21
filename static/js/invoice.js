(function () {
  "use strict";

  const rows = document.getElementById("item-rows");
  const cur = window.AIVCurrency;
  const val = (id) => document.getElementById(id).value;
  const fmt = (amount, code) => cur.formatCurrency(amount, code);

  // Dynamic invoice sequence preview & live sync
  const seqInput = document.getElementById("sequence_number");
  const seqPreview = document.getElementById("sequence-preview");
  const seqStatus = document.getElementById("sequence-status");
  const refreshSeqBtn = document.getElementById("refresh-seq-btn");
  let seqMeta = { prefix: "AIV", year: new Date().getFullYear(), used: new Set() };
  let userEditedSeq = false;

  function renderSeqPreview() {
    if (!seqInput || !seqPreview) return;
    const num = Math.max(1, parseInt(seqInput.value || "1", 10) || 1);
    seqPreview.textContent = `${seqMeta.prefix}-${seqMeta.year}-${String(num).padStart(4, "0")}`;
    if (seqStatus) {
      if (seqMeta.used.has(num)) {
        seqStatus.textContent = "Already exists — pick another";
        seqStatus.className = "error-text";
      } else {
        seqStatus.textContent = userEditedSeq ? "Custom sequence" : "Auto-assigned";
        seqStatus.className = "";
      }
    }
  }

  async function fetchNextSequence(forceUpdate) {
    if (!seqInput) return;
    try {
      const res = await fetch("/api/invoice/next-number");
      const data = await res.json();
      if (!data.ok) return;
      seqMeta = {
        prefix: data.prefix || "AIV",
        year: data.year || new Date().getFullYear(),
        used: new Set(data.used_sequences || []),
      };
      if (forceUpdate || !userEditedSeq) {
        seqInput.value = data.next_number;
        userEditedSeq = false;
      }
      renderSeqPreview();
    } catch (_e) {}
  }

  if (seqInput) {
    seqInput.addEventListener("input", () => {
      userEditedSeq = true;
      renderSeqPreview();
    });
    if (refreshSeqBtn) {
      refreshSeqBtn.addEventListener("click", () => fetchNextSequence(true));
    }
    window.addEventListener("focus", () => fetchNextSequence(false));
    document.addEventListener("visibilitychange", () => {
      if (!document.hidden) fetchNextSequence(false);
    });
    fetchNextSequence(false);
  }

  function escapeHtml(s) {
    return String(s).replace(/[&<>"']/g, (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])
    );
  }

  function applyCurrencyStep() {
    const step = cur.stepForCurrency(val("currency"));
    rows.querySelectorAll(".price").forEach((input) => {
      input.setAttribute("step", step);
    });
  }

  function addRow(item = {}) {
    const code = val("currency");
    const step = cur.stepForCurrency(code);
    const tr = document.createElement("tr");
    tr.innerHTML =
      `<td data-label="Description"><input class="desc" placeholder="Service or product" value="${escapeHtml(item.description || "")}" required></td>` +
      `<td data-label="HSN / SAC"><input class="hsn" placeholder="HSN/SAC" value="${escapeHtml(item.hsn_sac || "")}"></td>` +
      `<td data-label="Qty"><input class="qty" type="number" min="0.01" step="any" value="${item.quantity || 1}"></td>` +
      `<td data-label="Unit price"><input class="price" type="number" min="0" step="${step}" value="${item.unit_price || 0}"></td>` +
      `<td data-label="Discount %"><input class="discount" type="number" min="0" max="100" step="0.01" value="${item.discount_percent || 0}"></td>` +
      `<td data-label="Line total" class="line-total">${escapeHtml(fmt(0, code))}</td>` +
      `<td class="remove-cell"><button type="button" class="remove-row" aria-label="Remove item">×</button></td>`;
    rows.appendChild(tr);
    tr.querySelectorAll("input").forEach((el) => el.addEventListener("input", calculate));
    tr.querySelector(".remove-row").addEventListener("click", () => {
      tr.remove();
      calculate();
    });
    calculate();
  }

  function calculate() {
    const code = val("currency");
    let subtotal = 0;
    let discount = 0;
    [...rows.children].forEach((tr) => {
      const q = Number(tr.querySelector(".qty").value) || 0;
      const p = Number(tr.querySelector(".price").value) || 0;
      const d = Math.min(100, Math.max(0, Number(tr.querySelector(".discount").value) || 0));
      const gross = q * p;
      const disc = (gross * d) / 100;
      subtotal += gross;
      discount += disc;
      tr.querySelector(".line-total").textContent = fmt(gross - disc, code);
    });
    const taxable = subtotal - discount;
    const enabled = document.getElementById("gst_enabled").checked;
    const rate = enabled ? Number(val("gst_rate")) || 0 : 0;
    const tax = (taxable * rate) / 100;
    const intra = val("tax_mode") === "intra";
    document.getElementById("subtotal").textContent = fmt(subtotal, code);
    document.getElementById("discount-total").textContent = fmt(discount, code);
    document.getElementById("taxable-total").textContent = fmt(taxable, code);
    document.getElementById("cgst").textContent = fmt(intra ? tax / 2 : 0, code);
    document.getElementById("sgst").textContent = fmt(intra ? tax / 2 : 0, code);
    document.getElementById("igst").textContent = fmt(intra ? 0 : tax, code);
    document.getElementById("grand-total").textContent = fmt(taxable + tax, code);
    ["cgst-row", "sgst-row"].forEach((id) => {
      document.getElementById(id).hidden = !enabled || !intra;
    });
    document.getElementById("igst-row").hidden = !enabled || intra;
    document.getElementById("gst-fields").hidden = !enabled;
  }

  document.getElementById("add-row").addEventListener("click", () => addRow());
  document.getElementById("currency").addEventListener("change", () => {
    applyCurrencyStep();
    calculate();
  });
  ["gst_enabled", "gst_rate", "tax_mode"].forEach((id) =>
    document.getElementById(id).addEventListener("change", calculate)
  );

  if (Array.isArray(window.AIV_EDIT_ITEMS) && window.AIV_EDIT_ITEMS.length) {
    window.AIV_EDIT_ITEMS.forEach((item) => addRow(item));
  } else {
    addRow();
  }

  document.getElementById("invoice-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const button = document.getElementById("save-invoice");
    const msg = document.getElementById("form-message");
    const items = [...rows.children].map((tr) => ({
      description: tr.querySelector(".desc").value,
      hsn_sac: tr.querySelector(".hsn").value,
      quantity: tr.querySelector(".qty").value,
      unit_price: tr.querySelector(".price").value,
      discount_percent: tr.querySelector(".discount").value,
    }));
    const payload = {
      invoice_type: val("invoice_type"),
      invoice_date: val("invoice_date"),
      due_date: val("due_date"),
      sequence_number: seqInput ? seqInput.value : undefined,
      currency: val("currency"),
      customer_name: val("customer_name"),
      customer_phone: val("customer_phone"),
      customer_email: val("customer_email"),
      customer_address: val("customer_address"),
      customer_gstin: val("customer_gstin"),
      customer_state: val("customer_state"),
      customer_state_code: val("customer_state_code"),
      gst_enabled: document.getElementById("gst_enabled").checked,
      gst_rate: val("gst_rate"),
      tax_mode: val("tax_mode"),
      items,
      notes: val("notes"),
    };
    button.disabled = true;
    button.textContent = "Saving…";
    msg.textContent = "";
    try {
      const response = await fetch(window.location.pathname, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const result = await response.json();
      if (!response.ok || !result.ok) throw new Error(result.error || "Unable to save invoice.");
      window.location.href = result.view_url;
    } catch (err) {
      msg.textContent = err.message;
      msg.className = "help error-text";
      button.disabled = false;
      button.textContent = "Save invoice & preview";
    }
  });
})();
