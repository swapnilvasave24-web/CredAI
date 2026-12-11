from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.database.db import get_db
from app.models.entities import User, RoleEnum, FederatedRound, ModelVersion, PlatformAuditLog
from app.auth.security import require_role, get_current_user
from app.schemas.schemas import FederatedTrainRequest
from app.federated.server import run_federated_training

router = APIRouter(prefix="/federated", tags=["federated"])


@router.post("/train")
def start_federated_training(
    req: FederatedTrainRequest,
    user: User = Depends(require_role(RoleEnum.ADMIN)),
    db: Session = Depends(get_db),
):
    """
    Runs production-grade FedAvg training with isolated workers,
    Differential Privacy perturbation, holdout evaluation, and Model Registry registration.
    """
    try:
        round_logs = run_federated_training(
            n_rounds=req.rounds,
            local_epochs=req.local_epochs,
            model_family=req.model_family,
            clip_norm=req.clip_norm,
            noise_multiplier=req.noise_multiplier,
            early_stopping_patience=req.early_stopping_patience,
            db=db,
        )
    except FileNotFoundError as exc:
        db.add(PlatformAuditLog(
            actor_id=user.id,
            actor_email=user.email,
            action="FEDERATED_TRAINING_FAILED",
            target_type="federated_model",
            target_id=req.model_family,
            details={"error": str(exc)},
        ))
        db.commit()
        raise HTTPException(
            status_code=503,
            detail=f"Federated client datasets or preprocessor not found: {exc}",
        )
    except Exception as exc:
        db.add(PlatformAuditLog(
            actor_id=user.id,
            actor_email=user.email,
            action="FEDERATED_TRAINING_FAILED",
            target_type="federated_model",
            target_id=req.model_family,
            details={"error": str(exc)},
        ))
        db.commit()
        raise HTTPException(status_code=500, detail=f"Federated training run failed: {exc}")

    final_log = round_logs[-1]
    run_id = final_log.get("run_id", "default_run")
    version_str = final_log.get("global_model_version", f"fedavg-{run_id[:8]}")

    db.add(PlatformAuditLog(
        actor_id=user.id,
        actor_email=user.email,
        action="FEDERATED_TRAINING_COMPLETED",
        target_type="federated_model",
        target_id=version_str,
        details={
            "run_id": run_id,
            "model_family": req.model_family,
            "rounds": len(round_logs),
            "pr_auc": final_log.get("global_metrics", {}).get("pr_auc"),
            "roc_auc": final_log.get("global_metrics", {}).get("roc_auc"),
        },
    ))
    db.commit()

    return {
        "message": f"Federated training completed: {len(round_logs)} rounds ({req.model_family}).",
        "run_id": run_id,
        "model_family": req.model_family,
        "global_model_version": version_str,
        "final_global_metrics": final_log["global_metrics"],
        "differential_privacy": final_log.get("differential_privacy"),
    }


@router.get("/status")
def federated_status(
    run_id: Optional[str] = Query(None, description="Explicit run_id to inspect"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Returns federated training status.
    If run_id is supplied, returns status for that run.
    Otherwise returns status for the latest run.
    """
    query = db.query(FederatedRound)
    if run_id:
        query = query.filter(FederatedRound.run_id == run_id)
    latest = query.order_by(FederatedRound.id.desc()).first()

    if not latest:
        return {
            "status": "NOT_STARTED",
            "run_id": None,
            "latest_round": None,
            "global_model_version": None,
            "global_metrics": None,
            "participating_clients": [],
        }

    metrics = latest.metrics or {}
    return {
        "status": latest.status,
        "run_id": latest.run_id,
        "latest_round": latest.round_number,
        "global_model_version": latest.global_model_version,
        "global_metrics": metrics.get("global_metrics"),
        "differential_privacy": metrics.get("differential_privacy"),
        "participating_clients": latest.participating_clients,
    }


@router.get("/rounds")
def federated_rounds(
    run_id: Optional[str] = Query(None, description="Explicit run_id to inspect"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Returns round telemetry keyed by (run_id, round_number).
    Reads from the explicit run_id if provided, otherwise latest active run.
    """
    query = db.query(FederatedRound)
    if run_id:
        query = query.filter(FederatedRound.run_id == run_id)
    else:
        # Determine latest run_id
        latest_record = db.query(FederatedRound).order_by(FederatedRound.id.desc()).first()
        if latest_record:
            query = query.filter(FederatedRound.run_id == latest_record.run_id)

    rounds = query.order_by(FederatedRound.round_number.asc()).all()

    return [
        {
            "run_id": r.run_id,
            "round_number": r.round_number,
            "status": r.status,
            "global_model_version": r.global_model_version,
            "participating_clients": r.participating_clients,
            "metrics": r.metrics,
            "created_at": r.created_at,
        }
        for r in rounds
    ]
