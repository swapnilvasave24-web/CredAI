"""
Builds the applicant-level table used by the rest of the pipeline,
with real relational feature engineering across:
  - application_train.csv
  - bureau.csv
  - previous_application.csv
  - installments_payments.csv

If real Kaggle files exist in data/raw/, they are joined and aggregated.
Otherwise, falls back to the synthetic generator while maintaining the exact
same relational schema and feature definitions.
"""
from pathlib import Path
import os
import sys
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
try:
    from app.config import settings
    DEFAULT_DATA_SOURCE = settings.DATA_SOURCE
except Exception:
    DEFAULT_DATA_SOURCE = os.getenv("DATA_SOURCE", "synthetic")
RAW_DIR = ROOT / "data" / "raw"
PROCESSED_DIR = ROOT / "data" / "processed"
PROCESSED_DIR.mkdir(parents=True, exist_ok=True)

REAL_APP_FILE = RAW_DIR / "application_train.csv"
REAL_BUREAU_FILE = RAW_DIR / "bureau.csv"
REAL_PREV_FILE = RAW_DIR / "previous_application.csv"
REAL_INST_FILE = RAW_DIR / "installments_payments.csv"
SYNTHETIC_FALLBACK = RAW_DIR / "application_train_synthetic.csv"


def aggregate_bureau(bureau_df: pd.DataFrame) -> pd.DataFrame:
    """Aggregate credit bureau records per applicant."""
    agg = bureau_df.groupby("SK_ID_CURR").agg(
        BUREAU_LOAN_COUNT=("SK_ID_BUREAU", "count"),
        BUREAU_AMT_CREDIT_SUM=("AMT_CREDIT_SUM", "sum"),
        BUREAU_AMT_CREDIT_SUM_OVERDUE=("AMT_CREDIT_SUM_OVERDUE", "sum"),
        BUREAU_DAYS_CREDIT_MAX=("DAYS_CREDIT", "max"),
    ).reset_index()

    # Calculate ratio of overdue debt to total credit sum
    total_credit = agg["BUREAU_AMT_CREDIT_SUM"].replace(0, np.nan)
    agg["BUREAU_OVERDUE_RATIO"] = (
        (agg["BUREAU_AMT_CREDIT_SUM_OVERDUE"] / total_credit)
        .fillna(0.0)
        .clip(0.0, 1.0)
        .round(4)
    )
    return agg[["SK_ID_CURR", "BUREAU_LOAN_COUNT", "BUREAU_OVERDUE_RATIO"]]


def aggregate_previous_applications(prev_df: pd.DataFrame) -> pd.DataFrame:
    """Aggregate previous loan applications with Home Credit per applicant."""
    is_approved = (prev_df["NAME_CONTRACT_STATUS"] == "Approved").astype(float)
    prev_df = prev_df.assign(IS_APPROVED=is_approved)

    agg = prev_df.groupby("SK_ID_CURR").agg(
        PREV_APPLICATION_COUNT=("SK_ID_PREV", "count"),
        PREV_APPROVAL_RATE=("IS_APPROVED", "mean"),
    ).reset_index()

    agg["PREV_APPROVAL_RATE"] = agg["PREV_APPROVAL_RATE"].round(4)
    return agg[["SK_ID_CURR", "PREV_APPLICATION_COUNT", "PREV_APPROVAL_RATE"]]


def aggregate_installments(inst_df: pd.DataFrame) -> pd.DataFrame:
    """Aggregate installment payment behavior (late payments, payment ratio)."""
    # Days late = payment date - due date (positive if late)
    days_late = (inst_df["DAYS_ENTRY_PAYMENT"] - inst_df["DAYS_INSTALMENT"]).clip(lower=0)
    is_late = (days_late > 0).astype(float)

    inst_df = inst_df.assign(
        DAYS_LATE=days_late,
        IS_LATE=is_late,
    )

    agg = inst_df.groupby("SK_ID_CURR").agg(
        INSTALLMENT_LATE_RATIO=("IS_LATE", "mean"),
        INSTALLMENT_AVG_DAYS_LATE=("DAYS_LATE", "mean"),
    ).reset_index()

    agg["INSTALLMENT_LATE_RATIO"] = agg["INSTALLMENT_LATE_RATIO"].round(4)
    agg["INSTALLMENT_AVG_DAYS_LATE"] = agg["INSTALLMENT_AVG_DAYS_LATE"].round(2)
    return agg[["SK_ID_CURR", "INSTALLMENT_LATE_RATIO", "INSTALLMENT_AVG_DAYS_LATE"]]


def engineer_features(df: pd.DataFrame) -> pd.DataFrame:
    """Compute financial ratios, term length, and employment metrics."""
    df = df.copy()
    df["DEBT_TO_INCOME"] = (df["AMT_CREDIT"] / df["AMT_INCOME_TOTAL"]).replace([np.inf, -np.inf], np.nan)
    df["ANNUITY_TO_INCOME"] = (df["AMT_ANNUITY"] / df["AMT_INCOME_TOTAL"]).replace([np.inf, -np.inf], np.nan)
    df["CREDIT_TERM"] = (df["AMT_CREDIT"] / df["AMT_ANNUITY"]).replace([np.inf, -np.inf], np.nan)

    # DAYS_EMPLOYED has a known Home Credit sentinel value (365243) meaning "pensioner / not employed"
    df["IS_PENSIONER_SENTINEL"] = (df["DAYS_EMPLOYED"] == 365243).astype(int)
    days_employed_clean = df["DAYS_EMPLOYED"].where(df["DAYS_EMPLOYED"] != 365243, np.nan)
    df["EMPLOYED_YEARS"] = (-days_employed_clean / 365).clip(lower=0)
    df["AGE_YEARS"] = (-df["DAYS_BIRTH"] / 365).clip(lower=0)
    df["EMPLOYED_TO_AGE_RATIO"] = (df["EMPLOYED_YEARS"] / df["AGE_YEARS"]).fillna(0)

    if "SK_ID_CURR" in df.columns:
        df.rename(columns={"SK_ID_CURR": "applicant_id"}, inplace=True)
    return df


