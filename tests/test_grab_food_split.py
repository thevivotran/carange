"""GrabFood receipts split into family orders and personal orders.

All names, addresses and card digits below are invented.
"""

import json
import unicodedata
from datetime import date, datetime, timezone
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

import pytest

from app.models.database import (
    Category,
    EmailIngestLog,
    NotificationEvent,
    Transaction,
    TransactionRule,
    TransactionType,
    User,
)
from email_worker.email_parser import extract_email_parts, route_and_parse
from email_worker.grab_split import account_owner, load_config
from email_worker.processor import process_email

ALICE = "alice@example.com"
BOB = "bob@example.com"
SHARED = "shared@example.com"
GRAB = "Grab <no-reply@grab.com>"

_VISA_FAMILY = "Visa &nbsp;&nbsp;1234"
_VISA_OTHER = "Visa &nbsp;&nbsp;9999"


@pytest.fixture(autouse=True)
def _config(monkeypatch):
    monkeypatch.setenv("GRAB_FAMILY_CARDS", "1234")
    monkeypatch.setenv("GRAB_ACCOUNT_OWNERS", f"{ALICE}=Alice Nguyen,{BOB}=Bob")


@pytest.fixture()
def household(db_session):
    """Two profiles, the food category and the production-like auto-approve rule."""
    alice = User(name="Alice Nguyen")
    bob = User(name="Bob")
    food = Category(name="Ăn uống", type=TransactionType.EXPENSE, color="#111111")
    ruled = Category(name="Delivery", type=TransactionType.EXPENSE, color="#222222")
    db_session.add_all([alice, bob, food, ruled])
    db_session.flush()
    db_session.add(
        TransactionRule(
            name="Grab Food",
            match_field="description",
            match_op="contains",
            match_value="Grab Food",
            action_json=json.dumps({"set_category_id": ruled.id, "auto_approve": True}),
            is_active=True,
        )
    )
    db_session.commit()
    return {"alice": alice, "bob": bob, "ruled": ruled}


def _payment(method: str) -> str:
    return f'Bạn trả bằng:<br> <span style="color:#000">{method}</span>'


def _food_html(payment: str, restaurant: str = "Quán Ví Dụ", total: str = "218200") -> str:
    return (
        "<html><body><p>Chúc bạn ngon miệng!</p><p>Hồ sơ</p><p>PERSONAL</p>"
        f"<p>Tổng cộng</p><p>{total}₫</p><p>17 May 26 18:19</p><p>Đặt từ {restaurant}</p>"
        f"<p>HÓA ĐƠN CỦA BẠN</p><p>{payment}</p>"
        "<p>Chi tiết</p><p>Số lượng: 1</p></body></html>"
    )


def _raw(html: str, to=ALICE, sender=GRAB, extra: list[tuple[str, str]] | None = None) -> bytes:
    msg = MIMEMultipart("alternative")
    msg["Authentication-Results"] = "mx.google.com; dmarc=pass (p=REJECT) header.from=grab.com"
    msg["From"] = sender
    if to is not None:
        msg["To"] = to
    for name, value in extra or []:
        msg[name] = value
    msg["Subject"] = "Your Grab E-Receipt"
    msg.attach(MIMEText(html, "html", "utf-8"))
    return msg.as_bytes()


def _ingest(db, raw: bytes, key: str = "1") -> Transaction:
    row = EmailIngestLog(message_id=f"<{key}@example.com>", status="pending", created_at=datetime.now(timezone.utc))
    db.add(row)
    db.commit()
    process_email(row, raw, db)
    return db.query(Transaction).filter(Transaction.email_ingest_log_id == row.id).one()


def _parse(html: str):
    _, sender, subject, body_text, body_html = extract_email_parts(_raw(html))
    results, _ = route_and_parse(sender, subject, body_text, body_html)
    return results[0]


# ── Card extraction ───────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "payment,expected",
    [
        (_payment(_VISA_FAMILY), "1234"),
        (_payment("MasterCard 1234"), "1234"),
        (_payment("Visa</span><br><span>1234"), "1234"),
        (_payment("•••• 1234"), "1234"),
        ("Thanh toán bằng Visa 1234", "1234"),
        ("Thanh toán bởi<br>Visa 1234", "1234"),
        ("Paid by<br>Visa 1234", "1234"),
        (_payment("Tiền mặt"), None),
        (_payment("MoMo"), None),
        (_payment("Mọi người tự thanh toán phần của mình"), None),
        ("", None),
        # The card must come from the payment section, not from anywhere after it.
        (_payment("Tiền mặt") + "<p>Chi tiết</p><p>Visa 1234</p>", None),
        ("<p>Visa 1234</p>", None),
    ],
)
def test_card_read_from_payment_section_only(payment, expected):
    assert _parse(_food_html(payment)).card_last4 == expected


