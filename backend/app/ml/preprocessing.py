"""
Single shared preprocessing pipeline used identically for:
  - centralized training
  - federated client training
  - validation / test evaluation
  - live inference

This guarantees no train/inference skew. Fit ONLY on the training split;
persisted with joblib and reloaded everywhere else.
"""
from pathlib import Path
import joblib
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

MODELS_DIR = Path(__file__).resolve().parents[3] / "models"
MODELS_DIR.mkdir(parents=True, exist_ok=True)
PREPROCESSOR_PATH = MODELS_DIR / "preprocessor.joblib"

NUMERIC_FEATURES = [
    "AMT_INCOME_TOTAL", "AMT_CREDIT", "AMT_ANNUITY",
    "EXT_SOURCE_1", "EXT_SOURCE_2", "EXT_SOURCE_3",
    "BUREAU_LOAN_COUNT", "BUREAU_OVERDUE_RATIO",
    "PREV_APPLICATION_COUNT", "PREV_APPROVAL_RATE",
    "INSTALLMENT_LATE_RATIO", "INSTALLMENT_AVG_DAYS_LATE",
    "DEBT_TO_INCOME", "ANNUITY_TO_INCOME", "CREDIT_TERM",
    "EMPLOYED_YEARS", "AGE_YEARS", "EMPLOYED_TO_AGE_RATIO",
    "syn_upi_txn_count_monthly", "syn_avg_txn_amount", "syn_txn_consistency",
    "syn_utility_payment_reliability", "syn_monthly_savings_rate",
    "syn_income_stability_score",
]

CATEGORICAL_FEATURES = [
    "NAME_EDUCATION_TYPE", "NAME_FAMILY_STATUS",
    "NAME_HOUSING_TYPE", "NAME_INCOME_TYPE",
]

TARGET_COL = "TARGET"
ID_COL = "applicant_id"

ALL_FEATURES = NUMERIC_FEATURES + CATEGORICAL_FEATURES


def build_pipeline() -> ColumnTransformer:
    numeric_pipe = Pipeline([
        ("impute", SimpleImputer(strategy="median")),
        ("scale", StandardScaler()),
    ])
    categorical_pipe = Pipeline([
        ("impute", SimpleImputer(strategy="most_frequent")),
        ("onehot", OneHotEncoder(handle_unknown="ignore", sparse_output=False)),
    ])
    return ColumnTransformer([
        ("num", numeric_pipe, NUMERIC_FEATURES),
        ("cat", categorical_pipe, CATEGORICAL_FEATURES),
    ])


def fit_and_save(df: pd.DataFrame) -> ColumnTransformer:
    ct = build_pipeline()
    ct.fit(df[ALL_FEATURES])
    joblib.dump(ct, PREPROCESSOR_PATH)
    return ct


def load_preprocessor() -> ColumnTransformer:
    if not PREPROCESSOR_PATH.exists():
        raise FileNotFoundError(
            f"No fitted preprocessor at {PREPROCESSOR_PATH}. Run scripts/train_baseline.py first."
        )
    return joblib.load(PREPROCESSOR_PATH)


def transform(ct: ColumnTransformer, df: pd.DataFrame) -> np.ndarray:
    return ct.transform(df[ALL_FEATURES])


def get_feature_names(ct: ColumnTransformer) -> list[str]:
    return list(ct.get_feature_names_out())


def compute_preprocessor_hash(ct: ColumnTransformer) -> str:
    """Computes a deterministic hash of the fitted pipeline."""
    import hashlib, json
    try:
        num_pipe = ct.named_transformers_["num"]
        cat_pipe = ct.named_transformers_["cat"]
        scaler = num_pipe.named_steps["scale"]
        onehot = cat_pipe.named_steps["onehot"]

        sig = {
            "out_features": list(ct.get_feature_names_out()),
            "scaler_mean": [round(float(x), 5) for x in scaler.mean_],
            "scaler_scale": [round(float(x), 5) for x in scaler.scale_],
            "onehot_cats": [[str(c) for c in cat] for cat in onehot.categories_],
        }
    except Exception:
        # Fallback for unfitted/generic transformer
        sig = {"features": NUMERIC_FEATURES + CATEGORICAL_FEATURES}

    return hashlib.sha256(json.dumps(sig, sort_keys=True).encode()).hexdigest()[:16]


def validate_preprocessor_coupling(expected_hash: str, ct: ColumnTransformer) -> bool:
    """
    Verifies that the preprocessor matches the exact hash the model was trained with.
    Refuses to load/infer if mismatched.
    """
    actual_hash = compute_preprocessor_hash(ct)
    if actual_hash != expected_hash:
        raise RuntimeError(
            f"Artifact coupling violation: Model was trained with preprocessor hash '{expected_hash}', "
            f"but current preprocessor has hash '{actual_hash}'. "
            "Refusing to load or score with mismatched artifacts."
        )
    return True
