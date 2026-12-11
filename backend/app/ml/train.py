"""
Centralized XGBoost training with production-grade practices:
  - Unified disjoint splits (shared with federated pipeline)
  - Separate train_fit / early_stop / calibration / threshold splits (zero validation reuse)
  - Stratified 5-fold CV hyperparameter tuning optimizing PR-AUC (average precision)
  - Early stopping on aucpr using dedicated early_stop validation split
  - Platt calibration (sigmoid scaling) on dedicated calibration split
  - Explicit business-rule threshold selection on dedicated threshold split (no [0.15, 0.50] hard clip)
  - 95% bootstrap confidence intervals + Majority & LogisticRegression baselines on untouched holdout
  - Preprocessor artifact versioning & coupling verification
  - SHAP background set sampled strictly from training split (never holdout)
  - Comprehensive Model Card generation
"""
import json
import warnings
from pathlib import Path
from typing import Dict, Optional, Tuple

import joblib
import numpy as np
import pandas as pd
import xgboost as xgb
import sklearn
from sklearn.model_selection import RandomizedSearchCV, StratifiedKFold, train_test_split

from app.config import settings
from app.ml.preprocessing import (
    fit_and_save, transform, load_preprocessor, TARGET_COL, ID_COL,
    NUMERIC_FEATURES, CATEGORICAL_FEATURES, ALL_FEATURES,
    compute_preprocessor_hash, validate_preprocessor_coupling,
)
from app.ml.splits import create_or_load_splits, SPLIT_META_PATH
from app.ml.calibration import fit_calibrated_model, compute_calibration_diagnostics
from app.ml.drift import build_drift_reference, evaluate_dataset_drift
from app.ml.metrics import (
    evaluate_predictions,
    select_decision_threshold,
    compute_baselines,
)
from app.ml.model_card import generate_model_card
from app.fairness.fairness_eval import evaluate_group_fairness

warnings.filterwarnings("ignore", category=UserWarning)

ROOT = Path(__file__).resolve().parents[3]
MODELS_DIR = ROOT / "models"
MODELS_DIR.mkdir(parents=True, exist_ok=True)
MODEL_PATH = MODELS_DIR / "xgb_centralized.joblib"
METRICS_PATH = MODELS_DIR / "centralized_metrics.json"
SCHEMA_PATH = MODELS_DIR / "feature_schema.json"
SHAP_BG_PATH = MODELS_DIR / "shap_background.csv"

MODEL_VERSION = "xgb-centralized-v2"
SEED = 42

DEFAULT_XGB_PARAMS = {
    "n_estimators": 500,
    "max_depth": 5,
    "learning_rate": 0.04,
    "subsample": 0.8,
    "colsample_bytree": 0.75,
    "min_child_weight": 5,
    "gamma": 0.1,
    "reg_alpha": 0.05,
    "reg_lambda": 1.5,
    "eval_metric": "aucpr",
    "random_state": SEED,
    "n_jobs": -1,
}

XGB_PARAM_DISTRIBUTIONS = {
    "max_depth": [3, 4, 5, 6],
    "learning_rate": [0.02, 0.04, 0.06, 0.08],
    "subsample": [0.7, 0.8, 0.9],
    "colsample_bytree": [0.65, 0.75, 0.85],
    "min_child_weight": [3, 5, 10],
    "gamma": [0.0, 0.1, 0.2],
    "reg_alpha": [0.01, 0.05, 0.2],
    "reg_lambda": [1.0, 1.5, 3.0],
}

EARLY_STOPPING_ROUNDS = 50


