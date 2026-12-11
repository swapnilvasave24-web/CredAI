"""
Population Stability Index (PSI) and feature drift monitoring for CredAI.

Used to detect distribution shifts between:
  1. Training distribution (reference)
  2. Holdout evaluation distribution
  3. Live incoming inference traffic
"""
import json
from pathlib import Path
from typing import Dict, Any, List
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
MODELS_DIR = ROOT / "models"
MODELS_DIR.mkdir(parents=True, exist_ok=True)

DRIFT_REF_PATH = MODELS_DIR / "drift_reference.json"


def compute_psi(
    expected: np.ndarray,
    actual: np.ndarray,
    n_bins: int = 10,
    eps: float = 1e-4,
) -> float:
    """
    Computes Population Stability Index (PSI) between expected (baseline)
    and actual (target) distributions for a continuous numeric variable.

    PSI benchmarks:
      < 0.10: Stable, no significant shift
      0.10 - 0.25: Moderate shift, requires monitoring
      >= 0.25: Significant shift, action/retraining required
    """
    clean_exp = expected[~np.isnan(expected)]
    clean_act = actual[~np.isnan(actual)]

    if len(clean_exp) == 0 or len(clean_act) == 0:
        return 0.0

    # Calculate quantile bin edges from expected baseline
    quantiles = np.linspace(0, 100, n_bins + 1)
    bins = np.percentile(clean_exp, quantiles)
    bins[0] = -np.inf
    bins[-1] = np.inf
    # Ensure strictly increasing bins
    bins = np.unique(bins)
    if len(bins) < 2:
        return 0.0

    exp_counts, _ = np.histogram(clean_exp, bins=bins)
    act_counts, _ = np.histogram(clean_act, bins=bins)

    exp_pct = (exp_counts / len(clean_exp)) + eps
    act_pct = (act_counts / len(clean_act)) + eps

    # Re-normalize to sum to 1
    exp_pct /= exp_pct.sum()
    act_pct /= act_pct.sum()

    psi_val = np.sum((act_pct - exp_pct) * np.log(act_pct / exp_pct))
    return float(max(0.0, psi_val))


def build_drift_reference(df: pd.DataFrame, numeric_features: List[str]) -> Dict[str, Any]:
    """Saves quantiles and distribution parameters of training baseline."""
    ref_data = {}
    for col in numeric_features:
        if col in df.columns:
            vals = df[col].dropna().to_numpy()
            if len(vals) > 0:
                ref_data[col] = {
                    "mean": float(np.mean(vals)),
                    "std": float(np.std(vals)),
                    "quantiles": [float(q) for q in np.percentile(vals, np.linspace(0, 100, 11))],
                }
    with open(DRIFT_REF_PATH, "w") as f:
        json.dump(ref_data, f, indent=2)
    return ref_data


def evaluate_dataset_drift(
    reference_df: pd.DataFrame,
    current_df: pd.DataFrame,
    numeric_features: List[str],
) -> Dict[str, Any]:
    """Computes PSI across all numeric features and returns overall drift assessment."""
    feature_psi = {}
    severe_drift_features = []
    moderate_drift_features = []

    for feat in numeric_features:
        if feat in reference_df.columns and feat in current_df.columns:
            psi_val = compute_psi(
                reference_df[feat].to_numpy(),
                current_df[feat].to_numpy(),
            )
            feature_psi[feat] = round(psi_val, 4)
            if psi_val >= 0.25:
                severe_drift_features.append(feat)
            elif psi_val >= 0.10:
                moderate_drift_features.append(feat)

    max_psi = max(feature_psi.values()) if feature_psi else 0.0
    mean_psi = float(np.mean(list(feature_psi.values()))) if feature_psi else 0.0

    status = "STABLE"
    if severe_drift_features:
        status = "CRITICAL_DRIFT"
    elif moderate_drift_features:
        status = "MODERATE_DRIFT"

    report = {
        "status": status,
        "mean_psi": round(mean_psi, 4),
        "max_psi": round(max_psi, 4),
        "severe_drift_count": len(severe_drift_features),
        "moderate_drift_count": len(moderate_drift_features),
        "severe_drift_features": severe_drift_features,
        "moderate_drift_features": moderate_drift_features,
        "feature_psi": feature_psi,
    }

    with open(MODELS_DIR / "drift_report.json", "w") as f:
        json.dump(report, f, indent=2)

    return report

