"""Institution-isolated dataset validation, local model training, and FedAvg update extraction."""
from __future__ import annotations

import datetime as dt
import io
import json
import logging
from pathlib import Path
from typing import Any

logger = logging.getLogger("credai.training")

import joblib
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    accuracy_score,
    average_precision_score,
    brier_score_loss,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
)
from sklearn.model_selection import train_test_split
from sqlalchemy.orm import Session
from xgboost import XGBClassifier

from app.ml.preprocessing import ALL_FEATURES, build_pipeline, transform
from app.models.entities import InstitutionDataset, InstitutionLocalModel
from app.storage import get_institution_dirs, safe_join

TARGET_COLUMN = "TARGET"
SUPPORTED_ALGORITHMS = {"logistic_regression", "xgboost"}


def validate_and_store_dataset(
    db: Session,
    institution_id: int,
    filename: str,
    content: bytes,
    base_dir: Path | None = None,
) -> InstitutionDataset:
    errors: list[str] = []
    try:
        df = pd.read_csv(io.BytesIO(content))
    except Exception as exc:
        raise ValueError(f"Invalid CSV file: {exc}") from exc

    if len(df) < 20:
        errors.append(f"Dataset has {len(df)} rows; at least 20 rows are required for stratified training.")

    missing_cols = [c for c in ALL_FEATURES + [TARGET_COLUMN] if c not in df.columns]
    if missing_cols:
        errors.append(f"Missing required columns: {missing_cols[:10]}")

    if TARGET_COLUMN in df.columns:
        unique_targets = set(df[TARGET_COLUMN].dropna().unique().tolist())
        if not unique_targets.issubset({0, 1}) or len(unique_targets) < 2:
            errors.append("TARGET column must contain both 0 and 1 classes.")

    status = "VALID" if not errors else "INVALID"
    dirs = get_institution_dirs(institution_id, base_models_dir=base_dir)
    safe_name = Path(filename).name.replace(" ", "_")
    dest = safe_join(dirs["datasets"], safe_name)
    dest.write_bytes(content)
    logger.info("Dataset uploaded | institution_id=%s filename=%s rows=%s status=%s", institution_id, safe_name, len(df), status)

    existing = (
        db.query(InstitutionDataset)
        .filter(InstitutionDataset.institution_id == institution_id, InstitutionDataset.filename == safe_name)
        .first()
    )
    if existing:
        existing.file_path = str(dest)
        existing.row_count = int(len(df))
        existing.feature_columns = list(df.columns)
        existing.validation_status = status
        existing.validation_errors = errors
        db.commit()
        db.refresh(existing)
        return existing

    ds = InstitutionDataset(
        institution_id=institution_id,
        filename=safe_name,
        file_path=str(dest),
        row_count=int(len(df)),
        feature_columns=list(df.columns),
        validation_status=status,
        validation_errors=errors,
    )
    db.add(ds)
    db.commit()
    db.refresh(ds)
    return ds


def _compute_metrics(y_true: np.ndarray, y_prob: np.ndarray, threshold: float = 0.5) -> dict[str, Any]:
    y_pred = (y_prob >= threshold).astype(int)
    cm = confusion_matrix(y_true, y_pred, labels=[0, 1]).tolist()
    return {
        "accuracy": round(float(accuracy_score(y_true, y_pred)), 4),
        "precision": round(float(precision_score(y_true, y_pred, zero_division=0)), 4),
        "recall": round(float(recall_score(y_true, y_pred, zero_division=0)), 4),
        "f1": round(float(f1_score(y_true, y_pred, zero_division=0)), 4),
        "roc_auc": round(float(roc_auc_score(y_true, y_prob)), 4),
        "pr_auc": round(float(average_precision_score(y_true, y_prob)), 4),
        "brier_score": round(float(brier_score_loss(y_true, y_prob)), 4),
        "confusion_matrix": cm,
    }


