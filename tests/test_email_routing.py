"""Email routing without an AI fallback: unparsed receipts fail, unknown senders are ignored."""

from datetime import datetime, timezone

from app.models.database import EmailIngestLog
from email_worker.email_parser import route_and_parse
from email_worker.processor import process_email


def _raw(sender: str, subject: str, body: str) -> bytes:
    return (
        f"From: {sender}\r\n"
        f"To: me@example.com\r\n"
        f"Subject: {subject}\r\n"
        f"Date: Tue, 09 Jun 2026 08:39:00 +0700\r\n"
        f"Message-ID: <{abs(hash(sender + subject))}@example.com>\r\n"
        f"\r\n"
        f"{body}\r\n"
    ).encode()


def _log_row(db) -> EmailIngestLog:
    row = EmailIngestLog(
        message_id="<routing-test@example.com>", status="pending", created_at=datetime.now(timezone.utc)
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def test_unknown_sender_routes_to_none():
    parsed, name = route_and_parse("Newsletter <hello@unknown-shop.example>", "Weekly deals", "Nothing here", "")
    assert parsed == []
    assert name == "none"


def test_unknown_sender_email_is_done_with_zero(db_session):
    """Account notices and newsletters are not failures — nothing to enter."""
    row = _log_row(db_session)
    process_email(row, _raw("Newsletter <hello@unknown-shop.example>", "Weekly deals", "Nothing here"), db_session)

    db_session.refresh(row)
    assert row.status == "done"
    assert row.parser_name == "none"
    assert row.transaction_count == 0


def test_recognised_email_without_transactions_fails_for_manual_entry(db_session):
    """A receipt the parser claims but can't read is a lost transaction — surface it."""
    row = _log_row(db_session)
    process_email(row, _raw("Timo <support@timo.vn>", "Debit Transaction Notice", "Welcome to Timo!"), db_session)

    db_session.refresh(row)
    assert row.status == "failed"
    assert row.parser_name == "TimoParser"
    assert "enter it manually" in row.error_message
    assert row.processed_at is not None