def ingest_repayment_feedback(train_pool_df: pd.DataFrame, db) -> Tuple[pd.DataFrame, int]:
    """
    Ingest real loan repayment outcomes (labels) into the training pool.
    Guarantees that evaluation holdout is never contaminated.
    """
    if db is None:
        return train_pool_df, 0
    try:
        from app.models.entities import LoanRepaymentOutcome, CreditAssessment
        repayments = (
            db.query(LoanRepaymentOutcome)
            .join(CreditAssessment, LoanRepaymentOutcome.assessment_id == CreditAssessment.id)
            .all()
        )
        if not repayments:
            return train_pool_df, 0

        feedback_rows = []
        for r in repayments:
            assess = r.assessment
            if not assess or not assess.applicant:
                continue
            prof = assess.applicant
            fin = prof.financial_profile
            if not fin:
                continue

            row_dict = {
                ID_COL: 900000 + r.id,
                TARGET_COL: r.label_default,
                "AMT_INCOME_TOTAL": (fin.monthly_income * 12) if fin.monthly_income else 300000.0,
                "AMT_CREDIT": fin.requested_credit_amount or 500000.0,
                "AMT_ANNUITY": fin.monthly_annuity or 25000.0,
                "EXT_SOURCE_1": fin.ext_source_1 or 0.5,
                "EXT_SOURCE_2": fin.ext_source_2 or 0.5,
                "EXT_SOURCE_3": fin.ext_source_3 or 0.5,
                "BUREAU_LOAN_COUNT": fin.bureau_loan_count or 0,
                "BUREAU_OVERDUE_RATIO": fin.bureau_overdue_ratio or 0.0,
                "PREV_APPLICATION_COUNT": fin.prev_application_count or 0,
                "PREV_APPROVAL_RATE": fin.prev_approval_rate or 0.5,
                "INSTALLMENT_LATE_RATIO": fin.installment_late_ratio or 0.0,
                "INSTALLMENT_AVG_DAYS_LATE": fin.installment_avg_days_late or 0.0,
                "DEBT_TO_INCOME": (fin.monthly_annuity / fin.monthly_income) if (fin.monthly_income and fin.monthly_annuity) else 0.2,
                "ANNUITY_TO_INCOME": (fin.monthly_annuity / fin.monthly_income) if (fin.monthly_income and fin.monthly_annuity) else 0.2,
                "CREDIT_TERM": (fin.requested_credit_amount / fin.monthly_annuity) if (fin.requested_credit_amount and fin.monthly_annuity) else 24.0,
                "EMPLOYED_YEARS": prof.employment_years or 3.0,
                "AGE_YEARS": prof.age or 35.0,
                "EMPLOYED_TO_AGE_RATIO": ((prof.employment_years or 3.0) / (prof.age or 35.0)),
                "NAME_EDUCATION_TYPE": prof.education_level or "Secondary / secondary special",
                "NAME_FAMILY_STATUS": prof.family_status or "Married",
                "NAME_HOUSING_TYPE": prof.housing_type or "House / apartment",
                "NAME_INCOME_TYPE": prof.employment_type or "Working",
                "CODE_GENDER": "M",
                "syn_upi_txn_count_monthly": fin.syn_upi_txn_count_monthly or 25.0,
                "syn_avg_txn_amount": fin.syn_avg_txn_amount or 850.0,
                "syn_txn_consistency": fin.syn_txn_consistency or 0.8,
                "syn_utility_payment_reliability": fin.syn_utility_payment_reliability or 0.9,
                "syn_monthly_savings_rate": fin.syn_monthly_savings_rate or 0.15,
                "syn_income_stability_score": fin.syn_income_stability_score or 0.85,
            }
            feedback_rows.append(row_dict)

        if feedback_rows:
            f_df = pd.DataFrame(feedback_rows)
            augmented = pd.concat([train_pool_df, f_df], ignore_index=True)
            return augmented, len(feedback_rows)
    except Exception as exc:
        warnings.warn(f"Failed to ingest repayment feedback: {exc}")
    return train_pool_df, 0


def _safe_stratified_split(df: pd.DataFrame, test_size: float, seed: int) -> Tuple[pd.DataFrame, pd.DataFrame]:
    if TARGET_COL in df.columns and df[TARGET_COL].nunique() > 1:
        min_count = int(df[TARGET_COL].value_counts().min())
        if min_count >= 2:
            return train_test_split(df, test_size=test_size, random_state=seed, stratify=df[TARGET_COL])
    return train_test_split(df, test_size=test_size, random_state=seed)


def split_data(
    df: pd.DataFrame,
    db=None,
) -> Tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """
    Splits data cleanly using the unified split definition without validation reuse:
      - train_fit_df  (60% of train_pool): preprocessor, 5-fold CV tuning & XGBoost fit
      - early_stop_df (15% of train_pool): XGBoost early stopping on aucpr
      - calib_df      (15% of train_pool): Platt probability calibration
      - thresh_df     (10% of train_pool): Business-rule decision threshold selection
      - test_df       (eval_holdout.csv) : Untouched holdout shared with federated pipeline
    """
    train_pool_df, test_df = create_or_load_splits(df)
    if db is not None:
        train_pool_df, _ = ingest_repayment_feedback(train_pool_df, db)

    train_fit_df, temp_val_df = _safe_stratified_split(train_pool_df, test_size=0.40, seed=SEED)
    early_stop_df, rem_df = _safe_stratified_split(temp_val_df, test_size=0.625, seed=SEED + 1)
    calib_df, thresh_df = _safe_stratified_split(rem_df, test_size=0.40, seed=SEED + 2)

    return (
        train_fit_df.reset_index(drop=True),
        early_stop_df.reset_index(drop=True),
        calib_df.reset_index(drop=True),
        thresh_df.reset_index(drop=True),
        test_df.reset_index(drop=True),
    )


