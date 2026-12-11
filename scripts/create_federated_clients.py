"""
Partitions data into three GENUINELY NON-IID federated clients using:
  1. Dirichlet label-skew allocation (alpha = 0.5) so class prevalence differs
     meaningfully across institutions.
  2. Institutional feature-affinity shift:
     - Bank A: Prime Commercial Bank (salaried, prime income, established bureau history)
     - Bank B: Community & Regional Lender (self-employed / MSME, varied bureau records)
     - FinTech C: Digital Neo-Bank (younger demographics, new-to-credit, high digital activity)

CRITICAL SPLIT INTEGRITY:
Clients are partitioned EXCLUSIVELY from `data/processed/train_pool.csv`.
No client ever receives or trains on rows in `data/processed/eval_holdout.csv`.
"""
import json
from pathlib import Path
import numpy as np
import pandas as pd
from sklearn.model_selection import train_test_split

ROOT = Path(__file__).resolve().parents[1]
PROCESSED_DIR = ROOT / "data" / "processed"
FED_DIR = ROOT / "data" / "federated"
MODELS_DIR = ROOT / "models"
FED_DIR.mkdir(parents=True, exist_ok=True)
MODELS_DIR.mkdir(parents=True, exist_ok=True)

SEED = 42
DIRICHLET_ALPHA = 0.5


def partition_non_iid(
    df: pd.DataFrame,
    dirichlet_alpha: float = DIRICHLET_ALPHA,
    seed: int = SEED,
) -> dict[str, pd.DataFrame]:
    """
    Combines Dirichlet label-skew sampling with institutional feature-affinity
    scoring to create realistic non-IID client datasets.
    """
    rng = np.random.default_rng(seed)
    n = len(df)
    names = ["bank_a", "bank_b", "fintech_c"]
    k = len(names)

    income_rank = df["AMT_INCOME_TOTAL"].rank(pct=True).to_numpy()
    is_salaried = df["NAME_INCOME_TYPE"].isin(["Working", "State servant"]).to_numpy()
    is_self_employed = df["NAME_INCOME_TYPE"].isin(["Self-employed", "Commercial associate", "Pensioner"]).to_numpy()
    bureau_count = df["BUREAU_LOAN_COUNT"].to_numpy()
    age_years = df["AGE_YEARS"].to_numpy() if "AGE_YEARS" in df.columns else 38 * np.ones(n)
    upi_count = df["syn_upi_txn_count_monthly"].to_numpy() if "syn_upi_txn_count_monthly" in df.columns else 10 * np.ones(n)

    # Feature-affinity scores per row (n, 3)
    score_bank_a = 0.15 + 0.45 * is_salaried + 0.40 * (income_rank > 0.60) + 0.30 * (bureau_count >= 2)
    score_bank_b = 0.15 + 0.50 * is_self_employed + 0.35 * (income_rank <= 0.60) + 0.25 * (bureau_count >= 1)
    score_fintech_c = 0.15 + 0.50 * (age_years <= 32) + 0.40 * (bureau_count <= 1) + 0.35 * (upi_count > np.median(upi_count))
    feature_scores = np.vstack([score_bank_a, score_bank_b, score_fintech_c]).T
    feature_probs = feature_scores / feature_scores.sum(axis=1, keepdims=True)

    # Dirichlet label-skew prior per class y in {0, 1}
    # Use asymmetric concentration so positive class skews realistically across institutions
    y_vals = df["TARGET"].to_numpy() if "TARGET" in df.columns else np.zeros(n, dtype=int)
    class_priors = {}
    for cls in np.unique(y_vals):
        # Repeat if any client gets < 10% share of a class to ensure viable local training
        for _ in range(20):
            draw = rng.dirichlet(np.full(k, dirichlet_alpha))
            if np.min(draw) >= 0.10:
                class_priors[int(cls)] = draw
                break
        else:
            class_priors[int(cls)] = np.array([0.34, 0.33, 0.33])

    assignment = np.zeros(n, dtype=int)
    for i in range(n):
        prior = class_priors[int(y_vals[i])]
        combined = feature_probs[i] * prior
        combined = combined / combined.sum()
        assignment[i] = int(rng.choice(k, p=combined))

    clients = {}
    for idx, name in enumerate(names):
        clients[name] = df[assignment == idx].reset_index(drop=True)

    return clients


