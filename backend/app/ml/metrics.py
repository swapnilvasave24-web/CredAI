"""
Production Evaluation Metrics, Business-Rule Thresholding, Bootstrap CIs,
and Baseline Comparisons for CredAI.

Primary metric: PR-AUC (average precision). Secondary: ROC-AUC.
Raw accuracy is NEVER used for tuning, selection, or promotion and is kept
strictly under the `informational` block because class imbalance (~12.5% positive)
makes majority-class accuracy (~87.5%) misleading.
"""
from typing import Any, Dict, List, Optional, Tuple
import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    accuracy_score,
    average_precision_score,
    balanced_accuracy_score,
    brier_score_loss,
    confusion_matrix,
    f1_score,
    log_loss,
    precision_recall_curve,
    precision_score,
    recall_score,
    roc_auc_score,
)

from app.ml.calibration import calculate_ece


def recall_at_precision(
    y_true: np.ndarray,
    y_prob: np.ndarray,
    target_precision: float = 0.50,
) -> float:
    """
    Returns maximum recall achievable at precision >= target_precision.
    Returns 0.0 if no non-trivial threshold achieves target_precision.
    """
    y_true = np.asarray(y_true)
    y_prob = np.asarray(y_prob)
    if len(y_true) == 0 or y_true.sum() == 0:
        return 0.0

    precisions, recalls, _ = precision_recall_curve(y_true, y_prob)
    # Exclude the final sentinel point where recall == 0 and precision == 1
    valid_p = precisions[:-1]
    valid_r = recalls[:-1]
    mask = (valid_p >= target_precision) & (valid_r > 0)
    if not np.any(mask):
        return 0.0
    return float(np.max(valid_r[mask]))


def select_decision_threshold(
    y_true: np.ndarray,
    y_prob: np.ndarray,
    strategy: str = "precision_floor",
    target_precision: float = 0.50,
    cost_fn: float = 5.0,
    cost_fp: float = 1.0,
) -> Dict[str, Any]:
    """
    Selects decision threshold on validation/threshold split using an explicit
    business rule (NO arbitrary hard clipping to [0.15, 0.50]).

    Strategies:
      - "precision_floor": Maximize recall subject to precision >= target_precision.
        If target_precision is unattainable at recall > 0, selects the threshold
        maximizing F1 on the PR curve as documented fallback.
      - "min_cost": Minimize expected misclassification cost:
        cost_fn * FN + cost_fp * FP over candidate thresholds.
    """
    y_true = np.asarray(y_true)
    y_prob = np.asarray(y_prob)

    if len(np.unique(y_true)) < 2:
        return {
            "threshold": 0.5,
            "strategy": strategy,
            "rule_applied": "single_class_fallback",
        }

    precisions, recalls, thresholds = precision_recall_curve(y_true, y_prob)
    valid_p = precisions[:-1]
    valid_r = recalls[:-1]

    if len(thresholds) == 0:
        return {
            "threshold": 0.5,
            "strategy": strategy,
            "rule_applied": "empty_thresholds_fallback",
        }

    if strategy == "min_cost":
        # Sample up to 200 evenly spaced quantile/unique candidate thresholds for speed
        cand = np.unique(thresholds)
        if len(cand) > 250:
            cand = np.quantile(cand, np.linspace(0.0, 1.0, 250))

        best_t = float(cand[0])
        min_cost = float("inf")
        for t in cand:
            preds = (y_prob >= t).astype(int)
            fp = int(np.sum((preds == 1) & (y_true == 0)))
            fn = int(np.sum((preds == 0) & (y_true == 1)))
            total_cost = cost_fn * fn + cost_fp * fp
            if total_cost < min_cost:
                min_cost = total_cost
                best_t = float(t)

        return {
            "threshold": float(np.clip(best_t, 1e-4, 1.0 - 1e-4)),
            "strategy": "min_cost",
            "rule_applied": f"min_expected_cost(cost_fn={cost_fn}, cost_fp={cost_fp})",
            "expected_cost": float(min_cost),
        }

    # Default: "precision_floor" -> maximize recall s.t. precision >= target_precision
    feasible = np.where((valid_p >= target_precision) & (valid_r > 0))[0]
    if len(feasible) > 0:
        # Maximize recall; break ties by highest F1
        best_recall = np.max(valid_r[feasible])
        top_idx = feasible[np.isclose(valid_r[feasible], best_recall)]
        f1s = 2 * valid_p[top_idx] * valid_r[top_idx] / (valid_p[top_idx] + valid_r[top_idx] + 1e-9)
        chosen_idx = int(top_idx[int(np.argmax(f1s))])
        chosen_t = float(thresholds[chosen_idx])
        return {
            "threshold": float(np.clip(chosen_t, 1e-4, 1.0 - 1e-4)),
            "strategy": "precision_floor",
            "rule_applied": f"max_recall_subject_to_precision>={target_precision:.2f}",
            "val_precision": float(valid_p[chosen_idx]),
            "val_recall": float(valid_r[chosen_idx]),
        }

    # Fallback if target precision cannot be met on calibration/threshold split: maximize F1
    f1_scores = np.where(
        (valid_p + valid_r) == 0,
        0.0,
        2.0 * valid_p * valid_r / (valid_p + valid_r + 1e-9),
    )
    best_idx = int(np.argmax(f1_scores))
    chosen_t = float(thresholds[best_idx])
    return {
        "threshold": float(np.clip(chosen_t, 1e-4, 1.0 - 1e-4)),
        "strategy": strategy,
        "rule_applied": f"fallback_max_f1(target_precision={target_precision:.2f}_unmet)",
        "val_precision": float(valid_p[best_idx]),
        "val_recall": float(valid_r[best_idx]),
    }


