"""Tests for the email_worker parsers — Timo, VNPay, UOB, and Grab."""

from datetime import date
from email.header import Header
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

import pytest

from email_worker.email_parser import extract_email_parts, route_and_parse
from email_worker.parsers.timo import TimoParser
from email_worker.parsers.vcb import VCBParser

DEBIT_BODY = (
    "Hi Vo Tran The Vi,\n\n"
    "Your Spend Account has been debited 37,000 VND on 02/06/2026 08:39.\n"
    "Your Current Balance is: 573,193 VND.\n\n"
    "Transaction Description: 7Eleven MXN 517557.\n\n"
    "Thank you for using Timo.\n"
)

CREDIT_BODY = (
    "Hi Vo Tran The Vi,\n\n"
    "Your Spend Account has been credited 165,000 VND on 31/05/2026 13:25.\n"
    "Your current balance is: 610,000 VND.\n\n"
    "Transaction Description: Sent by Nguyen Mai Khanh Linh from my Timo.\n\n"
    "Thank you for using Timo.\n"
)


class TestTimoParserCanParse:
    def test_matches_timo_sender(self):
        p = TimoParser()
        assert p.can_parse("support@timo.vn", "Other", "") is True

    def test_matches_debit_subject(self):
        p = TimoParser()
        assert p.can_parse("other@bank.com", "Debit Transaction Notice", "") is True

    def test_matches_credit_subject(self):
        p = TimoParser()
        assert p.can_parse("other@bank.com", "Credit Transaction Notice", "") is True

    def test_rejects_unrelated(self):
        p = TimoParser()
        assert p.can_parse("noreply@vcb.com.vn", "Account Statement", "") is False


class TestTimoParserDebit:
    def setup_method(self):
        self.parser = TimoParser()
        self.results = self.parser.parse("support@timo.vn", "Debit Transaction Notice", DEBIT_BODY, "")

    def test_returns_one_transaction(self):
        assert len(self.results) == 1

    def test_type_is_expense(self):
        assert self.results[0].tx_type == "expense"

    def test_amount(self):
        assert self.results[0].amount == 37_000

    def test_date(self):
        assert self.results[0].date == date(2026, 6, 2)

    def test_description(self):
        assert self.results[0].description == "7Eleven MXN 517557"

    def test_confidence(self):
        assert self.results[0].confidence >= 0.90


class TestTimoParserCredit:
    def setup_method(self):
        self.parser = TimoParser()
        self.results = self.parser.parse("support@timo.vn", "Credit Transaction Notice", CREDIT_BODY, "")

    def test_returns_one_transaction(self):
        assert len(self.results) == 1

    def test_type_is_income(self):
        assert self.results[0].tx_type == "income"

    def test_amount(self):
        assert self.results[0].amount == 165_000

    def test_date(self):
        assert self.results[0].date == date(2026, 5, 31)

    def test_description_contains_sender(self):
        assert "Nguyen Mai Khanh Linh" in self.results[0].description


class TestTimoParserEdgeCases:
    def test_no_match_returns_empty(self):
        p = TimoParser()
        result = p.parse("support@timo.vn", "Debit Transaction Notice", "Hello, nothing useful here.", "")
        assert result == []

    def test_amount_without_commas(self):
        body = (
            "Your Spend Account has been debited 80000 VND on 30/05/2026 10:25.\n"
            "Transaction Description: QRVCB payment.\n"
        )
        p = TimoParser()
        results = p.parse("support@timo.vn", "Debit Transaction Notice", body, "")
        assert len(results) == 1
        assert results[0].amount == 80_000


# ── VNPayParser ───────────────────────────────────────────────────────────────

