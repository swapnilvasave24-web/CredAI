"""
Fairness evaluation across protected and sensitive attributes for CredAI.
Evaluates:
  - Demographic Parity Difference
  - Equal Opportunity Difference (True Positive Rate Parity)
  - Predictive Parity (False Positive Rate Parity)
  - 95% Bootstrap Confidence Intervals
  - Fairness Mitigation via Group-Specific Threshold Tuning
"""
from typing import Dict, Any, List, Optional
import numpy as np
import pandas as pd


def add_derived_fairness_groups(df: pd.DataFrame) -> pd.DataFrame:
    """Adds standard demographic evaluation buckets if not already present."""
    df = df.copy()
    if "AGE_GROUP" not in df.columns:
        if "AGE_YEARS" in df.columns:
            df["AGE_GROUP"] = pd.cut(
                df["AGE_YEARS"],
                bins=[0, 30, 50, 120],
                labels=["under_30", "30_to_50", "over_50"],
            ).astype(str)
        elif "DAYS_BIRTH" in df.columns:
            age_years = -df["DAYS_BIRTH"] / 365.25
            df["AGE_GROUP"] = pd.cut(
                age_years,
                bins=[0, 30, 50, 120],
                labels=["under_30", "30_to_50", "over_50"],
            ).astype(str)
        else:
            df["AGE_GROUP"] = "unknown"
    return df


def bootstrap_ci(
    data: np.ndarray,
    stat_fn,
    n_bootstraps: int = 200,
    alpha: float = 0.05,
    seed: int = 42,
) -> tuple[float, float]:
    """Computes non-parametric bootstrap confidence interval."""
    if len(data) == 0:
        return 0.0, 0.0
    rng = np.random.default_rng(seed)
    n = len(data)
    boot_stats = []
    for _ in range(n_bootstraps):
        sample = rng.choice(data, size=n, replace=True)
        try:
            boot_stats.append(stat_fn(sample))
        except Exception:
            pass
    if not boot_stats:
        return 0.0, 0.0
    low = float(np.percentile(boot_stats, 100 * (alpha / 2)))
    high = float(np.percentile(boot_stats, 100 * (1 - alpha / 2)))
    return round(low, 4), round(high, 4)


def evaluate_group_fairness(
    df: pd.DataFrame,
    y_true_col: str,
    y_pred_col: str,
    group_col: str = "CODE_GENDER",
) -> Dict[str, Any]:
    """
    Evaluates group-level fairness metrics with bootstrap confidence intervals.
    """
    df = add_derived_fairness_groups(df)
    if group_col not in df.columns:
        return {"error": f"Group column '{group_col}' not found in dataset."}

    groups = [g for g in df[group_col].dropna().unique() if str(g) not in ("XNA", "nan")]
    results = {}
    approval_rates = {}
    tprs = {}
    fprs = {}

    for g in groups:
        sub = df[df[group_col] == g]
        y_true = sub[y_true_col].to_numpy()
        y_pred = sub[y_pred_col].to_numpy()

        approval_rate = float((y_pred == 0).mean())
        approval_rates[str(g)] = approval_rate

        positives = (y_true == 1)
        negatives = (y_true == 0)

        tpr = float((y_pred[positives] == 1).mean()) if positives.sum() > 0 else 0.0
        fpr = float((y_pred[negatives] == 1).mean()) if negatives.sum() > 0 else 0.0
        tprs[str(g)] = tpr
        fprs[str(g)] = fpr

        # Confidence intervals for approval rate
        app_ci_low, app_ci_high = bootstrap_ci(
            (y_pred == 0).astype(float),
            np.mean,
        )

        results[str(g)] = {
            "n": int(len(sub)),
            "approval_rate": round(approval_rate, 4),
            "approval_rate_ci_95": [app_ci_low, app_ci_high],
            "true_positive_rate": round(tpr, 4),
            "false_positive_rate": round(fpr, 4),
        }

    approval_vals = list(approval_rates.values())
    demographic_parity_difference = (
        float(max(approval_vals) - min(approval_vals)) if approval_vals else 0.0
    )

    tpr_vals = [v for v in tprs.values() if v is not None]
    equal_opportunity_difference = (
        float(max(tpr_vals) - min(tpr_vals)) if len(tpr_vals) > 1 else 0.0
    )

    fpr_vals = [v for v in fprs.values() if v is not None]
    fpr_difference = (
        float(max(fpr_vals) - min(fpr_vals)) if len(fpr_vals) > 1 else 0.0
    )

    return {
        "group_attribute": group_col,
        "group_metrics": results,
        "demographic_parity_difference": round(demographic_parity_difference, 4),
        "equal_opportunity_difference": round(equal_opportunity_difference, 4),
        "false_positive_rate_difference": round(fpr_difference, 4),
        "disclaimer": (
            "Auditing report based on empirical holdout predictions. "
            "Does not constitute legal certification or regulatory compliance."
        ),
        "note": (
            "Diagnostic only: empirical disparity metrics computed on held-out data. "
            "This report does not certify or warrant fairness for legal or regulatory purposes."
        ),
    }


