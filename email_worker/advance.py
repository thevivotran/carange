"""Mark expenses from mail a household member forwarded by hand as an advance.

A hand-forwarded message has the member's own address in From. Auto-forwarded
receipts keep the merchant's address there, so they are not affected.

  ADVANCE_FORWARDERS  comma-separated addresses, e.g. "alice@example.com".
                      Empty turns this off.
"""

import os

from app.services.ingest_service import IngestItem
from email_worker.origin import verified_sender


def mark_forwarder_advance(items: list[IngestItem], raw_message: bytes) -> None:
    addresses = {a.strip().lower() for a in os.getenv("ADVANCE_FORWARDERS", "").split(",") if a.strip()}
    if not addresses or verified_sender(raw_message) not in addresses:
        return
    for item in items:
        if item.tx_type == "expense":
            item.is_advance = True