_VNPAY_BODY = (
    "BIÊN LAI THANH TOÁN\n"
    "(Payment Receipt)\n"
    "Ngày, giờ giao dịch:\n"
    "Trans. Date, Time\n"
    "03/06/2026 20:53\n"
    "Mã giao dịch:\n"
    "Transaction ID\n"
    "21554029701129216\n"
    "Địa điểm giao dịch:\n"
    "Transaction location\n"
    "Ứng dụng VNPAY\n"
    "Tóm tắt giao dịch:\n"
    "Transaction summary\n"
    "Thanh Toán dịch vụ VNPAY\n"
    "Payment for VNPAY Service Payment\n"
    "- Số tiền giao dịch:\n"
    "Transaction amount\n"
    "183.000 VND\n"
    "- Phí giao dịch:\n"
    "Transaction fee\n"
    "0 VND\n"
    "- Số tiền thanh toán:\n"
    "Payment amount\n"
    "183.000 VND\n"
)


class TestVNPayParser:
    def setup_method(self):
        from email_worker.parsers.vnpay import VNPayParser

        self.parser = VNPayParser()

    def test_can_parse_by_sender(self):
        assert self.parser.can_parse("noreply@vnpayapp.vn", "", "") is True

    def test_can_parse_by_body(self):
        assert self.parser.can_parse("other@gmail.com", "", _VNPAY_BODY) is True

    def test_rejects_unrelated(self):
        assert self.parser.can_parse("noreply@grab.com", "", "hello") is False

    def test_amount(self):
        results = self.parser.parse("noreply@vnpayapp.vn", "Biên lai", _VNPAY_BODY, "")
        assert len(results) == 1
        assert results[0].amount == 183_000

    def test_date(self):
        results = self.parser.parse("noreply@vnpayapp.vn", "Biên lai", _VNPAY_BODY, "")
        assert results[0].date == date(2026, 6, 3)

    def test_description_includes_summary(self):
        results = self.parser.parse("noreply@vnpayapp.vn", "Biên lai", _VNPAY_BODY, "")
        assert results[0].description == "VNPay – Thanh Toán dịch vụ VNPAY"

    def test_type_is_expense(self):
        results = self.parser.parse("noreply@vnpayapp.vn", "Biên lai", _VNPAY_BODY, "")
        assert results[0].tx_type == "expense"

    def test_no_amount_returns_empty(self):
        results = self.parser.parse("noreply@vnpayapp.vn", "", "BIÊN LAI THANH TOÁN\nno amount here", "")
        assert results == []


# ── UOBParser: bill payment ────────────────────────────────────────────────────

_UOB_BILL_BODY = (
    "---------- Forwarded message ---------\n"
    "From: <unialerts@uobgroup.com>\n"
    "Subject: UOB Personal Internet Banking Notification Alerts\n"
    "\n"
    "You have made/scheduled bill payment(s) totaling VND 863784 at 08:44PM,"
    " 03/06/2026, VN Time. For assistance, call 1800 5999 21.\n"
)


class TestUOBBillPayment:
    def setup_method(self):
        from email_worker.parsers.uob import UOBParser

        self.parser = UOBParser()

    def test_can_parse_bill_body(self):
        assert self.parser.can_parse("nguyenmkhanhlinh@gmail.com", "", _UOB_BILL_BODY) is True

    def test_amount(self):
        results = self.parser.parse("unialerts@uobgroup.com", "", _UOB_BILL_BODY, "")
        assert len(results) == 1
        assert results[0].amount == 863_784

    def test_date(self):
        results = self.parser.parse("unialerts@uobgroup.com", "", _UOB_BILL_BODY, "")
        assert results[0].date == date(2026, 6, 3)

    def test_description(self):
        results = self.parser.parse("unialerts@uobgroup.com", "", _UOB_BILL_BODY, "")
        assert results[0].description == "UOB Bill Payment"

    def test_payment_method_is_bank_transfer(self):
        results = self.parser.parse("unialerts@uobgroup.com", "", _UOB_BILL_BODY, "")
        assert results[0].payment_method == "bank_transfer"


# ── GrabParser: food restaurant extraction ────────────────────────────────────

_GRAB_FOOD_BODY_MULTILINE = (
    "Chúc bạn ngon miệng!\n"
    "Tổng cộng\n\n\n59600₫\n"
    "Đặt từ\n\n\nPhở Bò Gánh Xưa\n"
    "Giao đến\nNhà\n"
    "Hồ sơ\nCá nhân\n"
    "05 May 26 11:57\n"
)

