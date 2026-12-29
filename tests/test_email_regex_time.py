"""Parsing time stays proportional to the size of a message, whatever it contains."""

import time
from email.mime.text import MIMEText

import pytest

from email_worker.email_parser import (
    _PARSERS,
    _looks_like_markup_soup,
    _unwrap_forwarded,
    extract_email_parts,
    route_and_parse,
)

_SIZE = 1_000_000
_BUDGET_SECONDS = 10  # linear work takes well under a second; quadratic takes minutes


def _fill(unit: str, head: str = "") -> str:
    return head + unit * ((_SIZE - len(head)) // len(unit))


_HOSTILE = {
    "word-run": "a" * _SIZE,
    "css-colons": _fill(":", "a{"),
    "from-spaces": _fill(" ", "From:"),
    "from-blank-lines": _fill("\n", "From:") + "x",
    "label-newlines": _fill("\n", "Hồ sơ") + "x",
    "total-newlines": _fill("\n", "Tổng cộng") + "x",
    "paid-newlines": _fill("\n", "Total Paid") + "x",
    "description-spaces": _fill(" ", "Transaction Description: a") + "x",
    "blank-lines": "\n" * _SIZE,
    "space-lines": _fill(" " * 10 + "\n"),
    "item-markers": _fill("1. x\n"),
    "amount-labels": _fill("Payment amount "),
    "summary-labels": _fill("Tóm tắt giao dịch "),
    "angle-brackets": _fill("<a@" + "a." * 20),
    "vcb-labels": _fill("Số tiền Amount "),
    "vcb-desc": _fill("nội dung "),
}


@pytest.mark.parametrize("name", _HOSTILE)
def test_patterns_are_linear(name):
    body = _HOSTILE[name]
    start = time.monotonic()

    _looks_like_markup_soup(body)
    _unwrap_forwarded(body)
    for parser in _PARSERS:
        parser.can_parse("a@example.com", "s", body)
        parser.parse("a@example.com", "s", body, "")

    assert time.monotonic() - start < _BUDGET_SECONDS


@pytest.mark.parametrize("name", ["word-run", "combining-marks"])
def test_large_message_end_to_end(name):
    body = "a" * _SIZE if name == "word-run" else "a" + "\u0301\u0316" * (_SIZE // 2)
    raw = MIMEText(body, "plain", "utf-8").as_bytes()
    start = time.monotonic()

    _, sender, subject, body_text, body_html = extract_email_parts(raw)
    route_and_parse("alerts@vietcombank.com.vn", "Biên lai", body_text, body_html)

    assert len(body_text) <= 50_000
    assert time.monotonic() - start < _BUDGET_SECONDS


@pytest.mark.parametrize(
    "line,expected",
    [
        ("Transaction Description: Lunch.", "Lunch"),
        ("Transaction Description: Lunch at noon .  ", "Lunch at noon"),
        ("Transaction Description:\n  Rent", "Rent"),
    ],
)
def test_timo_description_is_read_as_before(line, expected):
    body = f"Your account has been debited 150,000 VND on 09/06/2026.\n{line}\nThank you."
    results, _ = route_and_parse("support@timo.vn", "Debit Transaction Notice", body, "")
    assert results[0].description == expected


def test_shopee_item_name_before_variant():
    body = "Tổng thanh toán: ₫120,000\nÁo thun cổ tròn size M   \n\n\nPhân loại hàng: Đen"
    results, _ = route_and_parse("info@shopee.vn", "Đơn hàng", body, "")
    assert results[0].description == "Shopee – Áo thun cổ tròn size M"
