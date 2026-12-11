"""Centralized Federated Learning orchestration service for Admin."""
from __future__ import annotations

import datetime as dt
import json
import logging
from pathlib import Path
from typing import Any

logger = logging.getLogger("credai.federated")

import joblib
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sqlalchemy.orm import Session

from app.ml.preprocessing import ALL_FEATURES, transform

TARGET_COLUMN = "TARGET"
from app.models.entities import (
    FederatedOrchestrationRound,
    FederatedRoundParticipant,
    GlobalModelDeployment,
    Institution,
    InstitutionLocalModel,
)
from app.services.institution_training_service import _compute_metrics, extract_federated_update
from app.storage import DATA_DIR, get_global_federated_dirs, safe_join


def get_institution_federated_overview(db: Session) -> list[dict[str, Any]]:
    institutions = db.query(Institution).order_by(Institution.id.asc()).all()
    out = []
    for inst in institutions:
        latest_model = (
            db.query(InstitutionLocalModel)
            .filter(InstitutionLocalModel.institution_id == inst.id)
            .order_by(InstitutionLocalModel.created_at.desc())
            .first()
        )
        latest_deploy = (
            db.query(GlobalModelDeployment)
            .filter(GlobalModelDeployment.institution_id == inst.id, GlobalModelDeployment.status == "DEPLOYED")
            .order_by(GlobalModelDeployment.deployed_at.desc())
            .first()
        )
        out.append({
            "institution_id": inst.id,
            "institution_name": inst.name,
            "institution_type": inst.institution_type,
            "status": inst.status,
            "latest_local_model_id": latest_model.id if latest_model else None,
            "latest_local_version": latest_model.version if latest_model else None,
            "latest_algorithm": latest_model.algorithm if latest_model else None,
            "eligible_for_federation": bool(latest_model.eligible_for_federation) if latest_model else False,
            "sample_count": latest_model.sample_count if latest_model else 0,
            "local_metrics": latest_model.metrics if latest_model else None,
            "deployed_global_version": latest_deploy.global_model_version if latest_deploy else None,
        })
    return out


def _evaluate_global_lr(
    coef: np.ndarray,
    intercept: float,
    preprocessor_path: str,
) -> dict[str, Any]:
    ct = joblib.load(preprocessor_path)
    eval_csv = DATA_DIR / "synthetic_home_credit.csv"
    if not eval_csv.exists():
        return {"note": "Global evaluation dataset not found; aggregation succeeded."}
    df = pd.read_csv(eval_csv).tail(2000)
    X_eval = transform(ct, df[ALL_FEATURES])
    y_eval = df[TARGET_COLUMN].astype(int).to_numpy()

    lr = LogisticRegression()
    lr.classes_ = np.array([0, 1])
    lr.coef_ = coef.reshape(1, -1)
    lr.intercept_ = np.array([intercept])
    y_prob = lr.predict_proba(X_eval)[:, 1]
    return _compute_metrics(y_eval, y_prob)


def run_centralized_federated_round(
    db: Session,
    selected_institution_ids: list[int],
    min_participants: int = 2,
    local_epochs: int = 1,
    aggregation_strategy: str = "fedavg",
    base_dir: Path | None = None,
) -> FederatedOrchestrationRound:
    if aggregation_strategy != "fedavg":
        raise ValueError("Only 'fedavg' aggregation_strategy is supported.")
    if len(selected_institution_ids) < min_participants:
        raise ValueError(
            f"Selected {len(selected_institution_ids)} institutions, but min_participants={min_participants}."
        )

    prev_count = db.query(FederatedOrchestrationRound).count()
    fed_round = FederatedOrchestrationRound(
        round_number=prev_count + 1,
        status="CREATED",
        aggregation_strategy=aggregation_strategy,
        min_participants=min_participants,
        local_epochs=local_epochs,
        selected_institution_ids=selected_institution_ids,
    )
    db.add(fed_round)
    db.commit()
    db.refresh(fed_round)

    valid_updates: list[dict[str, Any]] = []
    ref_dim: int | None = None
    ref_prep_path: str | None = None

    for inst_id in selected_institution_ids:
        latest_model = (
            db.query(InstitutionLocalModel)
            .filter(InstitutionLocalModel.institution_id == inst_id)
            .order_by(InstitutionLocalModel.created_at.desc())
            .first()
        )
        if not latest_model:
            db.add(FederatedRoundParticipant(
                round_id=fed_round.id,
                institution_id=inst_id,
                status="REJECTED",
                rejection_reason="No local model trained for this institution.",
            ))
            continue

        try:
            upd = extract_federated_update(latest_model)
        except ValueError as exc:
            db.add(FederatedRoundParticipant(
                round_id=fed_round.id,
                institution_id=inst_id,
                local_model_id=latest_model.id,
                status="REJECTED",
                rejection_reason=str(exc),
            ))
            continue

        if ref_dim is None:
            ref_dim = upd["weight_dim"]
            ref_prep_path = latest_model.preprocessor_path
        elif upd["weight_dim"] != ref_dim:
            db.add(FederatedRoundParticipant(
                round_id=fed_round.id,
                institution_id=inst_id,
                local_model_id=latest_model.id,
                status="REJECTED",
                weight_dim=upd["weight_dim"],
                rejection_reason=f"Dimension mismatch: expected {ref_dim}, got {upd['weight_dim']}.",
            ))
            continue

        valid_updates.append(upd)
        db.add(FederatedRoundParticipant(
            round_id=fed_round.id,
            institution_id=inst_id,
            local_model_id=latest_model.id,
            status="AGGREGATED",
            sample_count=upd["sample_count"],
            weight_dim=upd["weight_dim"],
        ))

    if len(valid_updates) < min_participants:
        fed_round.status = "REJECTED"
        fed_round.completed_at = dt.datetime.now(dt.timezone.utc)
        db.commit()
        db.refresh(fed_round)
        raise ValueError(
            f"Only {len(valid_updates)} compatible updates received; min_participants={min_participants} required."
        )

    total_samples = sum(u["sample_count"] for u in valid_updates)
    avg_coef = sum(
        np.array(u["coef"], dtype=float) * (u["sample_count"] / total_samples)
        for u in valid_updates
    )
    avg_intercept = sum(
        float(u["intercept"]) * (u["sample_count"] / total_samples)
        for u in valid_updates
    )

    fed_dirs = get_global_federated_dirs(base_models_dir=base_dir)
    ts = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d%H%M%S%f")
    global_version = f"global-fedavg-r{fed_round.round_number}-{ts}"
    global_path = safe_join(fed_dirs["global_models"], f"{global_version}.joblib")
    joblib.dump(
        {
            "coef": avg_coef.tolist(),
            "intercept": avg_intercept,
            "weight_dim": ref_dim,
            "version": global_version,
            "preprocessor_path": ref_prep_path,
        },
        global_path,
    )

    metrics = _evaluate_global_lr(avg_coef, avg_intercept, ref_prep_path) if ref_prep_path else {}
    round_meta_path = safe_join(fed_dirs["rounds"], f"round_{fed_round.round_number}_{ts}.json")
    round_meta_path.write_text(json.dumps({
        "round_id": fed_round.id,
        "round_number": fed_round.round_number,
        "global_model_version": global_version,
        "participants": [u["institution_id"] for u in valid_updates],
        "metrics": metrics,
    }, indent=2))
    logger.info(
        "Federated round aggregated | round_id=%s version=%s participants=%s roc_auc=%s",
        fed_round.id, global_version, [u["institution_id"] for u in valid_updates], metrics.get("roc_auc"),
    )

    fed_round.status = "AGGREGATED"
    fed_round.global_model_version = global_version
    fed_round.global_artifact_path = str(global_path)
    fed_round.global_metrics = metrics
    fed_round.completed_at = dt.datetime.now(dt.timezone.utc)
    db.commit()
    db.refresh(fed_round)
    return fed_round