_GRAB_FOOD_BODY_INLINE = (
    "Chúc bạn ngon miệng!\nTổng cộng\n59600₫\nĐặt từ Phở Bò Gánh Xưa\nGiao đến Nhà\nHồ sơ\nCá nhân\n05 May 26 11:57\n"
)


class TestGrabFoodRestaurant:
    def setup_method(self):
        from email_worker.parsers.grab import GrabParser

        self.parser = GrabParser()

    def test_restaurant_extracted_multiline_format(self):
        results = self.parser._parse_food(_GRAB_FOOD_BODY_MULTILINE)
        assert len(results) == 1
        assert results[0].description == "Grab Food – Phở Bò Gánh Xưa"

    def test_restaurant_extracted_inline_format(self):
        results = self.parser._parse_food(_GRAB_FOOD_BODY_INLINE)
        assert len(results) == 1
        assert results[0].description == "Grab Food – Phở Bò Gánh Xưa"

    def test_food_amount_parsed(self):
        results = self.parser._parse_food(_GRAB_FOOD_BODY_MULTILINE)
        assert results[0].amount == 59_600

    def test_food_category_hint(self):
        results = self.parser._parse_food(_GRAB_FOOD_BODY_MULTILINE)
        assert results[0].category_hint == "Ăn uống"


# ── GrabParser: transport route description ───────────────────────────────────

_GRAB_RIDE_HTML = """
<html><body>
<table>
  <tr>
    <td><img alt="pick-up" src="x.png"></td>
    <td valign="top" style="padding-left:4px">
      <div style="line-height:24px;color:#1c1c1c">482/10/26F1 Nơ Trang Long</div>
      <div style="color:#676767;font-size:12px">6:18PM</div>
    </td>
  </tr>
  <tr>
    <td><img alt="drop-off" src="x.png"></td>
    <td valign="top" style="padding-left:4px">
      <div style="line-height:24px;color:#1c1c1c">Ốc Đào - Trường Sa</div>
      <div style="color:#676767;font-size:12px">6:34PM</div>
    </td>
  </tr>
</table>
</body></html>
"""

_GRAB_BIKE_BODY = (
    "Bike Plus\n"
    "Hy vọng bạn đã có một chuyến đi vui vẻ!\n"
    "Ngày đi 22 May 2026\n"
    "Tổng đã thanh toán VND 28.000\n"
    "Profile\nFAMILY\n"
)


class TestGrabTransportRoute:
    def setup_method(self):
        from email_worker.parsers.grab import GrabParser

        self.parser = GrabParser()

    def test_extract_route_returns_pickup_and_dropoff(self):
        pickup, dropoff = self.parser._extract_route(_GRAB_RIDE_HTML)
        assert pickup == "482/10/26F1 Nơ Trang Long"
        assert dropoff == "Ốc Đào - Trường Sa"

    def test_extract_route_empty_html_returns_empty(self):
        pickup, dropoff = self.parser._extract_route("")
        assert pickup == "" and dropoff == ""

    def test_transport_description_includes_route(self):
        results = self.parser._parse_transport(_GRAB_BIKE_BODY, _GRAB_RIDE_HTML)
        assert len(results) == 1
        desc = results[0].description
        assert "482/10/26F1 Nơ Trang Long" in desc
        assert "Ốc Đào - Trường Sa" in desc
        assert " - " in desc

    def test_transport_description_format(self):
        results = self.parser._parse_transport(_GRAB_BIKE_BODY, _GRAB_RIDE_HTML)
        assert results[0].description == ('Grab Bike Plus: "482/10/26F1 Nơ Trang Long" - "Ốc Đào - Trường Sa"')


# ── GrabParser: tip receipts ──────────────────────────────────────────────────

_GRAB_TIP_BODY = (
    "Car Plus\n"
    'Cảm ơn bạn đã bắn "típ" cho bác tài!\n'
    "07 Jun 26 22:55 +0700\n"
    "Tổng cộng\n\n\nVND 30000\n"
    "Tiền tip\n"
    "Ngày đi: 07 Jun 26 22:55 +0700\n"
    "Tag\nFAMILY\n"
)