def load_source(data_source: str | None = None) -> tuple[pd.DataFrame, str]:
    mode = (data_source or os.getenv("DATA_SOURCE") or DEFAULT_DATA_SOURCE).strip().lower()
    if mode not in ("synthetic", "homecredit"):
        raise ValueError(f"Unsupported DATA_SOURCE='{mode}'. Expected 'synthetic' or 'homecredit'.")

    if mode == "homecredit":
        if not REAL_APP_FILE.exists():
            print(f"DATA_SOURCE=homecredit but {REAL_APP_FILE} is missing — invoking download_data.py...")
            from download_data import main as download_homecredit
            download_homecredit()
        if not REAL_APP_FILE.exists():
            raise SystemExit(
                f"DATA_SOURCE=homecredit requires {REAL_APP_FILE}. "
                "Provide KAGGLE_USERNAME and KAGGLE_KEY in .env and run scripts/download_data.py."
            )
        print(f"Loading real application dataset from {REAL_APP_FILE}...")
        app_df = pd.read_csv(REAL_APP_FILE)

        # Merge relational tables if present
        if REAL_BUREAU_FILE.exists():
            print(f"Aggregating real bureau records from {REAL_BUREAU_FILE}...")
            bureau_agg = aggregate_bureau(pd.read_csv(REAL_BUREAU_FILE))
            app_df = app_df.merge(bureau_agg, on="SK_ID_CURR", how="left")
            app_df["BUREAU_LOAN_COUNT"] = app_df["BUREAU_LOAN_COUNT"].fillna(0)
            app_df["BUREAU_OVERDUE_RATIO"] = app_df["BUREAU_OVERDUE_RATIO"].fillna(0.0)

        if REAL_PREV_FILE.exists():
            print(f"Aggregating real previous applications from {REAL_PREV_FILE}...")
            prev_agg = aggregate_previous_applications(pd.read_csv(REAL_PREV_FILE))
            app_df = app_df.merge(prev_agg, on="SK_ID_CURR", how="left")
            app_df["PREV_APPLICATION_COUNT"] = app_df["PREV_APPLICATION_COUNT"].fillna(0)
            app_df["PREV_APPROVAL_RATE"] = app_df["PREV_APPROVAL_RATE"].fillna(1.0)

        if REAL_INST_FILE.exists():
            print(f"Aggregating real installments from {REAL_INST_FILE}...")
            inst_agg = aggregate_installments(pd.read_csv(REAL_INST_FILE))
            app_df = app_df.merge(inst_agg, on="SK_ID_CURR", how="left")
            app_df["INSTALLMENT_LATE_RATIO"] = app_df["INSTALLMENT_LATE_RATIO"].fillna(0.0)
            app_df["INSTALLMENT_AVG_DAYS_LATE"] = app_df["INSTALLMENT_AVG_DAYS_LATE"].fillna(0.0)

        return app_df, "homecredit_real_relational"

    if not SYNTHETIC_FALLBACK.exists():
        print("No synthetic raw data found. Run scripts/generate_homecredit_like_data.py first.")
        sys.exit(1)

    print(f"Loading SYNTHETIC CI/demo baseline from {SYNTHETIC_FALLBACK}...")
    return pd.read_csv(SYNTHETIC_FALLBACK), "SYNTHETIC_homecredit_schema"


def inspect(df: pd.DataFrame) -> dict:
    return {
        "n_records": len(df),
        "n_columns": df.shape[1],
        "dtypes": {str(k): int(v) for k, v in df.dtypes.astype(str).value_counts().items()},
        "missing_values_total": int(df.isna().sum().sum()),
        "duplicate_records": int(df.duplicated().sum()),
        "target_distribution": {str(k): float(v) for k, v in df["TARGET"].value_counts(normalize=True).items()}
        if "TARGET" in df.columns else None,
    }


def main():
    df, source_tag = load_source()
    report = inspect(df)
    print("=== Dataset Inspection Report ===")
    for k, v in report.items():
        print(f"{k}: {v}")
    print(f"Data source used: {source_tag}")

    df = engineer_features(df)
    out = PROCESSED_DIR / "applicant_dataset_real_layer.csv"
    df.to_csv(out, index=False)

    meta_path = PROCESSED_DIR / "dataset_report.txt"
    with open(meta_path, "w") as f:
        f.write(f"data_source={source_tag}\n")
        for k, v in report.items():
            f.write(f"{k}={v}\n")

    print(f"Wrote engineered real-schema layer to {out}")
    print(f"Wrote inspection report to {meta_path}")


if __name__ == "__main__":
    main()