# ── Family vs personal ────────────────────────────────────────────────────────


@pytest.mark.parametrize("account", [ALICE, BOB])
def test_family_card_on_either_account_is_family(db_session, household, account):
    tx = _ingest(db_session, _raw(_food_html(_payment(_VISA_FAMILY)), to=account))
    assert tx.needs_review is False
    assert tx.spender_user_id is None
    assert tx.category_id == household["ruled"].id


@pytest.mark.parametrize(
    "payment",
    [
        _payment(_VISA_OTHER),
        _payment("Tiền mặt"),
        _payment("MoMo"),
        _payment("Mọi người tự thanh toán phần của mình"),
        # The group-order text may replace the label.
        "Mọi người tự thanh toán phần của mình",
        "Mọi người tự thanh toán<br>phần của&nbsp;mình",
        unicodedata.normalize("NFD", "Mọi người tự thanh toán phần của mình"),
        # A label without a readable method: the template may have changed.
        _payment(""),
        "Bạn trả&nbsp;bằng:",
        "Bạn trả<br>bằng:",
        unicodedata.normalize("NFD", _payment("")),
    ],
    ids=[
        "other-card",
        "cash",
        "momo",
        "group-order",
        "group-order-no-label",
        "group-order-split",
        "group-order-decomposed",
        "empty-method",
        "label-nbsp",
        "label-split",
        "label-decomposed",
    ],
)
def test_personal_order_beats_auto_approve_rule(db_session, household, payment):
    tx = _ingest(db_session, _raw(_food_html(payment), to=BOB))
    assert tx.needs_review is True
    assert tx.spender_user_id == household["bob"].id
    # The rule's category still applies.
    assert tx.category_id == household["ruled"].id


@pytest.mark.parametrize("account", [ALICE, BOB])
def test_receipt_without_payment_section_is_family(db_session, household, account):
    """Supermarket and fruit-shop receipts show no payment method at all."""
    tx = _ingest(db_session, _raw(_food_html(""), to=account))
    assert tx.needs_review is False
    assert tx.spender_user_id is None
    assert tx.category_id == household["ruled"].id


@pytest.mark.parametrize(
    "restaurant,total",
    [("Bún 1234", "218200"), ("Phở Visa 1234", "1234")],
)
def test_family_digits_elsewhere_in_body_stay_personal(db_session, household, restaurant, total):
    html = _food_html(_payment(_VISA_OTHER), restaurant=restaurant, total=total)
    tx = _ingest(db_session, _raw(html))
    assert tx.needs_review is True
    assert tx.spender_user_id == household["alice"].id


def test_unknown_account_is_flagged_without_guessing(db_session, household, caplog):
    tx = _ingest(db_session, _raw(_food_html(_payment(_VISA_OTHER)), to=SHARED))
    assert tx.needs_review is True
    assert tx.spender_user_id is None
    assert "owner" in caplog.text


def test_owner_without_user_row_is_flagged_without_guessing(db_session, household, monkeypatch, caplog):
    monkeypatch.setenv("GRAB_ACCOUNT_OWNERS", f"{ALICE}=Nobody")
    tx = _ingest(db_session, _raw(_food_html(_payment(_VISA_OTHER))))
    assert tx.needs_review is True
    assert tx.spender_user_id is None
    assert "no user row" in caplog.text


@pytest.mark.parametrize("cards", [None, "", "  ", "abcd,12"])
def test_feature_off_without_family_cards(db_session, household, monkeypatch, cards):
    if cards is None:
        monkeypatch.delenv("GRAB_FAMILY_CARDS")
    else:
        monkeypatch.setenv("GRAB_FAMILY_CARDS", cards)
    tx = _ingest(db_session, _raw(_food_html(_payment(_VISA_OTHER))))
    assert tx.needs_review is False
    assert tx.spender_user_id is None


def test_malformed_config_entries_are_skipped_with_warning(monkeypatch, caplog):
    monkeypatch.setenv("GRAB_FAMILY_CARDS", "1234, 12, abcd, 5678,")
    monkeypatch.setenv("GRAB_ACCOUNT_OWNERS", f"{ALICE.upper()} = Alice Nguyen ,nonsense,{BOB}=,=Bob")
    cards, owners = load_config()
    assert cards == {"1234", "5678"}
    assert owners == {ALICE: "Alice Nguyen"}
    assert "Ignoring" in caplog.text


