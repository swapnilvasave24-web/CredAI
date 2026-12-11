"""
Admin API – full platform governance endpoints.

Roles allowed: ADMIN only.

Endpoints
---------
GET  /admin/dashboard                – Platform-wide telemetry snapshot
GET  /admin/users                    – List all users (searchable, filterable, paginated)
PATCH /admin/users/{uid}/role        – Change a user's role
PATCH /admin/users/{uid}/status      – Activate or deactivate user account
GET  /admin/institutions             – List all institutions with user counts & review status
POST /admin/institutions             – Register a new institution
PATCH /admin/institutions/{iid}/status – Approve, reject, or suspend an institution with audit
GET  /admin/audit-logs               – Platform-wide audit logs
GET  /admin/assessment-corrections   – Assessment credit score correction audit trail
GET  /admin/model-metrics            – Centralized + federated metric comparison
GET  /admin/fairness                 – Algorithmic fairness audit
GET  /admin/model/training-status    – Accurate, persistent, timezone-aware ML training status
POST /admin/train                    – Trigger centralized model retraining with metadata persistence
GET  /admin/health                   – Detailed system health check
"""
import json
import asyncio
from pathlib import Path
from typing import Optional
import datetime as dt

import pandas as pd
from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.database.db import get_db
from app.models.entities import (
    User, RoleEnum, ApplicantProfile, Institution, FederatedRound,
    CreditAssessment, AssessmentAuditLog, PlatformAuditLog, ModelTrainingRun,
    InstitutionDecision,
)
from app.auth.security import require_role
from app.ml.train import METRICS_PATH, MODEL_PATH, SCHEMA_PATH, train_centralized
from app.schemas.schemas import (
    UserAdminOut, InstitutionAdminOut, AuditLogOut, PlatformAuditLogOut,
    ModelTrainingStatusOut,
)

router = APIRouter(prefix="/admin", tags=["admin"])

MODELS_DIR = Path(__file__).resolve().parents[3] / "models"


class TrainingProgressManager:
    def __init__(self):
        self._listeners: list[asyncio.Queue] = []
        self._last_event: dict = {
            "status": "idle",
            "progress": 0,
            "message": "System ready",
            "run_id": None,
            "timestamp": dt.datetime.now(dt.timezone.utc).isoformat(),
        }

    def emit(self, event_type: str, data: dict):
        event = {
            "event": event_type,
            "timestamp": dt.datetime.now(dt.timezone.utc).isoformat(),
            **data,
        }
        self._last_event = event
        for q in list(self._listeners):
            try:
                q.put_nowait(event)
            except Exception:
                pass

    def subscribe(self) -> asyncio.Queue:
        q = asyncio.Queue(maxsize=100)
        self._listeners.append(q)
        return q

    def unsubscribe(self, q: asyncio.Queue):
        if q in self._listeners:
            self._listeners.remove(q)

    @property
    def latest(self) -> dict:
        return self._last_event


training_progress = TrainingProgressManager()


# ── helpers ──────────────────────────────────────────────────────────────────

def _format_utc(dt_val: Optional[dt.datetime]) -> Optional[str]:
    if dt_val is None:
        return None
    if dt_val.tzinfo is None:
        dt_val = dt_val.replace(tzinfo=dt.timezone.utc)
    return dt_val.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _load_centralized_metrics() -> Optional[dict]:
    if METRICS_PATH.exists():
        try:
            return json.loads(METRICS_PATH.read_text())
        except Exception:
            return None
    return None


