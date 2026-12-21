"""On-demand in-memory PDF and PNG invoice generators.

Tries Playwright Chromium first for exact HTML/CSS rendering, and falls back
automatically to pure-Python ReportLab (PDF) and Pillow (PNG) when Chromium is
unavailable (such as on PythonAnywhere).
"""

import io
from pathlib import Path

from currency import format_currency


def _find_font_pair():
    """Locate a Unicode-capable regular/bold TrueType font pair on Windows or Linux."""
    candidates = [
        ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
        ("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf", "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"),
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


def _safe_text(val, font_supports_unicode=True):
    s = str(val or "")
    if font_supports_unicode:
        return s
    return (
        s.replace("₹", "INR ")
        .replace("€", "EUR ")
        .replace("£", "GBP ")
        .replace("¥", "JPY ")
        .replace("₩", "KRW ")
        .replace("•", "-")
    )


def _wrap_pillow(draw, text, font, max_width):
    """Wrap text into lines that fit within max_width pixels."""
    lines = []
    for raw_line in str(text or "").splitlines() or [""]:
        words = raw_line.split()
        if not words:
            continue
        current = words[0]
        for word in words[1:]:
            test = f"{current} {word}"
            if draw.textlength(test, font=font) <= max_width:
                current = test
            else:
                lines.append(current)
                current = word
        # Handle single very long word/URL
        while draw.textlength(current, font=font) > max_width and len(current) > 4:
            cut = max(1, int(len(current) * max_width / max(1, draw.textlength(current, font=font))) - 1)
            lines.append(current[:cut])
            current = current[cut:]
        if current:
            lines.append(current)
    return lines or [""]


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
    from reportlab.lib.utils import ImageReader, simpleSplit
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    w, h = A4  # 595.27 x 841.89 pt
    navy = colors.HexColor("#1b2d91")
    navy_light = colors.HexColor("#6d7ddd")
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
    footer_top_y = 92
    y = h - 34

    def draw_wrapped(text, x, start_y, font_name, font_size, max_w, leading=12, color=ink):
        c.setFillColor(color)
        c.setFont(font_name, font_size)
        curr_y = start_y
        for para in str(text or "").splitlines() or [""]:
            if not para.strip():
                continue
            for line in simpleSplit(_safe_text(para, unicode_ok), font_name, font_size, max_w):
                c.drawString(x, curr_y, line)
                curr_y -= leading
        return curr_y

    # Header: Logo & INVOICE
    logo_path = _resolve_upload(uploads_dir, cfg.get("logo"))
    if logo_path:
        try:
            img = ImageReader(str(logo_path))
            iw, ih = img.getSize()
            scale = min(165.0 / iw, 58.0 / ih)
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

    y -= 68
    c.setStrokeColor(navy)
    c.setLineWidth(1.6)
    c.line(margin, y, w - margin, y)

    # Bill To & Invoice Meta
    y -= 20
    left_y = y
    c.setFillColor(navy)
    c.setFont(font_bold, 11.5)
    c.drawString(margin, left_y, "Bill To")
    left_y -= 15

    cust = inv.get("customer") or {}
    left_max_w = 275
    if cust.get("name"):
        left_y = draw_wrapped(cust["name"], margin, left_y, font_bold, 10, left_max_w, leading=13, color=ink)
    for line in [cust.get("phone"), cust.get("email"), cust.get("address")]:
        if line:
            left_y = draw_wrapped(line, margin, left_y, font_reg, 9.2, left_max_w, leading=12, color=ink)
    if cust.get("gstin"):
        left_y = draw_wrapped(f"GSTIN: {cust['gstin']}", margin, left_y, font_reg, 9.2, left_max_w, leading=12, color=ink)
    if cust.get("state"):
        left_y = draw_wrapped(f"{cust['state']} {cust.get('state_code', '')}".strip(), margin, left_y, font_reg, 9.2, left_max_w, leading=12, color=ink)

    right_x = w - margin - 205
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
        c.setFont(font_bold, 9.5)
        c.drawString(right_x, right_y, label)
        c.setFillColor(ink)
        c.setFont(font_reg, 9.5)
        c.drawString(right_x + 84, right_y, _safe_text(val, unicode_ok))
        right_y -= 15

    y = min(left_y, right_y) - 12

    # Table Pill Header
    pill_h = 25
    c.setFillColor(navy)
    c.roundRect(margin, y - pill_h, w - 2 * margin, pill_h, 12.5, fill=1, stroke=0)
    c.setFillColor(colors.white)
    c.setFont(font_bold, 9.5)
    col_desc = margin + 12
    col_qty = w - margin - 215
    col_unit = w - margin - 115
    col_amt = w - margin - 12
    c.drawString(col_desc, y - 16, "Item / Description")
    c.drawRightString(col_qty, y - 16, "Qty")
    c.drawRightString(col_unit, y - 16, "Unit Price")
    c.drawRightString(col_amt, y - 16, "Amount")
    y -= pill_h + 8

    cur = inv.get("currency", "INR")
    desc_max_w = col_qty - col_desc - 26
    for item in inv.get("items", []):
        desc_lines = simpleSplit(_safe_text(item.get("description", ""), unicode_ok), font_bold, 9.5, desc_max_w) or [""]
        c.setFillColor(ink)
        c.setFont(font_bold, 9.5)
        row_y = y - 11
        for dline in desc_lines:
            c.drawString(col_desc, row_y, dline)
            row_y -= 12

        c.setFont(font_reg, 9.5)
        c.drawRightString(col_qty, y - 11, f"{float(item.get('quantity', 0)):g}")
        c.drawRightString(col_unit, y - 11, _safe_text(format_currency(item.get("unit_price", 0), cur), unicode_ok))
        c.drawRightString(col_amt, y - 11, _safe_text(format_currency(item.get("taxable", 0), cur), unicode_ok))

        if item.get("hsn_sac"):
            c.setFillColor(muted)
            c.setFont(font_reg, 8)
            c.drawString(col_desc, row_y, f"HSN/SAC: {item['hsn_sac']}")
            row_y -= 11
        if item.get("discount"):
            c.setFillColor(muted)
            c.setFont(font_reg, 8)
            c.drawString(col_desc, row_y, f"Discount: {item.get('discount_percent', 0)}%")
            row_y -= 11

        sep_y = min(row_y - 2, y - 22)
        c.setStrokeColor(line_gray)
        c.setLineWidth(0.7)
        c.line(margin, sep_y, w - margin, sep_y)
        y = sep_y - 6

    # Totals block
    y -= 10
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

    y -= 4
    c.setFillColor(navy)
    c.roundRect(tot_x, y - 22, 235, 30, 15, fill=1, stroke=0)
    c.setFillColor(colors.white)
    c.setFont(font_bold, 11)
    c.drawString(tot_x + 14, y - 11, "Total Amount")
    c.drawRightString(w - margin - 14, y - 11, _safe_text(format_currency(inv.get("grand_total", 0), cur), unicode_ok))
    y -= 42

    # Terms & Payment Information (clean two-column layout with full wrapping)
    col_gap = 20
    col_w = (w - 2 * margin - col_gap) / 2
    mid_x = margin + col_w + col_gap

    c.setFillColor(navy)
    c.setFont(font_bold, 10.5)
    c.drawString(margin, y, "Terms & Conditions")
    c.drawString(mid_x, y, "Payment Information")
    c.setStrokeColor(navy)
    c.setLineWidth(0.8)
    c.line(margin, y - 4, margin + col_w, y - 4)
    c.line(mid_x, y - 4, w - margin, y - 4)

    ty = y - 18
    for term in (cfg.get("terms") or []):
        if ty < footer_top_y + 18:
            break
        wrapped_term = simpleSplit(_safe_text(term, unicode_ok), font_reg, 8.5, col_w - 12)
        for idx, tline in enumerate(wrapped_term):
            if ty < footer_top_y + 10:
                break
            c.setFillColor(ink)
            c.setFont(font_reg, 8.5)
            prefix = "• " if idx == 0 else "  "
            c.drawString(margin + 2, ty, _safe_text(prefix, unicode_ok) + tline)
            ty -= 11.5
        ty -= 2

    if inv.get("notes") and ty > footer_top_y + 16:
        ty -= 2
        ty = draw_wrapped(f"Note: {inv['notes']}", margin, ty, font_reg, 8.5, col_w, leading=11.5, color=ink)

    py = y - 18
    qr_path = _resolve_upload(uploads_dir, cfg.get("qr_image"))
    qr_size = 70
    pay_text_w = col_w - (qr_size + 10 if qr_path else 0)
    if qr_path:
        try:
            qimg = ImageReader(str(qr_path))
            c.drawImage(qimg, w - margin - qr_size, py - qr_size + 8, width=qr_size, height=qr_size, mask="auto")
        except Exception:
            pay_text_w = col_w

    if cfg.get("account_holder") and py >= footer_top_y + 20:
        c.setFillColor(navy)
        c.setFont(font_bold, 8.5)
        c.drawString(mid_x, py, "Account Holder")
        py -= 11.5
        ah_lines = simpleSplit(_safe_text(str(cfg["account_holder"]), unicode_ok), font_reg, 8.5, max(60, pay_text_w))
        c.setFillColor(ink)
        c.setFont(font_reg, 8.5)
        for vline in ah_lines:
            if py < footer_top_y + 10:
                break
            c.drawString(mid_x, py, vline)
            py -= 11.5
        py -= 3

    for label, val in [
        ("Account No:", cfg.get("account_number")),
        ("IFSC:", cfg.get("ifsc")),
        ("UPI ID:", cfg.get("upi_id")),
        ("Pay by:", inv.get("due_date")),
    ]:
        if not val or py < footer_top_y + 10:
            continue
        c.setFillColor(navy)
        c.setFont(font_bold, 8.5)
        c.drawString(mid_x, py, label)
        label_w = 72
        val_lines = simpleSplit(_safe_text(str(val), unicode_ok), font_reg, 8.5, max(50, pay_text_w - label_w))
        c.setFillColor(ink)
        c.setFont(font_reg, 8.5)
        for vline in val_lines:
            c.drawString(mid_x + label_w, py, vline)
            py -= 11.5
        py -= 2

    # Footer & signature (always cleanly separated above bottom wave)
    fy = footer_top_y
    c.setStrokeColor(navy)
    c.setLineWidth(1.5)
    c.line(margin, fy, w - margin, fy)

    footer_left_w = w - 2 * margin - 135
    cy = fy - 14
    cy = draw_wrapped(cfg.get("company_name", ""), margin, cy, font_bold, 9.2, footer_left_w, leading=11, color=navy)
    if cfg.get("address"):
        cy = draw_wrapped(cfg["address"], margin, cy, font_reg, 8, footer_left_w, leading=10.5, color=ink)
    contact = " · ".join(x for x in [cfg.get("phone"), cfg.get("email"), cfg.get("website")] if x)
    if contact:
        cy = draw_wrapped(contact, margin, cy, font_reg, 8, footer_left_w, leading=10.5, color=ink)
    if cfg.get("footer_note"):
        draw_wrapped(cfg["footer_note"], margin, cy, font_reg, 7.8, footer_left_w, leading=10, color=muted)

    sign_label_y = 30
    sig_path = _resolve_upload(uploads_dir, cfg.get("signature"))
    if sig_path:
        try:
            simg = ImageReader(str(sig_path))
            sw, sh = simg.getSize()
            sc = min(96.0 / sw, 36.0 / sh)
            draw_w, draw_h = sw * sc, sh * sc
            sig_x = w - margin - (96.0 + draw_w) / 2
            sig_y = sign_label_y + 12
            c.drawImage(simg, sig_x, sig_y, width=draw_w, height=draw_h, mask="auto")
        except Exception:
            pass
    c.setFillColor(ink)
    c.setFont(font_bold, 8.5)
    c.drawCentredString(w - margin - 48, sign_label_y, "Authorised Signatory")

    # Bottom wave accent
    c.setFillColor(navy_light)
    c.rect(0, 16, w, 3, fill=1, stroke=0)
    c.setFillColor(navy)
    c.rect(0, 0, w, 16, fill=1, stroke=0)

    c.showPage()
    c.save()
    return buf.getvalue()


def _generate_png_pillow(inv: dict, cfg: dict, uploads_dir: Path) -> bytes:
    from PIL import Image, ImageDraw, ImageFont

    W, H = 1240, 1754
    navy = "#1b2d91"
    navy_light = "#6d7ddd"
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
    f_h2 = font(23, True)
    f_body = font(19, False)
    f_bold = font(19, True)
    f_small = font(16, False)
    f_small_b = font(16, True)
    f_tiny = font(15, False)

    margin = 68
    footer_top_y = H - 195
    y = 56

    def draw_wrapped(text, x, start_y, fnt, max_w, leading=24, fill=ink):
        curr_y = start_y
        for line in _wrap_pillow(draw, _safe_text(text, unicode_ok), fnt, max_w):
            draw.text((x, curr_y), line, fill=fill, font=fnt)
            curr_y += leading
        return curr_y

    # Header
    logo_path = _resolve_upload(uploads_dir, cfg.get("logo"))
    if logo_path:
        try:
            limg = Image.open(logo_path).convert("RGBA")
            limg.thumbnail((340, 115))
            img.paste(limg, (margin, y), limg)
        except Exception:
            logo_path = None
    if not logo_path:
        draw.text((margin, y + 10), cfg.get("company_short", "AIVONTRAA"), fill=navy, font=font(40, True))
        draw.text((margin, y + 58), "AUTOMATION PVT LTD", fill=navy, font=f_small)

    draw.text((W - margin, y + 20), "INVOICE", fill=navy, font=f_title, anchor="ra")
    y += 140
    draw.line([(margin, y), (W - margin, y)], fill=navy, width=4)

    # Bill To & Meta
    y += 34
    ly = y
    draw.text((margin, ly), "Bill To", fill=navy, font=f_h2)
    ly += 34
    cust = inv.get("customer") or {}
    bill_max_w = 570
    if cust.get("name"):
        ly = draw_wrapped(cust["name"], margin, ly, f_bold, bill_max_w, leading=26, fill=ink)
    for line in [cust.get("phone"), cust.get("email"), cust.get("address")]:
        if line:
            ly = draw_wrapped(line, margin, ly, f_body, bill_max_w, leading=24, fill=ink)
    if cust.get("gstin"):
        ly = draw_wrapped(f"GSTIN: {cust['gstin']}", margin, ly, f_body, bill_max_w, leading=24, fill=ink)
    if cust.get("state"):
        ly = draw_wrapped(f"{cust['state']} {cust.get('state_code', '')}".strip(), margin, ly, f_body, bill_max_w, leading=24, fill=ink)

    rx = W - margin - 430
    ry = y
    meta_rows = [("Invoice No:", inv.get("number", "")), ("Invoice Date:", inv.get("invoice_date", ""))]
    if inv.get("due_date"):
        meta_rows.append(("Due Date:", inv["due_date"]))
    if inv.get("gst_enabled") and cfg.get("gstin"):
        meta_rows.append(("Company GSTIN:", cfg["gstin"]))
    for label, val in meta_rows:
        draw.text((rx, ry), label, fill=navy, font=f_bold)
        draw.text((rx + 175, ry), _safe_text(val, unicode_ok), fill=ink, font=f_body)
        ry += 32

    y = max(ly, ry) + 28

    # Pill header
    draw.rounded_rectangle([(margin, y), (W - margin, y + 54)], radius=27, fill=navy)
    col_desc = margin + 24
    col_qty = W - margin - 430
    col_unit = W - margin - 230
    col_amt = W - margin - 24
    draw.text((col_desc, y + 15), "Item / Description", fill="white", font=f_bold)
    draw.text((col_qty, y + 15), "Qty", fill="white", font=f_bold, anchor="ra")
    draw.text((col_unit, y + 15), "Unit Price", fill="white", font=f_bold, anchor="ra")
    draw.text((col_amt, y + 15), "Amount", fill="white", font=f_bold, anchor="ra")
    y += 70

    cur = inv.get("currency", "INR")
    desc_max_w = col_qty - col_desc - 50
    for item in inv.get("items", []):
        draw.text((col_qty, y), f"{float(item.get('quantity', 0)):g}", fill=ink, font=f_body, anchor="ra")
        draw.text((col_unit, y), _safe_text(format_currency(item.get("unit_price", 0), cur), unicode_ok), fill=ink, font=f_body, anchor="ra")
        draw.text((col_amt, y), _safe_text(format_currency(item.get("taxable", 0), cur), unicode_ok), fill=ink, font=f_body, anchor="ra")

        row_y = draw_wrapped(item.get("description", ""), col_desc, y, f_bold, desc_max_w, leading=26, fill=ink)
        if item.get("hsn_sac"):
            draw.text((col_desc, row_y), f"HSN/SAC: {item['hsn_sac']}", fill=muted, font=f_small)
            row_y += 22
        if item.get("discount"):
            draw.text((col_desc, row_y), f"Discount: {item.get('discount_percent', 0)}%", fill=muted, font=f_small)
            row_y += 22
        sep_y = max(row_y + 6, y + 40)
        draw.line([(margin, sep_y), (W - margin, sep_y)], fill=line_gray, width=2)
        y = sep_y + 14

    # Totals
    y += 18
    tx = W - margin - 470
    draw.line([(tx, y), (W - margin, y)], fill=navy, width=3)
    y += 18

    def draw_tot(label, val_str):
        nonlocal y
        draw.text((tx + 14, y), label, fill=ink, font=f_body)
        draw.text((W - margin - 14, y), _safe_text(val_str, unicode_ok), fill=ink, font=f_body, anchor="ra")
        y += 32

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
    draw.rounded_rectangle([(tx, y), (W - margin, y + 58)], radius=29, fill=navy)
    draw.text((tx + 24, y + 16), "Total Amount", fill="white", font=f_h2)
    draw.text((W - margin - 24, y + 16), _safe_text(format_currency(inv.get("grand_total", 0), cur), unicode_ok), fill="white", font=f_h2, anchor="ra")
    y += 88

    # Terms & Payment (two clean columns with full wrapping & non-overlapping QR)
    col_gap = 40
    col_w = (W - 2 * margin - col_gap) // 2
    mid_x = margin + col_w + col_gap

    draw.text((margin, y), "Terms & Conditions", fill=navy, font=f_h2)
    draw.text((mid_x, y), "Payment Information", fill=navy, font=f_h2)
    draw.line([(margin, y + 32), (margin + col_w, y + 32)], fill=navy, width=2)
    draw.line([(mid_x, y + 32), (W - margin, y + 32)], fill=navy, width=2)

    ty = y + 46
    for term in (cfg.get("terms") or []):
        if ty > footer_top_y - 30:
            break
        tlines = _wrap_pillow(draw, _safe_text(term, unicode_ok), f_small, col_w - 24)
        for idx, tline in enumerate(tlines):
            if ty > footer_top_y - 20:
                break
            prefix = "• " if idx == 0 else "  "
            draw.text((margin + 4, ty), _safe_text(prefix, unicode_ok) + tline, fill=ink, font=f_small)
            ty += 23
        ty += 4
    if inv.get("notes") and ty < footer_top_y - 30:
        draw_wrapped(f"Note: {inv['notes']}", margin, ty + 4, f_small, col_w, leading=22, fill=ink)

    py = y + 46
    qr_path = _resolve_upload(uploads_dir, cfg.get("qr_image"))
    qr_box = 148
    pay_text_w = col_w - (qr_box + 20 if qr_path else 0)
    if qr_path:
        try:
            qimg = Image.open(qr_path).convert("RGBA")
            qimg.thumbnail((qr_box, qr_box))
            img.paste(qimg, (W - margin - qr_box, py), qimg)
        except Exception:
            pay_text_w = col_w

    if cfg.get("account_holder") and py <= footer_top_y - 36:
        draw.text((mid_x, py), "Account Holder", fill=navy, font=f_small_b)
        py += 21
        ah_lines = _wrap_pillow(draw, _safe_text(str(cfg["account_holder"]), unicode_ok), f_small, max(120, pay_text_w))
        for vline in ah_lines:
            if py > footer_top_y - 20:
                break
            draw.text((mid_x, py), vline, fill=ink, font=f_small)
            py += 22
        py += 6

    for label, val in [
        ("Account No:", cfg.get("account_number")),
        ("IFSC:", cfg.get("ifsc")),
        ("UPI ID:", cfg.get("upi_id")),
        ("Pay by:", inv.get("due_date")),
    ]:
        if not val or py > footer_top_y - 20:
            continue
        draw.text((mid_x, py), label, fill=navy, font=f_small_b)
        label_w = 148
        vlines = _wrap_pillow(draw, _safe_text(str(val), unicode_ok), f_small, max(100, pay_text_w - label_w))
        for vline in vlines:
            draw.text((mid_x + label_w, py), vline, fill=ink, font=f_small)
            py += 23
        py += 4

    # Footer & signature (cleanly separated above bottom bar)
    fy = footer_top_y
    draw.line([(margin, fy), (W - margin, fy)], fill=navy, width=3)
    footer_left_w = W - 2 * margin - 260
    cy = fy + 16
    cy = draw_wrapped(cfg.get("company_name", ""), margin, cy, f_bold, footer_left_w, leading=24, fill=navy)
    if cfg.get("address"):
        cy = draw_wrapped(cfg["address"], margin, cy, f_tiny, footer_left_w, leading=20, fill=ink)
    contact = " · ".join(x for x in [cfg.get("phone"), cfg.get("email"), cfg.get("website")] if x)
    if contact:
        cy = draw_wrapped(contact, margin, cy, f_tiny, footer_left_w, leading=20, fill=ink)
    if cfg.get("footer_note"):
        draw_wrapped(cfg["footer_note"], margin, cy, f_tiny, footer_left_w, leading=20, fill=muted)

    sign_label_y = H - 68
    sig_path = _resolve_upload(uploads_dir, cfg.get("signature"))
    if sig_path:
        try:
            simg = Image.open(sig_path).convert("RGBA")
            simg.thumbnail((190, 72))
            sw, sh = simg.size
            sig_x = W - margin - 95 - sw // 2
            sig_y = sign_label_y - sh - 10
            img.paste(simg, (sig_x, sig_y), simg)
        except Exception:
            pass
    draw.text((W - margin - 95, sign_label_y), "Authorised Signatory", fill=ink, font=f_small_b, anchor="ma")

    draw.rectangle([(0, H - 36), (W, H - 30)], fill=navy_light)
    draw.rectangle([(0, H - 30), (W, H)], fill=navy)

    out = io.BytesIO()
    img.save(out, format="PNG")
    return out.getvalue()