def test_rides_are_unaffected(db_session, household):
    db_session.add(Category(name="Di chuyển", type=TransactionType.EXPENSE, color="#333333"))
    db_session.commit()
    html = (
        "<html><body><p>Hy vọng bạn đã có một chuyến đi vui vẻ</p><p>Hồ sơ</p><p>PERSONAL</p>"
        "<p>Ngày đi 25 May 2026</p><p>Tổng đã thanh toán</p><p>61.000 ₫</p>"
        f"<p>Thanh toán bằng</p><p>{_VISA_OTHER}</p></body></html>"
    )
    tx = _ingest(db_session, _raw(html))
    assert tx.spender_user_id is None
    assert tx.needs_review is True  # 0.90 confidence is below the review threshold, as before


# ── Account owner from headers ────────────────────────────────────────────────

_OWNERS = {ALICE: "Alice Nguyen", BOB: "Bob"}


@pytest.mark.parametrize(
    "kwargs,expected",
    [
        ({"to": ALICE}, "Alice Nguyen"),
        ({"to": f"Bob B <{BOB.upper()}>"}, "Bob"),
        # Auto-forward: To keeps the Grab account address.
        ({"to": ALICE, "extra": [("Delivered-To", SHARED), ("Delivered-To", ALICE)]}, "Alice Nguyen"),
        # To says nothing useful: forwarding headers next.
        ({"to": SHARED, "extra": [("X-Forwarded-For", f"{BOB} {SHARED}")]}, "Bob"),
        ({"to": None, "extra": [("Delivered-To", SHARED), ("Delivered-To", BOB)]}, "Bob"),
        # Manual forward: only From names the account.
        ({"to": SHARED, "sender": f"Alice <{ALICE}>"}, "Alice Nguyen"),
        # To outranks From.
        ({"to": BOB, "sender": ALICE}, "Bob"),
        # Two owners at the same level: do not guess.
        ({"to": f"{ALICE}, {BOB}"}, None),
        ({"to": SHARED}, None),
        ({"to": "malice@example.com"}, None),
    ],
)
def test_account_owner(kwargs, expected):
    assert account_owner(_raw("<p>x</p>", **kwargs), _OWNERS) == expected


def test_account_owner_stays_fast_on_hostile_headers():
    raw = b"".join([b"To: " + b"a" * 200_000 + b"\r\n"] * 20) + b"Delivered-To: " + BOB.encode() + b"\r\n\r\nx"
    started = datetime.now()
    assert account_owner(raw, _OWNERS) == "Bob"
    assert (datetime.now() - started).total_seconds() < 2


def test_manual_forward_end_to_end(db_session, household):
    """Forwarded by hand from the owner to the shared mailbox."""
    forwarded = (
        "<html><body><p>---------- Forwarded message ---------</p>"
        "<p>From: Grab &lt;no-reply@grab.com&gt;</p>" + _food_html(_payment(_VISA_OTHER)) + "</body></html>"
    )
    tx = _ingest(db_session, _raw(forwarded, to=SHARED, sender=f"Alice <{ALICE}>"))
    assert tx.needs_review is True
    assert tx.spender_user_id == household["alice"].id
    assert tx.date == date(2026, 5, 17)


# ── Seeing and keeping the spender ────────────────────────────────────────────


def _personal(db) -> Transaction:
    return _ingest(db, _raw(_food_html(_payment(_VISA_OTHER)), to=BOB))


def test_review_inbox_and_list_show_spender(client, db_session, household):
    _personal(db_session)
    for url in ("/fragments/review/list", "/fragments/transactions/list?needs_review=true"):
        html = client.get(url).text
        assert 'data-testid="spender-badge"' in html, url


def test_approving_and_editing_keep_spender(client, db_session, household):
    tx = _personal(db_session)
    bob_id = household["bob"].id

    assert client.post(f"/api/review/{tx.id}/approve", json={"description": "Lunch"}).status_code == 200
    db_session.refresh(tx)
    assert (tx.needs_review, tx.spender_user_id) == (False, bob_id)

    assert client.put(f"/api/transactions/{tx.id}", json={"needs_review": False}).status_code == 200
    assert client.get(f"/api/transactions/{tx.id}").json()["spender_user_id"] == bob_id


def test_notification_carries_spender_name(db_session, household):
    _personal(db_session)
    event = db_session.query(NotificationEvent).filter(NotificationEvent.event_type == "tx_ingested").one()
    assert event.payload["spender"] == "Bob"


@pytest.mark.parametrize("spender,shown", [("<Bob>", True), (None, False)])
def test_telegram_card_shows_spender(spender, shown):
    from notify_worker.worker import _build_message

    payload = {
        "tx_id": 1,
        "amount": "1000",
        "tx_type": "income",
        "source": "email",
        "cat_name": "Food",
        "description": "Grab Food",
        "needs_review": True,
        "spender": spender,
    }
    event = NotificationEvent(event_type="tx_ingested", payload=payload)
    text, _ = _build_message(event, {"app_url": "http://app.example.com"}, None)
    assert ("&lt;Bob&gt;" in text) is shown
    assert ("👤" in text) is shown