def approve_federated_round(db: Session, round_id: int) -> FederatedOrchestrationRound:
    fed_round = db.query(FederatedOrchestrationRound).filter(FederatedOrchestrationRound.id == round_id).first()
    if not fed_round:
        raise ValueError("Federated round not found.")
    if fed_round.status not in {"AGGREGATED", "APPROVED"}:
        raise ValueError(f"Cannot approve round in status '{fed_round.status}'.")
    fed_round.status = "APPROVED"
    db.commit()
    db.refresh(fed_round)
    return fed_round


def reject_federated_round(db: Session, round_id: int) -> FederatedOrchestrationRound:
    fed_round = db.query(FederatedOrchestrationRound).filter(FederatedOrchestrationRound.id == round_id).first()
    if not fed_round:
        raise ValueError("Federated round not found.")
    fed_round.status = "REJECTED"
    db.commit()
    db.refresh(fed_round)
    return fed_round


def publish_global_model(db: Session, round_id: int, admin_user_id: int) -> list[GlobalModelDeployment]:
    fed_round = db.query(FederatedOrchestrationRound).filter(FederatedOrchestrationRound.id == round_id).first()
    if not fed_round:
        raise ValueError("Federated round not found.")
    if fed_round.status != "APPROVED":
        raise ValueError("Global model must be APPROVED before publishing to institutions.")

    participants = (
        db.query(FederatedRoundParticipant)
        .filter(FederatedRoundParticipant.round_id == round_id, FederatedRoundParticipant.status == "AGGREGATED")
        .all()
    )
    deployments: list[GlobalModelDeployment] = []
    for p in participants:
        db.query(GlobalModelDeployment).filter(
            GlobalModelDeployment.institution_id == p.institution_id,
            GlobalModelDeployment.status == "DEPLOYED",
        ).update({"status": "SUPERSEDED"})
        dep = GlobalModelDeployment(
            global_model_version=fed_round.global_model_version,
            round_id=round_id,
            institution_id=p.institution_id,
            deployed_by_user_id=admin_user_id,
            status="DEPLOYED",
        )
        db.add(dep)
        deployments.append(dep)

    fed_round.status = "DEPLOYED"
    db.commit()
    for dep in deployments:
        db.refresh(dep)
    return deployments


def rollback_global_model_deployment(
    db: Session,
    institution_id: int,
    target_version: str,
) -> GlobalModelDeployment:
    """Deactivates current deployment and rolls back to a previous approved deployment."""
    target = (
        db.query(GlobalModelDeployment)
        .filter(
            GlobalModelDeployment.institution_id == institution_id,
            GlobalModelDeployment.global_model_version == target_version,
        )
        .order_by(GlobalModelDeployment.deployed_at.desc())
        .first()
    )
    if not target:
        raise ValueError(f"Deployment '{target_version}' not found for institution {institution_id}.")

    fed_round = db.query(FederatedOrchestrationRound).filter(FederatedOrchestrationRound.id == target.round_id).first()
    if not fed_round or fed_round.status not in {"APPROVED", "DEPLOYED"}:
        raise ValueError(f"Target version '{target_version}' is not from an approved round.")

    db.query(GlobalModelDeployment).filter(
        GlobalModelDeployment.institution_id == institution_id,
        GlobalModelDeployment.status == "DEPLOYED",
    ).update({"status": "ROLLED_BACK"})
    target.status = "DEPLOYED"
    db.commit()
    db.refresh(target)
    logger.info("Rolled back global model | institution_id=%s target_version=%s", institution_id, target_version)
    return target