def tune_xgboost_pr_auc(
    X_train: np.ndarray,
    y_train: np.ndarray,
    scale_pos_weight: float,
    n_iter: int = 12,
    n_splits: int = 5,
    seed: int = SEED,
) -> Tuple[Dict, Optional[float]]:
    """
    Runs Stratified K-Fold RandomizedSearchCV on train_fit ONLY, optimizing PR-AUC
    (average_precision). Never touches early_stop, calibration, threshold, or holdout.
    """
    min_class = int(np.min(np.bincount(y_train.astype(int)))) if len(np.unique(y_train)) > 1 else 0
    if min_class < n_splits or len(y_train) < 100:
        return dict(DEFAULT_XGB_PARAMS), None

    cv = StratifiedKFold(n_splits=n_splits, shuffle=True, random_state=seed)
    base_estimator = xgb.XGBClassifier(
        n_estimators=220,
        scale_pos_weight=scale_pos_weight,
        eval_metric="aucpr",
        random_state=seed,
        n_jobs=-1,
    )

    search = RandomizedSearchCV(
        estimator=base_estimator,
        param_distributions=XGB_PARAM_DISTRIBUTIONS,
        n_iter=n_iter,
        scoring="average_precision",
        cv=cv,
        random_state=seed,
        n_jobs=-1,
        refit=False,
    )
    search.fit(X_train, y_train)
    best = dict(DEFAULT_XGB_PARAMS)
    best.update(search.best_params_)
    return best, round(float(search.best_score_), 6)


