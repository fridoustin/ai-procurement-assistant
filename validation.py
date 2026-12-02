import re
from datetime import date, timedelta
from typing import Optional

from schemas import QuotationExtraction

TOLERANCE = 1.0  # toleransi pembulatan, dalam satuan mata uang

MONTHS = {
    "januari": 1, "jan": 1, "january": 1,
    "februari": 2, "feb": 2, "february": 2,
    "maret": 3, "mar": 3, "march": 3,
    "april": 4, "apr": 4,
    "mei": 5, "may": 5,
    "juni": 6, "jun": 6, "june": 6,
    "juli": 7, "jul": 7, "july": 7,
    "agustus": 8, "agu": 8, "agt": 8, "aug": 8, "august": 8,
    "september": 9, "sep": 9, "sept": 9,
    "oktober": 10, "okt": 10, "oct": 10, "october": 10,
    "november": 11, "nov": 11,
    "desember": 12, "des": 12, "dec": 12, "december": 12,
}

CURRENCY_ALIASES = {
    "rp": "IDR", "rp.": "IDR", "idr": "IDR", "rupiah": "IDR",
    "usd": "USD", "us$": "USD", "$": "USD",
}

HTML_TAG = re.compile(r"<[^>]+>")
NUMBER_LIKE = re.compile(r"^[0-9OoIl.,/\-]+$")          # token angka, mungkin ada huruf O/I/l
CODE_WITH_O = re.compile(r"\d[Oo]\d|[/.\-][Oo]\d|\d[Oo][/.\-]")  # kode seperti MB/O78/2O26
ZERO_IN_WORD = re.compile(r"[A-Za-z]0[A-Za-z]")         # kata seperti Quotati0n


def find_ocr_noise(text: Optional[str], limit: int = 6) -> list[str]:
    """Cari token yang kemungkinan salah baca OCR (huruf O/I/l menggantikan angka, atau sebaliknya)."""
    if not text:
        return []
    found: list[str] = []
    for raw in HTML_TAG.sub(" ", text).split():
        token = raw.strip("():;")
        has_digit = any(ch.isdigit() for ch in token)
        suspicious = (
            (NUMBER_LIKE.match(token) and has_digit and any(ch in "OoIl" for ch in token))
            or CODE_WITH_O.search(token)
            or ZERO_IN_WORD.search(token)
        )
        if suspicious and token not in found:
            found.append(token)
    return found[:limit]


def fmt(value: float) -> str:
    """Format angka ala Indonesia: 1234567 -> 1.234.567"""
    return f"{value:,.0f}".replace(",", ".")


