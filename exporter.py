"""On-demand in-memory PDF and PNG invoice generators.

Tries Playwright Chromium first for exact HTML/CSS rendering, and falls back
automatically to pure-Python ReportLab (PDF) and Pillow (PNG) when Chromium is
unavailable (such as on PythonAnywhere).
"""

import io
import os
from pathlib import Path

from currency import format_currency


def _find_font_pair():
    """Locate a Unicode-capable regular/bold TrueType font pair on Windows or Linux."""
    candidates = [
        # Linux / PythonAnywhere DejaVu (supports ₹, €, £, ¥, etc.)
        ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
        ("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf", "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"),
        # Windows
        (r"C:\Windows\Fonts\arial.ttf", r"C:\Windows\Fonts\arialbd.ttf"),
        (r"C:\Windows\Fonts\segoeui.ttf", r"C:\Windows\Fonts\segoeuib.ttf"),
        (r"C:\Windows\Fonts\DejaVuSans.ttf", r"C:\Windows\Fonts\DejaVuSans-Bold.ttf"),
    ]
    for reg, bold in candidates:
        if Path(reg).is_file():
            return reg, bold if Path(bold).is_file() else reg
    return None, None


def _resolve_upload(uploads_dir: Path, filename: str):
    name = str(filename or "").strip()
    if not name:
        return None
    root = uploads_dir.resolve()
    target = (root / Path(name).name).resolve()
    if target.parent == root and target.is_file():
        return target
    return None


def _safe_text(val, font_supports_unicode=True, currency_code="INR"):
    s = str(val or "")
    if font_supports_unicode:
        return s
    return s.replace("₹", "INR ").replace("€", "EUR ").replace("£", "GBP ").replace("¥", "JPY ")


def generate_pdf_bytes(html: str, inv: dict, cfg: dict, uploads_dir: Path) -> bytes:
    """Return valid PDF bytes in memory."""
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True, args=["--no-sandbox"])
            try:
                page = browser.new_page()
                page.set_content(html, wait_until="networkidle")
                return page.pdf(format="A4", print_background=True, prefer_css_page_size=True)
            finally:
                browser.close()
    except Exception:
        return _generate_pdf_reportlab(inv, cfg, uploads_dir)


def generate_png_bytes(html: str, inv: dict, cfg: dict, uploads_dir: Path) -> bytes:
    """Return valid PNG bytes in memory."""
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True, args=["--no-sandbox"])
            try:
                page = browser.new_page(viewport={"width": 1240, "height": 1754}, device_scale_factor=2)
                page.set_content(html, wait_until="networkidle")
                return page.locator(".invoice-page").screenshot(type="png")
            finally:
                browser.close()
    except Exception:
        return _generate_png_pillow(inv, cfg, uploads_dir)


