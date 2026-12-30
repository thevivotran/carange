"""Advance flag on mail a household member forwarded by hand.

All names and addresses below are invented.
"""

from datetime import date, datetime, timezone

import pytest

from app.models.database import Category, EmailIngestLog, NotificationEvent, Transaction, TransactionType
from email_worker.processor import process_email

ALICE = "alice@example.com"
BOB = "bob@example.com"
DEBIT = "Your account has been debited 150,000 VND on 09/06/2026.\r\nTransaction Description: Lunch.\r\n"
CREDIT = "Your account has been credited 150,000 VND on 09/06/2026.\r\nTransaction Description: Refund.\r\n"
RECEIPTS = {
    "grab.com": "Chúc bạn ngon miệng!\nHồ sơ\nPERSONAL\nTổng cộng\n218200₫\n17 May 26 18:19\nĐặt từ Quán Ví Dụ\n",
    "shopee.vn": "Shopee\nMã đơn hàng: #260530EXAMPLE1\nTổng thanh toán: ₫76,400\n30 Th05 2026 20:33:37\n",
    "payoo.com.vn": "Payoo\nTổng thanh toán (VND) 39.200\n25/05/2026 08:38:34\n",
}


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    for name in ("MAIL_AUTHSERV_ID", "FORWARDER_SPENDERS", "GRAB_FAMILY_CARDS", "GRAB_ACCOUNT_OWNERS"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("TRUSTED_FORWARDERS", f"{ALICE},{BOB}")
    monkeypatch.setenv("ADVANCE_FORWARDERS", f" {ALICE.upper()} , carol@example.com,")


@pytest.fixture(autouse=True)
def categories(db_session):
    expense = Category(name="Ăn uống", type=TransactionType.EXPENSE, color="#111111")
    income = Category(name="Thu nhập", type=TransactionType.INCOME, color="#222222")
    db_session.add_all([expense, income])
    db_session.commit()
    return {"expense": expense.id, "income": income.id}


def _process(
    db, sender, to="shared@example.com", dmarc="pass", body=DEBIT, subject="Fwd: Debit Transaction Notice"
) -> list[Transaction]:
    domain = sender.rpartition("@")[2].rstrip(">").lower()
    raw = (
        f"Authentication-Results: mx.google.com; dmarc={dmarc} header.from={domain}\r\n"
        f"From: {sender}\r\nTo: {to}\r\nSubject: {subject}\r\n"
        f"Content-Type: text/plain; charset=utf-8\r\nContent-Transfer-Encoding: 8bit\r\n\r\n{body}"
    ).encode()
    row = EmailIngestLog(message_id="<1@example.com>", status="pending", created_at=datetime.now(timezone.utc))
    db.add(row)
    db.commit()
    process_email(row, raw, db)
    return db.query(Transaction).filter(Transaction.email_ingest_log_id == row.id).all()


def _ingest(db, sender, **kwargs) -> Transaction:
    (tx,) = _process(db, sender, **kwargs)
    return tx


def _events(db) -> list[NotificationEvent]:
    return db.query(NotificationEvent).all()


@pytest.mark.parametrize("sender", [ALICE, f"Alice <{ALICE.upper()}>"])
def test_listed_forwarder_makes_an_unsettled_advance(db_session, sender):
    tx = _ingest(db_session, sender)
    assert (tx.type, tx.is_advance, tx.advance_settled) == (TransactionType.EXPENSE, True, False)


def test_unlisted_forwarder_is_not_an_advance(db_session):
    assert _ingest(db_session, BOB).is_advance is False


@pytest.mark.parametrize("provider", RECEIPTS)
def test_only_the_hand_forward_of_a_receipt_is_an_advance(db_session, provider):
    """Gmail auto-forwarding keeps the provider in From and the member in To."""
    receipt = {"body": RECEIPTS[provider], "subject": "Receipt"}
    auto = _ingest(db_session, f"Provider <no-reply@{provider}>", to=ALICE, **receipt)
    assert auto.is_advance is False

    db_session.query(Transaction).delete()
    db_session.query(EmailIngestLog).delete()
    db_session.commit()
    assert _ingest(db_session, ALICE, **receipt).is_advance is True


def test_income_is_not_an_advance(db_session):
    tx = _ingest(db_session, ALICE, body=CREDIT)
    assert (tx.type, tx.is_advance) == (TransactionType.INCOME, False)


@pytest.mark.parametrize("dmarc", ["fail", "none"])
def test_unauthenticated_sender_is_not_an_advance(db_session, dmarc):
    tx = _ingest(db_session, ALICE, dmarc=dmarc)
    assert (tx.is_advance, tx.needs_review) == (False, True)


@pytest.mark.parametrize("value", [None, "", " , "])
def test_off_by_default_and_separate_from_the_spender_list(db_session, monkeypatch, value):
    monkeypatch.setenv("FORWARDER_SPENDERS", f"{ALICE}=Alice")
    if value is None:
        monkeypatch.delenv("ADVANCE_FORWARDERS")
    else:
        monkeypatch.setenv("ADVANCE_FORWARDERS", value)
    assert _ingest(db_session, ALICE).is_advance is False


def test_existing_transaction_is_untouched(db_session, categories):
    """A forward of something already recorded is a duplicate, not an update."""
    existing = Transaction(
        date=date(2026, 6, 9), amount=150000, type=TransactionType.EXPENSE, category_id=categories["expense"]
    )
    db_session.add(existing)
    db_session.commit()
    assert _process(db_session, ALICE) == []
    db_session.refresh(existing)
    assert existing.is_advance is False
    assert _events(db_session) == []


def test_import_queues_one_message_that_shows_the_advance(db_session):
    from notify_worker.worker import _build_message

    _ingest(db_session, ALICE)
    (event,) = _events(db_session)
    assert event.event_type == "tx_ingested"
    assert event.payload["is_advance"] is True
    text, _ = _build_message(event, {"app_url": "http://app.example.com"}, None)
    assert "Personal advance" in text


@pytest.mark.parametrize("needs_review", [True, False])
@pytest.mark.parametrize("extra,shown", [({"is_advance": True}, True), ({"is_advance": False}, False), ({}, False)])
def test_card_shows_advance_only_when_set(needs_review, extra, shown):
    """The key is missing on events queued before the upgrade."""
    from notify_worker.worker import _build_message

    payload = {
        "tx_id": 1,
        "amount": "1000",
        "tx_type": "expense",
        "source": "email",
        "cat_name": "Food",
        "description": "Lunch",
        "needs_review": needs_review,
        **extra,
    }
    event = NotificationEvent(event_type="tx_ingested", payload=payload)
    text, _ = _build_message(event, {"app_url": "http://app.example.com"}, None)
    assert ("Personal advance" in text) is shown


def test_advance_can_be_unticked_in_the_app(client, db_session):
    tx = _ingest(db_session, ALICE)
    assert client.put(f"/api/transactions/{tx.id}", json={"is_advance": False}).status_code == 200
    assert client.get(f"/api/transactions/{tx.id}").json()["is_advance"] is False
    assert [e.event_type for e in _events(db_session)] == ["tx_ingested"]