class TestGrabTip:
    def setup_method(self):
        from email_worker.parsers.grab import GrabParser

        self.parser = GrabParser()

    def test_tip_parsed_via_parse(self):
        # Tip receipts label the account "Tag" rather than "Profile"/"Hồ sơ" —
        # parse() must not be gated out by the personal/family detection.
        results = self.parser.parse("no-reply@grab.com", "Your Grab E-Receipt", _GRAB_TIP_BODY, "")
        assert len(results) == 1
        assert results[0].amount == 30_000
        assert results[0].description == "Grab Car Plus Tip"
        assert results[0].category_hint == "Di chuyển"
        assert results[0].tx_type == "expense"

    def test_tip_amount_parsed(self):
        results = self.parser._parse_tip(_GRAB_TIP_BODY)
        assert results[0].amount == 30_000

    def test_transport_description_fallback_without_html(self):
        results = self.parser._parse_transport(_GRAB_BIKE_BODY, "")
        assert len(results) == 1
        assert results[0].description == "Grab Bike Plus"

    def test_amount_still_parsed_correctly(self):
        results = self.parser._parse_transport(_GRAB_BIKE_BODY, _GRAB_RIDE_HTML)
        assert results[0].amount == 28_000

    def test_transport_amount_parsed_with_dong_suffix_no_vnd_prefix(self):
        # Grab dropped the "VND" prefix in favor of a trailing "₫" symbol
        # for transport receipts starting ~2026-07-31 (e.g. "61.000 ₫").
        body = (
            "Bike\n"
            "Hy vọng bạn đã có một chuyến đi vui vẻ!\n"
            "Ngày đi 01 August 2026\n"
            "Tổng đã thanh toán\n61.000 ₫\n"
            "Profile\nFAMILY\n"
        )
        results = self.parser._parse_transport(body, "")
        assert len(results) == 1
        assert results[0].amount == 61_000

    def test_transport_en_amount_parsed_with_dong_suffix_no_vnd_prefix(self):
        # Same template change as above, for English-language receipts:
        # "Total Paid\n89.000 ₫" instead of "Total Paid\nVND 89.000".
        body = "Car\nHope you enjoyed your ride!\nPicked up on 01 August 2026\nTotal Paid\n89.000 ₫\nProfile\nFAMILY\n"
        results = self.parser._parse_transport(body, "")
        assert len(results) == 1
        assert results[0].amount == 89_000


# ── GrabParser: express receipts ────────────────────────────────────────────

_GRAB_EXPRESS_BODY = "Express\nHàng đã được giao!\nTổng cộng\n₫ 119000\nNgày\n03 Aug 26\nHồ sơ\nPERSONAL\n"


class TestGrabExpress:
    def setup_method(self):
        from email_worker.parsers.grab import GrabParser

        self.parser = GrabParser()

    def test_express_parsed_via_parse(self):
        results = self.parser.parse("no-reply@grab.com", "Your GrabExpress E-Receipt", _GRAB_EXPRESS_BODY, "")
        assert len(results) == 1
        assert results[0].amount == 119_000
        assert results[0].description == "Grab Express"
        assert results[0].category_hint == "Chi phí khác"
        assert results[0].tx_type == "expense"

    def test_express_amount_with_currency_prefix_no_thousands_separator(self):
        # Grab's current GrabExpress template prints "₫ 119000" — the currency
        # symbol precedes the amount and there's no thousands separator.
        results = self.parser._parse_express(_GRAB_EXPRESS_BODY)
        assert len(results) == 1
        assert results[0].amount == 119_000


# ── extract_email_parts: malformed multipart/alternative (Payoo-style) ────────
#
# Payoo ships multipart/alternative messages where every text/plain
# alternative is mislabeled HTML source or CSS rule soup, not real prose.
# extract_email_parts() must skip those and derive body_text from body_html.