def train_institution_local_model(
    db: Session,
    institution_id: int,
    dataset_id: int,
    algorithm: str = "logistic_regression",
    hyperparameters: dict[str, Any] | None = None,
    base_dir: Path | None = None,
) -> InstitutionLocalModel:
    if algorithm not in SUPPORTED_ALGORITHMS:
        raise ValueError(f"Unsupported algorithm '{algorithm}'. Choose from {sorted(SUPPORTED_ALGORITHMS)}.")

    ds = (
        db.query(InstitutionDataset)
        .filter(InstitutionDataset.id == dataset_id, InstitutionDataset.institution_id == institution_id)
        .first()
    )
    if not ds:
        raise ValueError("Dataset not found for this institution.")
    if ds.validation_status != "VALID":
        raise ValueError(f"Dataset failed validation: {ds.validation_errors}")

    df = pd.read_csv(ds.file_path)
    X_df = df[ALL_FEATURES]
    y = df[TARGET_COLUMN].astype(int).to_numpy()

    X_train_df, X_val_df, y_train, y_val = train_test_split(
        X_df, y, test_size=0.2, random_state=42, stratify=y
    )

    ct = build_pipeline()
    X_train = ct.fit_transform(X_train_df)
    X_val = transform(ct, X_val_df)

    hp = hyperparameters or {}
    if algorithm == "logistic_regression":
        c_val = float(hp.get("C", 1.0))
        max_iter = int(hp.get("max_iter", 500))
        model = LogisticRegression(C=c_val, max_iter=max_iter, class_weight="balanced", random_state=42)
        model.fit(X_train, y_train)
        eligible_for_federation = True
        weight_dim = int(model.coef_.shape[1] + 1)
    else:
        n_estimators = int(hp.get("n_estimators", 100))
        max_depth = int(hp.get("max_depth", 4))
        lr = float(hp.get("learning_rate", 0.1))
        model = XGBClassifier(
            n_estimators=n_estimators,
            max_depth=max_depth,
            learning_rate=lr,
            eval_metric="logloss",
            random_state=42,
        )
        model.fit(X_train, y_train)
        eligible_for_federation = False
        weight_dim = None

    y_prob = model.predict_proba(X_val)[:, 1]
    metrics = _compute_metrics(y_val, y_prob)

    dirs = get_institution_dirs(institution_id, base_models_dir=base_dir)
    ts = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d%H%M%S%f")
    version = f"inst-{institution_id}-{algorithm[:3]}-{ts}"
    model_path = safe_join(dirs["models"], f"{version}_model.joblib")
    prep_path = safe_join(dirs["preprocessing"], f"{version}_prep.joblib")
    hist_path = safe_join(dirs["training_history"], f"{version}_history.json")
    joblib.dump(model, model_path)
    joblib.dump(ct, prep_path)
    hist_path.write_text(json.dumps({
        "version": version,
        "institution_id": institution_id,
        "algorithm": algorithm,
        "sample_count": int(len(X_train)),
        "metrics": metrics,
        "eligible_for_federation": eligible_for_federation,
        "created_at": ts,
    }, indent=2))
    logger.info(
        "Local model trained | institution_id=%s version=%s algorithm=%s roc_auc=%s eligible=%s",
        institution_id, version, algorithm, metrics.get("roc_auc"), eligible_for_federation,
    )

    local_model = InstitutionLocalModel(
        institution_id=institution_id,
        dataset_id=ds.id,
        version=version,
        algorithm=algorithm,
        status="COMPLETED",
        artifact_path=str(model_path),
        preprocessor_path=str(prep_path),
        metrics=metrics,
        hyperparameters=hp,
        sample_count=int(len(X_train)),
        weight_dim=weight_dim,
        is_active=False,
        eligible_for_federation=eligible_for_federation,
    )
    db.add(local_model)
    db.commit()
    db.refresh(local_model)
    return local_model


def extract_federated_update(local_model: InstitutionLocalModel) -> dict[str, Any]:
    """Extracts compatible FedAvg weights (never raw customer records)."""
    if not local_model.eligible_for_federation or local_model.algorithm != "logistic_regression":
        raise ValueError(
            f"Model '{local_model.version}' ({local_model.algorithm}) is not FedAvg-compatible. "
            "Only logistic_regression models can be averaged via FedAvg."
        )
    model = joblib.load(local_model.artifact_path)
    if not hasattr(model, "coef_") or not hasattr(model, "intercept_"):
        raise ValueError("Model artifact missing coef_ / intercept_ parameters.")
    return {
        "institution_id": local_model.institution_id,
        "local_model_id": local_model.id,
        "sample_count": int(local_model.sample_count),
        "coef": model.coef_.ravel().tolist(),
        "intercept": float(model.intercept_.ravel()[0]),
        "weight_dim": int(model.coef_.shape[1] + 1),
    }
