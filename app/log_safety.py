"""Helpers for keeping secrets out of log lines."""

from sqlalchemy.engine import make_url

_REDACTED = "***"


def mask_db_url(url: str) -> str:
    """Return a database URL with its password replaced by ``***``.

    Falls back to a fully redacted placeholder if the URL cannot be parsed,
    so a malformed value is never echoed verbatim.
    """
    try:
        return make_url(url).render_as_string(hide_password=True)
    except Exception:
        return "<unparseable DATABASE_URL>"


def redact(text: object, *secrets: str) -> str:
    """Return ``str(text)`` with every non-empty secret replaced by ``***``."""
    out = str(text)
    for secret in secrets:
        if secret:
            out = out.replace(secret, _REDACTED)
    return out