def compute_bootstrap_cis(
    y_true: np.ndarray,
    y_prob: np.ndarray,
    threshold: float,
    target_precision: float = 0.50,
    n_bootstraps: int = 300,
    seed: int = 42,
) -> Dict[str, List[float]]:
    """
    Computes 95% non-parametric bootstrap confidence intervals across key
    holdout evaluation metrics.
    """
    y_true = np.asarray(y_true)
    y_prob = np.asarray(y_prob)
    n = len(y_true)
    if n == 0:
        return {}

    rng = np.random.default_rng(seed)
    samples: Dict[str, List[float]] = {
        "roc_auc": [],
        "pr_auc": [],
        "precision": [],
        "recall": [],
        "f1": [],
        "balanced_accuracy": [],
        "recall_at_target_precision": [],
        "brier_score": [],
        "ece": [],
    }

    for _ in range(n_bootstraps):
        idx = rng.integers(0, n, size=n)
        yt = y_true[idx]
        yp = y_prob[idx]
        if len(np.unique(yt)) < 2:
            continue
        ypred = (yp >= threshold).astype(int)

        samples["roc_auc"].append(float(roc_auc_score(yt, yp)))
        samples["pr_auc"].append(float(average_precision_score(yt, yp)))
        samples["precision"].append(float(precision_score(yt, ypred, zero_division=0)))
        samples["recall"].append(float(recall_score(yt, ypred, zero_division=0)))
        samples["f1"].append(float(f1_score(yt, ypred, zero_division=0)))
        samples["balanced_accuracy"].append(float(balanced_accuracy_score(yt, ypred)))
        samples["recall_at_target_precision"].append(recall_at_precision(yt, yp, target_precision))
        samples["brier_score"].append(float(brier_score_loss(yt, yp)))
        samples["ece"].append(float(calculate_ece(yt, yp, n_bins=10)))

    cis: Dict[str, List[float]] = {}
    for k, vals in samples.items():
        if vals:
            low = float(np.percentile(vals, 2.5))
            high = float(np.percentile(vals, 97.5))
            cis[k] = [round(low, 5), round(high, 5)]
    return cis