def _get_persisted_training_metadata(db: Session) -> dict:
    """
    Retrieve genuine persisted training run metadata.
    Never fabricates training time. If no genuine record exists, returns None/Unknown.
    """
    # 1. Query latest successful run from database
    latest_success = (
        db.query(ModelTrainingRun)
        .filter(ModelTrainingRun.training_status == "succeeded")
        .order_by(ModelTrainingRun.training_completed_at.desc())
        .first()
    )

    # 2. Query most recent attempt (any status)
    latest_attempt = (
        db.query(ModelTrainingRun)
        .order_by(ModelTrainingRun.training_started_at.desc())
        .first()
    )

    centralized_metrics = _load_centralized_metrics()
    current_version = "xgb-centralized-v2"
    if centralized_metrics and "model_version" in centralized_metrics:
        current_version = centralized_metrics["model_version"]

    # Check if centralized_metrics.json has genuine persisted training timestamps
    file_completed_at = None
    file_started_at = None
    file_run_id = None
    file_duration = None
    if centralized_metrics:
        file_completed_at = centralized_metrics.get("training_completed_at")
        file_started_at = centralized_metrics.get("training_started_at")
        file_run_id = centralized_metrics.get("training_run_id")
        file_duration = centralized_metrics.get("training_duration_seconds")

    if latest_success:
        last_succ_at = _format_utc(latest_success.training_completed_at)
        run_id = latest_success.training_run_id
        duration = latest_success.training_duration_seconds
        metrics = latest_success.metrics or centralized_metrics
        source = "persisted_training_run"
    elif file_completed_at:
        last_succ_at = file_completed_at
        run_id = file_run_id
        duration = file_duration
        metrics = centralized_metrics
        source = "persisted_artifact_metadata"
    else:
        # No verifiable training timestamp recorded
        last_succ_at = None
        run_id = None
        duration = None
        metrics = centralized_metrics
        source = "unrecorded"

    latest_attempt_started = None
    latest_attempt_completed = None
    current_status = "succeeded" if (latest_success or MODEL_PATH.exists()) else "not_trained"
    error_summary = None

    if latest_attempt:
        latest_attempt_started = _format_utc(latest_attempt.training_started_at)
        latest_attempt_completed = _format_utc(latest_attempt.training_completed_at)
        current_status = latest_attempt.training_status
        error_summary = latest_attempt.error_summary
    elif file_started_at:
        latest_attempt_started = file_started_at
        latest_attempt_completed = file_completed_at

    return {
        "current_model_version": current_version,
        "training_status": current_status,
        "last_successful_training_at": last_succ_at,
        "latest_attempt_started_at": latest_attempt_started,
        "latest_attempt_completed_at": latest_attempt_completed,
        "training_duration_seconds": duration,
        "training_run_id": run_id,
        "dataset_version": latest_attempt.dataset_version if latest_attempt else None,
        "metrics": metrics,
        "timestamp_source": source,
        "error_summary": error_summary,
    }


# ── dashboard ────────────────────────────────────────────────────────────────

@router.get("/dashboard")
def admin_dashboard(
    user: User = Depends(require_role(RoleEnum.ADMIN)),
    db: Session = Depends(get_db),
):
    total_applicants   = db.query(ApplicantProfile).count()
    total_institutions = db.query(Institution).count()
    total_assessments  = db.query(CreditAssessment).count()
    total_users        = db.query(User).count()
    total_decisions    = db.query(InstitutionDecision).count()

    latest_round = (
        db.query(FederatedRound)
        .order_by(FederatedRound.round_number.desc())
        .first()
    )

    from app.config import settings as _cfg
    training_meta = _get_persisted_training_metadata(db)
    real_data_marker = MODELS_DIR.parent / "data" / "raw" / "application_train.csv"
    data_mode = "homecredit" if (_cfg.DATA_SOURCE == "homecredit" and real_data_marker.exists()) else "SYNTHETIC"

    return {
        "total_applicants":            total_applicants,
        "total_institutions":          total_institutions,
        "total_assessments":           total_assessments,
        "total_users":                 total_users,
        "total_decisions":             total_decisions,
        "current_global_model_version": latest_round.global_model_version if latest_round else None,
        "latest_federated_round":      latest_round.round_number if latest_round else None,
        "centralized_metrics":         training_meta["metrics"],
        "federated_metrics":           (
            latest_round.metrics.get("global_metrics")
            if latest_round and latest_round.metrics else None
        ),
        "system_status":  "OPERATIONAL" if MODEL_PATH.exists() else "MODEL_NOT_TRAINED",
        "data_mode":      data_mode,
        "training_metadata": training_meta,
        "model_trained_at": training_meta["last_successful_training_at"],
    }


# ── user management ───────────────────────────────────────────────────────────