def document_partition_characteristics(clients: dict[str, pd.DataFrame]) -> dict:
    total_rows = sum(len(c) for c in clients.values())
    all_df = pd.concat(clients.values(), ignore_index=True)
    global_pos_rate = float(all_df["TARGET"].mean()) if "TARGET" in all_df.columns else 0.0
    global_mean_income = float(all_df["AMT_INCOME_TOTAL"].mean())

    meta: dict = {
        "partition_method": f"Dirichlet(alpha={DIRICHLET_ALPHA})_label_skew_plus_feature_shift",
        "global_train_pool_rows": total_rows,
        "global_target_positive_rate": round(global_pos_rate, 6),
        "clients": {},
    }

    pos_rates = []
    mean_incomes = []
    for name, cdf in clients.items():
        pos_rate = float(cdf["TARGET"].mean()) if "TARGET" in cdf.columns else 0.0
        mean_inc = float(cdf["AMT_INCOME_TOTAL"].mean())
        pos_rates.append(pos_rate)
        mean_incomes.append(mean_inc)

        meta["clients"][name] = {
            "n_records": len(cdf),
            "pct_of_total": round(len(cdf) / total_rows * 100, 2),
            "target_positive_rate": round(pos_rate, 6),
            "label_skew_delta_from_global": round(pos_rate - global_pos_rate, 6),
            "mean_income": round(mean_inc, 2),
            "income_shift_ratio_vs_global": round(mean_inc / max(global_mean_income, 1.0), 4),
            "median_age": round(float(cdf["AGE_YEARS"].median()), 2) if "AGE_YEARS" in cdf.columns else None,
            "mean_bureau_loans": round(float(cdf["BUREAU_LOAN_COUNT"].mean()), 4),
            "salaried_share": round(float(cdf["NAME_INCOME_TYPE"].isin(["Working", "State servant"]).mean()), 4),
            "profile_description": {
                "bank_a": "Prime Commercial Bank (Prime Salaried)",
                "bank_b": "Regional & Microfinance (Self-Employed / MSME)",
                "fintech_c": "Neo-Bank / FinTech (Young & New-to-Credit)",
            }.get(name, "Unknown"),
        }

    meta["heterogeneity_summary"] = {
        "label_rate_min": round(min(pos_rates), 6),
        "label_rate_max": round(max(pos_rates), 6),
        "label_rate_spread": round(max(pos_rates) - min(pos_rates), 6),
        "mean_income_spread": round(max(mean_incomes) - min(mean_incomes), 2),
    }
    return meta


def main():
    import sys
    sys.path.insert(0, str(ROOT / "backend"))
    from app.ml.splits import create_or_load_splits

    dataset_path = PROCESSED_DIR / "applicant_dataset.csv"
    if not dataset_path.exists():
        raise SystemExit(f"Missing {dataset_path}. Run prepare_data.py + generate_synthetic_data.py first.")

    full_df = pd.read_csv(dataset_path)
    train_pool_df, eval_holdout_df = create_or_load_splits(full_df, force_recreate=False)
    print(f"Using unified splits: train_pool={len(train_pool_df)}, eval_holdout={len(eval_holdout_df)}")

    id_col = "applicant_id" if "applicant_id" in full_df.columns else "SK_ID_CURR"
    holdout_id_set = set(eval_holdout_df[id_col])

    # Partition ONLY the train pool
    clients = partition_non_iid(train_pool_df)
    partition_report = document_partition_characteristics(clients)
    print("\n=== Genuine Non-IID Partition Report (Dirichlet + Feature Shift) ===")
    print(json.dumps(partition_report, indent=2))

    for name, cdf in clients.items():
        client_ids = set(cdf[id_col])
        overlap = client_ids.intersection(holdout_id_set)
        assert len(overlap) == 0, f"LEAKAGE ALERT: Client {name} contains {len(overlap)} rows from eval holdout!"

        if "TARGET" in cdf.columns and cdf["TARGET"].nunique() > 1:
            train_df, val_df = train_test_split(
                cdf, test_size=0.20, random_state=SEED, stratify=cdf["TARGET"]
            )
        else:
            train_df, val_df = train_test_split(cdf, test_size=0.20, random_state=SEED)

        train_path = FED_DIR / f"{name}_train.csv"
        val_path = FED_DIR / f"{name}_val.csv"
        train_df.to_csv(train_path, index=False)
        val_df.to_csv(val_path, index=False)
        print(f"Saved {name}: local_train={len(train_df)}, local_val={len(val_df)} -> {train_path.name}")

    with open(MODELS_DIR / "federated_partition_metadata.json", "w") as f:
        json.dump(partition_report, f, indent=2)


if __name__ == "__main__":
    main()