def evaluate_predictions(
    y_true: np.ndarray,
    y_prob: np.ndarray,
    threshold: float,
    target_precision: float = 0.50,
    strategy: str = "precision_floor",
    rule_applied: str = "explicit_threshold",
    compute_ci: bool = True,
    n_bootstraps: int = 300,
) -> Dict[str, Any]:
    """
    Computes complete holdout evaluation dictionary.
    Raw accuracy is strictly relegated to the `informational` nested field.
    """
    y_true = np.asarray(y_true).astype(int)
    y_prob = np.asarray(y_prob, dtype=float)
    y_pred = (y_prob >= threshold).astype(int)

    cm = confusion_matrix(y_true, y_pred, labels=[0, 1]).tolist()
    has_both_classes = len(np.unique(y_true)) >= 2

    roc = float(roc_auc_score(y_true, y_prob)) if has_both_classes else 0.5
    pr = float(average_precision_score(y_true, y_prob)) if has_both_classes else float(y_true.mean())
    prec = float(precision_score(y_true, y_pred, zero_division=0))
    rec = float(recall_score(y_true, y_pred, zero_division=0))
    f1 = float(f1_score(y_true, y_pred, zero_division=0))
    bal_acc = float(balanced_accuracy_score(y_true, y_pred)) if has_both_classes else 0.5
    rec_at_p = recall_at_precision(y_true, y_prob, target_precision)
    brier = float(brier_score_loss(y_true, y_prob))
    ece = float(calculate_ece(y_true, y_prob, n_bins=10))
    ll = float(log_loss(y_true, np.clip(y_prob, 1e-7, 1.0 - 1e-7), labels=[0, 1]))
    raw_acc = float(accuracy_score(y_true, y_pred))

    result: Dict[str, Any] = {
        "pr_auc": round(pr, 6),
        "roc_auc": round(roc, 6),
        "precision": round(prec, 6),
        "recall": round(rec, 6),
        "f1": round(f1, 6),
        "balanced_accuracy": round(bal_acc, 6),
        "target_precision": float(target_precision),
        "recall_at_target_precision": round(rec_at_p, 6),
        "brier_score_calibration": round(brier, 6),
        "ece": round(ece, 6),
        "log_loss": round(ll, 6),
        "confusion_matrix": cm,
        "decision_threshold": float(threshold),
        "threshold_strategy": strategy,
        "threshold_rule_applied": rule_applied,
        "informational": {
            "accuracy": round(raw_acc, 6),
            "positive_rate": round(float(y_true.mean()), 6),
            "note": "Raw accuracy is informational only and excluded from optimization/promotion under class imbalance.",
        },
    }

    if compute_ci:
        result["confidence_intervals_95"] = compute_bootstrap_cis(
            y_true=y_true,
            y_prob=y_prob,
            threshold=threshold,
            target_precision=target_precision,
            n_bootstraps=n_bootstraps,
        )

    return result


def compute_baselines(
    X_train: np.ndarray,
    y_train: np.ndarray,
    X_test: np.ndarray,
    y_test: np.ndarray,
    X_thresh: Optional[np.ndarray] = None,
    y_thresh: Optional[np.ndarray] = None,
    target_precision: float = 0.50,
    strategy: str = "precision_floor",
    cost_fn: float = 5.0,
    cost_fp: float = 1.0,
    n_bootstraps: int = 200,
) -> Dict[str, Any]:
    """
    Evaluates Majority-Class and LogisticRegression baselines on the exact same
    untouched holdout so XGBoost and Federated gains are transparent.
    """
    y_train = np.asarray(y_train).astype(int)
    y_test = np.asarray(y_test).astype(int)

    # 1. Majority-class baseline (predicts constant base rate probability; class 0)
    pos_rate = float(y_train.mean())
    maj_probs = np.full(len(y_test), pos_rate, dtype=float)
    maj_eval = evaluate_predictions(
        y_true=y_test,
        y_prob=maj_probs,
        threshold=1.0,  # predicts majority negative class (0)
        target_precision=target_precision,
        strategy="majority_class",
        rule_applied="predict_majority_negative_class",
        compute_ci=True,
        n_bootstraps=n_bootstraps,
    )

    # 2. LogisticRegression baseline
    lr = LogisticRegression(max_iter=1000, class_weight="balanced", random_state=42)
    lr.fit(X_train, y_train)

    if X_thresh is not None and y_thresh is not None and len(y_thresh) > 0:
        lr_thresh_probs = lr.predict_proba(X_thresh)[:, 1]
        t_info = select_decision_threshold(
            y_thresh,
            lr_thresh_probs,
            strategy=strategy,
            target_precision=target_precision,
            cost_fn=cost_fn,
            cost_fp=cost_fp,
        )
    else:
        lr_train_probs = lr.predict_proba(X_train)[:, 1]
        t_info = select_decision_threshold(
            y_train,
            lr_train_probs,
            strategy=strategy,
            target_precision=target_precision,
            cost_fn=cost_fn,
            cost_fp=cost_fp,
        )

    lr_test_probs = lr.predict_proba(X_test)[:, 1]
    lr_eval = evaluate_predictions(
        y_true=y_test,
        y_prob=lr_test_probs,
        threshold=t_info["threshold"],
        target_precision=target_precision,
        strategy=t_info["strategy"],
        rule_applied=t_info["rule_applied"],
        compute_ci=True,
        n_bootstraps=n_bootstraps,
    )

    return {
        "majority_class": maj_eval,
        "logistic_regression": lr_eval,
    }