@router.get("/users")
def list_users(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=500),
    role: Optional[str] = Query(None, description="Filter by role: APPLICANT, INSTITUTION, ADMIN"),
    search: Optional[str] = Query(None, description="Search by name or email"),
    user: User = Depends(require_role(RoleEnum.ADMIN)),
    db: Session = Depends(get_db),
):
    q = db.query(User)
    if role:
        try:
            q = q.filter(User.role == RoleEnum(role))
        except ValueError:
            raise HTTPException(status_code=400, detail=f"Invalid role: {role}")

    if search:
        s = f"%{search.strip()}%"
        q = q.filter(or_(User.name.ilike(s), User.email.ilike(s)))

    total = q.count()
    rows = q.order_by(User.id).offset(skip).limit(limit).all()

    items = [
        UserAdminOut(
            id=u.id,
            name=u.name,
            email=u.email,
            role=u.role.value,
            is_active=u.is_active,
            institution_name=u.institution.name if u.institution else None,
            created_at=_format_utc(u.created_at),
        )
        for u in rows
    ]

    return {
        "total": total,
        "skip": skip,
        "limit": limit,
        "items": items,
    }


@router.patch("/users/{uid}/role")
def change_user_role(
    uid: int,
    body: dict,
    user: User = Depends(require_role(RoleEnum.ADMIN)),
    db: Session = Depends(get_db),
):
    """Change a user's role. Body: { "role": "APPLICANT"|"INSTITUTION"|"ADMIN" }"""
    target = db.query(User).filter(User.id == uid).first()
    if not target:
        raise HTTPException(status_code=404, detail="User not found.")
    new_role_str = (body.get("role") or "").strip().upper()
    try:
        new_role = RoleEnum(new_role_str)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Invalid role: {new_role_str}")

    if target.id == user.id:
        raise HTTPException(status_code=400, detail="Admins cannot change their own role.")

    # Guard: prevent removing the last admin
    if target.role == RoleEnum.ADMIN and new_role != RoleEnum.ADMIN:
        admin_count = db.query(User).filter(User.role == RoleEnum.ADMIN, User.is_active == True).count()
        if admin_count <= 1:
            raise HTTPException(status_code=400, detail="Cannot demote the platform's last active administrator.")

    old_role = target.role.value
    target.role = new_role

    audit = PlatformAuditLog(
        actor_id=user.id,
        actor_email=user.email,
        action="USER_ROLE_CHANGED",
        target_type="user",
        target_id=str(target.id),
        details={"old_role": old_role, "new_role": new_role.value, "target_email": target.email},
        created_at=dt.datetime.now(dt.timezone.utc),
    )
    db.add(audit)
    db.commit()

    return {"id": target.id, "email": target.email, "role": new_role.value}


@router.patch("/users/{uid}/status")
def toggle_user_status(
    uid: int,
    body: dict,
    user: User = Depends(require_role(RoleEnum.ADMIN)),
    db: Session = Depends(get_db),
):
    """Activate or deactivate a user account. Body: { "is_active": bool }"""
    target = db.query(User).filter(User.id == uid).first()
    if not target:
        raise HTTPException(status_code=404, detail="User not found.")
    if "is_active" not in body:
        raise HTTPException(status_code=400, detail="'is_active' boolean is required.")

    is_active = bool(body["is_active"])
    if target.id == user.id and not is_active:
        raise HTTPException(status_code=400, detail="Administrators cannot deactivate their own account.")

    target.is_active = is_active
    audit = PlatformAuditLog(
        actor_id=user.id,
        actor_email=user.email,
        action="USER_STATUS_CHANGED",
        target_type="user",
        target_id=str(target.id),
        details={"is_active": is_active, "target_email": target.email},
        created_at=dt.datetime.now(dt.timezone.utc),
    )
    db.add(audit)
    db.commit()

    return {"id": target.id, "email": target.email, "is_active": target.is_active}


# ── institution management ────────────────────────────────────────────────────

@router.get("/institutions", response_model=list[InstitutionAdminOut])
def list_institutions(
    user: User = Depends(require_role(RoleEnum.ADMIN)),
    db: Session = Depends(get_db),
):
    institutions = db.query(Institution).order_by(Institution.id).all()
    return [
        InstitutionAdminOut(
            id=inst.id,
            name=inst.name,
            type=inst.type,
            status=inst.status,
            reviewer_name=inst.reviewer.name if inst.reviewer else None,
            review_notes=inst.review_notes,
            reviewed_at=_format_utc(inst.reviewed_at),
            user_count=len(inst.users),
        )
        for inst in institutions
    ]