_GOOD_HTML = (
    "<!DOCTYPE html><html><body>"
    "<p>Kính chào Quý khách,</p>"
    "<p>Quý khách đã thanh toán thành công đơn hàng 1228000196261, "
    "số tiền 39.200 VND vào lúc 08/06/2026 08:43:18.</p>"
    "<table><tr><td>Tổng thanh toán (VND)</td><td>39.200</td></tr></table>"
    "</body></html>"
)

_RAW_HTML_MISLABELED_AS_PLAIN = (
    "<!DOCTYPE html><html><head><style>body{font-size:14px}</style></head>"
    "<body><table><tr><td>Tổng thanh toán (VND)</td><td>39.200</td></tr></table></body></html>"
)

_CSS_SOUP_MISLABELED_AS_PLAIN = (
    " auto; border: 1px solid #ECECEC; margin: 0 auto; padding: 20px}\r\n"
    "        .footer .support .support_item {padding: 15px 11px 10px}\r\n"
    "        .footer .support .support_icon {width: 20px; height: 20px}\r\n"
    "        .header .logo {display: block; margin: 0 auto}\r\n"
)


def _build_alternative_message(plain_parts: list[str], html: str | None) -> bytes:
    msg = MIMEMultipart("alternative")
    for text in plain_parts:
        msg.attach(MIMEText(text, "plain", "utf-8"))
    if html is not None:
        msg.attach(MIMEText(html, "html", "utf-8"))
    return msg.as_bytes()


class TestExtractEmailPartsMarkupSoup:
    def test_skips_garbage_plain_parts_and_uses_html(self):
        from email_worker.email_parser import extract_email_parts

        raw = _build_alternative_message(
            [_RAW_HTML_MISLABELED_AS_PLAIN, _CSS_SOUP_MISLABELED_AS_PLAIN],
            _GOOD_HTML,
        )
        _, _, _, body_text, body_html = extract_email_parts(raw)

        assert "Kính chào Quý khách" in body_text
        assert "<table>" not in body_text
        assert "{" not in body_text
        assert "<table>" in body_html

    def test_keeps_real_plain_text_when_present(self):
        from email_worker.email_parser import extract_email_parts

        real_plain = "Kính chào Quý khách,\nQuý khách đã thanh toán thành công đơn hàng 123, số tiền 10.000 VND."
        raw = _build_alternative_message([real_plain], _GOOD_HTML)
        _, _, _, body_text, _ = extract_email_parts(raw)

        assert body_text == real_plain

    def test_falls_back_to_first_plain_part_when_no_html(self):
        from email_worker.email_parser import extract_email_parts

        raw = _build_alternative_message([_CSS_SOUP_MISLABELED_AS_PLAIN], None)
        _, _, _, body_text, body_html = extract_email_parts(raw)

        assert body_text == _CSS_SOUP_MISLABELED_AS_PLAIN
        assert body_html == ""


class TestLooksLikeMarkupSoup:
    def test_detects_html_source(self):
        from email_worker.email_parser import _looks_like_markup_soup

        assert _looks_like_markup_soup(_RAW_HTML_MISLABELED_AS_PLAIN) is True

    def test_detects_css_rule_soup(self):
        from email_worker.email_parser import _looks_like_markup_soup

        assert _looks_like_markup_soup(_CSS_SOUP_MISLABELED_AS_PLAIN) is True

    def test_real_prose_is_not_soup(self):
        from email_worker.email_parser import _looks_like_markup_soup

        assert _looks_like_markup_soup("Kính chào Quý khách, đơn hàng của bạn đã được thanh toán.") is False

    def test_empty_text_is_soup(self):
        from email_worker.email_parser import _looks_like_markup_soup

        assert _looks_like_markup_soup("   \n  ") is True


# ── VCBParser ─────────────────────────────────────────────────────────────────
# All names, account and order numbers below are invented.

_VCB_SENDER = "VCB Digibank <VCBDigibank@info.vietcombank.com.vn>"
_VCB_SUBJECT = "Biên lai chuyển tiền qua tài khoản"


