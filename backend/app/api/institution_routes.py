"""
Institution API – federated node telemetry + application review/decision workflow.

Roles allowed: INSTITUTION only.

Endpoints
---------
GET  /institution/status          – Node stats (federated dataset partition, round info, review counts)
GET  /institution/metrics         – Local + global model metrics for this node
GET  /institution/applications    – Applications (assessments) available for review (persisted & anonymized)
GET  /institution/applications/{assessment_id}  – Single application detail with stored SHAP contributors
POST /institution/applications/{assessment_id}/decision  – Submit APPROVED/REJECTED/MORE_INFO (persisted in DB)
GET  /institution/decisions       – All decisions made by this institution (tenant-scoped)
"""
import json
from pathlib import Path
from typing import Optional
import datetime as dt

import pandas as pd
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.database.db import get_db
from app.models.entities import (
    User, RoleEnum, FederatedRound, CreditAssessment, ApplicantProfile,
    InstitutionDecision, PlatformAuditLog, LoanRepaymentOutcome,
)
from app.auth.security import require_role
from app.schemas.schemas import ApplicationReviewOut, InstitutionDecisionIn, LoanRepaymentIn, LoanRepaymentOut

router = APIRouter(prefix="/institution", tags=["institution"])

FED_DIR = Path(__file__).resolve().parents[3] / "data" / "federated"

CLIENT_NAME_MAP = {
    "Bank A":    "bank_a",
    "Bank B":    "bank_b",
    "FinTech C": "fintech_c",
}


def _client_key_for_user(user: User) -> str:
    if not user.institution:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="No institution is associated with this account.",
        )
    key = CLIENT_NAME_MAP.get(user.institution.name)
    if not key:
        return f"node_{user.institution.id}"
    return key


def _format_utc(dt_val: Optional[dt.datetime]) -> Optional[str]:
    if dt_val is None:
        return None
    if dt_val.tzinfo is None:
        dt_val = dt_val.replace(tzinfo=dt.timezone.utc)
    return dt_val.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _anonymise_name(applicant: Optional[ApplicantProfile]) -> str:
    """
    Return privacy-safe applicant identifier.
    If the applicant's user name is available, return initials (e.g. 'J.D.').
    Otherwise return 'Applicant #<profile_id>'.
    """
    if applicant is None:
        return "Unknown Applicant"
    try:
        if applicant.user and applicant.user.name:
            parts = applicant.user.name.strip().split()
            if parts:
                return ".".join(p[0].upper() for p in parts if p) + "."
    except Exception:
        pass
    return f"Applicant #{applicant.id}"


# ── federated node status ─────────────────────────────────────────────────────