@router.post("/institutions", status_code=201)
def create_institution(
    body: dict,
    user: User = Depends(require_role(RoleEnum.ADMIN)),
    db: Session = Depends(get_db),
):
    """Register a new institution. Body: { "name": str, "type": str, "status": Optional[str] }"""
    name = (body.get("name") or "").strip()
    type_ = (body.get("type") or "").strip()
    status_ = (body.get("status") or "ACTIVE").strip().upper()
    if not name or not type_:
        raise HTTPException(status_code=400, detail="'name' and 'type' are required.")
    existing = db.query(Institution).filter(Institution.name == name).first()
    if existing:
        raise HTTPException(status_code=409, detail="An institution with that name already exists.")

    inst = Institution(name=name, type=type_, status=status_)
    db.add(inst)
    db.commit()
    db.refresh(inst)

    audit = PlatformAuditLog(
        actor_id=user.id,
        actor_email=user.email,
        action="INSTITUTION_REGISTERED",
        target_type="institution",
        target_id=str(inst.id),
        details={"name": inst.name, "type": inst.type, "status": inst.status},
        created_at=dt.datetime.now(dt.timezone.utc),
    )
    db.add(audit)
    db.commit()

    return {"id": inst.id, "name": inst.name, "type": inst.type, "status": inst.status}


@router.patch("/institutions/{iid}/status")
def update_institution_status(
    iid: int,
    body: dict,
    user: User = Depends(require_role(RoleEnum.ADMIN)),
    db: Session = Depends(get_db),
):
    """
    Review, approve, reject, or suspend an institution.
    Body: { "status": "ACTIVE"|"REJECTED"|"SUSPENDED"|"PENDING", "notes": Optional[str] }
    """
    inst = db.query(Institution).filter(Institution.id == iid).first()
    if not inst:
        raise HTTPException(status_code=404, detail="Institution not found.")
    new_status = (body.get("status") or "").upper()
    if new_status not in {"ACTIVE", "REJECTED", "SUSPENDED", "PENDING"}:
        raise HTTPException(status_code=400, detail="status must be ACTIVE, REJECTED, SUSPENDED, or PENDING.")

    notes = body.get("notes")
    old_status = inst.status
    now_utc = dt.datetime.now(dt.timezone.utc)

    inst.status = new_status
    inst.reviewer_id = user.id
    inst.review_notes = notes
    inst.reviewed_at = now_utc

    audit = PlatformAuditLog(
        actor_id=user.id,
        actor_email=user.email,
        action="INSTITUTION_STATUS_CHANGED",
        target_type="institution",
        target_id=str(inst.id),
        details={
            "old_status": old_status,
            "new_status": new_status,
            "institution_name": inst.name,
            "notes": notes,
        },
        created_at=now_utc,
    )
    db.add(audit)
    db.commit()

    return {
        "id": inst.id,
        "name": inst.name,
        "status": inst.status,
        "reviewer_id": inst.reviewer_id,
        "review_notes": inst.review_notes,
        "reviewed_at": _format_utc(inst.reviewed_at),
    }


# ── audit logs ───────────────────────────────────────────────────────────────

@router.get("/audit-logs")
def get_platform_audit_logs(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=500),
    action: Optional[str] = Query(None, description="Filter by action"),
    user: User = Depends(require_role(RoleEnum.ADMIN)),
    db: Session = Depends(get_db),
):
    """Retrieve platform governance audit trail (actor, action, target, timestamp, details)."""
    q = db.query(PlatformAuditLog)
    if action:
        q = q.filter(PlatformAuditLog.action == action)
    total = q.count()
    logs = q.order_by(PlatformAuditLog.created_at.desc()).offset(skip).limit(limit).all()

    return {
        "total": total,
        "skip": skip,
        "limit": limit,
        "items": [
            {
                "id": log.id,
                "actor_id": log.actor_id,
                "actor_email": log.actor_email,
                "action": log.action,
                "target_type": log.target_type,
                "target_id": log.target_id,
                "details": log.details,
                "created_at": _format_utc(log.created_at),
            }
            for log in logs
        ],
    }


@router.get("/assessment-corrections", response_model=list[AuditLogOut])
def get_assessment_audit_logs(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=500),
    user: User = Depends(require_role(RoleEnum.ADMIN)),
    db: Session = Depends(get_db),
):
    """Browse historical score correction audit trail."""
    logs = (
        db.query(AssessmentAuditLog)
        .order_by(AssessmentAuditLog.corrected_at.desc())
        .offset(skip)
        .limit(limit)
        .all()
    )
    return logs


