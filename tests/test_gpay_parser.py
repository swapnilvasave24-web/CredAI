import sys
from pathlib import Path

import fitz
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.services.upi_parser import parse_upi_pdf


def _make_pdf(pages_lines):
    doc = fitz.open()
    for lines in pages_lines:
        page = doc.new_page()
        y = 50
        for ln in lines:
            page.insert_text((40, y), ln, fontsize=10)
            y += 16
    return doc.tobytes()


def test_multipage_gpay_statement_extraction_and_masking():
    pdf = _make_pdf([
        [
            "Google Pay Transaction Statement",
            "Page 1 of 2",
            "01 Nov 2026 09:15 AM Received from Acme Payroll user1234@okicici UPI Transaction ID: GPAY10000001 INR 1,25,000.50",
            "02 Nov 2026 01:30 PM Paid to Swiggy India UPI Transaction ID: GPAY10000002 Rs. 450.00",
        ],
        [
            "Google Pay Transaction Statement",
            "Page 2 of 2",
            "05 Nov 2026 07:45 PM Paid to Bescom Electricity Bill UPI Transaction ID: GPAY10000003 INR 1,850.25",
            "10 Nov 2026 11:00 AM Paid to Amazon Retail UPI Transaction ID: GPAY10000004 Rs. 3,200.00",
        ],
    ])
    res = parse_upi_pdf(pdf, filename="gpay_nov.pdf")
    assert res["provider"] == "Google Pay"
    assert res["successfully_parsed"] == 4
    assert res["overview"]["total_received"] == 125000.50
    assert res["overview"]["total_spent"] == 5500.25
    assert res["parsing_confidence"] == 1.0
    # Sensitive UPI handle must be masked
    descs = " ".join(t["description"] for t in res["transactions"])
    assert "user1234@okicici" not in descs
    assert "u***@okicici" in descs


def test_duplicate_txn_id_and_unrecognized_records():
    pdf = _make_pdf([
        [
            "Google Pay Transaction Statement",
            "Total money received: INR 10,000.00",
            "Total money spent: INR 500.00",
            "12 Oct 2026 10:00 AM Received from Freelance Client UPI Transaction ID: DUP99999901 INR 10,000.00",
            "12 Oct 2026 10:00 AM Received from Freelance Client UPI Transaction ID: DUP99999901 INR 10,000.00",
            "14 Oct 2026 04:00 PM Paid to Cafe Coffee UPI Transaction ID: TXN99999902 Rs. 500.00",
            "15 Oct 2026 Corrupted row without amount",
        ]
    ])
    res = parse_upi_pdf(pdf, filename="gpay_oct.pdf")
    assert res["successfully_parsed"] == 2
    assert res["unrecognized_count"] == 1
    assert res["parsing_confidence"] < 1.0
    assert any("duplicate" in w.lower() for w in res["warnings"])


def test_generated_transaction_id_is_deterministic():
    pdf = _make_pdf([[
        "Google Pay Transaction Statement",
        "12 Oct 2026 10:00 AM Paid to Cafe Coffee Rs. 500.00",
    ]])

    first = parse_upi_pdf(pdf, filename="gpay_oct.pdf")["transactions"][0]["id"]
    second = parse_upi_pdf(pdf, filename="gpay_oct.pdf")["transactions"][0]["id"]

    assert first == second
    assert first.startswith("GPAY-")
    assert len(first) == len("GPAY-") + 12


def test_rejects_non_gpay_and_scanned_pdf():
    non_gpay = _make_pdf([["Generic Bank Account Statement", "01 Nov 2026 Opening Balance 5000"]])
    with pytest.raises(ValueError, match="Only Google Pay"):
        parse_upi_pdf(non_gpay)

    scanned = _make_pdf([[""]])
    with pytest.raises(ValueError, match="scanned image"):
        parse_upi_pdf(scanned)