@router.get("/status")
def institution_status(
    user: User = Depends(require_role(RoleEnum.INSTITUTION)),
    db: Session = Depends(get_db),
):
    if not user.institution:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="No institution is associated with this account.",
        )

    client_key = _client_key_for_user(user)
    train_path = FED_DIR / f"{client_key}_train.csv"
    val_path   = FED_DIR / f"{client_key}_val.csv"

    local_stats: dict = {}
    from app.federated.server import _parse_client_env
    client_urls, _ = _parse_client_env()
    if client_key in client_urls:
        try:
            import httpx
            resp = httpx.get(f"{client_urls[client_key]}/health", timeout=2.0)
            if resp.status_code == 200:
                payload = resp.json()
                local_stats["n_train"] = int(payload.get("n_train", 0))
                local_stats["n_val"] = int(payload.get("n_val", 0))
                local_stats["target_rate_train"] = payload.get("target_rate_train")
                local_stats["target_rate_val"] = payload.get("target_rate_val")
        except Exception:
            pass

    if "n_train" not in local_stats:
        if train_path.exists():
            train_df = pd.read_csv(train_path)
            local_stats["n_train"] = int(len(train_df))
            local_stats["target_rate_train"] = (
                float(train_df["TARGET"].mean()) if "TARGET" in train_df.columns else None
            )
        else:
            local_stats["n_train"] = 0
            local_stats["target_rate_train"] = None

        if val_path.exists():
            val_df = pd.read_csv(val_path)
            local_stats["n_val"] = int(len(val_df))
            local_stats["target_rate_val"] = (
                float(val_df["TARGET"].mean()) if "TARGET" in val_df.columns else None
            )
        else:
            local_stats["n_val"] = 0
            local_stats["target_rate_val"] = None

    latest_round = (
        db.query(FederatedRound).order_by(FederatedRound.round_number.desc()).first()
    )
    client_report = None
    if latest_round and latest_round.metrics:
        client_report = latest_round.metrics.get("client_reports", {}).get(client_key)

    total_apps = db.query(CreditAssessment).count()
    decided_count = (
        db.query(InstitutionDecision)
        .filter(InstitutionDecision.institution_id == user.institution_id)
        .count()
    )

    return {
        "institution_name":   user.institution.name,
        "institution_type":   user.institution.type,
        "institution_status": user.institution.status,
        "client_id":          client_key,
        "local_dataset_stats": local_stats,
        "latest_federated_round":    latest_round.round_number if latest_round else None,
        "latest_round_status":       latest_round.status if latest_round else "NOT_STARTED",
        "global_model_version":      latest_round.global_model_version if latest_round else None,
        "local_model_report_from_last_round": client_report,
        "total_applications_on_platform": total_apps,
        "decisions_made_by_this_institution": decided_count,
    }


# ── federated model metrics ───────────────────────────────────────────────────

@router.get("/metrics")
def institution_metrics(
    user: User = Depends(require_role(RoleEnum.INSTITUTION)),
    db: Session = Depends(get_db),
):
    if not user.institution:
        raise HTTPException(status_code=403, detail="No institution is associated with this account.")
    client_key   = _client_key_for_user(user)
    latest_round = (
        db.query(FederatedRound).order_by(FederatedRound.round_number.desc()).first()
    )
    if not latest_round or not latest_round.metrics:
        raise HTTPException(status_code=404, detail="No federated training rounds have been run yet.")
    client_report = latest_round.metrics.get("client_reports", {}).get(client_key)
    if not client_report:
        raise HTTPException(
            status_code=404,
            detail="No local metrics recorded for this institution yet.",
        )
    return {
        "institution_name": user.institution.name,
        "round_number":     latest_round.round_number,
        "local_metrics":    client_report,
        "global_metrics":   latest_round.metrics.get("global_metrics"),
    }


# ── application review ────────────────────────────────────────────────────────

@router.get("/applications")
def list_applications(
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=200),
    pending_only: bool = Query(False, description="If true, omit already-decided assessments by this institution"),
    risk_level: Optional[str] = Query(None, description="Filter by risk level"),
    search: Optional[str] = Query(None, description="Search by assessment ID"),
    user: User = Depends(require_role(RoleEnum.INSTITUTION)),
    db: Session = Depends(get_db),
):
    """
    Returns a page of credit assessments available for review.
    Applicant names are strictly anonymized (initials only) to preserve privacy.
    Only decisions made by THIS institution are attached.
    """
    if not user.institution:
        raise HTTPException(status_code=403, detail="No institution is associated with this account.")
    inst_id = user.institution_id

    # Fetch IDs of assessments already decided by THIS institution
    decided_rows = (
        db.query(InstitutionDecision)
        .filter(InstitutionDecision.institution_id == inst_id)
        .all()
    )
    decision_map = {d.assessment_id: {
        "id": d.id,
        "decision": d.decision,
        "notes": d.notes,
        "decided_at": _format_utc(d.decided_at),
        "decided_by": d.reviewer.name if d.reviewer else "Reviewer",
    } for d in decided_rows}

    q = (
        db.query(CreditAssessment)
        .join(ApplicantProfile, CreditAssessment.applicant_id == ApplicantProfile.id)
        .filter(
            (CreditAssessment.institution_id == inst_id) | (CreditAssessment.institution_id.is_(None))
        )
    )

    if pending_only and decision_map:
        q = q.filter(~CreditAssessment.id.in_(list(decision_map.keys())))

    if risk_level:
        q = q.filter(CreditAssessment.risk_level == risk_level)

    if search:
        if search.isdigit():
            q = q.filter(CreditAssessment.id == int(search))

    total = q.count()
    assessments = q.order_by(CreditAssessment.created_at.desc()).offset(skip).limit(limit).all()

    results = []
    for a in assessments:
        applicant_name = _anonymise_name(a.applicant)
        results.append({
            "id":                  a.id,
            "applicant_name":      applicant_name,
            "credit_score":        a.credit_score,
            "risk_level":          a.risk_level,
            "recommendation":      a.recommendation,
            "default_probability": round(a.default_probability, 4),
            "model_version":       a.model_version,
            "created_at":          _format_utc(a.created_at),
            "institution_decision": decision_map.get(a.id),
        })

    return {
        "total": total,
        "skip": skip,
        "limit": limit,
        "items": results,
    }


