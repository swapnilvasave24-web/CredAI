"""
Real fairness evaluation across CODE_GENDER (the only demographic-adjacent
attribute present in the dataset schema). We deliberately do NOT use
age/education as protected-attribute proxies without explicit
justification -- gender is chosen because it's a standard, well-studied
group attribute in the credit-scoring fairness literature and it exists
directly in the Home Credit schema (CODE_GENDER), so no proxy is required.

All numbers below are computed from actual model predictions on the actual
held-out test set -- nothing is hard-coded or asserted as "fair" without
evidence.
"""
import numpy as np
import pandas as pd


def evaluate_group_fairness(df: pd.DataFrame, y_true_col: str, y_pred_col: str,
                             group_col: str = "CODE_GENDER") -> dict:
    groups = df[group_col].unique()
    results = {}
    approval_rates = {}
    tprs = {}
    fprs = {}

    for g in groups:
        sub = df[df[group_col] == g]
        y_true = sub[y_true_col].to_numpy()
        y_pred = sub[y_pred_col].to_numpy()

        approval_rate = float((y_pred == 0).mean())  # "approved" = predicted NOT high risk
        approval_rates[str(g)] = approval_rate

        positives = y_true == 1
        negatives = y_true == 0
        tpr = float((y_pred[positives] == 1).mean()) if positives.sum() > 0 else None
        fpr = float((y_pred[negatives] == 1).mean()) if negatives.sum() > 0 else None
        tprs[str(g)] = tpr
        fprs[str(g)] = fpr

        results[str(g)] = {
            "n": int(len(sub)),
            "approval_rate": approval_rate,
            "true_positive_rate": tpr,
            "false_positive_rate": fpr,
        }

    approval_vals = list(approval_rates.values())
    demographic_parity_difference = float(max(approval_vals) - min(approval_vals))

    tpr_vals = [v for v in tprs.values() if v is not None]
    equal_opportunity_difference = float(max(tpr_vals) - min(tpr_vals)) if len(tpr_vals) > 1 else None

    fpr_vals = [v for v in fprs.values() if v is not None]
    fpr_difference = float(max(fpr_vals) - min(fpr_vals)) if len(fpr_vals) > 1 else None

    return {
        "group_attribute": group_col,
        "group_metrics": results,
        "demographic_parity_difference": demographic_parity_difference,
        "equal_opportunity_difference": equal_opportunity_difference,
        "false_positive_rate_difference": fpr_difference,
        "note": (
            "These are descriptive fairness diagnostics on this prototype's "
            "test split, not a certification of legal/regulatory fairness. "
            "Differences are reported as-is; no threshold below is claimed "
            "to make the model 'fair' -- only a numeric evaluation range."
        ),
    }