# ── real-time training status & model tracking (Section 4.1) ─────────────────

@router.get("/model/training-status", response_model=ModelTrainingStatusOut)
def get_training_status(
    user: User = Depends(require_role(RoleEnum.ADMIN)),
    db: Session = Depends(get_db),
):
    """
    Returns genuine, persistent, timezone-aware training lifecycle metadata.
    Never fabricates historical training times.
    """
    meta = _get_persisted_training_metadata(db)
    return ModelTrainingStatusOut(**meta)


@router.get("/model-metrics")
def model_metrics(
    user: User = Depends(require_role(RoleEnum.ADMIN)),
    db: Session = Depends(get_db),
):
    if not METRICS_PATH.exists():
        raise HTTPException(status_code=404, detail="No centralized model metrics available yet.")
    centralized = json.loads(METRICS_PATH.read_text())

    fed_rounds_path = MODELS_DIR / "federated_rounds.json"
    federated = None
    if fed_rounds_path.exists():
        rounds = json.loads(fed_rounds_path.read_text())
        federated = rounds[-1]["global_metrics"] if rounds else None

    schema_info = None
    if SCHEMA_PATH.exists():
        schema_info = json.loads(SCHEMA_PATH.read_text())

    training_meta = _get_persisted_training_metadata(db)

    return {
        "centralized": centralized,
        "federated": federated,
        "feature_schema": schema_info,
        "training_metadata": training_meta,
        "model_trained_at": training_meta["last_successful_training_at"],
    }


# ── fairness ──────────────────────────────────────────────────────────────────

@router.get("/fairness")
def fairness_metrics(
    group_attribute: str = Query("CODE_GENDER", description="Protected group attribute to audit"),
    include_mitigation: bool = Query(True, description="Whether to include threshold-tuning mitigation"),
    user: User = Depends(require_role(RoleEnum.ADMIN)),
):
    from app.ml.splits import EVAL_HOLDOUT_PATH
    if not EVAL_HOLDOUT_PATH.exists() or not MODEL_PATH.exists():
        raise HTTPException(status_code=404, detail="Model or evaluation holdout set not available yet.")

    from app.ml.preprocessing import load_preprocessor, transform
    from app.ml.train import load_model, load_decision_threshold
    from app.fairness.fairness_eval import (
        evaluate_group_fairness, evaluate_fairness_mitigation, add_derived_fairness_groups,
    )

    holdout = pd.read_csv(EVAL_HOLDOUT_PATH)
    model = load_model()
    ct = load_preprocessor()
    probs = model.predict_proba(transform(ct, holdout))[:, 1]
    holdout = holdout.copy()
    threshold = load_decision_threshold()
    holdout["prob"] = probs
    holdout["pred"] = (probs >= threshold).astype(int)
    holdout = add_derived_fairness_groups(holdout)

    if group_attribute not in holdout.columns:
        raise HTTPException(
            status_code=404,
            detail=f"Protected attribute '{group_attribute}' not available in holdout dataset.",
        )

    primary_eval = evaluate_group_fairness(holdout, "TARGET", "pred", group_attribute)

    # Multi-attribute audit: also evaluate AGE_GROUP if auditing CODE_GENDER
    age_eval = None
    if "AGE_GROUP" in holdout.columns and group_attribute != "AGE_GROUP":
        age_eval = evaluate_group_fairness(holdout, "TARGET", "pred", "AGE_GROUP")

    mitigation = None
    if include_mitigation:
        mitigation = evaluate_fairness_mitigation(
            holdout, "TARGET", "prob", group_col=group_attribute, global_threshold=threshold
        )

    res = dict(primary_eval)
    res["secondary_attribute_eval"] = age_eval
    res["mitigation_experiment"] = mitigation
    return res


# ── model retraining & progress streaming ────────────────────────────────────