@router.get("/applications/{assessment_id}")
def get_application(
    assessment_id: int,
    user: User = Depends(require_role(RoleEnum.INSTITUTION)),
    db: Session = Depends(get_db),
):
    """Single application detail for an institution reviewer with stored SHAP explanations."""
    if not user.institution:
        raise HTTPException(status_code=403, detail="No institution is associated with this account.")

    assessment = (
        db.query(CreditAssessment)
        .filter(CreditAssessment.id == assessment_id)
        .first()
    )
    if not assessment:
        raise HTTPException(status_code=404, detail="Assessment not found.")

    inst_id = user.institution_id
    if assessment.institution_id is not None and assessment.institution_id != inst_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Tenant access violation: assessment was submitted to another institution.",
        )

    applicant_name = _anonymise_name(assessment.applicant)

    # Retrieve decision by THIS institution if any
    existing_dec = (
        db.query(InstitutionDecision)
        .filter(
            InstitutionDecision.institution_id == inst_id,
            InstitutionDecision.assessment_id == assessment_id,
        )
        .first()
    )

    decision_data = None
    if existing_dec:
        decision_data = {
            "id": existing_dec.id,
            "decision": existing_dec.decision,
            "notes": existing_dec.notes,
            "decided_at": _format_utc(existing_dec.decided_at),
            "decided_by": existing_dec.reviewer.name if existing_dec.reviewer else "Reviewer",
        }

    # Top SHAP contributors from stored assessment explanations
    contributors = [
        {
            "friendly_label":    e.friendly_label,
            "contribution_type": e.contribution_type,
            "shap_value":        round(e.shap_value, 5),
            "is_synthetic":      e.is_synthetic,
        }
        for e in sorted(
            assessment.explanations,
            key=lambda x: abs(x.shap_value),
            reverse=True,
        )[:8]
    ]

    return {
        "id":                  assessment.id,
        "applicant_name":      applicant_name,
        "credit_score":        assessment.credit_score,
        "risk_level":          assessment.risk_level,
        "recommendation":      assessment.recommendation,
        "default_probability": round(assessment.default_probability, 4),
        "model_version":       assessment.model_version,
        "created_at":          _format_utc(assessment.created_at),
        "top_contributors":    contributors,
        "institution_decision": decision_data,
        "disclaimer":          "Demonstration Prototype: For demonstration purposes only. Not an actual loan commitment.",
    }