def normalize_currency(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    key = value.strip().lower()
    return CURRENCY_ALIASES.get(key, value.strip().upper())


def parse_date(text: Optional[str]) -> Optional[str]:
    """Ubah tanggal bebas (Indonesia/Inggris) menjadi ISO. None jika gagal."""
    if not text:
        return None
    t = text.strip().lower()

    candidates = []
    m = re.search(r"(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{4})", t)  # dd/mm/yyyy
    if m:
        candidates.append((int(m[3]), int(m[2]), int(m[1])))
    m = re.search(r"(\d{1,2})\s+([a-z]+)\.?\s+(\d{4})", t)  # 20 nov 2026
    if m and m[2] in MONTHS:
        candidates.append((int(m[3]), MONTHS[m[2]], int(m[1])))
    m = re.search(r"([a-z]+)\s+(\d{1,2}),?\s+(\d{4})", t)  # november 16, 2026
    if m and m[1] in MONTHS:
        candidates.append((int(m[3]), MONTHS[m[1]], int(m[2])))

    for year, month, day in candidates:
        try:
            return date(year, month, day).isoformat()
        except ValueError:
            continue
    return None


def resolve_valid_until(valid_until: Optional[str], base_iso: Optional[str]) -> Optional[str]:
    """Tanggal absolut, atau relatif seperti 'valid for 30 days'."""
    iso = parse_date(valid_until)
    if iso:
        return iso
    if valid_until and base_iso:
        m = re.search(r"(\d+)\s*(?:days?|hari)", valid_until.lower())
        if m:
            return (date.fromisoformat(base_iso) + timedelta(days=int(m[1]))).isoformat()
    return None


def parse_discount_percent(text: Optional[str]) -> Optional[float]:
    if not text:
        return None
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*%", text)
    return float(m[1].replace(",", ".")) if m else None


def validate(doc: QuotationExtraction, ocr_text: Optional[str] = None) -> dict:
    issues: list[dict] = []

    def add(level: str, code: str, message: str) -> None:
        issues.append({"level": level, "code": code, "message": message})

    if doc.document_type != "quotation":
        add("error", "NOT_A_QUOTATION",
            f"Dokumen terdeteksi sebagai '{doc.document_type}', bukan quotation.")
        return _result(issues, {})

    # Field penting
    if not doc.vendor_name:
        add("warning", "MISSING_VENDOR", "Nama vendor tidak ditemukan.")
    if not doc.quotation_number:
        add("warning", "MISSING_NUMBER", "Nomor quotation tidak ditemukan.")
    if doc.grand_total is None:
        add("warning", "MISSING_TOTAL", "Total akhir tidak ditemukan.")

    # Mata uang
    line_currencies = {normalize_currency(i.currency) for i in doc.line_items if i.currency}
    all_currencies = {c for c in line_currencies if c}
    doc_currency = normalize_currency(doc.currency)
    if doc_currency:
        all_currencies.add(doc_currency)
    if len(all_currencies) > 1:
        add("error", "MIXED_CURRENCY",
            f"Mata uang campuran ({', '.join(sorted(all_currencies))}). Perlu review manual.")
    elif not all_currencies:
        add("warning", "CURRENCY_MISSING", "Mata uang tidak tertulis di dokumen.")

    # Salah baca OCR: dicek pada teks OCR asli, bukan pada hasil model,
    # karena model bisa memperbaiki teks secara diam-diam
    noise = find_ocr_noise(ocr_text)
    if noise:
        add("warning", "OCR_SUSPECT",
            f"Teks OCR mengandung token yang mungkin salah baca: {', '.join(noise)}. Cek manual.")

    quotation_iso = parse_date(doc.quotation_date)
    if doc.quotation_date and not quotation_iso:
        add("warning", "DATE_UNPARSEABLE", f"Tanggal '{doc.quotation_date}' tidak bisa dibaca.")
    valid_until_iso = resolve_valid_until(doc.valid_until, quotation_iso)
    if doc.valid_until and not valid_until_iso:
        add("warning", "VALID_UNTIL_UNPARSEABLE", f"Masa berlaku '{doc.valid_until}' tidak bisa dihitung.")
    if quotation_iso and valid_until_iso and valid_until_iso < quotation_iso:
        add("error", "VALID_UNTIL_BEFORE_DATE", "Masa berlaku lebih awal dari tanggal quotation.")

    # Baris item
    sum_lines = 0.0
    lines_complete = bool(doc.line_items)
    for n, item in enumerate(doc.line_items, start=1):
        if item.line_total is None:
            lines_complete = False
        else:
            sum_lines += item.line_total

        if None in (item.quantity, item.unit_price, item.line_total):
            continue
        gross = item.quantity * item.unit_price
        percent = parse_discount_percent(item.discount)
        expected = gross * (1 - percent / 100) if percent is not None else gross
        if abs(expected - item.line_total) > TOLERANCE:
            if item.discount and percent is None:
                add("warning", "LINE_DISCOUNT_UNVERIFIED",
                    f"Baris {n} ({item.description}): diskon '{item.discount}' tidak bisa diverifikasi.")
            else:
                add("error", "LINE_TOTAL_MISMATCH",
                    f"Baris {n} ({item.description}): seharusnya {fmt(expected)}, tertulis {fmt(item.line_total)}.")

    # Total
    if lines_complete:
        if doc.subtotal is not None and abs(sum_lines - doc.subtotal) > TOLERANCE:
            add("error", "SUBTOTAL_MISMATCH",
                f"Jumlah baris {fmt(sum_lines)} tidak sama dengan subtotal tertulis {fmt(doc.subtotal)}.")

        base = doc.subtotal if doc.subtotal is not None else sum_lines
        if doc.subtotal is not None and doc.tax_rate is not None and doc.tax_amount is not None:
            expected_tax = doc.subtotal * doc.tax_rate / 100
            if abs(expected_tax - doc.tax_amount) > TOLERANCE:
                add("error", "TAX_MISMATCH",
                    f"Pajak {doc.tax_rate:g}% dari {fmt(doc.subtotal)} seharusnya {fmt(expected_tax)}, tertulis {fmt(doc.tax_amount)}.")

        if doc.grand_total is not None:
            candidates = {"jumlah baris": base}
            if doc.tax_amount is not None:
                candidates["jumlah baris + pajak tertulis"] = base + doc.tax_amount
            elif doc.tax_rate is not None and doc.tax_included is not True:
                candidates["jumlah baris + pajak"] = base * (1 + doc.tax_rate / 100)
            if not any(abs(v - doc.grand_total) <= TOLERANCE for v in candidates.values()):
                options = "; ".join(f"{k}: {fmt(v)}" for k, v in candidates.items())
                add("error", "TOTAL_MISMATCH",
                    f"Total tertulis {fmt(doc.grand_total)} tidak cocok dengan hitungan ({options}).")

    normalized = {
        "currency": next(iter(all_currencies)) if len(all_currencies) == 1 else None,
        "quotation_date_iso": quotation_iso,
        "valid_until_iso": valid_until_iso,
        "sum_of_lines": sum_lines if lines_complete else None,
    }
    return _result(issues, normalized)


def _result(issues: list[dict], normalized: dict) -> dict:
    if any(i["level"] == "error" for i in issues):
        status = "failed_validation"
    elif issues:
        status = "review_suggested"
    else:
        status = "passed"
    return {"status": status, "issues": issues, "normalized": normalized}