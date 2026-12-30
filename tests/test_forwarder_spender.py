"""Spender on mail a household member forwarded by hand.

All names and addresses below are invented.
"""

from datetime import datetime, timezone

import pytest

from app.models.database import Category, EmailIngestLog, Transaction, TransactionType, User
from email_worker.processor import process_email

ALICE = "alice@example.com"
BOB = "bob@example.com"
TIMO = "support@timo.vn"
DEBIT = "Your account has been debited 150,000 VND on 09/06/2026.\r\nTransaction Description: Lunch.\r\n"


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.delenv("MAIL_AUTHSERV_ID", raising=False)
    monkeypatch.setenv("TRUSTED_FORWARDERS", f"{ALICE},{BOB}")
    monkeypatch.setenv("FORWARDER_SPENDERS", f"{ALICE.upper()} = Alice Nguyen")
    monkeypatch.setenv("GRAB_FAMILY_CARDS", "1234")
    monkeypatch.setenv("GRAB_ACCOUNT_OWNERS", f"{ALICE}=Alice Nguyen,{BOB}=Bob")


@pytest.fixture()
def users(db_session):
    alice, bob = User(name="Alice Nguyen"), User(name="Bob")
    category = Category(name="Ăn uống", type=TransactionType.EXPENSE, color="#111111")
    db_session.add_all([alice, bob, category])
    db_session.commit()
    return {"alice": alice.id, "bob": bob.id}


def _ingest(db, sender, to="shared@example.com", dmarc="pass", body=DEBIT, subtype="plain") -> Transaction:
    domain = sender.rpartition("@")[2].rstrip(">").lower()
    raw = (
        f"Authentication-Results: mx.google.com; dmarc={dmarc} header.from={domain}\r\n"
        f"From: {sender}\r\nTo: {to}\r\nSubject: Fwd: Debit Transaction Notice\r\n"
        f"Content-Type: text/{subtype}; charset=utf-8\r\nContent-Transfer-Encoding: 8bit\r\n\r\n{body}"
    ).encode()
    row = EmailIngestLog(message_id="<1@example.com>", status="pending", created_at=datetime.now(timezone.utc))
    db.add(row)
    db.commit()
    process_email(row, raw, db)
    return db.query(Transaction).filter(Transaction.email_ingest_log_id == row.id).one()


@pytest.mark.parametrize("sender", [ALICE, f"Alice <{ALICE}>", f"=?UTF-8?B?QWxpY2U=?= <{ALICE.upper()}>"])
def test_listed_forwarder_is_the_spender(db_session, users, sender):
    assert _ingest(db_session, sender).spender_user_id == users["alice"]


def test_unlisted_forwarder_stays_blank(db_session, users):
    assert _ingest(db_session, BOB).spender_user_id is None


def test_auto_forwarded_mail_stays_blank(db_session, users):
    """Gmail auto-forwarding keeps the provider in From and the member in To."""
    assert _ingest(db_session, f"Timo <{TIMO}>", to=ALICE).spender_user_id is None


def test_unauthenticated_sender_stays_blank(db_session, users):
    tx = _ingest(db_session, ALICE, dmarc="fail")
    assert tx.spender_user_id is None
    assert tx.needs_review is True


def test_off_when_not_configured(db_session, users, monkeypatch):
    monkeypatch.delenv("FORWARDER_SPENDERS")
    assert _ingest(db_session, ALICE).spender_user_id is None


def test_missing_profile_stays_blank(db_session, users, monkeypatch, caplog):
    monkeypatch.setenv("FORWARDER_SPENDERS", f"{ALICE}=Nobody")
    assert _ingest(db_session, ALICE).spender_user_id is None
    assert "no user row" in caplog.text


def test_grab_split_spender_is_kept(db_session, users):
    """The Grab account in To outranks the person who forwarded the receipt."""
    receipt = (
        "<html><body><p>From: Grab &lt;no-reply@grab.com&gt;</p><p>Your Grab E-Receipt</p>"
        "<p>Chúc bạn ngon miệng!</p><p>Hồ sơ</p><p>PERSONAL</p><p>Tổng cộng</p><p>218200₫</p><p>17 May 26 18:19</p>"
        "<p>Đặt từ Quán Ví Dụ</p><p>Bạn trả bằng:</p><p>Visa 9999</p><p>Chi tiết</p></body></html>"
    )
    tx = _ingest(db_session, ALICE, to=BOB, body=receipt, subtype="html")
    assert tx.spender_user_id == users["bob"]