@router.post("/applications/{assessment_id}/decision", status_code=201)
def submit_decision(
    assessment_id: int,
    body: InstitutionDecisionIn,
    user: User = Depends(require_role(RoleEnum.INSTITUTION)),
    db: Session = Depends(get_db),
):
    """
    Record an institution's lending decision for an assessment.
    Allowed decisions: APPROVED, REJECTED, MORE_INFO.
    Persists decision to institution_decisions and logs in platform_audit_logs.
    """
    if not user.institution:
        raise HTTPException(status_code=403, detail="No institution is associated with this account.")

    assessment = (
        db.query(CreditAssessment)
        .filter(CreditAssessment.id == assessment_id)
        .first()
    )
    if not assessment:
        raise HTTPException(status_code=404, detail="Assessment not found.")

    inst_id = user.institution_id
    if assessment.institution_id is not None and assessment.institution_id != inst_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Tenant access violation: assessment was submitted to another institution.",
        )

    now_utc = dt.datetime.now(dt.timezone.utc)
    assessment.application_status = body.decision

    # Check for existing decision by this institution on this assessment
    existing_dec = (
        db.query(InstitutionDecision)
        .filter(
            InstitutionDecision.institution_id == inst_id,
            InstitutionDecision.assessment_id == assessment_id,
        )
        .first()
    )

    if existing_dec:
        existing_dec.decision = body.decision
        existing_dec.notes = body.notes
        existing_dec.decided_by_user_id = user.id
        existing_dec.decided_at = now_utc
        dec_record = existing_dec
    else:
        dec_record = InstitutionDecision(
            institution_id=inst_id,
            assessment_id=assessment_id,
            decision=body.decision,
            notes=body.notes,
            decided_by_user_id=user.id,
            decided_at=now_utc,
        )
        db.add(dec_record)

    # Audit log
    audit = PlatformAuditLog(
        actor_id=user.id,
        actor_email=user.email,
        action="INSTITUTION_DECISION_SUBMITTED",
        target_type="assessment",
        target_id=str(assessment_id),
        details={
            "institution_id": inst_id,
            "institution_name": user.institution.name,
            "decision": body.decision,
            "notes": body.notes,
        },
        created_at=now_utc,
    )
    db.add(audit)
    db.commit()
    db.refresh(dec_record)

    return {
        "id": dec_record.id,
        "assessment_id": assessment_id,
        "institution_id": inst_id,
        "institution_name": user.institution.name,
        "decision": dec_record.decision,
        "notes": dec_record.notes,
        "decided_at": _format_utc(dec_record.decided_at),
        "decided_by": user.name,
        "disclaimer": "Demonstration Decision Only: This is a simulation and does not constitute an actual loan approval or binding commitment.",
    }


@router.post("/applications/{assessment_id}/repayment", response_model=LoanRepaymentOut, status_code=201)
def record_repayment(
    assessment_id: int,
    body: LoanRepaymentIn,
    user: User = Depends(require_role(RoleEnum.INSTITUTION)),
    db: Session = Depends(get_db),
):
    """
    Record real repayment outcome (ground-truth label) for continuous retraining feedback loop.
    Allowed statuses: CURRENT, DELINQUENT_30, DELINQUENT_90, DEFAULTED, PAID_OFF.
    Tenant-scoped: only the assigned institution can record repayment outcomes.
    """
    if not user.institution:
        raise HTTPException(status_code=403, detail="No institution is associated with this account.")
    inst_id = user.institution_id

    assessment = db.query(CreditAssessment).filter(CreditAssessment.id == assessment_id).first()
    if not assessment:
        raise HTTPException(status_code=404, detail="Assessment not found.")

    if assessment.institution_id is not None and assessment.institution_id != inst_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Tenant access violation: assessment was submitted to another institution.",
        )

    existing = db.query(LoanRepaymentOutcome).filter(LoanRepaymentOutcome.assessment_id == assessment_id).first()
    now_utc = dt.datetime.now(dt.timezone.utc)
    if existing:
        existing.repayment_status = body.repayment_status
        existing.label_default = body.label_default
        existing.notes = body.notes
        existing.recorded_by_user_id = user.id
        existing.recorded_at = now_utc
        outcome = existing
    else:
        outcome = LoanRepaymentOutcome(
            assessment_id=assessment_id,
            institution_id=inst_id,
            repayment_status=body.repayment_status,
            label_default=body.label_default,
            recorded_by_user_id=user.id,
            recorded_at=now_utc,
            notes=body.notes,
        )
        db.add(outcome)

    db.add(PlatformAuditLog(
        actor_id=user.id,
        actor_email=user.email,
        action="LOAN_REPAYMENT_RECORDED",
        target_type="assessment",
        target_id=str(assessment_id),
        details={"status": body.repayment_status, "label_default": body.label_default, "notes": body.notes},
        created_at=now_utc,
    ))
    db.commit()
    db.refresh(outcome)

    return LoanRepaymentOut(
        id=outcome.id,
        assessment_id=outcome.assessment_id,
        institution_id=outcome.institution_id,
        repayment_status=outcome.repayment_status,
        label_default=outcome.label_default,
        recorded_at=_format_utc(outcome.recorded_at) or "",
        notes=outcome.notes,
    )