def _vcb_receipt_rows(beneficiary="LE THI MAU", details="NGUYEN VAN THU chuyen tien", amount="51,000"):
    return [
        ("Ngày, giờ giao dịch", "Trans. Date, Time", "13:47 Thứ Tư 23/12/2026"),
        ("Số lệnh giao dịch", "Order Number", "10000000001"),
        ("Tài khoản nguồn", "Debit Account", "0000000001"),
        ("Tên người chuyển tiền", "Remitter’s name", "NGUYEN VAN THU"),
        ("Tài khoản người hưởng", "Credit Account", "0000000002"),
        ("Tên người hưởng", "Beneficiary Name", beneficiary),
        ("Tên ngân hàng hưởng", "Beneficiary Bank Name", "Ngân hàng Thử Nghiệm"),
        ("Số tiền", "Amount", f"{amount} VND"),
        ("Loại phí", "Charge Code", "Người chuyển trả Exclude"),
        ("Số tiền phí", "Charge Amount", "1,000 VND"),
        ("VAT", "", "100 VND"),
        ("Net income", "", "900 VND"),
        ("Nội dung chuyển tiền", "Details of Payment", details),
    ]


def _vcb_html(rows=None, header=""):
    cells = "".join(
        f"<tr><td><b>{vi}</b><br/><i>{en}</i></td><td>{value}</td></tr>"
        for vi, en, value in rows or _vcb_receipt_rows()
    )
    return (
        f"<html><body>{header}<p>Vietcombank</p><p>{_VCB_SUBJECT}</p><p>(Payment Receipt)</p>"
        f"<table>{cells}</table><p>Cám ơn Quý khách đã sử dụng dịch vụ của Vietcombank!</p></body></html>"
    )


def _vcb_message(subject=_VCB_SUBJECT, sender=_VCB_SENDER, html=None, plain=None) -> bytes:
    msg = MIMEMultipart("alternative")
    msg["From"] = sender
    msg["Subject"] = Header(subject, "utf-8").encode()
    if plain is not None:
        msg.attach(MIMEText(plain, "plain", "utf-8"))
    if html is not None:
        msg.attach(MIMEText(html, "html", "utf-8"))
    return msg.as_bytes()


def _route(raw: bytes):
    _, sender, subject, body_text, body_html = extract_email_parts(raw)
    return route_and_parse(sender, subject, body_text, body_html)


def _forward_plain(quote="", sender_label="From", bold="") -> str:
    lines = [
        "---------- Forwarded message ---------",
        f"{sender_label}: VCBDigibank <VCBDigibank@info.vietcombank.com.vn>",
        "Date: Wed, 23 Dec 2026 at 13:48",
        f"Subject: {_VCB_SUBJECT}",
        "To: <someone@example.com>",
        "",
        _VCB_SUBJECT,
    ]
    for vi, en, value in _vcb_receipt_rows():
        lines += [f"{bold}{vi}{bold}", en, f"{bold}{value}{bold}"]
    lines += ["Cám ơn Quý khách đã sử dụng dịch vụ của Vietcombank!"]
    return "\n".join(quote + line for line in lines)


class TestVCBReceipt:
    def setup_method(self):
        self.results, self.parser_name = _route(_vcb_message(html=_vcb_html()))

    def test_one_expense(self):
        assert self.parser_name == "VCBParser"
        assert [r.tx_type for r in self.results] == ["expense"]

    def test_amount_is_not_fee_vat_or_net(self):
        assert self.results[0].amount == 51_000

    def test_date(self):
        assert self.results[0].date == date(2026, 12, 23)

    def test_description(self):
        assert self.results[0].description == "LE THI MAU – NGUYEN VAN THU chuyen tien"

    def test_lands_in_review_and_outside_bulk_confirm(self):
        assert self.results[0].confidence < 0.8


