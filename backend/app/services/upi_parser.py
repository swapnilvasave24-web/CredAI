"""
Reusable Google Pay (GPay) PDF Statement Parser & Analytics Service.

- Supports Google Pay transaction statement PDFs only.
- Uses PyMuPDF (fitz) for multi-page text extraction with optional OCR fallback.
- Extracts Transaction ID, Date & Time, Counterparty/Description, Amount (INR),
  Transaction Type ("Paid to" -> DEBIT, "Received from" -> CREDIT), and Payment Mode.
- Masks sensitive account numbers and UPI handles.
- Deduplicates by Transaction ID, validates against statement summary totals,
  reports unrecognized records, and computes parsing confidence & warnings.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import re
from collections import defaultdict
from typing import Any, Dict, List, Optional, Tuple

import fitz  # PyMuPDF

MAX_PDF_BYTES = 10 * 1024 * 1024  # 10 MB

CATEGORY_KEYWORDS: List[Tuple[str, List[str]]] = [
    ("Loan Repayments", ["emi", "loan", "repayment", "bajaj", "hdfc loan", "credit card bill", "instalment"]),
    ("Utilities", ["electricity", "water", "gas", "broadband", "jio", "airtel", "vi ", "recharge", "bill", "dth", "utility", "bescom", "mahadiscom"]),
    ("Food", ["swiggy", "zomato", "restaurant", "cafe", "coffee", "blinkit", "zepto", "bigbasket", "grocer", "food", "bakery", "domino", "pizza", "mcdonald"]),
    ("Shopping", ["amazon", "flipkart", "myntra", "ajio", "nykaa", "meesho", "store", "mart", "mall", "retail", "shopping"]),
    ("Income", ["salary", "payroll", "refund", "cashback", "interest", "dividend", "freelance", "stipend", "bonus"]),
    ("Transfers", ["transfer", "sent to", "paid to", "received from", "upi/", "neft", "imps", "p2p"]),
]

DATE_PATTERNS = [
    (r"\b(\d{1,2}\s+[A-Za-z]{3,9},?\s+\d{4})\b", ["%d %b, %Y", "%d %B, %Y", "%d %b %Y", "%d %B %Y"]),
    (r"\b([A-Za-z]{3,9}\s+\d{1,2},?\s+\d{4})\b", ["%b %d, %Y", "%b %d %Y", "%B %d, %Y"]),
    (r"\b(\d{4}-\d{2}-\d{2})\b", ["%Y-%m-%d"]),
    (r"\b(\d{1,2}[/-]\d{1,2}[/-]\d{2,4})\b", ["%d/%m/%Y", "%d-%m-%Y", "%d/%m/%y", "%d-%m-%y"]),
]

TIME_PATTERN = re.compile(r"\b(\d{1,2}:\d{2}(?::\d{2})?\s*(?:AM|PM|am|pm)?)\b")
TXN_ID_PATTERN = re.compile(
    r"(?:UPI\s*Transaction\s*ID|Transaction\s*ID|Txn\s*ID|Ref\s*No\.?)\s*[:#-]?\s*([A-Za-z0-9]{8,36})",
    re.IGNORECASE,
)
AMOUNT_PATTERN = re.compile(
    r"(?P<sign>[+-])?\s*(?:₹|INR|Rs\.?)\s*(?P<amt1>\d[\d,]*(?:\.\d{1,2})?)|"
    r"(?P<amt2>\d[\d,]*(?:\.\d{1,2})?)\s*(?P<crdr>CR|DR|Cr|Dr)\b"
)
HEADER_FOOTER_RE = re.compile(
    r"^(?:page\s+\d+\s+of\s+\d+|date\s*&\s*time|transaction\s+details|amount|google\s+pay\s+transaction\s+statement)$",
    re.IGNORECASE,
)


def _mask_sensitive(text: str) -> str:
    # Mask long account/card numbers (keep last 4 digits)
    text = re.sub(r"\b\d{6,}(\d{4})\b", r"****\1", text)
    # Mask UPI handles like username@okicici -> u***@okicici
    text = re.sub(r"\b([A-Za-z0-9])[A-Za-z0-9._-]{1,}@([A-Za-z0-9]+)\b", r"\1***@\2", text)
    return text


def _parse_date(line: str) -> Optional[dt.date]:
    for pat, fmts in DATE_PATTERNS:
        m = re.search(pat, line)
        if m:
            raw = m.group(1).strip()
            for fmt in fmts:
                try:
                    return dt.datetime.strptime(raw, fmt).date()
                except ValueError:
                    continue
    return None


def _categorize(description: str, tx_type: str) -> str:
    low = description.lower()
    for cat, kws in CATEGORY_KEYWORDS:
        if any(kw in low for kw in kws):
            if cat == "Income" and tx_type == "DEBIT":
                continue
            return cat
    return "Income" if tx_type == "CREDIT" else "Other"


def _classify_gpay_type(text: str, sign: Optional[str], crdr: Optional[str]) -> str:
    low = text.lower()
    # In Google Pay PDFs, a CREDIT row has "Received from <Name>" AND "Paid to <Your Bank>",
    # so "received from" must be checked before "paid to".
    if any(k in low for k in ["received from", "money received", "credit", "credited", "refund", "cashback", "salary", "deposit"]):
        return "CREDIT"
    if "paid to" in low or "sent to" in low or "money sent" in low:
        return "DEBIT"
    if crdr:
        return "CREDIT" if crdr.upper() == "CR" else "DEBIT"
    if sign == "+":
        return "CREDIT"
    if sign == "-":
        return "DEBIT"
    return "DEBIT"


def _extract_summary_totals(full_text: str) -> Tuple[Optional[float], Optional[float]]:
    rec_m = re.search(r"(?:total\s+(?:money\s+)?received|Received)\s*[:\-\n]?\s*(?:₹|INR|Rs\.?)\s*(\d[\d,]*(?:\.\d{1,2})?)", full_text, re.IGNORECASE)
    spent_m = re.search(r"(?:total\s+(?:money\s+)?(?:spent|sent)|Sent)\s*[:\-\n]?\s*(?:₹|INR|Rs\.?)\s*(\d[\d,]*(?:\.\d{1,2})?)", full_text, re.IGNORECASE)
    rec = float(rec_m.group(1).replace(",", "")) if rec_m else None
    spent = float(spent_m.group(1).replace(",", "")) if spent_m else None
    return rec, spent


def _ocr_fallback(doc: fitz.Document) -> str:
    try:
        import pytesseract
        from PIL import Image
        import io
    except ImportError:
        return ""
    texts: List[str] = []
    for page in doc:
        pix = page.get_pixmap(dpi=200)
        img = Image.open(io.BytesIO(pix.tobytes("png")))
        texts.append(pytesseract.image_to_string(img) or "")
    return "\n".join(texts).strip()


def parse_upi_pdf(pdf_bytes: bytes, filename: str = "statement.pdf") -> Dict[str, Any]:
    if not pdf_bytes or len(pdf_bytes) < 100:
        raise ValueError("Uploaded file is empty or too small to be a valid PDF.")
    if len(pdf_bytes) > MAX_PDF_BYTES:
        raise ValueError("PDF exceeds the 10 MB size limit.")
    if not pdf_bytes.lstrip().startswith(b"%PDF-"):
        raise ValueError("Invalid file format. Please upload a valid Google Pay PDF statement.")

    try:
        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    except Exception as exc:
        raise ValueError(f"Could not read PDF file: {exc}") from exc

    if doc.page_count == 0:
        raise ValueError("PDF contains no pages.")

    pages_text = [page.get_text("text") or "" for page in doc]
    full_text = "\n".join(pages_text).strip()
    used_ocr = False

    if len(full_text) < 40:
        ocr_text = _ocr_fallback(doc)
        if len(ocr_text) >= 40:
            full_text = ocr_text
            used_ocr = True
        else:
            raise ValueError(
                "This PDF appears to be a scanned image with no selectable text, and OCR is unavailable. "
                "Please upload a digital Google Pay PDF statement."
            )

    low_full = full_text.lower()
    is_gpay = any(k in low_full for k in ["google pay", "gpay", "paid to", "received from", "upi transaction id"])
    if not is_gpay:
        raise ValueError(
            "Only Google Pay transaction statement PDFs are supported. "
            "Could not detect Google Pay statement markers in this file."
        )

    expected_received, expected_spent = _extract_summary_totals(full_text)
    raw_lines = [
        ln.strip() for ln in full_text.splitlines()
        if ln.strip() and not HEADER_FOOTER_RE.match(ln.strip())
    ]

    transactions: List[Dict[str, Any]] = []
    unrecognized_records: List[str] = []
    seen_ids = set()
    duplicates_skipped = 0

    i = 0
    while i < len(raw_lines):
        line = raw_lines[i]
        # Skip statement period header line (e.g. "01 June 2026 - 30 November 2026")
        if " - " in line and _parse_date(line):
            i += 1
            continue
        tx_date = _parse_date(line)
        if not tx_date:
            i += 1
            continue

        # Combine up to 6 following lines if they belong to the same transaction block
        block_lines = [line]
        j = i + 1
        while j < len(raw_lines) and j <= i + 6 and not _parse_date(raw_lines[j]):
            block_lines.append(raw_lines[j])
            j += 1
        combined = " ".join(block_lines)
        if "transaction statement period" in combined.lower():
            i = j
            continue

        amt_match = AMOUNT_PATTERN.search(combined)
        if not amt_match:
            unrecognized_records.append(combined[:140])
            i = j
            continue

        amt_str = amt_match.group("amt1") or amt_match.group("amt2")
        try:
            amount = round(float(amt_str.replace(",", "")), 2)
        except ValueError:
            unrecognized_records.append(combined[:140])
            i = j
            continue
        if amount <= 0:
            unrecognized_records.append(combined[:140])
            i = j
            continue

        time_m = TIME_PATTERN.search(combined)
        tx_time = time_m.group(1) if time_m else "00:00"

        txn_id_m = TXN_ID_PATTERN.search(combined)
        tx_type = _classify_gpay_type(combined, amt_match.group("sign"), amt_match.group("crdr"))

        desc = re.sub(AMOUNT_PATTERN, "", combined)
        desc = re.sub(TXN_ID_PATTERN, "", desc)
        desc = re.sub(TIME_PATTERN, "", desc)
        for pat, _ in DATE_PATTERNS:
            desc = re.sub(pat, "", desc)
        desc = _mask_sensitive(re.sub(r"\s+", " ", desc).strip(" -|•·:")) or "Google Pay UPI"

        if txn_id_m:
            txn_id = txn_id_m.group(1)
        else:
            digest = hashlib.sha256(f"{tx_date.isoformat()}|{desc[:60]}|{amount}|{tx_type}".encode()).hexdigest()[:12]
            txn_id = f"GPAY-{digest}"

        if txn_id in seen_ids:
            duplicates_skipped += 1
            i = j
            continue
        seen_ids.add(txn_id)

        transactions.append({
            "id": txn_id,
            "transaction_id": txn_id,
            "date": tx_date.isoformat(),
            "time": tx_time,
            "description": desc[:120],
            "category": _categorize(desc, tx_type),
            "type": tx_type,
            "amount": amount,
            "payment_mode": "Google Pay UPI",
        })
        i = j

    if not transactions:
        raise ValueError(
            "No valid Google Pay transactions could be extracted from this PDF. "
            "Please verify the statement format."
        )

    transactions.sort(key=lambda t: (t["date"], t.get("time", "")), reverse=True)
    result = build_upi_analytics(transactions, filename=filename)

    warnings: List[str] = []
    if used_ocr:
        warnings.append("Scanned PDF detected: extracted via OCR fallback.")
    if duplicates_skipped > 0:
        warnings.append(f"Skipped {duplicates_skipped} duplicate transaction(s) by Transaction ID.")
    if unrecognized_records:
        warnings.append(f"{len(unrecognized_records)} record(s) could not be parsed cleanly.")

    total_rec = result["overview"]["total_received"]
    total_spent = result["overview"]["total_spent"]
    if expected_received is not None and abs(total_rec - expected_received) > 1.0:
        warnings.append(f"Extracted inflows (₹{total_rec:,.2f}) differ from statement summary (₹{expected_received:,.2f}).")
    if expected_spent is not None and abs(total_spent - expected_spent) > 1.0:
        warnings.append(f"Extracted outflows (₹{total_spent:,.2f}) differ from statement summary (₹{expected_spent:,.2f}).")

    total_attempted = len(transactions) + len(unrecognized_records)
    confidence = round(len(transactions) / max(1, total_attempted), 3)

    result.update({
        "provider": "Google Pay",
        "total_extracted": total_attempted,
        "successfully_parsed": len(transactions),
        "unrecognized_count": len(unrecognized_records),
        "unrecognized_records": unrecognized_records[:20],
        "parsing_confidence": confidence,
        "warnings": warnings,
    })
    return result


def build_upi_analytics(transactions: List[Dict[str, Any]], filename: str = "statement.pdf") -> Dict[str, Any]:
    total_tx = len(transactions)
    total_received = round(sum(t["amount"] for t in transactions if t["type"] == "CREDIT"), 2)
    total_spent = round(sum(t["amount"] for t in transactions if t["type"] == "DEBIT"), 2)
    avg_tx = round(sum(t["amount"] for t in transactions) / max(1, total_tx), 2)
    net_cash_flow = round(total_received - total_spent, 2)

    monthly_map: Dict[str, Dict[str, Any]] = defaultdict(lambda: {"income": 0.0, "expenses": 0.0, "tx_count": 0})
    cat_map: Dict[str, Dict[str, Any]] = defaultdict(lambda: {"amount": 0.0, "count": 0})
    daily_map: Dict[str, float] = defaultdict(float)

    for t in transactions:
        m_key = t["date"][:7]
        monthly_map[m_key]["tx_count"] += 1
        if t["type"] == "CREDIT":
            monthly_map[m_key]["income"] += t["amount"]
        else:
            monthly_map[m_key]["expenses"] += t["amount"]
            daily_map[t["date"]] += t["amount"]
        cat_map[t["category"]]["amount"] += t["amount"]
        cat_map[t["category"]]["count"] += 1

    months_sorted = sorted(monthly_map.keys())
    months_covered = max(1, len(months_sorted))
    monthly_tx_count = round(total_tx / months_covered, 1)

    monthly_series = [
        {
            "month": m,
            "income": round(monthly_map[m]["income"], 2),
            "expenses": round(monthly_map[m]["expenses"], 2),
            "net_cash_flow": round(monthly_map[m]["income"] - monthly_map[m]["expenses"], 2),
            "tx_count": monthly_map[m]["tx_count"],
        }
        for m in months_sorted
    ]

    category_breakdown = [
        {"category": k, "amount": round(v["amount"], 2), "count": v["count"]}
        for k, v in sorted(cat_map.items(), key=lambda x: x[1]["amount"], reverse=True)
    ]

    daily_spending = [{"date": d, "amount": round(a, 2)} for d, a in sorted(daily_map.items())]
    credit_count = sum(1 for t in transactions if t["type"] == "CREDIT")
    type_breakdown = [
        {"type": "CREDIT", "count": credit_count, "amount": total_received},
        {"type": "DEBIT", "count": total_tx - credit_count, "amount": total_spent},
    ]

    savings_rate = max(0.0, min(1.0, (total_received - total_spent) / total_received)) if total_received > 0 else 0.0
    utility_tx = sum(1 for t in transactions if t["category"] == "Utilities")
    utility_rel = round(min(1.0, 0.65 + 0.08 * utility_tx), 2) if utility_tx > 0 else 0.75
    months_with_income = sum(1 for m in monthly_series if m["income"] > 0)
    income_stability = round(min(1.0, months_with_income / months_covered), 2)
    tx_consistency = round(min(1.0, monthly_tx_count / 30.0), 2)

    insights = {
        "spending_consistency": "Steady monthly spending cadence" if months_covered >= 2 else "Single-period statement",
        "income_regularity": f"Inflows observed in {months_with_income} of {months_covered} month(s)",
        "savings_behavior": f"Net savings rate of {savings_rate * 100:.1f}% over statement period" if total_received > 0 else "No credit inflows detected",
        "utility_payment_patterns": f"{utility_tx} utility bill transaction(s) identified" if utility_tx > 0 else "No utility bill payments detected",
        "transaction_frequency": f"{monthly_tx_count} transactions/month average",
        "cash_flow_stability": "Positive net cash flow" if net_cash_flow >= 0 else "Net outflow exceeds inflow in period",
    }

    return {
        "filename": filename,
        "uploaded_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source_type": "extracted_upi_statement",
        "overview": {
            "total_transactions": total_tx,
            "total_received": total_received,
            "total_spent": total_spent,
            "avg_transaction_amount": avg_tx,
            "monthly_transaction_count": monthly_tx_count,
            "net_cash_flow": net_cash_flow,
            "months_covered": months_covered,
        },
        "monthly_series": monthly_series,
        "category_breakdown": category_breakdown,
        "daily_spending": daily_spending,
        "type_breakdown": type_breakdown,
        "insights": insights,
        "transactions": transactions,
        "derived_ml_features": {
            "syn_upi_txn_count_monthly": round(monthly_tx_count, 1),
            "syn_avg_txn_amount": round(avg_tx, 2),
            "syn_txn_consistency": tx_consistency,
            "syn_utility_payment_reliability": utility_rel,
            "syn_monthly_savings_rate": round(savings_rate, 3),
            "syn_income_stability_score": income_stability,
        },
    }