# ── decisions history ─────────────────────────────────────────────────────────

@router.get("/decisions")
def list_decisions(
    user: User = Depends(require_role(RoleEnum.INSTITUTION)),
    db: Session = Depends(get_db),
):
    """
    All decisions previously submitted by THIS institution.
    Tenant-scoped: Institution A cannot see Institution B's decisions.
    """
    if not user.institution:
        raise HTTPException(status_code=403, detail="No institution is associated with this account.")
    inst_id = user.institution_id

    decisions = (
        db.query(InstitutionDecision)
        .filter(InstitutionDecision.institution_id == inst_id)
        .order_by(InstitutionDecision.decided_at.desc())
        .all()
    )

    return [
        {
            "id": d.id,
            "assessment_id": d.assessment_id,
            "institution_id": d.institution_id,
            "institution_name": user.institution.name,
            "decision": d.decision,
            "notes": d.notes,
            "decided_at": _format_utc(d.decided_at),
            "decided_by": d.reviewer.name if d.reviewer else "Reviewer",
            "assessment_score": d.assessment.credit_score if d.assessment else None,
            "risk_level": d.assessment.risk_level if d.assessment else None,
        }
        for d in decisions
    ]


# ── Institution-Level Local Model Training & Federated Status ───────────────

from fastapi import File, UploadFile
from pydantic import BaseModel
from app.models.entities import GlobalModelDeployment, InstitutionDataset, InstitutionLocalModel
from app.services.institution_training_service import (
    train_institution_local_model,
    validate_and_store_dataset,
)


class LocalTrainRequest(BaseModel):
    dataset_id: int
    algorithm: str = "logistic_regression"
    hyperparameters: dict = {}


def _require_institution_id(user: User) -> int:
    if not user.institution_id:
        raise HTTPException(status_code=403, detail="User is not linked to an approved institution.")
    return user.institution_id


@router.post("/training/datasets/upload")
async def upload_institution_dataset(
    file: UploadFile = File(...),
    user: User = Depends(require_role(RoleEnum.INSTITUTION)),
    db: Session = Depends(get_db),
):
    inst_id = _require_institution_id(user)
    content = await file.read()
    try:
        ds = validate_and_store_dataset(db, inst_id, file.filename or "dataset.csv", content)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "id": ds.id,
        "filename": ds.filename,
        "row_count": ds.row_count,
        "validation_status": ds.validation_status,
        "validation_errors": ds.validation_errors or [],
        "uploaded_at": _format_utc(ds.uploaded_at),
    }


@router.get("/training/datasets")
def list_institution_datasets(
    user: User = Depends(require_role(RoleEnum.INSTITUTION)),
    db: Session = Depends(get_db),
):
    inst_id = _require_institution_id(user)
    datasets = (
        db.query(InstitutionDataset)
        .filter(InstitutionDataset.institution_id == inst_id)
        .order_by(InstitutionDataset.uploaded_at.desc())
        .all()
    )
    return [
        {
            "id": ds.id,
            "filename": ds.filename,
            "row_count": ds.row_count,
            "validation_status": ds.validation_status,
            "validation_errors": ds.validation_errors or [],
            "uploaded_at": _format_utc(ds.uploaded_at),
        }
        for ds in datasets
    ]