@pytest.mark.parametrize(
    "details,expected",
    [
        ("LE THI MAU chuyen tien", "LE THI MAU – chuyen tien"),
        ("le thi mau", "LE THI MAU"),
        ("tra tien cho LE THI MAU thang 5", "tra tien cho LE THI MAU thang 5"),
        ("LE THI MAUVE gui", "LE THI MAU – LE THI MAUVE gui"),
        ("", "LE THI MAU"),
        ("tien nha\nthang 12", "LE THI MAU – tien nha thang 12"),
    ],
)
def test_vcb_description_not_duplicated(details, expected):
    results, _ = _route(_vcb_message(html=_vcb_html(_vcb_receipt_rows(details=details))))
    assert results[0].description == expected


@pytest.mark.parametrize(
    "raw",
    [
        _vcb_message(
            subject=f"Fwd: {_VCB_SUBJECT}",
            sender="me@example.com",
            plain=_forward_plain(),
            html=_vcb_html(),
        ),
        _vcb_message(subject=f"Fwd: {_VCB_SUBJECT}", sender="me@example.com", plain=_forward_plain(quote="> ")),
        _vcb_message(subject=f"Fwd: {_VCB_SUBJECT}", sender="me@example.com", plain=_forward_plain(bold="*")),
        _vcb_message(subject=f"Fwd: {_VCB_SUBJECT}", sender="me@example.com", plain=_forward_plain(sender_label="Từ")),
        _vcb_message(
            subject=f"Fwd: {_VCB_SUBJECT}",
            sender="me@example.com",
            html=_vcb_html(
                header="<div>From: <b>VCBDigibank</b> &lt;<a>VCBDigibank@info.vietcombank.com.vn</a>&gt;</div>"
            ),
        ),
    ],
    ids=["gmail", "quoted", "bold", "localised-header", "html-only"],
)
def test_vcb_manual_forward(raw):
    results, parser_name = _route(raw)
    assert parser_name == "VCBParser"
    assert (results[0].amount, results[0].date) == (51_000, date(2026, 12, 23))
    assert results[0].description == "LE THI MAU – NGUYEN VAN THU chuyen tien"


@pytest.mark.parametrize(
    "subject,sender,body",
    [
        (
            "XÁC NHẬN ĐỒNG Ý CÁC ĐIỀU KIỆN GIAO DỊCH CHUNG VỀ BẢO VỆ DỮ LIỆU CÁ NHÂN CỦA VIETCOMBANK",
            _VCB_SENDER,
            "Quý khách đã đồng ý điều kiện giao dịch chung.",
        ),
        ("[QC] Hoàn tiền", "info@info.vietcombank.com.vn", "Chi tiêu và nhận 500,000 VND. Số tiền: 500,000 VND"),
        ("Fwd: [TB] Thông báo biểu phí", "info@info.vietcombank.com.vn", "Số tiền: 11,000 VND"),
        ("Thông báo giao dịch", "alerts@otherbank.example", "Không liên quan"),
    ],
    ids=["consent", "advert", "notice", "other-bank"],
)
def test_vcb_ignores_non_transaction_mail(subject, sender, body):
    assert _route(_vcb_message(subject=subject, sender=sender, plain=body)) == ([], "none")


@pytest.mark.parametrize(
    "html",
    [
        "<p>Vietcombank</p><p>Bố cục hoàn toàn mới: 75,000 VND</p>",
        _vcb_html([r for r in _vcb_receipt_rows() if r[0] != "Số tiền"]),
        _vcb_html([r for r in _vcb_receipt_rows() if r[0] != "Ngày, giờ giao dịch"]),
        _vcb_html(_vcb_receipt_rows(amount="0")),
        _vcb_html().replace("23/12/2026", "31/02/2026"),
    ],
    ids=["new-layout", "no-amount", "no-date", "zero-amount", "bad-date"],
)
def test_vcb_unreadable_receipt_is_claimed_without_transaction(html):
    assert _route(_vcb_message(html=html)) == ([], "VCBParser")


