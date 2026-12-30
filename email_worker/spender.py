"""Set the spender on mail a household member forwarded by hand.

A hand-forwarded message has the member's own address in From. Auto-forwarded
receipts keep the merchant's address there, so they are not affected. A spender
that is already set (see grab_split) is kept.

  FORWARDER_SPENDERS  comma-separated address=profile name pairs,
                      e.g. "alice@example.com=Alice". Unlisted addresses stay blank.
"""

import logging
import os

from sqlalchemy.orm import Session

from app.models.database import User
from app.services.ingest_service import IngestItem
from email_worker.origin import verified_sender

log = logging.getLogger("email_worker.spender")


def parse_address_names(variable: str) -> dict[str, str]:
    """Read an "address=name,address=name" variable as {lower-cased address: name}."""
    names: dict[str, str] = {}
    for entry in os.getenv(variable, "").split(","):
        address, _, name = entry.partition("=")
        address, name = address.strip().lower(), name.strip()
        if "@" in address and name:
            names[address] = name
        elif entry.strip():
            log.warning("Ignoring a %s entry that is not address=name", variable)
    return names


def assign_forwarder_spender(items: list[IngestItem], raw_message: bytes, db: Session) -> None:
    names = parse_address_names("FORWARDER_SPENDERS")
    if not names:
        return
    name = names.get(verified_sender(raw_message) or "")
    if name is None:
        return
    user = db.query(User).filter(User.name == name).first()
    if user is None:
        log.warning("Forwarded mail: no user row for the configured spender, leaving it empty")
        return
    for item in items:
        if item.spender_user_id is None:
            item.spender_user_id = user.id
