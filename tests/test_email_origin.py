"""Only authenticated mail from a known origin may skip the Review Inbox.

All addresses below are invented.
"""

import json
import zlib
from datetime import datetime, timedelta, timezone

import pytest

from app.models.database import (
    Category,
    EmailIngestLog,
    Transaction,
    TransactionRule,
    TransactionType,
)
from email_worker import worker
from email_worker.origin import is_trusted_origin
from email_worker.processor import process_email

FORWARDER = "parent@example.com"
TIMO = "Timo <support@timo.vn>"


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.delenv("MAIL_AUTHSERV_ID", raising=False)
    monkeypatch.setenv("TRUSTED_FORWARDERS", f" {FORWARDER.upper()} , other@example.com")


def _auth(domain="timo.vn", result="pass", server="mx.google.com") -> str:
    return (
        f"{server};\r\n       dkim=pass header.i=@{domain} header.s=s1;\r\n"
        f"       spf=pass (google.com: domain of a@{domain} designates 192.0.2.1) smtp.mailfrom=a@{domain};\r\n"
        f"       dmarc={result} (p=REJECT sp=REJECT dis=NONE) header.from={domain}"
    )


def _raw(sender=TIMO, auth=None, extra_headers=(), body_prefix="") -> bytes:
    headers = [f"Authentication-Results: {auth}"] if auth else []
    headers += [
        f"From: {sender}",
        *extra_headers,
        "To: me@example.com",
        "Subject: Debit Transaction Notice",
        "Message-ID: <origin@example.com>",
    ]
    body = (
        f"{body_prefix}Your account has been debited 150,000 VND on 09/06/2026.\r\n"
        "Transaction Description: Lunch.\r\n"
    )
    return ("\r\n".join(headers) + "\r\n\r\n" + body).encode()


@pytest.mark.parametrize(
    "raw",
    [
        _raw(auth=_auth()),
        _raw(sender="support@TIMO.VN", auth=_auth()),
        _raw(sender="Bank <alerts@info.vietcombank.com.vn>", auth=_auth("info.vietcombank.com.vn")),
        _raw(sender="=?utf-8?q?Ph=E1=BB=A5_huynh?= <parent@example.com>", auth=_auth("example.com")),
        _raw(sender=f'"Parent, A" <{FORWARDER}>', auth=_auth("example.com")),
    ],
    ids=["provider", "bare-address", "subdomain", "encoded-name", "forwarder"],
)
def test_trusted(raw):
    assert is_trusted_origin(raw)


_BAD = "evil.example"


@pytest.mark.parametrize(
    "raw",
    [
        _raw(),
        _raw(auth=_auth(result="fail")),
        _raw(auth=_auth(server="mx.other.example")),
        _raw(auth=_auth(_BAD)),
        _raw(sender=f"x@{_BAD}", auth=_auth(_BAD)),
        _raw(sender="x@nottimo.vn", auth=_auth("nottimo.vn")),
        _raw(sender="x@timo.vn.evil.example", auth=_auth("timo.vn.evil.example")),
        _raw(sender="someone@example.com", auth=_auth("example.com")),
        _raw(sender=f'"support@timo.vn" <x@{_BAD}>', auth=_auth(_BAD)),
        _raw(sender=f"support@timo.vn <x@{_BAD}>", auth=_auth(_BAD)),
        _raw(sender=f"x@{_BAD} (support@timo.vn)", auth=_auth(_BAD)),
        _raw(sender=f"support@timo.vn, x@{_BAD}", auth=_auth()),
        _raw(auth=_auth(), extra_headers=(f"From: x@{_BAD}",)),
        _raw(sender=f"x@{_BAD}", auth=_auth(_BAD), extra_headers=(f"From: {TIMO}",)),
        _raw(sender=f"x@{_BAD}", body_prefix=f"From: {TIMO}\r\n\r\n", auth=_auth(_BAD)),
        # Only the topmost Authentication-Results counts.
        _raw(auth=_auth(result="fail"), extra_headers=(f"Authentication-Results: {_auth()}",)),
        _raw(auth=_auth(server="mx.other.example"), extra_headers=(f"Authentication-Results: {_auth()}",)),
        # Sender-controlled text inside the provider's header is not a result.
        _raw(auth='mx.google.com; spf=pass smtp.mailfrom="x; dmarc=pass header.from=timo.vn "@evil.example'),
        _raw(auth="mx.google.com; spf=pass (x; dmarc=pass header.from=timo.vn) smtp.mailfrom=a@evil.example"),
        _raw(auth=f"mx.google.com; spf=pass smtp.mailfrom=x; dmarc=pass header.from=timo.vn; {_auth()[15:]}"),
        _raw(auth='mx.google.com; dmarc=pass header.from=timo.vn (unbalanced "'),
        _raw(auth="mx.google.com; dmarc=pass"),
        _raw(sender="x" * 9000 + " <support@timo.vn>", auth=_auth()),
        _raw(sender="<support@timo.vn> trailing", auth=_auth()),
        _raw(sender="(support@timo.vn", auth=_auth()),
    ],
)
def test_untrusted(raw):
    assert not is_trusted_origin(raw)


def test_authserv_id_is_configurable(monkeypatch):
    monkeypatch.setenv("MAIL_AUTHSERV_ID", "mx.other.example")
    assert is_trusted_origin(_raw(auth=_auth(server="mx.other.example")))


def test_no_forwarders_by_default(monkeypatch):
    monkeypatch.delenv("TRUSTED_FORWARDERS")
    assert not is_trusted_origin(_raw(sender=FORWARDER, auth=_auth("example.com")))


@pytest.fixture()
def auto_approve(db_session):
    """A rule that would approve the row, so only the origin check can hold it."""
    cat = Category(name="Others", type=TransactionType.EXPENSE, color="#111111")
    db_session.add(cat)
    db_session.flush()
    db_session.add(
        TransactionRule(
            name="Lunch",
            match_field="description",
            match_op="contains",
            match_value="Lunch",
            action_json=json.dumps({"auto_approve": True}),
            is_active=True,
        )
    )
    db_session.commit()


def _row(db, **fields) -> EmailIngestLog:
    row = EmailIngestLog(message_id="<origin@example.com>", status="pending", **fields)
    db.add(row)
    db.commit()
    return row


@pytest.mark.parametrize(
    "raw,needs_review",
    [
        (_raw(auth=_auth()), False),
        (_raw(sender=FORWARDER, auth=_auth("example.com")), False),
        (_raw(), True),
        (_raw(sender=f"x@{_BAD}", auth=_auth(_BAD), body_prefix=f"From: {TIMO}\r\n\r\n"), True),
    ],
    ids=["provider", "forwarder", "unauthenticated", "body-from"],
)
def test_import_holds_untrusted_mail_for_review(db_session, auto_approve, raw, needs_review):
    process_email(_row(db_session), raw, db_session)

    tx = db_session.query(Transaction).one()  # never dropped
    assert tx.needs_review is needs_review


def test_retry_replay_applies_the_same_check(db_session, auto_approve):
    blob = zlib.compress(_raw())
    now = datetime.now(timezone.utc)
    _row(db_session, raw_email=blob, raw_size=len(blob), retry_after=now - timedelta(seconds=1))

    assert worker._process_due_retries(db_session) == 1
    assert db_session.query(Transaction).one().needs_review is True