@router.delete("/training/datasets/{dataset_id}")
def delete_institution_dataset(
    dataset_id: int,
    user: User = Depends(require_role(RoleEnum.INSTITUTION)),
    db: Session = Depends(get_db),
):
    inst_id = _require_institution_id(user)
    ds = (
        db.query(InstitutionDataset)
        .filter(InstitutionDataset.id == dataset_id, InstitutionDataset.institution_id == inst_id)
        .first()
    )
    if not ds:
        raise HTTPException(status_code=404, detail="Dataset not found for this institution.")
    from pathlib import Path
    p = Path(ds.file_path)
    if p.exists():
        p.unlink()
    db.delete(ds)
    db.commit()
    return {"status": "deleted", "dataset_id": dataset_id}


@router.post("/training/train")
def start_institution_local_training(
    req: LocalTrainRequest,
    user: User = Depends(require_role(RoleEnum.INSTITUTION)),
    db: Session = Depends(get_db),
):
    inst_id = _require_institution_id(user)
    try:
        model = train_institution_local_model(
            db,
            institution_id=inst_id,
            dataset_id=req.dataset_id,
            algorithm=req.algorithm,
            hyperparameters=req.hyperparameters,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "id": model.id,
        "version": model.version,
        "algorithm": model.algorithm,
        "status": model.status,
        "metrics": model.metrics,
        "sample_count": model.sample_count,
        "eligible_for_federation": model.eligible_for_federation,
        "is_active": model.is_active,
        "created_at": _format_utc(model.created_at),
    }


@router.get("/training/models")
def list_institution_local_models(
    user: User = Depends(require_role(RoleEnum.INSTITUTION)),
    db: Session = Depends(get_db),
):
    inst_id = _require_institution_id(user)
    models = (
        db.query(InstitutionLocalModel)
        .filter(InstitutionLocalModel.institution_id == inst_id)
        .order_by(InstitutionLocalModel.created_at.desc())
        .all()
    )
    return [
        {
            "id": m.id,
            "version": m.version,
            "algorithm": m.algorithm,
            "status": m.status,
            "metrics": m.metrics or {},
            "sample_count": m.sample_count,
            "eligible_for_federation": m.eligible_for_federation,
            "is_active": m.is_active,
            "created_at": _format_utc(m.created_at),
        }
        for m in models
    ]


@router.post("/training/models/{model_id}/activate")
def activate_institution_local_model(
    model_id: int,
    user: User = Depends(require_role(RoleEnum.INSTITUTION)),
    db: Session = Depends(get_db),
):
    inst_id = _require_institution_id(user)
    target = (
        db.query(InstitutionLocalModel)
        .filter(InstitutionLocalModel.id == model_id, InstitutionLocalModel.institution_id == inst_id)
        .first()
    )
    if not target:
        raise HTTPException(status_code=404, detail="Local model not found for this institution.")
    db.query(InstitutionLocalModel).filter(InstitutionLocalModel.institution_id == inst_id).update({"is_active": False})
    target.is_active = True
    db.commit()
    return {"status": "activated", "version": target.version}


@router.get("/training/federated-status")
def get_institution_federated_status(
    user: User = Depends(require_role(RoleEnum.INSTITUTION)),
    db: Session = Depends(get_db),
):
    inst_id = _require_institution_id(user)
    latest_deploy = (
        db.query(GlobalModelDeployment)
        .filter(GlobalModelDeployment.institution_id == inst_id, GlobalModelDeployment.status == "DEPLOYED")
        .order_by(GlobalModelDeployment.deployed_at.desc())
        .first()
    )
    latest_local = (
        db.query(InstitutionLocalModel)
        .filter(InstitutionLocalModel.institution_id == inst_id)
        .order_by(InstitutionLocalModel.created_at.desc())
        .first()
    )
    return {
        "institution_id": inst_id,
        "deployed_global_version": latest_deploy.global_model_version if latest_deploy else None,
        "deployed_at": _format_utc(latest_deploy.deployed_at) if latest_deploy else None,
        "eligible_for_federation": bool(latest_local.eligible_for_federation) if latest_local else False,
        "latest_local_version": latest_local.version if latest_local else None,
    }