def _generate_pdf_reportlab(inv: dict, cfg: dict, uploads_dir: Path) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    w, h = A4  # 595.27 x 841.89 pt
    navy = colors.HexColor("#1b2d91")
    ink = colors.HexColor("#171717")
    muted = colors.HexColor("#666666")
    line_gray = colors.HexColor("#e5e7eb")

    reg_path, bold_path = _find_font_pair()
    font_reg, font_bold = "Helvetica", "Helvetica-Bold"
    unicode_ok = False
    if reg_path:
        try:
            pdfmetrics.registerFont(TTFont("AIVSans", reg_path))
            pdfmetrics.registerFont(TTFont("AIVSans-Bold", bold_path))
            font_reg, font_bold = "AIVSans", "AIVSans-Bold"
            unicode_ok = True
        except Exception:
            pass

    margin = 34
    y = h - 34

    # Header: Logo & INVOICE
    logo_path = _resolve_upload(uploads_dir, cfg.get("logo"))
    if logo_path:
        try:
            img = ImageReader(str(logo_path))
            iw, ih = img.getSize()
            scale = min(180.0 / iw, 64.0 / ih)
            c.drawImage(img, margin, y - ih * scale, width=iw * scale, height=ih * scale, mask="auto")
        except Exception:
            logo_path = None
    if not logo_path:
        c.setFillColor(navy)
        c.setFont(font_bold, 20)
        c.drawString(margin, y - 24, cfg.get("company_short", "AIVONTRAA"))
        c.setFont(font_reg, 8)
        c.drawString(margin, y - 36, "AUTOMATION PVT LTD")

    c.setFillColor(navy)
    c.setFont(font_bold, 28)
    c.drawRightString(w - margin, y - 28, "INVOICE")

    y -= 74
    c.setStrokeColor(navy)
    c.setLineWidth(1.6)
    c.line(margin, y, w - margin, y)

    # Bill To & Invoice Meta
    y -= 22
    left_y = y
    c.setFillColor(navy)
    c.setFont(font_bold, 12)
    c.drawString(margin, left_y, "Bill To")
    left_y -= 15

    cust = inv.get("customer") or {}
    c.setFillColor(ink)
    c.setFont(font_bold, 10)
    c.drawString(margin, left_y, _safe_text(cust.get("name", ""), unicode_ok))
    left_y -= 13
    c.setFont(font_reg, 9.5)
    for line in [cust.get("phone"), cust.get("email")]:
        if line:
            c.drawString(margin, left_y, _safe_text(line, unicode_ok))
            left_y -= 12
    for addr_line in str(cust.get("address") or "").splitlines():
        if addr_line.strip():
            c.drawString(margin, left_y, _safe_text(addr_line.strip()[:80], unicode_ok))
            left_y -= 12
    if cust.get("gstin"):
        c.drawString(margin, left_y, f"GSTIN: {cust['gstin']}")
        left_y -= 12
    if cust.get("state"):
        c.drawString(margin, left_y, f"{cust['state']} {cust.get('state_code', '')}".strip())
        left_y -= 12

    right_x = w - 210
    right_y = y
    meta_rows = [
        ("Invoice No:", inv.get("number", "")),
        ("Invoice Date:", inv.get("invoice_date", "")),
    ]
    if inv.get("due_date"):
        meta_rows.append(("Due Date:", inv["due_date"]))
    if inv.get("gst_enabled") and cfg.get("gstin"):
        meta_rows.append(("Company GSTIN:", cfg["gstin"]))
    for label, val in meta_rows:
        c.setFillColor(navy)
        c.setFont(font_bold, 10)
        c.drawString(right_x, right_y, label)
        c.setFillColor(ink)
        c.setFont(font_reg, 10)
        c.drawString(right_x + 82, right_y, _safe_text(val, unicode_ok))
        right_y -= 16

    y = min(left_y, right_y) - 14

    # Table Pill Header
    pill_h = 26
    c.setFillColor(navy)
    c.roundRect(margin, y - pill_h, w - 2 * margin, pill_h, 13, fill=1, stroke=0)
    c.setFillColor(colors.white)
    c.setFont(font_bold, 9.5)
    col_desc = margin + 12
    col_qty = w - margin - 215
    col_unit = w - margin - 115
    col_amt = w - margin - 12
    c.drawString(col_desc, y - 17, "Item / Description")
    c.drawRightString(col_qty, y - 17, "Qty")
    c.drawRightString(col_unit, y - 17, "Unit Price")
    c.drawRightString(col_amt, y - 17, "Amount")
    y -= pill_h + 6

    cur = inv.get("currency", "INR")
    for item in inv.get("items", []):
        c.setFillColor(ink)
        c.setFont(font_bold, 9.5)
        c.drawString(col_desc, y - 12, _safe_text(item.get("description", "")[:65], unicode_ok))
        c.setFont(font_reg, 9.5)
        qty_str = f"{float(item.get('quantity', 0)):g}"
        c.drawRightString(col_qty, y - 12, qty_str)
        c.drawRightString(col_unit, y - 12, _safe_text(format_currency(item.get("unit_price", 0), cur), unicode_ok))
        c.drawRightString(col_amt, y - 12, _safe_text(format_currency(item.get("taxable", 0), cur), unicode_ok))
        row_h = 22
        sub_y = y - 24
        if item.get("hsn_sac"):
            c.setFillColor(muted)
            c.setFont(font_reg, 8)
            c.drawString(col_desc, sub_y, f"HSN/SAC: {item['hsn_sac']}")
            sub_y -= 10
            row_h += 10
        if item.get("discount"):
            c.setFillColor(muted)
            c.setFont(font_reg, 8)
            c.drawString(col_desc, sub_y, f"Discount: {item.get('discount_percent', 0)}%")
            row_h += 10
        c.setStrokeColor(line_gray)
        c.setLineWidth(0.7)
        c.line(margin, y - row_h, w - margin, y - row_h)
        y -= row_h + 2

    # Totals block
    y -= 16
    tot_x = w - margin - 235
    c.setStrokeColor(navy)
    c.setLineWidth(1.5)
    c.line(tot_x, y, w - margin, y)
    y -= 16

    def draw_total_row(label, amount_val):
        nonlocal y
        c.setFillColor(ink)
        c.setFont(font_reg, 9.5)
        c.drawString(tot_x + 8, y, label)
        c.drawRightString(w - margin - 8, y, _safe_text(amount_val, unicode_ok))
        y -= 16

    draw_total_row("Subtotal", format_currency(inv.get("subtotal", 0), cur))
    if inv.get("discount_total"):
        draw_total_row("Discount", "- " + format_currency(inv.get("discount_total", 0), cur))
    draw_total_row("Taxable value", format_currency(inv.get("taxable_total", 0), cur))
    if inv.get("gst_enabled"):
        rate = float(inv.get("gst_rate", 0))
        if inv.get("tax_mode") == "intra":
            draw_total_row(f"CGST ({rate / 2:g}%)", format_currency(inv.get("cgst", 0), cur))
            draw_total_row(f"SGST ({rate / 2:g}%)", format_currency(inv.get("sgst", 0), cur))
        else:
            draw_total_row(f"IGST ({rate:g}%)", format_currency(inv.get("igst", 0), cur))

    y -= 6
    c.setFillColor(navy)
    c.roundRect(tot_x, y - 22, 235, 30, 15, fill=1, stroke=0)
    c.setFillColor(colors.white)
    c.setFont(font_bold, 11)
    c.drawString(tot_x + 14, y - 11, "Total Amount")
    c.drawRightString(w - margin - 14, y - 11, _safe_text(format_currency(inv.get("grand_total", 0), cur), unicode_ok))
    y -= 44

    # Terms & Payment Information
    mid_x = w / 2 + 8
    ty = y
    c.setFillColor(navy)
    c.setFont(font_bold, 11)
    c.drawString(margin, ty, "Terms & Conditions")
    c.drawString(mid_x, ty, "Payment Information")
    c.setStrokeColor(navy)
    c.setLineWidth(0.8)
    c.line(margin, ty - 4, mid_x - 16, ty - 4)
    c.line(mid_x, ty - 4, w - margin, ty - 4)

    ty -= 18
    c.setFillColor(ink)
    c.setFont(font_reg, 8.5)
    for term in (cfg.get("terms") or [])[:8]:
        c.drawString(margin + 6, ty, _safe_text(f"• {term[:62]}", unicode_ok))
        ty -= 12
    if inv.get("notes"):
        c.drawString(margin, ty - 4, _safe_text(f"Note: {inv['notes'][:60]}", unicode_ok))

    py = y - 18
    qr_path = _resolve_upload(uploads_dir, cfg.get("qr_image"))
    if qr_path:
        try:
            qimg = ImageReader(str(qr_path))
            c.drawImage(qimg, w - margin - 76, py - 68, width=76, height=76, mask="auto")
        except Exception:
            pass
    for label, val in [
        ("Account Holder:", cfg.get("account_holder")),
        ("Account No:", cfg.get("account_number")),
        ("IFSC:", cfg.get("ifsc")),
        ("UPI ID:", cfg.get("upi_id")),
        ("Pay by:", inv.get("due_date")),
    ]:
        if val:
            c.setFillColor(navy)
            c.setFont(font_bold, 8.5)
            c.drawString(mid_x, py, label)
            c.setFillColor(ink)
            c.setFont(font_reg, 8.5)
            c.drawString(mid_x + 70, py, _safe_text(str(val)[:32], unicode_ok))
            py -= 13

    # Footer & wave
    fy = 66
    c.setStrokeColor(navy)
    c.setLineWidth(1.5)
    c.line(margin, fy, w - margin, fy)
    c.setFillColor(navy)
    c.setFont(font_bold, 9.5)
    c.drawString(margin, fy - 14, _safe_text(cfg.get("company_name", ""), unicode_ok))
    c.setFillColor(ink)
    c.setFont(font_reg, 8)
    c.drawString(margin, fy - 25, _safe_text(cfg.get("address", ""), unicode_ok))
    contact = " · ".join(x for x in [cfg.get("phone"), cfg.get("email"), cfg.get("website")] if x)
    c.drawString(margin, fy - 36, _safe_text(contact, unicode_ok))

    sig_path = _resolve_upload(uploads_dir, cfg.get("signature"))
    if sig_path:
        try:
            simg = ImageReader(str(sig_path))
            sw, sh = simg.getSize()
            sc = min(90.0 / sw, 32.0 / sh)
            c.drawImage(simg, w - margin - 95, fy - 32, width=sw * sc, height=sh * sc, mask="auto")
        except Exception:
            pass
    c.setFillColor(ink)
    c.setFont(font_bold, 8.5)
    c.drawRightString(w - margin, fy - 42, "Authorised Signatory")

    c.setFillColor(navy)
    c.rect(0, 0, w, 18, fill=1, stroke=0)

    c.showPage()
    c.save()
    return buf.getvalue()


