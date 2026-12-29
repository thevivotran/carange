"""Vietcombank email parser: transfer receipts, card notifications and balance alerts.

Transfer receipts ("Biên lai chuyển tiền qua tài khoản") are bilingual tables;
as text, each field reads "<label vi> <label en> <value>", usually on separate
lines. Card notifications ("Vietcombank card transaction notification") use the
same layout. The same sender also mails consent notices and [QC]/[TB] mail, which
must not be claimed. A claimed receipt that cannot be read yields nothing, so
the processor marks it failed for manual entry.
"""

import re
import unicodedata
from datetime import date, datetime
from typing import Optional

from email_worker.parsers.base import BaseEmailParser, ParsedEmailTransaction

# Below REVIEW_THRESHOLD (0.95) so it lands in the Review Inbox, and below the
# 0.8 bulk-confirm cut-off: a transfer may be between the family's own accounts,
# so each one needs a look.
_CONFIDENCE = 0.75

# Card mail of 0 VND (a hold, e.g. a metro gate) or 1 VND (linking the card to an
# app) is not spending; the real charge arrives in its own mail.
_CARD_CHECK_MAX = 1

# Between a label and what follows: newlines, ":", "/", or the "*" that Gmail's
# plain-text rendering puts around bold text.
_SEP = r"[\s*:/]*"


def _label(vi: str, en: str) -> str:
    return rf"{vi}{_SEP}{en}{_SEP}"


