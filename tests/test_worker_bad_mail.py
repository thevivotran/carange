"""No single message may stop the import: the cursor always moves past it."""

import zlib
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy.exc import OperationalError

from app.models.database import EmailIngestLog, ImapFolderState
from email_worker import worker
from email_worker.email_parser import extract_email_parts


def _raw(message_id: bytes, date: bytes = b"Tue, 09 Jun 2026 08:39:00 +0700") -> bytes:
    return b"From: news@shop.example\r\nSubject: Hello\r\nDate: %s\r\nMessage-ID: %s\r\n\r\nNothing here\r\n" % (
        date,
        message_id,
    )


class _Mailbox:
    def __init__(self, *messages: bytes):
        self.messages = dict(enumerate(messages, start=1))

    def search(self, _criteria):
        return list(self.messages)

    def fetch(self, uids, items):
        if "HEADER" in items[0]:
            return {
                uid: {
                    b"BODY[HEADER.FIELDS (MESSAGE-ID)]": next(
                        line for line in self.messages[uid].split(b"\r\n") if line.startswith(b"Message-ID")
                    )
                    + b"\r\n\r\n"
                }
                for uid in uids
            }
        return {uid: {b"BODY[]": self.messages[uid]} for uid in uids}

    def add_flags(self, _uids, _flags):
        pass


def _last_uid(db) -> int:
    return db.query(ImapFolderState).one().last_uid


@pytest.mark.parametrize(
    "message_id",
    [
        b"<caf\xc3\xa9@example.com>",
        b"<\xff\xfe@example.com>",
        b"<" + b"a" * 600 + b"@example.com>",
        b"<" + b"a" * 20000 + b"@example.com>",
        b"<nul\x00@example.com>",
    ],
    ids=["utf8", "invalid-bytes", "over-column", "over-index", "nul"],
)
def test_unstorable_message_id_is_imported_once(db_session, message_id):
    mailbox = _Mailbox(_raw(message_id), _raw(b"<next@example.com>"))

    assert worker._sync_new_messages(mailbox, db_session, 1) == 2
    assert _last_uid(db_session) == 2
    assert {r.status for r in db_session.query(EmailIngestLog)} == {"done"}

    # A UIDVALIDITY reset re-reads the folder; the substitute ID is stable.
    assert worker._sync_new_messages(mailbox, db_session, 2) == 0


@pytest.mark.parametrize("message_id", ["<plain.id+tag@mail.example.com>", "<" + "a" * 486 + "@example.com>"])
def test_ordinary_message_id_is_stored_unchanged(db_session, message_id):
    worker._sync_new_messages(_Mailbox(_raw(message_id.encode())), db_session, 1)

    assert db_session.query(EmailIngestLog).one().message_id == message_id


def test_non_ascii_message_id_does_not_fail_parsing():
    message_id, *_ = extract_email_parts(_raw(b"<caf\xc3\xa9@example.com>"))
    assert message_id.endswith("@example.com>")


@pytest.mark.parametrize("date", [b"Tue, 09 Jun 2026 08:39:00 +9900", b"Fri, 31 Dec 9999 23:59:59 -2000"])
def test_extreme_date_header(db_session, date):
    assert worker._sync_new_messages(_Mailbox(_raw(b"<d@example.com>", date)), db_session, 1) == 1
    assert db_session.query(EmailIngestLog).one().status == "done"


def test_unexpected_error_sets_the_message_aside(db_session, monkeypatch):
    real = worker._create_log_row

    def _boom(db, message_id, raw):
        if message_id == "<bad@example.com>":
            raise ValueError("boom")
        return real(db, message_id, raw)

    monkeypatch.setattr(worker, "_create_log_row", _boom)
    mailbox = _Mailbox(_raw(b"<bad@example.com>"), _raw(b"<good@example.com>"))

    assert worker._sync_new_messages(mailbox, db_session, 1) == 1
    assert _last_uid(db_session) == 2
    bad = db_session.query(EmailIngestLog).filter_by(message_id="<bad@example.com>").one()
    assert (bad.status, bad.error_message) == ("failed", "Could not ingest: ValueError")
    assert zlib.decompress(bad.raw_email) == mailbox.messages[1]


def test_cursor_still_moves_when_the_failure_cannot_be_recorded(db_session, monkeypatch):
    def _boom(*_args):
        raise ValueError("boom")

    monkeypatch.setattr(worker, "_create_log_row", _boom)
    monkeypatch.setattr(worker, "_compress", _boom)

    worker._sync_new_messages(_Mailbox(_raw(b"<bad@example.com>")), db_session, 1)

    assert _last_uid(db_session) == 1


def test_database_outage_is_retried_not_skipped(db_session, monkeypatch):
    def _down(*_args):
        raise OperationalError("insert", {}, Exception("connection refused"))

    monkeypatch.setattr(worker, "_create_log_row", _down)

    with pytest.raises(OperationalError):
        worker._sync_new_messages(_Mailbox(_raw(b"<later@example.com>")), db_session, 1)
    assert _last_uid(db_session) == 0


def test_one_bad_retry_does_not_block_the_others(db_session, monkeypatch):
    blob = zlib.compress(_raw(b"<r@example.com>"))
    due = datetime.now(timezone.utc) - timedelta(minutes=1)
    for message_id in ("<bad@example.com>", "<good@example.com>"):
        db_session.add(
            EmailIngestLog(
                message_id=message_id, status="pending", raw_email=blob, raw_size=len(blob), retry_after=due
            )
        )
    db_session.commit()
    real = worker._process_row

    def _boom(db, row, raw):
        if row.message_id == "<bad@example.com>":
            raise ValueError("boom")
        real(db, row, raw)

    monkeypatch.setattr(worker, "_process_row", _boom)

    assert worker._process_due_retries(db_session) == 1
    statuses = {r.message_id: r.status for r in db_session.query(EmailIngestLog)}
    assert statuses == {"<bad@example.com>": "failed", "<good@example.com>": "done"}