@router.get("/training-stream")
async def training_stream(user: User = Depends(require_role(RoleEnum.ADMIN))):
    """
    Real-time Server-Sent Events (SSE) stream for live ML training progress.
    """
    async def event_generator():
        q = training_progress.subscribe()
        try:
            # Emit latest current state on connect
            yield f"data: {json.dumps(training_progress.latest)}\n\n"
            while True:
                try:
                    event = await asyncio.wait_for(q.get(), timeout=15.0)
                    yield f"data: {json.dumps(event)}\n\n"
                except asyncio.TimeoutError:
                    yield f": ping\n\n"
        finally:
            training_progress.unsubscribe(q)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/train")
def trigger_retrain(
    user: User = Depends(require_role(RoleEnum.ADMIN)),
    db: Session = Depends(get_db),
):
    """
    Trigger centralized XGBoost model retraining (blocking, runs in-process).
    Records actual training started, completed, duration, metrics, emits live SSE progress,
    and audits action.
    """
    processed_path = MODELS_DIR.parent / "data" / "processed" / "applicant_dataset.csv"
    if not processed_path.exists():
        raise HTTPException(
            status_code=503,
            detail="Processed training dataset not found. Run the data pipeline first.",
        )

    try:
        import uuid
        run_id = f"run_{int(dt.datetime.now(dt.timezone.utc).timestamp())}_{uuid.uuid4().hex[:6]}"
        training_progress.emit("training_started", {
            "status": "running",
            "progress": 15,
            "message": "Initializing unified splits, repayment feedback & preprocessor",
            "run_id": run_id,
        })

        df = pd.read_csv(processed_path)
        training_progress.emit("training_progress", {
            "status": "running",
            "progress": 45,
            "message": "Fitting XGBoost with early stopping on train split",
            "run_id": run_id,
        })

        metrics = train_centralized(
            df,
            run_id=run_id,
            triggered_by=user.email,
            db=db,
        )

        training_progress.emit("training_progress", {
            "status": "running",
            "progress": 85,
            "message": "Fitting Platt calibrator and validating holdout metrics",
            "run_id": run_id,
        })

        # Audit
        audit = PlatformAuditLog(
            actor_id=user.id,
            actor_email=user.email,
            action="MODEL_RETRAINED",
            target_type="model",
            target_id=metrics.get("model_version"),
            details={
                "training_run_id": run_id,
                "training_duration_seconds": metrics.get("training_duration_seconds"),
                "pr_auc": metrics.get("pr_auc"),
                "roc_auc": metrics.get("roc_auc"),
                "balanced_accuracy": metrics.get("balanced_accuracy"),
            },
            created_at=dt.datetime.now(dt.timezone.utc),
        )
        db.add(audit)
        db.commit()

        meta = _get_persisted_training_metadata(db)
        training_progress.emit("training_completed", {
            "status": "succeeded",
            "progress": 100,
            "message": "Model trained, calibrated, and registered successfully",
            "run_id": run_id,
            "metrics": metrics,
        })

        return {
            "status": "success",
            "model_version": metrics.get("model_version"),
            "training_run_id": run_id,
            "metrics": metrics,
            "training_metadata": meta,
            "model_trained_at": meta["last_successful_training_at"],
        }
    except Exception as exc:
        if locals().get("run_id"):
            existing = (
                db.query(ModelTrainingRun)
                .filter(ModelTrainingRun.training_run_id == run_id)
                .first()
            )
            if not existing:
                db.add(ModelTrainingRun(
                    training_run_id=run_id,
                    model_version="xgb-centralized-v2",
                    training_status="failed",
                    training_started_at=dt.datetime.now(dt.timezone.utc),
                    training_completed_at=dt.datetime.now(dt.timezone.utc),
                    error_summary=str(exc),
                    triggered_by=user.email,
                ))
                db.commit()
        training_progress.emit("training_failed", {
            "status": "failed",
            "progress": 0,
            "message": str(exc),
            "run_id": locals().get("run_id"),
        })
        raise HTTPException(status_code=500, detail=f"Training failed: {exc}")


# ── health check ──────────────────────────────────────────────────────────────

