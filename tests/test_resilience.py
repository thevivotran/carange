"""Tests for Phase 1/2 resilience additions.

Covers the new code from the Phase 1/2 resilience work:
  OCR worker — _handle_failure, _process_one, _drain_queue, _psycopg2_dsn
  Email worker — _check_email_status, _get_or_create_log_row, _reclaim_stuck_pending,
                 _touch_liveness
  Dashboard — _mv_sum, _fetch_matview_rows fallback, _schedule_matview_refresh,
              MATVIEW aggregation path via monkeypatching

Covers:
  - _mv_sum helper (pure function, no DB required)
  - email worker: _check_email_status, _get_or_create_log_row
  - email worker retry column presence on EmailIngestLog
  - Dashboard MATVIEW aggregation path via monkeypatching
"""

from datetime import date, datetime, timedelta, timezone

import pytest


from app.models.database import EmailIngestLog


# ── _mv_sum (pure function) ───────────────────────────────────────────────────

_SAMPLE_ROWS = [
    {"month": date(2026, 4, 1), "type": "income", "is_savings_related": False, "category_id": 1, "total": 10_000_000},
    {"month": date(2026, 4, 1), "type": "expense", "is_savings_related": False, "category_id": 2, "total": 3_000_000},
    {"month": date(2026, 4, 1), "type": "expense", "is_savings_related": True, "category_id": 3, "total": 2_000_000},
    {"month": date(2026, 4, 1), "type": "expense", "is_savings_related": False, "category_id": 4, "total": 1_500_000},
    {"month": date(2026, 3, 1), "type": "income", "is_savings_related": False, "category_id": 1, "total": 9_000_000},
    {"month": date(2026, 3, 1), "type": "expense", "is_savings_related": False, "category_id": 2, "total": 4_000_000},
]


def test_mv_sum_by_month_and_type():
    from app.services.dashboard_service import _mv_sum

    income = _mv_sum(_SAMPLE_ROWS, month=date(2026, 4, 1), type_val="income")
    assert income == 10_000_000


def test_mv_sum_savings_filter():
    from app.services.dashboard_service import _mv_sum

    savings = _mv_sum(_SAMPLE_ROWS, month=date(2026, 4, 1), type_val="expense", savings=True)
    assert savings == 2_000_000


def test_mv_sum_non_savings_expense():
    from app.services.dashboard_service import _mv_sum

    expense = _mv_sum(_SAMPLE_ROWS, month=date(2026, 4, 1), type_val="expense", savings=False)
    assert expense == 4_500_000


def test_mv_sum_cat_ids_filter():
    from app.services.dashboard_service import _mv_sum

    total = _mv_sum(_SAMPLE_ROWS, month=date(2026, 4, 1), type_val="expense", cat_ids={4})
    assert total == 1_500_000


def test_mv_sum_all_time():
    from app.services.dashboard_service import _mv_sum

    total_income = _mv_sum(_SAMPLE_ROWS, type_val="income", savings=False)
    assert total_income == 19_000_000


def test_mv_sum_until_month():
    from app.services.dashboard_service import _mv_sum

    # Only March rows
    total = _mv_sum(_SAMPLE_ROWS, until_month=date(2026, 3, 1), type_val="income")
    assert total == 9_000_000


def test_mv_sum_from_month():
    from app.services.dashboard_service import _mv_sum

    # Only April rows
    total = _mv_sum(_SAMPLE_ROWS, from_month=date(2026, 4, 1), type_val="expense", savings=False)
    assert total == 4_500_000


def test_mv_sum_empty_rows():
    from app.services.dashboard_service import _mv_sum

    assert _mv_sum([], type_val="income") == 0.0


# ── email worker: log row creation + raw storage ─────────────────────────────

_RAW_EMAIL = (
    b"From: Timo <support@timo.vn>\r\n"
    b"To: me@example.com\r\n"
    b"Subject: Debit Transaction Notice\r\n"
    b"Date: Tue, 09 Jun 2026 08:39:00 +0700\r\n"
    b"Message-ID: <abc123@timo.vn>\r\n"
    b"\r\n"
    b"Your Spend Account has been debited 37,000 VND on 09/06/2026 08:39.\r\n"
)


