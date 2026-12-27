"""Split GrabFood receipts into family orders and personal orders.

An order paid with a family card is imported like any other transaction. Every
other food order is held for review and assigned to the owner of the Grab account
that received the receipt. The feature is off until GRAB_FAMILY_CARDS is set.

  GRAB_FAMILY_CARDS    comma-separated last 4 digits, e.g. "1234"
  GRAB_ACCOUNT_OWNERS  comma-separated address=profile name pairs,
                       e.g. "alice@example.com=Alice,bob@example.com=Bob"
"""

import email
import logging
import os
import re
from typing import Optional

from sqlalchemy.orm import Session

from app.models.database import User
from app.services.ingest_service import IngestItem
from email_worker.parsers.base import ParsedEmailTransaction

log = logging.getLogger("email_worker.grab_split")

# Most reliable first. Gmail auto-forwarding keeps the Grab account address in To;
# a manual forward only has it in From.
_HEADER_TIERS = (("To",), ("X-Forwarded-For", "Delivered-To"), ("From",))

# The sender controls header size and count. Splitting (not an address regex) keeps this linear.
_MAX_HEADER_CHARS = 4000
_MAX_HEADERS = 10
_ADDRESS_SEPARATORS = re.compile(r"[\s,;:<>()\[\]\"']+")


def load_config() -> tuple[set[str], dict[str, str]]:
    """Return (family card last-4s, {lower-cased address: profile name})."""
    cards: set[str] = set()
    for entry in os.getenv("GRAB_FAMILY_CARDS", "").split(","):
        entry = entry.strip()
        if re.fullmatch(r"[0-9]{4}", entry):
            cards.add(entry)
        elif entry:
            # The value is not logged: it may be a full card number.
            log.warning("Ignoring a GRAB_FAMILY_CARDS entry that is not exactly 4 digits")

    owners: dict[str, str] = {}
    for entry in os.getenv("GRAB_ACCOUNT_OWNERS", "").split(","):
        address, _, name = entry.partition("=")
        address, name = address.strip().lower(), name.strip()
        if "@" in address and name:
            owners[address] = name
        elif entry.strip():
            log.warning("Ignoring a GRAB_ACCOUNT_OWNERS entry that is not address=name")
    return cards, owners


def account_owner(raw_message: bytes, owners: dict[str, str]) -> Optional[str]:
    """Profile name of the Grab account that received the receipt, or None if unsure."""
    msg = email.message_from_bytes(raw_message)
    for tier in _HEADER_TIERS:
        found: set[str] = set()
        for header in tier:
            for value in msg.get_all(header, [])[:_MAX_HEADERS]:
                tokens = _ADDRESS_SEPARATORS.split(str(value)[:_MAX_HEADER_CHARS].lower())
                found.update(owners[t] for t in tokens if t in owners)
        if found:
            return found.pop() if len(found) == 1 else None
    return None


def to_ingest_items(parsed: list[ParsedEmailTransaction], raw_message: bytes, db: Session) -> list[IngestItem]:
    """Convert parser results to ingest items, marking personal GrabFood orders."""
    items = []
    for p in parsed:
        item = IngestItem(
            date=p.date,
            amount=p.amount,
            tx_type=p.tx_type,
            description=p.description,
            confidence=p.confidence,
            category_hint=p.category_hint,
            payment_method=p.payment_method,
        )
        if p.is_food_order:
            _mark_if_personal(item, p.card_last4, raw_message, db)
        items.append(item)
    return items


def _mark_if_personal(item: IngestItem, card_last4: Optional[str], raw_message: bytes, db: Session) -> None:
    cards, owners = load_config()
    if not cards or card_last4 in cards:
        return

    item.force_review = True
    name = account_owner(raw_message, owners)
    if name is None:
        log.warning("Personal GrabFood order: account owner unknown, leaving spender empty")
        return
    user = db.query(User).filter(User.name == name).first()
    if user is None:
        log.warning("Personal GrabFood order: no user row for the configured owner, leaving spender empty")
        return
    item.spender_user_id = user.id
