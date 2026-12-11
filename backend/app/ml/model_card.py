"""
Automated Model Card generator for CredAI (following Mitchell et al., 2019).
Produces machine-readable JSON and human-readable Markdown documentation
anchored in real evaluated metrics from the untouched holdout.
Raw accuracy is omitted from headline tables and kept strictly informational.
"""
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Any

ROOT = Path(__file__).resolve().parents[3]
MODELS_DIR = ROOT / "models"
MODEL_CARD_MD_PATH = MODELS_DIR / "MODEL_CARD.md"
MODEL_CARD_JSON_PATH = MODELS_DIR / "model_card.json"


def _fmt_ci(cis: Dict[str, Any], key: str, digits: int = 4) -> str:
    pair = cis.get(key)
    if not pair or len(pair) != 2:
        return "N/A"
    return f"[{pair[0]:.{digits}f}, {pair[1]:.{digits}f}]"


def generate_model_card(
    metrics: Dict[str, Any],
    split_meta: Dict[str, Any],
    calibration_meta: Dict[str, Any],
    drift_meta: Dict[str, Any],
    fairness_meta: Dict[str, Any],
    preprocessor_hash: str,
) -> Dict[str, Any]:
    """Generates comprehensive Model Card metadata and markdown."""
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    cis = metrics.get("confidence_intervals_95", {})
    baselines = metrics.get("baselines", {})
    lr_base = baselines.get("logistic_regression", {})
    maj_base = baselines.get("majority_class", {})
    is_synthetic = metrics.get("is_synthetic_dataset", True)
    data_label = "SYNTHETIC (Home Credit Schema Prototype)" if is_synthetic else "Home Credit Real Relational Tables"

    # Compare XGBoost against LogisticRegression baseline honestly
    xgb_pr = float(metrics.get("pr_auc") or 0.0)
    lr_pr = float(lr_base.get("pr_auc") or 0.0)
    pr_delta = xgb_pr - lr_pr
    if pr_delta > 0.01:
        baseline_note = f"XGBoost improves PR-AUC by +{pr_delta:.4f} over LogisticRegression ({xgb_pr:.4f} vs {lr_pr:.4f})."
    elif abs(pr_delta) <= 0.01:
        baseline_note = f"Plain LogisticRegression nearly matches XGBoost on PR-AUC ({lr_pr:.4f} vs {xgb_pr:.4f}, delta {pr_delta:+.4f})."
    else:
        baseline_note = f"Plain LogisticRegression outperforms XGBoost on PR-AUC ({lr_pr:.4f} vs {xgb_pr:.4f}); inspect tuning or features."

    card = {
        "schema_version": "2.0.0",
        "generated_at": now_iso,
        "data_source": metrics.get("data_source", "synthetic"),
        "is_synthetic_dataset": is_synthetic,
        "model_details": {
            "name": "CredAI Centralized Credit Risk Estimator",
            "version": metrics.get("model_version", "xgb-centralized-v2"),
            "model_type": "Gradient Boosted Decision Trees (XGBoost) + Platt Calibration",
            "framework": f"xgboost {metrics.get('environment', {}).get('xgboost_version', '2.1.1')}, scikit-learn {metrics.get('environment', {}).get('sklearn_version', '1.5.1')}",
            "preprocessor_hash": preprocessor_hash,
            "decision_threshold": metrics.get("decision_threshold"),
            "threshold_strategy": metrics.get("threshold_strategy"),
            "threshold_rule_applied": metrics.get("threshold_rule_applied"),
            "tuning": metrics.get("tuning"),
        },
        "intended_use": {
            "primary_purpose": "Privacy-preserving credit risk decision-support for human underwriting review.",
            "intended_users": "Financial institutions, risk analysts, compliance officers, and loan applicants.",
            "out_of_scope_uses": [
                "Automated denial of credit without human-in-the-loop review.",
                "Use as an official CIBIL, FICO, or bureau credit score.",
                "Claiming performance on synthetic data reflects real-world production performance." if is_synthetic else "Deployment without periodic PSI drift auditing.",
            ],
        },
        "data_and_splits": {
            "dataset_label": data_label,
            "split_method": split_meta.get("split_type", "stratified_holdout"),
            "train_pool_size": split_meta.get("train_pool_rows"),
            "eval_holdout_size": split_meta.get("eval_holdout_rows"),
            "internal_splits": metrics.get("splits"),
            "holdout_id_hash": split_meta.get("holdout_id_hash"),
            "non_leakage_guarantee": "Separate train_fit / early_stop / calibration / threshold splits inside train_pool; zero overlap with eval_holdout.",
        },
        "performance_metrics": {
            "pr_auc": metrics.get("pr_auc"),
            "roc_auc": metrics.get("roc_auc"),
            "precision": metrics.get("precision"),
            "recall": metrics.get("recall"),
            "f1_score": metrics.get("f1"),
            "balanced_accuracy": metrics.get("balanced_accuracy"),
            "target_precision": metrics.get("target_precision"),
            "recall_at_target_precision": metrics.get("recall_at_target_precision"),
            "brier_score": calibration_meta.get("brier_score"),
            "expected_calibration_error": calibration_meta.get("expected_calibration_error"),
            "calibration_status": calibration_meta.get("calibration_status"),
            "confidence_intervals_95": cis,
            "informational": metrics.get("informational"),
        },
        "baselines": baselines,
        "baseline_comparison_note": baseline_note,
        "drift_and_monitoring": {
            "drift_status": drift_meta.get("status"),
            "mean_psi": drift_meta.get("mean_psi"),
            "max_psi": drift_meta.get("max_psi"),
            "psi_thresholds": {
                "stable": "< 0.10",
                "warning": "0.10 - 0.25",
                "retrain_required": ">= 0.25",
            },
        },
        "fairness_and_governance": {
            "evaluated_attributes": ["CODE_GENDER"],
            "demographic_parity_difference": fairness_meta.get("demographic_parity_difference"),
            "equal_opportunity_difference": fairness_meta.get("equal_opportunity_difference"),
            "adverse_action_notice": "Generated dynamically using per-applicant TreeSHAP feature contributions.",
        },
    }

    with open(MODEL_CARD_JSON_PATH, "w") as f:
        json.dump(card, f, indent=2)

    target_p = metrics.get("target_precision", 0.5)
    warning_banner = (
        "> **SYNTHETIC DATA WARNING:** Metrics below are computed on synthetic Home-Credit-schema data and **do not represent real-world lending performance**.\n\n"
        if is_synthetic
        else ""
    )

    md_content = f"""# Model Card: CredAI Credit Risk Estimator

{warning_banner}**Model Version:** `{card['model_details']['version']}`  
**Data Source:** `{data_label}`  
**Generated At:** `{card['generated_at']}`  
**Preprocessor Coupling Hash:** `{preprocessor_hash}`  

---

## 1. Model Details
- **Architecture:** {card['model_details']['model_type']}
- **Framework Versions:** {card['model_details']['framework']}
- **Threshold Rule:** `{card['model_details']['threshold_rule_applied']}` (`decision_threshold = {card['model_details']['decision_threshold']:.4f}`)
- **Tuning:** Stratified 5-Fold CV optimizing PR-AUC (`cv_best_pr_auc = {metrics.get('tuning', {}).get('cv_best_pr_auc')}`)

## 2. Intended Use & Boundaries
- **Primary Use:** {card['intended_use']['primary_purpose']}
- **Intended Users:** {card['intended_use']['intended_users']}
- **Strict Out-of-Scope Uses:**
{chr(10).join(f"  - {u}" for u in card['intended_use']['out_of_scope_uses'])}

## 3. Data Splits & Leakage Prevention
- **Split Strategy:** Shared unified holdout split (`{card['data_and_splits']['split_method']}`)
- **Train Pool Size:** {card['data_and_splits']['train_pool_size']} rows (partitioned into disjoint `train_fit`, `early_stop`, `calibration`, `threshold` splits)
- **Untouched Evaluation Holdout:** {card['data_and_splits']['eval_holdout_size']} rows
- **Holdout Identifier Hash:** `{card['data_and_splits']['holdout_id_hash']}`

## 4. Quantitative Evaluation (Untouched Holdout, 95% Bootstrap CIs)
| Metric | Value | 95% Bootstrap CI | Role |
|---|---|---|---|
| **PR-AUC (Average Precision)** | `{metrics.get('pr_auc', 0.0):.4f}` | `{_fmt_ci(cis, 'pr_auc')}` | **Primary Selection Metric** |
| **ROC-AUC** | `{metrics.get('roc_auc', 0.0):.4f}` | `{_fmt_ci(cis, 'roc_auc')}` | Secondary Ranking Metric |
| **Recall @ Precision >= {target_p:.2f}** | `{metrics.get('recall_at_target_precision', 0.0):.4f}` | `{_fmt_ci(cis, 'recall_at_target_precision')}` | Operating Point Utility |
| **Precision** | `{metrics.get('precision', 0.0):.4f}` | `{_fmt_ci(cis, 'precision')}` | Operating Point Precision |
| **Recall** | `{metrics.get('recall', 0.0):.4f}` | `{_fmt_ci(cis, 'recall')}` | Operating Point Recall |
| **F1 Score** | `{metrics.get('f1', 0.0):.4f}` | `{_fmt_ci(cis, 'f1')}` | Operating Point Balance |
| **Balanced Accuracy** | `{metrics.get('balanced_accuracy', 0.0):.4f}` | `{_fmt_ci(cis, 'balanced_accuracy')}` | Imbalance-Aware Threshold Metric |
| **Brier Score** | `{calibration_meta.get('brier_score', 0.0):.5f}` | `{_fmt_ci(cis, 'brier_score', 5)}` | Calibration Loss |
| **Expected Calibration Error (ECE)** | `{calibration_meta.get('expected_calibration_error', 0.0):.5f}` | `{_fmt_ci(cis, 'ece', 5)}` | Probability Calibration |

*Informational Note:* Positive default prevalence in holdout is `{metrics.get('informational', {}).get('positive_rate', 0.0):.3f}`; raw classification accuracy is omitted from selection/promotion because a trivial majority-class predictor scores `{maj_base.get('informational', {}).get('accuracy', 0.875):.4f}`.

### Baseline Comparison (Identical Holdout)
| Model | PR-AUC | ROC-AUC | Precision | Recall | Recall@P>={target_p:.2f} | Balanced Acc |
|---|---|---|---|---|---|---|
| **XGBoost (Calibrated)** | `{metrics.get('pr_auc', 0.0):.4f}` | `{metrics.get('roc_auc', 0.0):.4f}` | `{metrics.get('precision', 0.0):.4f}` | `{metrics.get('recall', 0.0):.4f}` | `{metrics.get('recall_at_target_precision', 0.0):.4f}` | `{metrics.get('balanced_accuracy', 0.0):.4f}` |
| **Logistic Regression** | `{lr_base.get('pr_auc', 0.0):.4f}` | `{lr_base.get('roc_auc', 0.0):.4f}` | `{lr_base.get('precision', 0.0):.4f}` | `{lr_base.get('recall', 0.0):.4f}` | `{lr_base.get('recall_at_target_precision', 0.0):.4f}` | `{lr_base.get('balanced_accuracy', 0.0):.4f}` |
| **Majority-Class Baseline** | `{maj_base.get('pr_auc', 0.0):.4f}` | `{maj_base.get('roc_auc', 0.5):.4f}` | `{maj_base.get('precision', 0.0):.4f}` | `{maj_base.get('recall', 0.0):.4f}` | `{maj_base.get('recall_at_target_precision', 0.0):.4f}` | `{maj_base.get('balanced_accuracy', 0.5):.4f}` |

> {baseline_note}

## 5. Model Stability & Drift Monitoring
- **Current Drift Status:** `{card['drift_and_monitoring']['drift_status']}`
- **Mean PSI:** `{card['drift_and_monitoring']['mean_psi']}`
- **Max PSI:** `{card['drift_and_monitoring']['max_psi']}`

## 6. Fairness & Explainability
- **Demographic Parity Difference:** `{card['fairness_and_governance']['demographic_parity_difference']}`
- **Equal Opportunity Difference:** `{card['fairness_and_governance']['equal_opportunity_difference']}`
- **Adverse Action Reasons:** Driven strictly by per-prediction TreeSHAP values.
"""

    with open(MODEL_CARD_MD_PATH, "w") as f:
        f.write(md_content)

    return card
