import os
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.orm import Session

from app.models.database import Setting, UserSetting


def get_setting(db: Session, key: str, default: Optional[str] = None) -> Optional[str]:
    row = db.query(Setting).filter(Setting.key == key).first()
    return row.value if row else default


def get_user_setting(db: Session, user_id: int, key: str, default: Optional[str] = None) -> Optional[str]:
    row = db.query(UserSetting).filter(UserSetting.user_id == user_id, UserSetting.key == key).first()
    return row.value if row else default


def set_user_setting(db: Session, user_id: int, key: str, value: str) -> None:
    row = db.query(UserSetting).filter(UserSetting.user_id == user_id, UserSetting.key == key).first()
    now = datetime.now(timezone.utc)
    if row:
        row.value = value
        row.updated_at = now
    else:
        db.add(UserSetting(user_id=user_id, key=key, value=value, updated_at=now))
    db.commit()


def set_setting(db: Session, key: str, value: str) -> None:
    row = db.query(Setting).filter(Setting.key == key).first()
    if row:
        row.value = value
        row.updated_at = datetime.now(timezone.utc)
    else:
        db.add(Setting(key=key, value=value, updated_at=datetime.now(timezone.utc)))
    db.commit()

    if key == "display_currency":
        from app.services.currency_format import invalidate_cache

        invalidate_cache()


def get_settings_bulk(db: Session, keys_with_defaults: dict[str, str]) -> dict[str, str]:
    """Fetch multiple setting keys at once, returning defaults for missing ones."""
    rows = db.query(Setting).filter(Setting.key.in_(keys_with_defaults.keys())).all()
    result = dict(keys_with_defaults)
    for row in rows:
        result[row.key] = row.value
    return result


def _env_imap_account() -> tuple[str, str]:
    return os.getenv("IMAP_HOST") or "imap.gmail.com", os.getenv("IMAP_USER", "")


def same_imap_account(a: tuple[str, str], b: tuple[str, str]) -> bool:
    """True when two (host, user) pairs name the same mail account."""
    return [v.strip().lower() for v in a] == [v.strip().lower() for v in b]


def get_imap_credentials(db: Session) -> tuple[str, str, str]:
    """Effective (host, user, password) for the mailbox login.

    A password belongs to the host and user it was entered for. A stored one is
    removed when either changes (see the settings route), and IMAP_PASSWORD is
    used only for the IMAP_HOST / IMAP_USER account.
    """
    env_host, env_user = _env_imap_account()
    # Host and user are read before the password: the settings route removes the
    # old password before it writes a new account.
    host = get_setting(db, "imap_host") or env_host
    user = get_setting(db, "imap_user") or env_user
    password = get_setting(db, "imap_password") or ""
    if not password and same_imap_account((host, user), (env_host, env_user)):
        password = os.getenv("IMAP_PASSWORD", "")
    return host, user, password


def get_telegram_config(db: Session) -> dict[str, str]:
    """Return Telegram notification config, falling back to env vars for each key."""
    defaults = {
        "telegram_bot_token": os.getenv("TELEGRAM_BOT_TOKEN", ""),
        "telegram_chat_id": os.getenv("TELEGRAM_CHAT_ID", ""),
        "app_url": os.getenv("APP_URL", ""),
        "telegram_hide_amounts": os.getenv("TELEGRAM_HIDE_AMOUNTS", "false"),
        "telegram_budget_alerts_enabled": os.getenv("TELEGRAM_BUDGET_ALERTS_ENABLED", "true"),
    }
    return get_settings_bulk(db, defaults)