class VCBParser(BaseEmailParser):
    SENDER_PATTERN = re.compile(r"vcb|vietcombank", re.IGNORECASE)
    REPLY_PREFIX = re.compile(r"^(?:\s*(?:fwd?|re)\s*:)+\s*", re.IGNORECASE)
    BULK_SUBJECT = re.compile(r"^\[(?:QC|TB)\]", re.IGNORECASE)
    ALERT_PATTERN = re.compile(r"biến động số dư|thông báo giao dịch", re.IGNORECASE)
    RECEIPT_TITLE = re.compile(r"biên\s+lai\s+chuyển\s+tiền\s+qua\s+tài\s+khoản", re.IGNORECASE)

    # Receipt fields. "Số tiền phí / Charge Amount" cannot match AMOUNT.
    AMOUNT = re.compile(_label("Số tiền", "Amount") + r"([0-9][0-9.,]*)\s*(?:VND|VNĐ|đ)", re.IGNORECASE)
    DATE = re.compile(
        _label("Ngày, giờ giao dịch", r"Trans\. Date, Time") + r"[^/]{0,40}?(\d{2})/(\d{2})/(\d{4})",
        re.IGNORECASE,
    )
    BENEFICIARY = re.compile(
        _label("Tên người hưởng", "Beneficiary Name") + r"(.*?)(?=Tên\s+ngân\s+hàng|Số\s+tiền|$)",
        re.IGNORECASE | re.DOTALL,
    )
    DETAILS = re.compile(
        _label("Nội dung chuyển tiền", "Details of Payment")
        + r"(.*?)(?=Cám\s+ơn\s+Quý\s+khách|Thank\s+you\s+for\s+banking|Tham\s+khảo\s+hướng\s+dẫn|$)",
        re.IGNORECASE | re.DOTALL,
    )

    # Card notification fields. A foreign-currency amount does not match, so that
    # mail is left for manual entry instead of being stored as VND.
    CARD_TITLE = re.compile(r"vietcombank\s+card\s+transaction\s+notification", re.IGNORECASE)
    CARD_AMOUNT = re.compile(
        _label("Số tiền", "Transaction Amount") + r"([0-9][0-9.,]*)\s*(?:VND|VNĐ|đ)", re.IGNORECASE
    )
    CARD_DATE = re.compile(
        _label("Ngày, giờ giao dịch", r"Trans\. Date, Time") + r"(\d{2})[/-](\d{2})[/-](\d{4})", re.IGNORECASE
    )
    CARD_MERCHANT = re.compile(_label("Sử dụng tại", "At") + r"(.*?)(?=Số\s+tiền|$)", re.IGNORECASE | re.DOTALL)
    CARD_STATUS = re.compile(
        _label("Tình trạng giao dịch", "Status of Transaction")
        + r"(?:(?P<ok>thành\s+công)|(?P<declined>không\s+thành\s+công|thất\s+bại))",
        re.IGNORECASE,
    )
    DEBIT_ACCOUNT = re.compile(_label("Tài khoản trích nợ", "Debit Account"), re.IGNORECASE)

    # Balance-change alerts
    AMOUNT_DEBIT = re.compile(r"(?:số tiền|amount|chi|ghi nợ)[:\s]+([0-9.,]+)\s*(?:VND|đ|VNĐ)", re.IGNORECASE)
    AMOUNT_CREDIT = re.compile(r"(?:ghi có|nhận)[:\s]+([0-9.,]+)\s*(?:VND|đ|VNĐ)", re.IGNORECASE)
    DATE_PATTERN = re.compile(r"(\d{2})[/-](\d{2})[/-](\d{4})")
    DESC_PATTERN = re.compile(r"(?:nội dung|mô tả|description)[:\s]+(.+?)(?:\n|$)", re.IGNORECASE)

    def can_parse(self, sender: str, subject: str, body_text: str) -> bool:
        subject, body_text = self._normalise(subject), self._normalise(body_text)
        subject = self.REPLY_PREFIX.sub("", subject)
        if self.BULK_SUBJECT.search(subject):
            return False
        if self._is_card(subject, body_text):
            return not self._is_card_without_spending(body_text)
        from_vcb = bool(self.SENDER_PATTERN.search(sender))
        if self._is_receipt(subject, body_text):
            # A manual forward may not reveal the original sender; the body still names the bank.
            return from_vcb or "vietcombank" in body_text.lower()
        if not from_vcb:
            return False
        # Any other "Biên lai" from VCB is claimed too, so it is not dropped silently.
        return "biên lai" in subject.lower() or bool(
            self.ALERT_PATTERN.search(subject) or self.ALERT_PATTERN.search(body_text)
        )

    def parse(self, sender: str, subject: str, body_text: str, body_html: str) -> list[ParsedEmailTransaction]:
        subject, body_text = self._normalise(subject), self._normalise(body_text)
        if self._is_receipt(subject, body_text):
            # No fallback to the alert patterns: they could pick up a fee line.
            return self._parse_receipt(body_text)
        if self._is_card(subject, body_text):
            return self._parse_card(body_text)
        return self._parse_alert(subject, body_text)

    def _is_receipt(self, subject: str, body_text: str) -> bool:
        return bool(self.RECEIPT_TITLE.search(subject) or self.RECEIPT_TITLE.search(body_text))

    def _is_card(self, subject: str, body_text: str) -> bool:
        return bool(self.CARD_TITLE.search(subject) or self.CARD_TITLE.search(body_text))

    def _card_amount(self, text: str) -> Optional[float]:
        m = self.CARD_AMOUNT.search(text)
        return self._clean_amount(m.group(1)) if m else None

    def _is_card_without_spending(self, text: str) -> bool:
        status = self.CARD_STATUS.search(text)
        if status and status.group("declined"):
            return True
        amount = self._card_amount(text)
        return amount is not None and amount <= _CARD_CHECK_MAX

    def _parse_card(self, text: str) -> list[ParsedEmailTransaction]:
        status = self.CARD_STATUS.search(text)
        amount = self._card_amount(text)
        tx_date = self._to_date(self.CARD_DATE.search(text))
        if not (status and status.group("ok")) or not amount or not tx_date:
            return []
        merchant = self._field(self.CARD_MERCHANT, text) or "Vietcombank – thanh toán thẻ"
        tx = self._transaction(tx_date, amount, "expense", merchant)
        tx.payment_method = "debit_card" if self.DEBIT_ACCOUNT.search(text) else "credit_card"
        return [tx]

    def _parse_receipt(self, text: str) -> list[ParsedEmailTransaction]:
        amount_m = self.AMOUNT.search(text)
        amount = self._clean_amount(amount_m.group(1)) if amount_m else None
        tx_date = self._to_date(self.DATE.search(text))
        if not amount or not tx_date:
            return []
        return [self._transaction(tx_date, amount, "expense", self._describe(text))]

    def _parse_alert(self, subject: str, text: str) -> list[ParsedEmailTransaction]:
        results = []
        for pattern, tx_type in ((self.AMOUNT_DEBIT, "expense"), (self.AMOUNT_CREDIT, "income")):
            m = pattern.search(text)
            amount = self._clean_amount(m.group(1)) if m else None
            if not amount:
                continue
            tx_date = self._to_date(self.DATE_PATTERN.search(text)) or datetime.now().date()
            desc_m = self.DESC_PATTERN.search(text)
            desc = desc_m.group(1).strip() if desc_m else subject
            results.append(self._transaction(tx_date, amount, tx_type, desc))
        return results

    def _describe(self, text: str) -> str:
        """ "<beneficiary> – <payment details>", without repeating the name."""
        name = self._field(self.BENEFICIARY, text)
        details = self._field(self.DETAILS, text)
        if name and details:
            leading = re.match(rf"{re.escape(name)}(?!\w)", details, re.IGNORECASE)
            if leading:
                details = details[leading.end() :].strip(" -–:,.")
            elif re.search(rf"(?<!\w){re.escape(name)}(?!\w)", details, re.IGNORECASE):
                return details
        return " – ".join(part for part in (name, details) if part) or "Vietcombank – chuyển tiền"

    @staticmethod
    def _field(pattern: re.Pattern, text: str) -> str:
        m = pattern.search(text)
        # The length cap guards against a layout change that loses the end marker.
        return " ".join(m.group(1).split()).strip(" *")[:200] if m else ""

    @staticmethod
    def _normalise(text: str) -> str:
        return unicodedata.normalize("NFC", text)

    @staticmethod
    def _to_date(m: Optional[re.Match]) -> Optional[date]:
        if not m:
            return None
        try:
            return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        except ValueError:
            return None

    @staticmethod
    def _transaction(tx_date: date, amount: float, tx_type: str, description: str) -> ParsedEmailTransaction:
        return ParsedEmailTransaction(
            date=tx_date,
            amount=amount,
            tx_type=tx_type,
            description=description,
            confidence=_CONFIDENCE,
            category_hint="Others",
        )