def train_centralized(
    df: pd.DataFrame,
    run_id: Optional[str] = None,
    triggered_by: Optional[str] = "manual",
    db=None,
    enable_tuning: bool = True,
) -> dict:
    import datetime as dt
    import uuid

    training_started_at = dt.datetime.now(dt.timezone.utc)
    actual_run_id = run_id or f"run_{int(training_started_at.timestamp())}_{uuid.uuid4().hex[:6]}"

    db_run = None
    if db is not None:
        try:
            from app.models.entities import ModelTrainingRun
            db_run = ModelTrainingRun(
                training_run_id=actual_run_id,
                model_version=MODEL_VERSION,
                training_status="running",
                training_started_at=training_started_at,
                triggered_by=triggered_by,
            )
            db.add(db_run)
            db.commit()
            db.refresh(db_run)
        except Exception:
            if db:
                db.rollback()
            db_run = None

    try:
        train_df, early_df, calib_df, thresh_df, test_df = split_data(df, db=db)

        id_col = ID_COL if ID_COL in train_df.columns else "SK_ID_CURR"
        if id_col in train_df.columns:
            split_sets = [
                set(train_df[id_col]),
                set(early_df[id_col]),
                set(calib_df[id_col]),
                set(thresh_df[id_col]),
                set(test_df[id_col]),
            ]
            for i in range(len(split_sets)):
                for j in range(i + 1, len(split_sets)):
                    overlap = split_sets[i].intersection(split_sets[j])
                    if overlap:
                        raise RuntimeError(f"Split leakage detected between split {i} and {j}: {len(overlap)} shared IDs.")

        # 1. Fit preprocessor strictly on train_fit & compute coupling signature
        ct = fit_and_save(train_df)
        preprocessor_hash = compute_preprocessor_hash(ct)

        # Save SHAP background reference from train_fit ONLY (never holdout)
        bg_sample = train_df.sample(n=min(250, len(train_df)), random_state=SEED)
        bg_sample.to_csv(SHAP_BG_PATH, index=False)

        X_train = transform(ct, train_df)
        X_early = transform(ct, early_df)
        X_calib = transform(ct, calib_df)
        X_thresh = transform(ct, thresh_df)
        X_test = transform(ct, test_df)

        y_train = train_df[TARGET_COL].values
        y_early = early_df[TARGET_COL].values
        y_calib = calib_df[TARGET_COL].values
        y_thresh = thresh_df[TARGET_COL].values
        y_test = test_df[TARGET_COL].values

        # 2. Class imbalance weight + Stratified 5-fold CV tuning on train_fit
        scale_pos_weight = float((y_train == 0).sum()) / max(float((y_train == 1).sum()), 1)

        if enable_tuning:
            best_xgb_params, cv_best_pr_auc = tune_xgboost_pr_auc(
                X_train, y_train, scale_pos_weight=scale_pos_weight, n_iter=12, n_splits=5, seed=SEED
            )
        else:
            best_xgb_params = dict(DEFAULT_XGB_PARAMS)
            cv_best_pr_auc = None

        model = xgb.XGBClassifier(
            scale_pos_weight=scale_pos_weight,
            early_stopping_rounds=EARLY_STOPPING_ROUNDS,
            **best_xgb_params,
        )
        model.fit(
            X_train, y_train,
            eval_set=[(X_early, y_early)],
            verbose=False,
        )

        # 3. Fit Platt calibration strictly on calib_df
        calibrator = fit_calibrated_model(model, X_calib, y_calib, method="sigmoid")
        model.calibrator = calibrator
        model.preprocessor_hash = preprocessor_hash

        # 4. Select threshold strictly on thresh_df using configured business rule (NO [0.15, 0.50] clip)
        y_prob_thresh = calibrator.predict_proba(X_thresh)[:, 1]
        thresh_info = select_decision_threshold(
            y_thresh,
            y_prob_thresh,
            strategy=settings.THRESHOLD_STRATEGY,
            target_precision=settings.TARGET_PRECISION_FLOOR,
            cost_fn=settings.COST_FN,
            cost_fp=settings.COST_FP,
        )
        optimal_threshold = float(thresh_info["threshold"])

        # 5. Evaluate on untouched evaluation holdout with 95% bootstrap CIs + Baselines
        y_prob_test = calibrator.predict_proba(X_test)[:, 1]
        y_pred_test = (y_prob_test >= optimal_threshold).astype(int)

        metrics = evaluate_predictions(
            y_true=y_test,
            y_prob=y_prob_test,
            threshold=optimal_threshold,
            target_precision=settings.TARGET_PRECISION_FLOOR,
            strategy=thresh_info["strategy"],
            rule_applied=thresh_info["rule_applied"],
            compute_ci=True,
            n_bootstraps=300,
        )

        baselines = compute_baselines(
            X_train=X_train,
            y_train=y_train,
            X_test=X_test,
            y_test=y_test,
            X_thresh=X_thresh,
            y_thresh=y_thresh,
            target_precision=settings.TARGET_PRECISION_FLOOR,
            strategy=settings.THRESHOLD_STRATEGY,
            cost_fn=settings.COST_FN,
            cost_fp=settings.COST_FP,
            n_bootstraps=200,
        )

        # 6. Calibration diagnostics
        calib_diag = compute_calibration_diagnostics(y_test, y_prob_test)

        # 7. Drift baseline & monitoring
        build_drift_reference(train_df, NUMERIC_FEATURES)
        drift_report = evaluate_dataset_drift(train_df, test_df, NUMERIC_FEATURES)

        # 8. Fairness evaluation on untouched holdout
        test_eval_df = test_df.copy()
        test_eval_df["y_pred"] = y_pred_test
        fairness_metrics = evaluate_group_fairness(test_eval_df, TARGET_COL, "y_pred")

        training_completed_at = dt.datetime.now(dt.timezone.utc)
        duration_sec = round((training_completed_at - training_started_at).total_seconds(), 2)
        start_iso = training_started_at.strftime("%Y-%m-%dT%H:%M:%SZ")
        end_iso = training_completed_at.strftime("%Y-%m-%dT%H:%M:%SZ")

        split_meta = {}
        if SPLIT_META_PATH.exists():
            split_meta = json.loads(SPLIT_META_PATH.read_text())

        is_synthetic = settings.DATA_SOURCE.lower() != "homecredit"

        metrics.update({
            "model_version": MODEL_VERSION,
            "data_source": settings.DATA_SOURCE,
            "is_synthetic_dataset": is_synthetic,
            "training_run_id": actual_run_id,
            "training_status": "succeeded",
            "training_started_at": start_iso,
            "training_completed_at": end_iso,
            "training_duration_seconds": duration_sec,
            "timestamp_source": "persisted_training_run",
            "splits": {
                "n_train_fit": int(len(train_df)),
                "n_early_stop": int(len(early_df)),
                "n_calibration": int(len(calib_df)),
                "n_threshold": int(len(thresh_df)),
                "n_eval_holdout": int(len(test_df)),
            },
            "target_rate_train": float(y_train.mean()),
            "target_rate_test": float(y_test.mean()),
            "tuning": {
                "method": "StratifiedKFold_5_RandomizedSearchCV" if cv_best_pr_auc is not None else "default_params",
                "scoring": "average_precision",
                "cv_best_pr_auc": cv_best_pr_auc,
                "best_params": {k: best_xgb_params[k] for k in XGB_PARAM_DISTRIBUTIONS if k in best_xgb_params},
            },
            "best_iteration": int(model.best_iteration) if hasattr(model, "best_iteration") else None,
            "preprocessor_hash": preprocessor_hash,
            "baselines": baselines,
            "calibration": calib_diag,
            "drift_status": drift_report.get("status"),
            "fairness": fairness_metrics,
            "environment": {
                "xgboost_version": xgb.__version__,
                "sklearn_version": sklearn.__version__,
            },
            "disclaimer": (
                "SYNTHETIC DATASET PROTOTYPE — performance on synthetic data must NOT be interpreted as real-world lending performance."
                if is_synthetic
                else "Home Credit relational dataset model — requires human-in-the-loop underwriting review."
            ),
        })

        # 9. Generate comprehensive Model Card
        generate_model_card(
            metrics=metrics,
            split_meta=split_meta,
            calibration_meta=calib_diag,
            drift_meta=drift_report,
            fairness_meta=fairness_metrics,
            preprocessor_hash=preprocessor_hash,
        )

        # Save artifacts atomically
        temp_model_path = MODELS_DIR / f"{MODEL_PATH.name}.tmp"
        joblib.dump(model, temp_model_path)
        temp_model_path.replace(MODEL_PATH)

        temp_metrics_path = MODELS_DIR / f"{METRICS_PATH.name}.tmp"
        with open(temp_metrics_path, "w") as f:
            json.dump(metrics, f, indent=2)
        temp_metrics_path.replace(METRICS_PATH)

        schema = {
            "model_version": MODEL_VERSION,
            "data_source": settings.DATA_SOURCE,
            "score_range": {"min": 300, "max": 850},
            "features": {
                "numeric": NUMERIC_FEATURES,
                "categorical": CATEGORICAL_FEATURES,
                "all": ALL_FEATURES,
            },
            "all_features": ALL_FEATURES,
            "numeric_features": NUMERIC_FEATURES,
            "categorical_features": CATEGORICAL_FEATURES,
            "target_col": TARGET_COL,
            "id_col": ID_COL,
            "preprocessor_hash": preprocessor_hash,
        }
        with open(SCHEMA_PATH, "w") as f:
            json.dump(schema, f, indent=2)

        # Register centralized model into Model Registry (relative path from ROOT)
        from app.ml.registry import register_model_entry, to_relative_model_path
        holdout_hash = split_meta.get("holdout_id_hash")
        register_model_entry(
            version=MODEL_VERSION,
            algorithm="centralized_xgboost",
            metrics=metrics,
            model_path=to_relative_model_path(MODEL_PATH),
            preprocessor_hash=preprocessor_hash,
            holdout_hash=holdout_hash,
            status="CHAMPION",
            db=db,
        )

        if db_run is not None and db is not None:
            try:
                db_run.training_status = "succeeded"
                db_run.training_completed_at = training_completed_at
                db_run.training_duration_seconds = duration_sec
                db_run.metrics = metrics
                db.commit()
            except Exception:
                db.rollback()

        return metrics

    except Exception as exc:
        failed_at = dt.datetime.now(dt.timezone.utc)
        duration_sec = round((failed_at - training_started_at).total_seconds(), 2)
        if db_run is not None and db is not None:
            try:
                db_run.training_status = "failed"
                db_run.training_completed_at = failed_at
                db_run.training_duration_seconds = duration_sec
                db_run.error_summary = str(exc)[:1000]
                db.commit()
            except Exception:
                db.rollback()
        raise exc


def load_model(enforce_coupling: bool = True):
    """
    Loads model and verifies preprocessor coupling.
    Refuses to load if preprocessor signature does not match.
    """
    if not MODEL_PATH.exists():
        raise FileNotFoundError(f"Model file not found at {MODEL_PATH}")
    model = joblib.load(MODEL_PATH)

    if enforce_coupling:
        ct = load_preprocessor()
        expected_hash = getattr(model, "preprocessor_hash", None)
        if expected_hash:
            validate_preprocessor_coupling(expected_hash, ct)

    return model


def load_decision_threshold() -> float:
    """Load the business-rule decision threshold saved during training."""
    if METRICS_PATH.exists():
        data = json.loads(METRICS_PATH.read_text())
        return float(data.get("decision_threshold", 0.3))
    return 0.3


if __name__ == "__main__":
    import sys
    processed = ROOT / "data" / "processed" / "applicant_dataset.csv"
    if not processed.exists():
        print("Missing processed dataset — run the scripts/ pipeline first.")
        sys.exit(1)
    df = pd.read_csv(processed)
    metrics = train_centralized(df)
    print(json.dumps(metrics, indent=2))
