"""
UPI Statement Upload, Analytics, and Deletion API.

Authenticated users can upload a Google Pay / UPI PDF statement, retrieve
parsed analytics for the UPI Financial Insights dashboard, or delete/replace
their uploaded statement.
"""
import json
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status

from app.auth.security import get_current_user
from app.models.entities import User
from app.services.upi_parser import parse_upi_pdf

router = APIRouter(prefix="/upi", tags=["upi"])

UPI_STORAGE_DIR = Path(__file__).resolve().parents[3] / "data" / "upi_uploads"


def _user_dir(user_id: int) -> Path:
    d = UPI_STORAGE_DIR / f"user_{user_id}"
    d.mkdir(parents=True, exist_ok=True)
    return d


@router.post("/upload")
async def upload_upi_statement(
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
):
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only PDF statements (.pdf) are supported.",
        )

    raw_bytes = await file.read()
    try:
        parsed = parse_upi_pdf(raw_bytes, filename=file.filename)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))

    udir = _user_dir(user.id)
    (udir / "statement.pdf").write_bytes(raw_bytes)
    (udir / "analytics.json").write_text(json.dumps(parsed, indent=2))
    return parsed


@router.get("/insights")
def get_upi_insights(user: User = Depends(get_current_user)):
    analytics_path = _user_dir(user.id) / "analytics.json"
    if not analytics_path.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No processed UPI statement found. Please upload a valid UPI PDF statement first.",
        )
    return json.loads(analytics_path.read_text())


@router.delete("/statement")
def delete_upi_statement(user: User = Depends(get_current_user)):
    udir = _user_dir(user.id)
    removed = False
    for fname in ("statement.pdf", "analytics.json"):
        p = udir / fname
        if p.exists():
            p.unlink()
            removed = True
    return {"deleted": removed, "message": "UPI statement removed." if removed else "No statement found."}
