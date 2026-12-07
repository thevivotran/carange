"""Read-only access to historic screenshot import jobs.

Screenshot OCR import was retired in 2026-12; existing jobs stay viewable so the
Review inbox can show the source image of transactions imported back then.
"""

import os

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.database import ImportJob, Transaction, get_db
from app.models.schemas import ImportJob as ImportJobSchema

UPLOAD_DIR = os.getenv("UPLOAD_DIR", "uploads")


def _resolve_path(stored: str) -> str:
    if os.path.isabs(stored):
        return stored
    return os.path.join(UPLOAD_DIR, os.path.basename(stored))


router = APIRouter()


_IMAGE_MEDIA_TYPES = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".heic": "image/heic",
    ".heif": "image/heif",
}


@router.get("/jobs/{job_id}/image")
def get_import_job_image(job_id: int, db: Session = Depends(get_db)):
    """Serve the uploaded screenshot so the Review inbox can show what a transaction was read from."""
    job = db.query(ImportJob).filter(ImportJob.id == job_id).first()
    if not job or not job.file_path:
        raise HTTPException(status_code=404, detail="Import job not found")
    path = os.path.realpath(_resolve_path(job.file_path))
    upload_root = os.path.realpath(UPLOAD_DIR)
    if os.path.commonpath([path, upload_root]) != upload_root or not os.path.isfile(path):
        raise HTTPException(status_code=404, detail="Image not found")
    media_type = _IMAGE_MEDIA_TYPES.get(os.path.splitext(path)[1].lower(), "application/octet-stream")
    return FileResponse(path, media_type=media_type, headers={"Cache-Control": "private, max-age=3600"})


@router.get("/jobs/{job_id}", response_model=ImportJobSchema)
def get_import_job(job_id: int, db: Session = Depends(get_db)):
    job = db.query(ImportJob).filter(ImportJob.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Import job not found")
    return job


@router.get("/jobs/{job_id}/summary")
def get_import_job_summary(job_id: int, db: Session = Depends(get_db)):
    """Return counts of active/needs_review/rejected transactions for a completed job."""
    job = db.query(ImportJob).filter(ImportJob.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Import job not found")

    total_count = db.query(func.count(Transaction.id)).filter(Transaction.import_job_id == job_id).scalar() or 0
    active_count = (
        db.query(func.count(Transaction.id))
        .filter(Transaction.import_job_id == job_id, Transaction.deleted_at.is_(None))
        .scalar()
        or 0
    )
    needs_review = (
        db.query(func.count(Transaction.id))
        .filter(
            Transaction.import_job_id == job_id,
            Transaction.deleted_at.is_(None),
            Transaction.needs_review == True,  # noqa: E712
        )
        .scalar()
        or 0
    )
    rejected = total_count - active_count
    auto_approved = active_count - needs_review

    return {
        "job_id": job_id,
        "total": active_count,
        "auto_approved": auto_approved,
        "needs_review": needs_review,
        "rejected": rejected,
    }