def _make_email_log(db, message_id, status, retry_count=0, retry_after=None, raw=None, created_at=None):
    from email_worker.worker import _compress

    row = EmailIngestLog(
        message_id=message_id,
        status=status,
        retry_count=retry_count,
        retry_after=retry_after,
        created_at=created_at or datetime.now(timezone.utc),
        raw_email=_compress(raw) if raw else None,
        raw_size=len(_compress(raw)) if raw else None,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def test_create_log_row_stores_metadata_and_compressed_raw(db_session):
    from email_worker.worker import _create_log_row, _decompress

    row = _create_log_row(db_session, "<abc123@timo.vn>", _RAW_EMAIL)
    assert row.status == "pending"
    assert "timo.vn" in row.sender
    assert row.subject == "Debit Transaction Notice"
    assert row.received_at is not None
    assert row.raw_size and row.raw_size > 0
    assert _decompress(row.raw_email) == _RAW_EMAIL


def test_compress_roundtrip_and_uncompressed_fallback():
    from email_worker.worker import _compress, _decompress

    assert _decompress(_compress(b"hello")) == b"hello"
    assert _decompress(b"not compressed") == b"not compressed"  # defensive path


# ── email worker: _process_row retry semantics ────────────────────────────────


def test_process_row_success_runs_pipeline(db_session, monkeypatch):
    import email_worker.processor as proc
    from email_worker.worker import _process_row

    def _ok(row, raw, db):
        row.status = "done"
        row.transaction_count = 1
        db.commit()

    monkeypatch.setattr(proc, "process_email", _ok)
    row = _make_email_log(db_session, "ok-msg", "pending", raw=_RAW_EMAIL)
    _process_row(db_session, row, _RAW_EMAIL)
    assert row.status == "done"


def test_process_row_schedules_backoff_on_error(db_session, monkeypatch):
    import email_worker.processor as proc
    from email_worker.worker import _process_row

    def _boom(row, raw, db):
        raise ValueError("parse exploded")

    monkeypatch.setattr(proc, "process_email", _boom)
    row = _make_email_log(db_session, "retry-msg", "pending", raw=_RAW_EMAIL)
    _process_row(db_session, row, _RAW_EMAIL)

    assert row.status == "pending"
    assert row.retry_count == 1
    assert row.retry_after is not None
    assert "Retry 1/" in row.error_message


def test_process_row_marks_failed_after_max_retries(db_session, monkeypatch):
    import email_worker.processor as proc
    import email_worker.worker as ew

    def _boom(row, raw, db):
        raise ValueError("still broken")

    monkeypatch.setattr(proc, "process_email", _boom)
    row = _make_email_log(db_session, "maxed-msg", "pending", retry_count=ew.MAX_EMAIL_RETRIES, raw=_RAW_EMAIL)
    ew._process_row(db_session, row, _RAW_EMAIL)

    assert row.status == "failed"
    assert "Max retries exceeded" in row.error_message
    assert row.raw_size  # raw copy kept for manual reprocessing


# ── email worker: _process_due_retries ────────────────────────────────────────


def test_due_retry_is_reprocessed_from_stored_raw(db_session, monkeypatch):
    import email_worker.processor as proc
    from email_worker.worker import _process_due_retries

    seen_raw = []

    def _ok(row, raw, db):
        seen_raw.append(raw)
        row.status = "done"
        db.commit()

    monkeypatch.setattr(proc, "process_email", _ok)
    past = datetime.now(timezone.utc) - timedelta(minutes=5)
    _make_email_log(db_session, "due-msg", "pending", retry_after=past, raw=_RAW_EMAIL)

    count = _process_due_retries(db_session)
    assert count == 1
    assert seen_raw == [_RAW_EMAIL]  # decompressed back to the original bytes


def test_future_retry_is_not_touched(db_session, monkeypatch):
    import email_worker.processor as proc
    from email_worker.worker import _process_due_retries

    monkeypatch.setattr(proc, "process_email", lambda *a: (_ for _ in ()).throw(AssertionError("must not run")))
    future = datetime.now(timezone.utc) + timedelta(hours=1)
    row = _make_email_log(db_session, "future-msg", "pending", retry_after=future, raw=_RAW_EMAIL)

    assert _process_due_retries(db_session) == 0
    assert row.status == "pending"


def test_due_retry_without_raw_marked_failed(db_session):
    from email_worker.worker import _process_due_retries

    past = datetime.now(timezone.utc) - timedelta(minutes=5)
    row = _make_email_log(db_session, "no-raw-msg", "pending", retry_after=past, raw=None)

    _process_due_retries(db_session)
    assert row.status == "failed"
    assert "No stored raw copy" in row.error_message


def test_stuck_row_with_raw_is_rescheduled_and_retried(db_session, monkeypatch):
    import email_worker.processor as proc
    from email_worker.worker import _process_due_retries

    def _ok(row, raw, db):
        row.status = "done"
        db.commit()

    monkeypatch.setattr(proc, "process_email", _ok)
    old = datetime.now(timezone.utc) - timedelta(hours=2)
    row = _make_email_log(db_session, "stuck-with-raw", "pending", raw=_RAW_EMAIL, created_at=old)

    _process_due_retries(db_session)
    assert row.status == "done"


def test_stuck_row_without_raw_marked_failed(db_session):
    from email_worker.worker import _process_due_retries

    old = datetime.now(timezone.utc) - timedelta(hours=2)
    row = _make_email_log(db_session, "stuck-no-raw", "pending", raw=None, created_at=old)

    _process_due_retries(db_session)
    assert row.status == "failed"
    assert "no raw copy" in row.error_message


# ── email worker: UID folder cursor ───────────────────────────────────────────


def test_get_folder_state_creates_and_reuses(db_session):
    from email_worker.worker import _get_folder_state

    state = _get_folder_state(db_session, "me@example.com", "INBOX")
    assert state.last_uid == 0
    state.last_uid = 42
    db_session.commit()

    again = _get_folder_state(db_session, "me@example.com", "INBOX")
    assert again.id == state.id
    assert again.last_uid == 42


def test_header_message_id_extraction():
    from email_worker.worker import _header_message_id

    item = {b"BODY[HEADER.FIELDS (MESSAGE-ID)]": b"Message-ID: <xyz@host>\r\n\r\n", b"SEQ": 1}
    assert _header_message_id(item) == "<xyz@host>"
    assert _header_message_id({b"SEQ": 1}) == ""


def test_touch_liveness(tmp_path, monkeypatch):
    import email_worker.worker as ew

    liveness_path = str(tmp_path / "liveness")
    monkeypatch.setattr(ew, "LIVENESS_FILE", liveness_path)
    ew._touch_liveness()
    assert (tmp_path / "liveness").exists()


# ── Dashboard: MATVIEW aggregation path via monkeypatching ────────────────────


def test_get_dashboard_data_uses_matview_when_available(db_session, monkeypatch):
    """Verify that get_dashboard_data reads from mv_rows when _USE_MATVIEW=True."""
    import app.services.dashboard_service as ds
    from app.models.database import Category, TransactionType

    cat = Category(name="Khác", type=TransactionType.EXPENSE, color="#aaa", is_active=True)
    db_session.add(cat)
    db_session.commit()

    monkeypatch.setattr(ds, "_USE_MATVIEW", True)
    sample_mv = [
        {
            "month": date(2026, 6, 1),
            "type": "income",
            "is_savings_related": False,
            "category_id": cat.id,
            "total": 5_000_000,
        },
        {
            "month": date(2026, 6, 1),
            "type": "expense",
            "is_savings_related": False,
            "category_id": cat.id,
            "total": 2_000_000,
        },
    ]
    monkeypatch.setattr(ds, "_fetch_matview_rows", lambda _db: sample_mv)

    result = ds.get_dashboard_data(db_session, year=2026, month=6)

    assert result["summary"]["total_income"] == 5_000_000
    assert result["summary"]["total_expense"] == 2_000_000


def _raw_with_headers(sender: bytes, subject: bytes) -> bytes:
    return b"From: " + sender + b"\r\nSubject: " + subject + b"\r\n\r\nbody\r\n"


def test_create_log_row_decodes_rfc2047_headers(db_session):
    from email.header import Header

    from email_worker.worker import _create_log_row

    sender = f"{Header('Ngân hàng Thử', 'utf-8').encode()} <alerts@bank.example>"
    subject = Header("Biên lai chuyển tiền qua tài khoản", "utf-8").encode()

    row = _create_log_row(db_session, "<enc@bank.example>", _raw_with_headers(sender.encode(), subject.encode()))

    assert row.sender == "Ngân hàng Thử <alerts@bank.example>"
    assert row.subject == "Biên lai chuyển tiền qua tài khoản"


@pytest.mark.parametrize(
    "subject,expected",
    [
        (b"=?utf-8?q?a=00b=0D=0Ac?=", "a b c"),
        (b"folded\r\n subject", "folded subject"),
        ("thô chưa mã hóa".encode(), None),
        (b"=?utf-8?b?A?=", "=?utf-8?b?A?="),
        (b"=?no-such-charset?q?x?=", "=?no-such-charset?q?x?="),
        (b"x" * 600, "x" * 500),
    ],
    ids=["control-chars", "folded", "raw-8bit", "bad-base64", "bad-charset", "too-long"],
)
def test_create_log_row_survives_odd_headers(db_session, subject, expected):
    from email_worker.worker import _create_log_row

    row = _create_log_row(db_session, "<odd@bank.example>", _raw_with_headers(b"a@bank.example", subject))

    assert row.id
    if expected is not None:
        assert row.subject == expected


def test_create_log_row_survives_non_ascii_charset_name(db_session):
    from email_worker.worker import _create_log_row

    raw = _raw_with_headers(b"a@bank.example", b"=?\xff?q?x?=")

    assert _create_log_row(db_session, "<charset@bank.example>", raw).id


def test_decode_mime_header_is_fast_on_hostile_input():
    import time

    from email_worker.email_parser import decode_mime_header

    hostile = "=?utf-8?q?" + "=0D=0A" * 50_000 + "?="

    started = time.perf_counter()
    decode_mime_header(hostile)
    decode_mime_header("\r\n" * 100_000)

    assert time.perf_counter() - started < 1
