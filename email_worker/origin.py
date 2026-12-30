"""Does a message come from an origin that may skip manual review?

Mail is trusted only when the receiving provider authenticated the From domain
(DMARC pass in its own Authentication-Results header) and the From address is a
known payment provider or a listed household forwarder. Nothing read from the
body counts. Untrusted mail is still imported, but held for review.

  MAIL_AUTHSERV_ID    authserv-id the mailbox provider writes (default mx.google.com)
  TRUSTED_FORWARDERS  comma-separated addresses that forward bank mail by hand
"""

import email
import os
import re
from typing import Optional

PROVIDER_DOMAINS = (
    "timo.vn",
    "grab.com",
    "shopee.vn",
    "payoo.com.vn",
    "vnpay.vn",
    "vnpayapp.vn",
    "vietcombank.com.vn",
    "uobgroup.com",
    "uob.com.vn",
)

_MAX_HEADER_CHARS = 8000
_ADDRESS = re.compile(r"[a-z0-9._%+\-]+@[a-z0-9\-]+(?:\.[a-z0-9\-]+)+")
_DMARC = re.compile(r"dmarc\s*=\s*([a-z]+)")
_HEADER_FROM = re.compile(r"(?<!\S)header\.from\s*=\s*(\S+)")


def _strip_quoted_and_comments(value: str) -> Optional[str]:
    """Blank out "quoted strings" and (nested comments), where a sender can place
    text that only looks like syntax. None when they are unbalanced."""
    out = []
    depth, quoted, escaped = 0, False, False
    for char in value:
        if escaped:
            escaped = False
        elif char == "\\" and (quoted or depth):
            escaped = True
        elif quoted:
            quoted = char != '"'
        elif char == "(":
            depth += 1
        elif depth:
            if char == ")":
                depth -= 1
                if not depth:
                    out.append(" ")
        elif char == '"':
            quoted = True
            out.append(" ")
        else:
            out.append(char)
    return None if depth or quoted else "".join(out)


def _from_address(msg) -> Optional[str]:
    """The single From address, lower-cased; None if absent, repeated or unclear."""
    values = msg.get_all("From", [])
    if len(values) != 1 or len(str(values[0])) > _MAX_HEADER_CHARS:
        return None
    text = _strip_quoted_and_comments(str(values[0]))
    if text is None or any(c in text for c in ",;:"):
        return None
    text = text.strip()
    if "<" in text or ">" in text:
        if text.count("<") != 1 or text.count(">") != 1 or not text.endswith(">"):
            return None
        text = text[text.index("<") + 1 : -1].strip()
    address = text.lower()
    return address if _ADDRESS.fullmatch(address) else None


def _dmarc_passed(msg, domain: str) -> bool:
    """Read only the topmost Authentication-Results: the receiving server adds it
    above anything the sender supplied."""
    values = msg.get_all("Authentication-Results", [])
    if not values or len(str(values[0])) > _MAX_HEADER_CHARS:
        return False
    text = _strip_quoted_and_comments(str(values[0]))
    if text is None:
        return False
    server, *results = [part.strip().lower() for part in text.split(";")]
    expected = os.getenv("MAIL_AUTHSERV_ID", "mx.google.com").strip().lower()
    if server.split()[:1] != [expected]:
        return False
    dmarc = [r for r in results if _DMARC.match(r)]
    if len(dmarc) != 1 or _DMARC.match(dmarc[0]).group(1) != "pass":
        return False
    header_from = _HEADER_FROM.search(dmarc[0])
    return bool(header_from) and header_from.group(1) == domain


def verified_sender(raw_message: bytes) -> Optional[str]:
    """The From address, lower-cased, if the receiving provider authenticated its domain."""
    msg = email.message_from_bytes(raw_message)
    address = _from_address(msg)
    if address is None or not _dmarc_passed(msg, address.rpartition("@")[2]):
        return None
    return address


def is_trusted_origin(raw_message: bytes) -> bool:
    address = verified_sender(raw_message)
    if address is None:
        return False
    domain = address.rpartition("@")[2]
    forwarders = {a.strip().lower() for a in os.getenv("TRUSTED_FORWARDERS", "").split(",") if a.strip()}
    return address in forwarders or any(domain == d or domain.endswith("." + d) for d in PROVIDER_DOMAINS)
