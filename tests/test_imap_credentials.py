"""The mailbox password is only ever used with the account it was entered for."""

from unittest.mock import MagicMock, patch

import pytest

from app.services import integration_health as ih
from app.services.settings_service import get_imap_credentials, get_setting, set_setting
from email_worker import worker

ENV_USER = "household@example.com"


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.delenv("IMAP_HOST", raising=False)
    monkeypatch.setenv("IMAP_USER", ENV_USER)
    monkeypatch.setenv("IMAP_PASSWORD", "env-secret")


def _form(**overrides):
    return {"imap_host": "imap.gmail.com", "imap_user": ENV_USER, "imap_folder": "INBOX", **overrides}


def test_env_password_used_for_env_account(client, db_session):
    r = client.post("/settings/email", data=_form(imap_folder="Bank"))
    assert "again" not in r.headers["hx-trigger"]
    assert get_imap_credentials(db_session) == ("imap.gmail.com", ENV_USER, "env-secret")


@pytest.mark.parametrize("change", [{"imap_host": "mail.example.net"}, {"imap_user": "other@example.com"}])
def test_env_password_not_sent_to_another_account(client, db_session, change):
    r = client.post("/settings/email", data=_form(**change))
    assert "enter the app password again" in r.headers["hx-trigger"]
    assert get_imap_credentials(db_session)[2] == ""
    with patch.object(ih.imaplib, "IMAP4_SSL") as imap:
        ok, _ = ih.check_imap_login(db_session)
    assert not ok
    imap.assert_not_called()


@pytest.mark.parametrize("change", [{"imap_host": "mail.example.net"}, {"imap_user": "other@example.com"}])
def test_stored_password_removed_when_account_changes(client, db_session, change):
    client.post("/settings/email", data=_form(imap_password="typed-secret"))
    r = client.post("/settings/email", data=_form(**change))
    assert "enter the app password again" in r.headers["hx-trigger"]
    assert get_setting(db_session, "imap_password") == ""
    assert get_imap_credentials(db_session)[2] == ""


def test_stored_password_kept_for_unchanged_account(client, db_session):
    client.post("/settings/email", data=_form(imap_password="typed-secret"))
    r = client.post("/settings/email", data=_form(imap_folder="Bank", imap_user=ENV_USER.upper()))
    assert "again" not in r.headers["hx-trigger"]
    assert get_imap_credentials(db_session)[2] == "typed-secret"


def test_new_password_typed_with_new_account_is_used(client, db_session):
    r = client.post("/settings/email", data=_form(imap_host="mail.example.net", imap_password="new-secret"))
    assert "again" not in r.headers["hx-trigger"]
    assert get_imap_credentials(db_session) == ("mail.example.net", ENV_USER, "new-secret")


def test_returning_to_the_env_account_restores_env_password(client, db_session):
    client.post("/settings/email", data=_form(imap_host="mail.example.net"))
    r = client.post("/settings/email", data=_form(imap_host=""))
    assert "again" not in r.headers["hx-trigger"]
    assert get_imap_credentials(db_session)[2] == "env-secret"


def test_worker_reload_uses_the_same_rule(db_session, monkeypatch):
    for name in ("IMAP_HOST", "IMAP_USER", "IMAP_PASSWORD", "IMAP_FOLDER"):
        monkeypatch.setattr(worker, name, getattr(worker, name))
    session = MagicMock()
    session.return_value.__enter__.return_value = db_session
    monkeypatch.setattr(worker, "SessionLocal", session)
    set_setting(db_session, "imap_host", "mail.example.net")

    worker._load_config()

    assert (worker.IMAP_HOST, worker.IMAP_PASSWORD) == ("mail.example.net", "")