def _generate_png_pillow(inv: dict, cfg: dict, uploads_dir: Path) -> bytes:
    from PIL import Image, ImageDraw, ImageFont

    W, H = 1240, 1754
    navy = "#1b2d91"
    ink = "#171717"
    muted = "#666666"
    line_gray = "#e5e7eb"

    img = Image.new("RGB", (W, H), "white")
    draw = ImageDraw.Draw(img)

    reg_path, bold_path = _find_font_pair()
    unicode_ok = bool(reg_path)

    def font(size, bold=False):
        path = bold_path if bold else reg_path
        if path:
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                pass
        return ImageFont.load_default()

    f_title = font(56, True)
    f_h2 = font(24, True)
    f_body = font(20, False)
    f_bold = font(20, True)
    f_small = font(16, False)
    f_small_b = font(16, True)

    margin = 68
    y = 60

    # Header
    logo_path = _resolve_upload(uploads_dir, cfg.get("logo"))
    if logo_path:
        try:
            limg = Image.open(logo_path).convert("RGBA")
            limg.thumbnail((360, 120))
            img.paste(limg, (margin, y), limg)
        except Exception:
            logo_path = None
    if not logo_path:
        draw.text((margin, y + 10), cfg.get("company_short", "AIVONTRAA"), fill=navy, font=font(40, True))
        draw.text((margin, y + 58), "AUTOMATION PVT LTD", fill=navy, font=f_small)

    draw.text((W - margin, y + 20), "INVOICE", fill=navy, font=f_title, anchor="ra")
    y += 145
    draw.line([(margin, y), (W - margin, y)], fill=navy, width=4)

    # Bill To & Meta
    y += 38
    ly = y
    draw.text((margin, ly), "Bill To", fill=navy, font=f_h2)
    ly += 34
    cust = inv.get("customer") or {}
    draw.text((margin, ly), _safe_text(cust.get("name", ""), unicode_ok), fill=ink, font=f_bold)
    ly += 28
    for line in [cust.get("phone"), cust.get("email")]:
        if line:
            draw.text((margin, ly), _safe_text(line, unicode_ok), fill=ink, font=f_body)
            ly += 26
    for addr_line in str(cust.get("address") or "").splitlines():
        if addr_line.strip():
            draw.text((margin, ly), _safe_text(addr_line.strip()[:60], unicode_ok), fill=ink, font=f_body)
            ly += 26
    if cust.get("gstin"):
        draw.text((margin, ly), f"GSTIN: {cust['gstin']}", fill=ink, font=f_body)
        ly += 26
    if cust.get("state"):
        draw.text((margin, ly), f"{cust['state']} {cust.get('state_code', '')}".strip(), fill=ink, font=f_body)
        ly += 26

    rx = W - 440
    ry = y
    meta_rows = [("Invoice No:", inv.get("number", "")), ("Invoice Date:", inv.get("invoice_date", ""))]
    if inv.get("due_date"):
        meta_rows.append(("Due Date:", inv["due_date"]))
    if inv.get("gst_enabled") and cfg.get("gstin"):
        meta_rows.append(("Company GSTIN:", cfg["gstin"]))
    for label, val in meta_rows:
        draw.text((rx, ry), label, fill=navy, font=f_bold)
        draw.text((rx + 170, ry), _safe_text(val, unicode_ok), fill=ink, font=f_body)
        ry += 32

    y = max(ly, ry) + 32

    # Pill header
    draw.rounded_rectangle([(margin, y), (W - margin, y + 56)], radius=28, fill=navy)
    col_desc = margin + 24
    col_qty = W - margin - 430
    col_unit = W - margin - 230
    col_amt = W - margin - 24
    draw.text((col_desc, y + 16), "Item / Description", fill="white", font=f_bold)
    draw.text((col_qty, y + 16), "Qty", fill="white", font=f_bold, anchor="ra")
    draw.text((col_unit, y + 16), "Unit Price", fill="white", font=f_bold, anchor="ra")
    draw.text((col_amt, y + 16), "Amount", fill="white", font=f_bold, anchor="ra")
    y += 72

    cur = inv.get("currency", "INR")
    for item in inv.get("items", []):
        draw.text((col_desc, y), _safe_text(item.get("description", "")[:55], unicode_ok), fill=ink, font=f_bold)
        draw.text((col_qty, y), f"{float(item.get('quantity', 0)):g}", fill=ink, font=f_body, anchor="ra")
        draw.text((col_unit, y), _safe_text(format_currency(item.get("unit_price", 0), cur), unicode_ok), fill=ink, font=f_body, anchor="ra")
        draw.text((col_amt, y), _safe_text(format_currency(item.get("taxable", 0), cur), unicode_ok), fill=ink, font=f_body, anchor="ra")
        y += 38
        if item.get("hsn_sac"):
            draw.text((col_desc, y - 8), f"HSN/SAC: {item['hsn_sac']}", fill=muted, font=f_small)
            y += 22
        if item.get("discount"):
            draw.text((col_desc, y - 8), f"Discount: {item.get('discount_percent', 0)}%", fill=muted, font=f_small)
            y += 22
        draw.line([(margin, y), (W - margin, y)], fill=line_gray, width=2)
        y += 16

    # Totals
    y += 24
    tx = W - margin - 470
    draw.line([(tx, y), (W - margin, y)], fill=navy, width=3)
    y += 18

    def draw_tot(label, val_str):
        nonlocal y
        draw.text((tx + 14, y), label, fill=ink, font=f_body)
        draw.text((W - margin - 14, y), _safe_text(val_str, unicode_ok), fill=ink, font=f_body, anchor="ra")
        y += 34

    draw_tot("Subtotal", format_currency(inv.get("subtotal", 0), cur))
    if inv.get("discount_total"):
        draw_tot("Discount", "- " + format_currency(inv.get("discount_total", 0), cur))
    draw_tot("Taxable value", format_currency(inv.get("taxable_total", 0), cur))
    if inv.get("gst_enabled"):
        rate = float(inv.get("gst_rate", 0))
        if inv.get("tax_mode") == "intra":
            draw_tot(f"CGST ({rate / 2:g}%)", format_currency(inv.get("cgst", 0), cur))
            draw_tot(f"SGST ({rate / 2:g}%)", format_currency(inv.get("sgst", 0), cur))
        else:
            draw_tot(f"IGST ({rate:g}%)", format_currency(inv.get("igst", 0), cur))

    y += 10
    draw.rounded_rectangle([(tx, y), (W - margin, y + 60)], radius=30, fill=navy)
    draw.text((tx + 24, y + 17), "Total Amount", fill="white", font=f_h2)
    draw.text((W - margin - 24, y + 17), _safe_text(format_currency(inv.get("grand_total", 0), cur), unicode_ok), fill="white", font=f_h2, anchor="ra")
    y += 96

    # Terms & Payment
    mid_x = W // 2 + 16
    draw.text((margin, y), "Terms & Conditions", fill=navy, font=f_h2)
    draw.text((mid_x, y), "Payment Information", fill=navy, font=f_h2)
    draw.line([(margin, y + 32), (mid_x - 32, y + 32)], fill=navy, width=2)
    draw.line([(mid_x, y + 32), (W - margin, y + 32)], fill=navy, width=2)

    ty = y + 48
    for term in (cfg.get("terms") or [])[:8]:
        draw.text((margin + 10, ty), _safe_text(f"• {term[:55]}", unicode_ok), fill=ink, font=f_small)
        ty += 26
    if inv.get("notes"):
        draw.text((margin, ty + 8), _safe_text(f"Note: {inv['notes'][:55]}", unicode_ok), fill=ink, font=f_small)

    py = y + 48
    qr_path = _resolve_upload(uploads_dir, cfg.get("qr_image"))
    if qr_path:
        try:
            qimg = Image.open(qr_path).convert("RGBA")
            qimg.thumbnail((150, 150))
            img.paste(qimg, (W - margin - 155, py), qimg)
        except Exception:
            pass
    for label, val in [
        ("Account Holder:", cfg.get("account_holder")),
        ("Account No:", cfg.get("account_number")),
        ("IFSC:", cfg.get("ifsc")),
        ("UPI ID:", cfg.get("upi_id")),
        ("Pay by:", inv.get("due_date")),
    ]:
        if val:
            draw.text((mid_x, py), label, fill=navy, font=f_small_b)
            draw.text((mid_x + 145, py), _safe_text(str(val)[:30], unicode_ok), fill=ink, font=f_small)
            py += 26

    # Footer & wave
    fy = H - 155
    draw.line([(margin, fy), (W - margin, fy)], fill=navy, width=3)
    draw.text((margin, fy + 16), _safe_text(cfg.get("company_name", ""), unicode_ok), fill=navy, font=f_bold)
    draw.text((margin, fy + 44), _safe_text(cfg.get("address", ""), unicode_ok), fill=ink, font=f_small)
    contact = " · ".join(x for x in [cfg.get("phone"), cfg.get("email"), cfg.get("website")] if x)
    draw.text((margin, fy + 68), _safe_text(contact, unicode_ok), fill=ink, font=f_small)

    sig_path = _resolve_upload(uploads_dir, cfg.get("signature"))
    if sig_path:
        try:
            simg = Image.open(sig_path).convert("RGBA")
            simg.thumbnail((180, 65))
            img.paste(simg, (W - margin - 190, fy + 12), simg)
        except Exception:
            pass
    draw.text((W - margin, fy + 84), "Authorised Signatory", fill=ink, font=f_small_b, anchor="ra")
    draw.rectangle([(0, H - 36), (W, H)], fill=navy)

    out = io.BytesIO()
    img.save(out, format="PNG")
    return out.getvalue()