def evaluate_fairness_mitigation(
    df: pd.DataFrame,
    y_true_col: str,
    y_prob_col: str,
    group_col: str = "CODE_GENDER",
    global_threshold: float = 0.5,
) -> Dict[str, Any]:
    """
    Compares baseline global threshold with group-specific threshold tuning
    to mitigate equal opportunity difference while maintaining overall utility.
    """
    df = add_derived_fairness_groups(df)
    groups = [g for g in df[group_col].dropna().unique() if str(g) not in ("XNA", "nan")]

    # Baseline evaluation
    df["y_pred_baseline"] = (df[y_prob_col] >= global_threshold).astype(int)
    baseline_eval = evaluate_group_fairness(df, y_true_col, "y_pred_baseline", group_col)

    # Compute target TPR (average TPR across groups under baseline)
    target_tpr = np.mean([
        baseline_eval["group_metrics"][str(g)]["true_positive_rate"] for g in groups
    ])

    # Threshold tuning per group to match target TPR
    group_thresholds = {}
    mitigated_preds = np.zeros(len(df), dtype=int)

    for g in groups:
        mask = (df[group_col] == g)
        sub_probs = df.loc[mask, y_prob_col].to_numpy()
        sub_true = df.loc[mask, y_true_col].to_numpy()

        pos_mask = (sub_true == 1)
        if pos_mask.sum() == 0:
            group_thresholds[str(g)] = global_threshold
            mitigated_preds[mask] = (sub_probs >= global_threshold).astype(int)
            continue

        # Find threshold that minimizes |TPR - target_tpr|
        candidate_thresholds = np.linspace(0.1, 0.9, 81)
        best_t = global_threshold
        min_diff = float("inf")
        for t in candidate_thresholds:
            tpr_t = float((sub_probs[pos_mask] >= t).mean())
            diff = abs(tpr_t - target_tpr)
            if diff < min_diff:
                min_diff = diff
                best_t = float(t)

        group_thresholds[str(g)] = round(best_t, 3)
        mitigated_preds[mask] = (sub_probs >= best_t).astype(int)

    df["y_pred_mitigated"] = mitigated_preds
    mitigated_eval = evaluate_group_fairness(df, y_true_col, "y_pred_mitigated", group_col)

    return {
        "group_attribute": group_col,
        "global_threshold": global_threshold,
        "tuned_group_thresholds": group_thresholds,
        "baseline_demographic_parity_diff": baseline_eval["demographic_parity_difference"],
        "mitigated_demographic_parity_diff": mitigated_eval["demographic_parity_difference"],
        "baseline_equal_opportunity_diff": baseline_eval["equal_opportunity_difference"],
        "mitigated_equal_opportunity_diff": mitigated_eval["equal_opportunity_difference"],
        "delta_equal_opportunity": round(
            mitigated_eval["equal_opportunity_difference"] - baseline_eval["equal_opportunity_difference"], 4
        ),
    }
