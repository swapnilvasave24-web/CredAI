"""
Model probability calibration and diagnostics for CredAI.

Includes:
  - Platt scaling (sigmoid) and Isotonic calibration
  - Binned reliability diagrams (calibration curves)
  - Expected Calibration Error (ECE)
  - Brier score loss
"""
import json
from pathlib import Path
from typing import Dict, Any, Tuple
import numpy as np
from sklearn.calibration import CalibratedClassifierCV, calibration_curve
from sklearn.metrics import brier_score_loss

ROOT = Path(__file__).resolve().parents[3]
MODELS_DIR = ROOT / "models"
MODELS_DIR.mkdir(parents=True, exist_ok=True)


def calculate_ece(y_true: np.ndarray, y_prob: np.ndarray, n_bins: int = 10) -> float:
    """
    Computes Expected Calibration Error (ECE):
    weighted average absolute difference between predicted confidence and observed accuracy.
    """
    bin_boundaries = np.linspace(0, 1, n_bins + 1)
    bin_lowers = bin_boundaries[:-1]
    bin_uppers = bin_boundaries[1:]

    ece = 0.0
    n = len(y_true)

    for bin_lower, bin_upper in zip(bin_lowers, bin_uppers):
        in_bin = (y_prob >= bin_lower) & (y_prob < bin_upper)
        prop_in_bin = np.mean(in_bin)
        if prop_in_bin > 0:
            accuracy_in_bin = np.mean(y_true[in_bin])
            avg_confidence_in_bin = np.mean(y_prob[in_bin])
            ece += np.abs(avg_confidence_in_bin - accuracy_in_bin) * prop_in_bin

    return float(ece)


def compute_calibration_diagnostics(
    y_true: np.ndarray,
    y_prob: np.ndarray,
    n_bins: int = 10,
) -> Dict[str, Any]:
    """Generates reliability curve points, ECE, and Brier score."""
    prob_true, prob_pred = calibration_curve(y_true, y_prob, n_bins=n_bins, strategy="uniform")
    brier = float(brier_score_loss(y_true, y_prob))
    ece = float(calculate_ece(y_true, y_prob, n_bins=n_bins))

    curve_points = [
        {"bin": i + 1, "predicted_probability": round(float(p), 4), "observed_frequency": round(float(t), 4)}
        for i, (p, t) in enumerate(zip(prob_pred, prob_true))
    ]

    diagnostics = {
        "brier_score": round(brier, 5),
        "expected_calibration_error": round(ece, 5),
        "calibration_status": "well_calibrated" if ece < 0.05 else "moderately_calibrated" if ece < 0.10 else "needs_calibration",
        "reliability_curve": curve_points,
    }

    # Save to models directory
    with open(MODELS_DIR / "calibration_diagnostics.json", "w") as f:
        json.dump(diagnostics, f, indent=2)

    return diagnostics


def fit_calibrated_model(
    base_estimator,
    X_val: np.ndarray,
    y_val: np.ndarray,
    method: str = "sigmoid",
) -> CalibratedClassifierCV:
    """
    Fits Platt scaling (sigmoid) or Isotonic calibration on validation data
    using a pre-fitted base classifier.
    """
    calibrated = CalibratedClassifierCV(
        estimator=base_estimator,
        method=method,
        cv="prefit",
    )
    calibrated.fit(X_val, y_val)
    return calibrated