@pytest.mark.parametrize(
    "body,tx_type",
    [
        ("Số tiền: 200,000 VND\nNgày 05/06/2026\nNội dung: tien dien", "expense"),
        ("Ghi có: 200,000 VND\nNgày 05/06/2026\nNội dung: tien dien", "income"),
    ],
)
def test_vcb_balance_alert(body, tx_type):
    results = VCBParser().parse(_VCB_SENDER, "Biến động số dư", body, "")
    assert [(r.tx_type, r.amount, r.date, r.description) for r in results] == [
        (tx_type, 200_000, date(2026, 6, 5), "tien dien")
    ]


# ── VCBParser: card notifications ─────────────────────────────────────────────

_VCB_CARD_SUBJECT = "Thông báo giao dịch thẻ/ Vietcombank card transaction notification"
_VCB_CARD_SENDER = "Vietcombank <info@info.vietcombank.com.vn>"


def _vcb_card_rows(amount="22,000 VND", merchant="CUA HANG MAU HO CHI MINH VN", status="Thành công", when=None):
    return [
        ("Thẻ", "Card", "Visa 400000...0000"),
        ("Sử dụng tại", "At", merchant),
        ("Số tiền", "Transaction Amount", amount),
        ("Ngày, giờ giao dịch", "Trans. Date, Time", when or "28-12-2026 10:53:32"),
        ("Tài khoản trích nợ", "Debit Account", "0000000001"),
        ("Tình trạng giao dịch", "Status of Transaction", status),
    ]


def _vcb_card_message(**kwargs) -> bytes:
    cells = "".join(
        f"<tr><td><b>{vi}</b><br>\n<i>{en}</i></td><td>\n{value}</td></tr>"
        for vi, en, value in _vcb_card_rows(**kwargs)
    )
    html = f"<html><body><b>{_VCB_CARD_SUBJECT}</b><table>{cells}</table><b>Cám ơn Quý khách</b></body></html>"
    return _vcb_message(subject=_VCB_CARD_SUBJECT, sender=_VCB_CARD_SENDER, html=html)


def _vcb_card_forward(**kwargs) -> bytes:
    lines = [
        "---------- Forwarded message ---------",
        f"From: {_VCB_CARD_SENDER}",
        f"Subject: {_VCB_CARD_SUBJECT}",
        "",
        f"*{_VCB_CARD_SUBJECT}*",
        "",
    ]
    for vi, en, value in _vcb_card_rows(**kwargs):
        lines += [f"*{vi}*", f"*{en}* {value}"]
    lines += ["", "*Cám ơn Quý khách đã sử dụng dịch vụ của Vietcombank!*"]
    return _vcb_message(subject=f"Fwd: {_VCB_CARD_SUBJECT}", sender="me@example.com", plain="\r\n".join(lines))


@pytest.mark.parametrize("build", [_vcb_card_message, _vcb_card_forward], ids=["direct", "forward"])
class TestVCBCard:
    def test_payment(self, build):
        results, parser_name = _route(build())
        assert parser_name == "VCBParser"
        assert [(r.tx_type, r.amount, r.date, r.description, r.payment_method) for r in results] == [
            ("expense", 22_000, date(2026, 12, 28), "CUA HANG MAU HO CHI MINH VN", "debit_card")
        ]
        assert results[0].confidence < 0.8

    def test_merchant_keeps_inner_asterisk(self, build):
        results, _ = _route(build(merchant="ZaloPay*CUAHANG 1234567890 VN"))
        assert results[0].description == "ZaloPay*CUAHANG 1234567890 VN"

    @pytest.mark.parametrize(
        "fields",
        [{"amount": "00 VND"}, {"amount": "01 VND"}, {"status": "Không thành công"}],
        ids=["hold", "card-linking", "declined"],
    )
    def test_not_spending_is_ignored(self, build, fields):
        assert _route(build(**fields)) == ([], "none")

    @pytest.mark.parametrize(
        "fields",
        [{"amount": "10 USD"}, {"status": "Đang xử lý"}, {"when": "31-02-2026 10:00:00"}, {"amount": "-22,000 VND"}],
        ids=["foreign-currency", "unknown-status", "bad-date", "negative"],
    )
    def test_unreadable_is_claimed_for_manual_entry(self, build, fields):
        assert _route(build(**fields)) == ([], "VCBParser")
