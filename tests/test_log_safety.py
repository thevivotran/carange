"""Secrets (DB password, Telegram bot token) must never reach log output."""

import logging

import requests

import notify_worker.worker as notify_worker
from app.log_safety import mask_db_url, redact
from app.notify import telegram

SECRET_PW = "s3cr3t-pa55word"
SECRET_URL = f"postgresql://carange:{SECRET_PW}@db.example:5432/carange"


def test_mask_db_url_hides_password_keeps_host_and_db():
    masked = mask_db_url(SECRET_URL)
    assert SECRET_PW not in masked
    assert "db.example" in masked and "/carange" in masked and "***" in masked


def test_mask_db_url_unparseable_is_not_echoed():
    assert mask_db_url("not a url :: " + SECRET_PW) == "<unparseable DATABASE_URL>"


def test_redact_replaces_secrets_and_ignores_empty():
    assert redact(f"x {SECRET_PW} y", SECRET_PW, "") == "x *** y"


def test_notify_worker_startup_log_does_not_contain_password(monkeypatch, caplog, tmp_path):
    monkeypatch.setattr(notify_worker, "DATABASE_URL", SECRET_URL)
    monkeypatch.setattr(notify_worker, "LIVENESS_FILE", tmp_path / "alive")
    monkeypatch.setattr(notify_worker, "_start_heartbeat", lambda: None)
    monkeypatch.setattr(notify_worker, "_make_session_factory", lambda: None)
    monkeypatch.setattr(notify_worker, "_run_postgres", lambda factory: None)

    with caplog.at_level(logging.INFO):
        notify_worker.run()

    assert "starting" in caplog.text
    assert "db.example" in caplog.text
    assert SECRET_PW not in caplog.text


def test_telegram_send_failure_log_does_not_contain_token(monkeypatch, caplog):
    token = "123456:SECRET-BOT-TOKEN"

    def boom(url, **kwargs):
        raise requests.ConnectionError(f"Max retries exceeded with url: {url}")

    monkeypatch.setattr(telegram.requests, "post", boom)
    with caplog.at_level(logging.WARNING):
        assert telegram._send("hi", token, "42") is False

    assert "Telegram send failed" in caplog.text
    assert token not in caplog.text