@router.get("/health")
def detailed_health(
    user: User = Depends(require_role(RoleEnum.ADMIN)),
    db: Session = Depends(get_db),
):
    checks: dict = {}

    # DB connectivity
    try:
        db.execute(__import__("sqlalchemy").text("SELECT 1"))
        checks["database"] = "ok"
    except Exception as exc:
        checks["database"] = f"error: {exc}"

    # Model artifact
    checks["model_artifact"] = "ok" if MODEL_PATH.exists() else "missing"
    checks["model_metrics"]  = "ok" if METRICS_PATH.exists() else "missing"
    checks["feature_schema"] = "ok" if SCHEMA_PATH.exists() else "missing"

    # Preprocessor
    preprocessor_path = MODELS_DIR / "preprocessor.joblib"
    checks["preprocessor"] = "ok" if preprocessor_path.exists() else "missing"

    # Federated nodes / partitions
    from app.federated.server import _parse_client_env
    client_urls, _ = _parse_client_env()
    if client_urls:
        import httpx
        node_statuses = {}
        for cid, url in client_urls.items():
            try:
                resp = httpx.get(f"{url}/health", timeout=2.0)
                node_statuses[cid] = "ok" if resp.status_code == 200 else f"http_{resp.status_code}"
            except Exception:
                node_statuses[cid] = "unreachable"
        checks["federated_nodes"] = "ok" if all(v == "ok" for v in node_statuses.values()) else "degraded"
    else:
        fed_dir = MODELS_DIR.parent / "data" / "federated"
        fed_ok = (fed_dir / "bank_a_train.csv").exists()
        checks["federated_partitions"] = "ok" if fed_ok else "missing"

    meta = _get_persisted_training_metadata(db)
    all_ok = all(v == "ok" for v in checks.values())

    return {
        "overall": "healthy" if all_ok else "degraded",
        "checks":  checks,
        "training_metadata": meta,
        "model_trained_at": meta["last_successful_training_at"],
    }


# ── Model Registry & Promotion ────────────────────────────────────────────────

@router.get("/models")
def list_model_registry(
    user: User = Depends(require_role(RoleEnum.ADMIN)),
    db: Session = Depends(get_db),
):
    """Lists all centralized and federated models in the registry."""
    from app.ml.registry import get_model_registry
    return get_model_registry(db)


@router.post("/models/{version}/promote")
def promote_model_endpoint(
    version: str,
    user: User = Depends(require_role(RoleEnum.ADMIN)),
    db: Session = Depends(get_db),
):
    """
    Promotes a candidate model to CHAMPION and hot-reloads the inference cache.
    Fails loudly (503 Service Unavailable) if model loading fails.
    """
    from app.ml.registry import promote_model_to_champion

    try:
        result = promote_model_to_champion(version, db=db)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except RuntimeError as exc:
        # Loud failure: hot-reload or coupling error
        db.add(PlatformAuditLog(
            actor_id=user.id,
            actor_email=user.email,
            action="MODEL_PROMOTION_FAILED",
            target_type="MODEL",
            target_id=version,
            details={"error": str(exc)},
        ))
        db.commit()
        raise HTTPException(
            status_code=503,
            detail=f"Model promotion rejected or failed hot-reload: {exc}",
        )

    db.add(PlatformAuditLog(
        actor_id=user.id,
        actor_email=user.email,
        action="MODEL_PROMOTED",
        target_type="MODEL",
        target_id=version,
        details={"status": "CHAMPION"},
    ))
    db.commit()

    return result


@router.get("/training-logs")
def get_training_logs(
    limit: int = Query(50, ge=1, le=200),
    user: User = Depends(require_role(RoleEnum.ADMIN)),
    db: Session = Depends(get_db),
):
    """Returns persisted historical centralized model retraining logs from the database."""
    runs = (
        db.query(ModelTrainingRun)
        .order_by(ModelTrainingRun.training_started_at.desc())
        .limit(limit)
        .all()
    )
    return [
        {
            "training_run_id": r.training_run_id,
            "model_version": r.model_version,
            "training_status": r.training_status,
            "training_started_at": _format_utc(r.training_started_at),
            "training_completed_at": _format_utc(r.training_completed_at),
            "training_duration_seconds": r.training_duration_seconds,
            "dataset_version": r.dataset_version,
            "metrics": r.metrics,
            "error_summary": r.error_summary,
            "triggered_by": r.triggered_by,
        }
        for r in runs
    ]


