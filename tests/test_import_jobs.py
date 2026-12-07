"""Historic screenshot import jobs: read-only API (OCR import retired 2026-12)."""

import pytest

from app.models.database import ImportJob, ImportJobStatus


@pytest.fixture()
def job(db_session):
    row = ImportJob(filename="old.png", file_path="old.png", image_hash="a" * 64, status=ImportJobStatus.DONE)
    db_session.add(row)
    db_session.commit()
    db_session.refresh(row)
    return row


def test_get_job_returns_job(client, job):
    r = client.get(f"/api/import/jobs/{job.id}")
    assert r.status_code == 200
    assert r.json()["id"] == job.id


def test_get_nonexistent_job_returns_404(client):
    assert client.get("/api/import/jobs/9999").status_code == 404


def test_upload_endpoint_removed(client):
    r = client.post("/api/import/jobs", files=[("files", ("x.png", b"\x89PNG", "image/png"))])
    assert r.status_code in (404, 405)


@pytest.mark.parametrize("method", ["patch", "delete"])
def test_job_write_endpoints_removed(client, job, method):
    r = getattr(client, method)(f"/api/import/jobs/{job.id}")
    assert r.status_code == 405


def test_job_list_endpoint_removed(client):
    assert client.get("/api/import/jobs").status_code in (404, 405)


def test_import_page_has_no_screenshot_upload(client):
    html = client.get("/import").text
    assert "Email Receipts" in html
    assert "CSV Import" in html
    assert "drop-zone" not in html
    assert "/api/import/jobs" not in html