@router.get("/federated-logs")
def get_federated_logs(
    limit: int = Query(100, ge=1, le=500),
    user: User = Depends(require_role(RoleEnum.ADMIN)),
    db: Session = Depends(get_db),
):
    """Returns persisted historical Federated Learning round logs from the database."""
    rounds = (
        db.query(FederatedRound)
        .order_by(FederatedRound.created_at.desc(), FederatedRound.round_number.desc())
        .limit(limit)
        .all()
    )
    return [
        {
            "id": r.id,
            "run_id": r.run_id,
            "round_number": r.round_number,
            "status": r.status,
            "global_model_version": r.global_model_version,
            "participating_clients": r.participating_clients or [],
            "metrics": r.metrics or {},
            "created_at": _format_utc(r.created_at),
        }
        for r in rounds
    ]


# ── Centralized Federated Learning Management ───────────────────────────────

from app.models.entities import FederatedOrchestrationRound, FederatedRoundParticipant
from app.services.federated_orchestration_service import (
    approve_federated_round,
    get_institution_federated_overview,
    publish_global_model,
    reject_federated_round,
    run_centralized_federated_round,
)


from pydantic import BaseModel

class CentralizedRoundCreateRequest(BaseModel):
    selected_institution_ids: list[int]
    min_participants: int = 2
    local_epochs: int = 1
    aggregation_strategy: str = "fedavg"


@router.get("/federated/institutions")
def list_federated_institutions_overview(
    _admin: User = Depends(require_role(RoleEnum.ADMIN)),
    db: Session = Depends(get_db),
):
    return get_institution_federated_overview(db)


@router.get("/federated/rounds")
def list_federated_orchestration_rounds(
    _admin: User = Depends(require_role(RoleEnum.ADMIN)),
    db: Session = Depends(get_db),
):
    rounds = (
        db.query(FederatedOrchestrationRound)
        .order_by(FederatedOrchestrationRound.round_number.desc())
        .all()
    )
    out = []
    for r in rounds:
        parts = (
            db.query(FederatedRoundParticipant)
            .filter(FederatedRoundParticipant.round_id == r.id)
            .all()
        )
        out.append({
            "id": r.id,
            "round_number": r.round_number,
            "status": r.status,
            "aggregation_strategy": r.aggregation_strategy,
            "min_participants": r.min_participants,
            "local_epochs": r.local_epochs,
            "global_model_version": r.global_model_version,
            "global_metrics": r.global_metrics or {},
            "created_at": _format_utc(r.created_at),
            "completed_at": _format_utc(r.completed_at) if r.completed_at else None,
            "participants": [
                {
                    "institution_id": p.institution_id,
                    "status": p.status,
                    "sample_count": p.sample_count,
                    "weight_dim": p.weight_dim,
                    "rejection_reason": p.rejection_reason,
                }
                for p in parts
            ],
        })
    return out


@router.post("/federated/rounds")
def create_and_run_federated_round(
    req: CentralizedRoundCreateRequest,
    _admin: User = Depends(require_role(RoleEnum.ADMIN)),
    db: Session = Depends(get_db),
):
    try:
        r = run_centralized_federated_round(
            db,
            selected_institution_ids=req.selected_institution_ids,
            min_participants=req.min_participants,
            local_epochs=req.local_epochs,
            aggregation_strategy=req.aggregation_strategy,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "id": r.id,
        "round_number": r.round_number,
        "status": r.status,
        "global_model_version": r.global_model_version,
        "global_metrics": r.global_metrics or {},
    }


@router.post("/federated/rounds/{round_id}/approve")
def approve_round(
    round_id: int,
    _admin: User = Depends(require_role(RoleEnum.ADMIN)),
    db: Session = Depends(get_db),
):
    try:
        r = approve_federated_round(db, round_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"id": r.id, "status": r.status, "global_model_version": r.global_model_version}


@router.post("/federated/rounds/{round_id}/reject")
def reject_round(
    round_id: int,
    _admin: User = Depends(require_role(RoleEnum.ADMIN)),
    db: Session = Depends(get_db),
):
    try:
        r = reject_federated_round(db, round_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"id": r.id, "status": r.status}


@router.post("/federated/rounds/{round_id}/publish")
def publish_round_global_model(
    round_id: int,
    admin: User = Depends(require_role(RoleEnum.ADMIN)),
    db: Session = Depends(get_db),
):
    try:
        deps = publish_global_model(db, round_id, admin.id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "status": "published",
        "deployments_count": len(deps),
        "global_model_version": deps[0].global_model_version if deps else None,
    }
